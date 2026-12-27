"""Manage manual course enrolments using Moodle's REST service."""

import requests

from .transport import TransportError, webservice


class MoodleEnrolmentError(Exception):
    """Raised when Moodle cannot change a manual enrolment."""


def _change(
    session: requests.Session,
    base_url: str,
    token: str,
    function: str,
    enrolment: dict[str, int],
) -> None:
    """Send one manual enrolment change, without retrying an ambiguous write."""
    if not token:
        raise MoodleEnrolmentError("Manual enrolments require a webservice token.")
    if any(
        type(value) is not int or value <= 0
        for key, value in enrolment.items()
        if key.endswith("id")
    ):
        raise MoodleEnrolmentError("Course, user and role IDs must be positive.")
    params = {f"enrolments[0][{key}]": value for key, value in enrolment.items()}
    try:
        result = webservice.call(session, base_url, function, token, params)
    except TransportError as exc:
        raise MoodleEnrolmentError(f"{function} failed. {exc}") from exc
    if result is not None:
        raise MoodleEnrolmentError(f"Unexpected response from {function}.")


def enrol_user(
    session: requests.Session,
    base_url: str,
    token: str,
    course_id: int,
    user_id: int,
    role_id: int,
    *,
    suspend: bool = False,
    time_start: int = 0,
    time_end: int = 0,
) -> None:
    """Create or update a manual enrolment and assign the specified role.

    Moodle replaces the start and end dates even for an existing enrolment.
    Supply Unix timestamps to retain date restrictions. Zero means unrestricted.
    Setting ``suspend=True`` can also create a missing enrolment in suspended state.
    """
    if type(suspend) is not bool:
        raise MoodleEnrolmentError("The suspend flag must be a boolean.")
    if any(type(value) is not int or value < 0 for value in (time_start, time_end)) or (
        time_end and time_end <= time_start
    ):
        raise MoodleEnrolmentError("Invalid enrolment start or end time.")
    _change(
        session,
        base_url,
        token,
        "enrol_manual_enrol_users",
        {
            "courseid": course_id,
            "userid": user_id,
            "roleid": role_id,
            "suspend": int(suspend),
            "timestart": time_start,
            "timeend": time_end,
        },
    )


def unenrol_user(
    session: requests.Session, base_url: str, token: str, course_id: int, user_id: int
) -> None:
    """Remove only the user's manual enrolment in the specified course."""
    _change(
        session,
        base_url,
        token,
        "enrol_manual_unenrol_users",
        {"courseid": course_id, "userid": user_id},
    )
