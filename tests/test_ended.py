# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""When a simulated session is over: which processes are the game's, what is
done with those it left running, and when the answer is not taken for one.
The process tables are written here; the sessions with real processes are
in test_dirsaves.py."""

import errno
import signal
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import Scratch

from mdk import ended


class Processes(Scratch):
    """When a session is over, on process tables written here."""

    # 10 is the simulator; 11 its display server, with a child; 20 and 21 the game's; 30 someone else's.
    TABLE = {1: (0, "S"), 10: (1, "S"), 11: (10, "S"), 12: (11, "S"), 20: (10, "S"), 21: (20, "R"), 30: (1, "S")}

    def table(self, entries):
        proc = Path(tempfile.mkdtemp(prefix="proc-", dir=self.scratch))
        for pid, (parent, state) in entries.items():
            (proc / str(pid)).mkdir()
            # The name of a process may hold spaces and brackets.
            (proc / str(pid) / "stat").write_text(f"{pid} (a game) one) {state} {parent} 1 1 0 -1\n")
        (proc / "meminfo").write_text("not a process\n")
        return proc

    def test_the_games_processes_are_those_started_after_it_began(self):
        self.assertEqual(ended.read_table(self.table(self.TABLE)), self.TABLE)
        self.assertEqual(ended.descendants(self.TABLE, 10, {11}), [20, 21])
        self.assertEqual(ended.descendants(self.TABLE, 10, set()), [11, 12, 20, 21])
        # 40's parent is not in the table: whose it is cannot be said, and the pass is no answer.
        self.assertIsNone(ended.descendants({**self.TABLE, 40: (39, "S")}, 10, {11}))

    def session(self, entries, send):
        watched = ended.Session(self.table({1: (0, "S"), 10: (1, "S"), 11: (10, "S")}), own=10, send=send)
        watched.begin()
        self.assertEqual(watched.apart, {11})
        watched.proc = self.table(entries)
        return watched

    def test_a_session_with_nothing_left_is_over_at_once(self):
        sent = []
        over = self.session({1: (0, "S"), 10: (1, "S"), 11: (10, "S")}, lambda *call: sent.append(call)).end()
        self.assertEqual((over, sent), ({"verified": True, "left_running": 0, "killed": False}, []))

    def test_what_the_game_left_running_is_ended_and_then_the_session_is_over(self):
        sent = []

        def send(pid, number):
            sent.append((pid, number))
            (watched.proc / str(pid) / "stat").unlink()             # it ends when asked
            (watched.proc / str(pid)).rmdir()
        watched = self.session({**self.TABLE}, send)
        self.assertEqual(watched.end(), {"verified": True, "left_running": 2, "killed": False})
        self.assertEqual(sorted(sent), [(20, signal.SIGTERM), (21, signal.SIGTERM)])

    def test_a_process_that_does_not_go_leaves_the_session_unverified_within_the_bound(self):
        sent = []
        watched = self.session({**self.TABLE}, lambda *call: sent.append(call))
        over = watched.end(grace=0.0, bound=0.2)
        self.assertEqual((over["verified"], over["left_running"], over["killed"]), (False, 2, True))
        self.assertIn("still there", over["reason"])
        self.assertEqual(set(sent), {(20, signal.SIGTERM), (20, signal.SIGKILL), (21, signal.SIGTERM),
                                     (21, signal.SIGKILL)})
        self.assertEqual(len(sent), 4)                              # each asked once, each killed once

    def test_a_process_that_has_ended_is_not_signalled_and_its_entry_still_counts_until_collected(self):
        # 20 has ended and was not collected (this table never changes, so nothing collects it here): it
        # is not asked to end again, and while its entry is there the session is not said to be over.
        sent = []
        watched = self.session({1: (0, "S"), 10: (1, "S"), 11: (10, "S"), 20: (10, "Z")}, lambda *call: sent.append(call))
        over = watched.end(grace=0.0, bound=0.1)
        self.assertEqual((over["verified"], over["left_running"], sent), (False, 0, []))

    def failing(self, proc, pid, failure):
        """Path.read_bytes as it is, except for the record of `pid` in `proc`, which `failure` answers."""
        real = Path.read_bytes

        def read(path):
            return failure() if path == proc / str(pid) / "stat" else real(path)
        return mock.patch.object(Path, "read_bytes", read)

    def test_a_record_that_cannot_be_read_is_no_answer_and_signals_nothing(self):
        # Process 20 is the game's only one left. Its record cannot be read, or is cut short: no pass that
        # misses it is taken for one that found no process.
        def unreadable():
            raise OSError(errno.EIO, "injected")
        for case, failure in (("unreadable", unreadable), ("cut short", lambda: b"20 (a game")):
            with self.subTest(case=case):
                sent = []
                watched = self.session({1: (0, "S"), 10: (1, "S"), 11: (10, "S"), 20: (10, "S")},
                                       lambda pid, number, sent=sent: sent.append((pid, number)))
                with self.failing(watched.proc, 20, failure):
                    over = watched.end(grace=0.0, bound=0.1)
                self.assertEqual((over["verified"], sent), (False, []))

    def test_a_process_that_leaves_while_the_table_is_read_is_simply_gone(self):
        # The control: 20 is listed and gone when its record is read, as a process that has just been
        # collected. The table is whole without it.
        proc = self.table({**self.TABLE})

        def gone():
            (proc / "20" / "stat").unlink()
            (proc / "20").rmdir()
            raise FileNotFoundError(errno.ENOENT, "gone")
        with self.failing(proc, 20, gone):
            table = ended.read_table(proc)
        self.assertEqual(table, {pid: entry for pid, entry in self.TABLE.items() if pid != 20})

    def test_a_process_the_first_pass_cannot_read_makes_the_start_fail(self):
        # 11 runs before the game (a display server). If the first pass cannot read it, it could later be
        # taken for the game's and ended: the session does not start.
        watched = ended.Session(self.table({1: (0, "S"), 10: (1, "S"), 11: (10, "S")}), own=10,
                                send=lambda *call: self.fail("nothing is signalled"))

        def unreadable():
            raise OSError(errno.EIO, "injected")
        with self.failing(watched.proc, 11, unreadable), self.assertRaises(OSError):
            watched.begin()

    def test_a_table_that_cannot_be_followed_is_never_taken_for_an_empty_one(self):
        sent = []
        watched = self.session({1: (0, "S"), 10: (1, "S"), 40: (39, "S")}, lambda *call: sent.append(call))
        over = watched.end(grace=0.0, bound=0.2)
        self.assertEqual((over["verified"], sent), (False, []))
        self.assertIn("could not be read", over["reason"])


if __name__ == "__main__":
    unittest.main()
