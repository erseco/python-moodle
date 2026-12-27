"""Group reads against the Docker site's enabled Moodle mobile service."""

from py_moodle.groups import list_groups


def test_new_course_has_no_groups(moodle, request, temporary_course_for_labels):
    """Read the actual group list without granting any new write capabilities."""
    assert (
        list_groups(
            moodle,
            request.config.moodle_target.url,
            moodle.webservice_token,
            temporary_course_for_labels["id"],
        )
        == []
    )
