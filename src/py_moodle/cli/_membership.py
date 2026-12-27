"""Common REST command handling for course and group membership."""

from typing import Any, Callable, Optional

import typer

from py_moodle.auth import LoginError
from py_moodle.cohorts import MoodleCohortError
from py_moodle.enrolments import MoodleEnrolmentError
from py_moodle.groups import MoodleGroupError
from py_moodle.session import MoodleSession, MoodleSessionError

from .output import OutputFormat, emit, get_console, render_dry_run_plan


def invoke(ctx: typer.Context, operation: Callable, **params: Any) -> Any:
    """Resolve the selected session once and report REST errors on stderr."""
    try:
        ms = MoodleSession.get(ctx.obj["env"])
        if not ms.token:
            raise MoodleSessionError(
                "Configure a webservice token with the required REST functions."
            )
        return operation(ms.session, ms.settings.url, ms.token, **params)
    except (
        ValueError,
        LoginError,
        MoodleSessionError,
        MoodleEnrolmentError,
        MoodleGroupError,
        MoodleCohortError,
    ) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc


def change(
    ctx: typer.Context,
    operation: Callable,
    target: dict,
    *,
    output: OutputFormat,
    dry_run: bool,
    parameters: Optional[dict] = None,
    confirm: str = "",
) -> None:
    """Preview or confirm a write before resolving any credentials."""
    action = operation.__name__
    params = parameters or {}
    if dry_run:
        render_dry_run_plan(
            {"action": action, "target": target, "parameters": params, "dry_run": True},
            output,
        )
        return
    if confirm:
        typer.confirm(confirm, abort=True, err=True)
    result = invoke(ctx, operation, **target, **params)
    data = result or {"action": action, **target, **params, "success": True}

    def render(row: dict) -> None:
        if not ctx.obj.get("quiet"):
            get_console(ctx).print(f"{action} succeeded.", markup=False)
        if "id" in row:
            get_console(ctx).print(f"ID {row['id']}")

    emit(data, output, table_fn=render)
