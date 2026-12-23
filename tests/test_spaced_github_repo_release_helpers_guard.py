#!/usr/bin/env python3
"""Offline guards for the never-tested command and release helpers of
scripts/spaced_github_repo.py (run_command, _export_public_key,
_fetch_latest_release).

The loaded module's own `subprocess` and `urllib` globals are swapped for
recording stand-ins in setUp/tearDown, so no command is executed, no network
request is made, no GitHub token is read and no GPG keyring is created.
urllib.parse and urllib.error stay real: the script decides the tag quoting and
which error types it catches, and the guards pin that.
"""

from __future__ import annotations

import email.message
import importlib.util
import pathlib
import tempfile
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = REPOSITORY_ROOT / "scripts" / "spaced_github_repo.py"
SPEC = importlib.util.spec_from_file_location("spaced_github_repo", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
repo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(repo)

ORIGINAL_SUBPROCESS = repo.subprocess
ORIGINAL_URLLIB = repo.urllib


class FakeCompleted:
    """Stand-in for subprocess.CompletedProcess."""

    def __init__(self, returncode: int = 0, stdout: Any = "", stderr: Any = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class RecordingSubprocess:
    """Stand-in for the module global `subprocess`: records one run call."""

    def __init__(self, result: FakeCompleted | None = None,
                 error: BaseException | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def run(self, command: list[str], **kwargs: Any) -> FakeCompleted:
        self.calls.append({"command": list(command), "kwargs": kwargs})
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


class FakeResponse:
    """Stand-in for the context-managed urlopen response."""

    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.entered = False
        self.closed = False

    def __enter__(self) -> "FakeResponse":
        self.entered = True
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        self.closed = True
        return False

    def read(self) -> bytes:
        return self.payload


class RecordingUrlopen:
    """Stand-in for urllib.request.urlopen: records request and timeout."""

    def __init__(self, response: FakeResponse | None = None,
                 error: BaseException | None = None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def __call__(self, request: Any, timeout: Any = None) -> FakeResponse:
        self.calls.append({"request": request, "timeout": timeout})
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


def urllib_shim(urlopen: RecordingUrlopen) -> types.ModuleType:
    """A `urllib` global keeping parse/error real and urlopen recorded."""
    shim = types.ModuleType("urllib")
    shim.parse = urllib.parse
    shim.error = urllib.error
    shim.request = types.SimpleNamespace(
        Request=urllib.request.Request, urlopen=urlopen
    )
    return shim


def headers_of(request: Any) -> dict[str, str]:
    return {key.lower(): value for key, value in request.headers.items()}


class ReleaseHelperGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        repo.subprocess = ORIGINAL_SUBPROCESS
        repo.urllib = ORIGINAL_URLLIB

    def tearDown(self) -> None:
        repo.subprocess = ORIGINAL_SUBPROCESS
        repo.urllib = ORIGINAL_URLLIB

    def install_subprocess(self, result: FakeCompleted | None = None,
                           error: BaseException | None = None) -> RecordingSubprocess:
        recorder = RecordingSubprocess(result, error)
        repo.subprocess = recorder
        return recorder

    def install_urlopen(self, response: FakeResponse | None = None,
                        error: BaseException | None = None) -> RecordingUrlopen:
        recorder = RecordingUrlopen(response, error)
        repo.urllib = urllib_shim(recorder)
        return recorder


class RunCommandTests(ReleaseHelperGuardTests):
    def test_success_returns_stdout_verbatim(self) -> None:
        recorder = self.install_subprocess(
            FakeCompleted(returncode=0, stdout="  refs/x\n", stderr="ignored")
        )
        self.assertEqual(
            repo.run_command(["ostree", "refs", "--repo=r"]), "  refs/x\n"
        )
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(
            recorder.calls[0]["command"], ["ostree", "refs", "--repo=r"]
        )
        self.assertEqual(
            recorder.calls[0]["kwargs"],
            {"cwd": None, "check": False, "capture_output": True, "text": True},
        )

    def test_cwd_is_passed_through_and_never_checked_by_the_script(self) -> None:
        recorder = self.install_subprocess(FakeCompleted(returncode=0, stdout="ok\n"))
        with tempfile.TemporaryDirectory() as tmp:
            cwd = pathlib.Path(tmp)
            self.assertEqual(repo.run_command(["ostree", "init"], cwd=cwd), "ok\n")
        self.assertEqual(recorder.calls[0]["kwargs"],
                         {"cwd": cwd, "check": False, "capture_output": True, "text": True})

    def test_zero_returncode_with_empty_stdout_is_not_a_failure(self) -> None:
        self.install_subprocess(FakeCompleted(returncode=0, stdout="", stderr="warn\n"))
        self.assertEqual(repo.run_command(["ostree", "fsck"]), "")

    def test_nonzero_joins_returncode_joined_command_and_both_streams(self) -> None:
        self.install_subprocess(
            FakeCompleted(
                returncode=3,
                stdout=" out line \nsecond\n\n",
                stderr=" err line\n",
            )
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo.run_command(["ostree", "commit", "-m", "msg"])
        self.assertEqual(
            str(caught.exception),
            "command failed (3): ostree commit -m msg\nout line \nsecond\nerr line",
        )

    def test_nonzero_with_only_stdout_streams_out_the_stderr_gap(self) -> None:
        self.install_subprocess(
            FakeCompleted(returncode=1, stdout="only out\n", stderr="   \n")
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo.run_command(["gpg", "--export"])
        self.assertEqual(str(caught.exception), "command failed (1): gpg --export\nonly out")

    def test_nonzero_with_only_stderr_keeps_the_command(self) -> None:
        self.install_subprocess(
            FakeCompleted(returncode=1, stdout="", stderr="fatal: refs\n")
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo.run_command(["ostree", "fsck"])
        self.assertEqual(
            str(caught.exception), "command failed (1): ostree fsck\nfatal: refs"
        )

    def test_nonzero_without_output_has_no_trailing_detail(self) -> None:
        self.install_subprocess(FakeCompleted(returncode=2, stdout="", stderr=""))
        with self.assertRaises(repo.CatalogError) as caught:
            repo.run_command(["ostree", "fsck"])
        self.assertEqual(str(caught.exception), "command failed (2): ostree fsck")

    def test_oserror_from_run_names_argv0_and_chains_the_error(self) -> None:
        error = OSError(2, "No such file or directory")
        self.install_subprocess(error=error)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.run_command(["ostree", "init", "--repo=x"])
        self.assertEqual(
            str(caught.exception),
            "cannot execute ostree: [Errno 2] No such file or directory",
        )
        self.assertIs(caught.exception.__cause__, error)


class ExportPublicKeyTests(ReleaseHelperGuardTests):
    KEY_ID = "A1B2C3D4E5F6A7B8"

    def test_homedir_flag_is_inserted_before_export_and_capture_is_binary(self) -> None:
        recorder = self.install_subprocess(
            FakeCompleted(returncode=0, stdout=b"PK\x01key", stderr=b"ignored")
        )
        self.assertEqual(
            repo._export_public_key(self.KEY_ID, pathlib.Path("/tmp/keyring")),
            b"PK\x01key",
        )
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(
            recorder.calls[0]["command"],
            ["gpg", "--batch", "--homedir", "/tmp/keyring", "--export", self.KEY_ID],
        )
        self.assertEqual(recorder.calls[0]["kwargs"],
                         {"check": False, "capture_output": True})

    def test_no_homedir_omits_the_flag_entirely(self) -> None:
        recorder = self.install_subprocess(FakeCompleted(returncode=0, stdout=b"PK"))
        repo._export_public_key(self.KEY_ID, None)
        self.assertEqual(
            recorder.calls[0]["command"],
            ["gpg", "--batch", "--export", self.KEY_ID],
        )
        self.assertNotIn("--homedir", recorder.calls[0]["command"])

    def test_success_returns_the_stdout_bytes_untouched(self) -> None:
        exported = b"\x00\x01\xff GPG KEY \x00"
        self.install_subprocess(
            FakeCompleted(returncode=0, stdout=exported, stderr=b"note\n")
        )
        self.assertIs(repo._export_public_key(self.KEY_ID, pathlib.Path("/tmp/k")), exported)

    def test_nonzero_returncode_reports_decoded_stripped_stderr(self) -> None:
        self.install_subprocess(
            FakeCompleted(
                returncode=2, stdout=b"PK", stderr=b"  gpg: error decoding key  \n"
            )
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo._export_public_key(self.KEY_ID, pathlib.Path("/tmp/keyring"))
        self.assertEqual(
            str(caught.exception),
            f"cannot export GPG public key {self.KEY_ID}: gpg: error decoding key",
        )

    def test_empty_stdout_even_with_zero_returncode_reports_stderr(self) -> None:
        self.install_subprocess(
            FakeCompleted(returncode=0, stdout=b"", stderr=b"no public key found\n")
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo._export_public_key(self.KEY_ID, pathlib.Path("/tmp/keyring"))
        self.assertEqual(
            str(caught.exception),
            f"cannot export GPG public key {self.KEY_ID}: no public key found",
        )

    def test_empty_stdout_and_stderr_leaves_the_detail_empty(self) -> None:
        self.install_subprocess(FakeCompleted(returncode=0, stdout=b"", stderr=b""))
        with self.assertRaises(repo.CatalogError) as caught:
            repo._export_public_key(self.KEY_ID, None)
        self.assertEqual(
            str(caught.exception), f"cannot export GPG public key {self.KEY_ID}: "
        )

    def test_undecodable_stderr_is_replaced_not_dropped(self) -> None:
        self.install_subprocess(
            FakeCompleted(returncode=1, stdout=b"PK", stderr=b"gpg: \xff bad byte\n")
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo._export_public_key(self.KEY_ID, None)
        self.assertEqual(
            str(caught.exception),
            f"cannot export GPG public key {self.KEY_ID}: gpg: \ufffd bad byte",
        )

    def test_oserror_from_run_names_gpg_and_chains_the_error(self) -> None:
        error = OSError(13, "Permission denied")
        self.install_subprocess(error=error)
        with self.assertRaises(repo.CatalogError) as caught:
            repo._export_public_key(self.KEY_ID, pathlib.Path("/tmp/keyring"))
        self.assertEqual(
            str(caught.exception), "cannot execute gpg: [Errno 13] Permission denied"
        )
        self.assertIs(caught.exception.__cause__, error)


class FetchLatestReleaseTests(ReleaseHelperGuardTests):
    REPOSITORY = "crhy/SpacedBazaar"
    LATEST_URL = "https://api.github.com/repos/crhy/SpacedBazaar/releases/latest"
    API_HEADERS = {
        "accept": "application/vnd.github+json",
        "user-agent": "SpacedBazaar-flatpak-repository/1",
        "x-github-api-version": "2022-11-28",
    }

    def fetch(self, token: str | None = None, tag: str | None = None) -> Any:
        return repo._fetch_latest_release(self.REPOSITORY, token, tag)

    def request_of(self, recorder: RecordingUrlopen) -> Any:
        self.assertEqual(len(recorder.calls), 1)
        return recorder.calls[0]["request"]

    def test_latest_endpoint_when_no_tag_with_a_45_second_timeout(self) -> None:
        recorder = self.install_urlopen(FakeResponse(b'{"tag_name": "v1"}'))
        self.fetch()
        self.assertEqual(recorder.calls[0]["timeout"], 45)
        self.assertEqual(self.request_of(recorder).full_url, self.LATEST_URL)

    def test_plain_tag_uses_the_tags_endpoint(self) -> None:
        recorder = self.install_urlopen(FakeResponse(b'{"tag_name": "v1.2.3"}'))
        self.fetch(tag="v1.2.3")
        self.assertEqual(
            self.request_of(recorder).full_url,
            "https://api.github.com/repos/crhy/SpacedBazaar/releases/tags/v1.2.3",
        )

    def test_tag_quoting_escapes_slashes_spaces_and_symbols(self) -> None:
        recorder = self.install_urlopen(FakeResponse(b'{"tag_name": "rel/1.0 beta"}'))
        self.fetch(tag="rel/1.0 beta")
        self.assertEqual(
            self.request_of(recorder).full_url,
            "https://api.github.com/repos/crhy/SpacedBazaar/releases/tags/rel%2F1.0%20beta",
        )

    def test_no_token_sends_the_github_api_headers_only(self) -> None:
        recorder = self.install_urlopen(FakeResponse(b'{"tag_name": "v1"}'))
        self.fetch()
        self.assertEqual(headers_of(self.request_of(recorder)), self.API_HEADERS)

    def test_empty_token_sends_no_authorization_header(self) -> None:
        recorder = self.install_urlopen(FakeResponse(b'{"tag_name": "v1"}'))
        self.fetch(token="")
        self.assertEqual(
            headers_of(self.request_of(recorder)), self.API_HEADERS
        )
        self.assertNotIn("authorization", headers_of(self.request_of(recorder)))

    def test_token_is_sent_as_a_bearer_header(self) -> None:
        recorder = self.install_urlopen(FakeResponse(b'{"tag_name": "v1"}'))
        self.fetch(token="ghp_secret")
        self.assertEqual(
            headers_of(self.request_of(recorder)),
            dict(self.API_HEADERS, authorization="Bearer ghp_secret"),
        )

    def test_returns_the_parsed_json_mapping_and_closes_the_response(self) -> None:
        response = FakeResponse(
            b'{"tag_name": "v1.2.3", "assets": [{"name": "app-aarch64.flatpak"}]}'
        )
        self.install_urlopen(response)
        self.assertEqual(
            self.fetch(),
            {"tag_name": "v1.2.3", "assets": [{"name": "app-aarch64.flatpak"}]},
        )
        self.assertTrue(response.entered)
        self.assertTrue(response.closed)

    def http_error(self, code: int, **headers: str) -> urllib.error.HTTPError:
        message = email.message.Message()
        for key, value in headers.items():
            message[key] = value
        return urllib.error.HTTPError(self.LATEST_URL, code, "Server Error", message, None)

    def test_http_error_reports_retry_after_and_rate_limit_reset(self) -> None:
        error = self.http_error(500, **{"Retry-After": "120", "X-RateLimit-Reset": "1700000000"})
        self.install_urlopen(error=error)
        with self.assertRaises(repo.CatalogError) as caught:
            self.fetch()
        self.assertEqual(
            str(caught.exception),
            "GitHub latest-release request failed for crhy/SpacedBazaar: "
            "HTTP 500, Retry-After=120, X-RateLimit-Reset=1700000000",
        )
        self.assertIs(caught.exception.__cause__, error)

    def test_http_error_reports_only_the_retry_after_it_received(self) -> None:
        self.install_urlopen(error=self.http_error(403, **{"Retry-After": "60"}))
        with self.assertRaises(repo.CatalogError) as caught:
            self.fetch()
        self.assertEqual(
            str(caught.exception),
            "GitHub latest-release request failed for crhy/SpacedBazaar: "
            "HTTP 403, Retry-After=60",
        )

    def test_http_error_without_retry_headers_names_only_the_status(self) -> None:
        self.install_urlopen(error=self.http_error(502))
        with self.assertRaises(repo.CatalogError) as caught:
            self.fetch()
        self.assertEqual(
            str(caught.exception),
            "GitHub latest-release request failed for crhy/SpacedBazaar: HTTP 502",
        )

    def test_oserror_from_urlopen_keeps_the_failed_request_prefix(self) -> None:
        error = urllib.error.URLError("Connection reset by peer")
        self.install_urlopen(error=error)
        with self.assertRaises(repo.CatalogError) as caught:
            self.fetch()
        self.assertEqual(
            str(caught.exception),
            "GitHub latest-release request failed for crhy/SpacedBazaar: "
            "<urlopen error Connection reset by peer>",
        )
        self.assertIs(caught.exception.__cause__, error)

    def test_valueerror_from_urlopen_keeps_the_failed_request_prefix(self) -> None:
        self.install_urlopen(error=ValueError("invalid literal for int()"))
        with self.assertRaises(repo.CatalogError) as caught:
            self.fetch()
        self.assertEqual(
            str(caught.exception),
            "GitHub latest-release request failed for crhy/SpacedBazaar: "
            "invalid literal for int()",
        )

    def test_unparsable_response_body_is_reported_as_a_failed_request(self) -> None:
        self.install_urlopen(FakeResponse(b"<html>gateway timeout</html>"))
        with self.assertRaises(repo.CatalogError) as caught:
            self.fetch()
        self.assertEqual(
            str(caught.exception),
            "GitHub latest-release request failed for crhy/SpacedBazaar: "
            "Expecting value: line 1 column 1 (char 0)",
        )


if __name__ == "__main__":
    unittest.main()
