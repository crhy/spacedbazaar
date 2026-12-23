#!/usr/bin/env python3
"""Offline guards for the never-tested locale helpers of scripts/countries.py
(read_linguas, normalize_locale_code, get_country_translation, log).

babel is not installed on this machine, so scripts/countries.py sys.exit(1)s at
import unless a recording stub babel.Locale is in sys.modules before the
importlib load. The real gi/GLib branch imports fine, so no gi stub is needed.
build_variant is deliberately out of scope: it builds real GLib.VariantBuilder
typed data and is never called here.
"""

from __future__ import annotations

import importlib.util
import io
import pathlib
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout


REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = REPOSITORY_ROOT / "scripts" / "countries.py"


class StubLocale:
    """Recording stand-in for babel.Locale.

    The constructor records its arguments (identifier, script, territory) in
    ``calls`` and exposes a ``territories`` dict that maps COUNTRY_CODE -> name.
    ``raise_on_construct`` makes construction raise so the guard can pin the
    exception -> None + verbose log path.
    """

    calls: list[dict] = []
    territories: dict[str, str] = {}
    raise_on_construct: bool = False

    def __init__(self, identifier: str, script: str | None = None,
                 territory: str | None = None) -> None:
        if StubLocale.raise_on_construct:
            raise RuntimeError("stub Locale construction failed")
        StubLocale.calls.append(
            {"identifier": identifier, "script": script, "territory": territory}
        )
        self.territories = dict(StubLocale.territories)


def install_stub_babel() -> None:
    """Put a fake ``babel`` exposing Locale=StubLocale in sys.modules."""
    babel = types.ModuleType("babel")
    babel.Locale = StubLocale
    sys.modules["babel"] = babel


def reset_stub(territories: dict[str, str] | None = None,
               raise_on_construct: bool = False) -> None:
    StubLocale.calls = []
    StubLocale.territories = dict(territories or {})
    StubLocale.raise_on_construct = raise_on_construct


def capture_stdout(action) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        action()
    return buf.getvalue()


install_stub_babel()
SPEC = importlib.util.spec_from_file_location("countries", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
countries = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(countries)


class ReadLinguasTests(unittest.TestCase):
    def test_skips_blank_and_comment_lines_keeps_order_strips_ws(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            linguas = pathlib.Path(tmp) / "LINGUAS"
            linguas.write_text(
                "# comment\n\n de\nzh_CN\nfa_IR\n#end\n pt \n", encoding="utf-8"
            )
            self.assertEqual(
                countries.read_linguas(str(linguas)),
                ["de", "zh_CN", "fa_IR", "pt"],
            )

    def test_empty_file_yields_no_languages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            linguas = pathlib.Path(tmp) / "LINGUAS"
            linguas.write_text("", encoding="utf-8")
            self.assertEqual(countries.read_linguas(str(linguas)), [])


class NormalizeLocaleCodeTests(unittest.TestCase):
    def test_three_map_entries(self) -> None:
        self.assertEqual(countries.normalize_locale_code("zh_CN"), "zh_Hans_CN")
        self.assertEqual(countries.normalize_locale_code("zh_TW"), "zh_Hant_TW")

    def test_fa_ir_maps_to_itself(self) -> None:
        self.assertEqual(countries.normalize_locale_code("fa_IR"), "fa_IR")

    def test_everything_else_passes_through_verbatim(self) -> None:
        for code in ("de", "en_US", "xx_YY", "pt_BR"):
            self.assertEqual(countries.normalize_locale_code(code), code)


class GetCountryTranslationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._verbose = countries.verbose
        countries.verbose = False
        reset_stub()

    def tearDown(self) -> None:
        countries.verbose = self._verbose
        reset_stub()

    def test_one_part_code_constructs_identifier_only(self) -> None:
        reset_stub(territories={"FR": "Frankreich"})
        self.assertEqual(countries.get_country_translation("FR", "de"), "Frankreich")
        self.assertEqual(
            StubLocale.calls, [{"identifier": "de", "script": None, "territory": None}]
        )

    def test_three_part_code_constructs_script_and_territory(self) -> None:
        reset_stub(territories={"FR": "France"})
        self.assertEqual(countries.get_country_translation("FR", "zh_CN"), "France")
        self.assertEqual(
            StubLocale.calls,
            [{"identifier": "zh", "script": "Hans", "territory": "CN"}],
        )

    def test_two_part_code_constructs_territory_only(self) -> None:
        reset_stub(territories={"US": "United States"})
        self.assertEqual(
            countries.get_country_translation("US", "en_US"), "United States"
        )
        self.assertEqual(
            StubLocale.calls,
            [{"identifier": "en", "script": None, "territory": "US"}],
        )

    def test_country_lookup_is_uppercased(self) -> None:
        reset_stub(territories={"FR": "France"})
        self.assertEqual(countries.get_country_translation("fr", "de"), "France")
        self.assertEqual(countries.get_country_translation("Fr", "de"), "France")

    def test_missing_territory_returns_none(self) -> None:
        reset_stub(territories={"DE": "Germany"})
        self.assertIsNone(countries.get_country_translation("FR", "de"))

    def test_empty_territory_name_returns_none(self) -> None:
        reset_stub(territories={"FR": ""})
        self.assertIsNone(countries.get_country_translation("FR", "de"))

    def test_exception_returns_none_and_is_silent_when_not_verbose(self) -> None:
        countries.verbose = False
        reset_stub(raise_on_construct=True)
        logged = capture_stdout(
            lambda: self.assertIsNone(countries.get_country_translation("FR", "de"))
        )
        self.assertEqual(logged, "")

    def test_exception_logs_one_line_with_codes_when_verbose(self) -> None:
        countries.verbose = True
        reset_stub(raise_on_construct=True)
        logged = capture_stdout(
            lambda: self.assertIsNone(countries.get_country_translation("FR", "de"))
        )
        self.assertIn("Warning: Could not get translation for", logged)
        self.assertIn("FR", logged)
        self.assertIn("de", logged)
        self.assertEqual(logged.count("\n"), 1)


class LogTests(unittest.TestCase):
    def setUp(self) -> None:
        self._verbose = countries.verbose

    def tearDown(self) -> None:
        countries.verbose = self._verbose

    def test_silent_when_verbose_false(self) -> None:
        countries.verbose = False
        self.assertEqual(capture_stdout(lambda: countries.log("hello")), "")

    def test_prints_line_when_verbose_true(self) -> None:
        countries.verbose = True
        self.assertEqual(capture_stdout(lambda: countries.log("hello")), "hello\n")


if __name__ == "__main__":
    unittest.main()
