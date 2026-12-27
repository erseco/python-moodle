"""CLI commands for Moodle cohorts."""

from typing import Optional

import typer
from rich.table import Table
from rich.text import Text

from py_moodle.cohorts import (
    add_cohort_member,
    create_cohort,
    list_cohorts,
    remove_cohort_member,
)

from ._membership import change, invoke
from .output import OutputFormat, emit, get_console, parse_fields

app = typer.Typer(help="Manage cohorts and membership via REST.", no_args_is_help=True)


@app.command("list")
def list_site_cohorts(
    ctx: typer.Context,
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
    fields: Optional[str] = typer.Option(None, help="Comma-separated output fields."),
) -> None:
    """List site and category cohorts, ordered by Moodle ID."""
    cohorts = invoke(ctx, list_cohorts)

    def render(rows: list) -> None:
        table = Table("ID", "ID number", "Name")
        for cohort in rows:
            table.add_row(
                str(cohort["id"]), Text(cohort["idnumber"]), Text(cohort["name"])
            )
        get_console(ctx).print(table)

    emit(
        cohorts,
        output,
        table_fn=render,
        csv_fields=[("ID", "id"), ("ID number", "idnumber"), ("Name", "name")],
        fields=parse_fields(fields),
    )


@app.command("create")
def create(
    ctx: typer.Context,
    name: str = typer.Option(...),
    idnumber: str = typer.Option(..., help="Unique cohort ID number."),
    category_id: Optional[int] = typer.Option(
        None, min=1, help="Omit for a system cohort."
    ),
    dry_run: bool = typer.Option(False, "--dry-run"),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Create a cohort at the system or course category level."""
    if not name.strip() or not idnumber.strip():
        raise typer.BadParameter("A cohort name and ID number are required.")
    change(
        ctx,
        create_cohort,
        {"category_id": category_id},
        parameters={"name": name, "idnumber": idnumber},
        output=output,
        dry_run=dry_run,
    )


@app.command("add-member")
def add(
    ctx: typer.Context,
    cohort_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    dry_run: bool = typer.Option(False, "--dry-run"),
    force: bool = typer.Option(False, "--force", help="Skip confirmation."),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Add a user to a cohort, including any synchronised courses."""
    change(
        ctx,
        add_cohort_member,
        {"cohort_id": cohort_id, "user_id": user_id},
        output=output,
        dry_run=dry_run,
        confirm=(
            ""
            if force
            else f"Add user {user_id} to cohort {cohort_id} and affect synchronised courses?"
        ),
    )


@app.command("remove-member")
def remove(
    ctx: typer.Context,
    cohort_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    dry_run: bool = typer.Option(False, "--dry-run"),
    force: bool = typer.Option(False, "--force", help="Skip confirmation."),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Remove a cohort member, potentially revoking synchronised course access."""
    change(
        ctx,
        remove_cohort_member,
        {"cohort_id": cohort_id, "user_id": user_id},
        output=output,
        dry_run=dry_run,
        confirm=(
            ""
            if force
            else f"Remove user {user_id} from cohort {cohort_id} and affect synchronised courses?"
        ),
    )
