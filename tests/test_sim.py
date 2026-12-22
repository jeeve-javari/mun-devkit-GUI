# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The simulator's save service against the console's contract (MUN OS
docs/saves.md): what a request must be, what each refusal says, what the
card holds afterwards, and what a session is handed back."""

import errno
import json
import os
import re
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

from support import MUN_OS, PATIENCE, ROOT, SAVES, Scratch, ask, attended, connect, save_line

from mdk import new, sim
from mdk.errors import MdkError


class SessionOptions(Scratch):
    def test_structured_and_positional_launch_give_the_same_game_environment(self):
        probe = self.scratch / "probe"
        probe.write_text('#!/bin/sh\n[ "$MUN_DISPLAY_MODE" = 1280x720 ] && [ "$PROBE" = yes ] && '
                         '[ -f "$MUN_CONTENT_DIR/asset" ] && [ "$MUN_CARD_ID" = mun.test ]\n')
        (self.scratch / "asset").write_text("sample")
        profile = "linux-arm64-gl-v0"
        card = self.card()
        old = sim.run_session(probe, card, profile, self.scratch, "1280x720", {"PROBE": "yes"},
                              False, None, PATIENCE, root=self.scratch)
        launch = sim.Launch(probe, profile, content=self.scratch, display="1280x720",
                            extra_env={"PROBE": "yes"}, root=self.scratch)
        new = sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE))
        for result in (old, new):
            self.assertEqual(result["result"], "exited")
            self.assertFalse(result["stop"]["requested"])
            self.assertEqual(result["saves"], [])


class FreshCard(Scratch):
    """`mdk sim --fresh` on a project whose simulated card holds a save and
    its previous copy: the save is given up for a session that begins, and
    for no other reason."""

    GAME = "import os, sys\nsys.exit(0)\n"

    def setUp(self):
        super().setUp()
        self.project = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS)
        self.entry = self.project / "build" / "star-well"
        self.entry.parent.mkdir()
        self.entry.write_text(f"#!{sys.executable}\n{self.GAME}")
        self.entry.chmod(0o755)
        self.card_folder = self.project / "build" / "sim-card"
        card = sim.SimCard(self.card_folder, "game.starwell", "0.1.0", SAVES)
        gate = sim.SaveGate(self.scratch / "save.sock", card, "searlier")
        for count in (2, 3):
            self.assertTrue(ask(gate.path, save_line({"count": count}))["ok"])
        gate.close()
        self.held = self.holds()
        self.assertEqual(sorted(Path(name).name for name in self.held), ["save.json", "save.json.prev"])

    def holds(self):
        return {str(path.relative_to(self.card_folder)): path.read_bytes()
                for path in self.card_folder.rglob("*") if path.is_file()}

    def sim(self, *options):
        """`mdk sim --json` with `options`: its status, its record if it gave one, and what it said."""
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--mun-os", str(MUN_OS),
             "--json", "--timeout", str(PATIENCE), *options], capture_output=True, text=True, timeout=600)
        return done.returncode, (json.loads(done.stdout) if done.stdout.strip() else None), done.stderr

    def test_a_session_that_is_refused_keeps_the_save(self):
        # Each of these is refused before any game runs (status 1). The profile of a native project has no
        # display server, so the two display options cannot be served.
        refused = {"E-ARGUMENT": [["--env", "MISSING_VALUE"]], "E-FAULT": [["--fail", "not-a-code"]],
                   "E-SIM-DISPLAY": [["--lose-display"]], "E-SIM-SCREENSHOT": [["--screenshot", "demo.png"]]}
        for code, cases in refused.items():
            for options in cases:
                with self.subTest(options=options):
                    status, record, errors = self.sim("--fresh", *options)
                    self.assertEqual((status, record), (1, None))
                    self.assertIn(code, errors)
                    self.assertEqual(self.holds(), self.held)
                    self.assertEqual(sorted(path.name for path in self.card_folder.parent.iterdir()),
                                     ["sim-card", "star-well"])

    def of_the_session(self):
        """The variables a console sets for a game, as MUN OS's own page lists them."""
        page = (MUN_OS / "docs" / "runtime.md").read_text(encoding="utf-8")
        named = set()
        for row in page.splitlines():
            first = row.split("|")[1] if row.startswith("| `") else ""
            named.update(name for name in re.findall(r"`([A-Z][A-Z_]*)`", first) if name == "HOME" or name[:4] == "MUN_")
        self.assertTrue({"MUN_CARD_ID", "MUN_SESSION", "MUN_SAVE_SOCKET", "HOME"} <= named, named)
        return named

    def test_a_variable_of_the_session_s_own_is_not_the_run_s_to_set(self):
        """Every variable MUN OS says a console sets, the simulator's own
        ready file, and one this kind of session leaves absent: asked for
        with --env, each ends the run before the save is touched (--fresh
        would have given it up) and before any game starts."""
        started = self.scratch / "started"
        self.entry.write_text(f"#!{sys.executable}\nopen({str(started)!r}, 'w').close()\n")
        # MUN_LANGUAGE, LANG and LANGUAGE: the console's language, told by MUN OS only after this devkit's pin.
        for name in sorted(self.of_the_session() | {"MUN_DISPLAY_SOCKET", "MUN_LANGUAGE", "LANG", "LANGUAGE",
                                                    sim.READY_VARIABLE}):
            for value in ("mine", ""):
                with self.subTest(name=name, value=value):
                    status, record, errors = self.sim("--fresh", "--env", f"{name}={value}", "--env", "MINE=1")
                    self.assertEqual((status, record), (1, None), errors)
                    # The menu's variable has had its own, older refusal, which names the option to use.
                    self.assertIn("E-SIM-MENU" if name == "MUN_MENU_ENTRY" else "E-SIM-ENV", errors)
                    self.assertIn(name, errors)
                    self.assertFalse(started.exists())
                    self.assertEqual(self.holds(), self.held)
        card = sim.SimCard(self.card_folder, "game.starwell", "0.1.0", SAVES)
        for name in ("HOME", "MUN_MENU_ENTRY", "MUN_DISPLAY_SOCKET", "MUN_LANGUAGE", "LANG"):   # asked of the simulator directly
            launch = sim.Launch(self.entry, "linux-arm64-gl-v0", root=self.scratch, extra_env={name: "x"})
            with self.subTest(direct=name), self.assertRaises(MdkError) as failed:
                sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE), log=lambda line: None, fresh=True)
            self.assertEqual(failed.exception.code, "E-SIM-ENV")
            self.assertEqual(self.holds(), self.held)
        self.assertFalse(started.exists())

    def test_a_game_s_own_variables_reach_it_whatever_their_names(self):
        """--env is for the game's variables, and a name that begins like
        the session's is still the game's. What the session sets is what
        the session chose, with the run's variables beside it."""
        told = self.scratch / "told"
        own = {"MUN_HELLO_SCRIPT": "up quit", "MUN_HELLO_HEADLESS": "1", "MUN_CARD_IDS": "two", "HOMEWORK": "",
               "SDL_VIDEODRIVER": "offscreen"}
        self.entry.write_text(f"#!{sys.executable}\nimport json, os\n"
                              f"json.dump(dict(os.environ), open({str(told)!r}, 'w'))\n")
        status, record, errors = self.sim(*(part for name, value in own.items() for part in ("--env", f"{name}={value}")))
        self.assertEqual((status, record["result"]), (0, "exited"), errors)
        seen = json.loads(told.read_text())
        self.assertEqual({name: seen.get(name) for name in own}, own)
        self.assertEqual((seen["MUN_CARD_ID"], seen["MUN_SESSION"]), ("game.starwell", record["session"]))
        self.assertEqual(Path(seen["MUN_SAVE_SOCKET"]).name, "save.sock")
        self.assertNotIn("MUN_MENU_ENTRY", seen)
        self.assertNotIn("MUN_DISPLAY_SOCKET", seen)

    def test_a_project_that_is_not_built_keeps_the_save(self):
        self.entry.unlink()
        status, record, errors = self.sim("--fresh")
        self.assertEqual((status, record), (1, None))
        self.assertIn("E-ENTRY", errors)
        self.assertEqual(self.holds(), self.held)

    def test_a_game_that_cannot_be_started_keeps_the_save(self):
        self.entry.write_bytes(b"\x00not a program this computer runs\n")
        status, record, errors = self.sim("--fresh")
        self.assertEqual((status, record), (1, None))
        self.assertIn("E-HOST-ARCH", errors)
        self.assertEqual(self.holds(), self.held)
        self.assertEqual(sorted(path.name for path in self.card_folder.parent.iterdir()), ["sim-card", "star-well"])

    def test_a_save_that_cannot_be_set_aside_is_an_error_of_mdk_and_stays(self):
        card = sim.SimCard(self.card_folder, "game.starwell", "0.1.0", SAVES)
        rename = os.rename

        def refuses_the_card(source, target, *rest, **named):
            if Path(source) == self.card_folder:
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
            return rename(source, target, *rest, **named)

        launch = sim.Launch(self.entry, "linux-arm64-gl-v0", root=self.scratch)
        with mock.patch.object(os, "rename", refuses_the_card), self.assertRaises(MdkError) as failed:
            sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE), log=lambda line: None, fresh=True)
        self.assertEqual(failed.exception.code, "E-SIM-FRESH")
        self.assertIn(os.strerror(errno.EACCES), failed.exception.message)
        self.assertTrue(failed.exception.remedy)
        self.assertEqual(self.holds(), self.held)
        # A control: the same call, unhindered, starts from no save.
        record = sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE), log=lambda line: None, fresh=True)
        self.assertEqual((record["result"], record["restore"]), ("exited", {"present": False}))

    def test_a_temporary_folder_too_long_for_a_socket_is_an_error_of_mdk_and_the_save_stays(self):
        """The session's save socket is made under the temporary folder, and
        a UNIX socket's path has a limit of about a hundred bytes. A folder
        past it is the developer's setting to change: said as an error with
        what to do, never as a traceback, and before the game is started."""
        long = self.scratch / ("t" * 120)
        long.mkdir()
        for options in ((), ("--fresh",)):
            done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
                [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--mun-os", str(MUN_OS),
                 "--json", "--timeout", str(PATIENCE), *options],
                capture_output=True, text=True, timeout=600, env=dict(os.environ, TMPDIR=str(long)))
            with self.subTest(options=options):
                self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
                self.assertIn("E-SIM-TEMPORARY", done.stderr)
                self.assertIn("100 bytes", done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(self.holds(), self.held)
                self.assertEqual(list(long.iterdir()), [])

    def test_a_socket_the_system_refuses_is_not_blamed_on_the_folder_s_length(self):
        """A refusal by the system (no permission here) names its cause and
        asks for a folder where a socket may be made: a shorter path would
        change nothing. The save stays as it was."""
        card = sim.SimCard(self.card_folder, "game.starwell", "0.1.0", SAVES)
        launch = sim.Launch(self.entry, "linux-arm64-gl-v0", root=self.scratch)
        refused = PermissionError(errno.EPERM, os.strerror(errno.EPERM))
        with mock.patch.object(sim, "SaveGate", side_effect=refused), self.assertRaises(MdkError) as failed:
            sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE), log=lambda line: None)
        self.assertEqual(failed.exception.code, "E-SIM-TEMPORARY")
        self.assertIn(os.strerror(errno.EPERM), failed.exception.message)
        self.assertIn("may make a UNIX socket", failed.exception.remedy)
        self.assertNotIn("100 bytes", failed.exception.remedy)
        self.assertEqual(self.holds(), self.held)

    def test_a_session_that_begins_starts_from_no_save_and_the_earlier_one_is_gone(self):
        status, record, _ = self.sim("--fresh")
        self.assertEqual((status, record["restore"]), (0, {"present": False}))
        self.assertEqual(self.holds(), {})
        self.assertEqual(sorted(path.name for path in self.card_folder.parent.iterdir()), ["star-well"])

    def test_a_game_that_fails_after_starting_fresh_has_still_started_fresh(self):
        self.entry.write_text(f"#!{sys.executable}\nimport sys\nsys.exit(7)\n")
        status, record, _ = self.sim("--fresh")
        self.assertEqual((status, record["result"], record["restore"]), (3, "failed", {"present": False}))
        self.assertEqual(self.holds(), {})

    def test_without_fresh_the_save_is_handed_to_the_game_and_stays(self):
        status, record, _ = self.sim()
        self.assertEqual((status, record["restore"]["copied"], record["restore"]["recovered"]), (0, True, False))
        self.assertEqual(self.holds(), self.held)
        status, _, errors = self.sim("--lose-display")                           # and a refusal changes nothing either
        self.assertEqual(status, 1)
        self.assertEqual(self.holds(), self.held)
