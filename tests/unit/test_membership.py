"""Exercise the CLI through the real transport with an in-memory Moodle reply."""

import json
from unittest.mock import Mock, patch

import pytest
from typer.testing import CliRunner

from py_moodle.cli.app import app
from py_moodle.cohorts import MoodleCohortError, add_cohort_member
from py_moodle.enrolments import MoodleEnrolmentError, enrol_user
from py_moodle.groups import MoodleGroupError, create_group, list_groups
from py_moodle.session import MoodleSession

runner = CliRunner()
BASE = "https://moodle.example.test"
GROUP = {"id": 8, "name": "A", "courseid": 42}
COHORT = {"id": 6, "name": "Spring", "idnumber": "S1"}


@pytest.fixture
def ms():
    """Intercept the network boundary while retaining the actual REST encoder."""
    with patch.object(MoodleSession, "get") as get:
        instance = get.return_value
        instance.settings.url = BASE
        instance.token = "sample-token"
        instance.session.post.return_value.status_code = 200
        instance.session.post.return_value.json.return_value = None
        yield instance


WRITES = [
    (
        "enrolments enrol --course-id 42 --user-id 3 --role-id 5 --suspend --time-start 10 --time-end 20 --force",
        "enrol_manual_enrol_users",
        {
            "enrolments[0][courseid]": 42,
            "enrolments[0][userid]": 3,
            "enrolments[0][roleid]": 5,
            "enrolments[0][suspend]": 1,
            "enrolments[0][timestart]": 10,
            "enrolments[0][timeend]": 20,
        },
        None,
    ),
    (
        "enrolments unenrol --course-id 42 --user-id 3 --force",
        "enrol_manual_unenrol_users",
        {"enrolments[0][courseid]": 42, "enrolments[0][userid]": 3},
        None,
    ),
    (
        "groups create --course-id 42 --name A",
        "core_group_create_groups",
        {
            "groups[0][courseid]": 42,
            "groups[0][name]": "A",
            "groups[0][description]": "",
        },
        [GROUP],
    ),
    (
        "groups add-member --group-id 8 --user-id 3",
        "core_group_add_group_members",
        {"members[0][groupid]": 8, "members[0][userid]": 3},
        None,
    ),
    (
        "groups remove-member --group-id 8 --user-id 3 --force",
        "core_group_delete_group_members",
        {"members[0][groupid]": 8, "members[0][userid]": 3},
        None,
    ),
    (
        "cohorts create --name Spring --idnumber S1 --category-id 7",
        "core_cohort_create_cohorts",
        {
            "cohorts[0][categorytype][type]": "id",
            "cohorts[0][categorytype][value]": 7,
            "cohorts[0][name]": "Spring",
            "cohorts[0][idnumber]": "S1",
            "cohorts[0][description]": "",
        },
        [COHORT],
    ),
    (
        "cohorts add-member --cohort-id 6 --user-id 3 --force",
        "core_cohort_add_cohort_members",
        {
            "members[0][cohorttype][type]": "id",
            "members[0][cohorttype][value]": 6,
            "members[0][usertype][type]": "id",
            "members[0][usertype][value]": 3,
        },
        {"warnings": []},
    ),
    (
        "cohorts remove-member --cohort-id 6 --user-id 3 --force",
        "core_cohort_delete_cohort_members",
        {"members[0][cohortid]": 6, "members[0][userid]": 3},
        None,
    ),
]


@pytest.mark.parametrize("command,function,params,reply", WRITES)
def test_write_contract(ms, command, function, params, reply):
    """Check all nested Moodle field names and a single write per invocation."""
    post = ms.session.post
    post.return_value.json.return_value = reply
    result = runner.invoke(app, [*command.split(), "--output", "json"])
    assert result.exit_code == 0, result.output
    assert "sample-token" not in result.output
    data = json.loads(result.output)
    if isinstance(reply, list):
        assert data == reply[0]
    else:
        assert data["success"] is True
    post.assert_called_once()
    assert post.call_args.args[0] == f"{BASE}/webservice/rest/server.php"
    kwargs = post.call_args.kwargs
    fields = kwargs.get("data") or kwargs["params"]
    assert fields == dict(
        params, moodlewsrestformat="json", wsfunction=function, wstoken=ms.token
    )


