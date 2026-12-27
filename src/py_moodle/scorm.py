# src/moodle/scorm.py
"""SCORM module management for ``py-moodle``."""

import time
from typing import Any, Callable, Optional

import requests

from .config import DEFAULT_LARGE_UPLOAD_TIMEOUT
from .course import MoodleCourseError, get_course_context_id
from .draftfile import MoodleDraftFileError, upload_file_to_draft_area
from .module import MoodleModuleError, add_generic_module
from .upload import MoodleUploadError, upload_file_webservice

# Constants for the 'scorm' module
MODULE_NAME = "scorm"


class MoodleScormError(Exception):
    """Exception raised for errors in SCORM operations."""


def add_scorm(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    section_id: int,
    name: str,
    file_path: str,
    intro: str = "",
    visible: int = 1,
    progress_callback: Optional[Callable[[int], None]] = None,
    **kwargs: Any,
) -> int:
    """
    Creates a new SCORM module using the webservice for file upload.

    Args:
        session: Authenticated requests.Session object.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for form submissions.
        course_id: ID of the course where the SCORM will be added.
        section_id: ID of the section where the SCORM will be added.
        name: Name of the SCORM activity.
        file_path: Local path to the SCORM package (.zip).
        intro: Introduction or description for the SCORM activity.
        visible: Visibility of the activity (1 for visible, 0 for hidden).
        progress_callback: Optional callback to report upload progress.
        **kwargs: Additional SCORM-specific settings.

    Returns:
        The new course module ID (cmid) of the created SCORM package.
    """
    token = getattr(session, "webservice_token", None)

    if not token:
        raise MoodleScormError(
            "A webservice token is required for this upload method, but none was provided."
        )

    try:
        package_draft_itemid = upload_file_webservice(
            base_url,
            token,
            file_path,
            DEFAULT_LARGE_UPLOAD_TIMEOUT,
            progress_callback,
        )
    except MoodleUploadError as e:
        raise MoodleScormError(f"Failed to upload SCORM package via webservice: {e}")

    return _create_scorm(
        session,
        base_url,
        sesskey,
        course_id,
        section_id,
        name,
        intro,
        visible,
        package_draft_itemid,
        kwargs,
    )


def add_scorm_ajax(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    section_id: int,
    name: str,
    file_path: str,
    intro: str = "",
    visible: int = 1,
    progress_callback: Optional[Callable[[int], None]] = None,
    **kwargs: Any,
) -> int:
    """
    Creates a new SCORM package module by uploading the file and using the generic module creation function.

    Args:
        session: Authenticated requests.Session object.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for form submissions.
        course_id: The ID of the course to add the SCORM to.
        section_id: The ID of the section to add the SCORM to.
        name: The name of the SCORM activity.
        file_path: The local path to the SCORM .zip file.
        intro: The introduction or description for the SCORM activity.
        visible: Whether the activity is visible (1) or hidden (0).
        **kwargs: Optional overrides for advanced SCORM settings.

    Returns:
        The new course module ID (cmid) of the created SCORM package.
    """
    try:
        course_context_id = get_course_context_id(session, base_url, course_id)
    except MoodleCourseError as exc:
        raise MoodleScormError(f"Could not determine course context: {exc}") from exc

    try:
        package_draft_itemid, _ = upload_file_to_draft_area(
            session=session,
            base_url=base_url,
            sesskey=sesskey,
            course_id=course_id,
            course_context_id=course_context_id,
            file_path=file_path,
            progress_callback=progress_callback,
        )
    except MoodleDraftFileError as e:
        raise MoodleScormError(f"Failed to upload SCORM package: {e}")

    return _create_scorm(
        session,
        base_url,
        sesskey,
        course_id,
        section_id,
        name,
        intro,
        visible,
        package_draft_itemid,
        kwargs,
    )


def _create_scorm(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    section_id: int,
    name: str,
    intro: str,
    visible: int,
    package_draft_itemid: int,
    overrides: dict,
) -> int:
    """Create the activity from a draft uploaded through either transport."""
    # The text editor needs a distinct draft area even within a single millisecond.
    intro_draft_itemid = int(time.time() * 1000)
    if intro_draft_itemid == package_draft_itemid:
        intro_draft_itemid += 1

    specific_payload = {
        "_qf__mod_scorm_mod_form": "1",
        "name": name,
        "introeditor[text]": f"<p>{intro}</p>",
        "introeditor[format]": "1",
        "introeditor[itemid]": str(intro_draft_itemid),
        "packagefile": str(package_draft_itemid),  # Use the upload itemid
        "visible": str(visible),
        # Default settings
        "scormtype": "local",
        "updatefreq": "0",
        "popup": "0",
        "skipview": "0",
        "hidebrowse": "0",
        "hidetoc": "0",
        "nav": "1",
        "grademethod": "1",
        "maxgrade": "100",
        "maxattempt": "0",
        "whatgrade": "0",
        "forcecompleted": "0",
        "masteryoverride": "1",
        "submitbutton": "Save and display",
    }
    specific_payload.update(overrides)

    try:
        return add_generic_module(
            session=session,
            base_url=base_url,
            sesskey=sesskey,
            module_name=MODULE_NAME,
            course_id=course_id,
            section_id=section_id,
            specific_payload=specific_payload,
        )
    except MoodleModuleError as e:
        raise MoodleScormError(
            f"Failed to add SCORM module after successful upload: {e}"
        )


__all__ = ["MoodleScormError", "add_scorm", "add_scorm_ajax"]