class Sound(Scratch):
    """A computer with no sound card gives the session a silent device; one with a card is left alone."""

    SAYS = '#!/bin/sh\nprintf "%s" "${ALSA_CONFIG_PATH:-unset}" > "$TOLD"\n[ -z "$ALSA_CONFIG_PATH" ] || cat "$ALSA_CONFIG_PATH" >> "$TOLD"\n'

    def session(self, cards, **environment):
        probe = self.scratch / "probe"
        probe.write_text(self.SAYS)
        told = self.scratch / "told"
        with mock.patch.object(sim, "SOUND_CARDS", cards):
            record = sim.simulate(
                self.card(),
                sim.Launch(probe, "linux-arm64-gl-v0", extra_env={"TOLD": str(told), **environment}, root=self.scratch),
                sim.StopPolicy(timeout=PATIENCE),
            )
        self.assertEqual(record["result"], "exited")
        return record, told.read_text()

    def test_with_no_sound_card_the_default_device_is_a_silent_one_and_the_record_says_so(self):
        for case, cards in (("no such file", self.scratch / "none"), ("an empty list", self.scratch / "cards")):
            with self.subTest(case=case):
                (self.scratch / "cards").write_text("--- no soundcards ---\n")
                record, told = self.session(cards)
                self.assertIn("pcm.!default { type null }", told)
                self.assertEqual(record["sound"]["device"], "silent")
                self.assertIn("silent device", sim.describe(record))

    def test_with_a_sound_card_nothing_is_changed(self):
        (self.scratch / "cards").write_text(" 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n")
        record, told = self.session(self.scratch / "cards")
        self.assertEqual(told, "unset")
        self.assertNotIn("sound", record)
        self.assertNotIn("sound", sim.describe(record))

    def test_what_the_run_asks_for_wins(self):
        _, told = self.session(self.scratch / "none", ALSA_CONFIG_PATH="/dev/null")
        self.assertEqual(told, "/dev/null")

    # What the game is given besides the device: who OpenAL Soft is to ask, and a runtime folder and whose it is.
    ALSO = ('#!/bin/sh\nprintf "%s\\n%s\\n" "${ALSOFT_DRIVERS:-unset}" "${XDG_RUNTIME_DIR:-unset}" > "$TOLD"\n'
            '[ -z "$XDG_RUNTIME_DIR" ] || ls -ld "$XDG_RUNTIME_DIR" | cut -c1-10 >> "$TOLD"\n')

    def also(self, cards, **launch):
        probe = self.scratch / "probe"
        probe.write_text(self.ALSO)
        told = self.scratch / "told"
        extra = {"TOLD": str(told), **launch.pop("extra_env", {})}
        with mock.patch.object(sim, "SOUND_CARDS", cards):
            record = sim.simulate(self.card(), sim.Launch(probe, "linux-arm64-gl-v0", extra_env=extra, root=self.scratch,
                                                          **launch), sim.StopPolicy(timeout=PATIENCE))
        self.assertEqual(record["result"], "exited")
        return told.read_text().splitlines()

    def test_the_silent_session_asks_openal_for_alsa_and_has_a_runtime_folder_of_its_own(self):
        drivers, runtime, mode = self.also(self.scratch / "none")
        self.assertEqual((drivers, mode), ("alsa", "drwx------"))
        self.assertTrue(runtime.startswith(str(self.scratch)))              # the session's own, gone with it
        self.assertFalse(Path(runtime).exists())

    def test_with_a_sound_card_neither_is_given(self):
        (self.scratch / "cards").write_text(" 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n")
        self.assertEqual(self.also(self.scratch / "cards"), ["unset", "unset"])

    def test_what_the_run_or_the_console_s_session_says_of_them_stays(self):
        asked = self.scratch / "asked"
        asked.mkdir(mode=0o750)
        drivers, runtime, mode = self.also(self.scratch / "none",
                                           extra_env={"ALSOFT_DRIVERS": "null", "XDG_RUNTIME_DIR": str(asked)})
        self.assertEqual((drivers, runtime, mode), ("null", str(asked), "drwxr-x---"))
        # The profile's own session names ALSA for OpenAL Soft: with --console-env that is what the game has,
        # card or no card.
        named = sim.profile_record("linux-arm64-gl-v0")["session"]["environment"]["ALSOFT_DRIVERS"]
        (self.scratch / "cards").write_text(" 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n")
        for cards in (self.scratch / "none", self.scratch / "cards"):
            self.assertEqual(self.also(cards, console_env=True)[0], named)

    def test_a_session_with_a_display_server_has_that_server_s_folder(self):
        class Server:
            runtime = self.scratch / "the server's"

            def environment(self):
                return {"XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": "wayland-0"}

            def alive(self):
                return True

            def stop(self):
                return True

        Server.runtime.mkdir(mode=0o700)
        probe = self.scratch / "probe"
        probe.write_text(self.ALSO)
        told = self.scratch / "told"
        with mock.patch.object(sim, "SOUND_CARDS", self.scratch / "none"), \
                mock.patch.object(sim.display_server, "start", return_value=Server()):
            record = sim.simulate(self.card(), sim.Launch(probe, "linux-arm64-wayland-v0", extra_env={"TOLD": str(told)},
                                                          root=self.scratch), sim.StopPolicy(timeout=PATIENCE))
        self.assertEqual((record["result"], record["sound"]["device"]), ("exited", "silent"))
        self.assertEqual(told.read_text().splitlines()[1], str(Server.runtime))


