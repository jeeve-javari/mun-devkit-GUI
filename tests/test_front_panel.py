# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The simulator's front display (frontpanel.py) against MUN OS's own: the
protocol of docs/front-display.md, message by message with the display
service's parser, and, where the socket exists (Linux: the SDK
environment), endpoint against endpoint with the service's own code and in
sessions of a small game (linux_front_panel.py prints what it saw; the
expectations are here).

The simulator's endpoint is the devkit's own code. These tests are what
holds it to the console's."""

import importlib
import json
import random
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pictures import read_grey_png
from support import MUN_OS, SAVES, Scratch, needs

from mdk import cli, container, frontdisplay, frontpanel, sim
from mdk.errors import MdkError

SERVICE = MUN_OS / "services" / "mun-displayd"
HAS_PANEL = (SERVICE / "games.py").is_file()         # v0.1.0-dev.5 has no front display at all
PANEL = frontdisplay.record()
API = PANEL["api"]
FRAME_BYTES = PANEL["width"] * PANEL["height"] // 2


def service(name):
    """A module of MUN OS's display service, loaded from the checkout in use."""
    with mock.patch.object(sys, "path", [str(SERVICE), *sys.path]):
        return importlib.import_module(name)


def message(kind, expiry=0, payload=b"", magic=b"MUND", version=1, flags=0, spare=0):
    return struct.pack("<4sBBHII", magic, version, kind, flags, expiry, spare) + payload


