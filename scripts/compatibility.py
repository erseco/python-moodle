"""Generate the integration matrix and the matching README table."""

import argparse
import json
import os
from pathlib import Path

# Moodle tag, Python, PostgreSQL, support track.
TARGETS = (
    ("4.5.17", "3.11", "16", "LTS"),
    ("5.0.12", "3.13", "16", "Legacy"),
    ("5.1.10", "3.13", "16", "Security"),
    ("5.2.6", "3.14", "16", "Stable"),
    ("5.3.2", "3.15", "17", "LTS"),
    ("main", "3.15", "17", "Experimental"),
)
README = Path(__file__).resolve().parents[1] / "README.md"
BEGIN = "<!-- moodle-matrix:start -->"
END = "<!-- moodle-matrix:end -->"


def targets(extended=False):
    """Emit the same pinned images for CI and documentation."""
    for version, python, postgres, track in TARGETS:
        weekly = track in {"Legacy", "Experimental"}
        if weekly and not extended:
            continue
        tag = "main" if version == "main" else f"v{version}"
        yield {
            "python-version": python,
            "moodle-image": f"erseco/alpine-moodle:{tag}",
            "moodle-label": f"Moodle {version}",
            "moodle-cache-key": f"moodle-{version}-pg{postgres}",
            "postgres-image": f"postgres:{postgres}-alpine",
            "run-examples": version.startswith("5.3."),
            "track": track,
            "frequency": "Weekly / manual / matrix changes" if weekly else "Every PR",
        }


def render():
    """Generate a GitHub-flavoured Markdown table."""
    rows = [
        BEGIN,
        "| Moodle | Track | Python | PostgreSQL | Integration tests |",
        "| --- | --- | --- | --- | --- |",
    ]
    for job in targets(extended=True):
        version = job["moodle-label"].split()[-1]
        db = job["postgres-image"].split(":")[1].split("-")[0]
        rows.append(
            f"| {version} | {job['track']} | {job['python-version']} | {db} | {job['frequency']} |"
        )
    return "\n".join(rows + [END])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Update the README table")
    parser.add_argument("--check", action="store_true", help="Check README consistency")
    parser.add_argument(
        "--extended", action="store_true", help="Include all Moodle images"
    )
    args = parser.parse_args()
    if args.write or args.check:
        original = README.read_text(encoding="utf-8")
        start = original.index(BEGIN)
        end = original.index(END, start) + len(END)
        updated = original[:start] + render() + original[end:]
        if args.write:
            README.write_text(updated, encoding="utf-8")
        elif updated != original:
            raise SystemExit("Run python scripts/compatibility.py --write")
    else:
        extended = args.extended or os.environ.get("GITHUB_EVENT_NAME") in {
            "schedule",
            "workflow_dispatch",
        }
        print(json.dumps({"include": list(targets(extended))}))
