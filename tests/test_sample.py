# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The native sample, as built for a console (AArch64 Linux), run in the
session simulator inside the SDK environment: content, save and restore,
refusals, and every way a session ends. What this establishes is that the
program follows the contracts; it does not run on a console's devices here.

Skipped, with the reason, without a container runtime, the environment or
the sample's build (`make sample`)."""

import hashlib
import json
import shutil
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import tempfile
import unittest
from pathlib import Path

from support import HAS_MENU, ROOT, SAMPLE, isolate_git, needs, refused_for_its_menu

from mdk import container
from mdk.errors import MdkError

ENTRY = SAMPLE / "build" / "hello-mun"
SAVE = SAMPLE / "build" / "sim-card" / "saves" / "mun.hello"


def environment_ready() -> str:
    """"" when the sample can be run, else why not."""
    if not ENTRY.is_file():
        return f"{ENTRY.relative_to(ROOT)} is not built (run `make sample`)"
    try:
        if not container.image_exists():
            return "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message
    return ""


@needs(environment_ready())
class Sample(unittest.TestCase):
    def session(self, script=None, *options, headless=True, project=SAMPLE):
        """One simulated session; returns (its record, the game's log)."""
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(project), "--container", "--json",
                   "--timeout", "120", *options]
        if headless:
            command += ["--env", "MUN_HELLO_HEADLESS=1"]
        if script is not None:
            command += ["--env", f"MUN_HELLO_SCRIPT={script}"]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=600)
        try:
            return json.loads(done.stdout), done.stderr
        except ValueError:
            self.fail(f"no session record:\n{done.stdout}\n{done.stderr}")

    def setUp(self):
        isolate_git(self)
        shutil.rmtree(SAMPLE / "build" / "sim-card", ignore_errors=True)

    def test_new_game_save_quit_then_restore(self):
        record, log = self.session("up up up save wait quit")
        self.assertEqual((record["result"], record["restore"]), ("exited", {"present": False}))
        self.assertEqual(record["saves"], [{"ok": True, "bytes": (SAVE / "save.json").stat().st_size}])
        self.assertIn("content: hello.cfg read", log)
        self.assertIn("restore: no_save", log)
        self.assertIn('save requested: {"count":3,"saves":1}', log)
        self.assertIn("save confirmed", log)
        self.assertEqual(json.loads((SAVE / "save.json").read_text())["payload"], {"count": 3, "saves": 1})

        record, log = self.session("up save wait quit")
        self.assertTrue(record["restore"]["copied"])
        self.assertIn("restore: ok (count 3, saves 1)", log)
        self.assertEqual(json.loads((SAVE / "save.json").read_text())["payload"], {"count": 4, "saves": 2})
        self.assertEqual(json.loads((SAVE / "save.json.prev").read_text())["payload"], {"count": 3, "saves": 1})

    def test_it_is_told_which_option_of_its_menu_started_it(self):
        # The sample's own file offers no option (its [menu.*] is commented out); a copy of it offers one, in the
        # devkit's folder, which the environment reaches.
        project = Path(tempfile.mkdtemp(prefix="menu-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, project, True)
        shutil.copy(SAMPLE / "mun-project.toml", project)
        (project / "build").mkdir()
        shutil.copy(ENTRY, project / "build")
        shutil.copytree(SAMPLE / "build" / "content", project / "build" / "content")
        with (project / "mun-project.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[menu.gallery]\nlabel = "Gallery"\nicon = "gallery"\n')
        if not HAS_MENU:
            # This MUN OS's consoles offer Play alone: the copy that declares an option runs no session,
            # and the sample as it is, which declares none, is told it was started by Play.
            refused_for_its_menu(self, project, "--container", "--env", "MUN_HELLO_HEADLESS=1",
                                 "--env", "MUN_HELLO_SCRIPT=quit")
            record, log = self.session("quit")
            self.assertEqual(record["result"], "exited")
            return self.assertIn("menu entry -\n", log)
        for options, said in (((), "menu entry -\n"), (("--menu-entry", "gallery"), "menu entry gallery\n")):
            with self.subTest(options=options):
                record, log = self.session("quit", *options, project=project)
                self.assertEqual(record["result"], "exited")
                self.assertIn(said, log)

    def test_the_console_s_stop_ends_the_game_cleanly(self):
        # Stopped once its save is on the card: the game is then in its loop.
        record, log = self.session("up save wait idle:100000", "--stop-when", "saved")
        self.assertEqual(record["result"], "exited")
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"]), (True, "stop"))
        self.assertFalse(record["stop"]["killed"])          # it ended by itself within the console's grace period
        self.assertIn("asked to stop", log)
        self.assertIn("exit 0", log)

    def test_what_it_loads_while_it_runs_is_all_among_what_its_profile_promises(self):
        record, _ = self.session("quit", "--libraries")
        account = record["libraries"]
        self.assertTrue(account["judged"])
        self.assertIn("libSDL2-2.0.so.0", account["loaded"])
        self.assertEqual(account["outside_profile"], [])

    def test_stop_after_asks_the_game_to_stop(self):
        # The option a person uses. At once: whether the game had installed
        # its handler yet is not this test's matter, only that it was asked.
        record, _ = self.session("idle:100000", "--stop-after", "0")
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"]), (True, "stop"))
        self.assertFalse(record["stop"]["killed"])

    def test_a_stop_during_a_save_still_ends_in_time_and_the_card_is_whole(self):
        # The card keeps the save unanswered, and the stop comes while it does.
        record, log = self.session("up up save idle:100000", "--hold-saves", "--stop-when", "saving")
        self.assertEqual(record["result"], "exited")
        self.assertTrue(record["stop"]["requested"])
        self.assertFalse(record["stop"]["killed"])
        self.assertIn("a save was still unanswered", log)
        # The write that was under way finished: the card holds that save, whole.
        self.assertEqual(record["saves"], [{"ok": True, "bytes": (SAVE / "save.json").stat().st_size}])
        self.assertEqual(json.loads((SAVE / "save.json").read_text())["payload"], {"count": 2, "saves": 1})

    def test_a_refused_save_is_reported_and_the_previous_save_stays(self):
        self.session("up save wait quit")
        before = hashlib.sha256((SAVE / "save.json").read_bytes()).hexdigest()
        record, log = self.session("up up save wait quit", "--fail", "no_space")
        self.assertEqual(record["result"], "exited")
        self.assertEqual(record["saves"], [{"ok": False, "code": "no_space"}])
        self.assertIn("save not confirmed: refused (no_space) No hay espacio en la tarjeta", log)
        self.assertIn("saves confirmed 1", log)                  # the count of confirmed saves did not move
        self.assertEqual(hashlib.sha256((SAVE / "save.json").read_bytes()).hexdigest(), before)

    def test_a_save_the_console_could_not_attend_then_one_it_did(self):
        record, log = self.session("up save wait up save wait quit", "--fail", "save_failed:1")
        self.assertEqual(record["result"], "exited")
        self.assertEqual([save.get("code", "ok") for save in record["saves"]], ["save_failed", "ok"])
        self.assertIn("save not confirmed: refused (save_failed)", log)
        self.assertIn("save confirmed", log)
        self.assertEqual(json.loads((SAVE / "save.json").read_text())["payload"], {"count": 2, "saves": 1})

    def test_a_console_that_closes_without_answering_does_not_hang_the_game(self):
        record, log = self.session("up save wait up save wait quit", "--fail", "closed:1")
        self.assertEqual(record["result"], "exited")
        self.assertEqual([save.get("code", "ok") for save in record["saves"]], ["closed", "ok"])
        self.assertIn("save not confirmed: io", log)
        self.assertEqual(json.loads((SAVE / "save.json").read_text())["payload"], {"count": 2, "saves": 1})

    def test_a_failed_and_a_crashed_game_are_told_apart(self):
        record, _ = self.session("up fail")
        self.assertEqual((record["result"], record["exit_code"]), ("failed", 3))
        record, _ = self.session("up crash")
        self.assertEqual((record["result"], record["signal"]), ("crashed", "SIGABRT"))

    def test_it_has_no_display_server_to_lose_and_the_run_is_refused(self):
        # Its profile gives it no display server: the loss cannot be tried, so no session is run for it.
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(SAMPLE), "--container", "--json",
                   "--timeout", "120", "--env", "MUN_HELLO_HEADLESS=1", "--env", "MUN_HELLO_SCRIPT=up quit",
                   "--lose-display"]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=600)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("E-SIM-DISPLAY", done.stderr)
        self.assertNotIn("hello-mun:", done.stderr)  # the game never ran
        self.assertEqual(done.stdout, "")  # and there is no session record

    def test_a_variable_of_the_session_s_own_is_refused_in_the_environment_too(self):
        """The refusal is the simulator's, wherever it runs: the game does
        not start, and the script, a variable of the game's, is not the
        reason."""
        for name in ("HOME", "MUN_CARD_ID", "MUN_SAVE_SOCKET"):
            command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(SAMPLE), "--container", "--json",
                       "--timeout", "120", "--env", "MUN_HELLO_HEADLESS=1", "--env", "MUN_HELLO_SCRIPT=up quit",
                       "--env", f"{name}=mine"]
            done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
                command, capture_output=True, text=True, timeout=600)
            with self.subTest(name=name):
                self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
                self.assertIn("E-SIM-ENV", done.stderr)
                self.assertNotIn("hello-mun:", done.stderr)
                self.assertFalse((SAMPLE / "build" / "sim-card").exists())

    def test_a_damaged_save_is_reported_and_not_overwritten_unasked(self):
        SAVE.mkdir(parents=True)
        (SAVE / "save.json").write_bytes(b"{ torn")
        record, log = self.session("up quit")
        self.assertEqual(record["result"], "exited")
        self.assertIn("restore: damaged (count 0", log)
        self.assertEqual((SAVE / "save.json").read_bytes(), b"{ torn")
        # The player saves on purpose: the damaged file is set aside, not lost.
        self.session("up save wait quit")
        self.assertEqual(json.loads((SAVE / "save.json").read_text())["payload"], {"count": 1, "saves": 1})
        self.assertEqual(len([p for p in SAVE.iterdir() if p.name.startswith("save.json.damaged-")]), 1)

    def test_a_save_of_a_later_schema_is_not_guessed_at(self):
        SAVE.mkdir(parents=True)
        (SAVE / "save.json").write_text(json.dumps({"format": "mun-save/1", "game": "mun.hello", "schema": 2,
                                                     "payload": {"count": 5, "saves": 1, "extra": True}}) + "\n")
        _, log = self.session("quit")
        self.assertIn("restore: ok (count 0, saves 0)", log)     # read, and not applied

    def test_it_draws_with_the_console_s_mesa_in_software(self):
        frame = SAMPLE / "build" / "frame.ppm"
        frame.unlink(missing_ok=True)
        record, log = self.session("up up idle:4 quit", "--env", "SDL_VIDEODRIVER=offscreen", "--env",
                                   "ALSOFT_DRIVERS=null", "--env", "MUN_HELLO_WINDOW=1280x720", "--env",
                                   "MUN_HELLO_CAPTURE=/work/build/frame.ppm", headless=False)
        self.assertEqual(record["result"], "exited")
        self.assertIn("OpenGL", log)
        self.assertIn("blip from the card's content", log)
        data = frame.read_bytes()
        header, pixels = data.split(b"\n255\n", 1)
        self.assertEqual(header, b"P6\n1280 720")
        self.assertEqual(len(pixels), 1280 * 720 * 3)
        self.assertEqual(tuple(pixels[:3]), (227, 154, 99))          # the accent bar along the top, from hello.cfg
        row = 400 * 1280 * 3
        self.assertEqual(tuple(pixels[row:row + 3]), (22, 32, 43))   # the background, from hello.cfg
        self.assertGreater(len(set(pixels[i:i + 3] for i in range(0, len(pixels), 3 * 97))), 2)   # and text


if __name__ == "__main__":
    unittest.main()
