"""crhy/spacedbazaar#27: the apt alternative must be checked against this machine before it is offered."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).parents[1]
ALTERNATIVES = (ROOT / "src/bz-apt-alternatives.c").read_text(encoding="utf-8")
ALTERNATIVES_HEADER = (ROOT / "src/bz-apt-alternatives.h").read_text(encoding="utf-8")
GROUP_HEADER = (ROOT / "src/bz-entry-group.h").read_text(encoding="utf-8")
GROUP_SOURCE = (ROOT / "src/bz-entry-group.c").read_text(encoding="utf-8")
FULL_VIEW_SOURCE = (ROOT / "src/bz-full-view.c").read_text(encoding="utf-8")
INSTALL_CONTROLS = (ROOT / "src/bz-install-controls.c").read_text(encoding="utf-8")
WINDOW = (ROOT / "src/bz-window.c").read_text(encoding="utf-8")

# Real `apt-cache policy` output from a Spaced Linux (Devuan) machine, plus the
# shape a stale package list and an unknown package produce.
POLICY_AVAILABLE = """bleachbit:
  Installed: (none)
  Candidate: 6.0.6-1
  Version table:
     6.0.6-1 500
        500 http://deb.devuan.org/merged ceres/main amd64 Packages
        500 http://deb.devuan.org/merged ceres/main i386 Packages
"""

POLICY_INSTALLED = """apt:
  Installed: 3.3.7devuan1
  Candidate: 3.3.7devuan1
  Version table:
 *** 3.3.7devuan1 500
        500 http://deb.devuan.org/merged ceres/main amd64 Packages
        100 /var/lib/dpkg/status
"""

# What a stale list answers for a package apt used to know about.
POLICY_STALE = """somepkg:
  Installed: (none)
  Candidate: (none)
  Version table:
