# Provision a set of courses

Use `plan` to compare a file with Moodle. Use `apply` to create missing
items. Both commands validate the complete input and check for conflicting
course names or categories before attempting a write.

## One course or several

A YAML or JSON file accepts a single `course` object or a `courses` list.
Each course requires a shortname, full name and numeric Moodle category ID.
Here is a two-course YAML manifest.

```yaml
courses:
  - shortname: data-01
    fullname: Data science · Class 1
    category: 12
    sections:
      - name: Week 1
        modules:
          - type: label
            name: Instructions
            html: "<p>Read the guide, then complete the lab.</p>"
          - type: resource
            name: Guide
            file: files/guide.pdf
          - type: scorm
            name: Lab
            file: files/lab.zip
          - type: folder
            name: Handouts
  - shortname: data-02
    fullname: Data science · Class 2
    category: 12
    enrolments:
      - user_id: 8
        role_id: 5
```

Use existing user, role and category IDs from the target site. Review every
file before applying a manifest. Local paths are resolved relative to its
directory. Hidden files and paths outside it are rejected. A SCORM ZIP needs
`imsmanifest.xml` at its root. Only use trusted HTML and packages.

For course metadata alone, use a CSV file with this header.

```csv
shortname,fullname,category
data-01,Data science · Class 1,12
data-02,Data science · Class 2,12
```

```bash
python-moodle --env staging plan courses.csv --output json
python-moodle --env staging apply courses.csv
python-moodle --env staging export 42 --output yaml > outline.yml
```

For a custom REST token, enable `core_course_get_courses` for the catalogue,
`core_course_get_contents` for content and `core_enrol_get_enrolled_users`
plus `enrol_manual_enrol_users` for enrolments. Enable file uploads on that
service for SCORM packages. Course and module forms also require a web login.

## What happens on a second run?

- Courses match by shortname. A mismatch in full name or category stops the run. Use `courses ensure --update` explicitly to change those fields.
- Sections match by name. Creating named sections requires the topics or weeks course format. The same module name can appear in two sections.
- Matching modules are reused even if the source file changed. Nothing is deleted or replaced.
- An enrolled user with the requested role is reused. A different existing role stops the run. New manual enrolments require REST access to list and enrol users. See [Permissions](enrolments.md).
- `export` includes the course name, shortname, category and named sections outside section zero. It omits module payloads, user records, grades and files. Use Moodle backup for a full copy.

`apply` prompts for confirmation unless passed `--force`. Permissions, quotas
or network failures can interrupt a run. Moodle retains successful changes.
Review the affected course and run `plan` again before resuming. Run only one
writer per course at a time.

## Create or reuse an individual item

```bash
python-moodle sections ensure --course-id 42 --name "Week 1"
python-moodle modules ensure label --course-id 42 --section-id 73 --name Welcome --html "<p>Hello</p>"
python-moodle modules ensure folder --course-id 42 --section-id 73 --name Handouts
python-moodle modules ensure resource --course-id 42 --section-id 73 --name Guide --file guide.pdf
python-moodle modules ensure scorm --course-id 42 --section-id 73 --name Lab --file lab.zip
```

Each accepts `--dry-run` for a local preview. The CLI matches modules within
the specified section. Existing Python calls to `ensure_module` still use
course-wide matching by default.

## Reuse the course index in Python

```python
from dotenv import load_dotenv
from py_moodle import MoodleSession
from py_moodle.course import CourseBatch, ensure_course
from py_moodle.provision import provision
from pathlib import Path

load_dotenv(".env")
ms = MoodleSession.get("staging")
print(provision(ms, Path("course.yml")))  # Read-only by default.

batch = CourseBatch()
for code in ("A", "B"):
    result = ensure_course(
        ms.session, ms.settings.url, ms.sesskey,
        shortname=f"lab-{code}", fullname=f"Lab {code}",
        category_id=12, token=ms.token, batch=batch,
    )
    print(code, result.status)
```

For repeated `ensure_label`, `ensure_resource` and `ensure_folder` calls, pass
one `py_moodle.ensure.ModuleBatch()` per course with `scope="section"`.
Start a fresh batch after external edits. These indices cache lookups during
one sequential run. Writes can still require form loads and verification reads.
