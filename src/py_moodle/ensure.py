"""Idempotent ensure-style provisioning helpers for Moodle content.

This module extends the ``ensure_course`` pattern (see
:mod:`py_moodle.course`) to sections and content modules. Every helper is
*idempotent*: it first looks up an existing object by its human-readable
natural key and only creates a new one when nothing matches, mirroring how
``ensure_course`` keys on ``shortname``.

The idempotency keys are:

* :func:`ensure_module` (and its wrappers): ``(name, modname)`` within the
  course or, with scope="section", within one specific section.
* :func:`ensure_section`: the section ``name`` within the course.

These helpers only ever *create or reuse*; they never delete or reconcile
away extra objects. The heavy lookup
(``get_course_with_sections_and_modules``) and the mutating primitives
(``add_label``/``add_resource``/``add_folder``/``create_section``) are imported
lazily inside the functions to avoid import cycles and to keep the module easy
to test with monkeypatching.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, Literal, Optional

import requests

from .http import MoodleHttpError, request_ajax
from .section import MoodleSectionError

EnsureModuleStatus = Literal["created", "reused"]
EnsureSectionStatus = Literal["created", "reused"]


@dataclass
class EnsureModuleResult:
    """Outcome of an :func:`ensure_module` call.

    Attributes:
        status: ``"created"`` when a new module was created, ``"reused"``
            when an existing module matched the ``(name, modname)`` key.
        cmid: The course module ID of the resulting module.
        module: The matched module dictionary when ``status == "reused"``,
            or ``None`` when a new module was created.
    """

    status: EnsureModuleStatus
    cmid: int
    module: Optional[Dict[str, Any]] = None


@dataclass
class EnsureSectionResult:
    """Outcome of an :func:`ensure_section` call.

    Attributes:
        status: ``"created"`` when a new section was created and renamed,
            ``"reused"`` when an existing section matched by ``name``.
        section: The resulting section dictionary. When ``status ==
            "reused"`` this is the section as returned by
            ``get_course_with_sections_and_modules``; when ``status ==
            "created"`` it is a minimal ``{"id": ..., "name": ...}`` mapping.
    """

    status: EnsureSectionStatus
    section: Dict[str, Any]


class ModuleBatch:
    """Lazy module index for a single course in a sequential provisioning run.

    Reuse one instance across ensure calls. Created modules enter the index
    immediately. Discard the batch after external edits or a change of identity.
    """

    def __init__(self) -> None:
        self._session = None
        self._course = None
        self._modules: dict[tuple, dict] = {}

    def _index(self, section_id, module):
        """Keep the original first match for both lookup scopes."""
        key = (module.get("name"), module.get("modname"))
        self._modules.setdefault((None, *key), module)
        self._modules.setdefault((str(section_id), *key), module)

    def _load(self, session, base_url, sesskey, course_id, token):
        """Fetch just the sections once and guard against cross-course reuse."""
        from py_moodle.course import get_course_with_sections_and_modules

        if self._session is None:
            course = get_course_with_sections_and_modules(
                session,
                base_url,
                sesskey,
                course_id,
                token=token,
                include_details=False,
            )
            for section in course.get("sections", []):
                for module in section.get("modules", []):
                    self._index(section.get("id"), module)
            self._session = session
            self._course = (base_url, course_id)
        if session is not self._session or self._course != (base_url, course_id):
            raise ValueError(
                "Use a new ModuleBatch for each Moodle session and course."
            )


def ensure_module(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    section_id: int,
    *,
    name: str,
    modname: str,
    create_fn: Callable[[], int],
    token: Optional[str] = None,
    scope: Literal["course", "section"] = "course",
    batch: ModuleBatch | None = None,
) -> EnsureModuleResult:
    """Ensure a module with the given name and type exists in the course.

    Scans every section of the course for a module whose ``name`` and
    ``modname`` both match. If found, the module is reused and ``create_fn``
    is never called. Otherwise ``create_fn`` is invoked exactly once (it must
    create the module and return its ``cmid``) and the result is ``created``.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX/form calls.
        course_id: ID of the course to search within.
        section_id: Section used for creation and optionally for lookup.
        name: Human-readable module name used as part of the idempotency key.
        modname: Moodle module type (e.g. ``"label"``) used as part of the
            idempotency key.
        create_fn: Zero-argument callable that creates the module and returns
            its ``cmid``. Only called when no existing module matches.
        token: Optional webservice token forwarded to the course lookup.
        scope: Match by course (default) or limit matches to the target section.
        batch: Optional module index shared for one course provisioning run.

    Returns:
        EnsureModuleResult: Typed result with ``status`` of ``"created"`` or
        ``"reused"``.
    """
    if scope not in ("course", "section"):
        raise ValueError("scope must be either 'course' or 'section'.")
    index = batch if batch is not None else ModuleBatch()
    index._load(session, base_url, sesskey, course_id, token)
    key = (str(section_id) if scope == "section" else None, name, modname)
    module = index._modules.get(key)
    if module is not None:
        return EnsureModuleResult(status="reused", cmid=module["id"], module=module)

    cmid = create_fn()
    index._index(section_id, {"id": cmid, "name": name, "modname": modname})
    return EnsureModuleResult(status="created", cmid=cmid, module=None)


def ensure_label(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    section_id: int,
    *,
    name: str,
    html: str,
    visible: int = 1,
    token: Optional[str] = None,
    scope: Literal["course", "section"] = "course",
    batch: ModuleBatch | None = None,
) -> EnsureModuleResult:
    """Ensure a ``label`` module with the given name exists.

    Thin wrapper over :func:`ensure_module` binding ``modname="label"`` and
    delegating creation to :func:`py_moodle.label.add_label`.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX/form calls.
        course_id: ID of the course.
        section_id: ID of the section to create the label in when missing.
        name: Label name (idempotency key together with the module type).
        html: HTML content of the label.
        visible: Whether the label is visible (``1``) or hidden (``0``).
        token: Optional webservice token forwarded to the course lookup.
        scope: Match by course (default) or limit matches to the target section.
        batch: Optional module index shared for one course provisioning run.

    Returns:
        EnsureModuleResult: Result of the create-or-reuse operation.
    """

    def create_fn() -> int:
        from py_moodle.label import add_label

        return add_label(
            session,
            base_url,
            sesskey,
            course_id,
            section_id,
            html,
            name=name,
            visible=visible,
        )

    return ensure_module(
        session,
        base_url,
        sesskey,
        course_id,
        section_id,
        name=name,
        modname="label",
        create_fn=create_fn,
        token=token,
        scope=scope,
        batch=batch,
    )


def ensure_resource(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    section_id: int,
    *,
    name: str,
    file_path: str,
    intro: str = "",
    visible: int = 1,
    token: Optional[str] = None,
    scope: Literal["course", "section"] = "course",
    batch: ModuleBatch | None = None,
) -> EnsureModuleResult:
    """Ensure a ``resource`` (single-file) module with the given name exists.

    Thin wrapper over :func:`ensure_module` binding ``modname="resource"`` and
    delegating creation to :func:`py_moodle.resource.add_resource`.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX/form calls.
        course_id: ID of the course.
        section_id: ID of the section to create the resource in when missing.
        name: Resource name (idempotency key together with the module type).
        file_path: Local path to the file to upload when creating.
        intro: Optional HTML introduction for the resource.
        visible: Whether the resource is visible (``1``) or hidden (``0``).
        token: Optional webservice token forwarded to the course lookup.
        scope: Match by course (default) or limit matches to the target section.
        batch: Optional module index shared for one course provisioning run.

    Returns:
        EnsureModuleResult: Result of the create-or-reuse operation.
    """

    def create_fn() -> int:
        from py_moodle.resource import add_resource

        return add_resource(
            session,
            base_url,
            sesskey,
            course_id,
            section_id,
            name,
            file_path,
            intro=intro,
            visible=visible,
        )

    return ensure_module(
        session,
        base_url,
        sesskey,
        course_id,
        section_id,
        name=name,
        modname="resource",
        create_fn=create_fn,
        token=token,
        scope=scope,
        batch=batch,
    )


def ensure_folder(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    section_id: int,
    *,
    name: str,
    files_itemid: int,
    intro_html: str = "",
    visible: int = 1,
    token: Optional[str] = None,
    scope: Literal["course", "section"] = "course",
    batch: ModuleBatch | None = None,
) -> EnsureModuleResult:
    """Ensure a ``folder`` module with the given name exists.

    Thin wrapper over :func:`ensure_module` binding ``modname="folder"`` and
    delegating creation to :func:`py_moodle.folder.add_folder`.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX/form calls.
        course_id: ID of the course.
        section_id: ID of the section to create the folder in when missing.
        name: Folder name (idempotency key together with the module type).
        files_itemid: Draft-area itemid holding the folder's files.
        intro_html: Optional HTML introduction for the folder.
        visible: Whether the folder is visible (``1``) or hidden (``0``).
        token: Optional webservice token forwarded to the course lookup.
        scope: Match by course (default) or limit matches to the target section.
        batch: Optional module index shared for one course provisioning run.

    Returns:
        EnsureModuleResult: Result of the create-or-reuse operation.
    """

    def create_fn() -> int:
        from py_moodle.folder import add_folder

        return add_folder(
            session,
            base_url,
            sesskey,
            course_id,
            section_id,
            name,
            files_itemid,
            intro_html=intro_html,
            visible=visible,
        )

    return ensure_module(
        session,
        base_url,
        sesskey,
        course_id,
        section_id,
        name=name,
        modname="folder",
        create_fn=create_fn,
        token=token,
        scope=scope,
        batch=batch,
    )


def _rename_section(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    section_id: int,
    name: str,
    course_format: str,
) -> bool:
    """Rename a course section via the ``inplace_editable`` AJAX endpoint.

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for the AJAX call.
        section_id: ID of the section to rename.
        name: New name for the section.
        course_format: Moodle course format responsible for the rename.

    Returns:
        bool: ``True`` when Moodle confirms the rename.

    Raises:
        MoodleSectionError: If the AJAX call fails or returns an error.

    Note:
        Section renaming is served by the active course format's
        ``inplace_editable`` handler. This helper targets the standard
        ``sectionname`` item type provided by Moodle's built-in
        topics/weeks formats (the default for courses created through this
        library); custom course formats that do not implement it are not
        supported.
    """
    ajax_url = (
        f"{base_url}/lib/ajax/service.php?sesskey={sesskey}"
        "&info=core_update_inplace_editable"
    )
    payload = [
        {
            "index": 0,
            "methodname": "core_update_inplace_editable",
            "args": {
                "component": f"format_{course_format}",
                "itemtype": "sectionname",
                "itemid": str(section_id),
                "value": name,
            },
        }
    ]
    try:
        result = request_ajax(session, ajax_url, payload)
    except MoodleHttpError as exc:
        raise MoodleSectionError(
            f"Failed to communicate with Moodle to rename section: {exc}"
        )

    if result and isinstance(result, list) and result[0].get("error") is False:
        return True

    error_details = "Unknown AJAX error"
    if result and isinstance(result, list):
        error_details = result[0].get("exception", {}).get("message", error_details)
    raise MoodleSectionError(f"Error renaming section: {error_details}")


def ensure_section(
    session: requests.Session,
    base_url: str,
    sesskey: str,
    course_id: int,
    *,
    name: str,
    token: Optional[str] = None,
) -> EnsureSectionResult:
    """Ensure a section with the given name exists in the course.

    Looks up an existing section by ``name`` via
    ``get_course_with_sections_and_modules``. If found, it is reused. Otherwise
    a new section is created with ``create_section`` and then renamed to
    ``name`` (see :func:`_rename_section` for the renaming mechanism and its
    limitations).

    Args:
        session: Authenticated requests session.
        base_url: Base URL of the Moodle instance.
        sesskey: Session key for AJAX/form calls.
        course_id: ID of the course.
        name: Section name used as the idempotency key.
        token: Optional webservice token forwarded to the course lookup.

    Returns:
        EnsureSectionResult: Typed result with ``status`` of ``"created"`` or
        ``"reused"``.
    """
    from py_moodle.course import get_course_with_sections_and_modules, list_courses
    from py_moodle.section import create_section

    course = get_course_with_sections_and_modules(
        session, base_url, sesskey, course_id, token=token, include_details=False
    )
    for section in course.get("sections", []):
        if section.get("name") == name:
            return EnsureSectionResult(status="reused", section=section)

    # Each Moodle format callback verifies the owning course's format.
    # Check before creating anything so an unsupported format cannot leave
    # a new, unnamed section behind.
    details = list_courses(
        session, base_url, token=token, sesskey=sesskey, course_id=course_id
    )
    course_format = next(
        (row.get("format") for row in details if row.get("id") == course_id), None
    )
    if course_format not in ("topics", "weeks"):
        raise MoodleSectionError(
            "Creating named sections requires a topics or weeks course."
        )
    created = create_section(session, base_url, sesskey, course_id)
    section_id = created.get("fields", {}).get("id")
    if not section_id:
        raise MoodleSectionError("Moodle did not return the new section ID.")
    _rename_section(session, base_url, sesskey, section_id, name, course_format)
    return EnsureSectionResult(
        status="created", section={"id": section_id, "name": name}
    )


__all__ = [
    "EnsureModuleResult",
    "ModuleBatch",
    "EnsureSectionResult",
    "ensure_module",
    "ensure_label",
    "ensure_resource",
    "ensure_folder",
    "ensure_section",
]
