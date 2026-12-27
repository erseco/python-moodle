# Roadmap

The [compatibility table](https://github.com/erseco/python-moodle#compatibility)
lists the exact combinations exercised by CI. This page describes development
priorities, without committing to release dates.

## Available on the development branch

| Area | Current scope |
| --- | --- |
| Course setup | [Plan, apply and export](provisioning.md), CSV metadata and YAML/JSON manifests |
| Content | Labels, folders, resources, pages, URLs, assignments and SCORM |
| Membership | [Manual enrolments, groups and cohorts](enrolments.md) through authorised services |
| Reporting | Per-user [grade items and activity completion](reports.md) |
| Uploads | Bounded multipart streaming over REST and session AJAX |
| Reliability | Section-scoped matching, batch indexes and read-only verification after writes |

## Proposed next steps

| Feature | What needs verification before release |
| --- | --- |
| In-place SCORM replacement | Keep the module ID and check attempts, grades and completion before and after compatible package changes. Reject incompatible changes before writing. |
| Groupings and cohort sync | Verify membership effects across courses, including suspended users. |
| Backup and restore | Exercise asynchronous tasks, large archives, user-data exclusions and restore conflicts in a disposable site. |
| Quizzes and question banks | Test shared question versions and avoid changes to active attempts. |
| H5P, books, forums and lessons | Round-trip embedded files and per-activity settings on both LTS branches. |
| eXeLearning | Detect an installed activity plugin, validate ELPX import and keep it optional. |
| Compatibility | Expand tests for Spanish-language sites, editing teachers and sites with REST disabled. |

## Development checks

The CI summary reports unit coverage. The integration suite uses disposable
Moodle sites. Run the [upload benchmark](https://github.com/erseco/python-moodle/blob/main/benchmarks/upload.py)
to compare process memory and multipart preparation before changing the upload path.
Keep network and server measurements separate from local encoding results.
