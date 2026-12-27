"""Read-only Moodle reports for one course and one user."""

from typing import Optional

import typer
from rich.table import Table
from rich.text import Text

from py_moodle.auth import LoginError
from py_moodle.reports import MoodleReportError, get_completion, get_grades
from py_moodle.session import MoodleSession, MoodleSessionError

from .output import OutputFormat, emit, get_console, parse_fields

app = typer.Typer(
    help="Read grades and activity completion via REST.", no_args_is_help=True
)


def _show(ctx, report, course_id, user_id, output, fields, columns):
    """Render a concise table or emit the full machine-readable report."""
    try:
        ms = MoodleSession.get(ctx.obj["env"])
        rows = report(ms.session, ms.settings.url, ms.token, course_id, user_id)
    except (ValueError, LoginError, MoodleSessionError, MoodleReportError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc

    def render(data):
        table = Table(*columns.values())
        for row in data:
            table.add_row(
                *(Text(str(row[k])) if row[k] is not None else "—" for k in columns)
            )
        get_console(ctx).print(table)

    emit(rows, output, table_fn=render, fields=parse_fields(fields))


@app.command("grades")
def grades(
    ctx: typer.Context,
    course_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
    fields: Optional[str] = typer.Option(None, help="Comma-separated output fields."),
):
    """List a user's grade items in one course."""
    columns = {
        "id": "ID",
        "itemtype": "Type",
        "itemname": "Name",
        "gradeformatted": "Grade",
        "graderaw": "Raw",
        "grademax": "Max",
    }
    _show(ctx, get_grades, course_id, user_id, output, fields, columns)


@app.command("completion")
def completion(
    ctx: typer.Context,
    course_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
    fields: Optional[str] = typer.Option(None, help="Comma-separated output fields."),
):
    """List a user's activity completion states in one course."""
    columns = {
        "cmid": "CMID",
        "modname": "Module",
        "status": "Status",
        "timecompleted": "Completed (Unix)",
    }
    _show(ctx, get_completion, course_id, user_id, output, fields, columns)