class SaveRequests(Scratch):
    def test_a_save_is_confirmed_once_the_card_holds_it(self):
        card = self.card()
        gate = self.gate(card)
        answer = ask(gate.path, save_line({"level": 3, "name": "ñandú"}, schema=2))
        self.assertEqual(answer["type"], "saved")
        self.assertTrue(answer["ok"])
        written = (card.directory / "save.json").read_bytes()
        self.assertEqual(answer["bytes"], len(written))
        document = json.loads(written)
        self.assertEqual(document["format"], "mun-save/1")
        self.assertEqual(document["game"], "mun.test")
        self.assertEqual(document["content_version"], "1.0.0")
        self.assertEqual(document["schema"], 2)
        self.assertEqual(document["payload"], {"level": 3, "name": "ñandú"})
        # The console's own rule for an envelope of this card accepts it.
        self.assertIsNone(SAVES.envelope_problem(document, card.info, "mun-save/1"))

    def test_the_previous_save_is_kept_beside_the_new_one(self):
        card = self.card()
        gate = self.gate(card)
        self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])
        first = (card.directory / "save.json").read_bytes()
        self.assertTrue(ask(gate.path, save_line({"n": 2}))["ok"])
        self.assertEqual((card.directory / "save.json.prev").read_bytes(), first)
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"n": 2})
        self.assertFalse((card.directory / "save.json.tmp").exists())

    def test_requests_the_console_refuses_as_invalid(self):
        gate = self.gate()
        for line in (save_line({"n": 1}, schema=0), save_line({"n": 1}, schema="1"), save_line({"n": 1}, schema=True),
                     save_line({"n": 1}, schema=1.5), save_line([1, 2]), save_line("text"), save_line(None),
                     save_line({"n": 1}, kind="store"), b'{"schema":1,"data":{}}\n', b'{"type":"save","schema":1}\n'):
            answer = ask(gate.path, line)
            self.assertEqual((answer["ok"], answer["error"]["code"]), (False, "save_invalid"), line)
            self.assertTrue(answer["error"]["message"])
        self.assertFalse((self.scratch / "card" / "saves").exists())

    def test_a_payload_over_64_kib_is_refused(self):
        gate = self.gate()
        answer = ask(gate.path, save_line({"blob": "x" * 65536}))
        self.assertEqual(answer["error"]["code"], "save_too_large")
        # Just under: {"blob":"…"} is 11 bytes of framing.
        self.assertTrue(ask(gate.path, save_line({"blob": "x" * (65536 - 11)}))["ok"])

    def test_the_bound_counts_utf8_however_the_line_spells_it(self):
        # 30,000 two-byte characters are 60 KiB as UTF-8: inside the bound,
        # whether the line carries them as themselves or as \\uXXXX escapes
        # (then 180 KiB of line). 33,000 are 66 KiB: over it either way.
        card = self.card()
        gate = self.gate(card)
        for escaped in (False, True):
            line = (json.dumps({"type": "save", "schema": 1, "data": {"t": "ñ" * 30000}}, ensure_ascii=escaped)
                    + "\n").encode("utf-8")
            self.assertTrue(ask(gate.path, line)["ok"], f"escaped={escaped}")
            line = (json.dumps({"type": "save", "schema": 1, "data": {"t": "ñ" * 33000}}, ensure_ascii=escaped)
                    + "\n").encode("utf-8")
            self.assertEqual(ask(gate.path, line)["error"]["code"], "save_too_large", f"escaped={escaped}")
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"t": "ñ" * 30000})

    def test_text_that_utf8_cannot_carry_is_no_save(self):
        gate = self.gate()
        answer = ask(gate.path, b'{"type":"save","schema":1,"data":{"t":"\\ud800"}}\n')
        self.assertEqual((answer["error"]["code"], answer["error"]["message"]),
                         ("save_invalid", "La partida contiene texto que no se puede guardar"))

    def test_a_save_the_console_confirms_is_one_it_reads_back_whole(self):
        # Many small values: compact they fit the payload's bound; spaced out
        # on the card they are half as long again, inside the file's bound.
        card = self.card()
        gate = self.gate(card)
        data = {"v": [0] * 32000}
        self.assertLessEqual(len(json.dumps(data, separators=(",", ":"))), sim.SAVE_MAX_BYTES)
        answer = ask(gate.path, save_line(data))
        _, limit = SAVES.save_bounds(card.info)
        if answer["ok"]:
            self.assertLessEqual(answer["bytes"], limit)
            restored = self.scratch / "restored.json"
            self.assertTrue(card.restore(restored)["copied"])
            self.assertEqual(json.loads(restored.read_bytes())["payload"], data)
        else:   # an earlier console's file bound was tighter than its payload bound
            self.assertEqual(answer["error"]["code"], "save_too_large")
            self.assertFalse((card.directory / "save.json").exists())

    def test_one_save_at_a_time(self):
        card = self.card()
        gate = self.gate(card, hold=True)                   # the card keeps the first save unanswered
        answers = {}
        first = threading.Thread(target=lambda: answers.update(first=ask(gate.path, save_line({"n": 1}))))
        first.start()
        self.assertTrue(gate.wait_saving(PATIENCE))
        second = ask(gate.path, save_line({"n": 2}))
        self.assertEqual(second["error"]["code"], "save_busy")
        self.assertFalse((card.directory / "save.json").exists())
        gate.release()
        first.join()
        self.assertTrue(answers["first"]["ok"])
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"n": 1})
        self.assertTrue(ask(gate.path, save_line({"n": 3}))["ok"])          # free again afterwards

    def test_a_line_that_is_not_a_json_object_gets_no_answer(self):
        gate = self.gate()
        for line in (b"not json\n", b"[1,2,3]\n", b'"save"\n', b"\n"):
            connection = connect(self, gate.path)
            connection.sendall(line)
            self.assertIsNone(attended(gate, connection), line)
        self.assertEqual({save["code"] for save in gate.saves}, {"save_invalid"})     # the markers alone

    def test_a_line_over_the_limit_is_answered_and_the_connection_closed(self):
        gate = self.gate()
        for line in (b"x" * (sim.SAVE_LINE_MAX + 70000),                    # never finished
                     b'{"type":"save","schema":1,"data":{"t":"' + b"x" * sim.SAVE_LINE_MAX + b'"}}\n'):
            answer = ask(gate.path, line)
            self.assertEqual((answer["ok"], answer["error"]["code"]), (False, "save_too_large"))
        self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])          # the service goes on

    def test_a_line_nested_too_deep_gets_no_answer(self):
        gate = self.gate()
        deep = b'{"type":"save","schema":1,"data":{"a":' + b"[" * 64 + b"]" * 64 + b"}}\n"
        connection = connect(self, gate.path)
        connection.sendall(deep)
        self.assertIsNone(attended(gate, connection))
        fits = b'{"type":"save","schema":1,"data":{"a":' + b"[" * 62 + b"]" * 62 + b"}}\n"
        self.assertTrue(ask(gate.path, fits)["ok"])

    def test_a_connection_that_asks_nothing_is_closed(self):
        now = [0.0]                                         # the service's clock, moved by hand
        gate = self.gate(clock=lambda: now[0])
        silent, unfinished = connect(self, gate.path), connect(self, gate.path)
        unfinished.sendall(b'{"type":"save"')
        self.assertIsNone(attended(gate, silent))           # held open while its time lasts
        self.assertIsNone(attended(gate, unfinished))
        now[0] = sim.SAVE_REQUEST_TIMEOUT - 1
        self.assertIsNone(attended(gate, silent))
        now[0] = sim.SAVE_REQUEST_TIMEOUT + 1
        for connection in (silent, unfinished):
            self.assertEqual(connection.recv(64), b"")      # closed, without an answer
        self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])

    def test_one_request_per_connection(self):
        card = self.card()
        gate = self.gate(card)
        answer = ask(gate.path, save_line({"n": 1}) + save_line({"n": 2}))
        self.assertTrue(answer["ok"])
        # Once the service has attended a later request, the second line has
        # been read: it made no save.
        ask(gate.path, save_line({}, schema=0))
        gate.wait_idle()
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"n": 1})
        self.assertEqual([save.get("code", "ok") for save in gate.saves], ["ok", "save_invalid"])

    def test_a_session_ending_during_validation_cannot_admit_a_new_write(self):
        card = self.card()
        self.assertTrue(card.write("searlier", 1, {"n": 1})["ok"])
        gate = self.gate(card)
        validate = gate._take_fault

        def end_during_validation(codes):
            answer = validate(codes)
            if codes is sim.LAUNCHER_FAULTS:
                gate.end_session()
            return answer

        replies = []
        with mock.patch.object(gate, "_take_fault", side_effect=end_during_validation):
            gate.request({"type": "save", "schema": 1, "data": {"n": 2}}, replies.append)
        self.assertTrue(gate.wait_idle(PATIENCE))
        self.assertEqual(gate.saves, [{"ok": False, "code": "no_session"}])
        self.assertEqual([reply["error"]["code"] for reply in replies], ["no_session"])
        self.assertEqual(json.loads(card.offered()[1])["payload"], {"n": 1})

    def test_the_session_records_a_request_refused_during_socket_shutdown(self):
        game = self.scratch / "game"
        game.write_text("#!/bin/sh\nexit 0\n")
        close = sim.SaveGate.close

        def close_with_pending_request(gate):
            gate.request({"type": "save", "schema": 1, "data": {"n": 2}}, lambda reply: None)
            close(gate)

        with mock.patch.object(sim.SaveGate, "close", close_with_pending_request):
            result = sim.simulate(self.card(), sim.Launch(game, "linux-arm64-v0", root=self.scratch),
                                  sim.StopPolicy(timeout=PATIENCE), log=lambda line: None)
        self.assertEqual(result["saves"], [{"ok": False, "code": "no_session"}])
        self.assertEqual((result["save_service"], sim.status(result)), ({"stopped": True}, 0))

    def test_a_save_service_not_seen_to_stop_leaves_a_run_not_to_trust(self):
        # The thread that reads requests is held where it could still be answering one when the
        # session closes it, and the bound it is given to stop is none: what it might still have
        # recorded is not known, and the run says so.
        game = self.scratch / "game"
        game.write_text("#!/bin/sh\nexit 0\n")
        reading = threading.Event()
        self.addCleanup(reading.set)
        with mock.patch.object(sim.SaveGate, "_serve", lambda gate: reading.wait()), \
                mock.patch.object(sim, "SAVE_SERVICE_BOUND", 0.0):
            record = sim.simulate(self.card(), sim.Launch(game, "linux-arm64-v0", root=self.scratch),
                                  sim.StopPolicy(timeout=PATIENCE), log=lambda line: None)
        self.assertEqual((record["result"], record["save_service"]), ("exited", {"stopped": False}))
        self.assertEqual(sim.status(record), 4)
        self.assertEqual(sim.status({**record, "result": "failed", "exit_code": 1}), 3)
        self.assertIn("E-SIM-SAVE-SERVICE", sim.describe(record))

    def test_no_save_once_the_session_has_ended(self):
        card = self.card()
        gate = self.gate(card)
        gate.end_session()
        self.assertEqual(ask(gate.path, save_line({"n": 1}))["error"]["code"], "no_session")
        self.assertFalse(card.directory.exists())

    def test_an_answer_that_arrives_after_the_session_is_not_delivered(self):
        card = self.card()
        gate = self.gate(card, hold=True)
        answers = {}
        asking = threading.Thread(target=lambda: answers.update(got=ask(gate.path, save_line({"n": 1}))))
        asking.start()
        self.assertTrue(gate.wait_saving(PATIENCE))
        gate.end_session()
        gate.wait_idle()
        # The write itself was already under way and completes on the card.
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"n": 1})
        self.assertEqual(gate.saves, [{"ok": True, "bytes": (card.directory / "save.json").stat().st_size}])
        gate.close()                                        # the socket goes with the session
        asking.join()
        self.assertEqual(answers["got"], "")                # closed: the answer was never sent

    def test_a_card_s_delay_ends_with_the_session(self):
        # The delay a person asks for to see a slow card. An hour: nothing
        # here waits for it, and the session's end does not either.
        card = self.card()
        gate = self.gate(card, save_delay=3600.0)
        asking = threading.Thread(target=lambda: ask(gate.path, save_line({"n": 1})))
        asking.start()
        self.assertTrue(gate.wait_saving(PATIENCE))
        self.assertFalse((card.directory / "save.json").exists())
        gate.end_session()
        gate.wait_idle()
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"n": 1})
        gate.close()
        asking.join()


