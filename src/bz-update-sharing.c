/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "config.h"
#include "bz-update-sharing.h"
#include <glib/gi18n.h>

typedef struct
{
  AdwSwitchRow *enabled;
  AdwSpinRow   *rate;
  GtkButton    *apply;
  int           saved;
} Sharing;

static int
selected_limit (Sharing *sharing)
{
  return adw_switch_row_get_active (sharing->enabled)
             ? (int) adw_spin_row_get_value (sharing->rate)
             : 0;
}

static void
changed_cb (GObject    *object,
            GParamSpec *pspec,
            Sharing    *sharing)
{
  gtk_widget_set_sensitive (GTK_WIDGET (sharing->apply),
                            selected_limit (sharing) != sharing->saved);
}

static void
sharing_done (GObject      *source,
              GAsyncResult *result,
              gpointer      data)
{
  g_autoptr (AdwPreferencesGroup) group = data;
  g_autofree char *output = NULL;
  GSubprocess *process = G_SUBPROCESS (source);
  Sharing *sharing = g_object_get_data (G_OBJECT (group), "sharing");
  gboolean ok;
  guint64 limit;

  ok = g_subprocess_communicate_utf8_finish (process, result, &output, NULL, NULL) &&
       g_subprocess_get_successful (process);
  if (sharing->saved < 0)
    {
      /* Other distributions may have no Spaced host helper. */
      if (!ok || !output ||
          !g_ascii_string_to_unsigned (g_strstrip (output), 10, 0, 1000, &limit, NULL))
        return;

      sharing->saved = limit;
      adw_switch_row_set_active (sharing->enabled, limit != 0);
      adw_spin_row_set_value (sharing->rate, limit ? limit : 2);
      gtk_widget_set_visible (GTK_WIDGET (group), TRUE);
    }
  else if (ok)
    sharing->saved = selected_limit (sharing);

  gtk_button_set_label (sharing->apply, ok ? _("Apply") : _("Save failed — retry"));
  gtk_widget_set_sensitive (GTK_WIDGET (group), TRUE);
  changed_cb (NULL, NULL, sharing);
}

static void
run_helper (AdwPreferencesGroup *group)
{
  Sharing *sharing = g_object_get_data (G_OBJECT (group), "sharing");
  g_autofree char *limit = g_strdup_printf ("%d", selected_limit (sharing));
  g_autoptr (GSubprocess) process = NULL;
  const char *read_args[] = {
#ifdef SANDBOXED_LIBFLATPAK
    "flatpak-spawn", "--host",
#endif
    "/usr/bin/python3", "-I", "/usr/lib/spaced-linux/spaced_peers.py", "get", NULL
  };
  const char *write_args[] = {
#ifdef SANDBOXED_LIBFLATPAK
    "flatpak-spawn", "--host",
#endif
    "pkexec", "/usr/lib/spaced-linux/spaced-peer-limit", limit, NULL
  };

  process = g_subprocess_newv (sharing->saved < 0 ? read_args : write_args,
                               G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_SILENCE,
                               NULL);
  if (!process)
    {
      gtk_button_set_label (sharing->apply, _("Save failed — retry"));
      return;
    }

  gtk_widget_set_sensitive (GTK_WIDGET (group), FALSE);
  g_subprocess_communicate_utf8_async (process, NULL, NULL, sharing_done, g_object_ref (group));
}

void
bz_update_sharing_setup (AdwPreferencesGroup *group)
{
  Sharing *sharing = g_new0 (Sharing, 1);

  g_object_set_data_full (G_OBJECT (group), "sharing", sharing, g_free);
  sharing->saved = -1;
  sharing->enabled = ADW_SWITCH_ROW (adw_switch_row_new ());
  sharing->rate = ADW_SPIN_ROW (adw_spin_row_new_with_range (1, 1000, 1));
  sharing->apply = GTK_BUTTON (gtk_button_new_with_label (_("Apply")));

  adw_preferences_group_set_title (group, _("BitTorrent sharing"));
  adw_preferences_group_set_description (group, _(
      "Shared with Spaced Update. Only signed Spaced system packages use BitTorrent. "
      "Peers can see your IP address and package identifiers. Sharing continues in the "
      "background, even on metered connections. The default is 2 MB/s per computer."));
  adw_preferences_group_set_header_suffix (group, GTK_WIDGET (sharing->apply));
  adw_preferences_row_set_title (ADW_PREFERENCES_ROW (sharing->enabled), _("Share Spaced system updates"));
  adw_action_row_set_subtitle (ADW_ACTION_ROW (sharing->enabled), _("Turning this off stops peer downloads and uploads."));
  adw_preferences_row_set_title (ADW_PREFERENCES_ROW (sharing->rate), _("Total upload limit (MB/s)"));
  adw_preferences_group_add (group, GTK_WIDGET (sharing->enabled));
  adw_preferences_group_add (group, GTK_WIDGET (sharing->rate));
  g_object_bind_property (sharing->enabled, "active", sharing->rate, "sensitive", G_BINDING_SYNC_CREATE);
  g_signal_connect (sharing->enabled, "notify::active", G_CALLBACK (changed_cb), sharing);
  g_signal_connect (sharing->rate, "notify::value", G_CALLBACK (changed_cb), sharing);
  g_signal_connect_swapped (sharing->apply, "clicked", G_CALLBACK (run_helper), group);
  run_helper (group);
}
