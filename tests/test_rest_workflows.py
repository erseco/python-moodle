"""Opt-in REST tests for the disposable localhost Moodle created by CI."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from py_moodle.assign import add_assign
from py_moodle.cohorts import (
    add_cohort_member,
    create_cohort,
    list_cohorts,
    remove_cohort_member,
)
from py_moodle.enrolments import enrol_user, unenrol_user
from py_moodle.groups import add_member, create_group, list_groups, remove_member
from py_moodle.module import add_generic_module
from py_moodle.reports import get_completion, get_grades
from py_moodle.transport import webservice

pytestmark = pytest.mark.skipif(
    not os.environ.get("PY_MOODLE_TEST_SERVICE"),
    reason="Requires the dedicated, temporary REST service in Docker CI.",
)


class _Token(str):
    """Keep the fixture and request parameter repr safe in pytest tracebacks."""

    def __repr__(self):
        return "<redacted>"


@pytest.fixture(scope="module", autouse=True)
def service(request):
    """Refuse to run on staging or production, even with a configured file."""
    target = request.config.moodle_target
    if target.name != "local" or target.url != "http://localhost":
        pytest.fail("The temporary REST service is only for localhost Docker CI.")
    data = json.loads(Path(os.environ["PY_MOODLE_TEST_SERVICE"]).read_text())
    if not data.get("token") or min(data["studentid"], data["roleid"]) <= 0:
        pytest.fail("Invalid temporary Moodle REST service.")
    data["token"] = _Token(data["token"])
    return data


def test_course_membership_and_reports(
    service, moodle, temporary_course_for_labels, first_section_id
):
    """Exercise active, suspended and removed enrolments, groups and reports."""
    cid = temporary_course_for_labels["id"]
    uid, role = service["studentid"], service["roleid"]
    url = "http://localhost"
    args = moodle, url, service["token"]

    def enrolled(active_only=False):
        params = {"courseid": cid}
        if active_only:
            params.update({"options[0][name]": "onlyactive", "options[0][value]": 1})
        rows = webservice.call(
            moodle, url, "core_enrol_get_enrolled_users", service["token"], params
        )
        return {row["id"] for row in rows}

    enrol_user(*args, cid, uid, role)
    assert uid in enrolled(active_only=True)
    group = create_group(*args, cid, "Lab A")
    groups = list_groups(*args, cid)
    assert group in groups
    add_member(*args, group["id"], uid)

    def members():
        rows = webservice.call(
            moodle,
            url,
            "core_group_get_group_members",
            service["token"],
            {"groupids[0]": group["id"]},
        )
        return rows[0]["userids"]

    assert members() == [uid]
    remove_member(*args, group["id"], uid)
    assert members() == []

    assignment = add_assign(
        moodle, url, moodle.sesskey, cid, first_section_id, "Lab report"
    )
    grades = get_grades(*args, cid, uid)
    assert any(row["cmid"] == assignment for row in grades)
    label = add_generic_module(
        moodle,
        url,
        moodle.sesskey,
        "label",
        cid,
        first_section_id,
        {
            "_qf__mod_label_mod_form": "1",
            "name": "Lab instructions",
            "introeditor[text]": "<p>Read the instructions.</p>",
            "introeditor[format]": "1",
            "completion": "1",
            "completionunlocked": "1",
        },
    )
    activities = get_completion(*args, cid, uid)
    assert any(
        row["cmid"] == label and row["status"] == "incomplete" for row in activities
    )
    enrol_user(*args, cid, uid, role, suspend=True)
    assert uid not in enrolled(active_only=True)
    assert uid in enrolled()
    unenrol_user(*args, cid, uid)
    assert uid not in enrolled()


def test_cohort_lifecycle(service, moodle):
    """Verify membership after each operation and remove the temporary cohort."""
    url = "http://localhost"
    uid, token = service["studentid"], service["token"]
    args = moodle, url, token
    cohort = create_cohort(*args, "CI cohort", uuid4().hex)
    cid = cohort["id"]

    def members():
        rows = webservice.call(
            moodle,
            url,
            "core_cohort_get_cohort_members",
            token,
            {"cohortids[0]": cid},
        )
        return rows[0]["userids"]

    try:
        cohorts = list_cohorts(*args)
        assert cohort in cohorts
        add_cohort_member(*args, cid, uid)
        assert members() == [uid]
        remove_cohort_member(*args, cid, uid)
        assert members() == []
    finally:
        webservice.call(
            moodle, url, "core_cohort_delete_cohorts", token, {"cohortids[0]": cid}
        )
