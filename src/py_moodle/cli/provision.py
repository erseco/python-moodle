"""CLI adapters for additive course provisioning."""

from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import requests
import typer
from rich.table import Table
from rich.text import Text

from py_moodle.auth import LoginError
from py_moodle.course import MoodleCourseError
from py_moodle.enrolments import MoodleEnrolmentError
from py_moodle.ensure import ensure_section
from py_moodle.folder import MoodleFolderError
from py_moodle.label import MoodleLabelError
from py_moodle.provision import ensure_content, export_outline, provision
from py_moodle.resource import MoodleResourceError
from py_moodle.scorm import MoodleScormError
from py_moodle.section import MoodleSectionError
from py_moodle.session import MoodleSession, MoodleSessionError
from py_moodle.user import MoodleUserError

from .output import OutputFormat, emit, get_console, render_dry_run_plan


@contextmanager
def _session(ctx: typer.Context):
    """Report a failed step without retrying any mutation."""
    try:
        yield MoodleSession.get(ctx.obj["env"])
    except requests.RequestException as exc:
        typer.echo("Moodle request failed. Check the site before retrying.", err=True)
        raise typer.Exit(1) from exc
    except (
        ValueError,
        OSError,
        LoginError,
        MoodleCourseError,
        MoodleSectionError,
        MoodleSessionError,
        MoodleFolderError,
        MoodleLabelError,
        MoodleResourceError,
        MoodleScormError,
        MoodleUserError,
        MoodleEnrolmentError,
    ) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


def _render(ctx, data, output):
    def table(rows):
        if not rows:
            return
        result = Table(*[key.replace("_", " ").title() for key in rows[0]])
        for row in rows:
            result.add_row(*(Text(str(value)) for value in row.values()))
        get_console(ctx).print(result)

    emit(data, output, table_fn=table)


def plan(
    ctx: typer.Context,
    manifest: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
):
    """Compare a YAML, JSON or CSV manifest with Moodle without writing."""
    with _session(ctx) as ms:
        _render(ctx, provision(ms, manifest), output)


def apply(
    ctx: typer.Context,
    manifest: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    force: bool = typer.Option(False, "--force", help="Skip confirmation."),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
):
    """Create missing courses, sections, modules and manual enrolments."""
    if not force:
        typer.confirm(
            f"Apply {manifest} to {ctx.obj['env']}? Earlier changes will remain if a later step fails.",
            abort=True,
            err=True,
        )
    with _session(ctx) as ms:
        _render(ctx, provision(ms, manifest, apply=True), output)


def export(
    ctx: typer.Context,
    course_id: int = typer.Argument(..., min=1),
    output: OutputFormat = typer.Option(OutputFormat.YAML),
):
    """Export course settings and section names as YAML or JSON."""
    if output not in (OutputFormat.YAML, OutputFormat.JSON):
        raise typer.BadParameter("Choose yaml or json for a nested course outline.")
    with _session(ctx) as ms:
        emit(export_outline(ms, course_id), output)


def section(
    ctx: typer.Context,
    course_id: int = typer.Option(..., min=1),
    name: str = typer.Option(...),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
    dry_run: bool = typer.Option(False, "--dry-run"),
):
    """Create a named topic section if it is missing."""
    if not name.strip():
        raise typer.BadParameter("Name is required.")
    if dry_run:
        render_dry_run_plan(
            {
                "action": "ensure_section",
                "dry_run": True,
                "target": {"course_id": course_id},
                "parameters": {"name": name},
            },
            output,
        )
        return
    with _session(ctx) as ms:
        result = ensure_section(
            ms.session,
            ms.settings.url,
            ms.sesskey,
            course_id,
            name=name,
            token=ms.token,
        )
        _render(
            ctx,
            [
                {
                    "status": result.status,
                    "section_id": result.section["id"],
                    "name": name,
                }
            ],
            output,
        )


def content(
    ctx: typer.Context,
    kind: str = typer.Argument(..., help="label, folder, resource or scorm"),
    course_id: int = typer.Option(..., min=1),
    section_id: int = typer.Option(..., min=1),
    name: str = typer.Option(...),
    html: Optional[str] = typer.Option(None),
    file: Optional[Path] = typer.Option(
        None, exists=True, dir_okay=False, readable=True
    ),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
    dry_run: bool = typer.Option(False, "--dry-run"),
):
    """Create a module only when its type and name are absent from this section."""
    item = {"type": kind, "name": name}
    if kind == "label" and html and file is None:
        item["html"] = html
    elif kind in ("resource", "scorm") and file and html is None:
        item["file"] = str(file)
    elif kind != "folder" or file or html is not None:
        raise typer.BadParameter(
            "Use label with --html, resource or scorm with --file, or folder alone."
        )
    if not name.strip():
        raise typer.BadParameter("Name is required.")
    if dry_run:
        render_dry_run_plan(
            {
                "action": "ensure_module",
                "dry_run": True,
                "target": {"course_id": course_id, "section_id": section_id},
                "parameters": item,
            },
            output,
        )
        return
    with _session(ctx) as ms:
        result = ensure_content(ms, course_id, section_id, item)
        _render(
            ctx, [{"status": result.status, "cmid": result.cmid, "name": name}], output
        )
