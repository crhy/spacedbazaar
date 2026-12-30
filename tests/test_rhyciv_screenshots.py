"""crhy/spacedbazaar#17: the rhYciv catalog entry carries more real screenshots.

The catalog is the thing under test: every rhYciv screenshot is pinned on its
own - the pinned commit must exist in this repository, the file must exist in
that commit, and its recorded sha256 must match the bytes at that commit. Pins
may sit on different commits; a wrong checksum must fail the check.
"""

from pathlib import Path
import copy
import hashlib
import importlib.util
import json
import re
import unittest


ROOT = Path(__file__).parents[1]
MODULE_PATH = ROOT / "scripts" / "check_rhyciv_screenshots.py"
SPEC = importlib.util.spec_from_file_location("check_rhyciv_screenshots", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)

CATALOG = json.loads((ROOT / "catalog" / "crhy-flatpaks.json").read_text(encoding="utf-8"))
APP_ID = "io.github.crhy.rhYciv"
URL_RE = re.compile(
    r"^https://raw\.githubusercontent\.com/crhy/spacedbazaar/([0-9a-f]{40})/screenshots/([^/]+\.png)$"
)


def rhyciv_entry():
    return next(a for a in CATALOG["apps"] if a["id"] == APP_ID)


class RhycivScreenshotTests(unittest.TestCase):
    def test_rhyciv_has_more_than_the_single_original_capture(self):
        shots = rhyciv_entry()["screenshots"]
        self.assertGreaterEqual(len(shots), 5, "issue #17 asks for more rhYciv screenshots")

    def test_every_pin_verifies_on_its_own_commit(self):
        shots = rhyciv_entry()["screenshots"]
        for shot in shots:
            match = URL_RE.match(shot["url"])
            self.assertIsNotNone(match, f"unexpected screenshot url: {shot['url']!r}")
            commit, name = match.groups()
            blob = f"{commit}:screenshots/{name}"
            digest = hashlib.sha256(
                checker._git("cat-file", "-p", blob)
            ).hexdigest()
            self.assertEqual(
                digest, shot["sha256"],
                f"screenshots/{name} at {commit[:12]} does not match the catalog",
            )
            path = ROOT / "screenshots" / name
            self.assertTrue(path.is_file(), f"screenshots/{name} does not exist in the working tree")

    def test_pins_may_span_several_commits(self):
        shots = rhyciv_entry()["screenshots"]
        commits = {URL_RE.match(shot["url"]).group(1) for shot in shots}
        self.assertGreaterEqual(len(commits), 1)
        for shot in shots:
            checker.verify_pin(shot)

    def test_wrong_checksum_fails_the_pin_check(self):
        shots = rhyciv_entry()["screenshots"]
        shot = copy.deepcopy(shots[0])
        shot["sha256"] = "0" * 64
        with self.assertRaises(checker.PinError) as caught:
            checker.verify_pin(shot)
        self.assertIn("hashes to", str(caught.exception))

    def test_pin_on_an_unknown_commit_fails(self):
        shots = rhyciv_entry()["screenshots"]
        shot = copy.deepcopy(shots[0])
        name = URL_RE.match(shot["url"]).group(2)
        shot["url"] = (
            f"https://raw.githubusercontent.com/crhy/spacedbazaar/"
            f"{'0' * 40}/screenshots/{name}"
        )
        with self.assertRaises(checker.PinError) as caught:
            checker.verify_pin(shot)
        self.assertIn("does not exist", str(caught.exception))


if __name__ == "__main__":
    unittest.main()