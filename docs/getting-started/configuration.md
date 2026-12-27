# Configuration

Create a private `.env` in the directory where you run the CLI. Replace
these examples with your own staging site and test account. Keep the file
out of version control.

```dotenv
MOODLE_STAGING_URL=https://moodle.example.org
MOODLE_STAGING_USERNAME=replace-with-test-username
MOODLE_STAGING_PASSWORD=replace-with-test-password
# MOODLE_STAGING_CAS_URL=https://login.example.org/cas
# MOODLE_STAGING_WS_TOKEN=replace-with-authorised-token
```

The CLI reads `.env` automatically. In Python scripts, call
`load_dotenv(".env")` from `dotenv` before loading the profile, or supply
the variables through your shell or CI environment.

## Choose a profile

```bash
python-moodle --env staging doctor run
MOODLE_ENV=staging python-moodle courses list
```

An explicit `--env` takes precedence over `MOODLE_ENV`. The default profile
is `local`. Each profile uses its own `MOODLE_<ENV>_` prefix.

## Web login and REST permissions

| Setting | When to use it |
| --- | --- |
| `URL`, `USERNAME`, `PASSWORD` | Required for every profile. Use the Moodle base URL, including any installation subdirectory. |
| `CAS_URL` | Set this for a compatible CAS form login. Supply the CAS base URL without the final `/login`. |
| `WS_TOKEN` | Supply a token issued for the Moodle external service your workflow needs. |

A successful CAS login establishes a web session. It does not grant REST
permissions. The client uses a configured token first and otherwise tries
to obtain a mobile service token. If the site denies that request, operations
using forms or session AJAX can still work. For example, `courses list` can
use AJAX, while `users list` requires REST access.

For interactive MFA or custom sign-in screens, check with your Moodle
administrator which automated login methods the site allows. See
[diagnostics](../recipes.md#diagnosing-a-broken-environment) for common checks.
