"""Exercise both Moodle upload transports through a real Requests preparation."""

import json
from email import policy
from email.parser import BytesParser
from unittest.mock import Mock

import pytest
import requests
from typer.testing import CliRunner

from py_moodle.cli.app import app
from py_moodle.draftfile import upload_file_to_draft_area
from py_moodle.scorm import MoodleScormError
from py_moodle.upload import MoodleUploadError, upload_file_webservice


@pytest.mark.parametrize("ajax", [False, True])
def test_upload_streams_file_bytes_and_preserves_fields(tmp_path, monkeypatch, ajax):
    """The wire payload, callback counts and known Content-Length must agree."""
    path = tmp_path / "course.zip"
    payload = bytes(range(256)) * 1024
    path.write_bytes(payload)
    progress = []
    trackers = []
    monkeypatch.setattr("py_moodle.draftfile.detect_upload_repo", lambda *args: 77)

    def send(session, request, **kwargs):
        assert request.method == "POST"
        assert not progress
        assert "Transfer-Encoding" not in request.headers
        assert kwargs["timeout"] == (5, 15)
        assert not kwargs["allow_redirects"]
        file_key = "repo_upload_file" if ajax else "file"
        trackers.append(request.body.fields[file_key][1])
        body = b"".join(iter(lambda: request.body.read(8192), b""))
        assert len(body) == int(request.headers["Content-Length"])
        header = f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode()
        message = BytesParser(policy=policy.default).parsebytes(header + body)
        fields = {
            part.get_param("name", header="content-disposition"): part
            for part in message.iter_parts()
        }
        assert fields[file_key].get_filename() == path.name
        assert fields[file_key].get_payload(decode=True) == payload
        response = requests.Response()
        response.status_code = 200
        if ajax:
            assert request.url.endswith("repository_ajax.php?action=upload")
            assert fields["repo_id"].get_content() == "77"
            assert fields["sesskey"].get_content() == "session-key"
            assert fields["itemid"].get_content() == "18"
            assert fields["ctx_id"].get_content() == "12"
            response._content = b'{"id": 18, "filename": "course.zip"}'
        else:
            assert request.url.endswith("webservice/upload.php")
            assert fields["token"].get_content() == "ws-key"
            assert fields["filearea"].get_content() == "draft"
            response._content = b'[{"itemid": 18}]'
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    kwargs = {
        "file_path": str(path),
        "progress_callback": progress.append,
        "timeout": (5, 15),
    }
    if ajax:
        with requests.Session() as session:
            assert upload_file_to_draft_area(
                session,
                "https://moodle.invalid",
                "session-key",
                4,
                12,
                itemid=18,
                **kwargs,
            ) == (18, path.name)
    else:
        assert (
            upload_file_webservice("https://moodle.invalid", "ws-key", **kwargs) == 18
        )

    assert len(trackers) == 1 and trackers[0].closed
    assert sum(progress) == len(payload)
    assert 0 < max(progress) <= 8192


@pytest.mark.parametrize("failure", ["timeout", "redirect", "truncated"])
def test_failed_upload_closes_file_without_replay(tmp_path, monkeypatch, failure):
    """A consumed upload cannot be retried safely."""
    path = tmp_path / "package.zip"
    path.write_bytes(b"x" * 32768)
    trackers = []

    def send(session, request, **kwargs):
        trackers.append(request.body.fields["file"][1])
        request.body.read(1024)
        if failure == "timeout":
            raise requests.Timeout("failed")
        if failure == "truncated":
            path.write_bytes(b"")
            request.body.read(32768)
        response = requests.Response()
        response.status_code = 307
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    with pytest.raises(MoodleUploadError) as exc:
        upload_file_webservice("https://moodle.invalid", "ws-key", str(path))
    assert "ws-key" not in str(exc.value)
    assert len(trackers) == 1 and trackers[0].closed


