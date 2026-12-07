#!/usr/bin/env python3
"""Offline guards for the never-tested static index page and release fixture helpers
in scripts/spaced_github_repo.py (_write_index, _load_release_fixture)."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import tempfile
import unittest


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = REPOSITORY_ROOT / "scripts" / "spaced_github_repo.py"
SPEC = importlib.util.spec_from_file_location("spaced_github_repo", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
repo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(repo)


PUBLISHED_ROW = (
    "<tr><td>A&amp;B</td><td><code>io.example.app</code></td>"
    "<td>v&lt;1&gt;</td><td>Published</td></tr>"
)
BLOCKED_ROW = (
    "<tr><td>B</td><td><code>io.example.b</code></td>"
    "<td>v2</td><td>Blocked: missing &quot;asset&quot;</td></tr>"
)
FLATPAKREPO_LINK = '<p><a href="spaced-github.flatpakrepo">Add the spaced-github remote</a></p>'
FLATPAKREF_LINK = (
    '<p><a href="io.github.crhy.SpacedBazaar.flatpakref">Install SpacedBazaar</a></p>'
)
RESOLVED_LINK = '<p><a href="catalog/resolved.json">View verified release metadata</a></p>'
FOOTER_LINE = (
    '</main><footer><a href="https://spacedlinux.com/help.html">Online Help</a> · '
    '<a href="https://discord.gg/BMW9Y6NB3y">Discord</a> · '
    '<a href="https://t.me/+pjmFzHo-i9A2ZWY5">Telegram</a></footer>'
)


def resolved_apps() -> dict:
    return {
        "apps": [
            {
                "name": "A&B",
                "id": "io.example.app",
                "release": {"tag": "v<1>"},
                "publish": True,
            },
            {
                "name": "B",
                "id": "io.example.b",
                "release": {"tag": "v2"},
                "publish": False,
                "blocked_reason": 'missing "asset"',
            },
        ]
    }


class LoadReleaseFixtureTests(unittest.TestCase):
    def test_reads_double_underscore_fixture_and_returns_object(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            metadata_dir = pathlib.Path(tmp)
            fixture = metadata_dir / "owner__repo.json"
            fixture.write_text(json.dumps({"tag": "v1"}), encoding="utf-8")
            self.assertEqual(
                repo._load_release_fixture(metadata_dir, "owner/repo"), {"tag": "v1"}
            )

    def test_missing_fixture_raises_with_fixture_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            metadata_dir = pathlib.Path(tmp)
            with self.assertRaises(repo.CatalogError) as caught:
                repo._load_release_fixture(metadata_dir, "owner/repo")
            message = str(caught.exception)
            self.assertTrue(
                message.startswith("cannot read release fixture "), message
            )
            self.assertIn(str(metadata_dir / "owner__repo.json"), message)

    def test_malformed_json_raises_with_fixture_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            metadata_dir = pathlib.Path(tmp)
            fixture = metadata_dir / "owner__repo.json"
            fixture.write_text("{bad", encoding="utf-8")
            with self.assertRaises(repo.CatalogError) as caught:
                repo._load_release_fixture(metadata_dir, "owner/repo")
            message = str(caught.exception)
            self.assertTrue(
                message.startswith("cannot read release fixture "), message
            )
            self.assertIn(str(fixture), message)

    def test_list_instead_of_object_names_fixture_in_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            metadata_dir = pathlib.Path(tmp)
            (metadata_dir / "owner__repo.json").write_text("[1, 2]", encoding="utf-8")
            with self.assertRaises(repo.CatalogError) as caught:
                repo._load_release_fixture(metadata_dir, "owner/repo")
            self.assertTrue(
                str(caught.exception).endswith("owner__repo.json must be an object"),
                str(caught.exception),
            )


class WriteIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.output_dir = pathlib.Path(self._tmp.name) / "site"
        self.output_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _document(self, signed: bool) -> str:
        repo._write_index(self.output_dir, resolved_apps(), signed)
        return (self.output_dir / "index.html").read_text(encoding="utf-8")

    def test_writes_index_html_in_output_dir(self) -> None:
        self._document(False)
        self.assertEqual(list(self.output_dir.iterdir()), [self.output_dir / "index.html"])

    def test_unsigned_status_paragraph(self) -> None:
        self.assertIn(
            "<p>Repository status: unsigned validation build.</p>", self._document(False)
        )

    def test_signed_status_paragraph(self) -> None:
        document = self._document(True)
        self.assertIn("<p>Repository status: signed.</p>", document)
        self.assertNotIn(
            "<p>Repository status: unsigned validation build.</p>", document
        )

    def test_exact_published_and_blocked_rows_in_order_with_escaping(self) -> None:
        document = self._document(False)
        self.assertIn(PUBLISHED_ROW, document)
        self.assertIn(BLOCKED_ROW, document)
        self.assertIn(PUBLISHED_ROW + "\n" + BLOCKED_ROW, document)

    def test_fixed_header_and_metadata_links(self) -> None:
        document = self._document(False)
        self.assertIn(FLATPAKREPO_LINK, document)
        self.assertIn(FLATPAKREF_LINK, document)
        self.assertIn(RESOLVED_LINK, document)

    def test_fixed_footer_line(self) -> None:
        self.assertIn(FOOTER_LINE, self._document(False))

    def test_document_ends_with_closing_tags_and_newline(self) -> None:
        self.assertTrue(self._document(False).endswith("</body></html>\n"))


if __name__ == "__main__":
    unittest.main()
