<p align="center">
  <img src="https://raw.githubusercontent.com/erseco/python-moodle/main/docs/images/py-moodle-icon.png" alt="python-moodle" width="104">
</p>

# python-moodle

**Create a Moodle course once. Run the same setup for every class.**

Use 55 CLI commands or the Python library to provision courses, publish SCORM
packages and export learner progress. Sign in with Moodle or CAS. You can run it from your
laptop or CI without shell access to the Moodle server or a custom plugin.

[![PyPI](https://img.shields.io/pypi/v/python-moodle)](https://pypi.org/project/python-moodle/)
[![Downloads](https://img.shields.io/pypi/dm/python-moodle)](https://pypi.org/project/python-moodle/)
[![CI](https://github.com/erseco/python-moodle/actions/workflows/ci.yml/badge.svg)](https://github.com/erseco/python-moodle/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%E2%80%933.15-3776ab)](#compatibility)
[![Moodle](https://img.shields.io/badge/Moodle-4.5%20%7C%205.1%20%7C%205.2%20%7C%205.3-f98012)](#compatibility)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/erseco/python-moodle/blob/main/LICENSE)

[Documentation](https://erseco.github.io/python-moodle/) · [CLI reference](https://erseco.github.io/python-moodle/cli/) · [Recipes](https://erseco.github.io/python-moodle/recipes/) · [Roadmap](https://github.com/erseco/python-moodle/blob/main/docs/roadmap-plan.md)

## Try it without a server

```bash
python -m pip install python-moodle
python-moodle courses create --fullname "Introduction to Python" --shortname py101 --dry-run --output json
```

The preview makes no network requests. `py-moodle` is an alias for `python-moodle`.
This README tracks the development branch. To try commands ahead of the
[latest release](https://github.com/erseco/python-moodle/releases/latest), run
`python -m pip install -e .` in your checkout.

![Previewing a new course and an enrolment in the terminal](https://raw.githubusercontent.com/erseco/python-moodle/main/docs/images/demo.gif)

## Connect to Moodle

Create a private `.env` in your working directory. Use a test site first.
Keep credentials and exported learner data out of version control.

```dotenv
MOODLE_ENV=staging
MOODLE_STAGING_URL=https://moodle.example.org
MOODLE_STAGING_USERNAME=your-username
MOODLE_STAGING_PASSWORD=your-password
# MOODLE_STAGING_CAS_URL=https://sso.example.org/cas
# MOODLE_STAGING_WS_TOKEN=your-service-token
```

```bash
python-moodle --env staging doctor run
python-moodle --env staging courses list --output csv --fields id,shortname,fullname
python-moodle --env staging sections list --course-id 42 --output json --fields id,section,name
```

Use the **section ID** from `id`. The `section` field is its position.
Replace the example IDs with values from your site.

## From a course outline to a live class

Save this as `course.yml`. A section can contain a label, an empty folder, a
single-file resource or a SCORM package.

```yaml
course:
  shortname: py101
  fullname: Introduction to Python
  category: 1
  sections:
    - name: Getting started
      modules:
        - type: label
          name: Welcome
          html: "<p>Open the lab guide before class.</p>"
        - type: folder
          name: Lab guides
```

```bash
python-moodle --env staging plan course.yml
python-moodle --env staging apply course.yml
python-moodle --env staging export 42 --output yaml
```

`plan` reads Moodle and reports what it would create or reuse. `apply` asks
for confirmation, then adds missing items. It matches courses by shortname
and modules by section, type and name. Existing content stays untouched.
`export` writes a course outline with section names. For batches, use
[CSV, JSON or YAML](https://github.com/erseco/python-moodle/blob/main/docs/provisioning.md).

## What can I automate?

| Task | CLI | Access |
| --- | --- | --- |
| Find, create, update or delete courses | `courses list / show / create / ensure / delete` | Web session for edits, REST or AJAX for reads |
| Manage categories, users and site settings | `categories`, `users`, `site`, `admin` | Depends on operation and permissions |
| Add sections and reuse named content | `sections ensure`, `modules ensure` | Web session |
| Publish content | `modules add label / assign / scorm`, `pages`, `folders`, `resources`, `urls` | Web session, optional REST upload |
| Enrol, suspend and unenrol | `enrolments enrol / unenrol` | Authorised REST service |
| Create groups and cohorts, manage members | `groups`, `cohorts` | Authorised REST service |
| Read grades and activity completion | `reports grades / completion` | REST with appropriate permissions |
| Preview changes and provision in bulk | `plan`, `apply`, `export` | Web session, REST for enrolments |

Login can request a token from Moodle's mobile service automatically. Some
operations require an explicitly configured service. See the [function and
capability table](https://github.com/erseco/python-moodle/blob/main/docs/enrolments.md)
and [report permissions](https://github.com/erseco/python-moodle/blob/main/docs/reports.md).
SCORM uploads choose REST when a token is present and AJAX otherwise.
An ambiguous write is never replayed through another transport.

```bash
python-moodle --env staging modules add label --course-id 42 --section-id 73 --name Welcome --html "<p>Welcome!</p>"
python-moodle --env staging modules add scorm --course-id 42 --section-id 73 --name "Lab 1" --file lab.zip --dry-run
python-moodle --env staging enrolments enrol --course-id 42 --user-id 8 --role-id 5 --dry-run
python-moodle --env staging reports grades --course-id 42 --user-id 8 --output csv --fields id,itemname,graderaw,grademax
```

## Python API

```python
from dotenv import load_dotenv
from py_moodle import MoodleClient

load_dotenv(".env")
with MoodleClient.from_env("staging") as moodle:
    for course in moodle.courses.list():
        print(course["id"], course["shortname"])
```

For a REST upload, use `moodle.scorm.add(course_id=42, section_id=73, name="Lab 1", file_path="lab.zip")`.
Use `moodle.scorm.add_ajax(...)` for session uploads.
See the [Python examples](https://erseco.github.io/python-moodle/examples/).

## Performance

A 100 MiB file used **86% less peak process memory** in the local multipart
benchmark. File progress now advances as the HTTP client reads each block.

| Median of five fresh processes | Buffered | Streaming |
| --- | ---: | ---: |
| Peak RSS | 233.57 MiB | 33.69 MiB |
| Peak traced allocations | 212.55 MiB | 0.11 MiB |
| Encode and drain with tracing enabled | 0.247 s | 0.386 s |

Linux, CPython 3.12.16, Requests 2.34.2 and requests-toolbelt 1.0.0.
A local sink reads 16 KiB chunks. The timed work includes memory tracing and
excludes the network and Moodle. Streaming used less memory and took longer
in this local test. Reproduce with `python benchmarks/upload.py --size-mib 100 --repeat 5`.

For repeated checks in one course, an explicit `ModuleBatch` reuses a single
content read. `CourseBatch` loads the course list once per batch. These
indexes are scoped to one session. [Usage and limitations](https://github.com/erseco/python-moodle/blob/main/docs/provisioning.md).

## Compatibility

Unit tests run on Python 3.11 through 3.15. Integration tests run against real
Moodle containers on the combinations below. The moving development image is
an early warning and may fail independently of supported releases. Changes to
the matrix, CI workflow or Compose file trigger the full set.

<!-- moodle-matrix:start -->
| Moodle | Track | Python | PostgreSQL | Integration tests |
| --- | --- | --- | --- | --- |
| 4.5.17 | LTS | 3.11 | 16 | Every PR |
| 5.0.12 | Legacy | 3.13 | 16 | Weekly / manual / matrix changes |
| 5.1.10 | Security | 3.13 | 16 | Every PR |
| 5.2.6 | Stable | 3.14 | 16 | Every PR |
| 5.3.2 | LTS | 3.15 | 17 | Every PR |
| main | Experimental | 3.15 | 17 | Weekly / manual / matrix changes |
<!-- moodle-matrix:end -->

## What's next?

The [roadmap](https://github.com/erseco/python-moodle/blob/main/docs/roadmap-plan.md)
tracks SCORM replacement with verified attempt retention, backups and restores,
quizzes, H5P and eXeLearning. These are proposed capabilities.

## Development

```bash
python -m pip install -e ".[dev]"
make test-unit
make lint
make docs
make upd
make test-local
```

Use Docker Compose with a disposable local site for integration tests.
Follow the [contribution guide](https://github.com/erseco/python-moodle/blob/main/CONTRIBUTING.md)
and [security policy](https://github.com/erseco/python-moodle/blob/main/SECURITY.md).
Released under the [MIT license](https://github.com/erseco/python-moodle/blob/main/LICENSE).
