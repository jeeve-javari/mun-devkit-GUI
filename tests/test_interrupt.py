# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A person's stop of `mdk sim`: Ctrl-C, SIGTERM sent to mdk, or the
terminal closed under it (SIGHUP).

The game runs in a session of its own, as a console starts it, so the
terminal's Ctrl-C reaches mdk alone. mdk stops the game as a console does
(SIGTERM, then SIGKILL after the grace period), still gives the session's
record, and ends with 128 + the signal's number, as a shell reports a
command a signal stopped. Stopped before the game starts, nothing runs and
the save is as it was."""

import io
import json
import os
import re
import signal
import subprocess  # nosec B404: runs this repository's mdk, as a person does
import sys
import unittest
from unittest import mock

from support import MUN_OS, PATIENCE, ROOT, Scratch, needs

from mdk import cli, container, interrupt, new, sim
from mdk.errors import MdkError

# The stand-in game. It writes to the file PROBE_SIGNALS names whether it leads a session of its own,
# then each signal it gets, by name; SIGTERM ends it with 0, as a game that leaves when asked. It says it
# is ready on its standard output, once its handlers are in place, and then waits for ever.
#
# With PROBE_TERMINAL (Linux) it first does what a terminal's Ctrl-C does: it sends SIGINT to the group
# mdk leads, having written to the file PROBE_TERMINAL names whether that group holds mdk alone, from the
# process table. Which processes a Ctrl-C reaches is read, not inferred from a signal that may be lost:
# a game that exits on SIGTERM can leave before it has handled a SIGINT that came at the same moment.
GAME = """\
import os, signal, sys
def took(number, frame):
    with open(os.environ["PROBE_SIGNALS"], "a") as stream:
        stream.write(signal.Signals(number).name + "\\n")
    if number == signal.SIGTERM:
        sys.exit(0)
with open(os.environ["PROBE_SIGNALS"], "a") as stream:
    stream.write("own session\\n" if os.getsid(0) == os.getpid() else "not its own session\\n")
for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(number, took)
print("ready", flush=True)
if os.environ.get("PROBE_TERMINAL"):
    group, members = os.getpgid(os.getppid()), []
    for entry in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{entry}/stat") as stream:
                fields = stream.read().rsplit(")", 1)[1].split()    # state, ppid, pgrp, ...
        except OSError:
            continue                                                # gone meanwhile
        if int(fields[2]) == group:
            members.append(int(entry))
    with open(os.environ["PROBE_TERMINAL"], "w") as stream:
        stream.write("mdk alone\\n" if members == [os.getppid()] else f"{len(members)} processes\\n")
    os.killpg(group, signal.SIGINT)
while True:
    signal.pause()