class Faults(Scratch):
    def test_every_fault_is_answered_with_its_code_and_the_console_s_sentence(self):
        for code, sentence in sim.ANSWERED_FAULTS.items():
            with self.subTest(code=code):
                card = sim.SimCard(self.scratch / f"card-{code}", "mun.test", "1.0.0", SAVES)
                gate = sim.SaveGate(self.scratch / f"{code}.sock", card, "stest", fail={code: -1})
                self.addCleanup(gate.close)
                answer = ask(gate.path, save_line({"n": 1}))
                self.assertEqual((answer["ok"], answer["error"]["code"], answer["error"]["message"]),
                                 (False, code, sentence))
                self.assertFalse((card.directory / "save.json").exists())

    def test_a_failed_save_leaves_the_previous_one_intact(self):
        card = self.card()
        gate = self.gate(card)
        self.assertTrue(ask(gate.path, save_line({"n": 1}))["ok"])
        before = (card.directory / "save.json").read_bytes()
        gate.fail["no_space"] = 1
        self.assertEqual(ask(gate.path, save_line({"n": 2}))["error"]["code"], "no_space")
        self.assertEqual((card.directory / "save.json").read_bytes(), before)
        self.assertTrue(ask(gate.path, save_line({"n": 3}))["ok"])          # ":1" failed one save only

    def test_a_write_the_card_fails_leaves_the_card_as_it_was(self):
        # The card fails at the rename that would keep the current save as the previous copy: the
        # temporary link made for that rename is this write's own, and goes with it.
        card = self.card()
        self.assertTrue(card.write("s1", 1, {"n": 1})["ok"])
        self.assertTrue(card.write("s2", 1, {"n": 2})["ok"])
        held = {path.name: path.read_bytes() for path in card.directory.iterdir()}
        self.assertEqual(sorted(held), ["save.json", "save.json.prev"])
        with mock.patch.object(sim.os, "replace", side_effect=OSError(errno.EIO, "injected")):
            written = card.write("s3", 1, {"n": 3})
        self.assertEqual((written["ok"], written["error"]["code"]), (False, "sync_failed"))
        self.assertEqual({path.name: path.read_bytes() for path in card.directory.iterdir()}, held)

    def test_a_write_after_one_the_card_failed_holds_the_new_save_and_the_one_before(self):
        # Saves 1 and 2 are on the card; write 3 fails at one rename; write 4 succeeds. Afterwards the
        # card holds save 4 and, as its previous copy, the save that was current when 4 was written:
        # 3 when nothing failed, otherwise 2 (3 never replaced it). Nothing else is left in the folder.
        for fault, previous in ((None, 3), ("save.json.prev", 2), ("save.json", 2)):
            with self.subTest(failed=fault):
                card = sim.SimCard(self.scratch / f"card-{fault}", "mun.test", "1.0.0", SAVES)
                for n in (1, 2):
                    self.assertTrue(card.write(f"s{n}", 1, {"n": n})["ok"])

                def replace(source, target, fault=fault, real=os.replace):
                    if Path(target).name == fault:
                        raise OSError(errno.EIO, "injected")
                    return real(source, target)
                with mock.patch.object(sim.os, "replace", replace):
                    self.assertEqual(card.write("s3", 1, {"n": 3})["ok"], fault is None)
                self.assertTrue(card.write("s4", 1, {"n": 4})["ok"])
                self.assertEqual({path.name: json.loads(path.read_bytes())["payload"]["n"]
                                  for path in card.directory.iterdir()},
                                 {"save.json": 4, "save.json.prev": previous})

    def test_a_writer_that_cannot_start_releases_the_slot_and_preserves_the_card(self):
        card = self.card()
        self.assertTrue(card.write("prior", 1, {"n": 1})["ok"])
        gate = self.gate(card)
        replies = []
        with mock.patch.object(threading.Thread, "start", side_effect=RuntimeError("cannot start writer")):
            gate.request({"type": "save", "schema": 1, "data": {"n": 2}}, replies.append)
        self.assertTrue(gate.wait_idle(0))
        self.assertEqual([reply["error"]["code"] for reply in replies], ["save_failed"])
        self.assertEqual(gate.saves, [{"ok": False, "code": "save_failed"}])
        self.assertEqual(json.loads(card.offered()[1])["payload"], {"n": 1})
        self.assertTrue(ask(gate.path, save_line({"n": 3}))["ok"])
        self.assertEqual(json.loads(card.offered()[1])["payload"], {"n": 3})
        self.assertEqual(len(gate.saves), 2)

    def test_a_save_the_console_could_not_attend_leaves_the_next_one_free(self):
        card = self.card()
        gate = self.gate(card, fail={"save_failed": 1})
        answer = ask(gate.path, save_line({"n": 1}))
        self.assertEqual((answer["ok"], answer["error"]["code"]), (False, "save_failed"))
        self.assertFalse((card.directory / "save.json").exists())      # nothing was written
        self.assertTrue(ask(gate.path, save_line({"n": 2}))["ok"])     # and the session is not left busy
        self.assertEqual(gate.saves, [{"ok": False, "code": "save_failed"},
                                      {"ok": True, "bytes": (card.directory / "save.json").stat().st_size}])

    def test_a_connection_the_console_closes_without_an_answer(self):
        card = self.card()
        gate = self.gate(card, fail={"closed": 1})
        self.assertEqual(ask(gate.path, save_line({"n": 1}), timeout=5.0), "")   # closed, nothing received
        self.assertFalse((card.directory / "save.json").exists())
        self.assertTrue(ask(gate.path, save_line({"n": 2}))["ok"])

    def test_parse_fail(self):
        self.assertEqual(sim.parse_fail(["no_space", "card_removed:2"]), {"no_space": -1, "card_removed": 2})
        self.assertEqual(sim.parse_fail(None), {})
        for bad in (["full"], ["no_space:x"]):
            with self.assertRaises(sim.MdkError):
                sim.parse_fail(bad)


