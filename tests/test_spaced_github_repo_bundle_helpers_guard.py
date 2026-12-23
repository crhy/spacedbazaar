#!/usr/bin/env python3
"""Offline guards for the never-tested bundle/staging helpers of
scripts/spaced_github_repo.py (download_asset, inspect_bundle, stage_screenshots).

The loaded module's own `urllib.request` (via a `urllib` global whose parse/error
stay real) and its own `run_command` global are swapped for recording stand-ins
in setUp/tearDown, so no download is made, no command is executed, no ostree,
flatpak or gpg binary is invoked, no GitHub token is read and the network is
never touched. Real temp trees stand in for ostree checkouts. The guards pin the
exact CatalogError messages and the exact returned mappings the code measures.
"""

from __future__ import annotations

import hashlib
import importlib.util
import pathlib
import shutil
import struct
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

ORIGINAL_URLLIB = repo.urllib
ORIGINAL_RUN_COMMAND = repo.run_command

COMMIT = "a" * 64


def fake_png(width: int, height: int) -> bytes:
    """A 33+ byte PNG-shaped blob: magic, filler, IHDR, >II dims, filler."""
    blob = (
        b"\x89PNG\r\n\x1a\n"
        + b"\x00\x00\x00\x00"
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x00" * 16
    )
    assert len(blob) >= 33
    return blob


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeResponse:
    """Context-managed urlopen stand-in with a seekable read and a geturl."""

    def __init__(self, payload: bytes, final_url: str | None = None) -> None:
        self.payload = payload
        self.final_url = final_url
        self.position = 0
        self.entered = False
        self.closed = False

    def __enter__(self) -> "FakeResponse":
        self.entered = True
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        self.closed = True
        return False

    def read(self, length: int | None = -1) -> bytes:
        if length is None or length < 0:
            data = self.payload[self.position:]
            self.position = len(self.payload)
        else:
            data = self.payload[self.position:self.position + length]
            self.position += len(data)
        return data

    def geturl(self) -> str:
        return self.final_url if self.final_url is not None else "https://unused.invalid/"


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


class RecordingRunCommand:
    """Stand-in for the module global `run_command`: records calls, returns
    per-(argv0, argv1) outputs, and can raise for one command."""

    def __init__(self, outputs: dict[tuple[str, str], str] | None = None,
                 raise_key: tuple[str, str] | None = None,
                 error: BaseException | None = None) -> None:
        self.outputs = dict(outputs or {})
        self.raise_key = raise_key
        self.error = error
        self.calls: list[list[str]] = []

    def __call__(self, command: list[str], cwd: Any = None) -> str:
        self.calls.append(list(command))
        key = (command[0], command[1])
        if self.raise_key == key and self.error is not None:
            raise self.error
        return self.outputs.get(key, "")

    def commands(self) -> list[tuple[str, str]]:
        return [(call[0], call[1]) for call in self.calls]


class BundleHelperGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        repo.urllib = ORIGINAL_URLLIB
        repo.run_command = ORIGINAL_RUN_COMMAND

    def tearDown(self) -> None:
        repo.urllib = ORIGINAL_URLLIB
        repo.run_command = ORIGINAL_RUN_COMMAND

    def install_urlopen(self, response: FakeResponse | None = None,
                        error: BaseException | None = None) -> RecordingUrlopen:
        recorder = RecordingUrlopen(response, error)
        repo.urllib = urllib_shim(recorder)
        return recorder

    def install_run_command(self, recorder: RecordingRunCommand) -> RecordingRunCommand:
        repo.run_command = recorder
        return recorder


# --------------------------------------------------------------------------- #
# download_asset
# --------------------------------------------------------------------------- #


