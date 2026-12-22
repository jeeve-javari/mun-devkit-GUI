# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A game's use of the front display: the [front_display] table of a
project, judged by the rule MUN OS reads a card's manifest with (MUN OS's
docs/front-display.md and docs/game-cards.md). What goes into the package
is in tests/test_pack.py.

The panel's figures are MUN OS's. They are read here from its display
service's own source, which the devkit's tools never load, so that
contracts/front-display.json cannot drift from them unseen."""

import importlib
import json
import struct
import subprocess  # nosec B404: runs mdk as a developer would
import sys
from unittest import mock

from support import MUN_OS, PATIENCE, ROOT, Scratch

from mdk import checks, frontdisplay, frontpanel, new, osrepo, project, sim
from mdk.errors import MdkError

VALIDATE = osrepo.mun_card(MUN_OS).validate
# A MUN OS that predates the panel (v0.1.0-dev.5) has no rule for it and no display service.
HAS_PANEL = hasattr(VALIDATE, "_front_display")
SERVICE = MUN_OS / "services" / "mun-displayd"
BASE = ('[project]\nname = "panel-demo"\n[card]\nid = "org.example.panel"\ntitle = "Panel"\nversion = "1.0.0"\n'
        'profile = "linux-arm64-gl-v0"\n[build]\nrun = "true"\nentry = "build/game"\n')
RECORD = json.loads((ROOT / "contracts" / "front-display.json").read_text(encoding="utf-8"))
DECLARED = f'\n[front_display]\napi = "{RECORD["api"]}"\n'


def service(name):
    """A module of MUN OS's display service, loaded from the checkout in use."""
    with mock.patch.object(sys, "path", [str(SERVICE), *sys.path]):
        return importlib.import_module(name)


def revision_named() -> str:
    """How a refusal names this MUN OS: by its revision, and a copy without
    Git metadata, which has none to give, by where its identity is read."""
    return osrepo.identity(MUN_OS)["describe"] or "`mdk doctor` names it"


class Declared(Scratch):
    def load(self, text=""):
        (self.scratch / "mun-project.toml").write_text(BASE + text, encoding="utf-8")
        return project.load(self.scratch, MUN_OS)

    def judged(self, text):
        """check_project's findings about the panel and the API it read."""
        report = checks.check_project(self.load(text), MUN_OS)
        return [error for error in report["errors"] if error.code == "E-FRONT-DISPLAY"], report["front_display"], report

    def test_a_project_without_the_table_says_nothing_of_the_panel(self):
        errors, api, report = self.judged("")
        self.assertEqual((errors, api), ([], None))
        self.assertNotIn("panel", checks.render(report))
        self.assertNotIn("front display", checks.render(report))

    def test_the_declaration_is_read_by_mun_os_s_rule_or_refused_where_it_has_none(self):
        errors, api, report = self.judged(DECLARED)
        if not HAS_PANEL:
            # Its consoles give a game no panel: the project is refused, never packed without what it declares.
            self.assertEqual(([error.code for error in errors], api), (["E-FRONT-DISPLAY"], None))
            self.assertIn(revision_named(), errors[0].message)
            return
        self.assertEqual((errors, api), ([], RECORD["api"]))
        self.assertIn(api, VALIDATE.FRONT_DISPLAY_APIS)
        # The line a person reads: experimental, the panel's size as the service has it, and that it may be absent.
        panel = service("panel")
        line = next(line for line in checks.render(report).splitlines() if line.startswith("panel "))
        for said in (api, "experimental", f"{panel.W} x {panel.H}", "a console may have none"):
            self.assertIn(said, line)

    def test_what_a_console_would_ignore_or_refuse_is_refused_while_the_game_is_made(self):
        if not HAS_PANEL:
            return self.assertEqual([error.code for error in self.judged(DECLARED)[0]], ["E-FRONT-DISPLAY"])
        # MUN OS reads an API it does not know as no declaration at all (validate._front_display): the game
        # would play without the panel and nobody would be told. Its own refusals keep its reason.
        unknown = {"a later version": 'api = "mun-display/2"', "another case": 'api = "MUN-DISPLAY/1"',
                   "an empty name": 'api = ""', "a name with a space after it": f'api = "{RECORD["api"]} "'}
        for case, line in unknown.items():
            with self.subTest(case=case):
                errors, api, _ = self.judged(f"\n[front_display]\n{line}\n")
                self.assertEqual(([error.code for error in errors], api), (["E-FRONT-DISPLAY"], None))
                self.assertIn("no such API", errors[0].message)
                for known in VALIDATE.FRONT_DISPLAY_APIS:
                    self.assertIn(known, errors[0].remedy)
        refused = {"no api": "", "an api that is no text": "api = 1", "an api that is a list": 'api = ["mun-display/1"]'}
        for case, line in refused.items():
            with self.subTest(case=case):
                errors, api, _ = self.judged(f"\n[front_display]\n{line}\n")
                self.assertEqual(([error.code for error in errors], api), (["E-FRONT-DISPLAY"], None))
                self.assertIn("[manifest_field]", errors[0].message)

    def test_a_key_the_table_does_not_have_is_said_not_ignored(self):
        # MUN OS reads `api` and nothing else. A key written wrong, or one a game hopes for (no game sets the
        # panel's brightness), is refused when the project is read, with any MUN OS.
        for case, text in {"a key written wrong": '\n[front_display]\napy = "mun-display/1"\n',
                           "a key beside the right one": DECLARED + "brightness = 8\n",
                           "a table inside it": DECLARED + '\n[front_display.options]\nwake = true\n'}.items():
            with self.subTest(case=case), self.assertRaises(MdkError) as refused:
                self.load(text)
            self.assertEqual(refused.exception.code, "E-FRONT-DISPLAY")
            self.assertIn("[front_display]", refused.exception.message)

    def test_a_mun_os_without_the_panel_refuses_a_project_that_declares_it(self):
        if not HAS_PANEL:
            return self.assertEqual([error.code for error in self.judged(DECLARED)[0]], ["E-FRONT-DISPLAY"])
        with mock.patch.dict(VALIDATE.__dict__):
            del VALIDATE.__dict__["_front_display"]
            errors, api, _ = self.judged(DECLARED)
            self.assertEqual(([error.code for error in errors], api), (["E-FRONT-DISPLAY"], None))
            self.assertIn(revision_named(), errors[0].message)
            self.assertEqual(self.judged("")[:2], ([], None))            # a project without the table is not affected
        self.assertEqual(self.judged(DECLARED)[0], [])                   # a control, with the rule back


