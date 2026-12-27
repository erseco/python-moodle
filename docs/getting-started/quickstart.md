# Quick start

After [installation](installation.md) and [configuration](configuration.md),
check the staging profile and find a course you are allowed to inspect.

```bash
python-moodle --env staging doctor run
python-moodle --env staging courses list --output json --fields id,shortname
```

## Find the section ID

Replace `42` with the course ID from the previous command.

```bash
python-moodle --env staging courses show 42
python-moodle --env staging sections list --course-id 42
```

If a section shows **ID 73** and **Position 1**, use `--section-id 73`.
In JSON, `id` identifies the section and `section` is its position.

## Preview a welcome label

```bash
python-moodle --env staging modules ensure label \
  --course-id 42 --section-id 73 --name Welcome \
  --html "<p>Welcome to the course.</p>" --dry-run --output json
```

This preview checks the command locally. To create or reuse the label,
confirm the IDs and remove `--dry-run`. An existing label with the same
name in that section keeps its current content.

## Read courses from Python

```python
from dotenv import load_dotenv
from py_moodle import MoodleClient

load_dotenv(".env")
with MoodleClient.from_env("staging") as moodle:
    for course in moodle.courses.list():
        print(course["id"], course["shortname"])
```

Continue with the [examples](../examples.md), [recipes](../recipes.md)
or [CLI reference](../cli.md).