class DownloadAssetTests(BundleHelperGuardTests):
    DOWNLOAD_URL = "https://download.example.invalid/assets/cat.flatpak"

    def cache_dirs(self) -> tuple[tempfile.TemporaryDirectory, pathlib.Path]:
        tmp = tempfile.TemporaryDirectory()
        return tmp, pathlib.Path(tmp.name) / "cache"

    def asset(self, payload: bytes, sha256: str | None = None,
              size: int | None = None) -> dict[str, Any]:
        return {
            "asset_id": "42",
            "name": "cat.flatpak",
            "size": len(payload) if size is None else size,
            "sha256": sha256_of(payload) if sha256 is None else sha256,
            "download_url": self.DOWNLOAD_URL,
        }

    def test_cache_hit_returns_target_without_any_download(self) -> None:
        payload = b"cached flatpak bytes"
        recorder = self.install_urlopen(FakeResponse(payload))
        tmp, cache_dir = self.cache_dirs()
        self.addCleanup(tmp.cleanup)
        cache_dir.mkdir(parents=True)
        target = cache_dir / "42-cat.flatpak"
        target.write_bytes(payload)
        result = repo.download_asset(self.asset(payload), cache_dir)
        self.assertEqual(result, (target, repo.CACHE_SOURCE))
        self.assertEqual(recorder.calls, [])
        self.assertEqual(target.read_bytes(), payload)

    def test_fresh_download_success_writes_target_and_removes_partial(self) -> None:
        payload = b"a fresh flatpak payload"
        recorder = self.install_urlopen(FakeResponse(payload))
        tmp, cache_dir = self.cache_dirs()
        self.addCleanup(tmp.cleanup)
        result = repo.download_asset(self.asset(payload), cache_dir)
        target = cache_dir / "42-cat.flatpak"
        self.assertEqual(result, (target, repo.ORIGIN_SOURCE))
        self.assertTrue(target.is_file())
        self.assertEqual(target.read_bytes(), payload)
        self.assertFalse((cache_dir / ".42-cat.flatpak.partial").exists())
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(recorder.calls[0]["timeout"], 120)
        request = recorder.calls[0]["request"]
        self.assertEqual(request.full_url, self.DOWNLOAD_URL)
        self.assertEqual(
            headers_of(request),
            {"accept": "application/octet-stream",
             "user-agent": "SpacedBazaar-flatpak-repository/1"},
        )

    def test_oserror_from_urlopen_is_wrapped_and_partial_removed(self) -> None:
        error = OSError("disk gone")
        recorder = self.install_urlopen(error=error)
        tmp, cache_dir = self.cache_dirs()
        self.addCleanup(tmp.cleanup)
        payload = b"ignored"
        with self.assertRaises(repo.CatalogError) as caught:
            repo.download_asset(self.asset(payload), cache_dir)
        self.assertEqual(
            str(caught.exception),
            f"cannot download {self.DOWNLOAD_URL}: disk gone",
        )
        self.assertIs(caught.exception.__cause__.__cause__, error)
        self.assertFalse((cache_dir / ".42-cat.flatpak.partial").exists())
        self.assertFalse((cache_dir / "42-cat.flatpak").exists())
        self.assertEqual(len(recorder.calls), 1)

    def test_urlerror_from_urlopen_is_wrapped_and_partial_removed(self) -> None:
        error = urllib.error.URLError("net down")
        self.install_urlopen(error=error)
        tmp, cache_dir = self.cache_dirs()
        self.addCleanup(tmp.cleanup)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.download_asset(self.asset(b"ignored"), cache_dir)
        self.assertEqual(
            str(caught.exception),
            f"cannot download {self.DOWNLOAD_URL}: <urlopen error net down>",
        )
        self.assertFalse((cache_dir / ".42-cat.flatpak.partial").exists())
        self.assertFalse((cache_dir / "42-cat.flatpak").exists())

    def test_size_mismatch_message_and_no_partial_or_target(self) -> None:
        payload = b"short payload"
        self.install_urlopen(FakeResponse(payload))
        tmp, cache_dir = self.cache_dirs()
        self.addCleanup(tmp.cleanup)
        asset = self.asset(payload, size=len(payload) + 1)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.download_asset(asset, cache_dir)
        self.assertEqual(
            str(caught.exception),
            f"download verification failed for cat.flatpak: "
            f"size {len(payload)}/{asset['size']}, "
            f"SHA-256 {sha256_of(payload)}/{asset['sha256']}",
        )
        self.assertFalse((cache_dir / ".42-cat.flatpak.partial").exists())
        self.assertFalse((cache_dir / "42-cat.flatpak").exists())

    def test_digest_mismatch_message_and_no_partial_or_target(self) -> None:
        payload = b"payload with a matching size"
        self.install_urlopen(FakeResponse(payload))
        tmp, cache_dir = self.cache_dirs()
        self.addCleanup(tmp.cleanup)
        asset = self.asset(payload, sha256="0" * 64)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.download_asset(asset, cache_dir)
        self.assertEqual(
            str(caught.exception),
            f"download verification failed for cat.flatpak: "
            f"size {len(payload)}/{asset['size']}, "
            f"SHA-256 {sha256_of(payload)}/{asset['sha256']}",
        )
        self.assertFalse((cache_dir / ".42-cat.flatpak.partial").exists())
        self.assertFalse((cache_dir / "42-cat.flatpak").exists())

    def test_corrupt_cache_is_replaced_and_target_gets_the_fresh_bytes(self) -> None:
        payload = b"the correct bytes"
        recorder = self.install_urlopen(FakeResponse(payload))
        tmp, cache_dir = self.cache_dirs()
        self.addCleanup(tmp.cleanup)
        cache_dir.mkdir(parents=True)
        target = cache_dir / "42-cat.flatpak"
        target.write_bytes(b"stale")
        result = repo.download_asset(self.asset(payload), cache_dir)
        self.assertEqual(result, (target, repo.ORIGIN_SOURCE))
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(target.read_bytes(), payload)
        self.assertFalse((cache_dir / ".42-cat.flatpak.partial").exists())


