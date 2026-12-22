# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A game's own menu: the options a project declares under [menu.ID],
judged by the rule MUN OS reads a card's manifest with, and started in the
simulator as a console starts them (MUN OS's docs/game-cards.md, "The
game's menu", and docs/runtime.md). What goes on the card is in
tests/test_pack.py; what a built game reads, in tests/test_sample.py and
tests/test_godot3.py."""

import json
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import unittest
from unittest import mock

from support import HAS_MENU, MUN_OS, PATIENCE, ROOT, SAVES, Scratch, ask, save_line

from mdk import checks, cli, menu, osrepo, project, sim
from mdk.errors import MdkError

VALIDATE = osrepo.mun_card(MUN_OS).validate
# The bounds are MUN OS's (docs/game-cards.md: at most 4 options, labels of 1-24 characters, IDs
# [a-z][a-z0-9_-]{0,31}, three icons); the test reads them where the rule keeps them, and so follows them.
# A MUN OS without the menu (v0.1.0-dev.5) has none of them: there every test shows what such a MUN OS
# supports instead, Play alone and a declared menu refused whole (HAS_MENU in support.py).
MAX, LABEL_MAX = getattr(VALIDATE, "MENU_MAX", None), getattr(VALIDATE, "MENU_LABEL_MAX_CHARS", None)
BASE = ('[project]\nname = "menu-demo"\n[card]\nid = "org.example.menu"\ntitle = "Menu"\nversion = "1.0.0"\n'
        'profile = "linux-arm64-v0"\n[build]\nrun = "true"\nentry = "build/game"\n')
# The stand-in game says what it was started with, and nothing else.
GAME = ("import os\nprint('entry:', os.environ.get('MUN_MENU_ENTRY', 'ABSENT'), "
        "'set' if 'MUN_MENU_ENTRY' in os.environ else 'unset')\n")
GALLERY_AND_EXTRAS = ('\n[menu.gallery]\nlabel = "Gallery"\nicon = "gallery"\n'
                      '\n[menu.extras]\nlabel = "Extras: más niveles"\n')


def option(ident, label, icon=None):
    return {"id": ident, "label": label, "icon": icon}


def tables(count, label="Option"):
    return "".join(f'\n[menu.o{n}]\nlabel = "{label}"\n' for n in range(count))


class Declared(Scratch):
    """What a project's [menu.*] tables are, read and judged without a build."""

    def load(self, menu_text=""):
        (self.scratch / "mun-project.toml").write_text(BASE + menu_text, encoding="utf-8")
        return project.load(self.scratch, MUN_OS)

    def judged(self, menu_text):
        """check_project's E-MENU findings and the options it read."""
        report = checks.check_project(self.load(menu_text), MUN_OS)
        return [error for error in report["errors"] if error.code == "E-MENU"], report["menu"]

    def refused_whole(self, text):
        """With a MUN OS that has no menu: the project that declares one is
        refused, naming that MUN OS, and no option is read from it."""
        errors, options = self.judged(text)
        self.assertEqual(([error.code for error in errors], options), (["E-MENU"], []))
        self.assertIn(osrepo.identity(MUN_OS)["describe"], errors[0].message)
        self.assertTrue(errors[0].remedy)

    def test_the_options_are_those_written_in_the_file_s_order(self):
        # Extras before Gallery here, the other way from the alphabet: the row keeps the file's order.
        text = '\n[menu.extras]\nlabel = "Extras: más niveles"\n\n[menu.gallery]\nlabel = "Gallery"\nicon = "gallery"\n'
        if not HAS_MENU:
            return self.refused_whole(text)
        errors, options = self.judged(text)
        self.assertEqual(errors, [])
        self.assertEqual(options, [option("extras", "Extras: más niveles"), option("gallery", "Gallery", "gallery")])
        self.assertEqual(menu.describe(options), "Play, Extras: más niveles, Gallery (gallery)")
        report = checks.check_project(self.load(text), MUN_OS)
        self.assertIn("menu     Play, Extras: más niveles, Gallery (gallery)", checks.render(report))

    def test_no_menu_is_play_alone_and_says_nothing(self):
        for text in ("", "\n[menu]\n"):
            with self.subTest(text=text):
                errors, options = self.judged(text)
                self.assertEqual((errors, options), ([], []))
                self.assertNotIn("menu ", checks.render(checks.check_project(self.load(text), MUN_OS)))

    def test_the_most_a_console_takes(self):
        if not HAS_MENU:
            return self.refused_whole(tables(1))            # one option is already more than such a console takes
        # MAX options, each with a label of the longest length and an ID of 32 characters, every icon used.
        icons = list(VALIDATE.MENU_ICONS) + [None] * MAX
        text = "".join(f'\n[menu.{chr(97 + n) * 32}]\nlabel = "{str(n) * LABEL_MAX}"\n'
                       + (f'icon = "{icons[n]}"\n' if icons[n] else "") for n in range(MAX))
        errors, options = self.judged(text)
        self.assertEqual(errors, [])
        self.assertEqual(options, [option(chr(97 + n) * 32, str(n) * LABEL_MAX, icons[n]) for n in range(MAX)])

    def test_menus_a_console_refuses_are_refused_with_its_reason(self):
        if not HAS_MENU:
            return self.refused_whole('\n[menu.play]\nlabel = "Play"\n')
        # One thing each, against the rules in MUN OS's docs/game-cards.md.
        refused = {
            "one option too many": tables(MAX + 1),
            "Play's ID": '\n[menu.play]\nlabel = "Play"\n',
            "Eject's ID": '\n[menu.eject]\nlabel = "Eject"\n',
            "an ID with a capital": '\n[menu.Gallery]\nlabel = "Gallery"\n',
            "an ID one character too long": f'\n[menu.{"a" * 33}]\nlabel = "Gallery"\n',
            "no label": '\n[menu.gallery]\nicon = "gallery"\n',
            "a label of spaces": '\n[menu.gallery]\nlabel = "  "\n',
            "a label one character too long": f'\n[menu.gallery]\nlabel = "{"g" * (LABEL_MAX + 1)}"\n',
            # U+202E, written by its number: the manifest's TOML has no \u escape, and this file keeps no such character.
            "a label that turns the text around": '\n[menu.gallery]\nlabel = "Gal' + chr(0x202E) + 'lery"\n',
            "a label with a line break": '\n[menu.gallery]\nlabel = "Gal\\nlery"\n',
            "an icon the console lacks": '\n[menu.gallery]\nlabel = "Gallery"\nicon = "heart"\n',
            "an option that is not a table": '\n[menu]\ngallery = "Gallery"\n',
        }
        for case, text in refused.items():
            with self.subTest(case=case):
                errors, options = self.judged(text)
                self.assertEqual(([error.code for error in errors], options), (["E-MENU"], []))
                self.assertIn("[manifest_field]", errors[0].message)
                self.assertTrue(errors[0].remedy)

    def test_a_key_an_option_does_not_have_is_said_not_dropped(self):
        # MUN OS ignores a key it does not read: a misspelt icon would leave the option without one.
        with self.assertRaises(MdkError) as refused:
            self.load('\n[menu.gallery]\nlabel = "Gallery"\nicn = "gallery"\n')
        self.assertEqual(refused.exception.code, "E-PROJECT")
        self.assertIn("[menu.gallery]: icn", refused.exception.message)

    def test_a_mun_os_without_the_menu_refuses_a_project_that_declares_one(self):
        # A revision that predates the menu (v0.1.0-dev.5 and earlier) has no such rule: its console would offer
        # Play alone, so a card made with it would lose the options without a word.
        if not HAS_MENU:                                                 # the MUN OS in use is such a revision
            self.refused_whole(GALLERY_AND_EXTRAS)
            return self.assertEqual(self.judged(""), ([], []))
        with mock.patch.dict(VALIDATE.__dict__):
            del VALIDATE.__dict__["_menu"]
            errors, options = self.judged(GALLERY_AND_EXTRAS)
            self.assertEqual(([error.code for error in errors], options), (["E-MENU"], []))
            self.assertIn(osrepo.identity(MUN_OS)["describe"], errors[0].message)
            self.assertEqual(self.judged(""), ([], []))                  # a project with no menu is not affected
        self.assertEqual(self.judged(GALLERY_AND_EXTRAS)[0], [])          # a control, with the rule back

    def test_the_card_tool_is_given_every_label_whole(self):
        # `mun-card create --menu ID:LABEL[:ICON]` ends the ID at the first colon and takes a last `:WORD` as the
        # icon when WORD is one (MUN OS's tools/mun-card/README.md): the icon slot is always written.
        self.assertEqual(menu.create_options([option("photos", "Photo: gallery"), option("extras", "A: b", "settings")]),
                         ["--menu=photos:Photo: gallery:", "--menu=extras:A: b:settings"])


class Started(Scratch):
    """`mdk sim` on a project with a menu: Play and each option, as a console
    starts them, and every option it does not start."""

    def setUp(self):
        super().setUp()
        self.project = self.scratch / "menu-demo"
        (self.project / "build").mkdir(parents=True)
        self.write_project(GALLERY_AND_EXTRAS)
        entry = self.project / "build" / "game"
        entry.write_text(f"#!{sys.executable}\n{GAME}")
        entry.chmod(0o755)
        # A save on the simulated card, to show that a refused session leaves it as it was.
        self.card_folder = self.project / "build" / "sim-card"
        gate = sim.SaveGate(self.scratch / "save.sock", sim.SimCard(self.card_folder, "org.example.menu", "1.0.0",
                                                                     SAVES), "searlier")
        self.assertTrue(ask(gate.path, save_line({"count": 3}))["ok"])
        gate.close()
        self.held = self.holds()

    def write_project(self, menu_text):
        (self.project / "mun-project.toml").write_text(BASE + menu_text, encoding="utf-8")

    def holds(self):
        return {str(path.relative_to(self.card_folder)): path.read_bytes()
                for path in self.card_folder.rglob("*") if path.is_file()}

    def sim(self, *options, json_record=True):
        """`mdk sim` with `options`: its status, its record if it gave one, and what it said on standard error."""
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--mun-os", str(MUN_OS),
             "--timeout", str(PATIENCE), *(["--json"] if json_record else []), *options],
            capture_output=True, text=True, timeout=600)
        if not json_record:
            return done.returncode, done.stdout, done.stderr
        return done.returncode, (json.loads(done.stdout) if done.stdout.strip() else None), done.stderr

    def only_play_here(self, *options):
        """With a MUN OS that has no menu: the project, which declares one,
        runs no session with `options`, the card stays as it was, and the
        same project without its menu starts as Play does."""
        status, record, said = self.sim(*options)
        self.assertEqual((status, record), (1, None))
        self.assertIn("E-MENU", said)
        self.assertNotIn("entry:", said)                                # no game was started
        self.assertEqual(self.holds(), self.held)
        self.write_project("")
        status, record, said = self.sim()
        self.assertEqual((status, record["result"], record["menu_entry"]), (0, "exited", None))
        self.assertIn("entry: ABSENT unset", said)

    def test_play_starts_the_game_with_no_such_variable(self):
        if not HAS_MENU:
            return self.only_play_here()
        status, record, said = self.sim()
        self.assertEqual((status, record["result"], record["menu_entry"]), (0, "exited", None))
        self.assertIn("entry: ABSENT unset", said)

    def test_an_option_starts_the_game_with_its_id(self):
        if not HAS_MENU:
            return self.only_play_here("--menu-entry", "gallery")
        for ident in ("gallery", "extras"):
            with self.subTest(option=ident):
                status, record, said = self.sim("--menu-entry", ident)
                self.assertEqual((status, record["result"], record["menu_entry"]), (0, "exited", ident))
                self.assertIn(f"entry: {ident} set", said)
        status, told, _ = self.sim("--menu-entry", "gallery", json_record=False)
        self.assertEqual(status, 0)
        self.assertIn("started from the menu's option gallery (MUN_MENU_ENTRY), not Play", told)

    def test_what_a_console_does_not_start_is_refused_and_the_card_is_as_it_was(self):
        refused = {
            "an option the project does not declare": (["--menu-entry", "settings"], "E-SIM-MENU"),
            "an ID of no option": (["--menu-entry", ""], "E-ARGUMENT"),
            "the console's variable, set by hand": (["--env", "MUN_MENU_ENTRY=gallery"], "E-SIM-MENU"),
            "the same, empty": (["--env", "MUN_MENU_ENTRY="], "E-SIM-MENU"),
        }
        if not HAS_MENU:
            # The console's variable is refused as anywhere; whatever names an option meets a project
            # whose menu this MUN OS does not have, which is refused first.
            refused = {case: (options, code if options[0] == "--env" else "E-MENU")
                       for case, (options, code) in refused.items()}
        for case, (options, code) in refused.items():
            with self.subTest(case=case):
                status, record, said = self.sim(*options)
                self.assertEqual((status, record), (1, None))
                self.assertIn(code, said)
                self.assertNotIn("entry:", said)                        # no game was started
                self.assertEqual(self.holds(), self.held)
        if not HAS_MENU:
            return
        status, _, said = self.sim("--menu-entry", "settings")
        self.assertIn("entry_unknown", said)
        self.assertIn("gallery, extras", said)

    def test_a_menu_a_console_refuses_refuses_play_too(self):
        # A console refuses the card whose manifest it refuses: no option of it starts, Play included.
        self.write_project('\n[menu.gallery]\nlabel = "Gallery"\nicon = "heart"\n')
        for options in ([], ["--menu-entry", "gallery"]):
            with self.subTest(options=options):
                status, record, said = self.sim(*options)
                self.assertEqual((status, record), (1, None))
                self.assertIn("E-MENU", said)
                self.assertNotIn("entry:", said)
                self.assertEqual(self.holds(), self.held)

    def test_a_project_without_a_menu_has_only_play(self):
        self.write_project("")
        status, record, said = self.sim("--menu-entry", "gallery")
        self.assertEqual((status, record), (1, None))
        self.assertIn("none besides Play", said)
        status, record, said = self.sim()
        self.assertEqual((status, record["menu_entry"]), (0, None))
        self.assertIn("entry: ABSENT unset", said)

    def test_the_option_reaches_a_session_in_the_environment(self):
        # The simulator is run again inside the SDK environment with the options it was given.
        args = cli.parser().parse_args(["sim", "--menu-entry", "gallery"])
        passed = cli._sim_arguments(args)
        self.assertEqual(passed[passed.index("--menu-entry") + 1], "gallery")
        self.assertNotIn("--menu-entry", cli._sim_arguments(cli.parser().parse_args(["sim"])))


if __name__ == "__main__":
    unittest.main()
