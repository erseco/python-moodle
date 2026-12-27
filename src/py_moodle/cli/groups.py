"""CLI commands for Moodle course groups."""

from typing import Optional

import typer
from rich.table import Table
from rich.text import Text

from py_moodle.groups import add_member, create_group, list_groups, remove_member

from ._membership import change, invoke
from .output import OutputFormat, emit, get_console, parse_fields

app = typer.Typer(
    help="Manage course groups and membership via REST.", no_args_is_help=True
)


@app.command("list")
def list_course_groups(
    ctx: typer.Context,
    course_id: int = typer.Option(..., min=1),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
    fields: Optional[str] = typer.Option(None, help="Comma-separated output fields."),
) -> None:
    """List course groups, ordered by Moodle group ID."""
    groups = invoke(ctx, list_groups, course_id=course_id)

    def render(rows: list) -> None:
        table = Table("ID", "Course ID", "Name")
        for group in rows:
            table.add_row(str(group["id"]), str(group["courseid"]), Text(group["name"]))
        get_console(ctx).print(table)

    emit(
        groups,
        output,
        table_fn=render,
        csv_fields=[("ID", "id"), ("Course ID", "courseid"), ("Name", "name")],
        fields=parse_fields(fields),
    )


@app.command("create")
def create(
    ctx: typer.Context,
    course_id: int = typer.Option(..., min=1),
    name: str = typer.Option(...),
    dry_run: bool = typer.Option(False, "--dry-run"),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Create a group with a unique name within the course."""
    if not name.strip():
        raise typer.BadParameter("A group name is required.")
    change(
        ctx,
        create_group,
        {"course_id": course_id},
        parameters={"name": name},
        output=output,
        dry_run=dry_run,
    )


@app.command("add-member")
def add(
    ctx: typer.Context,
    group_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    dry_run: bool = typer.Option(False, "--dry-run"),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Add an enrolled user to the group."""
    change(
        ctx,
        add_member,
        {"group_id": group_id, "user_id": user_id},
        output=output,
        dry_run=dry_run,
    )


@app.command("remove-member")
def remove(
    ctx: typer.Context,
    group_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    dry_run: bool = typer.Option(False, "--dry-run"),
    force: bool = typer.Option(False, "--force", help="Skip confirmation."),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Remove a group member while keeping the course enrolment."""
    change(
        ctx,
        remove_member,
        {"group_id": group_id, "user_id": user_id},
        output=output,
        dry_run=dry_run,
        confirm="" if force else f"Remove user {user_id} from group {group_id}?",
    )
