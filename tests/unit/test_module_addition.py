"""Unit tests for generic module creation helpers."""

from __future__ import annotations

from unittest.mock import Mock
from urllib.parse import parse_qs

import pytest
from bs4 import BeautifulSoup

from py_moodle.module import (
    MoodleModuleError,
    _extract_modedit_form_data,
    add_generic_module,
    delete_module,
    get_module_info,
)


class _FakeResponse:
    """Minimal response object for module unit tests."""

    def __init__(self, status_code: int, text: str = ""):
        self.status_code = status_code
        self.text = text

    def raise_for_status(self) -> None:
        """Mimic ``requests.Response.raise_for_status``."""
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeSession:
    """Minimal session object that records add-module requests."""

    def __init__(self, post_response: _FakeResponse):
        self.post_response = post_response
        self.get_calls: list[str] = []
        self.post_calls: list[dict[str, object]] = []

    def get(self, url: str, **kwargs):
        """Return a fixed add-form HTML page."""
        self.get_calls.append(url)
        return _FakeResponse(
            200,
            text="""
            <form id="mform1" action="/course/modedit.php">
                <input type="hidden" name="_qf__mod_assign_mod_form" value="1">
                <input type="hidden" name="gradecat" value="7">
                <input type="text" name="name" value="Old name">
                <textarea name="activityeditor[text]">Old instructions</textarea>
                <input
                    type="checkbox"
                    name="assignsubmission_file_enabled"
                    value="1"
                    checked
                />
                <select name="grade[modgrade_type]">
                    <option value="point" selected>Point</option>
                </select>
            </form>
            """,
        )

    def post(self, url: str, data=None, headers=None, allow_redirects=False, **kwargs):
        """Record the outgoing POST request."""
        self.post_calls.append(
            {
                "url": url,
                "data": data,
                "headers": headers,
                "allow_redirects": allow_redirects,
            }
        )
        return self.post_response


def test_extract_modedit_form_data_preserves_multi_select_values():
    """Multi-select fields should keep all selected values."""
    soup = BeautifulSoup(
        """
        <form id="mform1">
            <select name="tags[]" multiple>
                <option value="alpha" selected>Alpha</option>
                <option value="beta" selected>Beta</option>
                <option value="gamma">Gamma</option>
            </select>
        </form>
        """,
        "lxml",
    )

    form_data = _extract_modedit_form_data(soup.form)

    assert form_data["tags[]"] == ["alpha", "beta"]


def test_add_generic_module_merges_fetched_form_defaults(monkeypatch):
    """Module creation should merge the fetched add form defaults."""
    session = _FakeSession(_FakeResponse(303))
    course_states = iter(
        [
            {"sections": [{"id": 10, "section": 1, "modules": []}]},
            {"sections": [{"id": 10, "section": 1, "modules": [{"id": 98}]}]},
        ]
    )

    monkeypatch.setattr(
        "py_moodle.module._get_module_id_from_name",
        lambda *args, **kwargs: 123,
    )
    monkeypatch.setattr(
        "py_moodle.module.get_course_with_sections_and_modules",
        lambda *args, **kwargs: next(course_states),
    )
    monkeypatch.setattr("py_moodle.module.time.sleep", lambda *_args: None)

    new_cmid = add_generic_module(
        session=session,
        base_url="https://moodle.example.test",
        sesskey="sesskey123",
        module_name="assign",
        course_id=5,
        section_id=10,
        specific_payload={
            "name": "Essay 1",
            "activityeditor[text]": "<p>Write an essay.</p>",
        },
    )

    assert new_cmid == 98
    assert session.get_calls == [
        "https://moodle.example.test/course/modedit.php?add=assign&type=&course=5&section=1&return=0&sr=-1"
    ]

    posted_data = parse_qs(session.post_calls[0]["data"])
    assert posted_data["gradecat"] == ["7"]
    assert posted_data["assignsubmission_file_enabled"] == ["1"]
    assert posted_data["name"] == ["Essay 1"]
    assert posted_data["activityeditor[text]"] == ["<p>Write an essay.</p>"]


