# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A session's display server watched while the game runs (mdk/sim.py).

Real processes throughout: the simulator's own code starts, watches and
ends them. The display server is a stand-in, a small program that makes
the socket and leaves when the game tells it to, so that the moment it is
lost is the game's to choose and not a matter of timing. The games are
stand-ins too: one that honours a stop, one that ignores it, one that has
saved. The real compositor and the real samples are in test_vulkan.py and
test_godot.py."""

import json
import os
import struct
import sys
import threading
import zlib
import unittest
from unittest import mock

from pictures import read_png
from support import PATIENCE, Scratch, save_line

from mdk import display, sim

PROFILE = "linux-arm64-wayland-v0"
SERVER = """#!{python}
import os, signal, socket, sys
run = os.environ["XDG_RUNTIME_DIR"]
os.mkfifo(os.path.join(run, "leave"))
listening = socket.socket(socket.AF_UNIX)
listening.bind(os.path.join(run, "{socket}"))
listening.listen(1)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
open(os.path.join(run, "leave")).read()        # until the game writes there
sys.exit(7)
"""
GAME = """#!{python}
import os, signal, socket, sys
open(os.environ["PID_FILE"], "w").write(str(os.getpid()))
def lose_the_display():
    open(os.path.join(os.environ["XDG_RUNTIME_DIR"], "leave"), "w").close()
def say_ready():
    open(os.environ["MUN_SIM_READY_FILE"], "w").close()
