# Examples

Use a [staging profile](getting-started/configuration.md) and substitute
your own category, course and section IDs.

## Prepare a course from a file

Save this as `course.yml`. Choose a staging category where you can create courses.

```yaml
course:
  shortname: python-lab
  fullname: Python lab
  category: 12
  sections:
    - name: Getting started
      modules:
        - type: label
          name: Welcome
          html: "<p>Open the handouts before the first lab.</p>"
        - type: folder
          name: Handouts
```

Inspect the proposed changes before applying them. The second plan should
show reuse for the newly created entries.

```bash
python-moodle --env staging plan course.yml
python-moodle --env staging apply course.yml
python-moodle --env staging plan course.yml --output json
```

The same [manifest](provisioning.md) works from Python. The default call
reads Moodle without applying the plan.

```python
from pathlib import Path
from dotenv import load_dotenv
from py_moodle import MoodleSession
from py_moodle.provision import provision

load_dotenv(".env")
ms = MoodleSession.get("staging")
for row in provision(ms, Path("course.yml")):
    print(row["action"], row["item"], row["name"])
```

## Create or reuse a label with Python

This script writes to staging. It looks up the course by shortname and
stops on a name or category conflict. The label uses the ID returned by
`ensure_section`, so the script also works when sections change position.

```python
from dotenv import load_dotenv
from py_moodle import MoodleSession
from py_moodle.course import ensure_course
from py_moodle.ensure import ensure_label, ensure_section

load_dotenv(".env")
ms = MoodleSession.get("staging")
connection = (ms.session, ms.settings.url, ms.sesskey)
result = ensure_course(
    *connection, shortname="python-lab", fullname="Python lab",
    category_id=12, token=ms.token,
)
if result.status == "conflict":
    raise ValueError(result.differences)

course_id = result.course["id"]
section = ensure_section(
    *connection, course_id, name="Getting started", token=ms.token,
)
label = ensure_label(
    *connection, course_id, section.section["id"],
    name="Welcome", html="<p>Open the handouts before the first lab.</p>",
    scope="section", token=ms.token,
)
print(result.status, section.status, label.status)
```

Omitting `scope="section"` uses course-wide matching in the Python helpers.
To reuse lookups across a batch, see [provisioning](provisioning.md).
