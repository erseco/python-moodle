"""Measure upload memory with the same Requests preparation and a local byte sink.

Run after installing the project: python benchmarks/upload.py --size-mib 100 --repeat 5
No Moodle instance, credentials, or network access are needed. Timing includes
multipart encoding and reading but excludes network latency and server work.
"""

import argparse
import json
import mimetypes
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from unittest.mock import patch

import requests
import requests_toolbelt

from py_moodle.upload import upload_file_webservice

MIB = 1024 * 1024


def measure(mode, size):
    """Prepare a fresh multipart body and consume it in 16 KiB blocks."""

    def drain(session, request, **kwargs):
        body = request.body
        if isinstance(body, bytes):
            view = memoryview(body)
            blocks = (view[slice(i, i + 16384)] for i in range(0, len(view), 16384))
        else:
            blocks = iter(lambda: body.read(16384), b"")
        count = sum(map(len, blocks))
        if count != int(request.headers["Content-Length"]) or count < size * MIB:
            raise RuntimeError("Incomplete multipart body")
        response = requests.Response()
        response.status_code = 200
        response._content = b'[{"itemid": 123}]'
        return response

    mimetypes.init()
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "package.zip"
        with path.open("wb") as file:
            file.truncate(size * MIB)

        with patch.object(requests.Session, "send", drain):
            tracemalloc.start()
            start = time.perf_counter()
            if mode == "streamed":
                upload_file_webservice("https://moodle.invalid", "test", str(path))
            else:
                with path.open("rb") as file:
                    requests.post(
                        "https://moodle.invalid/webservice/upload.php",
                        params={"token": "test", "filearea": "draft"},
                        files={"file": (path.name, file, "application/zip")},
                        timeout=(30, 3600),
                    )
            elapsed = time.perf_counter() - start
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

    result = {"peak_python_mib": peak / MIB, "seconds": elapsed}
    if sys.platform in ("linux", "darwin"):
        import resource

        maximum = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        result["peak_rss_mib"] = maximum / (MIB if sys.platform == "darwin" else 1024)
    return result


def main():
    """Report per-mode medians from fresh Python processes as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mib", type=int, default=100)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument(
        "--mode", choices=["buffered", "streamed"], help=argparse.SUPPRESS
    )
    args = parser.parse_args()
    if args.size_mib < 1 or args.repeat < 1:
        parser.error("Size and repeat count must be positive")
    if args.mode:
        print(json.dumps(measure(args.mode, args.size_mib)))
        return

    report = {
        "python": platform.python_version(),
        "requests": requests.__version__,
        "requests_toolbelt": requests_toolbelt.__version__,
        "size_mib": args.size_mib,
        "repeat": args.repeat,
    }
    for mode in ("buffered", "streamed"):
        command = [
            sys.executable,
            __file__,
            "--mode",
            mode,
            "--size-mib",
            str(args.size_mib),
        ]
        results = [
            json.loads(subprocess.check_output(command)) for _ in range(args.repeat)
        ]
        report[mode] = {
            key: round(statistics.median(item[key] for item in results), 4)
            for key in results[0]
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
