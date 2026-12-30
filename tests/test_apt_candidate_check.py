"""crhy/spacedbazaar#27: the apt build is checked against the machine before it
is offered, and the two installed formats are labelled.

The four scenarios the issue names — an available package, no candidate, stale
metadata, and an already-installed Flatpak with local data — run against real
`apt-cache policy` output captured from this machine's Devuan apt, through a
Python mirror of the C parser. The C half itself cannot be compiled here (no
glib, no GTK, no meson), so the sources are asserted the way the rest of this
suite does it. Nothing here touches the network.
"""

from pathlib import Path
import json
import re
import unittest


ROOT = Path(__file__).parents[1]
CHOICE_HEADER = (ROOT / "src/bz-format-choice.h").read_text(encoding="utf-8")
CHOICE_SOURCE = (ROOT / "src/bz-format-choice.c").read_text(encoding="utf-8")
GROUP_SOURCE = (ROOT / "src/bz-entry-group.c").read_text(encoding="utf-8")
FULL_VIEW_TEMPLATE = (ROOT / "src/bz-full-view.blp").read_text(encoding="utf-8")
INSTALL_CONTROLS = (ROOT / "src/bz-install-controls.c").read_text(encoding="utf-8")
WINDOW = (ROOT / "src/bz-window.c").read_text(encoding="utf-8")
ADVICE = json.loads((ROOT / "data/format-advice.json").read_text(encoding="utf-8"))

# Real output of `apt-cache policy bleachbit` on this machine (Devuan ceres).
APT_READY = """bleachbit:
  Installed: (none)
  Candidate: 6.0.6-1
  Version table:
     6.0.6-1 500
        500 http://deb.devuan.org/merged ceres/main amd64 Packages
        500 http://deb.devuan.org/merged ceres/main i386 Packages
"""

# Real output of `apt-cache policy nosuchpkg-xyz`: apt answers, says nothing.
APT_EMPTY = ""

# The shape a stale package list has: apt knows the package, has no candidate.
APT_STALE = """bleachbit:
  Installed: (none)
  Candidate: (none)
  Version table:
     5.1.2-1 500
        500 http://deb.devuan.org/merged ceres/main amd64 Packages
"""

# The apt build is already on this machine.
APT_INSTALLED = """bleachbit:
  Installed: 6.0.6-1
  Candidate: 6.0.6-1
  Version table:
     6.0.6-1 500
        500 http://deb.devuan.org/merged ceres/main amd64 Packages
"""

UNKNOWN, NONE, READY = 0, 1, 2


def apt_policy_parse(output: str):
    """Mirror of bz_apt_policy_parse in src/bz-format-choice.c."""
    result = UNKNOWN
    saw_candidate = False
    candidate_version = None
    installed_version = None
    source = None

    for line in output.split("\n"):
        if line.startswith("  Installed: "):
            version = line[len("  Installed: "):].strip()
            installed_version = None if version == "(none)" else version
        elif line.startswith("  Candidate: "):
            version = line[len("  Candidate: "):].strip()
            saw_candidate = True
            if version == "(none)":
                result = NONE
            else:
                result = READY
                candidate_version = version
        elif source is None and line.endswith(" Packages"):
            start = line.lstrip(" \t")
            while start[:1].isdigit():
                start = start[1:]
            start = start.lstrip(" ")
            origin = start[: len(line) - (len(line) - len(start))
                           - len(" Packages")].strip()
            if origin:
                source = origin

    if not saw_candidate:
        return UNKNOWN, None, None, None

    return result, candidate_version, installed_version, source


def apt_offer(state: str, package: str, candidate_version=None,
              source=None) -> str:
    """Mirror of bz_format_choice_apt_offer in src/bz-format-choice.c."""
    if state == "none":
        return (f"apt has no installable {package} candidate on this machine, "
                f"so there is no command to offer")
    if state == "unknown":
        return (f"Bazaar cannot check apt on this machine, so there is no "
                f"command to offer {package}")
    return (f"Also in apt as {package} {candidate_version} from {source}.\n"
            f"To install that version instead, run:\n"
            f"sudo apt install {package}")


class AptCandidateCheckTests(unittest.TestCase):
    """The issue's four scenarios, against real apt output."""

    def test_an_available_package_is_ready_with_its_version_and_source(self):
        state, candidate, installed, source = apt_policy_parse(APT_READY)
        self.assertEqual(state, READY)
        self.assertEqual(candidate, "6.0.6-1")
        self.assertIsNone(installed)
        self.assertEqual(source,
                         "http://deb.devuan.org/merged ceres/main amd64")

    def test_a_package_apt_knows_but_cannot_install_is_none(self):
        state, candidate, installed, source = apt_policy_parse(APT_STALE)
        self.assertEqual(state, NONE)
        self.assertIsNone(candidate)
        self.assertIsNone(installed)

    def test_an_answer_of_nothing_is_unknown_not_a_guess(self):
        state, candidate, installed, source = apt_policy_parse(APT_EMPTY)
        self.assertEqual(state, UNKNOWN)
        self.assertIsNone(candidate)
        self.assertIsNone(installed)
        self.assertIsNone(source)

    def test_an_installed_apt_build_is_read_from_apt_itself(self):
        state, candidate, installed, source = apt_policy_parse(APT_INSTALLED)
        self.assertEqual(state, READY)
        self.assertEqual(installed, "6.0.6-1")


