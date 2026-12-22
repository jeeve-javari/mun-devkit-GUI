# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The end of a session of a game that saves through the session service.

On Linux every process of the game is ended as a console ends its unit
before the run is over (ended.py), and the save service stops taking saves
when the game has stopped while finishing one it has taken. The sessions
with real processes run in the SDK environment (linux_sessions.py prints
what it saw; the expectations are here). Elsewhere a session follows the
game's own process, as it always has."""

import errno
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import MUN_OS, PATIENCE, Scratch, needs

from mdk import container, ended, sim
from mdk.errors import MdkError

GONE = {"verified": True, "left_running": 1, "killed": False}


def environment() -> str:
    try:
        return "" if container.image_exists() else "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message


@needs(environment())
class OnLinux(unittest.TestCase):
    """Every case of linux_sessions.py, run once in the SDK environment."""

    @classmethod
    def setUpClass(cls):
        holder = Path(tempfile.mkdtemp(prefix="mdk-", dir="/tmp"))  # nosec B108: a private mkdtemp directory, shared with the SDK environment as the tests' others are
        cls.addClassCleanup(shutil.rmtree, holder, True)
        done = container.run(["python3", "/opt/mun-devkit/tests/linux_sessions.py"], holder, MUN_OS, capture=True)
        cls.output = done.stdout + done.stderr
        cls.seen = {line["case"]: line for line in map(json.loads, (text for text in done.stdout.splitlines()
                                                                     if text.startswith("{")))}

    def case(self, name):
        self.assertIn(name, self.seen, self.output)
        return self.seen[name]

    def test_a_helper_that_finished_before_the_game_leaves_nothing_to_end(self):
        seen = self.case("joined")
        self.assertEqual((seen["status"], seen["ended"], seen["helper"], seen["written"]),
                         (0, {"verified": True, "left_running": 0, "killed": False}, None, "AB"))

    def test_a_helper_still_writing_when_the_game_leaves_is_ended_before_the_run_is_over(self):
        for name, killed in (("late", False), ("stubborn", True)):
            with self.subTest(helper=name):
                seen = self.case(name)
                self.assertEqual((seen["status"], seen["ended"], seen["helper"]),
                                 (0, {**GONE, "killed": killed}, None))
                self.assertEqual(seen["written"], "A")          # nothing was written after its end

    def test_a_save_asked_for_once_the_session_is_over_is_refused_and_counted_once(self):
        seen = self.case("asks")
        self.assertEqual((seen["status"], seen["ended"], seen["helper"]), (0, GONE, None))
        self.assertEqual((seen["answer"]["ok"], seen["answer"]["error"]["code"]), (False, "no_session"))
        self.assertEqual(seen["saves"], [{"ok": False, "code": "no_session"}])
        self.assertIsNone(seen["next"])

    def test_a_save_the_card_took_before_the_end_is_written_and_given_to_the_next_session(self):
        # The game is stopped while the card holds its save unanswered, with a helper still there.
        seen = self.case("save held")
        self.assertEqual((seen["result"], seen["stop"]["reason"], seen["ended"], seen["helper"]),
                         ("crashed", "stop", GONE, None))
        self.assertEqual([save["ok"] for save in seen["saves"]], [True])
        self.assertEqual(seen["next"], {"n": 7})

    def test_a_game_and_helper_that_ignore_sigterm_are_killed(self):
        seen = self.case("forced")
        self.assertEqual((seen["status"], seen["stop"]["killed"], seen["ended"], seen["helper"]),
                         (3, True, {**GONE, "killed": True}, None))

    def test_the_display_server_is_not_the_games_and_outlives_its_end(self):
        seen = self.case("display")
        self.assertEqual((seen["status"], seen["drew"], seen["display"]["lost"], seen["ended"], seen["helper"]),
                         (0, "True", False, GONE, None))

    def test_a_display_lost_on_request_still_ends_what_the_game_left(self):
        seen = self.case("display lost")
        self.assertEqual((seen["display"]["loss"], seen["stop"]["reason"], seen["ended"], seen["helper"]),
                         ({"requested": True, "triggered": True}, "display_lost", GONE, None))


