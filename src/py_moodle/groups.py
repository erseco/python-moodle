"""Course group operations using Moodle's REST service."""

from typing import Any, TypedDict

import requests

from .transport import TransportError, webservice


class MoodleGroupError(Exception):
    """Raised when a course group operation fails."""


class Group(TypedDict):
    """Group fields safe to export, excluding the enrolment key."""

    id: int
    courseid: int
    name: str


def _call(
    session: requests.Session, base_url: str, token: str, function: str, params: dict
) -> Any:
    """Handle webservice errors without retrying requests."""
    if not token:
        raise MoodleGroupError("Group management requires a webservice token.")
    try:
        return webservice.call(session, base_url, function, token, params)
    except TransportError as exc:
        raise MoodleGroupError(f"{function} failed. {exc}") from exc


def _groups(data: Any) -> list[Group]:
    """Project only the group identity fields and order by ID."""
    if not isinstance(data, list):
        raise MoodleGroupError("Expected a list of course groups.")
    try:
        rows = [
            Group(id=int(row["id"]), courseid=int(row["courseid"]), name=row["name"])
            for row in data
        ]
    except (ValueError, KeyError, TypeError) as exc:
        raise MoodleGroupError("Invalid group in the Moodle response.") from exc
    return sorted(rows, key=lambda group: group["id"])


def list_groups(
    session: requests.Session, base_url: str, token: str, course_id: int
) -> list[Group]:
    """List course groups without exposing enrolment keys."""
    if type(course_id) is not int or course_id <= 0:
        raise MoodleGroupError("A positive course ID is required.")
    groups = _groups(
        _call(
            session,
            base_url,
            token,
            "core_group_get_course_groups",
            {"courseid": course_id},
        )
    )
    if any(group["courseid"] != course_id for group in groups):
        raise MoodleGroupError("Moodle returned groups from a different course.")
    return groups


def create_group(
    session: requests.Session, base_url: str, token: str, course_id: int, name: str
) -> Group:
    """Create a named group and return its Moodle identity."""
    if type(course_id) is not int or course_id <= 0 or not name.strip():
        raise MoodleGroupError("A positive course ID and a group name are required.")
    groups = _groups(
        _call(
            session,
            base_url,
            token,
            "core_group_create_groups",
            {
                "groups[0][courseid]": course_id,
                "groups[0][name]": name,
                "groups[0][description]": "",
            },
        )
    )
    if len(groups) != 1 or groups[0]["courseid"] != course_id:
        raise MoodleGroupError("Could not identify the created group.")
    return groups[0]


def _membership(
    session: requests.Session,
    base_url: str,
    token: str,
    function: str,
    group_id: int,
    user_id: int,
) -> None:
    """Submit one membership change to Moodle."""
    if any(type(value) is not int or value <= 0 for value in (group_id, user_id)):
        raise MoodleGroupError("Group and user IDs must be positive.")
    result = _call(
        session,
        base_url,
        token,
        function,
        {"members[0][groupid]": group_id, "members[0][userid]": user_id},
    )
    if result is not None:
        raise MoodleGroupError(f"Unexpected response from {function}.")


def add_member(
    session: requests.Session, base_url: str, token: str, group_id: int, user_id: int
) -> None:
    """Add an already enrolled user to the group."""
    _membership(
        session, base_url, token, "core_group_add_group_members", group_id, user_id
    )


def remove_member(
    session: requests.Session, base_url: str, token: str, group_id: int, user_id: int
) -> None:
    """Remove the user's membership while preserving their course enrolment."""
    _membership(
        session, base_url, token, "core_group_delete_group_members", group_id, user_id
    )
