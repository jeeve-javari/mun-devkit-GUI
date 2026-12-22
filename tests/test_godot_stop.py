# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The stop of the MUN build of Godot 4 (engines/godot/template/modules/mun,
mun_stop.cpp) when part of its set-up fails: its pipe, the thread that
bounds the end, the thread that tells the main thread, or the handler.

The module's source is compiled as it is into tests/godot4-stop/harness,
which stands for the engine around it and makes one step fail when asked.
What a failure leaves is said on standard error and by the state the module
reports; a clean end and a forced one are read from the program's exit,
timed. With the engine itself, tests/test_godot.py (GodotStop) reads the
same ends in the simulator.

Needs a C++ compiler on this computer; skipped without one, and failed
under MDK_REQUIRE_ALL=1."""

import shutil
import signal
import subprocess  # nosec B404: compiles and runs the test's own program
import tempfile
import time
import unittest
from pathlib import Path

from support import ROOT, isolate_git, needs

from mdk import sim

MODULE = ROOT / "engines" / "godot" / "template" / "modules" / "mun"
HARNESS = ROOT / "tests" / "godot4-stop" / "harness"
CXX = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
# The module's own figures (mun_stop.h), read from it: the bound and the forced end's status.
HEADER = (MODULE / "mun_stop.h").read_text(encoding="utf-8")
DEADLINE = int(HEADER.split("MUN_STOP_DEADLINE_MS = ")[1].split(";")[0]) / 1000
FORCED = int(HEADER.split("MUN_FORCED_EXIT_STATUS = ")[1].split(";")[0])
UNHANDLED, UNBOUNDED, BOUNDED = 0, 1, 2          # MunStopState, in that order
NOT_ENDED = 42                                   # the harness's own exit when nothing ended it (harness.cpp)


@needs("" if CXX else "no C++ compiler on this computer (c++, g++ or clang++)")
class SetUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = Path(tempfile.mkdtemp(prefix="godot-stop-"))
        cls.addClassCleanup(shutil.rmtree, cls.holder, True)
        cls.program = cls.holder / "harness"
        done = subprocess.run(  # nosec B603: the compiler which() found, no shell, the test's own sources
            [str(CXX), "-std=c++17", "-pthread", "-Wall", "-Werror", f"-I{HARNESS}", f"-I{MODULE}",
             str(HARNESS / "harness.cpp"), "-o", str(cls.program)], capture_output=True, text=True, timeout=300)
        if done.returncode != 0:
            raise AssertionError(done.stderr)

    def setUp(self):
        isolate_git(self)

    def run_it(self, fault, case):
        started = time.monotonic()
        done = subprocess.run(  # nosec B603: the program compiled above, fixed arguments
            [str(self.program), fault, case], capture_output=True, text=True, timeout=30)
        return done, time.monotonic() - started

    def state(self, done) -> int:
        return int(done.stdout.split("state=")[1].split()[0])

    def test_with_everything_set_up_a_stop_ends_cleanly_and_a_blocked_end_is_forced_in_time(self):
        done, took = self.run_it("none", "clean")
        self.assertEqual((done.returncode, self.state(done), done.stderr), (0, BOUNDED, ""))
        self.assertIn("told, requested=1", done.stdout)
        self.assertLess(took, DEADLINE)
        for case in ("blocked", "quit-blocked"):
            with self.subTest(case=case):
                done, took = self.run_it("none", case)
                self.assertEqual((done.returncode, self.state(done)), (FORCED, BOUNDED))
                self.assertNotIn("nothing ended it", done.stdout)
                self.assertGreaterEqual(took, DEADLINE)
                self.assertLess(took, sim.STOP_GRACE)              # the module's end, before the console's kill

    def test_without_the_thread_that_bounds_it_a_stop_is_still_the_quit_and_this_is_said(self):
        done, _ = self.run_it("enforcer", "clean")
        self.assertEqual((done.returncode, self.state(done)), (0, UNBOUNDED))
        self.assertIn("told, requested=1", done.stdout)
        self.assertIn("nothing bounds the end", done.stderr)
        done, took = self.run_it("enforcer", "blocked")
        self.assertEqual((done.returncode, self.state(done)), (NOT_ENDED, UNBOUNDED))   # never a silent 70
        self.assertGreater(took, sim.STOP_GRACE)
        self.assertIn("nothing bounds the end", done.stderr)

    def test_without_a_step_a_stop_needs_the_stop_is_not_handled_and_this_is_said(self):
        for fault, step in (("pipe", "its pipe failed"), ("waiter", "the thread that tells the game failed"),
                            ("handler", "its handler failed")):
            with self.subTest(fault=fault):
                done, took = self.run_it(fault, "clean")
                self.assertEqual(done.returncode, -signal.SIGTERM, done.stdout)      # as in stock Godot
                self.assertEqual(self.state(done), UNHANDLED)
                self.assertIn(f"mun: SIGTERM is not handled: {step}", done.stderr)
                self.assertNotIn("told", done.stdout)
                self.assertLess(took, DEADLINE)


if __name__ == "__main__":
    unittest.main()
