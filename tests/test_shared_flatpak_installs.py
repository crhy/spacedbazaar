"""New Flatpak installs go to the system installation, shared by every user
(crhy/spaced#670); installed apps keep the installation they came from."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SharedFlatpakInstallTests(unittest.TestCase):
    def test_a_new_install_targets_the_system_installation(self):
        entry = (ROOT / "src/bz-flatpak-entry.c").read_text(encoding="utf-8")
        self.assertIn("self->user             = FLATPAK_IS_INSTALLED_REF (ref) ? user : FALSE;", entry)

    def test_flathub_is_looked_for_in_the_system_installation_first(self):
        instance = (ROOT / "src/bz-flatpak-instance.c").read_text(encoding="utf-8")
        fiber = instance.rsplit("ensure_flathub_fiber (EnsureFlathubData *data)", 1)[1]
        fiber = fiber.split("#else", 1)[1].split("#endif", 1)[0]
        self.assertLess(fiber.index("self->system, \"flathub\""), fiber.index("self->user, \"flathub\""))


if __name__ == "__main__":
    unittest.main()