class Restore(Scratch):
    def envelope(self, payload, schema=1, format="mun-save/1", game="mun.test"):
        return (json.dumps({"format": format, "game": game, "content_version": "1.0.0", "schema": schema,
                            "payload": payload}) + "\n").encode("utf-8")

    def test_a_save_nested_too_deep_to_read_is_handed_to_the_game_as_it_is(self):
        # A single-object game is given a save that is not intact, and tells the player itself.
        card = self.card()
        card.directory.mkdir(parents=True)
        deep = b"[" * 5000 + b"0" + b"]" * 5000
        (card.directory / "save.json").write_bytes(deep)
        (card.directory / "save.json.prev").write_bytes(self.envelope({"n": 4}))
        restored = card.restore(self.scratch / "save.json")
        self.assertEqual(restored, {"present": True, "copied": True, "recovered": False, "bytes": len(deep)})
        self.assertEqual((self.scratch / "save.json").read_bytes(), deep)

    def test_no_save_on_the_card(self):
        self.assertEqual(self.card().restore(self.scratch / "save.json"), {"present": False})
        self.assertFalse((self.scratch / "save.json").exists())

    def test_the_current_save_is_copied(self):
        card = self.card()
        card.directory.mkdir(parents=True)
        (card.directory / "save.json").write_bytes(self.envelope({"n": 5}))
        outcome = card.restore(self.scratch / "save.json")
        self.assertEqual((outcome["copied"], outcome["recovered"]), (True, False))
        self.assertEqual(json.loads((self.scratch / "save.json").read_bytes())["payload"], {"n": 5})

    def test_a_missing_save_falls_back_to_the_previous_one_and_says_so(self):
        card = self.card()
        card.directory.mkdir(parents=True)
        (card.directory / "save.json.prev").write_bytes(self.envelope({"n": 4}))
        outcome = card.restore(self.scratch / "save.json")
        self.assertTrue(outcome["recovered"])
        document = json.loads((self.scratch / "save.json").read_bytes())
        self.assertEqual((document["payload"], document["recovered_from"]), ({"n": 4}, "save.json.prev"))

    def test_a_save_of_the_other_naming_generation_is_not_handed_out(self):
        card = self.card()
        card.directory.mkdir(parents=True)
        (card.directory / "save.json").write_bytes(self.envelope({"n": 1}, format="neptune-save/1"))
        outcome = card.restore(self.scratch / "save.json")
        self.assertEqual((outcome["copied"], outcome["error"]["code"]), (False, "save_other_generation"))
        self.assertFalse((self.scratch / "save.json").exists())

    def test_a_save_that_does_not_parse_is_still_handed_to_the_game(self):
        card = self.card()
        card.directory.mkdir(parents=True)
        (card.directory / "save.json").write_bytes(b"{ torn")
        outcome = card.restore(self.scratch / "save.json")
        self.assertTrue(outcome["copied"])
        self.assertEqual((self.scratch / "save.json").read_bytes(), b"{ torn")

    def test_saving_over_a_damaged_save_sets_it_aside_and_never_makes_it_the_previous_copy(self):
        card = self.card()
        card.directory.mkdir(parents=True)
        (card.directory / "save.json").write_bytes(b"{ torn")
        gate = self.gate(card)
        self.assertTrue(ask(gate.path, save_line({"n": 9}))["ok"])
        aside = [path.name for path in card.directory.iterdir() if path.name.startswith("save.json.damaged-")]
        self.assertEqual(len(aside), 1)
        self.assertEqual((card.directory / aside[0]).read_bytes(), b"{ torn")
        self.assertFalse((card.directory / "save.json.prev").exists())
        self.assertEqual(json.loads((card.directory / "save.json").read_bytes())["payload"], {"n": 9})