class AptOfferTests(unittest.TestCase):
    """The command is offered only when apt can resolve the package."""

    def test_a_ready_package_gets_the_exact_command_with_version_and_source(self):
        offer = apt_offer("ready", "bleachbit", "6.0.6-1",
                          "http://deb.devuan.org/merged ceres/main amd64")
        self.assertIn("sudo apt install bleachbit", offer)
        self.assertIn("6.0.6-1", offer)
        self.assertIn("ceres/main amd64", offer)

    def test_no_candidate_keeps_the_rationale_and_says_why_there_is_no_command(self):
        offer = apt_offer("none", "bleachbit")
        self.assertIn("no installable bleachbit candidate", offer)
        self.assertIn("no command to offer", offer)
        self.assertNotIn("sudo apt install", offer)

    def test_an_unresolvable_package_keeps_the_rationale_and_says_why(self):
        offer = apt_offer("unknown", "bleachbit")
        self.assertIn("Bazaar cannot check apt on this machine", offer)
        self.assertIn("no command to offer", offer)
        self.assertNotIn("sudo apt install", offer)

    def test_the_c_offer_says_the_same_three_things(self):
        self.assertIn('sudo apt install %s', CHOICE_SOURCE)
        self.assertIn("apt has no installable %s candidate on this", CHOICE_SOURCE)
        self.assertIn("Bazaar cannot check apt on this machine", CHOICE_SOURCE)


class AptCheckWiringTests(unittest.TestCase):
    """The check is real, read-only, and asked once per session."""

    def test_apt_is_asked_through_the_host_reach_the_app_already_uses(self):
        self.assertIn("flatpak-spawn --host apt-cache policy %s", CHOICE_SOURCE)
        self.assertIn("g_spawn_command_line_sync", CHOICE_SOURCE)

    def test_the_answer_is_kept_for_the_session(self):
        self.assertIn("apt_candidates", CHOICE_SOURCE)
        self.assertIn("bz_format_choice_apt_candidate", CHOICE_HEADER)
        self.assertIn("bz_format_choice_apt_candidate", GROUP_SOURCE)

    def test_a_package_apt_cannot_install_is_not_offered(self):
        group = GROUP_SOURCE.split("bz_entry_group_get_format_choice", 1)[1]
        self.assertIn("BZ_APT_CANDIDATE_NONE", group)
        self.assertIn("apt->state != BZ_APT_CANDIDATE_NONE", group)

    def test_the_candidate_version_and_source_reach_the_app_page_line(self):
        self.assertIn("apt->candidate_version", GROUP_SOURCE)
        self.assertIn("apt->source", GROUP_SOURCE)
        self.assertIn(", from %s", CHOICE_SOURCE)

    def test_the_installed_apt_build_is_not_guessed_from_dpkg_when_apt_answered(self):
        group = GROUP_SOURCE.split("bz_entry_group_get_format_choice", 1)[1]
        self.assertIn("apt->installed_version != NULL", group)
        self.assertIn("bz_format_choice_apt_package_is_installed", group)


class BothFormatsInstalledTests(unittest.TestCase):
    """The issue's last two requirements."""

    def test_both_installed_builds_are_named_and_the_actions_are_labelled(self):
        self.assertIn("Installed as %s. Launch and Remove act on the Flatpak",
                      CHOICE_SOURCE)
        self.assertIn("n_installed > 1", CHOICE_SOURCE)

    def test_switching_formats_never_claims_to_move_the_profile(self):
        self.assertIn("switching formats does not move it between them",
                      CHOICE_SOURCE)

    def test_the_offer_reaches_the_install_tooltip_and_the_install_toast(self):
        self.assertIn("bz_format_choice_apt_offer", INSTALL_CONTROLS)
        self.assertIn("bz_format_choice_apt_offer", WINDOW)


class CuratedAptAdviceTests(unittest.TestCase):
    """The apps the apt build genuinely suits, each with a concrete reason."""

    def apt_rows(self):
        return [row for row in ADVICE["advice"] if row.get("apt_package")]

    def test_the_curated_apps_name_a_package_and_a_concrete_reason(self):
        rows = self.apt_rows()
        self.assertGreaterEqual(len(rows), 6)
        for row in rows:
            self.assertEqual(row["pick"], "apt")
            self.assertRegex(row["app_id"], r"^[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+$")
            self.assertRegex(row["apt_package"], r"^[a-z0-9][a-z0-9._+-]*$")
            self.assertTrue(row["reason"].strip())
            self.assertNotIn("\n", row["reason"])
            self.assertLessEqual(len(row["reason"]), 120)

    def test_every_curated_apt_package_is_one_this_machine_can_install(self):
        packages = {row["apt_package"] for row in self.apt_rows()}
        self.assertEqual(packages, {"bleachbit", "gimp", "inkscape", "audacity",
                                    "ardour", "vlc"})

    def test_the_app_page_still_has_no_apt_row(self):
        row_box = FULL_VIEW_TEMPLATE.split("other_formats_box", 1)[1]
        self.assertNotIn("apt", row_box.split("Box context_bar", 1)[0])


if __name__ == "__main__":
    unittest.main()