class Elsewhere(Scratch):
    """What the host itself can show, with the system's answers stood in for."""

    def game(self, text="import sys\nsys.exit(0)\n"):
        entry = self.scratch / "game"
        entry.write_text(f"#!{sys.executable}\n{text}")
        entry.chmod(0o700)
        return sim.Launch(entry, "linux-arm64-v0", root=self.scratch)

    def test_where_linux_does_not_let_the_games_processes_be_followed_the_session_is_refused_and_the_save_kept(self):
        # The process table unreadable, or the kernel refusing to hand the simulator what the game leaves:
        # either is found before the card is touched, --fresh included, and no game is started.
        for unreadable, refused_adoption in (("injected", None), (None, "injected")):
            with self.subTest(unreadable=unreadable, refused_adoption=refused_adoption):
                card = self.card()
                self.assertTrue(card.write("searlier", 1, {"n": 1})["ok"])
                held = {path.name: path.read_bytes() for path in card.directory.iterdir()}
                with mock.patch.object(sys, "platform", "linux"), \
                        mock.patch.object(ended, "unavailable", return_value=unreadable), \
                        mock.patch.object(ended, "adopt_descendants", return_value=refused_adoption), \
                        mock.patch.object(sim.subprocess, "Popen", wraps=sim.subprocess.Popen) as start, \
                        self.assertRaises(MdkError) as refused:
                    sim.simulate(card, self.game(), sim.StopPolicy(timeout=PATIENCE), log=lambda line: None,
                                 fresh=True)
                start.assert_not_called()
                self.assertEqual(refused.exception.code, "E-SIM-PROCESSES")
                self.assertIn("injected", refused.exception.message)
                self.assertEqual({path.name: path.read_bytes() for path in card.directory.iterdir()}, held)

    def test_run_natively_on_another_system_a_session_follows_the_games_own_process(self):
        with mock.patch.object(sys, "platform", "darwin"):
            record = sim.simulate(self.card(), self.game(), sim.StopPolicy(timeout=PATIENCE), log=lambda line: None)
        self.assertEqual((record["result"], sim.status(record)), ("exited", 0))
        self.assertNotIn("ended", record)

    def test_a_process_table_unreadable_at_the_start_refuses_the_session_and_keeps_the_save(self):
        card = self.card()
        self.assertTrue(card.write("searlier", 1, {"n": 1})["ok"])
        held = {path.name: path.read_bytes() for path in card.directory.iterdir()}
        started = self.scratch / "started"
        launch = self.game(f"import pathlib\npathlib.Path({str(started)!r}).touch()\n")
        with mock.patch.object(ended, "unavailable", return_value=None), \
                mock.patch.object(ended, "adopt_descendants", return_value=None), \
                mock.patch.object(ended, "read_table", side_effect=OSError(errno.EIO, "injected")), \
                self.assertRaises(MdkError) as refused:
            sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE), log=lambda line: None, fresh=True)
        self.assertEqual(refused.exception.code, "E-SIM-PROCESSES")
        self.assertEqual({path.name: path.read_bytes() for path in card.directory.iterdir()}, held)
        self.assertFalse(started.exists())

    def test_a_session_whose_processes_were_not_all_seen_to_end_is_not_one_to_trust(self):
        record = {"session": "s1", "result": "exited", "exit_code": 0, "seconds": 0.1, "saves": [],
                  "stop": {"requested": False}, "restore": {"present": False},
                  "ended": {"verified": False, "left_running": 1, "killed": True,
                            "reason": "1 process(es) of the game were still there"}}
        self.assertEqual(sim.status(record), 4)
        self.assertEqual(sim.status({**record, "result": "failed", "exit_code": 1}), 3)
        self.assertIn("E-SIM-PROCESSES", sim.describe(record))
        self.assertEqual(sim.status({**record, "ended": {"verified": True, "left_running": 1, "killed": True}}), 0)


if __name__ == "__main__":
    unittest.main()