if __name__ == "__main__":
    unittest.main()


class Sessions(Scratch):
    """A whole session of a small stand-in game: a script the simulator runs
    as it runs a game's entry."""

    def game(self, body: str):
        entry = self.scratch / "entry"
        entry.write_text(f"#!{sys.executable}\nimport os, signal, sys\n{body}")
        entry.chmod(0o755)
        return entry

    def session(self, entry, **options):
        return sim.run_session(entry, self.card(), "linux-arm64-v0", root=self.scratch, timeout=PATIENCE,
                               log=lambda line: None, **options)

    def test_a_game_that_does_not_save_is_stopped_when_it_says_it_is_ready(self):
        # The game installs its handler, then says so with the file; it would
        # wait for ever. No amount of time decides when it is asked to stop.
        entry = self.game("signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
                          f"open(os.environ[{sim.READY_VARIABLE!r}], 'w').close()\n"
                          "while True:\n    signal.pause()\n")
        record = self.session(entry, stop_when="ready")
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False))

    def test_only_a_regular_file_at_the_session_s_own_path_says_ready(self):
        # A folder there, or a file of that name among the game's own, is not the word.
        entry = self.game(f"os.mkdir(os.environ[{sim.READY_VARIABLE!r}])\n"
                          "open(os.path.join(os.environ['HOME'], 'ready'), 'w').close()\n"
                          f"assert not os.environ[{sim.READY_VARIABLE!r}].startswith(os.environ['HOME'] + os.sep)\n"
                          "sys.exit(5)\n")
        record = self.session(entry, stop_when="ready")
        self.assertEqual((record["result"], record["exit_code"]), ("failed", 5))
        self.assertFalse(record["stop"]["requested"])

    def test_what_counts_as_the_word(self):
        # The state itself, with no process whose end could hide the answer.
        ready = sim.STOP_STATES["ready"]
        path = self.scratch / "ready"
        self.assertFalse(ready(None, path))                       # nothing there
        path.mkdir()
        self.assertFalse(ready(None, path))                       # a folder
        path.rmdir()
        (self.scratch / "file").write_text("")
        path.symlink_to(self.scratch / "file")
        self.assertFalse(ready(None, path))                       # a link to a file
        path.unlink()
        path.write_text("")
        self.assertTrue(ready(None, path))                        # a regular file

    def test_a_game_that_never_says_it_is_ready_is_not_stopped(self):
        record = self.session(self.game("sys.exit(4)\n"), stop_when="ready")
        self.assertEqual((record["result"], record["exit_code"]), ("failed", 4))
        self.assertFalse(record["stop"]["requested"])
