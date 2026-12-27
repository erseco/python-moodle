"""Plan and apply additive Moodle course manifests without deleting content."""

from __future__ import annotations

import csv
import json
import secrets
from pathlib import Path
from typing import Any
from zipfile import ZipFile, is_zipfile

import yaml

from .course import (
    CourseBatch,
    ensure_course,
    get_course_with_sections_and_modules,
    list_courses,
)
from .enrolments import enrol_user
from .ensure import (
    ModuleBatch,
    ensure_folder,
    ensure_label,
    ensure_module,
    ensure_resource,
    ensure_section,
)
from .scorm import add_scorm, add_scorm_ajax
from .session import MoodleSession
from .user import list_course_users


def _check_keys(row: dict, required: set, optional=()) -> None:
    if (
        not isinstance(row, dict)
        or not required.issubset(row)
        or set(row).difference(required, optional)
    ):
        raise ValueError(
            f"Expected fields {sorted(required)} and optional {sorted(optional)}."
        )


def _name(value: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(
            "Names must be non-empty strings without surrounding whitespace."
        )
    return value


def _id(value: Any) -> int:
    if not str(value).isdecimal() or int(value) < 1:
        raise ValueError("Moodle IDs must be positive integers.")
    return int(value)


def _unique(items: list, *keys: str) -> None:
    if not isinstance(items, list):
        raise ValueError("Expected a list of objects.")
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Expected an object for each list item.")
        key = tuple(str(item.get(k)) for k in keys)
        if key in seen:
            raise ValueError(f"Duplicate entry for {', '.join(keys)}.")
        seen.add(key)


def _module(item: dict, root: Path) -> dict:
    kind = item.get("type")
    required = {
        "label": {"html"},
        "folder": set(),
        "resource": {"file"},
        "scorm": {"file"},
    }
    if not isinstance(kind, str) or kind not in required:
        raise ValueError("Choose label, folder, resource or scorm.")
    _check_keys(item, {"type", "name"} | required[kind])
    result = {"type": kind, "name": _name(item["name"])}
    if kind == "label":
        if not isinstance(item["html"], str) or not item["html"].strip():
            raise ValueError("A label requires HTML content.")
        result["html"] = item["html"]
    if "file" in item:
        relative = Path(_name(item["file"]))
        path = (root / relative).resolve()
        if (
            relative.is_absolute()
            or not path.is_relative_to(root)
            or not path.is_file()
            or any(part.startswith(".") for part in path.relative_to(root).parts)
        ):
            raise ValueError(
                "Use an existing, non-hidden file below the manifest directory."
            )
        if kind == "scorm":
            if not is_zipfile(path):
                raise ValueError("SCORM requires a ZIP package.")
            with ZipFile(path) as archive:
                if "imsmanifest.xml" not in archive.namelist():
                    raise ValueError(
                        "The SCORM package needs imsmanifest.xml at its root."
                    )
        result["file"] = str(path)
    return result


def read_manifest(path: Path) -> list[dict]:
    """Validate all courses and local files before making any Moodle requests."""
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        if path.suffix.lower() == ".csv":
            reader = csv.DictReader(stream)
            if sorted(reader.fieldnames or []) != ["category", "fullname", "shortname"]:
                raise ValueError("CSV headers must be shortname,fullname,category.")
            courses = list(reader)
        else:
            try:
                data = (
                    json.load(stream)
                    if path.suffix.lower() == ".json"
                    else yaml.safe_load(stream)
                )
            except (ValueError, yaml.YAMLError) as exc:
                raise ValueError("Invalid JSON or YAML manifest.") from exc
            if isinstance(data, dict) and set(data) == {"course"}:
                courses = [data["course"]]
            else:
                _check_keys(data, {"courses"})
                courses = data["courses"]
    if not courses:
        raise ValueError("Provide at least one course.")
    _unique(courses, "shortname")
    result = []
    for row in courses:
        _check_keys(
            row, {"shortname", "fullname", "category"}, {"sections", "enrolments"}
        )
        course = {
            "shortname": _name(row["shortname"]),
            "fullname": _name(row["fullname"]),
            "category_id": _id(row["category"]),
            "sections": [],
            "enrolments": [],
        }
        sections = row.get("sections", [])
        _unique(sections, "name")
        for section in sections:
            _check_keys(section, {"name"}, {"modules"})
            modules = section.get("modules", [])
            _unique(modules, "type", "name")
            course["sections"].append(
                {
                    "name": _name(section["name"]),
                    "modules": [
                        _module(item, path.resolve().parent) for item in modules
                    ],
                }
            )
        enrolments = row.get("enrolments", [])
        if not isinstance(enrolments, list):
            raise ValueError("Enrolments must be a list.")
        for entry in enrolments:
            _check_keys(entry, {"user_id", "role_id"})
            course["enrolments"].append(
                {key: _id(value) for key, value in entry.items()}
            )
        _unique(course["enrolments"], "user_id")
        result.append(course)
    return result


def ensure_content(
    ms: MoodleSession,
    course_id: int,
    section_id: int,
    item: dict,
    batch: ModuleBatch | None = None,
):
    """Reuse a named activity only within its requested section."""
    args = (ms.session, ms.settings.url, ms.sesskey, course_id, section_id)
    options = dict(name=item["name"], scope="section", batch=batch, token=ms.token)
    kind = item["type"]
    if kind == "label":
        return ensure_label(*args, html=item["html"], **options)
    if kind == "resource":
        return ensure_resource(*args, file_path=item["file"], **options)
    if kind == "folder":
        return ensure_folder(
            *args, files_itemid=secrets.randbelow(999999999) + 1, **options
        )
    if kind != "scorm":
        raise ValueError("Unsupported module type.")
    upload = add_scorm if ms.token else add_scorm_ajax
    return ensure_module(
        *args,
        modname="scorm",
        create_fn=lambda: upload(*args, name=item["name"], file_path=item["file"]),
        **options,
    )


def _matches(items, **values):
    matches = [
        item for item in items if all(item.get(k) == v for k, v in values.items())
    ]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous Moodle match for {values}.")
    return matches[0] if matches else {}


def _plan(ms: MoodleSession, courses: list[dict], batch: CourseBatch) -> list[dict]:
    args = ms.session, ms.settings.url, ms.sesskey
    actions = []
    for spec in courses:
        key = spec["shortname"]
        current = batch.lookup(*args, ms.token, key)
        cid = current["id"] if current else None
        if current and (
            current.get("fullname") != spec["fullname"]
            or current.get("categoryid") != spec["category_id"]
        ):
            raise ValueError(f"Existing course {key} has a different name or category.")
        actions.append(
            {
                "course": key,
                "item": "course",
                "name": key,
                "action": "reuse" if cid else "create",
            }
        )
        sections = []
        if cid and spec["sections"]:
            sections = get_course_with_sections_and_modules(
                *args, cid, token=ms.token, include_details=False
            )["sections"]
        for section in spec["sections"]:
            existing = _matches(sections, name=section["name"])
            if (
                current
                and not existing
                and current.get("format") not in ("topics", "weeks")
            ):
                raise ValueError(
                    f"Creating a new section in {key} requires topics or weeks."
                )
            actions.append(
                {
                    "course": key,
                    "item": "section",
                    "name": section["name"],
                    "action": "reuse" if existing else "create",
                }
            )
            for item in section["modules"]:
                found = _matches(
                    existing.get("modules", []), name=item["name"], modname=item["type"]
                )
                actions.append(
                    {
                        "course": key,
                        "item": item["type"],
                        "name": section["name"] + " / " + item["name"],
                        "action": "reuse" if found else "create",
                    }
                )
        if spec["enrolments"]:
            if not ms.token:
                raise ValueError("Enrolment manifests require a webservice token.")
            users = (
                list_course_users(ms.session, ms.settings.url, ms.token, cid)
                if cid
                else []
            )
            for entry in spec["enrolments"]:
                user = _matches(users, id=entry["user_id"])
                if user and not any(
                    role.get("roleid") == entry["role_id"]
                    for role in user.get("roles", [])
                ):
                    raise ValueError(
                        f"User {entry['user_id']} already has a different enrolment in {key}."
                    )
                actions.append(
                    {
                        "course": key,
                        "item": "enrolment",
                        "name": str(entry["user_id"]),
                        "action": "reuse" if user else "create",
                    }
                )
    return actions


def provision(ms: MoodleSession, path: Path, *, apply: bool = False) -> list[dict]:
    """Read the entire plan first. Apply only missing entities, never remove or replace."""
    courses = read_manifest(path)
    batch = CourseBatch()
    actions = _plan(ms, courses, batch)
    if not apply:
        return actions
    args = ms.session, ms.settings.url, ms.sesskey
    rows = iter(actions)
    for spec in courses:
        result = ensure_course(
            *args,
            shortname=spec["shortname"],
            fullname=spec["fullname"],
            category_id=spec["category_id"],
            batch=batch,
            token=ms.token,
            **({"numsections": 0} if spec["sections"] else {}),
        )
        if result.status == "conflict" or not result.course.get("id"):
            raise ValueError(f"Cannot confirm course {spec['shortname']}.")
        cid = result.course["id"]
        next(rows)["action"] = result.status
        modules = ModuleBatch()
        for section in spec["sections"]:
            target = ensure_section(*args, cid, name=section["name"], token=ms.token)
            next(rows)["action"] = target.status
            for item in section["modules"]:
                status = ensure_content(ms, cid, target.section["id"], item, modules)
                next(rows)["action"] = status.status
        for entry in spec["enrolments"]:
            row = next(rows)
            if row["action"] == "create":
                enrol_user(ms.session, ms.settings.url, ms.token, cid, **entry)
                row["action"] = "created"
            else:
                row["action"] = "reused"
    return actions


def export_outline(ms: MoodleSession, course_id: int) -> dict:
    """Export a portable course and section skeleton without user data or files."""
    courses = list_courses(
        ms.session,
        ms.settings.url,
        token=ms.token,
        sesskey=ms.sesskey,
        course_id=course_id,
    )
    course = _matches(courses, id=course_id)
    if not course:
        raise ValueError("Course unavailable.")
    data = get_course_with_sections_and_modules(
        ms.session,
        ms.settings.url,
        ms.sesskey,
        course_id,
        token=ms.token,
        include_details=False,
    )
    sections = [
        {"name": s["name"]}
        for s in data["sections"]
        if s.get("name") and str(s.get("section")) != "0"
    ]
    _unique(sections, "name")
    return {
        "course": {
            "shortname": course["shortname"],
            "fullname": course["fullname"],
            "category": course["categoryid"],
            "sections": sections,
        }
    }
