"""Check the copyable README examples without executing documentation as code."""

import ast
import inspect
import json
import re
import shlex
from pathlib import Path
from unittest.mock import Mock

import requests
import yaml
from typer.main import get_command
from typer.testing import CliRunner

from py_moodle import course, provision
from py_moodle.cli import app, courses, doctor, modules, reports, sections
from py_moodle.doctor import DoctorReport
from py_moodle.scorm import add_scorm
from py_moodle.session import MoodleSession

README = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")


def _blocks(language):
    return re.findall(rf"^```{language}\n(.*?)^```$", README, re.MULTILINE | re.DOTALL)


def test_readme_python_examples():
    """Parse Python and bind the SCORM example against the actual function."""
    examples = _blocks("python")
    assert examples
    for example in examples:
        ast.parse(example)
    upload = re.search(r"`(moodle\.scorm\.add\([^`]+\))`", README)
    assert upload
    call = ast.parse(upload.group(1), mode="eval").body
    inspect.signature(add_scorm).bind(
        None, None, None, **{keyword.arg: None for keyword in call.keywords}
    )


def test_readme_cli_examples(tmp_path, monkeypatch):
    """Run only recognized CLI arguments, never shell commands or live HTTP."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(requests.Session, "request", Mock(side_effect=AssertionError))
    ms = Mock(session=object(), sesskey="test", token="test")
    ms.settings.url = "https://moodle.invalid"
    monkeypatch.setattr(MoodleSession, "get", Mock(return_value=ms))

    (manifest,) = _blocks("yaml")
    path = tmp_path / "course.yml"
    path.write_text(manifest, encoding="utf-8")
    (spec,) = provision.read_manifest(path)
    (tmp_path / "lab.zip").touch()
    record = dict(
        id=42,
        shortname=spec["shortname"],
        fullname=spec["fullname"],
        categoryid=spec["category_id"],
    )
    section = dict(id=73, section=1, name=spec["sections"][0]["name"])
    lookup = Mock(return_value={"sections": [section]})
    monkeypatch.setattr(doctor, "run_diagnostics", DoctorReport)
    monkeypatch.setattr(courses, "list_courses", Mock(return_value=[record]))
    monkeypatch.setattr(sections, "get_course_with_sections_and_modules", lookup)
    monkeypatch.setattr(modules, "add_label", Mock(return_value=123))
    monkeypatch.setattr(
        reports,
        "get_grades",
        Mock(return_value=[dict(id=1, itemname="Lab", graderaw=8, grademax=10)]),
    )

    # Validate the real manifest and planning logic against an empty catalog.
    monkeypatch.setattr(course, "list_courses", Mock(return_value=[]))
    monkeypatch.setattr(provision, "list_courses", Mock(return_value=[record]))
    monkeypatch.setattr(provision, "get_course_with_sections_and_modules", lookup)
    monkeypatch.setattr(
        provision,
        "ensure_course",
        Mock(return_value=Mock(status="created", course=record)),
    )
    monkeypatch.setattr(
        provision,
        "ensure_section",
        Mock(return_value=Mock(status="created", section=section)),
    )
    content = Mock(return_value=Mock(status="created"))
    monkeypatch.setattr(provision, "ensure_content", content)

    allowed = {
        "courses create",
        "doctor run",
        "courses list",
        "sections list",
        "plan",
        "apply",
        "export",
        "modules add label",
        "modules add scorm",
        "enrolments enrol",
        "reports grades",
    }
    seen = set()
    runner = CliRunner()
    for block in _blocks("bash"):
        for line in block.replace("\\\n", " ").splitlines():
            args = shlex.split(line)
            if not args or args[0] not in ("python-moodle", "py-moodle"):
                continue
            command = args[3:] if args[1:3] == ["--env", "staging"] else args[1:]
            route = next(
                (
                    name
                    for name in allowed
                    if command[: len(name.split())] == name.split()
                ),
                None,
            )
            assert route, f"Add an offline fixture for {line}"
            if route in {"courses create", "modules add scorm", "enrolments enrol"}:
                assert "--dry-run" in command
            if route in {"plan", "apply"}:
                assert command[1] == "course.yml"
            result = runner.invoke(app, args[1:], input="y\n")
            assert result.exit_code == 0, f"{line}\n{result.output}\n{result.exception}"
            if route == "courses create":
                assert json.loads(result.stdout)["dry_run"] is True
            if route == "export":
                assert (
                    yaml.safe_load(result.stdout)["course"]["shortname"]
                    == spec["shortname"]
                )
            seen.add(route)
    assert seen == allowed
    assert [call.args[3]["type"] for call in content.call_args_list] == [
        "label",
        "folder",
    ]


def test_readme_command_count():
    """Keep any advertised count aligned with Typer leaf commands."""

    def count(command):
        children = getattr(command, "commands", {})
        return sum(count(child) for child in children.values()) if children else 1

    for claim in re.findall(r"\b(\d+) (?:CLI )?commands\b", README.replace("**", "")):
        assert int(claim) == count(get_command(app))
