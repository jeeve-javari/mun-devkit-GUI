# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The Godot 3 adapter (engines/godot3/addons/mun) and the Godot 3 probe,
run by the stock engine build named in engines/godot3/engine.pin, in the
session simulator inside the SDK environment, drawing off screen with
Mesa's software renderer.

What this establishes: the stock build starts with the profile's
libraries, the adapter's GDScript reads the session's facts and the
restored save, the probe draws, and a console's stop ends the engine with
exit code 0. It runs the project from its folder, not a packed game, and
the stock build cannot save: the MUN build of the engine does both
(tests/test_godot3_build.py). Nothing here covers a card, a sound device
or a controller.

Two files of the same build are used. The release file does not check
scripts: an error in one passes unseen and the script goes on with whatever
is there. The debug file reports the error, so the adapter's own logic is
run with it; a test that names no build uses it.

Skipped, with the reason, without the environment or the engine
(`engines/godot3/fetch.sh`)."""

import json
import shutil
import subprocess  # nosec B404: runs git as a developer would
import unittest

from godot3 import LOCAL, OFF_SCREEN, PIN, PIN_FILE, PROJECT, Sessions, environment
from support import HAS_MENU, LANGUAGE_KEPT, ROOT, language_probe, language_wanted, needs, refused_for_its_menu

GIT = shutil.which("git")
ENGINES = {kind: LOCAL / f"frt_{PIN['frt']}_arm64_{kind}" for kind in ("release", "debug")}
RUN = """#!/bin/sh
cp -rL /opt/mun-devkit/samples/hello-mun-godot3/game "$HOME/project"
exec /opt/mun-devkit/.local/godot3/{release}/{file} --path "$HOME/project"
"""


def ready() -> str:
    if not all(engine.is_file() for engine in ENGINES.values()):
        return f"FRT {PIN['frt']} is not fetched (run engines/godot3/fetch.sh)"
    return environment()


@needs("" if GIT else "git is not installed")
class Pin(unittest.TestCase):
    def test_the_engine_build_is_named_in_one_file(self):
        # Moving to another build is a change to engine.pin and nothing else.
        self.assertEqual(sorted(PIN), ["base", "frt", "frt_source", "godot", "godot_source", "sha512_debug",
                                       "sha512_frt_source", "sha512_godot_source", "sha512_release"])
        for name, value in PIN.items():
            if name.startswith("sha512_"):
                self.assertEqual(len(value), 128, name)
        number = PIN["godot"].split("-")[0]                   # the digits of the engine's version
        self.assertTrue(PIN["frt"].startswith(number), PIN)
        tracked = subprocess.run(  # nosec B603: the git found on PATH, no shell, with fixed arguments
            [GIT, "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True, text=True, check=True).stdout.splitlines()
        named = []
        for name in tracked:
            path = ROOT / name
            if path == PIN_FILE or path.is_symlink() or not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            if number in text:
                named.append(name)
        self.assertEqual(named, [], f"{number} is named outside engines/godot3/engine.pin")


@needs(ready())
class Godot3Probe(Sessions):
    """The stock build of the engine, started on the probe's folder: a
    development stand-in for a packed game."""

    def session(self, script, *options, build="debug", menu=""):
        (self.project / "mun-project.toml").write_text(PROJECT + 'entry = "run.sh"\n' + menu)
        (self.project / "run.sh").write_text(RUN.format(release=PIN["frt"], file=ENGINES[build].name))
        (self.project / "run.sh").chmod(0o755)
        return self.simulate("--env", f"MUN_HELLO_SCRIPT={script}", *options)

    def test_the_engine_build_is_the_pinned_one_and_the_session_s_facts_reach_gdscript(self):
        for build in ("debug", "release"):
            with self.subTest(build=build):
                self.facts_reach_gdscript(build)

    def facts_reach_gdscript(self, build):
        record, log = self.session("up up quit", "--display", "1280x720", build=build)
        self.assertIn(f"engine {PIN['godot']} (frt)", log)
        self.assertIn("in a MUN session; card mun.hellogodotthree, version 0.1.0, profile linux-arm64-gl-v0, "
                      "display 1280x720, menu entry -, language -;", log)
        self.assertIn("restore: no_save (count 0, saves 0)", log)
        self.assertIn("exit 0; count 2, saves confirmed 0", log)
        self.assertNotIn("ERROR", log)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))

    def test_the_option_of_the_menu_the_game_was_started_from_reaches_gdscript(self):
        # Play leaves MUN_MENU_ENTRY absent (the line above says "-"); an option gives its ID.
        if not HAS_MENU:                    # a MUN OS with Play alone: the project that declares an option is refused
            self.session("quit")            # (it writes the project; this session, with no menu, is Play's)
            with (self.project / "mun-project.toml").open("a", encoding="utf-8") as settings:
                settings.write('[menu.gallery]\nlabel = "Gallery"\n')
            return refused_for_its_menu(self, self.project, "--container", *OFF_SCREEN, "--env", "MUN_HELLO_SCRIPT=quit")
        record, log = self.session("quit", "--menu-entry", "gallery", menu='[menu.gallery]\nlabel = "Gallery"\n')
        self.assertIn(", menu entry gallery, language -;", log)
        self.assertNotIn("ERROR", log)
        self.assertEqual((record["result"], record["menu_entry"]), ("exited", "gallery"))

    def test_only_a_code_of_two_letters_told_in_a_session_is_kept(self):
        # The sample's scene script replaced by tests/godot-language/main.gd, which gives a fresh adapter each value.
        (self.project / "mun-project.toml").write_text(PROJECT + 'entry = "run.sh"\n')
        (self.project / "run.sh").write_text(RUN.format(release=PIN["frt"], file=ENGINES["debug"].name).replace(
            "exec ", 'cp /opt/mun-devkit/tests/godot-language/main.gd "$HOME/project/main.gd"\nexec ', 1))
        (self.project / "run.sh").chmod(0o755)
        record, log = self.simulate("--env", "PROBE_TOLD=" + "|".join(LANGUAGE_KEPT))
        self.assertEqual(record["result"], "exited", log)
        self.assertNotIn("ERROR", log)
        self.assertEqual(language_probe(log), language_wanted())

    def test_the_save_on_the_card_is_restored(self):
        self.card_holds(json.dumps({"format": "mun-save/1", "schema": 1, "payload": {"count": 41, "saves": 7}}))
        record, log = self.session("up quit")
        self.assertIn("restore: ok (count 41, saves 7)", log)
        self.assertIn("exit 0; count 42, saves confirmed 7", log)
        self.assertEqual(record["result"], "exited")

    def test_a_save_of_another_schema_is_read_and_not_applied(self):
        self.card_holds(json.dumps({"format": "mun-save/1", "schema": 2, "payload": {"count": 5, "saves": 1}}))
        _, log = self.session("quit")
        self.assertIn("restore: ok (count 0, saves 0)", log)

    def test_a_damaged_save_and_a_failing_exit(self):
        self.card_holds("{ torn")
        record, log = self.session("up fail")
        self.assertIn("restore: damaged (count 0, saves 0)", log)
        self.assertEqual((record["result"], record["exit_code"]), ("failed", 3))

    def test_a_save_with_values_of_the_wrong_types_is_damaged_and_no_script_error(self):
        # Comparing values of two types is a script error, which the debug
        # file reports: the adapter looks at each type first.
        for envelope in ({"format": 1, "schema": 1, "payload": {}}, {"format": "mun-save/1", "schema": "1", "payload": {}},
                         {"format": "mun-save/1", "schema": 1.5, "payload": {}},
                         {"format": "mun-save/1", "schema": 1, "payload": [1]}, [1, 2]):
            with self.subTest(envelope=envelope):
                shutil.rmtree(self.save, True)
                self.card_holds(json.dumps(envelope))
                record, log = self.session("quit")
                self.assertIn("restore: damaged (count 0, saves 0)", log)
                self.assertNotIn("ERROR", log)
                self.assertEqual(record["result"], "exited")

    def test_the_stock_build_cannot_save_and_the_game_is_told_so_without_stopping(self):
        # Godot 3 has no UNIX-socket stream; the MUN build of the engine adds
        # it. With the stock build a save is answered UNAVAILABLE on a later
        # frame, the console is never asked, and the game goes on.
        record, log = self.session("up save wait up quit")
        self.assertIn('save requested: {"count":1,"saves":1}', log)
        self.assertIn("save not confirmed: unavailable", log)
        self.assertIn("mun: this engine build has no UNIX-socket stream", log)
        self.assertIn("exit 0; count 2, saves confirmed 0", log)
        self.assertEqual((record["result"], record["saves"]), ("exited", []))
        self.assertFalse((self.save / "save.json").exists())

    def test_a_console_s_stop_ends_the_engine_cleanly_without_asking_the_game(self):
        # Stopped once the game says it is in its loop. FRT obeys SIGTERM by
        # ending that loop: exit code 0 within the console's three seconds.
        # The game gets no quit request (its own "exit" line is absent); its
        # nodes leave the tree as on any quit.
        record, log = self.session("up up ready idle:100000", "--stop-when", "ready", build="release")
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["signal"], record["stop"]["killed"]),
                         (True, "SIGTERM", False))
        self.assertLess(record["stop"]["seconds_to_end"], 3.0)
        self.assertNotIn("hello-mun-godot3: exit", log)
        self.assertIn("hello-mun-godot3: leaving; count 2, saves confirmed 0", log)

    def test_it_draws_with_the_console_s_mesa_in_software(self):
        frame = self.project / "build" / "frame.ppm"
        record, log = self.session("up up idle:4 quit", "--env", "MUN_HELLO_CAPTURE=/work/build/frame.ppm",
                                   build="release")
        self.assertEqual(record["result"], "exited")
        self.assertIn("OpenGL ES 2.0 Renderer", log)
        self.assertIn("frame written: 1920x1080", log)
        header, pixels = frame.read_bytes().split(b"\n255\n", 1)
        self.assertEqual(header, b"P6\n1920 1080")
        self.assertEqual(len(pixels), 1920 * 1080 * 3)
        self.assertEqual(tuple(pixels[:3]), (227, 154, 99))          # the accent bar along the top
        row = 500 * 1920 * 3
        self.assertEqual(tuple(pixels[row:row + 3]), (22, 32, 43))   # the background
        self.assertGreater(len(set(pixels[i:i + 3] for i in range(0, len(pixels), 3 * 97))), 2)   # and text


if __name__ == "__main__":
    unittest.main()
