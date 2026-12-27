"""CLI commands for manual course enrolments."""

import typer

from py_moodle.enrolments import enrol_user, unenrol_user

from ._membership import change
from .output import OutputFormat

app = typer.Typer(
    help="Manage manual course enrolments via REST.", no_args_is_help=True
)


@app.command("enrol")
def enrol(
    ctx: typer.Context,
    course_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    role_id: int = typer.Option(..., min=1, help="Assignable role ID on this site."),
    suspend: bool = typer.Option(
        False, "--suspend", help="Create or update a suspended enrolment."
    ),
    time_start: int = typer.Option(
        0, min=0, help="Unix timestamp. Zero clears the start date."
    ),
    time_end: int = typer.Option(
        0, min=0, help="Unix timestamp. Zero clears the end date."
    ),
    dry_run: bool = typer.Option(False, "--dry-run"),
    force: bool = typer.Option(False, "--force", help="Skip confirmation."),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Assign a role and replace manual enrolment dates and status."""
    if time_end and time_end <= time_start:
        raise typer.BadParameter("--time-end must be later than --time-start.")
    status = "suspended" if suspend else "active"
    change(
        ctx,
        enrol_user,
        {"course_id": course_id, "user_id": user_id},
        parameters={
            "role_id": role_id,
            "suspend": suspend,
            "time_start": time_start,
            "time_end": time_end,
        },
        output=output,
        dry_run=dry_run,
        confirm=(
            ""
            if force
            else (
                f"Set user {user_id}'s manual enrolment in course {course_id} to {status}, "
                f"assign role {role_id} and replace dates with {time_start} to {time_end} "
                "(0 means unrestricted)?"
            )
        ),
    )


@app.command("unenrol")
def unenrol(
    ctx: typer.Context,
    course_id: int = typer.Option(..., min=1),
    user_id: int = typer.Option(..., min=1),
    dry_run: bool = typer.Option(False, "--dry-run"),
    force: bool = typer.Option(False, "--force", help="Skip confirmation."),
    output: OutputFormat = typer.Option(OutputFormat.TABLE),
) -> None:
    """Remove a user's manual enrolment from one course."""
    change(
        ctx,
        unenrol_user,
        {"course_id": course_id, "user_id": user_id},
        output=output,
        dry_run=dry_run,
        confirm=(
            ""
            if force
            else f"Remove user {user_id}'s manual enrolment from course {course_id}?"
        ),
    )
