# src/moodle/upload.py
"""
File uploading module for Moodle CLI using the webservice endpoint.

This method requires a webservice token with 'core_files_upload' capability.
"""

import mimetypes
import os
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from urllib.parse import urlencode

import requests
from requests_toolbelt.multipart.encoder import MultipartEncoder

from .config import DEFAULT_UPLOAD_TIMEOUT
from .http import MoodleHttpError, request_form_post


class MoodleUploadError(Exception):
    """Exception for webservice upload errors."""


class ProgressTracker:
    """
    A file-like object that tracks the progress of reads and calls a callback.
    This is used to monitor file uploads with a progress bar.
    """

    def __init__(
        self, file_path: str, progress_callback: Optional[Callable[[int], None]] = None
    ):
        self._file = open(file_path, "rb")
        self.size = os.fstat(self._file.fileno()).st_size
        self.read_so_far = 0
        self.callback = progress_callback

    def read(self, size=-1):
        # MultipartEncoder calculates Content-Length before the first read.
        # Avoid hanging or sending an invalid body if a file changes mid-upload.
        remaining = self.size - self._file.tell()
        size = remaining if size < 0 else min(remaining, size)
        chunk = self._file.read(size)
        if size and not chunk:
            raise OSError("File was truncated during upload.")
        if chunk:
            bytes_read = len(chunk)
            self.read_so_far += bytes_read
            if self.callback:
                self.callback(bytes_read)
        return chunk

    def __len__(self):
        return self.size

    def __getattr__(self, attr):
        # Delegate other file-like attributes (e.g., 'name') to the underlying file object
        return getattr(self._file, attr)


def post_multipart(
    session: Any,
    url: str,
    *,
    path: Path,
    file_field: str,
    fields: Dict[str, str],
    timeout: tuple,
    progress_callback: Optional[Callable[[int], None]],
) -> Any:
    """Stream a single file to Moodle and decode the JSON response.

    The encoder supplies Content-Length without buffering the body. Track
    file bytes only, excluding form fields and multipart framing. A consumed
    upload must never be replayed automatically, even on a 307 redirect.
    """
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    try:
        with closing(ProgressTracker(str(path), progress_callback)) as tracker:
            body = MultipartEncoder(
                fields={**fields, file_field: (path.name, tracker, mime)}
            )
            response = request_form_post(
                session,
                url,
                data=body,
                headers={"Content-Type": body.content_type},
                timeout=timeout,
                allow_redirects=False,
            )
        if 300 <= response.status_code < 400:
            raise MoodleUploadError(
                "Upload redirected. Check the Moodle URL and login."
            )
        return response.json()
    except MoodleHttpError as exc:
        raise MoodleUploadError(f"Upload failed: {exc}") from exc
    except (OSError, ValueError) as exc:
        raise MoodleUploadError(f"Upload failed ({type(exc).__name__}).") from exc


def upload_file_webservice(
    base_url: str,
    token: str,
    file_path: str,
    timeout: tuple = DEFAULT_UPLOAD_TIMEOUT,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> int:
    """
    Uploads a file to the user's private draft area using webservice/upload.php
    and returns its draft itemid.

    Args:
        base_url: The base URL of the Moodle instance.
        token: A valid Moodle webservice token.
        file_path: The local path to the file to upload.
        timeout: Request timeout in seconds. Defaults to the shared upload
            timeout policy (30s to connect, 1h to upload).
        progress_callback: Optional function to call with bytes uploaded.

    Returns:
        The integer itemid of the newly created draft area.

    Raises:
        MoodleUploadError: If the upload fails or the response is invalid.
    """
    path = Path(file_path)
    if not path.is_file():
        raise MoodleUploadError(f"File not found at: {file_path}")

    query = urlencode({"token": token, "filearea": "draft"})
    data = post_multipart(
        requests,
        f"{base_url}/webservice/upload.php?{query}",
        path=path,
        file_field="file",
        fields={},
        timeout=timeout,
        progress_callback=progress_callback,
    )
    if isinstance(data, dict) and "exception" in data:
        message = str(data.get("message", "Unknown error"))
        raise MoodleUploadError(f"Moodle API Error: {message}")

    if not isinstance(data, list) or not data:
        raise MoodleUploadError("Unexpected upload response format.")

    try:
        return int(data[0]["itemid"])
    except (TypeError, ValueError, KeyError) as exc:
        raise MoodleUploadError("Invalid itemid in webservice response.") from exc


__all__ = ["MoodleUploadError", "ProgressTracker", "upload_file_webservice"]
