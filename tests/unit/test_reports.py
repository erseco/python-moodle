"""Contract tests for the two single-user REST reports."""

import json
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from py_moodle.cli.app import app
from py_moodle.reports import MoodleReportError, get_completion, get_grades

URL = "https://moodle.invalid"
GRADES = {
    "usergrades": [
        {
            "userid": 9,
            "courseid": 7,
            "userfullname": "Private",
            "gradeitems": [
                {"id": 4, "itemtype": "course", "itemname": None},
                {
                    "id": 2,
                    "itemtype": "mod",
                    "itemname": "Quiz",
                    "graderaw": 0,
                    "feedback": "Private",
                },
            ],
        }
    ],
    "warnings": [],
}
COMPLETION = {
    "statuses": [
        {"cmid": 5, "modname": "quiz", "state": 3, "tracking": 2, "timecompleted": 15},
        {"cmid": 3, "modname": "scorm", "state": 0, "tracking": 2, "timecompleted": 0},
    ],
}


def _session(response):
    session = Mock()
    session.post.return_value.status_code = 200
    session.post.return_value.json.return_value = response
    return session


@pytest.mark.parametrize(
    "report, payload, function",
    [
        (get_grades, GRADES, "gradereport_user_get_grade_items"),
        (
            get_completion,
            COMPLETION,
            "core_completion_get_activities_completion_status",
        ),
    ],
)
def test_single_report_request(report, payload, function):
    """Use one scoped REST request and return sorted, flat rows."""
    session = _session(payload)
    rows = report(session, URL, "token", 7, 9)
    session.post.assert_called_once()
    assert session.post.call_args.args[0] == f"{URL}/webservice/rest/server.php"
    assert "params" not in session.post.call_args.kwargs
    assert not session.post.call_args.kwargs["allow_redirects"]
    assert session.post.call_args.kwargs["data"] == {
        "moodlewsrestformat": "json",
        "wsfunction": function,
        "wstoken": "token",
        "courseid": 7,
        "userid": 9,
    }
    assert "Private" not in json.dumps(rows)
    if report is get_grades:
        assert [row["graderaw"] for row in rows] == [0, None]
    else:
        assert [row["status"] for row in rows] == ["incomplete", "failed"]


@pytest.mark.parametrize("report", [get_grades, get_completion])
@pytest.mark.parametrize(
    "token,course,user", [(None, 7, 9), ("token", 7, 0), ("token", -1, 9)]
)
def test_invalid_scope_never_calls_moodle(report, token, course, user):
    session = Mock()
    with pytest.raises(MoodleReportError):
        report(session, URL, token, course, user)
    session.post.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {"usergrades": [{"courseid": 7, "userid": 10, "gradeitems": []}]},
        {"usergrades": [], "warnings": [{"message": "Unavailable"}]},
        {"exception": "moodle_exception", "message": "Permission denied"},
        {},
    ],
)
def test_invalid_grade_report_rejected(payload):
    with pytest.raises(MoodleReportError):
        get_grades(_session(payload), URL, "token", 7, 9)


@pytest.mark.parametrize(
    "command,payload,output,fields,expected",
    [
        (
            "grades",
            GRADES,
            "json",
            "itemname,graderaw",
            [{"itemname": "Quiz", "graderaw": 0}, {"itemname": None, "graderaw": None}],
        ),
        (
            "completion",
            COMPLETION,
            "csv",
            "cmid,status",
            "cmid,status\n3,incomplete\n5,failed\n",
        ),
    ],
)
def test_cli_report_projection(monkeypatch, command, payload, output, fields, expected):
    ms = Mock(session=_session(payload), token="token")
    ms.settings.url = URL
    monkeypatch.setattr("py_moodle.cli.reports.MoodleSession.get", lambda env: ms)
    result = CliRunner().invoke(
        app,
        [
            "reports",
            command,
            "--course-id",
            "7",
            "--user-id",
            "9",
            "--output",
            output,
            "--fields",
            fields,
        ],
    )
    assert result.exit_code == 0, result.output
    assert (
        json.loads(result.output) if output == "json" else result.output
    ) == expected


def test_grade_export_preserves_item_fields_and_scope():
    """Keep numeric grades and the formatted value, excluding written feedback."""
    item = {
        "id": 8,
        "itemname": "Lab",
        "itemtype": "mod",
        "cmid": 71,
        "grademin": 0,
        "grademax": 100,
        "graderaw": 85.5,
        "gradeformatted": "85.50",
    }
    user = {"courseid": 1, "userid": 1, "gradeitems": [dict(item, feedback="Private")]}
    session = _session({"usergrades": [user]})
    assert get_grades(session, URL, "token", 1, 1) == [dict(item, courseid=1, userid=1)]
    assert get_grades(_session({"usergrades": []}), URL, "token", 1, 1) == []


@pytest.mark.parametrize(
    "state,status",
    [(0, "incomplete"), (1, "complete"), (2, "passed"), (3, "failed"), (7, "unknown")],
)
def test_completion_export_preserves_raw_state_and_scope(state, status):
    item = dict(cmid=9, modname="quiz", state=state, tracking=2, timecompleted=123)
    session = _session({"statuses": [item]})
    assert get_completion(session, URL, "token", 1, 1) == [
        dict(item, courseid=1, userid=1, status=status)
    ]


@pytest.mark.parametrize(
    "items, reason", [(None, "list of grade items"), ([{}], "Invalid grade item")]
)
def test_malformed_grade_items_fail_explicitly(items, reason):
    user = {"courseid": 7, "userid": 9, "gradeitems": items}
    with pytest.raises(MoodleReportError, match=reason):
        get_grades(_session({"usergrades": [user]}), URL, "token", 7, 9)


def test_incomplete_activity_rows_fail_explicitly():
    with pytest.raises(MoodleReportError, match="Invalid activity completion"):
        get_completion(_session({"statuses": [{"state": 1}]}), URL, "token", 7, 9)
