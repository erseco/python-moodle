# AGENTS.md — python-moodle

Python library and CLI (`python-moodle`, or `py-moodle` for short) that manage Moodle through its web session, its REST service and
its AJAX endpoints. Python 3.11+. `CLAUDE.md` only imports this file.

[docs/development.md](docs/development.md) has the full contract: set-up, tests, transports and
diagnostics. Read the section you need before a non-trivial change.

## Architecture

New code has to fit these layers. Do not call `requests` or `session.get` from the feature modules, and
do not put Moodle logic in the CLI.

| Layer | Where | Role |
|---|---|---|
| CLI | `src/py_moodle/cli/` | Typer. One file per entity, registered in `app.py`; each command calls a public function and renders with `output.py` |
| Library | `course.py`, `section.py`, `module.py`, `user.py`, `enrolments.py`, `groups.py`, `cohorts.py`, `reports.py`… | One module per entity. Takes `session`, `base_url` and `sesskey` explicitly and raises `Moodle<Entity>Error` |
| Idempotent provisioning | `ensure.py`, `provision.py` | "Make it exist" flows, matched by a natural key, with a typed result (`created`, `reused`, `updated`, `conflict`) |
| Facade | `client.py`, `models.py`, `doctor.py` | `MoodleClient` with its namespaces, typed dataclasses and self-diagnosis |
| HTTP | `http.py`, `transport/`, `compat.py`, `config.py` | Where new requests go: timeouts, retries, redaction and HTML parsing by Moodle version |

- New requests go through `http.py`. It retries only read requests: a write is never repeated on its own.
  Some older modules still call the session directly; do not copy that.
- `transport/` separates the webservice, AJAX and HTML strategies. Some webservice functions need a
  capability or must be enabled in the site; where there is an AJAX fallback, keep it.
- HTML that depends on the Moodle version is parsed in `compat.py`. Add a fixture in
  `tests/unit/fixtures/html/` when you touch it.
- `session.py` keeps the authenticated session, the token and the `sesskey`; `auth.py` does the login,
  CAS included. Never use Selenium.

## Conventions

- Code, docstrings, comments and messages in English, even if the request is in another language.
- PEP 8, type hints and Google-style docstrings in every public function. `flake8` checks them.
- Lists are sorted by `id`, ascending, before they are returned.
- Every `list` command supports `--output table|json|yaml|csv` and `--fields`. Use `emit()` and the
  other helpers of `cli/output.py`; do not write JSON or CSV by hand in a command.
- Diagnostics go to stderr, through the `py_moodle*` loggers, which redact tokens, `sesskey` and
  passwords. Never `print()` a secret.
- Credentials come from `.env`, by environment (`MOODLE_LOCAL_*`, `MOODLE_STAGING_*`, `MOODLE_PROD_*`),
  chosen with `--env`. See `.env.example`.
- Keep dependencies to a minimum.

## Commands

```sh
pip install -e ".[dev]"
make format        # black and isort
make lint          # black, isort and flake8, without changes
make test-unit     # no Moodle, network or Docker
make upd           # Moodle in Docker, http://localhost
make test-local    # integration tests against it
make docs
```

## Tests

- **Unit** (`tests/unit/`): required for any new behavior. Mock HTTP with `StubSession` and
  `StubResponse`, as in `tests/unit/test_http.py`.
- **Integration** (`tests/test_*.py`): only when the behavior needs a real Moodle. They need
  `--integration`.
- Create temporary courses with the `create_temporary_course` fixture or under `course_creation_lock`,
  never with `create_course()` directly: Moodle fails when several workers create courses at once.
- The Docker legs of CI fail now and then when running in parallel. Try `gh run rerun --failed` before
  changing code for one of them.

## Adding an entity or a command

1. Put the logic in `src/py_moodle/<entity>.py`, with its requests through `http.py`.
2. Add `src/py_moodle/cli/<entities>.py` with a `typer.Typer()` app and register it in `cli/app.py`.
3. Resolve the session with `MoodleSession.get(ctx.obj["env"])` and render with `emit()`.
4. Add unit tests, and an integration test if it needs a real Moodle.
5. Update `docs/` and run `make docs` if the public API or the CLI changes.
