# Installation

Use Python 3.11 or later. These commands create an isolated environment on
macOS or Linux and install the latest release from PyPI.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install python-moodle
python-moodle --help
```

The package provides two equivalent commands, `python-moodle` and `py-moodle`.
Python scripts import `py_moodle`.

## Run the development version

If your release lacks a command documented on the main branch, install the
checkout in your active virtual environment.

```bash
git clone https://github.com/erseco/python-moodle.git
cd python-moodle
python -m pip install -e ".[dev]"
python-moodle --help
```

Continue with [configuration](configuration.md).
