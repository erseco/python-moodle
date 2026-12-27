"""Manage site and category cohorts with Moodle's REST service."""

from typing import Any, Optional, TypedDict

import requests

from .transport import TransportError, webservice


class MoodleCohortError(Exception):
    """Raised when a cohort call fails or Moodle reports a warning."""


class Cohort(TypedDict):
    """Cohort identity without site-specific custom fields."""

    id: int
    name: str
    idnumber: str


def _call(
    session: requests.Session, base_url: str, token: str, function: str, params: dict
) -> Any:
    """Call a cohort function using the configured REST service."""
    if not token:
        raise MoodleCohortError("Cohort management requires a webservice token.")
    try:
        return webservice.call(session, base_url, function, token, params)
    except TransportError as exc:
        raise MoodleCohortError(f"{function} failed. {exc}") from exc


def _cohorts(data: Any) -> list[Cohort]:
    """Return only the fields needed to identify each cohort."""
    if not isinstance(data, list):
        raise MoodleCohortError("Expected a list of cohorts.")
    try:
        rows = [
            Cohort(id=int(row["id"]), name=row["name"], idnumber=row["idnumber"])
            for row in data
        ]
    except (ValueError, KeyError, TypeError) as exc:
        raise MoodleCohortError("Invalid cohort in the Moodle response.") from exc
    return sorted(rows, key=lambda row: row["id"])


def list_cohorts(session: requests.Session, base_url: str, token: str) -> list[Cohort]:
    """List cohorts by ID. The service requires access to every returned context."""
    return _cohorts(_call(session, base_url, token, "core_cohort_get_cohorts", {}))


def create_cohort(
    session: requests.Session,
    base_url: str,
    token: str,
    name: str,
    idnumber: str,
    *,
    category_id: Optional[int] = None,
) -> Cohort:
    """Create a system cohort or restrict it to a course category."""
    if not name.strip() or not idnumber.strip():
        raise MoodleCohortError("A cohort name and ID number are required.")
    if category_id is not None and (type(category_id) is not int or category_id <= 0):
        raise MoodleCohortError("Category ID must be positive.")
    rows = _cohorts(
        _call(
            session,
            base_url,
            token,
            "core_cohort_create_cohorts",
            {
                "cohorts[0][categorytype][type]": (
                    "system" if category_id is None else "id"
                ),
                "cohorts[0][categorytype][value]": category_id or 0,
                "cohorts[0][name]": name,
                "cohorts[0][idnumber]": idnumber,
                "cohorts[0][description]": "",
            },
        )
    )
    if len(rows) != 1 or rows[0]["idnumber"] != idnumber:
        raise MoodleCohortError("Could not identify the created cohort.")
    return rows[0]


def add_cohort_member(
    session: requests.Session, base_url: str, token: str, cohort_id: int, user_id: int
) -> None:
    """Add a member and fail explicitly if Moodle returns a warning."""
    if any(type(value) is not int or value <= 0 for value in (cohort_id, user_id)):
        raise MoodleCohortError("Cohort and user IDs must be positive.")
    result = _call(
        session,
        base_url,
        token,
        "core_cohort_add_cohort_members",
        {
            "members[0][cohorttype][type]": "id",
            "members[0][cohorttype][value]": cohort_id,
            "members[0][usertype][type]": "id",
            "members[0][usertype][value]": user_id,
        },
    )
    if not isinstance(result, dict) or not isinstance(result.get("warnings"), list):
        raise MoodleCohortError(
            "Unexpected response from core_cohort_add_cohort_members."
        )
    if result["warnings"]:
        raise MoodleCohortError(
            "Moodle did not add the cohort member. Check both IDs and existing membership."
        )


def remove_cohort_member(
    session: requests.Session, base_url: str, token: str, cohort_id: int, user_id: int
) -> None:
    """Remove a member, which can affect courses using cohort synchronisation."""
    if any(type(value) is not int or value <= 0 for value in (cohort_id, user_id)):
        raise MoodleCohortError("Cohort and user IDs must be positive.")
    result = _call(
        session,
        base_url,
        token,
        "core_cohort_delete_cohort_members",
        {"members[0][cohortid]": cohort_id, "members[0][userid]": user_id},
    )
    if result is not None:
        raise MoodleCohortError(
            "Unexpected response from core_cohort_delete_cohort_members."
        )
