/* bz-apt-alternatives.c
 *
 * Copyright 2026 Adam Masciola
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

#include "config.h"

#include <glib/gi18n.h>

#include "bz-apt-alternatives.h"

/*
 * Apps where the apt build is not merely an alternative but genuinely the
 * better install on Spaced Linux: the app has to reach files, devices or
 * configuration outside the Flatpak sandbox, or the Flatpak re-bundles
 * system libraries and drivers the apt build would share.
 *
 * Everything here is deliberately narrow. An app that merely happens to
 * also exist in apt does not belong in this table; the reason has to be
 * true for that specific app.
 */
static const BzAptAlternative apt_alternatives[] = {
  { "org.bleachbit.BleachBit", "bleachbit",
    N_ ("Cleaning files outside the sandbox is the whole point of this app, and the Flatpak build cannot reach them") },
  { "org.gimp.GIMP", "gimp",
    N_ ("Scripts and extensions you install land in system GIMP folders that the Flatpak build never reads") },
  { "org.inkscape.Inkscape", "inkscape",
    N_ ("Uses the system's fonts, colour profiles and extension scripts that the Flatpak build re-bundles without") },
  { "org.audacityteam.Audacity", "audacity",
    N_ ("Talks to the host's audio devices and needs the system's ALSA and LADSPA plugins to work as expected") },
  { "org.ardour.Ardour", "ardour",
    N_ ("Records through the host's audio interfaces, so it wants the system's drivers rather than a re-bundled set") },
  { "org.videolan.VLC", "vlc",
    N_ ("Plays files and devices outside the sandbox and re-bundles the codecs the system already provides") },
};

static BzAptCandidateState
bz_apt_policy_parse (const char          *output,
                     char               **candidate_version,
                     char               **installed_version,
                     char               **source);

gboolean
bz_apt_alternative_lookup (const char *app_id,
                           char      **package,
                           char     **reason)
{
  if (app_id == NULL)
    return FALSE;

  for (gsize i = 0; i < G_N_ELEMENTS (apt_alternatives); i++)
    {
      if (g_strcmp0 (apt_alternatives[i].app_id, app_id) != 0)
        continue;

      if (package != NULL)
        *package = g_strdup (apt_alternatives[i].package);
      if (reason != NULL)
        *reason = g_strdup (_ (apt_alternatives[i].reason));

      return TRUE;
    }

  return FALSE;
}

/*
 * Ask this machine's apt what it can install, read-only. apt-cache policy
 * needs no privilege; the host is reached the way the rest of Bazaar reaches
 * it, through flatpak-spawn --host. A machine without apt, or one whose lists
 * are too stale to name a candidate, gets NONE or UNKNOWN instead of a guess.
 */
gboolean
bz_apt_candidate_check (const char          *package,
                        BzAptCandidateState *state,
                        char               **candidate_version,
                        char               **installed_version,
                        char               **source)
{
  g_autofree char    *cmdline     = NULL;
  g_autofree char    *stdout_text = NULL;
  g_autofree char    *stderr_text = NULL;
  gint                exit_status = 0;
  GError             *local_error = NULL;
  BzAptCandidateState result;

  if (package == NULL)
    return FALSE;

  cmdline = g_strdup_printf ("flatpak-spawn --host apt-cache policy %s", package);

  if (!g_spawn_command_line_sync (cmdline, &stdout_text, &stderr_text,
                                  &exit_status, &local_error))
    return FALSE;

  if (exit_status != 0 || stdout_text == NULL || *stdout_text == '\0')
    return FALSE;

  result = bz_apt_policy_parse (stdout_text, candidate_version,
                                installed_version, source);

  if (state != NULL)
    *state = result;

  return result != BZ_APT_CANDIDATE_UNKNOWN;
}

/*
 * Read the `apt-cache policy` answer: the Installed and Candidate lines and
 * the first origin line of the version table ("NNN uri suite/component arch
 * Packages"). "(none)" means apt has nothing for that slot; no Candidate line
 * at all means apt did not really answer.
 */
static BzAptCandidateState
bz_apt_policy_parse (const char          *output,
                     char               **candidate_version,
                     char               **installed_version,
                     char               **source)
{
  BzAptCandidateState result          = BZ_APT_CANDIDATE_UNKNOWN;
  gboolean            saw_candidate   = FALSE;
  g_auto (GStrv)      lines           = NULL;

  lines = g_strsplit (output, "\n", -1);

  for (gsize i = 0; lines[i] != NULL; i++)
    {
      const char *line = lines[i];

      if (g_str_has_prefix (line, "  Installed: "))
        {
          g_autofree char *version = g_strdup (line + strlen ("  Installed: "));

          g_strstrip (version);
          if (installed_version != NULL)
            *installed_version = g_strcmp0 (version, "(none)") == 0
                                   ? NULL
                                   : g_steal_pointer (&version);
        }
      else if (g_str_has_prefix (line, "  Candidate: "))
        {
          g_autofree char *version = g_strdup (line + strlen ("  Candidate: "));

          g_strstrip (version);
          saw_candidate = TRUE;
          if (g_strcmp0 (version, "(none)") == 0)
            result = BZ_APT_CANDIDATE_NONE;
          else
            {
              result = BZ_APT_CANDIDATE_READY;
              if (candidate_version != NULL)
                *candidate_version = g_steal_pointer (&version);
            }
        }
      else if (source == NULL && g_str_has_suffix (line, " Packages"))
        {
          const char     *start  = NULL;
          g_autofree char *origin = NULL;

          start = line;
          while (*start == ' ' || *start == '\t')
            start++;
          while (g_ascii_isdigit (*start))
            start++;
          while (*start == ' ')
            start++;

          origin = g_strndup (start,
                              strlen (line) - (start - line) - strlen (" Packages"));
          g_strstrip (origin);
          if (*origin != '\0' && source != NULL)
            *source = g_steal_pointer (&origin);
        }
    }

  if (!saw_candidate)
    return BZ_APT_CANDIDATE_UNKNOWN;

  return result;
}
