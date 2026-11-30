#!/usr/bin/env python3
"""Offline guards for the never-tested catalog primitives in scripts/spaced_github_repo.py."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import shutil
import tempfile
import unittest


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = REPOSITORY_ROOT / "scripts" / "spaced_github_repo.py"
SPEC = importlib.util.spec_from_file_location("spaced_github_repo", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
repo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(repo)


class RequireMappingTests(unittest.TestCase):
    def test_passes_through_dicts(self) -> None:
        value = {"a": 1}
        self.assertIs(repo._require_mapping(value, "catalog"), value)
        self.assertEqual(repo._require_mapping({}, "catalog"), {})

    def test_rejects_non_objects(self) -> None:
        for bad in ([], "x", 123, None, True):
            with self.subTest(bad=bad):
                with self.assertRaises(repo.CatalogError) as caught:
                    repo._require_mapping(bad, "section")
                self.assertEqual(str(caught.exception), "section must be an object")


class RequireListTests(unittest.TestCase):
    def test_passes_through_lists(self) -> None:
        value = [1, 2]
        self.assertIs(repo._require_list(value, "apps"), value)
        self.assertEqual(repo._require_list([], "apps"), [])

    def test_rejects_non_arrays(self) -> None:
        for bad in ({}, "x", 123, None):
            with self.subTest(bad=bad):
                with self.assertRaises(repo.CatalogError) as caught:
                    repo._require_list(bad, "catalog.apps")
                self.assertEqual(str(caught.exception), "catalog.apps must be an array")


class RequireNonemptyStringTests(unittest.TestCase):
    def test_passes_through_nonempty_strings(self) -> None:
        self.assertEqual(repo._require_nonempty_string("x", "name"), "x")
        self.assertEqual(repo._require_nonempty_string("x ", "name"), "x ")

    def test_rejects_blank_and_non_strings(self) -> None:
        for bad in ("", "  ", 123, None, []):
            with self.subTest(bad=bad):
                with self.assertRaises(repo.CatalogError) as caught:
                    repo._require_nonempty_string(bad, "title")
                self.assertEqual(
                    str(caught.exception), "title must be a non-empty string"
                )


class RequireKeysTests(unittest.TestCase):
    def test_returns_none_when_ok(self) -> None:
        value = {"a": 1, "b": 2}
        self.assertIsNone(repo._require_keys(value, ["a"], ["a", "b"], "section"))

    def test_missing_required_keys_are_sorted(self) -> None:
        with self.assertRaises(repo.CatalogError) as caught:
            repo._require_keys(
                {"beta": 1}, ["alpha", "zeta", "beta"], ["alpha", "beta", "zeta"], "catalog"
            )
        self.assertEqual(str(caught.exception), "catalog is missing: alpha, zeta")

    def test_unknown_keys_are_sorted(self) -> None:
        with self.assertRaises(repo.CatalogError) as caught:
            repo._require_keys(
                {"keep": 1, "zeta": 2, "alpha": 3}, ["keep"], ["keep"], "catalog"
            )
        self.assertEqual(
            str(caught.exception), "catalog has unknown keys: alpha, zeta"
        )

    def test_missing_wins_over_unknown(self) -> None:
        with self.assertRaises(repo.CatalogError) as caught:
            repo._require_keys({"zeta": 1}, ["alpha"], ["alpha"], "catalog")
        self.assertEqual(str(caught.exception), "catalog is missing: alpha")


class RequireHttpsUrlTests(unittest.TestCase):
    def test_passes_through_https_urls(self) -> None:
        url = "https://crhy.github.io/spacedbazaar/spaced-github.flatpakrepo"
        self.assertEqual(repo._require_https_url(url, "remote.icon"), url)

    def test_rejects_http_urls(self) -> None:
        with self.assertRaises(repo.CatalogError) as caught:
            repo._require_https_url("http://x", "remote.icon")
        self.assertEqual(str(caught.exception), "remote.icon must be an HTTPS URL")

    def test_runs_the_nonempty_string_rule_first(self) -> None:
        for bad in ("", "  ", 123, None):
            with self.subTest(bad=bad):
                with self.assertRaises(repo.CatalogError) as caught:
                    repo._require_https_url(bad, "remote.icon")
                self.assertEqual(
                    str(caught.exception), "remote.icon must be a non-empty string"
                )


class CanonicalJsonBytesTests(unittest.TestCase):
    def test_sorts_nested_keys_and_adds_trailing_newline(self) -> None:
        value = {"b": {"d": 1, "c": [3, {"f": 2, "e": 1}]}, "a": "x"}
        expected = (
            '{\n'
            '  "a": "x",\n'
            '  "b": {\n'
            '    "c": [\n'
            '      3,\n'
            '      {\n'
            '        "e": 1,\n'
            '        "f": 2\n'
            '      }\n'
            '    ],\n'
            '    "d": 1\n'
            '  }\n'
            '}\n'
        ).encode("utf-8")
        self.assertEqual(repo.canonical_json_bytes(value), expected)
        self.assertTrue(repo.canonical_json_bytes(value).endswith(b"\n"))

    def test_bytes_are_stable_across_calls(self) -> None:
        value = {"z": 1, "a": {"y": 2, "b": 3}}
        first = repo.canonical_json_bytes(value)
        second = repo.canonical_json_bytes(value)
        self.assertEqual(first, second)
        self.assertIsInstance(first, bytes)


class PathTests(unittest.TestCase):
    def test_returns_pathlib_path_for_strings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = str(pathlib.Path(tmp) / "catalog.json")
            result = repo._path(target)
            self.assertIsInstance(result, pathlib.Path)
            self.assertEqual(result, pathlib.Path(target).expanduser().resolve())

    def test_expands_user_and_resolves_relative_paths(self) -> None:
        self.assertEqual(repo._path("~"), pathlib.Path("~").expanduser())
        relative = repo._path("catalog/crhy-flatpaks.json")
        self.assertTrue(relative.is_absolute())
        self.assertEqual(relative.parts[-2:], ("catalog", "crhy-flatpaks.json"))


class LoadCatalogTests(unittest.TestCase):
    def test_reads_and_validates_a_catalog_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog_path = pathlib.Path(tmp) / "catalog.json"
            shutil.copyfile(REPOSITORY_ROOT / "catalog" / "crhy-flatpaks.json", catalog_path)
            catalog = repo.load_catalog(catalog_path)
            self.assertIsInstance(catalog, dict)
            self.assertEqual(
                json.loads(catalog_path.read_text(encoding="utf-8")), catalog
            )
            self.assertEqual(catalog["remote"]["name"], "spaced-github")

    def test_missing_file_raises_catalog_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(repo.CatalogError) as caught:
                repo.load_catalog(pathlib.Path(tmp) / "absent.json")
            self.assertTrue(
                str(caught.exception).startswith("cannot read catalog"),
                str(caught.exception),
            )

    def test_malformed_json_raises_catalog_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            catalog_path = pathlib.Path(tmp) / "catalog.json"
            catalog_path.write_text("{ this is not json", encoding="utf-8")
            with self.assertRaises(repo.CatalogError) as caught:
                repo.load_catalog(catalog_path)
            self.assertTrue(
                str(caught.exception).startswith("cannot read catalog"),
                str(caught.exception),
            )

    def test_catalog_error_is_a_runtime_error(self) -> None:
        self.assertTrue(issubclass(repo.CatalogError, RuntimeError))


class BuildParserTests(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = repo.build_parser()

    def test_validate_subcommand(self) -> None:
        args = self.parser.parse_args(["validate"])
        self.assertEqual(args.command, "validate")
        self.assertIsInstance(args.catalog, pathlib.Path)
        self.assertEqual(args.catalog.parts[-2:], ("catalog", "crhy-flatpaks.json"))

    def test_resolve_subcommand(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            catalog = root / "catalog.json"
            output = root / "resolved.json"
            metadata = root / "fixtures"
            args = self.parser.parse_args(
                [
                    "--catalog",
                    str(catalog),
                    "resolve",
                    "--output",
                    str(output),
                    "--release-metadata-dir",
                    str(metadata),
                ]
            )
            self.assertEqual(args.command, "resolve")
            self.assertEqual(args.catalog, catalog.expanduser().resolve())
            self.assertEqual(args.output, output.expanduser().resolve())
            self.assertEqual(
                args.release_metadata_dir, metadata.expanduser().resolve()
            )

    def test_resolve_defaults_metadata_dir_to_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            args = self.parser.parse_args(["resolve", "--output", str(pathlib.Path(tmp) / "out.json")])
            self.assertIsNone(args.release_metadata_dir)

    def test_build_subcommand(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            args = self.parser.parse_args(
                [
                    "build",
                    "--output-dir",
                    str(root / "repo"),
                    "--cache-dir",
                    str(root / "cache"),
                    "--gpg-sign",
                    "DEADBEEF",
                    "--require-signing",
                    "--no-static-deltas",
                ]
            )
            self.assertEqual(args.command, "build")
            self.assertEqual(args.output_dir, (root / "repo").expanduser().resolve())
            self.assertEqual(args.cache_dir, (root / "cache").expanduser().resolve())
            self.assertEqual(args.gpg_sign, "DEADBEEF")
            self.assertIsNone(args.gpg_homedir)
            self.assertIsNone(args.release_metadata_dir)
            self.assertTrue(args.require_signing)
            self.assertTrue(args.no_static_deltas)

    def test_unknown_argument_raises_system_exit(self) -> None:
        with self.assertRaises(SystemExit):
            self.parser.parse_args(["--nope"])
        with self.assertRaises(SystemExit):
            self.parser.parse_args(["validate", "--bogus-flag"])

    def test_missing_subcommand_raises_system_exit(self) -> None:
        with self.assertRaises(SystemExit):
            self.parser.parse_args([])


if __name__ == "__main__":
    unittest.main()
