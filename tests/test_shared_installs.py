"""crhy/spaced#670: apps are shared by every user on the computer.

A new Flatpak install goes to the system installation by default (apps that
are already installed keep their own installation); AppImages land in shared
locations - /opt/appimages, /usr/local/share/applications,
/usr/local/share/icons/hicolor - through one pkexec helper, and AppImages a
user installed earlier in their home still uninstall.

The tests read the C sources: the machine this runs on has no glib, no GTK
and no meson, so the sources are the thing under test.
"""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).parents[1]
ENTRY_SOURCE = (ROOT / "src/bz-flatpak-entry.c").read_text(encoding="utf-8")
INSTANCE_SOURCE = (ROOT / "src/bz-flatpak-instance.c").read_text(encoding="utf-8")
APPIMAGE_SOURCE = (ROOT / "src/bz-appimage-source.c").read_text(encoding="utf-8")
APPIMAGE_HEADER = (ROOT / "src/bz-appimage-source.h").read_text(encoding="utf-8")
HELPER_SOURCE = (ROOT / "src/bz-appimage-helper.c").read_text(encoding="utf-8")
SRC_MESON = (ROOT / "src/meson.build").read_text(encoding="utf-8")
ROOT_MESON = (ROOT / "meson.build").read_text(encoding="utf-8")


def function_body(source: str, name: str) -> str:
    """The definition of a GNU-style function, not a declaration or a call."""
    pattern = re.compile(r"(?m)^" + re.escape(name) + r" \(")
    for match in pattern.finditer(source):
        brace = source.find("\n{\n", match.start())
        semicolon = source.find(";", match.start())
        if brace == -1:
            continue
        if semicolon != -1 and semicolon < brace:
            continue
        return source[match.start() : source.index("\n}\n", brace)]

    raise AssertionError(f"no definition of {name} in this file")


def string_literals(source: str) -> list[str]:
    return re.findall(r'"(?:[^"\\]|\\)*"', source)


class FlatpakSystemDefaultTests(unittest.TestCase):
    def test_a_new_install_defaults_to_the_system_installation(self):
        body = function_body(ENTRY_SOURCE, "bz_flatpak_entry_new_for_ref")
        self.assertIn("FLATPAK_IS_INSTALLED_REF (ref) ? user : FALSE", body,
                      "a remote ref (a new install) must default to the system installation")

    def test_installed_apps_keep_their_own_installation(self):
        body = function_body(ENTRY_SOURCE, "bz_flatpak_entry_new_for_ref")
        self.assertIn("? user : FALSE", body,
                      "an installed ref keeps the installation it came from")
        self.assertIn("bz_flatpak_entry_is_user (BZ_FLATPAK_ENTRY (entry))",
                      INSTANCE_SOURCE,
                      "updates and removals still follow the entry's installation")

    def test_flathub_is_ensured_in_the_system_installation_first(self):
        body = function_body(INSTANCE_SOURCE, "ensure_flathub_fiber")
        else_branch = body.split("#else", 1)[1]
        self.assertIn("self->system", else_branch.split("self->user", 1)[0],
                      "the non-sandboxed branch must look for flathub in the system installation first")


class AppImageSharedPathTests(unittest.TestCase):
    def test_the_appimage_installs_into_the_shared_location(self):
        directory = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_applications_dir")
        self.assertIn("appimages_dir", directory)
        self.assertIn("/opt/appimages", APPIMAGE_SOURCE)
        install = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_install_path")
        self.assertIn("bz_appimage_dup_applications_dir", install)

    def test_the_launcher_and_icon_are_system_wide(self):
        desktop = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_desktop_path")
        self.assertIn("applications_dir", desktop)
        self.assertIn("-AppImage.desktop", desktop)
        self.assertIn("/usr/local/share/applications", APPIMAGE_SOURCE)
        icon = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_icon_path")
        self.assertIn("icon_dir", icon)
        self.assertIn("/usr/local/share/icons/hicolor", APPIMAGE_SOURCE)

    def test_the_desktop_entry_points_at_the_shared_appimage(self):
        contents = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_desktop_contents")
        self.assertIn("bz_appimage_dup_applications_dir", contents)
        self.assertIn("Exec=%s", contents)
        self.assertIn("(AppImage)", contents)


class PrivilegedStepTests(unittest.TestCase):
    def test_the_privileged_step_is_pkexec_of_one_helper_with_fixed_arguments(self):
        self.assertIn("pkexec", APPIMAGE_SOURCE)
        self.assertIn("BAZAAR_APPIMAGE_HELPER_PATH", APPIMAGE_SOURCE)
        self.assertIn('"install-appimage"', APPIMAGE_SOURCE)
        self.assertIn('"uninstall-appimage"', APPIMAGE_SOURCE)

    def test_no_shell_is_built_from_strings(self):
        body = function_body(APPIMAGE_SOURCE, "run_privileged_helper")
        self.assertIn("g_spawn_sync", body)
        for literal in string_literals(body):
            self.assertNotIn("sh -c", literal)
            self.assertNotRegex(literal, r"`")

    def test_the_helper_exists_and_is_installed(self):
        self.assertIn("bz-appimage-helper.c", SRC_MESON)
        self.assertIn("BAZAAR_APPIMAGE_HELPER_PATH", ROOT_MESON)
        self.assertIn("libexecdir", SRC_MESON)

    def test_the_helper_rejects_paths_outside_the_allowed_directories(self):
        self.assertIn("/opt/appimages", HELPER_SOURCE)
        self.assertIn("/usr/local/share/applications", HELPER_SOURCE)
        self.assertIn("/usr/local/share/icons/hicolor", HELPER_SOURCE)
        install = function_body(HELPER_SOURCE, "helper_install_appimage")
        self.assertIn("path_is_under (dest_appimage, appimage_dir)", install)
        self.assertIn("path_is_under (dest_desktop, applications_dir)", install)
        self.assertIn("path_is_under (dest_icon, icon_dir)", install)

    def test_the_helper_takes_fixed_arguments_and_no_shell(self):
        main = function_body(HELPER_SOURCE, "main")
        self.assertIn('"install-appimage"', main)
        self.assertIn('"uninstall-appimage"', main)
        self.assertNotIn("system (", main)
        self.assertNotIn("popen", main)


class LegacyHomeInstallTests(unittest.TestCase):
    def test_uninstall_still_removes_what_a_user_installed_in_their_home(self):
        paths = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_uninstall_paths")
        self.assertIn("dup_legacy_applications_dir", paths)
        self.assertIn("dup_legacy_desktop_path", paths)
        self.assertIn("dup_legacy_icon_path", paths)
        self.assertIn("bz_appimage_dup_desktop_path", paths)
        self.assertIn("bz_appimage_dup_icon_path", paths)

    def test_shared_files_are_removed_through_the_helper(self):
        body = function_body(APPIMAGE_SOURCE, "uninstall_appimage_fiber")
        self.assertIn("run_privileged_helper", body)
        self.assertIn("g_remove (path)", body)

    def test_installed_apps_are_listed_from_both_locations(self):
        body = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_installed_app_ids")
        self.assertIn("applications_dir", body)
        self.assertIn("dup_legacy_desktops_dir", body)

    def test_the_installed_version_is_read_from_the_shared_entry_with_a_home_fallback(self):
        body = function_body(APPIMAGE_SOURCE, "bz_appimage_dup_installed_version")
        self.assertIn("bz_appimage_dup_desktop_path", body)
        self.assertIn("dup_legacy_desktop_path", body)


if __name__ == "__main__":
    unittest.main()