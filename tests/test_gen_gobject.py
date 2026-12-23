#!/usr/bin/env python3
"""crhy/spacedbazaar: guard src/gen_gobject.sh, the spec-driven GObject boilerplate generator.

The script was invoked from src/meson.build with zero test coverage. It is pure
POSIX sh with no external deps, so these tests run it for real with subprocess
into a tempfile and assert on the emitted file, plus its die() error contract.
"""

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).parents[1]
GENGOBJECT = ROOT / "src" / "gen_gobject.sh"

SPEC = """\
prefix=my
name=thing
parent-prefix=gtk
parent-name=widget
author=Tester
include=<gtk/gtk.h>
enum=my fruit_type apple orange pear
ensure=GTK_TYPE_WIDGET
property=my_widget GtkWidget GTK_TYPE_WIDGET object
property=my_string char G_TYPE_STRING string
property=my_count int G_TYPE_INT int
"""


def run_generator(args: list[str], shell: str = "/bin/sh") -> subprocess.CompletedProcess:
    return subprocess.run(
        [shell, str(GENGOBJECT)] + args,
        capture_output=True,
        text=True,
    )


def generate(
    output_type: str, output_name: str, spec: str = SPEC, shell: str = "/bin/sh"
) -> tuple[str, str, list[str]]:
    """Generate into a temp dir and return (emitted text, output path, files written)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        spec_file = Path(tmpdir) / "spec.txt"
        spec_file.write_text(spec, encoding="utf-8")
        out_file = Path(tmpdir) / output_name
        result = run_generator([output_type, str(spec_file), str(out_file)], shell=shell)
        assert result.returncode == 0, (result.stdout, result.stderr)
        written = sorted(p.name for p in Path(tmpdir).iterdir() if p.name != "spec.txt")
        return out_file.read_text(encoding="utf-8"), str(out_file), written


class GenGobjectHeaderTests(unittest.TestCase):
    def setUp(self):
        self.text, out_file, self.written = generate("--header", "my-thing.h")

    def test_include_guard_and_includes(self):
        self.assertIn("#pragma once", self.text)
        self.assertIn("#include <glib-object.h>", self.text)
        self.assertIn("#include <gtk/gtk.h>", self.text)

    def test_declares_the_final_type(self):
        # The script emits the type macro and G_DECLARE_FINAL_TYPE, which is
        # what declares my_thing_get_type (void); no separate prototype is emitted.
        self.assertIn("#define MY_TYPE_THING (my_thing_get_type ())", self.text)
        self.assertIn(
            "G_DECLARE_FINAL_TYPE (MyThing, my_thing, MY, THING, GtkWidget)", self.text
        )
        self.assertIn("G_BEGIN_DECLS", self.text)
        self.assertIn("G_END_DECLS", self.text)

    def test_declares_property_getter_and_setter_prototypes(self):
        self.assertIn("GtkWidget *\nmy_thing_get_my_widget (MyThing *self);", self.text)
        self.assertIn("const char *\nmy_thing_get_my_string (MyThing *self);", self.text)
        self.assertIn("int\nmy_thing_get_my_count (MyThing *self);", self.text)
        self.assertIn(
            "void\nmy_thing_set_my_widget (MyThing *self,\n    GtkWidget *my_widget);",
            self.text,
        )
        self.assertIn(
            "void\nmy_thing_set_my_string (MyThing *self,\n    const char *my_string);",
            self.text,
        )
        self.assertIn(
            "void\nmy_thing_set_my_count (MyThing *self,\n    int my_count);", self.text
        )
        # The take() variant for string properties plus its printf macro.
        self.assertIn(
            "void\nmy_thing_set_my_string_take (MyThing *self,\n    char *my_string);",
            self.text,
        )
        self.assertIn(
            "#define my_thing_set_my_string_take_printf(self, ...) "
            "my_thing_set_my_string_take (self, g_strdup_printf (__VA_ARGS__))",
            self.text,
        )

    def test_enum_entry_declares_the_enum(self):
        self.assertIn("typedef enum", self.text)
        self.assertIn("MY_FRUIT_TYPE_APPLE,", self.text)
        self.assertIn("MY_FRUIT_TYPE_ORANGE,", self.text)
        self.assertIn("} MyFruitType;", self.text)
        self.assertIn("GType my_fruit_type_get_type (void);", self.text)
        self.assertIn("#define MY_TYPE_FRUIT_TYPE (my_fruit_type_get_type ())", self.text)

    def test_script_runs_under_bash_too(self):
        # The temp paths appear in the file's header comment, so compare markers.
        bash_text, _, _ = generate("--header", "my-thing.h", shell="bash")
        for marker in (
            "#pragma once",
            "#define MY_TYPE_THING (my_thing_get_type ())",
            "G_DECLARE_FINAL_TYPE (MyThing, my_thing, MY, THING, GtkWidget)",
            "my_thing_get_my_widget (MyThing *self);",
            "G_END_DECLS",
        ):
            self.assertIn(marker, bash_text)

    def test_no_c_function_bodies_leak_into_the_header(self):
        for leak in (
            "G_DEFINE_FINAL_TYPE",
            "g_return_val_if_fail",
            "g_return_if_fail",
            "g_object_notify_by_pspec",
            "my_thing_class_init",
        ):
            self.assertNotIn(leak, self.text)
        # The --header branch names a derived .c file but must not write it.
        self.assertEqual(["my-thing.h"], self.written)


class GenGobjectCodeTests(unittest.TestCase):
    def setUp(self):
        self.text, self.out_file, self.written = generate("--code", "my-thing.c")

    def test_defines_the_final_type(self):
        self.assertIn("G_DEFINE_FINAL_TYPE (MyThing, my_thing, GTK_TYPE_WIDGET);", self.text)
        self.assertIn("my_thing_class_init", self.text)
        self.assertIn("static void\nmy_thing_init (MyThing *self)", self.text)
        self.assertNotIn("#pragma once", self.text)

    def test_dispose_chain_to_parent_class(self):
        self.assertIn(
            "G_OBJECT_CLASS (my_thing_parent_class)->dispose (object);", self.text
        )
        self.assertIn("g_clear_pointer (&self->my_string, g_free);", self.text)

    def test_each_declared_property_is_installed(self):
        self.assertIn("props[PROP_MY_WIDGET] =", self.text)
        self.assertIn("g_param_spec_object (", self.text)
        self.assertIn('          "my-widget",', self.text)
        self.assertIn("props[PROP_MY_STRING] =", self.text)
        self.assertIn("g_param_spec_string (", self.text)
        self.assertIn("props[PROP_MY_COUNT] =", self.text)
        self.assertIn("g_param_spec_int (", self.text)
        self.assertIn("G_PARAM_EXPLICIT_NOTIFY);", self.text)
        self.assertIn("g_object_class_install_properties (object_class, LAST_PROP, props);", self.text)

    def test_enum_entry_emits_the_enum_definition(self):
        self.assertIn("G_DEFINE_ENUM_TYPE (", self.text)
        self.assertIn('G_DEFINE_ENUM_VALUE (MY_FRUIT_TYPE_ORANGE, "orange")', self.text)
        self.assertIn('G_DEFINE_ENUM_VALUE (MY_FRUIT_TYPE_PEAR, "pear")', self.text)

    def test_ensure_entry_is_carried_into_type_checks(self):
        self.assertIn("g_type_ensure (GTK_TYPE_WIDGET);", self.text)

    def test_getter_and_setter_method_bodies_are_defined(self):
        self.assertIn("my_thing_get_my_widget (MyThing *self)", self.text)
        self.assertIn("g_return_val_if_fail (MY_IS_THING (self), NULL);", self.text)
        self.assertIn("my_thing_set_my_string (MyThing *self,", self.text)
        self.assertIn("self->my_string = g_strdup (my_string);", self.text)
        self.assertIn("g_object_notify_by_pspec (G_OBJECT (self), props[PROP_MY_WIDGET]);", self.text)


class GenGobjectErrorTests(unittest.TestCase):
    def assert_died(self, args: list[str], message: str):
        result = run_generator(args)
        self.assertEqual(1, result.returncode)
        self.assertIn("Usage:", result.stderr)
        self.assertIn(message, result.stderr)
        self.assertIn(", aborting!", result.stderr)

    def test_wrong_number_of_args(self):
        self.assert_died(["--header"], "wrong number of args")
        self.assert_died([], "wrong number of args")

    def test_empty_spec_or_output_arg(self):
        self.assert_died(["--header", "", ""], "one or more args are empty")

    def test_arg_one_must_be_header_or_code(self):
        # die() echoes "$@", so the single quotes in the message are dropped.
        self.assert_died(["--bogus", "spec.txt", "out.h"], "arg 1 must be --header or --code")

    def test_unknown_flag_behaves_like_arg_one_check(self):
        self.assert_died(["--frobnicate", "spec.txt", "out.h"], "arg 1 must be --header or --code")

    def test_missing_spec_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = str(Path(tmpdir) / "nope.txt")
            self.assert_died(["--header", missing, str(Path(tmpdir) / "out.h")], "isn't a file")

    def test_unknown_key_in_the_spec_aborts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            spec_file = Path(tmpdir) / "spec.txt"
            spec_file.write_text(SPEC + "frobnicate=nope\n", encoding="utf-8")
            self.assert_died(
                ["--header", str(spec_file), str(Path(tmpdir) / "out.h")],
                "unknown key 'frobnicate'",
            )

    def test_missing_required_params_abort(self):
        spec = SPEC.replace("name=thing\n", "")
        with tempfile.TemporaryDirectory() as tmpdir:
            spec_file = Path(tmpdir) / "spec.txt"
            spec_file.write_text(spec, encoding="utf-8")
            self.assert_died(
                ["--header", str(spec_file), str(Path(tmpdir) / "out.h")],
                "one or more params in",
            )


if __name__ == "__main__":
    unittest.main()
