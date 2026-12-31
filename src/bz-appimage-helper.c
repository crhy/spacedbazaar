/* bz-appimage-helper.c
 *
 * Copyright 2026 rhY Thornton
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 *
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#define G_LOG_DOMAIN  "BAZAAR::APPIMAGE-HELPER"

#include "config.h"

#include <glib.h>
#include <gio/gio.h>
#include <glib/gstdio.h>

/*
 * The one privileged step Bazaar uses for shared AppImages (crhy/spaced#670):
 * pkexec runs this helper as root with fixed arguments. Every destination is
 * checked to stay inside the shared directories, and nothing is ever run
 * through a shell.
 */

static const char *const appimage_dir = "/opt/appimages";
static const char *const applications_dir = "/usr/local/share/applications";
static const char *const icon_dir = "/usr/local/share/icons/hicolor";

static gboolean
path_is_under (const char *path,
               const char *root)
{
  if (path == NULL || root == NULL || path[0] != '/')
    return FALSE;

  if (!g_str_has_prefix (path, root))
    return FALSE;

  {
    char next = path[strlen (root)];
    return next == '\0' || next == '/';
  }
}

static gboolean
name_is_safe (const char *name)
{
  gsize length = 0;

  if (name == NULL || name[0] == '\0' || name[0] == '.')
    return FALSE;

  if (strchr (name, '/') != NULL || strchr (name, '\\') != NULL)
    return FALSE;

  length = strlen (name);
  for (gsize i = 0; i < length; i++)
    {
      if (g_ascii_iscntrl (name[i]))
        return FALSE;
    }

  return TRUE;
}

static gboolean
ensure_parent_dir (const char *path)
{
  g_autofree char *parent = NULL;

  if (path == NULL)
    return FALSE;

  parent = g_path_get_dirname (path);
  return g_mkdir_with_parents (parent, 0755) == 0;
}

static gboolean
copy_file (const char *source,
            const char *dest,
            GError    **error)
{
  g_autoptr (GFile) src = NULL;
  g_autoptr (GFile) dst = NULL;

  src = g_file_new_for_path (source);
  dst = g_file_new_for_path (dest);

  return g_file_copy (src, dst, G_FILE_COPY_OVERWRITE, NULL, NULL, NULL, error);
}

static gboolean
helper_install_appimage (const char *staged_appimage,
                         const char *dest_appimage,
                         const char *staged_icon,
                         const char *dest_icon,
                         const char *dest_desktop,
                         const char *desktop_contents,
                         GError    **error)
{
  g_autofree char *asset_name = NULL;

  asset_name = g_path_get_basename (dest_appimage);

  if (!name_is_safe (asset_name))
    {
      g_set_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT,
                   "refusing the asset name %s", asset_name);
      return FALSE;
    }

  if (!path_is_under (dest_appimage, appimage_dir) ||
      !path_is_under (dest_desktop, applications_dir) ||
      !path_is_under (dest_icon, icon_dir))
    {
      g_set_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT,
                   "refusing a destination outside the shared directories");
      return FALSE;
    }

  if (!g_file_test (staged_appimage, G_FILE_TEST_IS_REGULAR))
    {
      g_set_error (error, G_IO_ERROR, G_IO_ERROR_NOT_FOUND,
                   "the staged AppImage %s is not there", staged_appimage);
      return FALSE;
    }

  if (!ensure_parent_dir (dest_appimage) ||
      !copy_file (staged_appimage, dest_appimage, error))
    return FALSE;

  if (g_chmod (dest_appimage, 0755) != 0)
    g_warning ("could not make %s executable", dest_appimage);

  if (!ensure_parent_dir (dest_desktop) ||
      !g_file_set_contents (dest_desktop, desktop_contents, -1, error))
    return FALSE;

  if (g_strcmp0 (staged_icon, "-") != 0)
    {
      g_autoptr (GError) icon_error = NULL;

      if (!g_file_test (staged_icon, G_FILE_TEST_IS_REGULAR))
        {
          g_warning ("the staged icon %s is not there", staged_icon);
        }
      else if (!ensure_parent_dir (dest_icon) ||
               !copy_file (staged_icon, dest_icon, &icon_error))
        {
          g_warning ("could not install the icon %s: %s",
                     dest_icon,
                     icon_error != NULL ? icon_error->message : "(unknown)");
        }
    }

  return TRUE;
}

static gboolean
helper_uninstall_appimage (const char *app_id,
                           GError    **error)
{
  g_autofree char *desktop_path = NULL;
  g_autofree char *icon_name = NULL;
  g_autofree char *icon_path = NULL;
  GDir *dir_handle = NULL;
  const gchar *entry_name = NULL;
  gboolean removed_any = FALSE;

  if (!name_is_safe (app_id))
    {
      g_set_error (error, G_IO_ERROR, G_IO_ERROR_INVALID_ARGUMENT,
                   "refusing the app id %s", app_id);
      return FALSE;
    }

  /* every shared AppImage whose name starts with this app id */
  dir_handle = g_dir_open (appimage_dir, 0, NULL);
  if (dir_handle != NULL)
    {
      while ((entry_name = g_dir_read_name (dir_handle)) != NULL)
        {
          g_autofree char *path = NULL;

          if (!g_str_has_suffix (entry_name, ".AppImage"))
            continue;
          if (!g_str_has_prefix (entry_name, app_id))
            continue;

          path = g_build_filename (appimage_dir, entry_name, NULL);
          if (g_remove (path) == 0)
            removed_any = TRUE;
        }

      g_dir_close (dir_handle);
    }

  desktop_path = g_build_filename (applications_dir, app_id,
                                   "-AppImage.desktop", NULL);
  if (g_file_test (desktop_path, G_FILE_TEST_EXISTS) &&
      g_remove (desktop_path) == 0)
    removed_any = TRUE;

  icon_name = g_strdup_printf ("%s.png", app_id);
  icon_path = g_build_filename (icon_dir, "256x256", "apps", icon_name, NULL);
  if (g_file_test (icon_path, G_FILE_TEST_EXISTS) &&
      g_remove (icon_path) == 0)
    removed_any = TRUE;

  return removed_any;
}

int
main (int argc, char **argv)
{
  g_autoptr (GError) error = NULL;
  gboolean ok = FALSE;

  if (argc == 8 && g_strcmp0 (argv[1], "install-appimage") == 0)
    ok = helper_install_appimage (argv[2], argv[3], argv[4], argv[5],
                                  argv[6], argv[7], &error);
  else if (argc == 3 && g_strcmp0 (argv[1], "uninstall-appimage") == 0)
    ok = helper_uninstall_appimage (argv[2], &error);
  else
    {
      g_printerr ("usage: bazaar-appimage-helper install-appimage "
                  "STAGED_APPIMAGE DEST_APPIMAGE STAGED_ICON DEST_ICON "
                  "DEST_DESKTOP DESKTOP_CONTENTS\n"
                  "       bazaar-appimage-helper uninstall-appimage APP_ID\n");
      return 2;
    }

  if (!ok)
    {
      g_printerr ("%s\n",
                  error != NULL ? error->message : "the helper operation failed");
      return 1;
    }

  return 0;
}
