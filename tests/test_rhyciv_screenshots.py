"""crhy/spacedbazaar#17: the rhYciv catalog entry carries more real screenshots.

The catalog is the thing under test: every rhYciv screenshot must be pinned to
a commit this repository can serve, under screenshots/, and its recorded
sha256 must match the committed bytes.
"""

from pathlib import Path
import hashlib
import json
import re
import unittest


ROOT = Path(__file__).parents[1]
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

    def test_every_pin_shares_one_commit_and_resolves_to_a_real_file(self):
        shots = rhyciv_entry()["screenshots"]
        commits = set()
        for shot in shots:
            match = URL_RE.match(shot["url"])
            self.assertIsNotNone(match, f"unexpected screenshot url: {shot['url']!r}")
            commits.add(match.group(1))
            name = match.group(2)
            path = ROOT / "screenshots" / name
            self.assertTrue(path.is_file(), f"screenshots/{name} referenced by the catalog does not exist")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(digest, shot["sha256"], f"screenshots/{name} sha256 does not match the catalog")
        self.assertEqual(len(commits), 1, "screenshot urls must share exactly one commit")


if __name__ == "__main__":
    unittest.main()