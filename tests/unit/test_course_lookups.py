"""Regression tests for targeted reads and sequential Moodle provisioning."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from py_moodle import course
from py_moodle.config import DEFAULT_SCRAPE_TIMEOUT
from py_moodle.ensure import ModuleBatch, ensure_folder, ensure_module
from py_moodle.transport import TransportError, TransportUnavailableError

BASE = "https://moodle.example.test/campus"


@pytest.fixture
def session():
    """Authenticated session that must not contact a live Moodle site."""
    result = requests.Session()
    result._moodle_role = "manager"
    result.post = Mock()
    result.get = Mock()
    return result


@pytest.mark.parametrize(
    "location", ["view.php?id=31", f"{BASE}/course/view.php?x=3&id=31"]
)
def test_course_redirect_skips_sleep_and_catalog(monkeypatch, session, location):
    session.post.return_value = SimpleNamespace(
        status_code=303, headers={"Location": location}
    )
    monkeypatch.setattr(course.time, "sleep", lambda _: pytest.fail("unexpected delay"))
    monkeypatch.setattr(
        course, "list_courses", lambda *a, **k: pytest.fail("full catalog")
    )
    result = course.create_course(session, BASE, "key", "Test", "demo", categoryid=8)
    assert result["id"] == 31
    assert result["categoryid"] == 8
    session.post.assert_called_once()


@pytest.mark.parametrize(
    "location",
    [
        "/campus/course/index.php?id=4",
        "https://other.example/course/view.php?id=4",
        "view.php?id=2&id=4",
        "view.php?id=0",
    ],
)
def test_untrusted_or_ambiguous_course_ids_trigger_only_reads(
    session, monkeypatch, location
):
    session.post.return_value = SimpleNamespace(
        status_code=302, headers={"Location": location}
    )
    rows = Mock(side_effect=[[], [{"shortname": "demo", "id": 9}]])
    monkeypatch.setattr(course, "list_courses", rows)
    sleep = Mock()
    monkeypatch.setattr(course.time, "sleep", sleep)
    result = course.create_course(session, BASE, "key", "Test", "demo")
    assert result["id"] == 9
    sleep.assert_called_once()
    session.post.assert_called_once()


def test_unknown_course_id_is_never_reported_as_success(session, monkeypatch):
    session.post.return_value = SimpleNamespace(status_code=303, headers={})
    rows = Mock(return_value=[])
    monkeypatch.setattr(course, "list_courses", rows)
    monkeypatch.setattr(course.time, "sleep", Mock())
    with pytest.raises(course.MoodleCourseError, match="verify"):
        course.create_course(session, BASE, "key", "Test", "demo")
    assert rows.call_count == len(course._READ_DELAYS)
    session.post.assert_called_once()


def test_course_ensure_by_shortname(session, monkeypatch):
    ws = Mock(
        return_value={
            "courses": [
                {"id": 7, "shortname": "demo", "fullname": "Test", "categoryid": 1}
            ]
        }
    )
    monkeypatch.setattr(course.webservice_transport, "call", ws)
    result = course.ensure_course(
        session,
        BASE,
        "key",
        shortname="demo",
        fullname="Test",
        category_id=1,
        token="token",
    )
    assert result.status == "reused"
    ws.assert_called_once_with(
        session,
        BASE,
        "core_course_get_courses_by_field",
        "token",
        {"field": "shortname", "value": "demo"},
    )


def test_course_lookup_error_never_creates(session, monkeypatch):
    ws = Mock(side_effect=TransportError("timeout"))
    monkeypatch.setattr(course.webservice_transport, "call", ws)
    with pytest.raises(course.MoodleCourseError, match="timeout"):
        course.ensure_course(
            session,
            BASE,
            "key",
            shortname="demo",
            fullname="Test",
            category_id=1,
            token="token",
        )
    session.post.assert_not_called()


def test_details_use_id_filter_on_both_transports(session, monkeypatch):
    ws = Mock(side_effect=TransportUnavailableError("invalid token"))
    ajax = Mock(return_value=[{"id": 3, "fullname": "Test"}])
    monkeypatch.setattr(course.webservice_transport, "call", ws)
    monkeypatch.setattr(course.ajax_transport, "call", ajax)
    monkeypatch.setattr(course, "get_course", Mock(return_value=[]))
    result = course.get_course_with_sections_and_modules(
        session, BASE, "key", 3, token="token"
    )
    assert result["fullname"] == "Test"
    assert ws.call_args.args[-1] == {"options[ids][0]": 3}
    assert ajax.call_args.args[-1] == {"options": {"ids": [3]}}


def test_session_only_section_visibility_and_module_name(monkeypatch, session):
    raw = {
        "id": 5,
        "number": 2,
        "visible": False,
        "rawtitle": "Week 2",
        "modules": [{"id": 22, "modname": "Carpeta", "module": "folder", "visible": 0}],
    }
    monkeypatch.setattr(course, "get_course", Mock(return_value=[raw]))
    result = course.get_course_with_sections_and_modules(
        session, BASE, "key", 3, include_details=False
    )
    section = result["sections"][0]
    assert section["section"] == 2 and section["name"] == "Week 2"
    assert section["visible"] is False
    assert section["modules"][0]["modname"] == "folder"
    assert section["modules"][0]["visible"] == 0
    session.post.assert_not_called()


def test_batch_courses_are_indexed_once_and_track_writes(session, monkeypatch):
    read = Mock(return_value=[])
    monkeypatch.setattr(course, "list_courses", read)
    session.post.return_value = SimpleNamespace(
        status_code=303, headers={"Location": "view.php?id=5"}
    )
    kwargs = dict(
        shortname="demo", fullname="Test", category_id=1, batch=course.CourseBatch()
    )
    assert course.ensure_course(session, BASE, "key", **kwargs).status == "created"
    assert course.ensure_course(session, BASE, "key", **kwargs).status == "reused"
    monkeypatch.setattr(
        course,
        "update_course_basic",
        Mock(
            return_value={
                "id": 5,
                "shortname": "demo",
                "fullname": "Next",
                "categoryid": 1,
            }
        ),
    )
    kwargs["fullname"] = "Next"
    assert (
        course.create_or_update_course(session, BASE, "key", **kwargs).status
        == "updated"
    )
    assert course.ensure_course(session, BASE, "key", **kwargs).status == "reused"
    with pytest.raises(ValueError, match="CourseBatch"):
        course.ensure_course(object(), BASE, "key", **kwargs)
    read.assert_called_once()
    session.post.assert_called_once()


def test_module_batch_allows_repeated_names_across_sections(session, monkeypatch):
    read = Mock(
        return_value={
            "sections": [
                {
                    "id": 2,
                    "modules": [{"id": 20, "name": "Notes", "modname": "folder"}],
                },
                {"id": 3, "modules": []},
            ]
        }
    )
    monkeypatch.setattr(course, "get_course_with_sections_and_modules", read)
    add = Mock(return_value=30)
    monkeypatch.setattr("py_moodle.folder.add_folder", add)
    kwargs = dict(name="Notes", files_itemid=10, batch=ModuleBatch())
    assert ensure_folder(session, BASE, "key", 1, 3, **kwargs).cmid == 20
    kwargs["scope"] = "section"
    created = ensure_folder(session, BASE, "key", 1, 3, **kwargs)
    assert created.status == "created" and created.cmid == 30
    assert ensure_folder(session, BASE, "key", 1, 3, **kwargs).cmid == 30
    assert ensure_folder(session, BASE, "key", 1, 2, **kwargs).cmid == 20
    with pytest.raises(ValueError, match="ModuleBatch"):
        ensure_folder(session, BASE, "key", 2, 3, **kwargs)
    read.assert_called_once_with(
        session, BASE, "key", 1, token=None, include_details=False
    )
    add.assert_called_once()


def test_invalid_scope_never_mutates(session):
    create = Mock()
    with pytest.raises(ValueError, match="scope"):
        ensure_module(
            session,
            BASE,
            "key",
            1,
            2,
            name="Notes",
            modname="folder",
            scope="site",
            create_fn=create,
        )
    create.assert_not_called()


@pytest.mark.parametrize(
    "text", ['<input name="contextid" value="101">', '{"courseContextId":101}']
)
def test_context_lookup_reads_once_with_timeout(session, text):
    session.get.return_value = SimpleNamespace(text=text, status_code=200)
    assert course.get_course_context_id(session, BASE, 7) == 101
    session.get.assert_called_once()
    assert session.get.call_args.kwargs["timeout"] == DEFAULT_SCRAPE_TIMEOUT


def test_ajax_ids_match_rest_ids(monkeypatch, session):
    """Looking up a module by the integer ID returned from modedit must work."""
    import json

    state = {
        "section": [{"id": "23", "section": "1", "cmlist": [81]}],
        "cm": [
            {
                "id": "81",
                "name": "Exercise",
                "module": "scorm",
                "modname": "SCORM package",
            }
        ],
    }
    monkeypatch.setattr(
        course, "request_ajax", Mock(return_value=[{"data": json.dumps(state)}])
    )
    data = course.get_course_with_sections_and_modules(
        session, BASE, "key", 7, include_details=False
    )
    section = data["sections"][0]
    assert section["id"] == 23 and section["section"] == 1
    assert section["modules"] == [{"id": 81, "name": "Exercise", "modname": "scorm"}]