"""

# `apt-cache policy nosuchpkg-xyz` on this machine: no output at all, rc 0.
POLICY_UNRESOLVED = ""


def function_body(source: str, name: str) -> str:
    start = source.index(f"{name} (")
    return source[start : source.index("\n}\n", start)]


LITERAL = r'"((?:[^"\\\n]|\\.)*)"'


def literal_messages(source: str) -> list[str]:
    """Runs of adjacent C string literals joined, the way the compiler sees them."""
    messages = []
    for run in re.finditer(r"(?:\s*" + LITERAL + r")+", source):
        messages.append("".join(re.findall(LITERAL, run.group(0))))
    return messages


def parse_policy(output: str):
    """Mirror of the C parser in src/bz-apt-alternatives.c."""
    installed = None
    candidate = None
    source = None
    saw_candidate = False

    for line in output.splitlines():
        if line.startswith("  Installed: "):
            value = line[len("  Installed: "):].strip()
            installed = None if value == "(none)" else value
        elif line.startswith("  Candidate: "):
            value = line[len("  Candidate: "):].strip()
            saw_candidate = True
            if value != "(none)":
                candidate = value
        elif source is None and line.endswith(" Packages"):
            start = line.lstrip(" \t")
            start = start.lstrip("0123456789")
            start = start.lstrip(" ")
            origin = start[: len(start) - len(" Packages")].strip()
            if origin:
                source = origin

    if not saw_candidate:
        return "UNKNOWN", None, None, None
    return ("READY" if candidate is not None else "NONE"), candidate, installed, source


class CandidateParserTests(unittest.TestCase):
    def test_an_available_package_yields_ready_with_candidate_and_source(self):
        state, candidate, installed, source = parse_policy(POLICY_AVAILABLE)
        self.assertEqual(state, "READY")
        self.assertEqual(candidate, "6.0.6-1")
        self.assertIsNone(installed)
        self.assertEqual(source, "http://deb.devuan.org/merged ceres/main amd64")

    def test_a_stale_list_with_no_candidate_is_not_offered_as_a_command(self):
        state, candidate, installed, source = parse_policy(POLICY_STALE)
        self.assertEqual(state, "NONE")
        self.assertIsNone(candidate)
        self.assertIsNone(installed)

    def test_an_installed_apt_build_is_reported_beside_the_candidate(self):
        state, candidate, installed, source = parse_policy(POLICY_INSTALLED)
        self.assertEqual(state, "READY")
        self.assertEqual(candidate, "3.3.7devuan1")
        self.assertEqual(installed, "3.3.7devuan1")
        self.assertEqual(source, "http://deb.devuan.org/merged ceres/main amd64")

    def test_an_unanswerable_package_is_unknown_not_none(self):
        state, candidate, installed, source = parse_policy(POLICY_UNRESOLVED)
        self.assertEqual(state, "UNKNOWN")
        self.assertIsNone(candidate)

    def test_the_c_parser_uses_the_same_rules(self):
        self.assertIn('g_str_has_prefix (line, "  Installed: ")', ALTERNATIVES)
        self.assertIn('g_str_has_prefix (line, "  Candidate: ")', ALTERNATIVES)
        self.assertIn('(none)', ALTERNATIVES)
        self.assertIn('" Packages"', ALTERNATIVES)


class CandidateCheckTests(unittest.TestCase):
    def test_the_check_asks_apt_on_the_host_machine(self):
        self.assertIn("bz_apt_candidate_check", ALTERNATIVES_HEADER)
        self.assertRegex(
            ALTERNATIVES,
            re.compile(
                r"bz_apt_candidate_check \(const char\s+\*package,\s*"
                r"BzAptCandidateState\s+\*state,\s*char\s+\*\*candidate_version,\s*"
                r"char\s+\*\*installed_version,\s*char\s+\*\*source\)",
                re.S,
            ),
        )
        self.assertIn("flatpak-spawn --host apt-cache policy %s", ALTERNATIVES)

    def test_a_failed_ask_reports_nothing(self):
        check = function_body(ALTERNATIVES, "bz_apt_candidate_check")
        self.assertIn("exit_status != 0", check)
        self.assertIn("return FALSE;", check)

    def test_the_three_states_are_declared(self):
        for name in (
            "BZ_APT_CANDIDATE_UNKNOWN",
            "BZ_APT_CANDIDATE_NONE",
            "BZ_APT_CANDIDATE_READY",
        ):
            self.assertIn(name, ALTERNATIVES_HEADER)


class GroupAccessorTests(unittest.TestCase):
    def test_the_group_exposes_the_candidate_check(self):
        self.assertIn("bz_entry_group_get_apt_candidate", GROUP_HEADER)

    def test_the_accessor_checks_the_alternative_package(self):
        body = function_body(GROUP_SOURCE, "bz_entry_group_get_apt_candidate")
        self.assertIn("bz_entry_group_get_apt_alternative (self, &package, &reason)", body)
        self.assertRegex(
            body,
            re.compile(
                r"bz_apt_candidate_check \(package, state, candidate_version,\s*"
                r"installed_version, source\)"
            ),
        )


class OfferTests(unittest.TestCase):
    def test_the_app_page_names_the_candidate_version_when_known(self):
        self.assertIn("bz_entry_group_get_apt_candidate", FULL_VIEW_SOURCE)
        self.assertIn('_ ("Also in apt as %s %s: %s")', FULL_VIEW_SOURCE)

    def test_the_offer_carries_the_command_only_when_apt_can_install(self):
        for source in (INSTALL_CONTROLS, WINDOW):
            self.assertIn("BZ_APT_CANDIDATE_READY", source)
            self.assertIn("sudo apt install %s", source)
            self.assertIn("no installable %s candidate on this machine", source)
            self.assertIn("cannot check apt on this machine", source)

    def test_both_formats_installed_names_which_build_each_action_acts_on(self):
        for source in (INSTALL_CONTROLS, WINDOW):
            self.assertIn("bz_entry_group_get_removable", source)
            messages = literal_messages(source)
            self.assertTrue(
                any("Launch and Remove act on the Flatpak build" in m for m in messages)
            )
            self.assertTrue(any("keeps its own profile" in m for m in messages))
            self.assertTrue(any("does not move data between them" in m for m in messages))

    def test_no_string_claims_format_switching_transfers_the_profile(self):
        for source in (FULL_VIEW_SOURCE, INSTALL_CONTROLS, WINDOW, ALTERNATIVES):
            for message in literal_messages(source):
                if "profile" not in message or "format" not in message:
                    continue
                self.assertIn("does not move data between them", message)


if __name__ == "__main__":
    unittest.main()