class Record(Scratch):
    def test_the_figures_are_those_of_mun_os_s_display_service(self):
        self.assertEqual(frontdisplay.record(), RECORD)                  # what the tools say is that file, whole
        if not HAS_PANEL:
            return self.assertFalse((SERVICE / "games.py").exists())     # nothing to hold them to
        panel, games = service("panel"), service("games")
        self.assertIn(RECORD["api"], VALIDATE.FRONT_DISPLAY_APIS)
        self.assertEqual((RECORD["width"], RECORD["height"], RECORD["frames_per_second"]), (panel.W, panel.H, panel.FPS))
        self.assertEqual(RECORD["expiry_max_ms"], games.EXPIRY_MAX_MS)
        # The service's answer to a hello states the panel as a game is told it: width, height, bits a pixel, rate.
        width, height, depth, rate, _ = struct.unpack("<HHBBH", games.HELLO_REPLY[games.HEADER.size:])
        self.assertEqual((RECORD["width"], RECORD["height"], RECORD["levels"], RECORD["frames_per_second"]),
                         (width, height, 2 ** depth, rate))
        self.assertIn(f"`{RECORD['variable']}`", (MUN_OS / "docs" / "runtime.md").read_text(encoding="utf-8"))
        self.assertEqual(RECORD["state"], "experimental")
        self.assertIn("experimental", (MUN_OS / "docs" / "front-display.md").read_text(encoding="utf-8").lower())


class Simulated(Scratch):
    """A game that declares the panel, run with nothing asked of it: with
    the panel where this computer can give one (test_front_panel.py has
    what the panel then does), and otherwise as on a console without it,
    told why."""

    def setUp(self):
        super().setUp()
        self.project = new.create("panel-demo", self.scratch / "panel-demo", None, None, MUN_OS)
        with (self.project / "mun-project.toml").open("a", encoding="utf-8") as settings:
            settings.write(DECLARED)
        self.told = self.scratch / "told"
        entry = self.project / "build" / "panel-demo"
        entry.parent.mkdir()
        entry.write_text(f"#!{sys.executable}\nimport json, os\njson.dump(sorted(os.environ), open({str(self.told)!r}, 'w'))\n")
        entry.chmod(0o755)

    def sim(self, *options):
        return subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--mun-os", str(MUN_OS),
             "--json", "--timeout", str(PATIENCE), *options], capture_output=True, text=True, timeout=600)

    def test_the_session_says_whether_it_has_the_panel(self):
        done = self.sim()
        if not HAS_PANEL:
            self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
            self.assertIn("E-FRONT-DISPLAY", done.stderr)
            return self.assertFalse(self.told.exists())
        self.assertEqual(done.returncode, 0, done.stderr)
        record = json.loads(done.stdout)
        part = record["front_display"]
        why = frontpanel.unavailable()
        self.assertEqual((part["api"], part["given"]), (RECORD["api"], not why))
        self.assertEqual(RECORD["variable"] in json.loads(self.told.read_text()), not why)
        if why:
            self.assertEqual(part["why"], why)
            return self.assertIn(f"front display: none this session ({why})", done.stderr)
        # With --json the record is all that is printed: the summary is what the simulator makes of it.
        self.assertIn(f"front display: {RECORD['api']}, experimental", sim.describe(record))

    def test_pictures_asked_for_outside_the_project_start_no_game_and_touch_nothing(self):
        other = self.scratch / "other-art"
        other.mkdir()
        (other / "0001.png").write_text("mine")
        (other / "last.png").write_text("mine")
        for where in ("../other-art", str(other), "."):
            with self.subTest(where=where):
                done = self.sim("--front-display", where)
                self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
                self.assertIn("E-FRONT-DISPLAY" if not HAS_PANEL else "E-SIM-FRONT-DISPLAY", done.stderr)
                self.assertFalse(self.told.exists())
        self.assertEqual(sorted(path.name for path in other.iterdir()), ["0001.png", "last.png"])
        self.assertEqual({(other / name).read_text() for name in ("0001.png", "last.png")}, {"mine"})

    def test_a_declaration_a_console_would_not_take_starts_no_game(self):
        text = (self.project / "mun-project.toml").read_text(encoding="utf-8")
        (self.project / "mun-project.toml").write_text(text.replace(RECORD["api"], "mun-display/0"), encoding="utf-8")
        done = self.sim()
        self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
        self.assertIn("E-FRONT-DISPLAY", done.stderr)
        self.assertFalse(self.told.exists())
