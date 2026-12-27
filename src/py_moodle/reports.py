"""Read-only, single-user Moodle grade and activity completion reports."""

from typing import Optional

import requests

from .transport import TransportError, webservice

_STATES = {0: "incomplete", 1: "complete", 2: "passed", 3: "failed"}


class MoodleReportError(Exception):
    """Raised when a report is unavailable or cannot be safely interpreted."""


def _fetch(session, base_url, token, course_id, user_id, function, key):
    """Never allow Moodle's userid=0 shortcut for an entire gradebook."""
    if any(type(value) is not int or value <= 0 for value in (course_id, user_id)):
        raise MoodleReportError("Course and user IDs must be positive integers.")
    if not token:
        raise MoodleReportError(f"{function} requires a webservice token.")
    try:
        data = webservice.call(
            session,
            base_url,
            function,
            token,
            {"courseid": course_id, "userid": user_id},
        )
    except TransportError as exc:
        raise MoodleReportError(f"{function} failed. {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get(key), list):
        raise MoodleReportError(f"Invalid response from {function}.")
    if data.get("warnings"):
        raise MoodleReportError(
            f"{function} returned warnings. The report may be incomplete."
        )
    return data[key]


def get_grades(
    session: requests.Session,
    base_url: str,
    token: Optional[str],
    course_id: int,
    user_id: int,
) -> list[dict]:
    """Get grade items for one user, excluding feedback and personal details."""
    users = _fetch(
        session,
        base_url,
        token,
        course_id,
        user_id,
        "gradereport_user_get_grade_items",
        "usergrades",
    )
    if not users:
        return []
    try:
        user = users[0]
        if (
            len(users) != 1
            or int(user["userid"]) != user_id
            or int(user["courseid"]) != course_id
        ):
            raise MoodleReportError(
                "Moodle returned grades outside the requested scope."
            )
        if not isinstance(user["gradeitems"], list):
            raise MoodleReportError("Expected a list of grade items.")
        rows = [
            {
                "courseid": course_id,
                "userid": user_id,
                "id": int(item["id"]),
                "cmid": item.get("cmid"),
                "itemtype": item["itemtype"],
                "itemname": item["itemname"],
                "graderaw": item.get("graderaw"),
                "grademin": item.get("grademin"),
                "grademax": item.get("grademax"),
                "gradeformatted": item.get("gradeformatted"),
            }
            for item in user["gradeitems"]
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise MoodleReportError("Invalid grade item response.") from exc
    return sorted(rows, key=lambda row: row["id"])


def get_completion(
    session: requests.Session,
    base_url: str,
    token: Optional[str],
    course_id: int,
    user_id: int,
) -> list[dict]:
    """Return one row per reported activity with Moodle's raw state and a label."""
    activities = _fetch(
        session,
        base_url,
        token,
        course_id,
        user_id,
        "core_completion_get_activities_completion_status",
        "statuses",
    )
    rows = []
    try:
        for item in activities:
            state = int(item["state"])
            rows.append(
                {
                    "courseid": course_id,
                    "userid": user_id,
                    "cmid": int(item["cmid"]),
                    "modname": item["modname"],
                    "state": state,
                    "status": _STATES.get(state, "unknown"),
                    "tracking": item["tracking"],
                    "timecompleted": item["timecompleted"],
                }
            )
    except (KeyError, TypeError, ValueError) as exc:
        raise MoodleReportError("Invalid activity completion response.") from exc
    return sorted(rows, key=lambda row: row["cmid"])