@pytest.mark.parametrize("status_code", [200, 400, 404, 500, 502])
def test_add_generic_module_rejects_non_redirect_responses(monkeypatch, status_code):
    """Any non-redirect response should be treated as a failed module creation."""
    session = _FakeSession(
        _FakeResponse(status_code, '<div class="alert-danger">Validation failed</div>')
    )

    monkeypatch.setattr(
        "py_moodle.module._get_module_id_from_name",
        lambda *args, **kwargs: 123,
    )
    monkeypatch.setattr(
        "py_moodle.module.get_course_with_sections_and_modules",
        lambda *args, **kwargs: {"sections": [{"id": 10, "section": 1, "modules": []}]},
    )

    with pytest.raises(MoodleModuleError, match="Validation failed"):
        add_generic_module(
            session=session,
            base_url="https://moodle.example.test",
            sesskey="sesskey123",
            module_name="assign",
            course_id=5,
            section_id=10,
            specific_payload={"name": "Essay 1"},
        )


def _module_states(monkeypatch, location, states):
    """Prepare a single module submission and a sequence of verification reads."""
    response = _FakeResponse(303)
    response.headers = {"Location": location}
    session = _FakeSession(response)
    reads = iter(states)

    def get_state(*args, **kwargs):
        assert kwargs["include_details"] is False
        return {
            "sections": [
                {
                    "id": 10,
                    "section": 1,
                    "modules": [{"id": i, "modname": "assign"} for i in next(reads)],
                }
            ]
        }

    monkeypatch.setattr(
        "py_moodle.module.get_course_with_sections_and_modules", get_state
    )
    return session


def test_module_redirect_does_not_read_again(monkeypatch):
    session = _module_states(monkeypatch, "/mod/assign/view.php?id=29", [[]])
    monkeypatch.setattr(
        "py_moodle.module.time.sleep", lambda _: pytest.fail("unconditional delay")
    )
    assert (
        add_generic_module(
            session,
            "https://moodle.example.test",
            "k",
            "assign",
            1,
            10,
            {},
            module_id=3,
        )
        == 29
    )
    assert len(session.post_calls) == 1


def test_module_visibility_is_polled_only_after_stale_read(monkeypatch):
    session = _module_states(monkeypatch, "/course/view.php?id=1", [[], [], [29]])
    delays = []
    monkeypatch.setattr("py_moodle.module.time.sleep", delays.append)
    assert (
        add_generic_module(
            session,
            "https://moodle.example.test",
            "k",
            "assign",
            1,
            10,
            {},
            module_id=3,
        )
        == 29
    )
    assert len(delays) == 1
    assert len(session.post_calls) == 1


@pytest.mark.parametrize("states", [[[], [29, 30]], [[], [], [], [], []]])
def test_ambiguous_or_missing_module_id_never_repeats_submission(monkeypatch, states):
    session = _module_states(monkeypatch, "/course/view.php?id=1", states)
    monkeypatch.setattr("py_moodle.module.time.sleep", lambda _: None)
    with pytest.raises(MoodleModuleError, match="Could not determine"):
        add_generic_module(
            session,
            "https://moodle.example.test",
            "k",
            "assign",
            1,
            10,
            {},
            module_id=3,
        )
    assert len(session.post_calls) == 1


@pytest.mark.parametrize(
    "module,update,course", [(18, 19, 3), (19, 18, 3), (19, 19, 0), (19, 19, "")]
)
def test_unverified_edit_form_cannot_trigger_deletion(module, update, course):
    session = Mock(spec=["get", "post"], webservice_token=None)
    session.get.return_value = _FakeResponse(
        200,
        f"""
        <form id="mform1" action="/course/modedit.php">
            <input name="update" value="{update}">
            <input name="coursemodule" value="{module}">
            <input name="course" value="{course}">
        </form>
    """,
    )
    with pytest.raises(MoodleModuleError, match="Could not verify module"):
        delete_module(session, "https://moodle.invalid", "key", 19)
    session.post.assert_not_called()


def test_session_module_info_only_exposes_activity_fields():
    session = Mock(spec=["get", "post"], webservice_token=None)
    session.get.return_value = _FakeResponse(
        200,
        """
        <form id="mform1" action="/course/modedit.php">
            <input name="update" value="19">
            <input name="coursemodule" value="19">
            <input name="course" value="5">
            <input name="modulename" value="scorm">
            <input name="name" value="Lab">
            <input name="sesskey" value="private">
            <textarea name="introeditor[text]">Instructions</textarea>
        </form>
    """,
    )
    assert get_module_info(session, "https://moodle.invalid", "key", 19) == {
        "cm": {"id": 19, "course": 5, "modname": "scorm", "name": "Lab"},
        "intro": "Instructions",
    }
    session.post.assert_not_called()
