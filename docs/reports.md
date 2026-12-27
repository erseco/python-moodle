# Grades and activity completion

Use these read-only commands to inspect one learner in one course. Both IDs must be positive. The commands require a web service token with the corresponding function enabled. Moodle still checks the caller's permissions and group visibility.

## Grades

```bash
python-moodle --env prod reports grades --course-id 42 --user-id 8 \
  --output csv --fields id,itemname,graderaw,grademax
```

The [user grade report](https://github.com/moodle/moodle/blob/MOODLE_503_STABLE/public/grade/report/user/classes/external/user.php#L454-L531) uses `gradereport_user_get_grade_items`. Viewing another learner's grades requires `gradereport/user:view` and `moodle/grade:viewall` in the course.

Each row contains `courseid`, `userid`, `id` (grade item), `cmid` (course module, when available), `itemtype`, `itemname`, `graderaw`, `grademin`, `grademax` and `gradeformatted`. A missing raw grade stays null. Zero is a valid grade. The export omits names of learners and written feedback.

## Activity completion

```bash
python-moodle --env prod reports completion --course-id 42 --user-id 8 \
  --output json --fields cmid,modname,status,timecompleted
```

The [activity completion service](https://github.com/moodle/moodle/blob/MOODLE_503_STABLE/public/completion/classes/external.php#L230-L340) uses `core_completion_get_activities_completion_status`. Viewing another learner's activity completion requires `report/progress:view`.

Each row contains `courseid`, `userid`, `cmid`, `modname`, `state`, `status`, `tracking` and `timecompleted` (Unix timestamp). The state codes are 0 for incomplete, 1 for complete, 2 for passed and 3 for failed. Other values retain their code and use the label `unknown`. Only activities reported by Moodle appear. An empty result does not establish that the learner has completed the course.

The default table shows key columns. Use `--fields` with JSON, YAML or CSV to select and order fields. Keep exported learner data private.
