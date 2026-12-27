"""Exercise planning, applying and reusing a manifest on a live Moodle site."""

import json

from py_moodle.course import (
    delete_course,
    ensure_course,
    get_course_with_sections_and_modules,
)
from py_moodle.provision import provision
from py_moodle.session import MoodleSession
from py_moodle.settings import load_settings


def test_provision_twice_reuses_course_section_and_folder(
    request, create_temporary_course, tmp_path
):
    """The second application must reuse the same IDs without creating duplicates."""
    ms = MoodleSession(load_settings(request.config.moodle_target.name))
    with ms.session as session:
        args = session, ms.settings.url, ms.sesskey
        course = create_temporary_course(*args, prefix="TCPROV")
        try:
            # Exercise the single-course lookup separately from the manifest index.
            single = ensure_course(
                *args,
                shortname=course["shortname"],
                fullname=course["fullname"],
                category_id=1,
                token=ms.token,
            )
            assert single.status == "reused"
            assert single.course["id"] == course["id"]

            manifest = {
                "course": {
                    "shortname": course["shortname"],
                    "fullname": course["fullname"],
                    "category": 1,
                    "sections": [
                        {
                            "name": "Course materials",
                            "modules": [{"type": "folder", "name": "Handouts"}],
                        }
                    ],
                }
            }
            path = tmp_path / "course.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")

            def read_ids():
                """Read back persisted IDs rather than relying on local status rows."""
                content = get_course_with_sections_and_modules(
                    *args, course["id"], token=ms.token, include_details=False
                )
                (section,) = (
                    s for s in content["sections"] if s["name"] == "Course materials"
                )
                (folder,) = (m for m in section["modules"] if m["modname"] == "folder")
                assert folder["name"] == "Handouts"
                return section["id"], folder["id"]

            plan = provision(ms, path)
            assert [row["action"] for row in plan] == ["reuse", "create", "create"]
            first = provision(ms, path, apply=True)
            assert [row["action"] for row in first] == ["reused", "created", "created"]
            ids = read_ids()
            second = provision(ms, path, apply=True)
            assert [row["action"] for row in second] == ["reused"] * 3
            assert read_ids() == ids
        finally:
            delete_course(*args, course["id"], force=True)
