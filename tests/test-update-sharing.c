/* SPDX-License-Identifier: GPL-3.0-or-later */
#include <sys/stat.h>
#include <unistd.h>
#include "bz-update-sharing.h"

static GtkWidget *
find_widget (GtkWidget *parent, GType type)
{
  if (G_TYPE_CHECK_INSTANCE_TYPE (parent, type))
    return parent;
  for (GtkWidget *child = gtk_widget_get_first_child (parent);
       child; child = gtk_widget_get_next_sibling (child))
    {
      GtkWidget *match = find_widget (child, type);
      if (match)
        return match;
    }
  return NULL;
}

static void
wait_ready (GtkWidget *group)
{
  gint64 deadline = g_get_monotonic_time () + 5 * G_TIME_SPAN_SECOND;

  while (!gtk_widget_get_sensitive (group))
    {
      g_assert_true (g_get_monotonic_time () < deadline);
      g_main_context_iteration (NULL, FALSE);
      g_usleep (1000);
    }
}

int
main (void)
{
  g_autofree char *dir = g_dir_make_tmp ("sharing-XXXXXX", NULL);
  g_autofree char *mock = g_build_filename (dir, "flatpak-spawn", NULL);
  g_autoptr (GtkWidget) group = NULL;
  GtkWidget *apply;
  AdwSwitchRow *toggle;
  AdwSpinRow *rate;

  g_assert_true (g_file_set_contents (mock,
    "#!/bin/sh\n"
    "case \"$*\" in\n"
    "'--host /usr/bin/python3 -I /usr/lib/spaced-linux/spaced_peers.py get') echo 2 ;;\n"
    "'--host pkexec /usr/lib/spaced-linux/spaced-peer-limit 0'|"
    "'--host pkexec /usr/lib/spaced-linux/spaced-peer-limit 8') exit 0 ;;\n"
    "*) exit 1 ;; esac\n", -1, NULL));
  g_assert_cmpint (chmod (mock, 0700), ==, 0);
  g_setenv ("PATH", dir, TRUE);
  adw_init ();
  group = g_object_ref_sink (adw_preferences_group_new ());
  gtk_widget_set_visible (group, FALSE);
  bz_update_sharing_setup (ADW_PREFERENCES_GROUP (group));
  wait_ready (group);
  g_assert_true (gtk_widget_get_visible (group));
  apply = adw_preferences_group_get_header_suffix (ADW_PREFERENCES_GROUP (group));
  toggle = ADW_SWITCH_ROW (find_widget (group, ADW_TYPE_SWITCH_ROW));
  rate = ADW_SPIN_ROW (find_widget (group, ADW_TYPE_SPIN_ROW));
  g_assert_true (adw_switch_row_get_active (toggle));
  g_assert_cmpfloat (adw_spin_row_get_value (rate), ==, 2);
  g_assert_false (gtk_widget_get_sensitive (apply));

  adw_switch_row_set_active (toggle, FALSE);
  g_assert_false (gtk_widget_get_sensitive (GTK_WIDGET (rate)));
  g_assert_true (gtk_widget_get_sensitive (apply));
  g_signal_emit_by_name (apply, "clicked");
  wait_ready (group);
  g_assert_false (gtk_widget_get_sensitive (apply));

  adw_switch_row_set_active (toggle, TRUE);
  for (int i = 8; i <= 9; i++)
    {
      adw_spin_row_set_value (rate, i);
      g_signal_emit_by_name (apply, "clicked");
      wait_ready (group);
      /* The mock refuses 9, so retry must remain available. */
      g_assert_cmpint (gtk_widget_get_sensitive (apply), ==, i == 9);
    }
  unlink (mock);
  rmdir (dir);
  return 0;
}