@pytest.mark.parametrize("token", [None, "ws-key"])
@pytest.mark.parametrize("fail", [False, True])
def test_cli_selects_one_scorm_transport(tmp_path, monkeypatch, token, fail):
    """Select the backend before upload and preserve structured output."""
    package = tmp_path / "package.zip"
    package.write_bytes(b"PK\x03\x04\xff")
    ms = Mock(token=token)
    ws = Mock(return_value=123)
    ajax = Mock(return_value=123)
    selected, other = (ws, ajax) if token else (ajax, ws)
    if fail:
        selected.side_effect = MoodleScormError("Upload failed")
    monkeypatch.setattr("py_moodle.cli.modules.MoodleSession.get", lambda env: ms)
    monkeypatch.setattr("py_moodle.cli.modules.add_scorm", ws)
    monkeypatch.setattr("py_moodle.cli.modules.add_scorm_ajax", ajax)
    result = CliRunner().invoke(
        app,
        [
            "modules",
            "add",
            "scorm",
            "--course-id",
            "5",
            "--section-id",
            "23",
            "--name",
            "Demo",
            "--file",
            str(package),
            "--output",
            "json",
        ],
    )
    selected.assert_called_once()
    assert selected.call_args.kwargs["file_path"] == str(package)
    other.assert_not_called()
    if fail:
        assert result.exit_code == 1
        assert "Upload failed" in result.output
    else:
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {
            "cmid": 123,
            "course_id": 5,
            "section_id": 23,
            "name": "Demo",
        }


@pytest.mark.parametrize(
    "response",
    [
        {
            "error": "Invalid token ws-secret",
            "errorcode": "invalidtoken",
            "stacktrace": "private",
        },
        {"exception": "moodle_exception", "message": "Invalid token ws-secret"},
    ],
)
def test_moodle_upload_error_preserves_reason_without_token(
    tmp_path, monkeypatch, response
):
    package = tmp_path / "doc.txt"
    package.write_text("test")
    monkeypatch.setattr("py_moodle.upload.post_multipart", Mock(return_value=response))
    with pytest.raises(MoodleUploadError, match="Invalid token") as result:
        upload_file_webservice("https://moodle.invalid", "ws-secret", str(package))
    assert "ws-secret" not in str(result.value)
    assert "private" not in str(result.value)


def test_cli_binary_paths_are_not_opened_as_text(tmp_path, monkeypatch):
    """Preserve parent directories and share one draft across initial files."""
    paths = [tmp_path / "lab 1.pdf", tmp_path / "lab 2.zip"]
    for path in paths:
        path.write_bytes(b"\xff\x00\xfe")
    ms = Mock(sesskey="session-key")
    ms.settings.url = "https://moodle.invalid"
    monkeypatch.setattr("py_moodle.session.MoodleSession.get", lambda env: ms)
    context = Mock(return_value=44)
    upload = Mock()
    folder = Mock(return_value=13)
    add = Mock(return_value=(True, paths[0].name))
    resource = Mock(return_value=14)
    for name, operation in [
        ("folders.get_course_context_id", context),
        ("folders.upload_file_to_draft_area", upload),
        ("folders.add_folder", folder),
        ("folders.add_file_to_folder", add),
        ("resources.add_resource", resource),
    ]:
        monkeypatch.setattr(f"py_moodle.cli.{name}", operation)
    options = ["--course-id", "8", "--section-id", "23", "--name", "Demo"]
    args = ["--file", str(paths[0])]
    for command in [
        ["folders", "add", *options, *args, "--file", str(paths[1])],
        ["folders", "add-file", "--cmid", "13", *args],
        ["resources", "add", *options, *args],
    ]:
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 0, result.output
    context.assert_called_once_with(ms.session, ms.settings.url, 8)
    for call, path in zip(upload.call_args_list, paths):
        assert call.args == (ms.session, ms.settings.url, ms.sesskey, 8, 44, str(path))
        assert call.kwargs["itemid"] == folder.call_args.kwargs["files_itemid"]
    assert upload.call_count == len(paths)
    assert add.call_args.args[4] == str(paths[0])
    assert resource.call_args.kwargs["file_path"] == str(paths[0])
