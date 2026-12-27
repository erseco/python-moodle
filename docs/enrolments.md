# Enrolments, groups and cohorts

Manual enrolments grant a user access to one course. Groups organise users
already enrolled in a course. Cohorts belong to the site or a course category.
A change to a cohort can affect every course using cohort synchronisation.

## REST service requirements

Enable REST and add the functions needed for your workflow to a Moodle
external service. Authorise a user with the corresponding capabilities and
set `MOODLE_<ENV>_WS_TOKEN` to that service's token alongside the usual login
credentials. The standard mobile service includes the group list function.
The write operations below require a service that explicitly includes them.

| Command | Moodle function | Required capability |
| --- | --- | --- |
| `enrolments enrol` | `enrol_manual_enrol_users` | `enrol/manual:enrol` and permission to assign the role |
| `enrolments unenrol` | `enrol_manual_unenrol_users` | `enrol/manual:unenrol` |
| `groups list` | `core_group_get_course_groups` | `moodle/course:managegroups` |
| `groups create` | `core_group_create_groups` | `moodle/course:managegroups` |
| `groups add-member` | `core_group_add_group_members` | `moodle/course:managegroups` |
| `groups remove-member` | `core_group_delete_group_members` | `moodle/course:managegroups` |
| `cohorts list` | `core_cohort_get_cohorts` | `moodle/cohort:view` or `moodle/cohort:manage` in all returned contexts |
| `cohorts create` | `core_cohort_create_cohorts` | `moodle/cohort:manage` |
| `cohorts add-member` | `core_cohort_add_cohort_members` | `moodle/cohort:assign` or `moodle/cohort:manage` |
| `cohorts remove-member` | `core_cohort_delete_cohort_members` | `moodle/cohort:assign` or `moodle/cohort:manage` |

## Preview changes

Use the IDs from your Moodle site. Every write supports `--dry-run` without
logging in or contacting Moodle. Remove that option to perform the change.
Enrolment changes, group removals and cohort membership changes prompt for
confirmation. Pass `--force` to those commands for non-interactive use.

```bash
python-moodle enrolments enrol --course-id 42 --user-id 8 --role-id 5 --dry-run
python-moodle enrolments enrol --course-id 42 --user-id 8 --role-id 5 --suspend --dry-run
python-moodle enrolments unenrol --course-id 42 --user-id 8 --dry-run
```

The course must have manual enrolment enabled. **Check the role and dates
before applying.** Moodle creates or updates the manual enrolment, assigns the
specified role and replaces its status and dates. Use `--time-start` and
`--time-end` with Unix timestamps to retain date restrictions. Both default to
zero, which clears restrictions. Even with `--suspend`, a missing enrolment
will be created. Unenrolling removes only the manual enrolment.

```bash
python-moodle groups list --course-id 42 --fields id,name --output csv
python-moodle groups create --course-id 42 --name "Lab A" --dry-run
python-moodle groups add-member --group-id 7 --user-id 8 --dry-run
python-moodle groups remove-member --group-id 7 --user-id 8 --dry-run
```

For a category cohort, supply `--category-id`. Omit it for a site-wide cohort.
The `--idnumber` is a unique external identifier. Membership operations use
the numeric Moodle ID returned by `cohorts list` or `cohorts create`.

```bash
python-moodle cohorts list --output json
python-moodle cohorts create --name "Spring" --idnumber spring-2027 --category-id 4 --dry-run
python-moodle cohorts add-member --cohort-id 6 --user-id 8 --dry-run
python-moodle cohorts remove-member --cohort-id 6 --user-id 8 --dry-run
```

## Python example

```python
from py_moodle import MoodleSession
from py_moodle.groups import list_groups

ms = MoodleSession.get("staging")
if not ms.token:
    raise RuntimeError("Configure a REST token for staging")
for group in list_groups(ms.session, ms.settings.url, ms.token, course_id=42):
    print(group["id"], group["name"])
```

The functions in `py_moodle.enrolments`, `py_moodle.groups` and
`py_moodle.cohorts` take the same first three arguments. Writes go directly
to Moodle without CLI confirmation and are never automatically retried.
