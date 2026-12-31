"""New Flatpak installs go to the system installation, shared by every user
(crhy/spaced#670), and work from inside the sandbox."""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SharedFlatpakInstallTests(unittest.TestCase):
    def test_the_install_dialog_prefers_the_system_installation(self):
        dialog = (ROOT / "src/bz-transaction-dialog.c").read_text(encoding="utf-8")
        self.assertIn("prefer_system_installation (store);", dialog)
        self.assertNotIn("prefer_user_installation", dialog)
        self.assertIn("first_system_radio = GTK_CHECK_BUTTON (radio);", dialog)

    def test_entries_keep_the_installation_they_come_from(self):
        entry = (ROOT / "src/bz-flatpak-entry.c").read_text(encoding="utf-8")
        self.assertIn("self->user             = user;", entry)

    def test_system_apps_are_offered_updates(self):
        instance = (ROOT / "src/bz-flatpak-instance.c").read_text(encoding="utf-8")
        fiber = instance.split("retrieve_updates_fiber (GatherRefsData *data)\n{", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("iref = g_ptr_array_index (system_refs, i);", fiber)
        self.assertNotIn("#ifndef SANDBOXED_LIBFLATPAK\n  if (self->system", fiber)

    def test_system_installs_from_the_sandbox_skip_revokefs(self):
        # revokefs-fuse would be mounted on the host (through the fusermount
        # wrapper), out of the sandbox's sight, so the system helper finds an
        # empty pull and fails with "Path does not exist". Without it,
        # libflatpak hands the helper a child repo both sides can read.
        manifest = json.loads((ROOT / "build-aux/flatpak/io.github.crhy.SpacedBazaar.json").read_text(encoding="utf-8"))
        self.assertIn("--env=FLATPAK_REVOKEFS_FUSE=/nonexistent", manifest["finish-args"])
        self.assertIn("--filesystem=/var/tmp", manifest["finish-args"])

    def test_flathub_is_looked_for_in_the_system_installation_first(self):
        instance = (ROOT / "src/bz-flatpak-instance.c").read_text(encoding="utf-8")
        fiber = instance.rsplit("ensure_flathub_fiber (EnsureFlathubData *data)", 1)[1]
        fiber = fiber.split("#else", 1)[1].split("#endif", 1)[0]
        self.assertLess(fiber.index("self->system, \"flathub\""), fiber.index("self->user, \"flathub\""))


if __name__ == "__main__":
    unittest.main()
