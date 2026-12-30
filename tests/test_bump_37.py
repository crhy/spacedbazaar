#!/usr/bin/env python3

from __future__ import annotations

import copy
import importlib.util
import json
import pathlib
import unittest


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = REPOSITORY_ROOT / "scripts" / "check-bump-37.py"
SPEC = importlib.util.spec_from_file_location("check_bump_37", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)

MANIFEST_PATH = (
    REPOSITORY_ROOT / "build-aux" / "flatpak" / "io.github.crhy.SpacedBazaar.json"
)

# The committed manifest pins babel 2.18.0 (main's #40: 2.19.0 needs hatchling,
# which the build does not have). Drifting to the unreviewed 2.19.0 bump must
# fail the checker.
DRIFTED_BABEL_URL = (
    "https://files.pythonhosted.org/packages/32/44/744169ce3677a541439bc9506"
    "ef08bd85674e9d6e3895ebe5a87ff65fb7a/babel-2.19.0.tar.gz"
)
DRIFTED_BABEL_SHA256 = "fddd2cbbbac7c299af3c2880be23609c331bd94f0912baca6cb0abfe054dfc27"


def babel_source(manifest: dict) -> dict:
    for source in checker.file_sources(checker.module_by_name(manifest, "python3-babel")):
        return source
    raise AssertionError("no python3-babel file source in the manifest")


def flatpak_source(manifest: dict) -> dict:
    source = checker.git_source(checker.module_by_name(manifest, "flatpak"))
    assert source is not None
    return source


class CheckBump37(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    def test_committed_manifest_satisfies_the_checker(self):
        self.assertEqual([], checker.check_manifest(self.manifest))

    def test_babel_drifted_to_2_19_0_fails_the_checker(self):
        manifest = copy.deepcopy(self.manifest)
        source = babel_source(manifest)
        source["url"] = DRIFTED_BABEL_URL
        source["sha256"] = DRIFTED_BABEL_SHA256
        failures = checker.check_manifest(manifest)
        self.assertTrue(any("python3-babel" in failure for failure in failures))

    def test_short_flatpak_commit_fails_the_checker(self):
        manifest = copy.deepcopy(self.manifest)
        flatpak_source(manifest)["commit"] = checker.FLATPAK_COMMIT[:12]
        failures = checker.check_manifest(manifest)
        self.assertTrue(any("flatpak" in failure for failure in failures))

    def test_bumped_ostree_tag_fails_the_f098_guard(self):
        manifest = copy.deepcopy(self.manifest)
        ostree = checker.git_source(checker.module_by_name(manifest, "ostree"))
        assert ostree is not None
        ostree["tag"] = "v2026.4"
        failures = checker.check_manifest(manifest)
        self.assertTrue(any("ostree" in failure for failure in failures))


if __name__ == "__main__":
    unittest.main()