def wait_for_ever():
    while True:
        signal.pause()
{body}
"""
HONOURS = "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
IGNORES = "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
SAVES = (
    "link = socket.socket(socket.AF_UNIX)\nlink.connect(os.environ['MUN_SAVE_SOCKET'])\n"
    "link.sendall({line!r})\nanswer = link.recv(4096)\n"
)


class Standing(Scratch):
    """A session with the stand-in display server, and a way to see that nothing of it is left."""

    def setUp(self):
        super().setUp()
        server = self.scratch / "weston"
        server.write_text(SERVER.format(python=sys.executable, socket=display.SOCKET))
        server.chmod(0o755)
        patch = mock.patch.object(display.shutil, "which", lambda name: str(server) if name == "weston" else None)
        patch.start()
        self.addCleanup(patch.stop)
        self.pid_file = self.scratch / "pid"

    def run_game(self, body: str, policy=sim.StopPolicy(), **launch):
        """One session with no time limit of the simulator's own: it must end
        by what the simulator does. The wait here bounds a failure only."""
        entry = self.scratch / "entry"
        entry.write_text(GAME.format(python=sys.executable, body=body))
        entry.chmod(0o755)
        card = self.card()
        outcome = {}

        def session():
            try:
                outcome["record"] = sim.simulate(
                    card,
                    sim.Launch(entry, PROFILE, root=self.scratch, extra_env={"PID_FILE": str(self.pid_file)}, **launch),
                    policy,
                    log=lambda line: None,
                )
            except BaseException as exc:  # a test looks at what ended the session
                outcome["raised"] = exc

        worker = threading.Thread(target=session)
        worker.start()
        worker.join(PATIENCE)
        self.assertFalse(worker.is_alive(), "the session did not end")
        return card, outcome

    def assert_nothing_is_left(self):
        pid = int(self.pid_file.read_text())
        with self.assertRaises(ProcessLookupError):  # ended and waited for: not even a zombie of ours
            os.kill(pid, 0)
        self.assertEqual([path.name for path in self.scratch.iterdir() if path.name.startswith("mun-")], [])


class DisplayLost(Standing):
    def test_a_game_that_goes_on_without_its_display_is_ended_and_the_loss_is_the_session_s_result(self):
        _, outcome = self.run_game(HONOURS + "lose_the_display()\nwait_for_ever()\n")
        record = outcome["record"]
        self.assertEqual(
            (record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
            (True, "display_lost", False),
        )
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))  # the game's own result, kept
        self.assertTrue(record["display"]["lost"])
        self.assertEqual(sim.status(record), 4)  # and not a success
        self.assertIn("E-SIM-DISPLAY-LOST", sim.describe(record))
        self.assert_nothing_is_left()

    def test_a_game_that_ignores_the_stop_is_killed_after_the_grace_period(self):
        _, outcome = self.run_game(IGNORES + "lose_the_display()\nwait_for_ever()\n")
        record = outcome["record"]
        self.assertEqual((record["stop"]["reason"], record["stop"]["killed"]), ("display_lost", True))
        self.assertEqual((record["result"], record["signal"]), ("crashed", "SIGKILL"))
        self.assertEqual(sim.status(record), 3)
        self.assert_nothing_is_left()

    def test_a_save_the_console_had_accepted_is_on_the_card_all_the_same(self):
        line = save_line({"level": 3})
        card, outcome = self.run_game(HONOURS + SAVES.format(line=line) + "lose_the_display()\nwait_for_ever()\n")
        record = outcome["record"]
        self.assertEqual(record["stop"]["reason"], "display_lost")
        self.assertEqual(record["saves"], [{"ok": True, "bytes": (card.directory / "save.json").stat().st_size}])
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"level": 3})
        self.assert_nothing_is_left()

    def test_a_stop_asked_for_with_the_display_in_place_is_a_success(self):
        _, outcome = self.run_game(HONOURS + "say_ready()\nwait_for_ever()\n", sim.StopPolicy(when="ready"))
        record = outcome["record"]
        self.assertEqual((record["stop"]["reason"], record["display"]["lost"]), ("stop", False))
        self.assertEqual(sim.status(record), 0)
        self.assert_nothing_is_left()

    def test_the_server_exits_during_capture_before_the_requested_loss(self):
        def capture(server, target):
            target.write_bytes(PICTURE)
            # The compositor exits on its own before the simulator can stop it.
            (server.runtime / "leave").write_bytes(b"")
            self.assertEqual(server.process.wait(timeout=PATIENCE), 7)

        with mock.patch.object(display.Compositor, "screenshot", capture):
            _, outcome = self.run_game(
                HONOURS + "say_ready()\nwait_for_ever()\n", screenshot=self.scratch / "shot.png", lose_display=True
            )
        self.assertNotIn("raised", outcome)
        record = outcome["record"]
        self.assertTrue(record["display"]["screenshot"]["taken"])
        self.assertTrue(record["display"]["lost"])
        self.assertEqual(record["display"]["loss"], {"requested": True, "triggered": False})
        self.assertEqual((record["exit_code"], sim.status(record)), (0, 4))
        self.assertIn("E-SIM-DISPLAY-LOST", sim.describe(record))
        self.assertIn("E-SIM-NOT-DONE", sim.describe(record))
        self.assert_nothing_is_left()

    def test_the_option_that_loses_the_display_on_purpose(self):
        _, outcome = self.run_game(HONOURS + "say_ready()\nwait_for_ever()\n", lose_display=True)
        record = outcome["record"]
        self.assertEqual((record["stop"]["reason"], record["display"]["lost"]), ("display_lost", True))
        self.assertEqual(record["display"]["loss"], {"requested": True, "triggered": True})
        self.assertEqual(sim.status(record), 4)
        self.assertNotIn("E-SIM-NOT-DONE", sim.describe(record))
        self.assert_nothing_is_left()

    def test_a_loss_asked_for_and_never_tried_fails_the_run_and_keeps_the_game_s_own_result(self):
        # The game ends before it says it is ready: with 0, and with a failure of its own.
        for code, status in ((0, 4), (5, 3)):
            with self.subTest(exit_code=code):
                _, outcome = self.run_game(f"sys.exit({code})\n", lose_display=True)
                record = outcome["record"]
                # "exited" is an exit with 0 and "failed" any other one (docs/runtime.md).
                self.assertEqual((record["result"], record["exit_code"]), ("failed" if code else "exited", code))
                self.assertFalse(record["stop"]["requested"])
                self.assertEqual(record["display"]["lost"], False)  # the server stood to the end
                self.assertEqual(record["display"]["loss"], {"requested": True, "triggered": False})
                self.assertEqual(sim.status(record), status)
                self.assertIn("E-SIM-NOT-DONE", sim.describe(record))
                self.assertNotIn("E-SIM-DISPLAY-LOST", sim.describe(record))
                self.assert_nothing_is_left()

    def test_a_display_lost_by_itself_is_not_the_loss_that_was_asked_for(self):
        # The server goes before the game is ready: lost, and the test asked for was still never made.
        _, outcome = self.run_game(HONOURS + "lose_the_display()\nwait_for_ever()\n", lose_display=True)
        record = outcome["record"]
        self.assertEqual((record["stop"]["reason"], record["display"]["lost"]), ("display_lost", True))
        self.assertEqual(record["display"]["loss"], {"requested": True, "triggered": False})
        self.assertEqual(sim.status(record), 4)
        self.assertIn("E-SIM-DISPLAY-LOST", sim.describe(record))
        self.assertIn("E-SIM-NOT-DONE", sim.describe(record))
        self.assert_nothing_is_left()

    def test_a_game_that_fails_once_its_display_is_taken_keeps_its_failure(self):
        body = "signal.signal(signal.SIGTERM, lambda *_: sys.exit(9))\nsay_ready()\nwait_for_ever()\n"
        _, outcome = self.run_game(body, lose_display=True)
        record = outcome["record"]
        self.assertEqual((record["result"], record["exit_code"]), ("failed", 9))
        self.assertEqual(record["display"]["loss"], {"requested": True, "triggered": True})
        self.assertEqual(sim.status(record), 3)
        self.assert_nothing_is_left()

    def test_a_profile_with_no_display_server_has_none_to_lose(self):
        for profile in ("linux-arm64-v0", "linux-arm64-gl-v0"):
            with self.subTest(profile=profile):
                entry = self.scratch / "entry"
                entry.write_text(GAME.format(python=sys.executable, body="sys.exit(0)\n"))
                entry.chmod(0o755)
                with self.assertRaises(sim.MdkError) as refused:
                    sim.simulate(
                        self.card(),
                        sim.Launch(entry, profile, root=self.scratch, extra_env={"PID_FILE": str(self.pid_file)},
                                   lose_display=True),
                        log=lambda line: None,
                    )
                self.assertEqual(refused.exception.code, "E-SIM-DISPLAY")
                self.assertFalse(self.pid_file.exists())  # no game ran

    def test_an_interruption_while_the_game_runs_leaves_no_game_and_no_session(self):
        # As Ctrl-C at the moment the game says it is ready.
        with mock.patch.object(sim, "_then", side_effect=KeyboardInterrupt):
            _, outcome = self.run_game(HONOURS + "say_ready()\nwait_for_ever()\n", lose_display=True)
        self.assertIsInstance(outcome.get("raised"), KeyboardInterrupt)
        self.assert_nothing_is_left()

    def test_a_game_that_ends_by_itself_with_its_display_in_place(self):
        _, outcome = self.run_game("sys.exit(0)\n")
        record = outcome["record"]
        self.assertEqual(
            (record["stop"]["requested"], record["display"]["lost"], sim.status(record)), (False, False, 0)
        )
        self.assertNotIn("loss", record["display"])  # nothing was asked of the display


TOOL = """#!{python}
import os, signal, sys
{body}
"""
WRITES = "open('wayland-screenshot-1.png', 'wb').write({png!r})\n"
SIGNATURE_ONLY = "open('wayland-screenshot-1.png', 'wb').write({png!r}[:8])\n"
CUT_SHORT = "open('wayland-screenshot-1.png', 'wb').write({png!r}[:-20])\n"
ONE_BYTE_WRONG = "p = bytearray({png!r}); p[45] ^= 1; open('wayland-screenshot-1.png', 'wb').write(bytes(p))\n"
MORE_AFTER_THE_END = "open('wayland-screenshot-1.png', 'wb').write({png!r} + b'more')\n"
FAILS = "print('no output to capture', file=sys.stderr)\nsys.exit(1)\n"
NEVER_ANSWERS = "signal.pause()\n"
NOT_A_PICTURE = "open('wayland-screenshot-1.png', 'wb').write(b'not a picture')\n"


def chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(width: int, height: int, colour: bytes) -> bytes:
    """A whole PNG of one colour, written out here: the signature, a header
    (8-bit RGB), the rows (each a filter byte of 0 and its pixels) packed,
    and the end."""
    rows = (b"\x00" + colour * width) * height
    return (
        display.PNG
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


PICTURE = png(4, 3, bytes((227, 154, 99)))


class Screenshot(Standing):
    """A picture asked for by name, with a stand-in for the display server's
    screenshot tool: one that writes a picture, and ones that do not."""

    READY = HONOURS + "say_ready()\nwait_for_ever()\n"

    def tool(self, body):
        if body is None:
            found = {"weston": str(self.scratch / "weston")}
        else:
            program = self.scratch / "weston-screenshooter"
            program.write_text(TOOL.format(python=sys.executable, body=body.format(png=PICTURE)))
            program.chmod(0o755)
            found = {"weston": str(self.scratch / "weston"), "weston-screenshooter": str(program)}
        return mock.patch.object(display.shutil, "which", found.get)

    def picture(self, body, target=None, game=None, patience=None):
        target = target or self.scratch / "screen.png"
        with (
            self.tool(body),
            mock.patch.object(display, "SCREENSHOT_PATIENCE", patience or display.SCREENSHOT_PATIENCE),
        ):
            _, outcome = self.run_game(game or self.READY, sim.StopPolicy(when="ready"), screenshot=target)
        return target, outcome

    def test_a_picture_taken_is_a_new_png_at_the_file_named_and_the_run_succeeds(self):
        target = self.scratch / "screen.png"
        target.write_bytes(b"from an earlier run")
        neighbour = self.scratch / "screen.png.part"
        neighbour.write_bytes(b"the user's own file")
        target, outcome = self.picture(WRITES, target)
        self.assertEqual(neighbour.read_bytes(), b"the user's own file")  # only the file named is given up
        record = outcome["record"]
        self.assertEqual(record["display"]["screenshot"], {"file": str(target), "taken": True})
        self.assertEqual(target.read_bytes(), PICTURE)
        self.assertEqual(read_png(target)[:2], (4, 3))  # and a reader of pictures takes it
        self.assertEqual(sim.status(record), 0)
        self.assertEqual(
            sorted(path.name for path in self.scratch.glob("screen.png*")), ["screen.png", "screen.png.part"]
        )
        # The picture was taken when the game said it was ready: neither is a first picture on a screen.
        self.assertIsNotNone(record["ready"])
        self.assertFalse(record["first_image"]["seen"])

    def test_each_way_a_picture_is_not_taken_is_said_fails_the_run_and_keeps_the_earlier_file(self):
        cases = (
            (FAILS, None, "the screenshot tool failed: no output to capture"),
            (NOT_A_PICTURE, None, "not a whole PNG (no PNG signature)"),
            (SIGNATURE_ONLY, None, "not a whole PNG (no header first"),
            (CUT_SHORT, None, "not a whole PNG (cut short"),
            (ONE_BYTE_WRONG, None, "not a whole PNG (a chunk's checksum"),
            (MORE_AFTER_THE_END, None, "not a whole PNG (no header first, no end last, or bytes after the end)"),
            (None, None, "no screenshot tool here"),
            (NEVER_ANSWERS, 0.2, "did not answer within 0.2 s"),
            (WRITES, None, "before it said it was ready"),
        )
        for number, (body, patience, reason) in enumerate(cases):
            with self.subTest(reason=reason):
                target = self.scratch / f"screen-{number}.png"
                target.write_bytes(b"from an earlier run")
                neighbour = self.scratch / f"screen-{number}.png.part"
                neighbour.write_bytes(b"the user's own file")
                game = "sys.exit(0)\n" if "before it said" in reason else None
                target, outcome = self.picture(body, target, game, patience)
                record = outcome["record"]
                self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))  # the game's own result
                self.assertFalse(record["display"]["screenshot"]["taken"])
                self.assertIn(reason, record["display"]["screenshot"]["reason"])
                self.assertEqual(sim.status(record), 4)
                self.assertIn("E-SIM-SCREENSHOT", sim.describe(record))
                self.assertEqual(target.read_bytes(), b"from an earlier run")
                self.assertEqual(neighbour.read_bytes(), b"the user's own file")
                self.assertEqual(
                    sorted(path.name for path in self.scratch.glob(f"screen-{number}.png*")),
                    [f"screen-{number}.png", f"screen-{number}.png.part"],
                )  # and nothing new
                self.assert_nothing_is_left()

    def test_a_picture_that_cannot_be_put_in_place_leaves_the_earlier_one_and_nothing_else(self):
        for step in ("mkstemp", "replace"):  # no room for the copy; the last move refused
            with self.subTest(step=step):
                target = self.scratch / f"blocked-{step}.png"
                target.write_bytes(b"from an earlier run")
                module, name = (display.tempfile, "mkstemp") if step == "mkstemp" else (display.os, "replace")
                with mock.patch.object(module, name, side_effect=OSError(28, "No space left on device")):
                    target, outcome = self.picture(WRITES, target)
                record = outcome["record"]
                self.assertIn("could not be written", record["display"]["screenshot"]["reason"])
                self.assertEqual(sim.status(record), 4)
                self.assertEqual(target.read_bytes(), b"from an earlier run")
                self.assertEqual([path.name for path in self.scratch.glob(f"blocked-{step}.png*")], [target.name])

    def test_a_word_said_between_two_looks_is_answered_before_the_stop_it_asks_for(self):
        # The game says it is ready just as the simulator looks: the first look that could see its file
        # does not, and any look after it does. A stop at that word (--stop-when ready) comes after the
        # picture the word asks for, never in its place, whenever in a round the word came.
        honest = sim.STOP_STATES["ready"]
        looks = []

        def just_after(gate, path):
            looks.append(honest(gate, path))
            return looks[-1] and looks.count(True) > 1

        target = self.scratch / "screen.png"
        with mock.patch.dict(sim.STOP_STATES, {"ready": just_after}):
            target, outcome = self.picture(WRITES, target)
        record = outcome["record"]
        self.assertEqual(record["display"]["screenshot"], {"file": str(target), "taken": True})
        self.assertEqual(target.read_bytes(), PICTURE)
        self.assertIsNotNone(record["ready"])
        self.assertEqual((record["stop"]["reason"], sim.status(record)), ("stop", 0))

    def test_two_pictures_asked_for_at_once_leave_one_whole_picture_and_nothing_beside_it(self):
        with self.tool(WRITES):
            server = display.start(self.scratch / "runtime", "64x64")
            self.addCleanup(server.stop)
            target = self.scratch / "both.png"
            answers = []
            workers = [threading.Thread(target=lambda: answers.append(server.screenshot(target))) for _ in range(4)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(PATIENCE)
        self.assertEqual(answers, [None, None, None, None])
        self.assertEqual(target.read_bytes(), PICTURE)
        self.assertEqual([path.name for path in self.scratch.glob("both.png*")], ["both.png"])

    def test_a_folder_or_a_file_in_something_that_is_not_a_folder_is_refused_before_the_game_starts(self):
        folder = self.scratch / "shots"
        folder.mkdir()
        (self.scratch / "plain").write_text("a file")
        for target in (folder, self.scratch / "plain" / "screen.png", self.scratch / "missing" / "screen.png"):
            with self.subTest(target=target.name):
                _, outcome = self.picture(WRITES, target)
                self.assertEqual(getattr(outcome.get("raised"), "code", None), "E-SIM-SCREENSHOT")
                self.assertFalse(self.pid_file.exists())  # no game ran
                self.assertEqual([path.name for path in self.scratch.iterdir() if path.name.startswith("mun-")], [])
        self.assertEqual(list(folder.iterdir()), [])
        self.assertEqual((self.scratch / "plain").read_text(), "a file")

    def test_a_profile_with_no_display_server_has_no_picture_to_give(self):
        entry = self.scratch / "entry"
        entry.write_text(f"#!{sys.executable}\n")
        entry.chmod(0o755)
        with self.assertRaises(sim.MdkError) as refused:
            sim.simulate(
                self.card(),
                sim.Launch(entry, "linux-arm64-v0", root=self.scratch, screenshot=self.scratch / "screen.png"),
                log=lambda line: None,
            )
        self.assertEqual(refused.exception.code, "E-SIM-SCREENSHOT")

    def test_a_run_that_asks_for_no_picture_ends_as_it_always_did(self):
        with self.tool(FAILS):
            _, outcome = self.run_game(self.READY, sim.StopPolicy(when="ready"))
        self.assertNotIn("screenshot", outcome["record"]["display"])
        self.assertEqual(sim.status(outcome["record"]), 0)


if __name__ == "__main__":
    unittest.main()
