# Recipes

These examples use a [staging profile](getting-started/configuration.md).
Replace the sample IDs with values from that site before making changes.

## Diagnosing a broken environment

```bash
python-moodle --env staging doctor run --output json
```

An exit code of `0` can include warnings about optional services. A failed
critical check returns `1`. Incomplete profile settings return `2`. If a
REST command fails, check whether the configured token grants access to the
specific function. See [troubleshooting](troubleshooting.md).

## Inspect a course before changing it

```bash
python-moodle --env staging courses list
python-moodle --env staging courses show 42
python-moodle --env staging sections list --course-id 42 --output json --fields id,section,name
```

Use the section's `id` for `--section-id`. The `section` field is its
position. A course module has its own ID, called `cmid`.

## Export data for spreadsheets or shell pipelines

```bash
python-moodle --env staging --quiet courses list --output csv --fields id,shortname > courses.csv
python-moodle --env staging users list --course-id 42 --output json --fields id,fullname
```

`--fields` selects and orders columns in JSON, YAML and CSV output.
`users list` needs a REST token. Keep learner data private.

## Create a course and add a welcome label

These commands write to Moodle. Use the course ID returned by the first
command in place of `42` and the section ID from the second in place of `73`.

```bash
python-moodle --env staging courses ensure \
  --shortname python-lab --fullname "Python lab" --category-id 12
python-moodle --env staging sections ensure --course-id 42 --name "Getting started"
python-moodle --env staging modules ensure label \
  --course-id 42 --section-id 73 --name Welcome --html "<p>Welcome!</p>"
```

A name or category mismatch for an existing shortname returns `conflict`
and exit code `1`. Review the differences before using `courses ensure --update`
to change the full name or category.

## Upload materials into a folder

Create or reuse a folder, then use its returned `cmid` in place of `85`.
Only run `add-file` when you intend to upload a file.

```bash
python-moodle --env staging modules ensure folder \
  --course-id 42 --section-id 73 --name Handouts
python-moodle --env staging folders add-file --cmid 85 --file ./syllabus.pdf
python-moodle --env staging folders list-content 85
```

## Preview a SCORM upload

```bash
python-moodle --env staging modules add scorm \
  --course-id 42 --section-id 73 --name "Lab 1" \
  --file ./lab.zip --dry-run --output json
```

The file must exist locally. Remove `--dry-run` to upload it. The CLI
chooses the web service when a token is available and the session upload
otherwise. To reuse an existing activity, use `modules ensure scorm` with
the same course ID, section ID, name and file. This leaves an existing
package unchanged.

For larger jobs, see [course manifests](provisioning.md),
[enrolments and groups](enrolments.md) and [learner reports](reports.md).