"""


def environment() -> str:
    try:
        return "" if container.image_exists() else "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message


class Project(Scratch):
    """A project whose game is the stand-in above, run with `mdk sim` as a person runs it."""

    def setUp(self):
        super().setUp()
        self.project = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS)
        entry = self.project / "build" / "star-well"
        entry.parent.mkdir()
        entry.write_text(f"#!{self.interpreter()}\n{GAME}")
        entry.chmod(0o755)
        self.signals = self.project / "signals"

    def interpreter(self) -> str:
        return sys.executable

    def start(self, *options: str, signals: str = "") -> "subprocess.Popen[str]":
        # A process group of its own, led by mdk: the test signals it as a terminal signals the
        # group in its foreground.
        return subprocess.Popen(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--mun-os", str(MUN_OS),
             "--timeout", str(PATIENCE), "--env", f"PROBE_SIGNALS={signals or self.signals}", *options],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)

    def until_ready(self, mdk: "subprocess.Popen[str]", stream) -> None:
        """Read what the game says until it says it is ready (its handlers are in place)."""
        for line in stream:
            if line == "ready\n":
                return
        self.fail(f"the game never said it was ready; mdk ended with {mdk.wait(PATIENCE)}")

    def stopped(self, mdk: "subprocess.Popen[str]", number: int, group: bool):
        """Send `number` (to mdk's whole group when `group`, as a terminal does) and take the end."""
        if group:
            os.killpg(mdk.pid, number)
        else:
            mdk.send_signal(number)
        out, err = mdk.communicate(timeout=PATIENCE)
        return mdk.returncode, out, err


class Stopped(Project):

    def test_a_person_s_stop_ends_the_game_as_a_console_does_and_the_record_is_given(self):
        # Ctrl-C reaches the terminal's whole foreground group; SIGTERM and SIGHUP are sent to mdk.
        for number, group in ((signal.SIGINT, True), (signal.SIGTERM, False), (signal.SIGHUP, False)):
            with self.subTest(signal=number.name):
                self.signals.unlink(missing_ok=True)
                mdk = self.start("--json")
                self.until_ready(mdk, mdk.stderr)      # with --json the game speaks on standard error
                status, out, err = self.stopped(mdk, number, group)
                self.assertNotIn("Traceback", err)
                self.assertEqual(status, 128 + number)                         # a shell's convention
                record = json.loads(out)
                self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
                self.assertEqual({key: record["stop"][key] for key in ("requested", "reason", "interrupt",
                                                                        "signal", "killed")},
                                 {"requested": True, "reason": "interrupted", "interrupt": number.name,
                                  "signal": "SIGTERM", "killed": False})
                # The game leads a session of its own, and got the console's SIGTERM and nothing else.
                self.assertEqual(self.signals.read_text(), "own session\nSIGTERM\n")

    def test_the_summary_says_who_stopped_the_game(self):
        mdk = self.start()
        self.until_ready(mdk, mdk.stdout)              # without --json the game speaks on standard output
        status, out, err = self.stopped(mdk, signal.SIGINT, True)
        self.assertNotIn("Traceback", err)
        self.assertEqual(status, 128 + signal.SIGINT)
        self.assertIn("game exited (0); interrupted (SIGINT) and stopped with SIGTERM, ended in ", out)

    def test_an_interrupted_session_ends_with_the_signal_s_status_whatever_the_game_did(self):
        # A game that had to be killed would end with 3; stopped by a person, the run says that first.
        record = {"result": "crashed", "signal": "SIGKILL",
                  "stop": {"requested": True, "reason": "interrupted", "interrupt": "SIGINT", "signal": "SIGTERM",
                           "killed": True}}
        self.assertEqual(sim.status(record), 128 + signal.SIGINT)
        record["stop"] = {"requested": True, "reason": "stop", "signal": "SIGTERM", "killed": True}
        self.assertEqual(sim.status(record), 3)


class Elsewhere(unittest.TestCase):

    def test_ctrl_c_during_another_command_is_one_line_and_the_shell_s_status(self):
        with mock.patch.object(cli, "cmd_doctor", side_effect=KeyboardInterrupt), \
                mock.patch.object(sys, "stderr", new_callable=io.StringIO) as said:
            status = cli.main(["doctor"])
        self.assertEqual((status, said.getvalue()), (128 + signal.SIGINT, "E-INTERRUPTED  Stopped (SIGINT).\n"))


class BeforeTheGame(Scratch):

    def test_stopped_before_the_game_starts_nothing_runs_and_the_save_is_as_it_was(self):
        card = self.card()
        self.assertTrue(card.write("searlier", 1, {"n": 1})["ok"])
        held = {path.name: path.read_bytes() for path in card.directory.iterdir()}
        started = self.scratch / "started"
        entry = self.scratch / "game"
        entry.write_text(f"#!{sys.executable}\nopen({str(started)!r}, 'w').close()\n")
        entry.chmod(0o700)
        prepare = sim._Session.prepare

        def prepared_then_stopped(session, *arguments):
            environment = prepare(session, *arguments)
            os.kill(os.getpid(), signal.SIGINT)        # Ctrl-C while the session was being prepared
            return environment

        earlier = signal.getsignal(signal.SIGINT)
        with mock.patch.object(sim._Session, "prepare", prepared_then_stopped), \
                self.assertRaises(interrupt.Interrupted) as stopped:
            sim.simulate(card, sim.Launch(entry, "linux-arm64-v0", root=self.scratch),
                         sim.StopPolicy(timeout=PATIENCE), log=lambda line: None, fresh=True)
        self.assertEqual((stopped.exception.code, stopped.exception.status), ("E-INTERRUPTED", 128 + signal.SIGINT))
        self.assertFalse(started.exists())
        self.assertEqual({path.name: path.read_bytes() for path in card.directory.iterdir()}, held)
        self.assertIs(signal.getsignal(signal.SIGINT), earlier)       # Python's own handling is back


@needs(environment())
class InTheContainer(Project):
    """`mdk sim --container`: mdk hands the signal to the container, the simulator inside stops the game,
    and the record comes back out."""

    def interpreter(self) -> str:
        return "/usr/bin/env python3"                  # the SDK environment's own

    def test_ctrl_c_reaches_the_session_inside_and_the_record_comes_out(self):
        # From the terminal (mdk's whole group), and sent to mdk alone, which once left the container running.
        for group in (True, False):
            with self.subTest(group=group):
                self.signals.unlink(missing_ok=True)
                mdk = self.start("--container", "--json", signals="/work/signals")
                self.until_ready(mdk, mdk.stderr)
                status, out, err = self.stopped(mdk, signal.SIGINT, group)
                self.assertNotIn("Traceback", err)
                self.assertEqual(status, 128 + signal.SIGINT)
                record = json.loads(out)
                self.assertEqual((record["result"], record["stop"]["reason"], record["stop"]["interrupt"]),
                                 ("exited", "interrupted", "SIGINT"))
                self.assertEqual(self.signals.read_text(), "own session\nSIGTERM\n")

    def test_at_a_linux_terminal_the_display_server_outlives_the_ctrl_c(self):
        # On Linux itself the terminal's Ctrl-C reaches mdk's whole group. The display server, as the game,
        # is in a session of its own: it is stopped once the session is over, never lost under the game.
        declared = self.project / "mun-project.toml"
        declared.write_text(re.sub(r'^profile = ".*"$', 'profile = "linux-arm64-wayland-v0"',
                                   declared.read_text(encoding="utf-8"), count=1, flags=re.MULTILINE),
                            encoding="utf-8")
        done = container.run(["python3", "/opt/mun-devkit/tests/linux_interrupt.py", "--project", "/work",
                              "--timeout", str(PATIENCE), "--env", "PROBE_SIGNALS=/work/signals",
                              "--env", "PROBE_TERMINAL=/work/group"], self.project, MUN_OS, capture=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        seen = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(seen["status"], 128 + signal.SIGINT, seen["said"])
        record = seen["record"]
        self.assertEqual((record["stop"]["reason"], record["stop"]["interrupt"], record["display"]["lost"]),
                         ("interrupted", "SIGINT", False))
        self.assertEqual((self.project / "group").read_text(), "mdk alone\n")   # no game, no display server
        self.assertEqual(self.signals.read_text(), "own session\nSIGTERM\n")


if __name__ == "__main__":
    unittest.main()
