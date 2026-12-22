# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""What a session's record says of its launch and of its saves, and what it
never claims.

The notes are the console's (MUN OS's docs/saves.md, "What the player is
told"): for a game that saves through the session, the last save it asked
for decides, in the order it asked, a request answered save_busy is not
counted, and an earlier confirmed save is named as earlier. The stages are
the steps the simulator itself takes, named as the console's launch record
names the same steps (docs/runtime.md, "Launch record"). A first picture
(`first_image`) is never noted: the game's word that it is ready, or a frame
it asked to present, is not a picture on a screen."""

import json
import sys
import threading
import unittest

from support import PATIENCE, Scratch, ask, save_line

from mdk import sim

NO_SAVE = {"present": False}


class SavingNotes(Scratch):
    """The notes for a game that saves through the session, from what the
    simulated card answered."""

    def notes(self, gate, restore=NO_SAVE):
        gate.close()
        return sim.saving_notes(restore, gate.asked())

    def test_a_game_that_asks_for_no_save(self):
        self.assertEqual(self.notes(self.gate()), ["no_save_asked"])

    def test_the_last_save_written_reads_saved(self):
        gate = self.gate()
        for n in (1, 2):
            self.assertTrue(ask(gate.path, save_line({"n": n}))["ok"])
        self.assertEqual(self.notes(gate), ["saved"])

    def test_a_refused_last_save_reads_not_saved_and_an_earlier_one_is_named(self):
        gate = self.gate(fail={"no_space": -1})
        self.assertEqual(ask(gate.path, save_line({"n": 1}))["error"]["code"], "no_space")
        self.assertEqual(self.notes(gate), ["not_saved"])
        gate = self.gate()
        self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])
        self.assertEqual(ask(gate.path, save_line({"n": 2}, schema=0))["error"]["code"], "save_invalid")
        self.assertEqual(self.notes(gate), ["not_saved", "saved_earlier"])

    def test_an_answer_belongs_to_its_request_whichever_comes_first(self):
        # The first save is held by the card; a second, refused as soon as it is read, is answered
        # before it. The game asked for the second last, so the session's progress is not saved,
        # though the last answer to come is a confirmation.
        gate = self.gate(hold=True)
        answers = {}
        first = threading.Thread(target=lambda: answers.update(first=ask(gate.path, save_line({"n": 1}))))
        first.start()
        self.assertTrue(gate.wait_saving(PATIENCE))
        self.assertEqual(ask(gate.path, save_line({"n": 2}, schema=0))["error"]["code"], "save_invalid")
        gate.release()
        first.join()
        self.assertTrue(answers["first"]["ok"])
        self.assertEqual([save["ok"] for save in gate.saves], [False, True])      # the order answers came in
        self.assertEqual(self.notes(gate), ["not_saved", "saved_earlier"])

    def test_a_request_answered_busy_is_not_counted(self):
        gate = self.gate(hold=True)
        answers = {}
        first = threading.Thread(target=lambda: answers.update(first=ask(gate.path, save_line({"n": 1}))))
        first.start()
        self.assertTrue(gate.wait_saving(PATIENCE))
        self.assertEqual(ask(gate.path, save_line({"n": 2}))["error"]["code"], "save_busy")
        gate.release()
        first.join()
        self.assertEqual(self.notes(gate), ["saved"])

    def test_a_refusal_after_the_session_cannot_change_its_outcome(self):
        # The launcher answers no_session to a request once the session is over and keeps it out of the
        # session's result: it is in the record of answers, and decides no note.
        for earlier in (False, True):
            with self.subTest(earlier_save=earlier):
                gate = self.gate()
                if earlier:
                    self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])
                gate.end_session()
                self.assertEqual(ask(gate.path, save_line({"n": 2}))["error"]["code"], "no_session")
                self.assertEqual(gate.saves[-1], {"ok": False, "code": "no_session"})
                self.assertEqual(self.notes(gate), ["saved"] if earlier else ["no_save_asked"])

    def test_a_request_still_being_checked_is_no_write_sent(self):
        # Read while the service checks a second request, before the card is asked: nothing was sent, so
        # nothing is unanswered, and the session's last save is the first.
        gate = self.gate()
        self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])
        seen = []
        take = gate._take_fault

        def while_checking(codes):
            if codes is sim.LAUNCHER_FAULTS:
                seen.append(sim.saving_notes(NO_SAVE, gate.asked()))
            return take(codes)

        gate._take_fault = while_checking
        self.assertTrue(ask(gate.path, save_line({"n": 2}))["ok"])
        self.assertEqual(seen, [["saved"]])
        self.assertEqual(self.notes(gate), ["saved"])

    def test_a_save_the_card_never_answered_reads_unconfirmed(self):
        card = self.card()
        gate = self.gate(card)
        self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])
        stuck = threading.Event()
        self.addCleanup(gate.wait_idle, PATIENCE)           # then the write ends before the card's folder goes
        self.addCleanup(stuck.set)
        written = card.write
        card.write = lambda *args, **options: (stuck.wait(), written(*args, **options))[1]
        threading.Thread(target=ask, args=(gate.path, save_line({"n": 2})), daemon=True).start()
        self.assertTrue(gate.wait_saving(PATIENCE))
        self.assertEqual(self.notes(gate), ["save_unconfirmed", "saved_earlier"])

    def test_what_was_restored_is_noted_first(self):
        for restore, note in (({"present": True, "copied": True, "recovered": True, "bytes": 1}, "restored_previous"),
                              ({"present": True, "copied": False, "error": {"code": "save_other_generation"}},
                               "save_other_generation")):
            with self.subTest(note=note):
                self.assertEqual(sim.saving_notes(restore, []), [note, "no_save_asked"])


class Stages(Scratch):
    """The steps of a session the simulator takes and so can tell, apart from
    what the game says of itself."""

    def game(self, body: str):
        entry = self.scratch / "entry"
        entry.write_text(f"#!{sys.executable}\nimport os, signal, sys\n{body}")
        entry.chmod(0o755)
        return entry

    def session(self, entry, **options):
        return sim.run_session(entry, self.card(), "linux-arm64-v0", root=self.scratch, timeout=PATIENCE,
                               log=lambda line: None, **options)

    def test_the_stages_the_simulator_takes_are_noted_in_order(self):
        record = self.session(self.game("sys.exit(0)\n"))
        self.assertEqual(list(record["stages"]), ["staged", "running", "result"])
        seconds = list(record["stages"].values())
        self.assertEqual(seconds, sorted(seconds))
        self.assertIsNone(record["ready"])                  # the game never said it
        self.assertEqual(record["notes"], ["no_save_asked"])

    def test_the_game_s_word_is_kept_apart_and_is_no_picture(self):
        entry = self.game("signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
                          f"open(os.environ[{sim.READY_VARIABLE!r}], 'w').close()\n"
                          "while True:\n    signal.pause()\n")
        record = self.session(entry, stop_when="ready")
        self.assertLessEqual(record["stages"]["running"], record["ready"])
        self.assertLessEqual(record["ready"], record["stages"]["result"])
        self.assertNotIn("first_image", record["stages"])
        self.assertFalse(record["first_image"]["seen"])
        self.assertTrue(record["first_image"]["why"])
        self.assertIn("said it was ready", sim.describe(record))

    def test_an_end_after_a_stop_is_told_from_a_failure_of_the_game_s_own(self):
        # Three things kept apart: whether the end was asked for (`stop`), what the process did (`result` and its
        # status, as it was) and, from both, whether a status other than 0 was the game failing by itself. 70 is
        # the MUN build of Godot's forced end (engines/godot/README.md, "How a game ends"); any status other than
        # 0 is read the same way, and none is ever taken for a clean end.
        ready = f"open(os.environ[{sim.READY_VARIABLE!r}], 'w').close()\n"
        answered = self.session(self.game("signal.signal(signal.SIGTERM, lambda *_: os._exit(70))\n" + ready +
                                          "while True:\n    signal.pause()\n"), stop_when="ready")
        self.assertEqual((answered["result"], answered["exit_code"]), ("failed", 70))
        self.assertTrue(answered["stop"]["requested"])
        self.assertFalse(answered["stop"]["killed"])
        self.assertIn("that status came after the stop it was asked for, not by itself", sim.describe(answered))
        self.assertNotIn("no stop was asked", sim.describe(answered))
        alone = self.session(self.game("sys.exit(70)\n"))
        self.assertEqual((alone["result"], alone["exit_code"], alone["stop"]), ("failed", 70, {"requested": False}))
        self.assertIn("game failed (exit code 70) after", sim.describe(alone))
        self.assertIn(", by itself: no stop was asked", sim.describe(alone))
        self.assertNotIn("after the stop", sim.describe(alone))
        clean = self.session(self.game("signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n" + ready +
                                       "while True:\n    signal.pause()\n"), stop_when="ready")
        self.assertEqual(clean["result"], "exited")
        self.assertNotIn("after the stop", sim.describe(clean))
        self.assertNotIn("by itself", sim.describe(clean))

    def test_a_session_s_saves_are_noted_as_a_console_would(self):
        entry = self.game("import socket, json\n"
                          "s = socket.socket(socket.AF_UNIX); s.connect(os.environ['MUN_SAVE_SOCKET'])\n"
                          "s.sendall((json.dumps({'type': 'save', 'schema': 1, 'data': {'n': 1}}) + '\\n').encode())\n"
                          "assert json.loads(s.makefile().readline())['ok']\n")
        record = self.session(entry)
        self.assertEqual(record["notes"], ["saved"])
        self.assertIn("notes: saved", sim.describe(record))
        again = self.session(self.game("sys.exit(0)\n"))
        self.assertEqual(again["notes"], ["no_save_asked"])
        self.assertEqual(json.loads((self.scratch / "card" / "saves" / "mun.test" / "save.json").read_bytes())
                         ["payload"], {"n": 1})


if __name__ == "__main__":
    unittest.main()