@pytest.mark.parametrize("command", [row[0].removesuffix(" --force") for row in WRITES])
def test_previews_and_cancellations_never_log_in(command):
    """Dry runs and declined prompts cannot send a write or resolve credentials."""
    with patch.object(MoodleSession, "get") as get:
        result = runner.invoke(app, [*command.split(), "--output", "json", "--dry-run"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["dry_run"] is True
        if any(command + " --force" == row[0] for row in WRITES):
            result = runner.invoke(app, command.split(), input="n\n")
            assert result.exit_code != 0
        get.assert_not_called()


@pytest.mark.parametrize(
    "command,function,record",
    [
        ("groups list --course-id 42", "core_group_get_course_groups", GROUP),
        ("cohorts list", "core_cohort_get_cohorts", COHORT),
    ],
)
def test_sorted_membership_lists(ms, command, function, record):
    """Only identity fields are returned, in order, even without projection."""
    ms.session.post.return_value.json.return_value = [
        dict(record, enrolmentkey="secret"),
        dict(record, id=1),
    ]
    result = runner.invoke(app, [*command.split(), "--output", "json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output) == [dict(record, id=1), record]
    kwargs = ms.session.post.call_args.kwargs
    assert (kwargs.get("data") or kwargs["params"])["wsfunction"] == function
    result = runner.invoke(
        app, [*command.split(), "--output", "csv", "--fields", "name,id"]
    )
    assert result.output.splitlines() == [
        "name,id",
        f"{record['name']},1",
        f"{record['name']},{record['id']}",
    ]


def test_rest_failures_and_missing_token(ms):
    """Fail closed on unavailable functions or missing tokens and never retry."""
    ms.token = None
    cmd = ["groups", "add-member", "--group-id", "8", "--user-id", "3"]
    result = runner.invoke(app, cmd)
    assert result.exit_code == 1
    assert "webservice token" in result.output
    ms.session.post.assert_not_called()
    ms.token = "sample-token"
    ms.session.post.return_value.json.return_value = {
        "exception": "webservice_access_exception",
        "message": "Access denied",
    }
    result = runner.invoke(app, cmd)
    assert result.exit_code == 1
    assert "core_group_add_group_members" in result.output
    ms.session.post.assert_called_once()


def test_cohort_warning_is_not_success(ms):
    """Moodle can decline a membership change through a warning in HTTP 200."""
    ms.session.post.return_value.json.return_value = {
        "warnings": [{"warningcode": "2"}]
    }
    with pytest.raises(MoodleCohortError, match="did not add"):
        add_cohort_member(ms.session, BASE, ms.token, 6, 3)


def test_invalid_input_does_not_send_requests():
    """Reject invalid dates, names and missing credentials locally."""
    session = Mock()
    with pytest.raises(MoodleEnrolmentError):
        enrol_user(session, BASE, "token", 42, 3, 5, time_start=20, time_end=10)
    with pytest.raises(MoodleGroupError):
        create_group(session, BASE, "token", 42, "  ")
    with pytest.raises(MoodleGroupError):
        list_groups(session, BASE, "", 42)
    session.post.assert_not_called()


def test_wrong_course_is_rejected(ms):
    """Do not return groups when response course IDs disagree with the target."""
    ms.session.post.return_value.json.return_value = [GROUP]
    with pytest.raises(MoodleGroupError, match="different course"):
        list_groups(ms.session, BASE, ms.token, 20)


@pytest.mark.parametrize("role_id", [False, True, 0, -1, 1.5])
def test_bad_role_id_never_reaches_moodle(role_id):
    """Reject IDs that could be converted to another site's role by mistake."""
    session = Mock()
    with pytest.raises(MoodleEnrolmentError):
        enrol_user(session, BASE, "token", 42, 3, role_id)
    session.post.assert_not_called()


def test_default_enrolment_is_active_and_unrestricted(ms):
    """The Python defaults must preserve the meaning of an open-ended enrolment."""
    enrol_user(ms.session, BASE, ms.token, 1, 1, 1)
    ms.session.post.assert_called_once()
    data = ms.session.post.call_args.kwargs["data"]
    for field in ("suspend", "timestart", "timeend"):
        assert data[f"enrolments[0][{field}]"] == 0


@pytest.mark.parametrize(
    "options, reason",
    [
        ({"suspend": 1}, "suspend flag"),
        ({"time_start": -1}, "start or end time"),
        ({"time_end": True}, "start or end time"),
        ({"time_start": 5, "time_end": 5}, "start or end time"),
    ],
)
def test_invalid_enrolment_options_fail_before_writing(ms, options, reason):
    with pytest.raises(MoodleEnrolmentError, match=reason):
        enrol_user(ms.session, BASE, ms.token, 42, 3, 5, **options)
    ms.session.post.assert_not_called()


def test_enrolment_requires_a_token_and_a_confirmed_response(ms):
    with pytest.raises(MoodleEnrolmentError, match="webservice token"):
        enrol_user(ms.session, BASE, "", 42, 3, 5)
    ms.session.post.assert_not_called()
    ms.session.post.return_value.json.side_effect = [
        {"exception": "moodle_exception", "message": "Access denied"},
        {"warnings": [{"message": "Unknown role"}]},
    ]
    with pytest.raises(MoodleEnrolmentError, match="enrol_manual_enrol_users failed"):
        enrol_user(ms.session, BASE, ms.token, 42, 3, 5)
    with pytest.raises(MoodleEnrolmentError, match="Unexpected response"):
        enrol_user(ms.session, BASE, ms.token, 42, 3, 5)
    assert ms.session.post.call_count == 2
