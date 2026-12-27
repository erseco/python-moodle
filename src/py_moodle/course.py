"""
Course management module for Moodle.

Provides functions to list courses, retrieve course details,
and enumerate course sections using AJAX endpoints.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional

import requests
from bs4 import BeautifulSoup

from .config import DEFAULT_REQUEST_TIMEOUT
from .http import (
    MoodleHttpError,
    MoodleWebserviceError,
    request_ajax,
    request_form_post,
    request_html_get,
)
from .permissions import requires_role
from .transport import TransportError, TransportUnavailableError
from .transport import ajax as ajax_transport
from .transport import webservice as webservice_transport

# Only read after a write. Never repeat the original form submission.
_READ_DELAYS = (0, 0.1, 0.3, 0.6)


class MoodleCourseError(Exception):
    """Exception raised for errors in course operations."""


class ConfirmationRequired(MoodleCourseError):
    """Raised when a mutating operation needs interactive confirmation.

    Attributes:
        course_id: The course id pending confirmation.
        course_title: The human-readable title, if it could be determined.
    """

    def __init__(self, course_id: int, course_title: str) -> None:
        """Initialize the exception with the pending course id and title.

        Args:
            course_id: The course id pending confirmation.
            course_title: The human-readable title, if it could be determined.
        """
        self.course_id = course_id
        self.course_title = course_title
        super().__init__(
            f"Confirmation required to delete course '{course_title}' (ID {course_id})."
        )


EnsureStatus = Literal["created", "reused", "updated", "conflict"]


@dataclass
class EnsureCourseResult:
    """Outcome of an :func:`ensure_course` call.

    Attributes:
        status: One of ``"created"``, ``"reused"``, ``"updated"``, or
            ``"conflict"``.
        course: The resulting course dictionary (existing, created, or
            updated, depending on ``status``).
        differences: Populated only when ``status == "conflict"``, mapping
            each differing field name (``"fullname"`` and/or
            ``"categoryid"``) to a ``(existing_value, requested_value)``
            tuple. ``None`` otherwise.
    """

    status: EnsureStatus
    course: Dict[str, Any]
    differences: Optional[Dict[str, tuple]] = None


def get_course_context_id(
    session: requests.Session,
    base_url: str,
    course_id: int,
) -> int:
    """Get the context ID for a course by scraping its main page.

    This mimics how the frontend retrieves the ID, making it the most
    reliable method.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        course_id: Identifier of the course.

    Returns:
        int: Context ID of the course.

    Raises:
        MoodleCourseError: If the context ID cannot be found.
    """
    import re

    course_page_url = f"{base_url}/course/view.php?id={course_id}"
    try:
        resp = request_html_get(session, course_page_url)
        # Search for "courseContextId":123 or "contextid":123 in the page's JS
        match = re.search(
            r'["\'](?:courseContextId|contextid)["\']\s*:\s*(\d+)', resp.text
        )
        if match:
            return int(match.group(1))
        context = BeautifulSoup(resp.text, "lxml").select_one('input[name="contextid"]')
        if context and str(context.get("value", "")).isdigit():
            return int(context["value"])
        raise MoodleCourseError(
            f"Could not determine course context ID for course {course_id} from page source."
        )
    except MoodleHttpError as e:
        raise MoodleCourseError(f"Failed to fetch course page to get context ID: {e}")


def list_courses(
    session: requests.Session,
    base_url: str,
    *,
    token: str | None = None,
    sesskey: str | None = None,
    course_id: int | None = None,
) -> List[Dict[str, Any]]:
    """List all courses visible to the user.

    Uses the ``core_course_get_courses`` webservice when a token is
    available and falls back to the AJAX endpoint otherwise. Internally,
    each transport is delegated to :mod:`py_moodle.transport.webservice`
    and :mod:`py_moodle.transport.ajax` respectively; their
    ``TransportError``/``TransportUnavailableError`` exceptions are
    translated into ``MoodleCourseError`` (or used to decide the
    webservice-to-AJAX fallback) and never leak to callers of this
    function.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        token: Webservice token for REST API (optional, preferred).
        sesskey: Session key for AJAX calls (optional, fallback).
        course_id: Restrict the result to this course on the server.

    Returns:
        List[Dict[str, Any]]: List of course dictionaries.

    Raises:
        MoodleCourseError: If the request fails.
    """
    # Always try to get the token from the session if not provided
    if token is None and hasattr(session, "webservice_token"):
        token = getattr(session, "webservice_token", None)
    if sesskey is None and hasattr(session, "sesskey"):
        sesskey = getattr(session, "sesskey", None)

    if token:
        try:
            result = webservice_transport.call(
                session,
                base_url,
                "core_course_get_courses",
                token,
                {"options[ids][0]": course_id} if course_id is not None else None,
            )
            # Sort by ID ascending before returning
            return sorted(result, key=lambda c: c.get("id", 0))
        except TransportUnavailableError:
            # The token is invalid/expired: fall through to the AJAX
            # transport below.
            pass
        except TransportError as exc:
            raise MoodleCourseError(str(exc)) from exc

    if not sesskey:
        raise MoodleCourseError(
            "Listing courses requires a valid webservice token or sesskey. "
            "Log in again, or use a user that can access the Moodle mobile "
            "web service."
        )

    try:
        result = ajax_transport.call(
            session,
            base_url,
            "core_course_get_courses",
            sesskey,
            {"options": {"ids": [course_id]}} if course_id is not None else None,
        )
        # Sort by ID ascending before returning
        return sorted(result, key=lambda c: c.get("id", 0))
    except TransportError as exc:
        raise MoodleCourseError(str(exc)) from exc


def _by_shortname(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    shortname: str,
    token: str | None = None,
) -> Dict[str, Any] | None:
    """Use a targeted REST lookup, falling back only for unavailable services."""
    if token is None:
        token = getattr(session, "webservice_token", None)
    if token:
        try:
            result = webservice_transport.call(
                session,
                base_url,
                "core_course_get_courses_by_field",
                token,
                {"field": "shortname", "value": shortname},
            )
        except TransportUnavailableError:
            token = ""  # Fall back to the authenticated web session.
        except TransportError as exc:
            # Custom services may allow get_courses but not get_courses_by_field.
            if not isinstance(
                exc.__cause__, MoodleWebserviceError
            ) or exc.__cause__.errorcode not in (
                "accessexception",
                "servicenotavailable",
            ):
                raise MoodleCourseError(str(exc)) from exc
        else:
            if (
                not isinstance(result, dict)
                or not isinstance(result.get("courses"), list)
                or result.get("warnings")
            ):
                raise MoodleCourseError("Moodle could not verify the course shortname.")
            return next(
                (c for c in result["courses"] if c.get("shortname") == shortname), None
            )

    courses = list_courses(session, base_url, token=token, sesskey=sesskey)
    return next((c for c in courses if c.get("shortname") == shortname), None)


class CourseBatch:
    """Shortname index for one explicit, sequential provisioning batch.

    Pass the same instance to successive ensure_course calls, then discard it.
    The first lookup loads the visible courses. Successful ensures update the
    index. Start a new batch after external edits or a change of identity.
    """

    def __init__(self) -> None:
        self._session = None
        self._base_url = None
        self._courses: dict[str, dict] = {}

    def lookup(
        self,
        session: requests.Session,
        base_url: str,
        sesskey: str,
        token: str | None,
        shortname: str,
    ) -> Dict[str, Any] | None:
        """Load the catalog once, never across sessions or sites."""
        if self._session is None:
            courses = list_courses(session, base_url, token=token, sesskey=sesskey)
            self._courses = {c["shortname"]: c for c in courses}
            self._session, self._base_url = session, base_url
        if session is not self._session or self._base_url != base_url:
            raise ValueError("Use a new CourseBatch for each Moodle session and site.")
        return self._courses.get(shortname)


def _redirect_id(base_url: str, location: str, expected_path: str) -> int | None:
    """Accept an unambiguous ID only from the expected local Moodle page."""
    target = urllib.parse.urlsplit(
        urllib.parse.urljoin(f"{base_url}/course/edit.php", location)
    )
    expected = urllib.parse.urlsplit(f"{base_url}/{expected_path}")
    if (target.scheme, target.netloc, target.path) != (
        expected.scheme,
        expected.netloc,
        expected.path,
    ):
        return None
    ids = urllib.parse.parse_qs(target.query, keep_blank_values=True).get("id", [])
    if len(ids) == 1 and ids[0].isdecimal() and int(ids[0]) > 0:
        return int(ids[0])
    return None


@requires_role("manager")
def create_course(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    fullname: str,
    shortname: str,
    categoryid: int = 1,
    visible: int = 1,
    summary: str = "",
    startdate: dict = None,
    enddate: dict = None,
    numsections: int = 4,
) -> Dict[str, Any]:
    """Create a new course using the web form.

    Simulates browser behavior by posting to ``edit.php``.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX calls.
        fullname: Full name of the course.
        shortname: Short name of the course.
        categoryid: Category ID.
        visible: Visibility flag (1 for visible, 0 for hidden).
        summary: Course summary.
        startdate: Dict with keys ``day``, ``month``, ``year``, ``hour``, ``minute``.
        enddate: Dict with keys ``enabled``, ``day``, ``month``, ``year``, ``hour``, ``minute``.
        numsections: Number of sections.

    Returns:
        Dict[str, Any]: Created course dictionary with at least ``id``, ``fullname`` and ``shortname``.

    Raises:
        MoodleCourseError: If the request fails.
    """
    from datetime import datetime

    now = datetime.now()
    if startdate is None:
        startdate = {
            "day": now.day,
            "month": now.month,
            "year": now.year,
            "hour": 0,
            "minute": 0,
        }
    if enddate is None:
        enddate = {
            "enabled": 1,
            "day": now.day,
            "month": now.month,
            "year": now.year + 1,
            "hour": 0,
            "minute": 0,
        }

    import random

    payload = {
        "returnto": "0",
        "returnurl": f"{base_url}/course/",
        "mform_isexpanded_id_descriptionhdr": "1",
        "addcourseformatoptionshere": "",
        "id": "",
        "sesskey": sesskey,
        "_qf__course_edit_form": "1",
        "mform_isexpanded_id_general": "1",
        "mform_isexpanded_id_courseformathdr": "0",
        "mform_isexpanded_id_appearancehdr": "0",
        "mform_isexpanded_id_filehdr": "0",
        "mform_isexpanded_id_completionhdr": "0",
        "mform_isexpanded_id_groups": "0",
        "mform_isexpanded_id_tagshdr": "0",
        "fullname": fullname,
        "shortname": shortname,
        "category": str(categoryid),
        "visible": "1" if visible else "0",
        "startdate[day]": str(startdate["day"]),
        "startdate[month]": str(startdate["month"]),
        "startdate[year]": str(startdate["year"]),
        "startdate[hour]": str(startdate["hour"]),
        "startdate[minute]": str(startdate["minute"]),
        "enddate[enabled]": str(enddate["enabled"]),
        "enddate[day]": str(enddate["day"]),
        "enddate[month]": str(enddate["month"]),
        "enddate[year]": str(enddate["year"]),
        "enddate[hour]": str(enddate["hour"]),
        "enddate[minute]": str(enddate["minute"]),
        "idnumber": "",
        "summary_editor[text]": summary,
        "summary_editor[format]": "1",
        "summary_editor[itemid]": str(random.randint(10000000, 99999999)),
        "overviewfiles_filemanager": str(random.randint(10000000, 99999999)),
        "format": "topics",
        "numsections": str(numsections),
        "hiddensections": "1",
        "coursedisplay": "0",
        "lang": "",
        "newsitems": "5",
        "showgrades": "1",
        "showreports": "0",
        "showactivitydates": "1",
        "maxbytes": "0",
        "enablecompletion": "1",
        "showcompletionconditions": "1",
        "groupmode": "0",
        "groupmodeforce": "0",
        "defaultgroupingid": "0",
        "tags": "_qf__force_multiselect_submission",
        "_qf__force_multiselect_submission": "",
        "saveanddisplay": "Save and display",
    }

    headers = {"Content-Type": "application/x-www-form-urlencoded"}

    # Use only /course/edit.php as in the JS example, without category parameter
    url_plain = f"{base_url}/course/edit.php"
    # Important: send data as application/x-www-form-urlencoded, not as a plain dict

    encoded_payload = urllib.parse.urlencode(payload)
    try:
        resp = request_form_post(
            session,
            url_plain,
            data=encoded_payload,
            headers=headers,
            allow_redirects=False,
            raise_for_status=False,
        )
    except MoodleHttpError as e:
        raise MoodleCourseError(f"Failed to create course: {e}") from e

    # Moodle can respond with 303, 302, or even 200 if it doesn't redirect
    # Check if the shortname already exists (typical Moodle error)
    if resp.status_code == 200:
        # Detect duplicate shortname error in English and Spanish
        if (
            ("shortname" in resp.text and "already in use" in resp.text)
            or ("shortname" in resp.text and "is already in use" in resp.text)
            or ("Short name" in resp.text and "already in use" in resp.text)
            or ("The short name" in resp.text and "is already in use" in resp.text)
        ):
            raise MoodleCourseError(
                "Shortname already in use. Please use a unique shortname for the course."
            )
        # Detect if the response is the creation form (course was not created)
        if "<title>Add a new course" in resp.text:
            raise MoodleCourseError(
                "Failed to create course. Moodle returned the course creation form again. Check required fields or permissions."
            )

    if resp.status_code in (303, 302):
        course_id = _redirect_id(
            base_url, resp.headers.get("Location", ""), "course/view.php"
        )
        if course_id:
            return {
                "id": course_id,
                "fullname": fullname,
                "shortname": shortname,
                "categoryid": categoryid,
                "visible": visible,
            }
    elif (
        resp.status_code != 200
        or "course/view.php?id=" not in resp.text
        or "_qf__course_edit_form" in resp.text
    ):
        raise MoodleCourseError(f"Failed to create course. Status: {resp.status_code}")

    # A category URL or a navigation link does not identify a created course.
    for delay in _READ_DELAYS:
        if delay:
            time.sleep(delay)
        created = _by_shortname(session, base_url, sesskey, shortname)
        if created and created.get("id"):
            return created
    raise MoodleCourseError(
        "Could not verify the new course ID. Check Moodle before creating it again."
    )


def _extract_course_edit_form_data(soup: BeautifulSoup) -> Dict[str, Any]:
    """Extract current field values from a Moodle course edit form.

    Scrapes every ``input``, ``textarea``, and ``select`` element of the
    ``course/edit.php`` form so an update can resubmit each field unchanged
    except the ones the caller explicitly wants to change, mirroring the
    fetch-modify-submit pattern used elsewhere in this project for module
    edit forms.

    Args:
        soup: Parsed HTML of the ``course/edit.php`` page.

    Returns:
        Dict[str, Any]: Mapping of form field name to its current value.
        Empty if the course edit form could not be located in ``soup``.
    """
    marker = soup.find("input", attrs={"name": "_qf__course_edit_form"})
    form = marker.find_parent("form") if marker else None
    if form is None:
        return {}

    form_data: Dict[str, Any] = {}
    for field in form.find_all(["input", "textarea", "select"]):
        name = field.get("name")
        if not name or field.get("type") in ("submit", "button", "reset", "file"):
            continue

        if field.name == "textarea":
            form_data[name] = field.text or ""
        elif field.name == "select":
            selected_options = [
                option["value"]
                for option in field.find_all("option", selected=True)
                if option.has_attr("value")
            ]
            if field.has_attr("multiple"):
                if selected_options:
                    form_data[name] = selected_options
            elif selected_options:
                form_data[name] = selected_options[0]
            else:
                first_option = next(
                    (
                        option
                        for option in field.find_all("option")
                        if option.has_attr("value")
                    ),
                    None,
                )
                if first_option:
                    form_data[name] = first_option["value"]
        elif field.get("type") in ("checkbox", "radio"):
            if field.has_attr("checked"):
                form_data[name] = field.get("value", "1")
        else:
            form_data[name] = field.get("value", "")

    return form_data


def update_course_basic(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    courseid: int,
    *,
    fullname: str | None = None,
    categoryid: int | None = None,
) -> Dict[str, Any]:
    """Apply a minimal, safe update to a course's name and/or category.

    Deliberately restricted to ``fullname`` and ``categoryid``: this helper
    fetches the current ``course/edit.php`` form, changes only the fields
    explicitly requested, and resubmits every other field unchanged, so it
    must never touch ``summary``, ``visible``, sections, or modules.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for form calls.
        courseid: ID of the course to update.
        fullname: New full name, or None to leave unchanged.
        categoryid: New category ID, or None to leave unchanged.

    Returns:
        Dict[str, Any]: The updated course dictionary, as looked up via
        ``list_courses`` after the update is applied.

    Raises:
        MoodleCourseError: If the update request fails.
    """
    if fullname is None and categoryid is None:
        courses = list_courses(session, base_url, sesskey=sesskey, course_id=courseid)
        return next((c for c in courses if c.get("id") == courseid), {})

    edit_url = f"{base_url}/course/edit.php?id={courseid}"
    try:
        resp = request_html_get(session, edit_url)
    except MoodleHttpError as e:
        raise MoodleCourseError(
            f"Failed to load course edit form for course {courseid}: {e}"
        )

    soup = BeautifulSoup(resp.text, "lxml")
    form_data = _extract_course_edit_form_data(soup)
    if not form_data:
        raise MoodleCourseError(
            f"Could not find the course edit form for course {courseid}."
        )

    form_data["sesskey"] = sesskey
    if fullname is not None:
        form_data["fullname"] = fullname
    if categoryid is not None:
        form_data["category"] = str(categoryid)

    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    encoded_payload = urllib.parse.urlencode(form_data, doseq=True)
    resp2 = session.post(
        f"{base_url}/course/edit.php",
        data=encoded_payload,
        headers=headers,
        allow_redirects=False,
        timeout=DEFAULT_REQUEST_TIMEOUT,
    )

    if resp2.status_code == 200 and "_qf__course_edit_form" in resp2.text:
        raise MoodleCourseError(
            f"Failed to update course {courseid}. Moodle returned the edit "
            "form again; check required fields or permissions."
        )
    if resp2.status_code not in (200, 302, 303):
        raise MoodleCourseError(
            f"Failed to update course {courseid}. Status: {resp2.status_code}"
        )

    updated_courses = list_courses(
        session, base_url, sesskey=sesskey, course_id=courseid
    )
    updated = next((c for c in updated_courses if c.get("id") == courseid), None)
    if updated is None:
        raise MoodleCourseError(f"Course {courseid} could not be found after updating.")
    return updated


def ensure_course(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    *,
    shortname: str,
    fullname: str,
    category_id: int,
    token: str | None = None,
    update: bool = False,
    batch: CourseBatch | None = None,
    **create_kwargs: Any,
) -> EnsureCourseResult:
    """Ensure a course with the given shortname exists.

    Looks up a course by exact shortname via REST, AJAX or a batch index. If no
    course with that shortname is found, creates one via ``create_course()``.
    If a course is found and ``update`` is False, the existing course is left
    untouched: if ``fullname``/``category_id`` match the request the result is
    ``"reused"``; if they differ the result is ``"conflict"`` (nothing is
    changed, but the caller can inspect ``differences``). If a course is found
    and ``update`` is True, the differing fields among ``fullname``/
    ``category_id`` are updated via ``update_course_basic()`` and the result
    is ``"updated"``.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX/form calls.
        shortname: Unique shortname used to look up an existing course.
        fullname: Desired full name of the course.
        category_id: Desired category ID of the course.
        token: Optional webservice token for targeted course lookup.
        update: If True and a course is found, apply a safe update to
            ``fullname``/``category_id`` instead of leaving it untouched.
        batch: Optional shortname index shared within a provisioning run.
        **create_kwargs: Extra keyword arguments forwarded to
            ``create_course`` when a new course must be created (e.g.
            ``visible``, ``summary``, ``numsections``).

    Returns:
        EnsureCourseResult: Typed result with ``status`` of ``"created"``,
        ``"reused"``, ``"updated"``, or ``"conflict"``.

    Raises:
        MoodleCourseError: If listing, creating, or updating fails.
    """
    existing = (
        batch.lookup(session, base_url, sesskey, token, shortname)
        if batch is not None
        else _by_shortname(session, base_url, sesskey, shortname, token)
    )

    if existing is None:
        created = create_course(
            session,
            base_url,
            sesskey,
            fullname=fullname,
            shortname=shortname,
            categoryid=category_id,
            **create_kwargs,
        )
        if batch is not None:
            batch._courses[shortname] = created
        return EnsureCourseResult(status="created", course=created)

    differences: Dict[str, tuple] = {}
    if existing.get("fullname") != fullname:
        differences["fullname"] = (existing.get("fullname"), fullname)
    if existing.get("categoryid") != category_id:
        differences["categoryid"] = (existing.get("categoryid"), category_id)

    if not differences:
        return EnsureCourseResult(status="reused", course=existing)

    if not update:
        return EnsureCourseResult(
            status="conflict", course=existing, differences=differences
        )

    update_kwargs: Dict[str, Any] = {}
    if "fullname" in differences:
        update_kwargs["fullname"] = fullname
    if "categoryid" in differences:
        update_kwargs["categoryid"] = category_id

    updated_course = update_course_basic(
        session, base_url, sesskey, existing["id"], **update_kwargs
    )
    if batch is not None:
        batch._courses[shortname] = updated_course
    return EnsureCourseResult(status="updated", course=updated_course)


def create_or_update_course(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    *,
    shortname: str,
    fullname: str,
    category_id: int,
    token: str | None = None,
    batch: CourseBatch | None = None,
    **create_kwargs: Any,
) -> EnsureCourseResult:
    """Create a course, or update it if one with the shortname already exists.

    Convenience wrapper over :func:`ensure_course` with ``update=True``: if a
    course with ``shortname`` exists it is updated in place (differing
    ``fullname``/``category_id`` fields are applied) instead of reporting a
    conflict; otherwise a new course is created.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX/form calls.
        shortname: Unique shortname used to look up an existing course.
        fullname: Desired full name of the course.
        category_id: Desired category ID of the course.
        token: Optional webservice token for targeted course lookup.
        batch: Optional shortname index shared within a provisioning run.
        **create_kwargs: Extra keyword arguments forwarded to
            ``create_course`` when a new course must be created.

    Returns:
        EnsureCourseResult: Typed result with ``status`` of ``"created"``,
        ``"reused"``, or ``"updated"``.

    Raises:
        MoodleCourseError: If listing, creating, or updating fails.
    """
    if batch is not None:
        create_kwargs["batch"] = batch
    return ensure_course(
        session,
        base_url,
        sesskey,
        shortname=shortname,
        fullname=fullname,
        category_id=category_id,
        token=token,
        update=True,
        **create_kwargs,
    )


def delete_course(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    courseid: int,
    force: bool = False,
) -> None:
    """Delete a course by ID using the web interface.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX calls.
        courseid: ID of the course to delete.
        force: Whether to skip confirmation and delete directly.

    Raises:
        MoodleCourseError: If the request fails.
        ConfirmationRequired: If ``force`` is ``False``. Callers must catch
            this exception and re-invoke with ``force=True`` after obtaining
            confirmation themselves; this function performs no stdin/stdout
            I/O of its own.
    """
    import re

    url = f"{base_url}/course/delete.php?id={courseid}"
    resp = session.get(url, timeout=DEFAULT_REQUEST_TIMEOUT)
    if resp.status_code != 200:
        raise MoodleCourseError(
            f"Failed to access course delete page. Status: {resp.status_code}"
        )

    # Extract the course name to show in the confirmation
    m_title = re.search(r"<title>([^<]+)</title>", resp.text)
    course_title = m_title.group(1) if m_title else f"ID {courseid}"

    # Find the necessary values in the form
    m_sesskey = re.search(r'name="sesskey"\s+value="([^"]+)"', resp.text)
    m_delete = re.search(r'name="delete"\s+value="([^"]+)"', resp.text)
    confirm_sesskey = m_sesskey.group(1) if m_sesskey else sesskey
    delete_token = m_delete.group(1) if m_delete else None

    if not delete_token:
        raise MoodleCourseError("Could not find delete token in confirmation form.")

    # If not forced, the caller must confirm before we proceed.
    if not force:
        raise ConfirmationRequired(courseid, course_title)

    # Step 2: send the confirmation form
    payload = {
        "id": str(courseid),
        "delete": delete_token,
        "sesskey": confirm_sesskey,
        "confirm": "1",
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    resp2 = session.post(
        f"{base_url}/course/delete.php",
        data=payload,
        headers=headers,
        allow_redirects=True,
        timeout=DEFAULT_REQUEST_TIMEOUT,
    )
    # Consider it a success if there is no error and the confirmation form is not shown again
    if resp2.status_code != 200 or '<form method="post" action="' in resp2.text:
        if "error" in resp2.text.lower():
            raise MoodleCourseError(f"Failed to delete course: {resp2.text[:500]}")
        raise MoodleCourseError(
            "Failed to delete course: Moodle did not confirm deletion."
        )
    # If we get here, it's considered a success


def get_course(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    courseid: int,
    token: str = None,
) -> List[Dict[str, Any]]:
    """Get details for a specific course.

    Attempts the webservice first and falls back to AJAX if necessary.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX calls.
        courseid: Identifier of the course to fetch.
        token: Webservice token (optional).

    Returns:
        List[Dict[str, Any]]: Course contents including sections and modules.

    Raises:
        MoodleCourseError: If both webservice and AJAX requests fail.
    """
    if token:
        try:
            result = webservice_transport.call(
                session,
                base_url,
                "core_course_get_contents",
                token,
                {"courseid": courseid},
            )
            if isinstance(result, list):
                return result
        except TransportError:
            # This operation is read-only and can fall back to the web session.
            pass

    # Fallback to AJAX if there is no token or the token method failed.
    if not sesskey:
        raise MoodleCourseError(
            "Could not get course details. No valid token or sesskey worked."
        )

    url = f"{base_url}/lib/ajax/service.php?sesskey={sesskey}&info=core_courseformat_get_state"
    data = [
        {
            "index": 0,
            "methodname": "core_courseformat_get_state",
            "args": {"courseid": courseid},
        }
    ]
    try:
        result = request_ajax(session, url, data)
        course_state = json.loads(result[0]["data"])
        sections = course_state.get("section", [])
        # Unlike REST, Moodle's format state may expose database IDs as
        # decimal strings. Use the same ID types on both transports.
        modules_by_id = {}
        for module in course_state.get("cm", []):
            module["id"] = int(module["id"])
            modules_by_id[module["id"]] = module
        for section in sections:
            section["id"] = int(section["id"])
            for field in ("number", "section"):
                if field in section:
                    section[field] = int(section[field])
            module_ids = [int(mid) for mid in section.get("cmlist", [])]
            section["modules"] = [
                modules_by_id[mod_id]
                for mod_id in module_ids
                if mod_id in modules_by_id
            ]
            if "cmlist" in section:
                del section["cmlist"]

        return sections
    except (
        MoodleHttpError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
    ) as e:
        raise MoodleCourseError(f"Failed to parse course state from AJAX: {e}") from e


def get_course_with_sections_and_modules(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    courseid: int,
    token: str = None,
    *,
    include_details: bool = True,
) -> Dict[str, Any]:
    """Return full course data with sections and modules.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX calls.
        courseid: Identifier of the course to fetch.
        token: Webservice token (optional).
        include_details: Fetch course name and shortname in addition to sections.

    Returns:
        Dict[str, Any]: Course dictionary with keys ``id``, ``fullname``,
        ``shortname`` and a list of ``sections`` containing their modules.
    """
    # 1. Get the main course structure (sections and modules)
    sections_list = get_course(session, base_url, sesskey, courseid, token=token)

    course_summary: Dict[str, Any] = {"id": courseid, "sections": []}
    if include_details:
        courses = list_courses(
            session, base_url, token=token, sesskey=sesskey, course_id=courseid
        )
        details = next((c for c in courses if c.get("id") == courseid), {})
        course_summary.update(
            fullname=details.get("fullname", "Unknown Course"),
            shortname=details.get("shortname", "N/A"),
        )

    for s in sections_list:
        # The module list can be under "modules" (webservice) or "cmlist" (AJAX)
        modules_raw = s.get("modules", s.get("cmlist", []))

        # Normalize module data to a consistent format
        clean_modules = []
        for m in modules_raw:
            clean_modules.append(
                {
                    "id": m.get("id"),
                    "name": m.get("name"),
                    # AJAX returns a translated label in modname and the
                    # stable plugin identifier in module. REST uses modname.
                    "modname": m.get("module")
                    or m.get("modname", m.get("mod", "unknown")),
                    **({"visible": m["visible"]} if "visible" in m else {}),
                }
            )

        course_summary["sections"].append(
            {
                "id": s.get("id"),
                "section": s.get("section", s.get("number")),
                **({"visible": s["visible"]} if "visible" in s else {}),
                "name": s.get("name") or s.get("rawtitle") or s.get("title"),
                "summary": s.get("summary", ""),
                "modules": clean_modules,
            }
        )

    return course_summary


def list_sections(course_contents: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract a list of sections from course contents.

    Args:
        course_contents: Output from ``get_course``.

    Returns:
        List[Dict[str, Any]]: Each dictionary represents a section.

    Notes:
        This function expects the output of ``get_course``.
    """
    return [
        {
            "id": section.get("id"),
            "section": section.get("section", section.get("number")),
            **({"visible": section["visible"]} if "visible" in section else {}),
            "name": section.get("name"),
            "summary": section.get("summary"),
            "modules": section.get("modules", []),
        }
        for section in course_contents
    ]


__all__ = [
    "MoodleCourseError",
    "CourseBatch",
    "ConfirmationRequired",
    "get_course_context_id",
    "list_courses",
    "create_course",
    "ensure_course",
    "create_or_update_course",
    "update_course_basic",
    "delete_course",
    "get_course",
    "get_course_with_sections_and_modules",
    "list_sections",
]
