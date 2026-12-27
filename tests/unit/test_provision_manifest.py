"""Regression tests for the manifest and CLI contracts."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
import yaml
from typer.testing import CliRunner

from py_moodle import course
from py_moodle import provision as p
from py_moodle.cli import app
from py_moodle.session import MoodleSession

BASE = {"shortname": "lab", "fullname": "Lab", "category": 1}
EXISTING = dict(id=45, shortname="lab", fullname="Lab", categoryid=1, format="topics")


@pytest.fixture
def ms(monkeypatch):
    session = SimpleNamespace(
        session=object(),
        settings=SimpleNamespace(url="https://invalid.example"),
        token="mock",
        sesskey="key",
    )
    monkeypatch.setattr(MoodleSession, "get", lambda env: session)
    return session


@pytest.fixture
def manifest(tmp_path):
    def write(**kwargs):
        path = tmp_path / "course.yml"
        path.write_text(
            yaml.safe_dump({"course": {**BASE, **kwargs}}), encoding="utf-8"
        )
        return path

    return write


def test_preview_is_read_only_and_export_roundtrip(manifest, ms, monkeypatch):
    path = manifest(
        sections=[
            {
                "name": "Intro",
                "modules": [{"type": "label", "name": "Welcome", "html": "Hello"}],
            }
        ]
    )
    monkeypatch.setattr(course, "list_courses", Mock(return_value=[EXISTING]))
    monkeypatch.setattr(p, "list_courses", Mock(return_value=[EXISTING]))
    monkeypatch.setattr(p, "ensure_course", Mock(side_effect=AssertionError))
    monkeypatch.setattr(
        p,
        "get_course_with_sections_and_modules",
        Mock(
            return_value={
                "sections": [
                    {"name": "General", "section": 0},
                    {
                        "id": 9,
                        "name": "Intro",
                        "section": 1,
                        "modules": [{"modname": "label", "name": "Welcome"}],
                    },
                ]
            }
        ),
    )
    runner = CliRunner()
    result = runner.invoke(app, ["plan", str(path), "--output", "json"])
    assert result.exit_code == 0, result.output
    assert [r["action"] for r in json.loads(result.stdout)] == ["reuse"] * 3
    outline = runner.invoke(app, ["export", "45"])
    assert outline.exit_code == 0, outline.output
    path.write_text(outline.stdout, encoding="utf-8")
    assert p.read_manifest(path)[0]["sections"] == [{"name": "Intro", "modules": []}]


def test_batch_uses_one_catalog_and_checks_all_conflicts_before_writing(
    ms, tmp_path, monkeypatch
):
    path = tmp_path / "courses.csv"
    path.write_text("shortname,fullname,category\nnew,New,1\nlab,Other,1\n")
    lookup = Mock(return_value=[EXISTING])
    create = Mock(return_value={"id": 5})
    monkeypatch.setattr(course, "list_courses", lookup)
    monkeypatch.setattr(course, "create_course", create)
    with pytest.raises(ValueError, match="different name"):
        p.provision(ms, path, apply=True)
    create.assert_not_called()
    path.write_text("shortname,fullname,category\nnew,New,1\nlab,Lab,1\n")
    lookup.reset_mock()
    assert [r["action"] for r in p.provision(ms, path, apply=True)] == [
        "created",
        "reused",
    ]
    lookup.assert_called_once()
    create.assert_called_once()


def test_enrolment_reuse_and_conflict(ms, manifest, monkeypatch):
    path = manifest(enrolments=[{"user_id": 42, "role_id": 5}])
    monkeypatch.setattr(course, "list_courses", Mock(return_value=[EXISTING]))
    users = Mock(return_value=[{"id": 42, "roles": [{"roleid": 5}]}])
    monkeypatch.setattr(p, "list_course_users", users)
    enrol = Mock()
    monkeypatch.setattr(p, "enrol_user", enrol)
    assert p.provision(ms, path, apply=True)[-1]["action"] == "reused"
    users.return_value = [{"id": 42, "roles": [{"roleid": 3}]}]
    with pytest.raises(ValueError, match="different enrolment"):
        p.provision(ms, path, apply=True)
    enrol.assert_not_called()
    users.return_value = []
    p.provision(ms, path, apply=True)
    enrol.assert_called_once_with(
        ms.session, ms.settings.url, ms.token, 45, user_id=42, role_id=5
    )
    ms.token = None
    with pytest.raises(ValueError, match="token"):
        p.provision(ms, path, apply=True)


@pytest.mark.parametrize(
    "data",
    [
        {"category": 0},
        {"fullname": None},
        {"bad": 1},
        {"sections": [{"name": "A"}, {"name": "A"}]},
        {"sections": [{"name": "A", "modules": [{"name": "X", "type": "unknown"}]}]},
        {"enrolments": [{"user_id": 1, "role_id": 2}, {"user_id": 1, "role_id": 3}]},
        {
            "sections": [
                {
                    "name": "A",
                    "modules": [{"name": "X", "type": "resource", "file": "../secret"}],
                }
            ]
        },
        {"enrolments": {}},
    ],
)
def test_bad_documents_never_contact_moodle(manifest, data):
    with pytest.raises(ValueError):
        p.provision(None, manifest(**data), apply=True)


def test_scorm_validation_and_transport(ms, manifest, tmp_path, monkeypatch):
    path = manifest(
        sections=[
            {
                "name": "Intro",
                "modules": [{"type": "scorm", "name": "Quiz", "file": "quiz.zip"}],
            }
        ]
    )
    package = tmp_path / "quiz.zip"
    package.write_bytes(b"bad")
    with pytest.raises(ValueError, match="ZIP"):
        p.read_manifest(path)
    with ZipFile(package, "w") as archive:
        archive.writestr("imsmanifest.xml", "<manifest/>")
    item = p.read_manifest(path)[0]["sections"][0]["modules"][0]
    ajax, ws = Mock(return_value=4), Mock(return_value=5)
    monkeypatch.setattr(p, "add_scorm_ajax", ajax)
    monkeypatch.setattr(p, "add_scorm", ws)
    monkeypatch.setattr(
        course,
        "get_course_with_sections_and_modules",
        Mock(return_value={"sections": []}),
    )
    assert p.ensure_content(ms, 45, 9, item).cmid == 5
    ms.token = None
    assert p.ensure_content(ms, 45, 9, item).cmid == 4
    ajax.assert_called_once()
    ws.assert_called_once()


def test_unsupported_format_and_ambiguous_names_stop_apply(ms, manifest, monkeypatch):
    path = manifest(sections=[{"name": "Repeated"}])
    monkeypatch.setattr(
        course, "list_courses", Mock(return_value=[dict(EXISTING, format="custom")])
    )
    sections = Mock(return_value={"sections": []})
    monkeypatch.setattr(p, "get_course_with_sections_and_modules", sections)
    with pytest.raises(ValueError, match="topics"):
        p.provision(ms, path, apply=True)
    sections.return_value = {"sections": [{"name": "Repeated"}] * 2}
    with pytest.raises(ValueError, match="Ambiguous"):
        p.provision(ms, path, apply=True)


def test_cli_confirmation_and_dry_run_do_not_log_in(monkeypatch, manifest):
    monkeypatch.setattr(MoodleSession, "get", Mock(side_effect=AssertionError))
    runner = CliRunner()
    r = runner.invoke(app, ["apply", str(manifest())], input="n\n")
    assert r.exit_code == 1
    for cmd in (
        ["modules", "ensure", "folder", "--section-id", "7"],
        ["sections", "ensure"],
    ):
        r = runner.invoke(
            app,
            cmd + ["--name", "A", "--course-id", "9", "--dry-run", "--output", "json"],
        )
        assert r.exit_code == 0, r.output
        assert json.loads(r.stdout)["dry_run"] is True


def test_env_selection(monkeypatch, ms):
    lookup = Mock(return_value=ms)
    monkeypatch.setattr(MoodleSession, "get", lookup)
    monkeypatch.setattr(p, "list_courses", Mock(return_value=[]))
    for flags, chosen in [([], "staging"), (["--env", "local"], "local")]:
        result = CliRunner().invoke(
            app, flags + ["export", "45"], env={"MOODLE_ENV": "staging"}
        )
        assert result.exit_code == 1
        lookup.assert_called_with(chosen)
