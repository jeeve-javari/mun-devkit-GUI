# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The front display's C client (client/c/mun_display.c) and the sample
that uses it (samples/panel-ramp).

Without a panel the client is tried on this computer, whatever it is. With
one it is tried where the panel's socket exists, in the SDK environment:
linux_panel_client.py runs the client's test program against MUN OS's own
display service, against the simulator's panel in each state and against
endpoints that answer wrongly or late, and prints what happened; the
expectations are here, each from MUN OS's docs/front-display.md or from a
calculation shown beside it."""

import hashlib
import json
import re
import shutil
import struct
import subprocess  # nosec B404: runs mdk and the client's test program as a developer would
import sys
import tempfile
import unittest
from pathlib import Path

from pictures import read_grey_png
from support import MUN_OS, ROOT, compile_client_program, needs

from mdk import container, frontdisplay
from mdk.errors import MdkError

SERVICE = MUN_OS / "services" / "mun-displayd"
HAS_PANEL = (SERVICE / "games.py").is_file()         # v0.1.0-dev.5 has no front display
PANEL = frontdisplay.record()
WIDTH, HEIGHT, RATE = PANEL["width"], PANEL["height"], PANEL["frames_per_second"]
HELLO = struct.pack("<4sBBHII", b"MUND", 1, 1, 0, 0, 0).hex()
NO_PANEL = [["open", "unavailable", {"panel": "0"}], ["show:1:1000", "unavailable", {}]]


def shown(k):
    """What the panel must be handed for the test program's `show:K`: its
    picture has (x * K + y) mod 256 at (x, y), a pixel's level is its value
    divided by 16, and two pixels go in a byte, the left one in the high
    four bits."""
    def level(x, y):
        return ((x * k + y) % 256) // 16
    return bytes((level(x, y) << 4) | level(x + 1, y) for y in range(HEIGHT) for x in range(0, WIDTH, 2))


def levels(k):
    """And for `levels:K`, whose frame is handed over as it is: byte i is (i * K + 1) mod 256."""
    return bytes((i * k + 1) % 256 for i in range(WIDTH * HEIGHT // 2))


def rows(frame):
    """A frame of the wire as the rows of grey a picture of it holds: level * 17, of 255."""
    return [bytes(value for byte in frame[y * WIDTH // 2:(y + 1) * WIDTH // 2] for value in ((byte >> 4) * 17, (byte & 15) * 17))
            for y in range(HEIGHT)]


def without_times(lines):
    return [[step, status, {name: value for name, value in fields.items() if name != "ms"}] for step, status, fields in lines]


class WithoutAPanel(unittest.TestCase):
    """On this computer, with the sanitizers: a game with no panel."""

    @classmethod
    def setUpClass(cls):
        cls.build = Path(tempfile.mkdtemp(prefix="mund-", dir="/tmp"))  # nosec B108: a private mkdtemp directory; /tmp keeps a socket's path short
        cls.addClassCleanup(shutil.rmtree, cls.build, True)
        cls.program = compile_client_program(cls.build, "mundisplay", ["tests/mundisplay.c", "mun_display.c", "mun.c"])

    def steps(self, *steps, socket=None):
        environment = {"PATH": "/usr/bin:/bin"}
        if socket is not None:
            environment["MUN_DISPLAY_SOCKET"] = str(socket)
        done = subprocess.run([str(self.program), *steps], capture_output=True, text=True, env=environment, timeout=60)  # nosec B603: the program just compiled, the test's own arguments, no shell
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        lines = []
        for line in done.stdout.splitlines():
            step, status, *fields = line.split()
            lines.append([step, status, dict(field.split("=", 1) for field in fields)])
        return without_times(lines)

    def test_with_no_socket_given_every_call_does_nothing_and_says_unavailable(self):
        self.assertEqual(self.steps("open", "show:1:1000", "levels:1:1000", "clear", "rate", "close"),
                         [*NO_PANEL, ["levels:1:1000", "unavailable", {}], ["clear", "unavailable", {}],
                          ["rate", "done", {"rate": "0"}], ["close", "done", {}]])
        self.assertEqual(self.steps("open", "show:1:1000", socket=""), NO_PANEL)

    def test_a_socket_that_is_not_there_is_no_panel(self):
        self.assertEqual(self.steps("open", "show:1:1000", socket=self.build / "nowhere.sock"), NO_PANEL)
        self.assertEqual(self.steps("open", "show:1:1000", socket=self.build / ("x" * 200)), NO_PANEL)
        (self.build / "a-file").write_text("not a socket")
        self.assertEqual(self.steps("open", "show:1:1000", socket=self.build / "a-file"), NO_PANEL)

    def test_a_null_panel_is_taken_by_every_call_and_bad_arguments_are_named(self):
        (said,) = self.steps("nothing")
        self.assertEqual(said, ["nothing", "done", {
            "show": "unavailable", "levels": "unavailable", "clear": "unavailable", "rate": "0",
            # A NULL place for the panel, a NULL picture and an expiry beyond the contract's longest
            # are the caller's mistakes whether or not there is a panel; the longest itself is not one.
            "open_null": "argument", "show_null": "argument", "levels_null": "argument",
            "long_expiry": "argument", "longest_expiry": "unavailable"}])

    def test_the_header_states_the_panel_as_the_contract_does(self):
        header = (ROOT / "client" / "c" / "mun_display.h").read_text(encoding="utf-8")
        stated = dict(re.findall(r"#define MUN_DISPLAY_(\w+) \"?([\w/-]+?)u?\"?\n", header))
        self.assertEqual((stated["API"], int(stated["WIDTH"]), int(stated["HEIGHT"]), int(stated["LEVELS"]),
                          int(stated["EXPIRY_MAX_MS"])),
                         (PANEL["api"], WIDTH, HEIGHT, PANEL["levels"], PANEL["expiry_max_ms"]))


def environment() -> str:
    try:
        return "" if container.image_exists() else "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message


@needs(environment())
class WithAPanel(unittest.TestCase):
    """linux_panel_client.py, run once in the SDK environment."""

    @classmethod
    def setUpClass(cls):
        cls.holder = Path(tempfile.mkdtemp(prefix="mdk-", dir="/tmp"))  # nosec B108: a private mkdtemp directory, shared with the SDK environment as the tests' others are
        cls.addClassCleanup(shutil.rmtree, cls.holder, True)
        if HAS_PANEL:
            (cls.holder / "service").mkdir()
            for source in SERVICE.glob("*.py"):         # its code only: none of its pictures is copied
                shutil.copy(source, cls.holder / "service")
        done = container.run(["python3", "/opt/mun-devkit/tests/linux_panel_client.py"], cls.holder, MUN_OS, capture=True)
        cls.output = done.stdout + done.stderr
        cls.seen = {line["case"]: line for line in map(json.loads, (text for text in done.stdout.splitlines()
                                                                     if text.startswith("{")))}

    def case(self, name):
        self.assertIn(name, self.seen, self.output)
        seen = self.seen[name]
        self.assertNotIn("error", seen, self.output)
        # The program is built with the address and undefined-behaviour sanitizers: it ends with
        # another status and a report if the client reads or writes where it must not, or leaks.
        self.assertEqual((seen["returncode"], seen["stderr"]), (0, ""), name)
        return seen

    def test_the_client_is_tried_with_the_sanitizers(self):
        self.assertEqual(self.seen.get("compiled"), {"case": "compiled", "sanitized": True}, self.output)
        self.assertNotIn("?", self.seen, self.output)

    def test_the_simulator_s_panel_takes_what_the_client_sends_and_refuses_a_second_open(self):
        seen = self.case("simulator")
        self.assertEqual(without_times(seen["lines"]), [
            ["open", "ok", {"panel": "1"}], ["rate", "done", {"rate": str(RATE)}],
            ["show:3:2000", "ok", {}], ["levels:5:0", "ok", {}], ["clear", "ok", {}],
            # A session has one connection: a second open gets no panel, and the first is as it was.
            ["open2", "unavailable", {"panel": "0"}], ["show:7:500", "ok", {}],
            ["close2", "done", {}], ["close", "done", {}]])
        record = seen["record"]
        frames = record["frames"]
        self.assertEqual((frames["received"], frames["different"], frames["refused"]), (3, 3, 0))
        self.assertEqual((record["hello"], record["cleared"], record["second_connections"]), (True, 1, 1))
        self.assertEqual(record["expiry_ms"], {"least": 0, "most": 2000, "none": 1})
        # The pictures the panel wrote are the ones the client was asked to show, pixel for pixel.
        for name, frame in (("0001", shown(3)), ("0002", levels(5)), ("0003", shown(7))):
            with self.subTest(picture=name):
                picture = (self.holder / "client-pictures" / "run-0001" / f"{name}.png").read_bytes()
                self.assertEqual(read_grey_png(picture), (WIDTH, HEIGHT, rows(frame)))

    def test_the_console_s_own_service_is_told_the_same_and_answers_the_same(self):
        if not HAS_PANEL:
            return self.assertNotIn("service", self.seen)      # this MUN OS has no display service
        seen = self.case("service")
        self.assertEqual(without_times(seen["lines"]), without_times(self.case("simulator")["lines"]))
        self.assertEqual(seen["rate"], RATE)
        self.assertEqual(seen["refused"], 0)
        def sha(frame):
            return hashlib.sha256(frame).hexdigest()
        self.assertEqual(seen["events"], [["frame", sha(shown(3)), 2000], ["frame", sha(levels(5)), 0], ["clear"],
                                          ["frame", sha(shown(7)), 500]])

    def test_a_busy_panel_costs_the_game_a_tenth_of_a_second_once_and_nothing_after(self):
        seen = self.case("busy")
        (opened, rate, flood, clear, later) = seen["lines"]
        self.assertEqual(without_times([opened, rate]), [["open", "busy", {"panel": "1"}], ["rate", "done", {"rate": "0"}]])
        self.assertTrue(80 <= int(opened[2]["ms"]) <= 400, opened)          # the 100 ms the header states
        counts = {name: int(value) for name, value in flood[2].items()}
        # Three thousand pictures at once: each handed over or dropped, none waited for.
        self.assertEqual((counts["ok"] + counts["busy"], counts["unavailable"], counts["other"]), (3000, 0, 0))
        self.assertGreater(counts["busy"], 2000)
        self.assertLess(counts["ms"], 3000)
        self.assertEqual((clear[1], later[2]), ("busy", {"rate": "0"}))
        self.assertEqual((seen["record"]["hello"], seen["record"]["frames"]["received"]), (False, 0))

    def test_a_sleeping_panel_is_to_the_game_a_panel(self):
        seen = self.case("asleep")
        self.assertEqual(without_times(seen["lines"]), [["open", "ok", {"panel": "1"}], ["show:1:1000", "ok", {}],
                                                         ["clear", "ok", {}]])
        self.assertEqual(seen["record"]["frames"]["shown_at_most"], 0)

    def test_a_panel_that_goes_is_gone_for_the_session_and_the_game_goes_on(self):
        seen = self.case("lost")
        self.assertEqual(without_times(seen["lines"]), [
            ["open", "ok", {"panel": "1"}], ["show:1:1000", "ok", {}], ["after", "done", {}],
            ["show:1:1000", "unavailable", {}], ["show:1:1000", "unavailable", {}], ["clear", "unavailable", {}],
            ["rate", "done", {"rate": str(RATE)}], ["close", "done", {}],
            ["open", "unavailable", {"panel": "0"}], ["close", "done", {}]])       # and opening again finds none
        self.assertEqual(seen["record"]["frames"]["received"], 1)

    def test_pictures_sent_faster_than_the_panel_takes_them_are_dropped_and_the_panel_stays(self):
        seen = self.case("flood")
        (_, flood, waited, after) = seen["lines"]
        counts = {name: int(value) for name, value in flood[2].items()}
        self.assertEqual((counts["ok"] + counts["busy"], counts["unavailable"], counts["other"]), (200, 0, 0))
        # Once the panel has taken every picture handed over, the next one finds room: never a race.
        self.assertEqual((seen["taken_all"], waited[:2]), (True, ["after", "done"]))
        self.assertEqual(after[1], "ok")
        self.assertEqual(seen["record"]["frames"]["received"], counts["ok"] + 1)   # what was handed over arrived

    def test_without_a_panel_on_linux_too(self):
        self.assertEqual(without_times(self.case("no variable")["lines"])[:2], NO_PANEL)
        self.assertEqual(without_times(self.case("nothing there")["lines"]), NO_PANEL)
        self.assertEqual(without_times(self.case("a long path")["lines"]), NO_PANEL[:1])

    def test_an_answer_that_is_not_this_panel_s_gives_no_panel(self):
        seen = self.case("another panel")           # it says 128 pixels wide
        self.assertEqual(without_times(seen["lines"]), [["open", "protocol", {"panel": "0"}], NO_PANEL[1]])
        self.assertEqual(seen["endpoint"], {"hello": HELLO, "rest": []})          # and was sent nothing more
        self.assertEqual(without_times(self.case("not an answer")["lines"]), [["open", "protocol", {"panel": "0"}]])

    def test_an_answer_that_comes_late_is_read_when_the_rate_is_asked_again(self):
        seen = self.case("a late answer")
        self.assertEqual(without_times(seen["lines"]), [
            ["open", "busy", {"panel": "1"}], ["rate", "done", {"rate": "0"}], ["show:1:1000", "ok", {}],
            ["after", "done", {}], ["rate", "done", {"rate": str(RATE)}], ["show:1:1000", "ok", {}]])
        self.assertEqual(seen["endpoint"], {"hello": HELLO, "rest": [16 + WIDTH * HEIGHT // 2] * 2})


def mdk(*arguments, timeout=900):
    return subprocess.run([sys.executable, str(ROOT / "mdk"), *arguments, "--mun-os", str(MUN_OS)],  # nosec B603: this Python and this repository's mdk, no shell
                          capture_output=True, text=True, timeout=timeout)


@needs(environment())
class RampSample(unittest.TestCase):
    """samples/panel-ramp, built in the SDK environment and run in sessions
    with the panel, without it and with it lost."""

    @classmethod
    def setUpClass(cls):
        (ROOT / ".local").mkdir(exist_ok=True)
        holder = Path(tempfile.mkdtemp(prefix="ramp-", dir=str(ROOT / ".local")))
        cls.addClassCleanup(shutil.rmtree, holder, True)
        cls.project = holder / "panel-ramp"
        shutil.copytree(ROOT / "samples" / "panel-ramp", cls.project, ignore=shutil.ignore_patterns("build"))
        cls.built = mdk("build", "--project", str(cls.project))
        cls.said = cls.built.stdout + cls.built.stderr

    def session(self, *options, seconds="2.5"):
        done = mdk("sim", "--container", "--project", str(self.project), "--json", "--timeout", "60",
                   "--env", f"MUN_PANEL_RAMP_SECONDS={seconds}", *options)
        return done, (json.loads(done.stdout) if done.stdout.startswith("{") else None)

    def expected(self, seconds):
        """The sample's picture for a count, from what its source says: sixteen bands of sixteen
        pixels over the top 32 rows, band n at level n; below, the count's digits from the
        source's own table of dots, each dot 3 by 3 pixels at full, the first digit at (8, 38)
        and each next one 18 pixels on."""
        source = (ROOT / "samples" / "panel-ramp" / "main.c").read_text(encoding="utf-8")
        table = re.search(r"DIGITS\[10\]\[GLYPH_HEIGHT\] = \{(.+?)\n\};", source, re.S).group(1)
        glyphs = [re.findall(r'"([.#]{5})"', line) for line in table.strip().splitlines()]
        self.assertEqual([len(glyph) for glyph in glyphs], [7] * 10)
        picture = [bytearray((x * 16 // WIDTH) * 17 for x in range(WIDTH)) if y < 32 else bytearray(WIDTH)
                   for y in range(HEIGHT)]
        for n, digit in enumerate(str(seconds)):
            for row in range(21):
                for column in range(15):
                    if glyphs[int(digit)][row // 3][column // 3] == "#":
                        picture[38 + row][8 + n * 18 + column] = 255
        return [bytes(row) for row in picture]

    def test_it_builds_with_the_console_s_options_and_needs_only_c_s_library(self):
        self.assertIn("needs libc.so.6, ld-linux-aarch64.so.1", self.said)
        if not HAS_PANEL:       # the program is made; the check that follows refuses the declaration
            self.assertNotEqual(self.built.returncode, 0)
            return self.assertIn("E-FRONT-DISPLAY", self.said)
        self.assertEqual(self.built.returncode, 0, self.said)

    def test_its_declaration_is_one_this_mun_os_takes_or_refuses_whole(self):
        done = mdk("check", "--project", str(self.project))
        if not HAS_PANEL:
            self.assertNotEqual(done.returncode, 0)
            return self.assertIn("E-FRONT-DISPLAY", done.stdout + done.stderr)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(f"front display {PANEL['api']}", done.stdout + done.stderr)

    def test_with_the_panel_it_shows_the_ramp_and_counts_the_seconds(self):
        if not HAS_PANEL:
            return self.assertIn("E-FRONT-DISPLAY", self.session()[0].stderr)
        done, record = self.session("--front-display", "build/panel")
        self.assertEqual(done.returncode, 0, done.stderr)
        panel = record["front_display"]
        # Ten pictures a second for two and a half seconds, three different ones: counts 0, 1 and 2.
        self.assertEqual((panel["frames"]["different"], panel["frames"]["refused"], panel["cleared"]), (3, 0, 1))
        self.assertTrue(20 <= panel["frames"]["received"] <= 26, panel)
        self.assertEqual(panel["expiry_ms"], {"least": 2000, "most": 2000, "none": 0})
        self.assertEqual(panel["up_at_the_end"]["frame"], False)                # it cleared the panel as it left
        for count in (0, 1, 2):
            with self.subTest(count=count):
                picture = (self.project / "build" / "panel" / "run-0001" / f"{count + 1:04d}.png").read_bytes()
                self.assertEqual(read_grey_png(picture), (WIDTH, HEIGHT, self.expected(count)))

    def test_without_the_panel_and_with_it_lost_it_runs_the_same_and_ends_well(self):
        if not HAS_PANEL:
            return self.assertIn("E-FRONT-DISPLAY", self.session()[0].stderr)
        for state in ("absent", "lost", "busy", "asleep"):
            with self.subTest(state=state):
                done, record = self.session("--front-display-state", state, seconds="1.5")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
                panel = record["front_display"]
                self.assertEqual((panel["state"], panel["given"]), (state, state != "absent"))
                if state == "lost":             # taken away once the sample had shown its first picture
                    self.assertEqual(panel["loss"], {"requested": True, "triggered": True})
                    self.assertGreaterEqual(panel["frames"]["received"], 1)
                if state == "busy":
                    self.assertEqual(panel["frames"]["received"], 0)



@needs(environment())
class SonarSample(unittest.TestCase):
    """samples/panel-sonar: its own rules on this computer, and the game in
    sessions with the panel in each state. In its mode for checks it runs
    its steps one after another, with no window and no clock."""

    @classmethod
    def setUpClass(cls):
        (ROOT / ".local").mkdir(exist_ok=True)
        holder = Path(tempfile.mkdtemp(prefix="sonar-", dir=str(ROOT / ".local")))
        cls.addClassCleanup(shutil.rmtree, holder, True)
        cls.project = holder / "panel-sonar"
        shutil.copytree(ROOT / "samples" / "panel-sonar", cls.project, ignore=shutil.ignore_patterns("build*"))
        cls.built = mdk("build", "--project", str(cls.project))
        cls.said = cls.built.stdout + cls.built.stderr

    def session(self, *options, presses="1"):
        done = mdk("sim", "--container", "--project", str(self.project), "--json", "--timeout", "60",
                   "--env", "MUN_SONAR_HEADLESS=1", "--env", "MUN_SONAR_STEPS=150", "--env", f"MUN_SONAR_PRESSES={presses}",
                   *options)
        return done, (json.loads(done.stdout) if done.stdout.startswith("{") else None)

    @staticmethod
    def reached():
        """What a ping sent at the first step reaches, from the sample's three contacts and the
        constants of its sonar.h: the ring is 80 * k / 60 pixels wide after step k, a contact that
        started at `range` pixels and moves at `speed` a second is then at range + speed * k / 60,
        and it is reached in the first step whose ring is at least that wide; a pixel is 5 m."""
        said = []
        for contact, (start, speed) in enumerate(((34.0, 0.0), (52.0, -2.5), (20.0, 1.5))):
            step = next(k for k in range(1, 151) if 80 * k / 60 >= start + speed * k / 60)
            said.append((step, f"panel-sonar: a ping reached contact {contact} at step {step}, "
                               f"{int((start + speed * step / 60) * 5 + 0.5)} m away"))
        return [line for _, line in sorted(said)]

    def test_its_own_rules_hold_on_this_computer(self):
        done = subprocess.run(["make", "-C", str(self.project), "test", f"MUN_DEVKIT={ROOT}"],  # nosec B603, B607: the sample's own makefile with this computer's make, no shell
                              capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("sonar: all checks passed", done.stdout)

    def test_it_builds_with_the_console_s_options(self):
        self.assertIn("needs libSDL2-2.0.so.0, libm.so.6, libc.so.6", self.said)
        if not HAS_PANEL:       # the program is made; the check that follows refuses the declaration
            self.assertNotEqual(self.built.returncode, 0)
            return self.assertIn("E-FRONT-DISPLAY", self.said)
        self.assertEqual(self.built.returncode, 0, self.said)

    def test_the_game_is_the_same_game_whatever_the_panel_does(self):
        if not HAS_PANEL:
            return self.assertIn("E-FRONT-DISPLAY", self.session()[0].stderr)
        expected = ["panel-sonar: ping at step 1", *self.reached()]
        self.assertEqual(expected[1:], ["panel-sonar: a ping reached contact 2 at step 16, 102 m away",
                                        "panel-sonar: a ping reached contact 0 at step 26, 170 m away",
                                        "panel-sonar: a ping reached contact 1 at step 38, 252 m away"])
        # At the end, step 150, the nearest thing in sight is contact 2: it started 20 pixels away and
        # moves off at 1.5 a second, so it is 20 + 1.5 * 150 / 60 = 23.75 pixels away, 118.75 m, shown
        # as 119. It is in sight because the beam passed its bearing (0.6 of the half turn's pi, so
        # step 0.6 / pi * 144 = 27.5, the 28th) and what the beam passes is remembered for 132 steps.
        nearest = round((20 + 1.5 * 150 / 60) * 5)
        self.assertEqual((nearest, 28 + 132 > 150), (119, True))
        # A panel that goes in the middle is not among these: in this mode the game has run all its
        # steps before anything could be taken from it. The ramp sample and the client's own tests
        # have that case.
        for state in ("present", "absent", "busy", "asleep"):
            with self.subTest(state=state):
                done, record = self.session("--front-display-state", state)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
                played = [line for line in done.stderr.splitlines()
                          if line.startswith("panel-sonar:") and ("ping" in line or "left after" in line)]
                self.assertEqual(played[:-1], expected)
                self.assertIn(f"left after 150 steps; nearest in sight {nearest} m;", played[-1])

    def test_with_the_panel_its_pictures_are_the_sonar_s(self):
        if not HAS_PANEL:
            return self.assertIn("E-FRONT-DISPLAY", self.session()[0].stderr)
        done, record = self.session("--front-display", "build/panel")
        self.assertEqual(done.returncode, 0, done.stderr)
        panel = record["front_display"]
        # A picture every thirty steps of a hundred and fifty: five, each different (the beam moves),
        # all taken, and the panel cleared as the game left.
        self.assertEqual((panel["frames"]["received"], panel["frames"]["different"], panel["frames"]["refused"],
                          panel["cleared"], panel["up_at_the_end"]["frame"]), (5, 5, 0, 1, False))
        self.assertIn("5 pictures handed to the panel, 0 dropped", done.stderr)
        width, height, rows = read_grey_png((self.project / "build" / "panel" / "run-0001" / "0001.png").read_bytes())
        self.assertEqual((width, height), (WIDTH, HEIGHT))
        self.assertEqual({value % 17 for row in rows for value in row}, {0})       # the panel's sixteen levels only
        # The outer ring passes straight above the ship: (128, 63 - 58), at the rings' level 4 or brighter;
        # the corners of the picture, outside the range, are dark.
        self.assertGreaterEqual(rows[63 - 58][128], 4 * 17)
        self.assertEqual((rows[63][0], rows[63][255], rows[30][0]), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