# --------------------------------------------------------------------------- #
# inspect_bundle
# --------------------------------------------------------------------------- #


class InspectBundleTests(BundleHelperGuardTests):
    APP_ID = "org.example.Cat"
    ARCH = "x86_64"
    BRANCH = "stable"
    RUNTIME_ID = "org.freedesktop.Platform"
    RUNTIME_BRANCH = "24.08"
    ASSET_NAME = "cat.flatpak"

    def app(self) -> dict[str, Any]:
        return {
            "id": self.APP_ID,
            "branch": self.BRANCH,
            "runtime": {"id": self.RUNTIME_ID, "branch": self.RUNTIME_BRANCH},
        }

    def asset(self) -> dict[str, Any]:
        return {"arch": self.ARCH, "name": self.ASSET_NAME}

    def expected_ref(self) -> str:
        return f"app/{self.APP_ID}/{self.ARCH}/{self.BRANCH}"

    def expected_runtime(self) -> str:
        return f"{self.RUNTIME_ID}/{self.ARCH}/{self.RUNTIME_BRANCH}"

    def build_checkout(self, checkout: pathlib.Path, *, name: str | None = None,
                       runtime: str | None = None,
                       component_ids: list[str] | None = None,
                       icon: bool = True) -> None:
        if component_ids is None:
            component_ids = [self.APP_ID]
        checkout.mkdir(parents=True, exist_ok=True)
        metadata_name = self.APP_ID if name is None else name
        metadata_runtime = self.expected_runtime() if runtime is None else runtime
        (checkout / "metadata").write_text(
            f"[Application]\nname={metadata_name}\nruntime={metadata_runtime}\n",
            encoding="utf-8",
        )
        if component_ids:
            metainfo = checkout / "export" / "share" / "metainfo"
            metainfo.mkdir(parents=True, exist_ok=True)
            for index, component_id in enumerate(component_ids):
                (metainfo / f"{component_id}-{index}.xml").write_text(
                    f"<component><id>{component_id}</id></component>", encoding="utf-8"
                )
        if icon:
            icon_dir = (
                checkout / "export" / "share" / "icons" / "hicolor" / "64x64" / "apps"
            )
            icon_dir.mkdir(parents=True, exist_ok=True)
            (icon_dir / f"{self.APP_ID}.png").write_bytes(b"\x89PNG\n")

    def default_run(self, component_ids: list[str] | None = None) -> RecordingRunCommand:
        component_ids = [self.APP_ID] if component_ids is None else component_ids
        return RecordingRunCommand(
            outputs={("ostree", "refs"): self.expected_ref() + "\n",
                     ("ostree", "rev-parse"): COMMIT + "\n"}
        )

    def work_dir(self) -> tuple[tempfile.TemporaryDirectory, pathlib.Path]:
        tmp = tempfile.TemporaryDirectory()
        return tmp, pathlib.Path(tmp.name) / "work"

    def test_success_returns_the_exact_mapping_and_command_sequence(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        self.build_checkout(work_dir / "checkout")
        recorder = self.install_run_command(self.default_run())
        bundle = pathlib.Path("cat.flatpak")
        result = repo.inspect_bundle(bundle, self.app(), self.asset(), work_dir)
        self.assertEqual(
            result,
            {
                "ref": self.expected_ref(),
                "commit": COMMIT,
                "runtime": self.expected_runtime(),
                "metainfo": [f"export/share/metainfo/{self.APP_ID}-0.xml"],
                "icons": [f"export/share/icons/hicolor/64x64/apps/{self.APP_ID}.png"],
            },
        )
        self.assertEqual(
            recorder.commands(),
            [("ostree", "init"), ("flatpak", "build-import-bundle"),
             ("ostree", "refs"), ("ostree", "checkout"), ("ostree", "rev-parse")],
        )
        init_call = recorder.calls[0]
        self.assertEqual(
            init_call,
            ["ostree", "init", f"--repo={work_dir / 'inspect-repo'}", "--mode=archive-z2"],
        )
        import_call = recorder.calls[1]
        self.assertEqual(
            import_call,
            ["flatpak", "build-import-bundle", "--no-update-summary",
             str(work_dir / "inspect-repo"), str(bundle)],
        )
        self.assertEqual(recorder.calls[4],
                         ["ostree", "rev-parse", f"--repo={work_dir / 'inspect-repo'}",
                          self.expected_ref()])

    def test_refs_mismatch_names_received_and_expected(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        self.build_checkout(work_dir / "checkout")
        self.install_run_command(
            RecordingRunCommand(outputs={("ostree", "refs"): "app/other/x/y/z\n"})
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        self.assertEqual(
            str(caught.exception),
            f"{self.ASSET_NAME} embedded refs ['app/other/x/y/z']; "
            f"expected exactly '{self.expected_ref()}'",
        )

    def test_import_failure_is_wrapped_with_app_and_arch(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        inner = repo.CatalogError("command failed (1): flatpak build-import-bundle")
        self.install_run_command(
            RecordingRunCommand(
                outputs={("ostree", "refs"): self.expected_ref() + "\n",
                         ("ostree", "rev-parse"): COMMIT + "\n"},
                raise_key=("flatpak", "build-import-bundle"),
                error=inner,
            )
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        self.assertEqual(
            str(caught.exception),
            f"bundle import validation failed for {self.APP_ID} {self.ARCH}: "
            "command failed (1): flatpak build-import-bundle",
        )
        self.assertIs(caught.exception.__cause__, inner)

    def test_unreadable_metadata_is_reported_with_a_fixed_prefix(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        checkout = work_dir / "checkout"
        checkout.mkdir(parents=True)
        (checkout / "metadata").mkdir()  # open() raises IsADirectoryError
        self.install_run_command(self.default_run())
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        message = str(caught.exception)
        self.assertTrue(
            message.startswith(f"cannot parse bundle metadata for {self.APP_ID}: "),
            message,
        )

    def test_id_mismatch_reports_embedded_and_expected(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        self.build_checkout(work_dir / "checkout", name="org.example.Wrong")
        self.install_run_command(self.default_run())
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        self.assertEqual(
            str(caught.exception),
            f"{self.ASSET_NAME} metadata ID 'org.example.Wrong'; expected '{self.APP_ID}'",
        )

    def test_runtime_mismatch_reports_embedded_and_expected(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        self.build_checkout(work_dir / "checkout", runtime="org.freedesktop.Runtime/x86_64/1")
        self.install_run_command(self.default_run())
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        self.assertEqual(
            str(caught.exception),
            f"{self.ASSET_NAME} runtime 'org.freedesktop.Runtime/x86_64/1'; "
            f"expected '{self.expected_runtime()}'",
        )

    def test_component_count_other_than_one_is_reported(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        self.build_checkout(work_dir / "checkout",
                            component_ids=[self.APP_ID, self.APP_ID])
        self.install_run_command(
            RecordingRunCommand(outputs={("ostree", "refs"): self.expected_ref() + "\n",
                                         ("ostree", "rev-parse"): COMMIT + "\n"})
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        self.assertEqual(
            str(caught.exception),
            f"{self.ASSET_NAME} must export exactly one AppStream component for "
            f"{self.APP_ID}; found ['{self.APP_ID}', '{self.APP_ID}']",
        )

    def test_missing_icon_is_reported(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        self.build_checkout(work_dir / "checkout", icon=False)
        self.install_run_command(self.default_run())
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        self.assertEqual(
            str(caught.exception),
            f"{self.ASSET_NAME} must export a non-empty AppStream icon for {self.APP_ID}",
        )

    def test_unresolvable_commit_is_reported(self) -> None:
        tmp, work_dir = self.work_dir()
        self.addCleanup(tmp.cleanup)
        self.build_checkout(work_dir / "checkout")
        self.install_run_command(
            RecordingRunCommand(outputs={("ostree", "refs"): self.expected_ref() + "\n",
                                         ("ostree", "rev-parse"): "not-a-commit\n"})
        )
        with self.assertRaises(repo.CatalogError) as caught:
            repo.inspect_bundle(pathlib.Path("cat.flatpak"), self.app(), self.asset(), work_dir)
        self.assertEqual(
            str(caught.exception),
            f"could not resolve imported commit for {self.expected_ref()}",
        )


# --------------------------------------------------------------------------- #
# stage_screenshots
# --------------------------------------------------------------------------- #


class StageScreenshotsTests(BundleHelperGuardTests):
    DESCRIPTOR_URL = "https://example.invalid/repo/flatpak-repo/static/index.html"
    PUBLIC_ROOT = "https://example.invalid/repo/flatpak-repo/static"

    def dirs(self) -> tuple[tempfile.TemporaryDirectory, pathlib.Path, pathlib.Path,
                           pathlib.Path]:
        tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(tmp.name)
        return tmp, root / "out", root / "cache", root / "shot.png"

    def shot(self, url: str, sha256: str, caption: str) -> dict[str, Any]:
        return {"url": url, "sha256": sha256, "caption": caption}

    def resolved(self, app_id: str, shots: list[dict[str, Any]],
                 publish: bool = True) -> dict[str, Any]:
        return {
            "remote": {"descriptor_url": self.DESCRIPTOR_URL},
            "apps": [{"id": app_id, "publish": publish, "screenshots": shots}],
        }

    def cached_shot(self, cache_dir: pathlib.Path, blob: bytes) -> str:
        digest = sha256_of(blob)
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / f"{digest}.png").write_bytes(blob)
        return digest

    def test_cache_reuse_stages_without_download(self) -> None:
        blob = fake_png(1280, 720)
        digest = None
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        digest = self.cached_shot(cache_dir, blob)
        recorder = self.install_urlopen(FakeResponse(blob, final_url="https://a.invalid/x"))
        shot = self.shot("https://shots.invalid/a.png", digest, "First look")
        output_dir.mkdir(parents=True)
        staged = repo.stage_screenshots(self.resolved("org.example.Cat", [shot]),
                                        output_dir, cache_dir)
        self.assertEqual(
            staged,
            {"org.example.Cat": [{
                "url": f"{self.PUBLIC_ROOT}/screenshots/{digest}.png",
                "caption": "First look", "width": 1280, "height": 720,
            }]},
        )
        self.assertEqual(recorder.calls, [])
        self.assertEqual((output_dir / "screenshots" / f"{digest}.png").read_bytes(), blob)

    def test_fresh_download_writes_cache_then_stages(self) -> None:
        blob = fake_png(800, 600)
        digest = sha256_of(blob)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        recorder = self.install_urlopen(FakeResponse(blob, final_url="https://shots.invalid/a.png"))
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        staged = repo.stage_screenshots(self.resolved("org.example.Cat", [shot]),
                                        output_dir, cache_dir)
        self.assertEqual(
            staged,
            {"org.example.Cat": [{
                "url": f"{self.PUBLIC_ROOT}/screenshots/{digest}.png",
                "caption": "Cat", "width": 800, "height": 600,
            }]},
        )
        self.assertEqual(len(recorder.calls), 1)
        self.assertEqual(recorder.calls[0]["timeout"], 45)
        self.assertEqual(recorder.calls[0]["request"].full_url, "https://shots.invalid/a.png")
        self.assertEqual((cache_dir / f"{digest}.png").read_bytes(), blob)

    def test_non_https_redirect_is_rejected(self) -> None:
        blob = fake_png(640, 480)
        digest = sha256_of(blob)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.install_urlopen(FakeResponse(blob, final_url="http://insecure.invalid/a.png"))
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.stage_screenshots(self.resolved("org.example.Cat", [shot]), output_dir, cache_dir)
        self.assertEqual(str(caught.exception), "screenshot redirect must retain HTTPS")
        self.assertFalse((cache_dir / f"{digest}.png").exists())

    def test_oserror_from_urlopen_is_wrapped(self) -> None:
        blob = fake_png(640, 480)
        digest = sha256_of(blob)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.install_urlopen(error=OSError("conn reset"))
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.stage_screenshots(self.resolved("org.example.Cat", [shot]), output_dir, cache_dir)
        self.assertEqual(
            str(caught.exception),
            "screenshot download failed for org.example.Cat: conn reset",
        )

    def test_digest_mismatch_is_reported(self) -> None:
        blob = fake_png(640, 480)
        wrong_digest = sha256_of(b"not the right shot")
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.install_urlopen(FakeResponse(blob, final_url="https://shots.invalid/a.png"))
        shot = self.shot("https://shots.invalid/a.png", wrong_digest, "Cat")
        output_dir.mkdir(parents=True)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.stage_screenshots(self.resolved("org.example.Cat", [shot]), output_dir, cache_dir)
        self.assertEqual(
            str(caught.exception), "screenshot SHA-256/size mismatch for org.example.Cat"
        )

    def test_oversized_download_is_reported(self) -> None:
        big = b"\x00" * (16 * 1024 * 1024 + 1)
        digest = sha256_of(big)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.install_urlopen(FakeResponse(big, final_url="https://shots.invalid/a.png"))
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.stage_screenshots(self.resolved("org.example.Cat", [shot]), output_dir, cache_dir)
        self.assertEqual(
            str(caught.exception), "screenshot SHA-256/size mismatch for org.example.Cat"
        )
        self.assertFalse((cache_dir / f"{digest}.png").exists())

    def test_non_png_bytes_are_rejected(self) -> None:
        blob = b"not a png at all" * 4
        digest = sha256_of(blob)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.cached_shot(cache_dir, blob)
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.stage_screenshots(self.resolved("org.example.Cat", [shot]), output_dir, cache_dir)
        self.assertEqual(
            str(caught.exception), "screenshot for org.example.Cat is not a PNG"
        )

    def test_out_of_range_dimensions_are_rejected(self) -> None:
        blob = fake_png(319, 480)
        digest = sha256_of(blob)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.cached_shot(cache_dir, blob)
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.stage_screenshots(self.resolved("org.example.Cat", [shot]), output_dir, cache_dir)
        self.assertEqual(
            str(caught.exception), "screenshot dimensions are invalid for org.example.Cat"
        )

    def test_unpublished_app_is_skipped_without_a_staged_key(self) -> None:
        blob = fake_png(640, 480)
        digest = sha256_of(blob)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.cached_shot(cache_dir, blob)
        recorder = self.install_urlopen(FakeResponse(blob, final_url="https://shots.invalid/a.png"))
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        staged = repo.stage_screenshots(
            self.resolved("org.example.Cat", [shot], publish=False), output_dir, cache_dir
        )
        self.assertEqual(staged, {})
        self.assertEqual(recorder.calls, [])

    def test_empty_shot_list_fails_the_stage(self) -> None:
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        output_dir.mkdir(parents=True)
        with self.assertRaises(repo.CatalogError) as caught:
            repo.stage_screenshots(self.resolved("org.example.Cat", []), output_dir, cache_dir)
        self.assertEqual(
            str(caught.exception), "no screenshots staged for org.example.Cat"
        )

    def test_public_root_is_the_descriptor_parent_with_screenshots_path(self) -> None:
        blob = fake_png(700, 500)
        digest = sha256_of(blob)
        tmp, output_dir, cache_dir, _ = self.dirs()
        self.addCleanup(tmp.cleanup)
        self.cached_shot(cache_dir, blob)
        shot = self.shot("https://shots.invalid/a.png", digest, "Cat")
        output_dir.mkdir(parents=True)
        staged = repo.stage_screenshots(self.resolved("org.example.Cat", [shot]),
                                        output_dir, cache_dir)
        self.assertEqual(
            staged["org.example.Cat"][0]["url"],
            "https://example.invalid/repo/flatpak-repo/static/screenshots/" + digest + ".png",
        )
        self.assertTrue((output_dir / "screenshots" / f"{digest}.png").is_file())


if __name__ == "__main__":
    unittest.main()
