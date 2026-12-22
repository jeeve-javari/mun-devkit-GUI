# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The front display through the Godot 4 adapter (Mun.front_display() in
engines/godot/addons/mun/mun.gd, the engine class MunFrontDisplay of the
MUN build's module): the devkit's C client compiled into the engine, with
the simulated panel of `mdk sim --container`.

The game is tests/godot4-panel/main.gd in a copy of the sample, exported
with the engine's headless display. What each call answered is read from
the game's log; what the panel received, from the session's record and the
pictures it wrote. The figures are the contract's (contracts/front-display.json)."""

import json
import re
import shutil
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import tempfile
import unittest
from pathlib import Path

from pictures import read_grey_png
from support import ROOT, isolate_git, needs
from test_godot import CARD_PROJECT, MUN_BUILD, built

CONTRACT = json.loads((ROOT / "contracts" / "front-display.json").read_text(encoding="utf-8"))
WIDTH, HEIGHT, LEVELS = CONTRACT["width"], CONTRACT["height"], CONTRACT["levels"]
PICTURE_BYTES, FRAME_BYTES = WIDTH * HEIGHT, WIDTH * HEIGHT // 2   # one byte a pixel; two pixels a byte
DECLARED = f'\n[front_display]\napi = "{CONTRACT["api"]}"\n'
# The probe's pictures (tests/godot4-panel/main.gd) as the simulated panel writes them: a level n of
# 15 is n * 17 of 255 (frontpanel.png). The ramp's column x has the value x, so the level x // 16
# (the client: a pixel's level is its value divided by 16); the stripes' row y has the level y % 16.
RAMP = [bytes((x // 16) * 17 for x in range(WIDTH))] * HEIGHT
STRIPES = [bytes([(y % LEVELS) * 17]) * WIDTH for y in range(HEIGHT)]
WAITS_MS = 100      # mun_display.h: open() waits about this long at most, and no other call waits


@needs(built())
class GodotFrontDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = Path(tempfile.mkdtemp(prefix="godot-panel-", dir=str(ROOT / ".local")))
        cls.addClassCleanup(shutil.rmtree, cls.holder, True)
        cls.declared = cls.project(cls.holder / "declared", DECLARED)
        cls.undeclared = cls.project(cls.holder / "undeclared", "")

    @classmethod
    def project(cls, folder: Path, declaration: str) -> Path:
        shutil.copytree(ROOT / "samples" / "hello-mun-godot" / "game", folder / "game", symlinks=False)
        shutil.copyfile(ROOT / "tests" / "godot4-panel" / "main.gd", folder / "game" / "main.gd")
        settings = folder / "game" / "project.godot"
        text = settings.read_text(encoding="utf-8")
        assert 'driver.linuxbsd="wayland"' in text, "the sample's display setting moved"   # nosec B101: a test's own guard
        settings.write_text(text.replace('driver.linuxbsd="wayland"', 'driver.linuxbsd="headless"')
                            + '\n[audio]\n\ndriver/driver="Dummy"\n', encoding="utf-8")
        (folder / "mun-project.toml").write_text(CARD_PROJECT + declaration)
        (folder / "build").mkdir()
        shutil.copyfile(MUN_BUILD, folder / "build" / "mun-godot4")
        (folder / "build" / "mun-godot4").chmod(0o755)
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, fixed arguments
            [sys.executable, str(ROOT / "mdk"), "build", "--project", str(folder)],
            capture_output=True, text=True, timeout=900)
        if done.returncode != 0:
            raise AssertionError(done.stdout + done.stderr)
        return folder

    def setUp(self):
        isolate_git(self)

    def session(self, project: Path, case: str, *options):
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(project), "--container", "--json",
                   "--fresh", "--timeout", "60", "--stop-when", "ready", "--env", f"MUN_PANEL_CASE={case}", *options]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        try:
            record = json.loads(done.stdout)
        except ValueError:
            self.fail(f"standard output is not one JSON value:\n{done.stdout}\n{done.stderr}")
        said = re.search(r"^panel-probe: (.*)$", done.stderr, re.MULTILINE)
        self.assertIsNotNone(said, done.stderr)
        answers = dict(part.split(" ", 1) for part in said.group(1).split("; "))
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0), done.stderr)
        return record, answers

    def pictures(self, record) -> Path:
        # /work in the session is the project's folder.
        return self.declared / Path(record["front_display"]["pictures"]["folder"]).relative_to("/work")

    def test_the_engine_class_is_the_client_with_the_contract_s_figures(self):
        record, said = self.session(self.declared, "", "--front-display", "pictures")
        self.assertEqual(said["class"], "MunFrontDisplay true")
        self.assertEqual(said["constants"],
                         f"{WIDTH} {HEIGHT} {LEVELS} {PICTURE_BYTES} {FRAME_BYTES} {CONTRACT['expiry_max_ms']}")
        self.assertEqual((said["open"], said["again"], said["rate"]), ("ok", "argument", str(CONTRACT["frames_per_second"])))
        panel = record["front_display"]
        self.assertEqual((panel["given"], panel["state"], panel["hello"], panel["second_connections"]),
                         (True, "present", True, 0))

    def test_a_wrong_picture_or_expiry_is_refused_and_nothing_is_sent(self):
        record, said = self.session(self.declared, "", "--front-display", "pictures")
        for call in ("short", "long", "negative", "beyond", "short-levels"):
            self.assertEqual(said[call], "argument", call)
        # Only the two pictures the game meant reached the panel, and none was refused there.
        frames = record["front_display"]["frames"]
        self.assertEqual((frames["received"], frames["different"], frames["refused"]), (2, 2, 0))
        self.assertEqual(record["front_display"]["expiry_ms"], {"least": 0, "most": 0, "none": 2})

    def test_a_picture_reaches_the_panel_as_its_levels(self):
        for case, last, rows in (("", "ramp", RAMP), ("stripes", "stripes", STRIPES)):
            with self.subTest(last=last):
                record, said = self.session(self.declared, case, "--front-display", "pictures")
                self.assertEqual((said["ramp"], said["stripes"]), ("ok", "ok"))
                self.assertEqual(record["front_display"]["up_at_the_end"],
                                 {"frame": True, "without_expiry": True, "why_not": None})
                folder = self.pictures(record)
                self.assertEqual(read_grey_png((folder / "last.png").read_bytes()), (WIDTH, HEIGHT, rows))

    def test_clear_takes_the_picture_down(self):
        record, said = self.session(self.declared, "clear")
        self.assertEqual((said["ramp"], said["clear"]), ("ok", "ok"))
        panel = record["front_display"]
        self.assertEqual((panel["cleared"], panel["up_at_the_end"]["why_not"]), (1, "cleared"))

    def test_after_close_every_call_answers_unavailable_and_the_picture_stays(self):
        record, said = self.session(self.declared, "close")
        self.assertEqual((said["ramp"], said["after-close"]), ("ok", "unavailable unavailable 0"))
        # A console takes a game's picture down when it clears it, when its expiry passes or when the
        # session ends, not when the game lets go of the connection (MUN OS docs/front-display.md).
        self.assertEqual(record["front_display"]["up_at_the_end"]["frame"], True)

    def test_a_panel_that_does_not_keep_up_drops_pictures_and_no_call_waits(self):
        record, said = self.session(self.declared, "busy", "--front-display-state", "busy")
        # A busy panel never reads: no answer to the hello either, and the panel can be used all the same.
        self.assertEqual(said["open"], "busy")
        counts = {word: int(said.get(word, "0")) for word in ("ok", "busy")}
        self.assertEqual(sum(counts.values()), 200, said)             # only these two answers, for 200 sends
        self.assertGreater(counts["busy"], 0, said)                   # the socket filled: dropped, not waited for
        self.assertLess(int(said["slowest-us"]), WAITS_MS * 1000, said)
        self.assertEqual(record["front_display"]["state"], "busy")

    def test_without_a_panel_every_call_is_unavailable_and_the_checks_are_the_same(self):
        record, said = self.session(self.undeclared, "")
        self.assertEqual((said["open"], said["rate"], said["ramp"], said["stripes"]),
                         ("unavailable", "0", "unavailable", "unavailable"))
        for call in ("short", "long", "negative", "beyond", "short-levels"):
            self.assertEqual(said[call], "argument", call)
        self.assertFalse(record.get("front_display", {}).get("given", False))     # the session gave no socket


if __name__ == "__main__":
    unittest.main()
