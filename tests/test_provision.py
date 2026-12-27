"""Exercise planning, applying and reusing a manifest on a live Moodle site."""

import json

from py_moodle.course import (
    delete_course,
    ensure_course,
    get_course_with_sections_and_modules,
)
from py_moodle.provision import export_outline, provision
from py_moodle.session import MoodleSession
from py_moodle.settings import load_settings


def test_provision_twice_reuses_course_section_and_folder(
    request, create_temporary_course, tmp_path
):
    """The second application must reuse the same IDs without creating duplicates."""
    ms = MoodleSession(load_settings(request.config.moodle_target.name))
    with ms.session as session:
        args = session, ms.settings.url, ms.sesskey
        course = create_temporary_course(*args, prefix="TCPROV", numsections=0)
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
                            "modules": [
                                {"type": "folder", "name": "Handouts"},
                                {
                                    "type": "label",
                                    "name": "Welcome",
                                    "html": "<p>Open the guide.</p>",
                                },
                            ],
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
                (label,) = (m for m in section["modules"] if m["modname"] == "label")
                assert label["name"] == "Welcome"
                return section["id"], folder["id"], label["id"]

            plan = provision(ms, path)
            assert [row["action"] for row in plan] == ["reuse"] + ["create"] * 3
            first = provision(ms, path, apply=True)
            assert [row["action"] for row in first] == ["reused"] + ["created"] * 3
            ids = read_ids()
            second = provision(ms, path, apply=True)
            assert [row["action"] for row in second] == ["reused"] * 4
            assert read_ids() == ids
            outline = export_outline(ms, course["id"])["course"]
            assert outline["shortname"] == course["shortname"]
            assert {"name": "Course materials"} in outline["sections"]
        finally:
            delete_course(*args, course["id"], force=True)