class Protocol(unittest.TestCase):
    """What the endpoint takes and drops, and what it answers: the same as
    the console's service for every message tried."""

    def corpus(self):
        """Messages a console takes, each one changed in one way, lengths
        around every boundary, and a seeded walk of damaged ones."""
        frame = bytes(range(256)) * (FRAME_BYTES // 256)
        tried = [message(1), message(3), message(2, 0, frame), message(2, 1, frame),
                 message(2, PANEL["expiry_max_ms"], frame), message(2, PANEL["expiry_max_ms"] + 1, frame),
                 message(2, 2 ** 32 - 1, frame)]
        for kind in range(0, 6):
            for payload in (b"", b"x", frame[:-1], frame, frame + b"x"):
                for expiry in (0, 5):
                    tried.append(message(kind, expiry, payload))
        for change in ({"magic": b"MUNX"}, {"magic": b"mund"}, {"version": 0}, {"version": 2}, {"flags": 1},
                       {"flags": 0x8000}, {"spare": 1}, {"spare": 2 ** 32 - 1}):
            tried += [message(1, **change), message(2, 0, frame, **change), message(3, **change)]
        whole = message(2, 100, frame)
        tried += [whole[:length] for length in range(0, 18)]
        chance = random.Random(20261220)            # nosec B311: a repeatable walk, not a secret
        for _ in range(400):
            damaged = bytearray(chance.choice((message(1), message(3), whole)))
            for _ in range(chance.randint(1, 3)):
                damaged[chance.randrange(min(len(damaged), 16))] = chance.randrange(256)
            tried.append(bytes(damaged[:chance.choice((len(damaged), len(damaged), chance.randrange(len(damaged) + 1)))]))
        return tried

    @staticmethod
    def outcome(parse, datagram):
        try:
            return parse(datagram)
        except ValueError as refused:
            return str(refused)

    def test_every_message_is_taken_or_dropped_as_the_console_s_service_does(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # this MUN OS has no display service to hold it to
        games = service("games")
        corpus = self.corpus()
        ours = [self.outcome(lambda datagram: frontpanel.parse(datagram, PANEL), datagram) for datagram in corpus]
        theirs = [self.outcome(games.parse, datagram) for datagram in corpus]
        self.assertEqual(ours, theirs)
        # The walk reached every reason the service has, and messages it takes of each kind.
        self.assertEqual({why for why in theirs if isinstance(why, str)},
                         {"short", "magic", "version", "reserved", "frame length", "expiry", "payload", "kind"})
        self.assertEqual({taken[0] for taken in theirs if not isinstance(taken, str)},
                         {games.HELLO, games.FRAME_KIND, games.CLEAR})

    def test_the_answer_to_a_hello_is_the_console_s_byte_for_byte(self):
        if not HAS_PANEL:
            return self.assertEqual(len(frontpanel.hello_reply(PANEL)), 16 + 8)
        self.assertEqual(frontpanel.hello_reply(PANEL), service("games").HELLO_REPLY)


class Pictures(unittest.TestCase):
    def test_a_frame_is_written_pixel_for_pixel_and_enlarged_whole(self):
        """The wire carries two pixels a byte, the left one in the high four
        bits (MUN OS's docs/front-display.md). A frame whose pixel (x, y)
        has level (x + 3 * y) % 16 must come out with that pixel at
        level * 17 of 255, and in the enlarged copy as a square of that
        value: both read back here by a PNG reader of the test's own."""
        width, height = PANEL["width"], PANEL["height"]
        def level(x, y):
            return (x + 3 * y) % 16
        frame = bytes((level(x, y) << 4) | level(x + 1, y) for y in range(height) for x in range(0, width, 2))
        self.assertEqual(len(frame), FRAME_BYTES)
        seen = read_grey_png(frontpanel.png(frame, width, height))
        self.assertEqual(seen[:2], (width, height))
        self.assertEqual(seen[2], [bytes(level(x, y) * 17 for x in range(width)) for y in range(height)])
        scale = frontpanel.SCALE
        big = read_grey_png(frontpanel.png(frame, width, height, scale))
        self.assertEqual(big[:2], (width * scale, height * scale))
        self.assertEqual(big[2], [bytes(level(x // scale, y // scale) * 17 for x in range(width * scale))
                                  for y in range(height * scale)])


class Asked(Scratch):
    """What a run asks of the panel, judged before a session is started."""

    def launch(self, **named):
        entry = self.scratch / "game"
        entry.write_text(f"#!{sys.executable}\nopen({str(self.scratch / 'started')!r}, 'w').close()\n")
        entry.chmod(0o755)
        return sim.Launch(entry, "linux-arm64-gl-v0", root=self.scratch, **named)

    def refused(self, **named):
        card = sim.SimCard(self.scratch / "card", "org.example.panel", "1.0.0", SAVES)
        with self.assertRaises(MdkError) as failed:
            sim.simulate(card, self.launch(**named), sim.StopPolicy(timeout=30), log=lambda line: None)
        self.assertFalse((self.scratch / "started").exists())            # no game was started
        return failed.exception

    def test_a_game_that_declares_no_panel_has_none_to_ask_about(self):
        for named in ({"panel_state": "asleep"}, {"panel_state": "absent"}, {"panel_pictures": self.scratch / "panel", "panel_within": self.scratch}):
            with self.subTest(named=named):
                self.assertEqual(self.refused(**named).code, "E-SIM-FRONT-DISPLAY")
        self.assertFalse((self.scratch / "panel").exists())

    def test_what_cannot_be_asked_of_a_panel_is_refused(self):
        self.assertEqual(self.refused(panel=API, panel_state="dim").code, "E-ARGUMENT")
        self.assertEqual(self.refused(panel=API, panel_state="absent", panel_pictures=self.scratch / "panel",
                                      panel_within=self.scratch).code,
                         "E-SIM-FRONT-DISPLAY")
        (self.scratch / "a-file").write_text("mine")
        for folder in (self.scratch / "a-file", self.scratch / "no" / "such" / "panel", self.scratch.parent,
                       self.scratch / ".." / "elsewhere"):
            with self.subTest(folder=folder):
                failed = self.refused(panel=API, panel_pictures=folder, panel_within=self.scratch)
                self.assertEqual(failed.code, "E-SIM-FRONT-DISPLAY")
                self.assertNotIn("--container", failed.remedy)       # refused for the folder, on any computer
        self.assertEqual(self.refused(panel=API, panel_pictures=self.scratch / "panel").code, "E-SIM-FRONT-DISPLAY")
        self.assertEqual((self.scratch / "a-file").read_text(), "mine")

    def test_where_the_socket_does_not_exist_the_game_runs_without_a_panel_and_a_request_is_refused(self):
        why = frontpanel.unavailable()
        if not why:
            return self.assertTrue(sys.platform.startswith("linux"))     # this computer has it: OnLinux below
        # Asked for by name: refused, with the way to get it. Unasked: a session as on a console without one.
        for named in ({"panel_state": "busy"}, {"panel_pictures": self.scratch / "panel", "panel_within": self.scratch}):
            failed = self.refused(panel=API, **named)
            self.assertEqual(failed.code, "E-SIM-FRONT-DISPLAY")
            self.assertIn("--container", failed.remedy)
        card = sim.SimCard(self.scratch / "card", "org.example.panel", "1.0.0", SAVES)
        record = sim.simulate(card, self.launch(panel=API), sim.StopPolicy(timeout=30), log=lambda line: None)
        self.assertEqual((record["result"], sim.status(record)), ("exited", 0))
        self.assertEqual(record["front_display"], {"api": API, "given": False, "state": "absent", "why": why})
        self.assertIn("front display: none this session", sim.describe(record))

    def test_the_options_reach_a_session_in_the_environment(self):
        args = cli.parser().parse_args(["sim", "--front-display", "build/panel", "--front-display-state", "lost"])
        passed = cli._sim_arguments(args)
        self.assertEqual(passed[passed.index("--front-display") + 1], "build/panel")
        self.assertEqual(passed[passed.index("--front-display-state") + 1], "lost")
        self.assertNotIn("--front-display", cli._sim_arguments(cli.parser().parse_args(["sim"])))


def environment() -> str:
    if not HAS_PANEL:
        return ""                           # the class below then shows the absence, and needs no environment
    try:
        return "" if container.image_exists() else "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message


@needs(environment())
class OnLinux(unittest.TestCase):
    """linux_front_panel.py, run once in the SDK environment with the
    display service's Python files of the MUN OS in use beside it."""

    @classmethod
    def setUpClass(cls):
        cls.seen, cls.output = {}, ""
        if not HAS_PANEL:
            return
        cls.holder = Path(tempfile.mkdtemp(prefix="mdk-", dir="/tmp"))  # nosec B108: a private mkdtemp directory, shared with the SDK environment as the tests' others are
        cls.addClassCleanup(shutil.rmtree, cls.holder, True)
        (cls.holder / "service").mkdir()
        for source in SERVICE.glob("*.py"):             # its code only: none of its pictures is copied
            shutil.copy(source, cls.holder / "service")
        done = container.run(["python3", "/opt/mun-devkit/tests/linux_front_panel.py"], cls.holder, MUN_OS, capture=True)
        cls.output = done.stdout + done.stderr
        cls.seen = {line["case"]: line for line in map(json.loads, (text for text in done.stdout.splitlines()
                                                                     if text.startswith("{")))}

    def case(self, name):
        self.assertIn(name, self.seen, self.output)
        self.assertNotIn("error", self.seen[name], self.output)
        return self.seen[name]

    def test_one_client_is_answered_alike_by_the_console_s_service_and_by_the_simulator(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())
        theirs, ours = self.case("service"), self.case("simulator")
        self.assertEqual(self.case("unavailable")["why"], "")
        # Every answer the client got: its hello, a second connection while the first is open (closed
        # under it), the first one afterwards (as it was), and a connection after the first was closed.
        self.assertEqual(ours["said"], theirs["said"])
        self.assertEqual(theirs["said"]["hello"], theirs["hello_reply"])
        self.assertEqual(theirs["said"]["first_after_the_second"], theirs["hello_reply"])
        self.assertEqual(theirs["said"]["later"], theirs["hello_reply"])
        self.assertNotEqual(theirs["said"]["second"], theirs["hello_reply"])
        # What each took. The service hands its player every frame and clear, in order; the same
        # sequence gives the counts the simulator must report.
        frames = [event for event in theirs["events"] if event[0] == "frame"]
        up, different = None, 0
        for event in theirs["events"]:
            if event[0] == "clear":
                up = None
            elif event[1] != up:
                up, different = event[1], different + 1
        record = ours["record"]
        self.assertEqual(record["frames"]["received"], len(frames))
        self.assertEqual(record["frames"]["different"], different)
        self.assertEqual(record["cleared"], len(theirs["events"]) - len(frames))
        self.assertEqual(record["expiry_ms"], {"least": min(event[2] for event in frames),
                                               "most": max(event[2] for event in frames),
                                               "none": sum(1 for event in frames if event[2] == 0)})
        # What each dropped: as many, and for the reasons the service's parser gives for those messages.
        self.assertEqual(record["frames"]["refused"], theirs["refused"])
        counted = {}
        for why in theirs["reasons"].values():
            counted[why] = counted.get(why, 0) + 1
        self.assertEqual(record["frames"]["refusals"], counted)
        self.assertEqual(sum(counted.values()), theirs["refused"])
        self.assertEqual((record["hello"], record["second_connections"]), (True, 1))

    def test_a_game_that_declares_nothing_is_given_no_socket(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("undeclared")
        self.assertEqual((seen["status"], seen["panel"], seen["game"]["socket"]), (0, None, False))

    def test_a_session_with_the_panel_counts_what_the_game_sent_and_writes_its_pictures(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("present")
        panel, game = seen["panel"], seen["game"]
        self.assertEqual((seen["status"], seen["result"]), (0, "exited"))
        self.assertEqual(game["hello"], frontpanel.hello_reply(PANEL).hex())
        self.assertEqual((game["sends"], game["after_ready"]), (["sent"] * 3, "sent"))
        # The game sends a ramp, a dark frame, the ramp, and the ramp once more: four frames, three
        # changes of picture, all with an expiry of two seconds.
        frames = panel["frames"]
        self.assertEqual((frames["received"], frames["different"], frames["refused"], frames["refusals"]), (4, 3, 0, {}))
        self.assertTrue(1 <= frames["shown_at_most"] <= 4, frames)       # one a slot of the panel's rate at most
        self.assertEqual(panel["expiry_ms"], {"least": 2000, "most": 2000, "none": 0})
        self.assertEqual(panel["up_at_the_end"], {"frame": True, "without_expiry": False, "why_not": None})
        self.assertEqual(panel["pictures"], {"folder": "/work/pictures/run-0001", "asked": "/work/pictures", "written": 3,
                                             "last": True, "unwritten": 0, "failed": None})
        pictures = self.holder / "pictures" / "run-0001"
        self.assertEqual([path.name for path in (self.holder / "pictures").iterdir()], ["run-0001"])
        scale = frontpanel.SCALE
        self.assertEqual(sorted(path.name for path in pictures.iterdir()),
                         sorted(f"{name}{size}.png" for name in ("0001", "0002", "0003", "last")
                                for size in ("", f"@{scale}x")))
        # The ramp is the game's: sixteen bands from dark to full, the level of column x being x * 16 // 256.
        ramp = [bytes((x * 16 // 256) * 17 for x in range(PANEL["width"]))] * PANEL["height"]
        dark = [bytes(PANEL["width"])] * PANEL["height"]
        for name, rows in (("0001", ramp), ("0002", dark), ("0003", ramp), ("last", ramp)):
            with self.subTest(picture=name):
                self.assertEqual(read_grey_png((pictures / f"{name}.png").read_bytes()),
                                 (PANEL["width"], PANEL["height"], rows))
        self.assertEqual(read_grey_png((pictures / f"0001@{scale}x.png").read_bytes())[:2],
                         (PANEL["width"] * scale, PANEL["height"] * scale))
        self.assertIn("pictures in /work/pictures/run-0001: 3 written", seen["described"])

    def test_frames_sent_faster_than_a_console_shows_are_counted_apart_from_those_it_could_show(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("fast")
        frames = seen["panel"]["frames"]
        # Three frames, sixty more as fast as the game can, and one: all taken. A panel at its rate
        # shows one a slot: sixty-four would need more than two seconds of slots, and they came at once.
        self.assertEqual((seen["status"], frames["received"], seen["game"]["full_at"]), (0, 64, None))
        self.assertLess(frames["shown_at_most"], frames["received"])
        self.assertGreaterEqual(frames["shown_at_most"], 1)
        self.assertIn(f"the panel's rate is {PANEL['frames_per_second']} a second", seen["described"])

    def test_a_panel_that_goes_away_leaves_the_game_without_one_and_the_session_good(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("lost")
        self.assertEqual((seen["status"], seen["result"]), (0, "exited"))
        self.assertEqual(seen["game"]["after_ready"], "gone")
        self.assertEqual(seen["panel"]["loss"], {"requested": True, "triggered": True})
        self.assertEqual(seen["panel"]["frames"]["received"], 3)         # the one after the loss never arrived

    def test_a_busy_panel_takes_nothing_and_the_game_finds_its_socket_full(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("busy")
        self.assertEqual((seen["status"], seen["result"]), (0, "exited"))
        self.assertIsNone(seen["game"]["hello"])                         # not answered either
        self.assertIsNotNone(seen["game"]["full_at"])
        self.assertEqual(seen["game"]["after_ready"], "full")
        self.assertEqual((seen["panel"]["hello"], seen["panel"]["frames"]["received"]), (False, 0))

    def test_a_sleeping_panel_takes_frames_shows_none_and_stays(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("asleep")
        self.assertEqual((seen["status"], seen["game"]["after_ready"]), (0, "sent"))     # unlike a lost one
        self.assertEqual((seen["panel"]["frames"]["received"], seen["panel"]["frames"]["shown_at_most"]), (4, 0))
        self.assertNotIn("loss", seen["panel"])

    def test_a_console_without_a_panel_gives_the_game_no_socket(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("absent")
        self.assertEqual((seen["status"], seen["game"]["socket"]), (0, False))
        self.assertEqual(seen["panel"], {"api": API, "given": False, "state": "absent",
                                         "why": "asked for with --front-display-state absent"})

    # What the pictures' folder keeps, what a busy panel costs and what was up at the end.

    MINE = ["art/0001.png", "art/0001@4x.png", "art/0999@9x.png", "art/last.png", "art/ship.png"]
    RUN = "run-0001"

    def test_a_session_with_no_frame_leaves_the_folder_exactly_as_it_was(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("kept-no-frame")
        self.assertEqual(set(seen["mine"].values()), {True})            # each file there, byte for byte
        self.assertEqual(seen["there"], ["art", *self.MINE])            # and nothing made
        self.assertEqual((seen["pictures"]["folder"], seen["pictures"]["written"], seen["pictures"]["last"]),
                         (None, 0, False))

    def test_a_session_s_pictures_go_in_a_folder_of_its_own_and_nothing_else_is_touched(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("kept-frames")
        self.assertEqual(set(seen["mine"].values()), {True})
        ours = [f"art/{self.RUN}", *(f"art/{self.RUN}/{name}{size}.png" for name in ("0001", "0002", "last")
                                      for size in ("", f"@{frontpanel.SCALE}x"))]
        self.assertEqual(seen["there"], sorted(["art", *self.MINE, *ours]))
        self.assertTrue(seen["pictures"]["folder"].endswith(f"/art/{self.RUN}"), seen["pictures"])
        self.assertEqual((seen["pictures"]["written"], seen["pictures"]["last"], seen["pictures"]["failed"]),
                         (2, True, None))

    def test_a_busy_panel_keeps_the_connection_and_has_nothing_to_attend(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        seen = self.case("busy idles")
        # Five turns of the panel's loop, each asked what was ready: the connection to take, then
        # nothing three times although the game's messages are waiting unread, then a second
        # connection, which is closed. A loop with something always ready never rests.
        self.assertEqual(seen["turns"], [True, False, False, False, True])
        self.assertEqual((seen["second_connections"], seen["received"]), (1, 0))
        self.assertEqual(seen["first_still_open"], "nothing")           # open, and unanswered

    def test_the_record_the_folder_and_the_summary_agree_on_what_was_up_at_the_end(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        history = [f"{self.RUN}/0001.png", f"{self.RUN}/0001@{frontpanel.SCALE}x.png"]
        last = [f"{self.RUN}/last.png", f"{self.RUN}/last@{frontpanel.SCALE}x.png"]
        # The end is one second after the frame: an expiry of 5 s or none leaves it up, one of 20 ms
        # does not; nor does a clear, a panel asleep (it showed nothing) or one that went.
        for case, up, without_expiry, why_not in (("unexpired", True, False, None), ("no-expiry", True, True, None),
                                                  ("expired", False, False, "expired"),
                                                  ("cleared", False, False, "cleared"),
                                                  ("asleep", False, False, "asleep"), ("lost", False, False, "lost"),
                                                  ("loss-not-triggered", True, True, None)):
            with self.subTest(case=case):
                seen = self.case(f"end {case}")
                self.assertEqual(seen["up"], {"frame": up, "without_expiry": without_expiry, "why_not": why_not})
                self.assertEqual(seen["pictures"]["last"], up)
                self.assertEqual(seen["files"], sorted(history + (last if up else [])))     # the frame sent is kept either way
                said = "\n".join(seen["described"])
                self.assertEqual("and last.png, the one up at the end" in said, up, said)
                if not up:
                    self.assertIn(f"no last.png: {frontpanel.NOT_UP[why_not]}", said)

    def test_a_loss_asked_for_and_one_that_happened_are_told_apart(self):
        if not HAS_PANEL:
            return self.assertFalse(SERVICE.exists())      # no display service in this MUN OS
        happened, asked = self.case("end lost"), self.case("end loss-not-triggered")
        self.assertEqual((happened["loss"], happened["trusted"]), ({"requested": True, "triggered": True}, True))
        self.assertEqual((asked["loss"], asked["trusted"]), ({"requested": True, "triggered": False}, False))
        self.assertIn("E-SIM-NOT-DONE", "\n".join(asked["described"]))


class Folder(Scratch):
    """Where --front-display may point, judged before any session and on
    any computer."""

    def refused(self, folder):
        with self.assertRaises(MdkError) as failed:
            frontpanel.pictures_target(folder, self.scratch / "project")
        self.assertEqual(failed.exception.code, "E-SIM-FRONT-DISPLAY")
        return failed.exception

    def setUp(self):
        super().setUp()
        (self.scratch / "project" / "build").mkdir(parents=True)
        (self.scratch / "elsewhere").mkdir()
        (self.scratch / "elsewhere" / "0001.png").write_text("mine")

    def test_a_folder_of_the_project_is_taken_whether_or_not_it_exists(self):
        project = self.scratch / "project"
        for folder in (project / "build", project / "build" / "panel", project / "panel"):
            self.assertEqual(frontpanel.pictures_target(folder, project), folder.resolve())
        self.assertFalse((project / "panel").exists())                  # judged, not made

    def test_a_folder_outside_the_project_is_refused_however_it_is_named(self):
        project = self.scratch / "project"
        (project / "out").symlink_to(self.scratch / "elsewhere", target_is_directory=True)
        for folder in (project / ".." / "elsewhere", self.scratch / "elsewhere", project / "build" / ".." / ".." / "elsewhere",
                       project / "out", project / "out" / "deeper", project):
            with self.subTest(folder=folder):
                self.assertIn("project", self.refused(folder).message)
        self.assertEqual((self.scratch / "elsewhere" / "0001.png").read_text(), "mine")

    def test_a_file_or_a_folder_in_no_folder_is_refused(self):
        project = self.scratch / "project"
        (project / "a-file").write_text("mine")
        self.refused(project / "a-file")
        self.refused(project / "no" / "such" / "panel")
        self.assertEqual((project / "a-file").read_text(), "mine")


class Trust(unittest.TestCase):
    def test_only_what_the_run_asked_and_was_not_done_makes_a_session_one_not_to_trust(self):
        good = {"given": True, "frames": {"received": 0}}
        self.assertTrue(frontpanel.trusted(None))
        self.assertTrue(frontpanel.trusted({"given": False}))
        self.assertTrue(frontpanel.trusted(good))
        self.assertTrue(frontpanel.trusted({**good, "loss": {"requested": True, "triggered": True}}))
        self.assertFalse(frontpanel.trusted({**good, "loss": {"requested": True, "triggered": False}}))
        self.assertFalse(frontpanel.trusted({**good, "pictures": {"failed": "0001.png: No space left on device"}}))
        self.assertTrue(frontpanel.trusted({**good, "pictures": {"failed": None}}))


if __name__ == "__main__":
    unittest.main()
