# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Directory saves in the simulator against MUN OS's docs/saves.md: what a
session is given back, what its last capture keeps, carries and leaves out,
when a session is over, and what is refused before anything is touched.

Expected bytes are the ones a test wrote itself. Whether a save on the card
is one a console restores is asked of MUN OS's own rule (SAVES), which shares
no code with the simulator's capture."""

import base64
import contextlib
import errno
import json
import os
import shutil
import stat
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import unittest
import zlib
from unittest import mock

from support import MUN_OS, PATIENCE, ROOT, SAVES, Scratch, needs, unavailable

from mdk import container, dirsaves, ended, new, osrepo, project, sim
from mdk.errors import MdkError

DECLARATION = {"directory": ".moon/save", "units": ["*.sav", "*.bin"], "checks": ["zlib", "any"], "max_bytes": 4096}
SETTINGS = ('\n[saves]\ndirectory = ".moon/save"\nunits = ["*.sav", "*.bin"]\nchecks = ["zlib", "any"]\n'
            'max_bytes = 4096\n')


def unit(text: str) -> bytes:
    """A complete `zlib` unit holding `text`."""
    return zlib.compress(text.encode())


def torn(text: str) -> bytes:
    """The same unit cut short, as a write that never finished leaves it."""
    whole = unit(text * 40)
    return whole[:len(whole) // 2]


class Card(Scratch):
    """Sessions of a directory-save game with no process: what is given
    back, what the test leaves in the directory, and one capture."""

    def setUp(self):
        super().setUp()
        self.declared = dirsaves.declared(DECLARATION, osrepo.mun_card(MUN_OS))
        self.folder = self.scratch / "card" / "saves" / "game.moon"
        self.count = 0
        self.said = []

    def new_card(self):
        return sim.SimCard(self.scratch / "card", "game.moon", "0.1.0", SAVES, declared=self.declared)

    def session(self, play=lambda directory: None, capturing=contextlib.nullcontext):
        """One session: (what the game found, the restore record, the capture record). The capture is
        taken inside `capturing()`, for a fault that belongs to it alone."""
        self.count += 1
        kept = dirsaves.DirectorySaves(self.new_card(), self.said.append)
        self.addCleanup(kept.close)
        home = self.scratch / f"home{self.count}"
        home.mkdir()
        restore = kept.prepare(home)
        directory = home / ".moon" / "save"
        found = {path.name: path.read_bytes() for path in directory.iterdir()}
        play(directory)
        with capturing():
            capture = kept.capture(f"s{self.count}")
        kept.close()
        return found, restore, capture

    def on_card(self, name="save.json"):
        """The units of the save on the card, once MUN OS's rule says a console would restore it."""
        document = SAVES.parse_envelope((self.folder / name).read_bytes())
        self.assertIsNone(SAVES.envelope_problem(document, self.new_card().info, "mun-save/1"))
        self.assertEqual((document["payload_kind"], document["schema"]), ("files", SAVES.DIRECTORY_SAVE_SCHEMA))
        return {entry["path"]: base64.b64decode(entry["data"]) for entry in document["payload"]["files"]}

    def first(self):
        def play(directory):
            (directory / "a.sav").write_bytes(unit("A1"))
            (directory / "b.sav").write_bytes(unit("B1"))
        found, restore, capture = self.session(play)
        self.assertEqual((found, restore), ({}, {"state": "none"}))
        self.assertEqual((capture["state"], capture["units"]), ("saved", ["a.sav", "b.sav"]))
        self.assertEqual(self.on_card(), {"a.sav": unit("A1"), "b.sav": unit("B1")})

    def third(self, expected):
        found, restore, capture = self.session()
        self.assertEqual(found, expected)
        self.assertEqual(restore, {"state": "restored", "units": sorted(expected)})
        self.assertEqual(capture["state"], "unchanged")

    def test_a_slot_left_incomplete_keeps_its_last_version_beside_the_other_slots_progress(self):
        self.first()

        def play(directory):
            (directory / "a.sav").write_bytes(torn("A2"))
            (directory / "b.sav").write_bytes(unit("B2"))
        found, restore, capture = self.session(play)
        self.assertEqual(found, {"a.sav": unit("A1"), "b.sav": unit("B1")})
        self.assertEqual(restore, {"state": "restored", "units": ["a.sav", "b.sav"]})
        self.assertEqual(capture["state"], "saved")
        self.assertEqual([item["unit"] for item in capture["carried"]], ["a.sav"])
        self.assertEqual(capture["left_out"], [])
        part = {"directory": ".moon/save", "restore": restore, "capture": capture}
        self.assertEqual(dirsaves.notes(part), ["saved", "slot_kept_previous"])
        self.assertIn("kept from the card: a.sav", "\n".join(dirsaves.describe(part)))
        self.assertEqual(self.on_card(), {"a.sav": unit("A1"), "b.sav": unit("B2")})
        self.third({"a.sav": unit("A1"), "b.sav": unit("B2")})

    def test_a_slot_that_is_gone_keeps_its_last_version(self):
        self.first()

        def play(directory):
            (directory / "a.sav").unlink()
            (directory / "b.sav").write_bytes(unit("B2"))
        _, _, capture = self.session(play)
        self.assertEqual(capture["state"], "saved")
        self.assertEqual(capture["carried"], [{"unit": "a.sav", "reason": "absent from the directory"}])
        self.third({"a.sav": unit("A1"), "b.sav": unit("B2")})

    def test_a_new_file_that_is_incomplete_is_left_out_and_said(self):
        self.first()

        def play(directory):
            (directory / "c.sav").write_bytes(torn("C1"))
            (directory / "b.sav").write_bytes(unit("B2"))
        _, restore, capture = self.session(play)
        self.assertEqual(capture["state"], "saved")
        self.assertEqual([item["unit"] for item in capture["left_out"]], ["c.sav"])
        part = {"directory": ".moon/save", "restore": restore, "capture": capture}
        self.assertEqual(dirsaves.notes(part), ["saved", "slot_left_out"])
        self.assertIn("left out: c.sav", "\n".join(dirsaves.describe(part)))
        self.third({"a.sav": unit("A1"), "b.sav": unit("B2")})

    def test_nothing_is_written_when_nothing_changed_and_no_empty_save_is_made(self):
        found, restore, capture = self.session()
        self.assertEqual((found, restore["state"], capture["state"]), ({}, "none", "nothing"))
        self.assertFalse((self.scratch / "card").exists())
        self.first()
        before = {path.name: (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns)
                  for path in self.folder.iterdir()}
        self.third({"a.sav": unit("A1"), "b.sav": unit("B1")})
        self.assertEqual({path.name: (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns)
                          for path in self.folder.iterdir()}, before)

    def test_the_previous_copy_is_given_back_when_the_save_is_missing_or_not_intact(self):
        self.first()
        self.session(lambda directory: (directory / "b.sav").write_bytes(unit("B2")))
        self.assertEqual(self.on_card("save.json.prev"), {"a.sav": unit("A1"), "b.sav": unit("B1")})
        current = (self.folder / "save.json").read_bytes()
        damaged = current.replace(b'"sha256": "', b'"sha256": "0', 1)      # one unit no longer matches its hash
        self.assertNotEqual(damaged, current)
        for case, change in (("missing", lambda: (self.folder / "save.json").unlink()),
                             ("not intact", lambda: (self.folder / "save.json").write_bytes(damaged))):
            with self.subTest(case=case):
                (self.folder / "save.json").write_bytes(current)
                change()
                found, restore, capture = self.session()
                self.assertEqual(found, {"a.sav": unit("A1"), "b.sav": unit("B1")})
                self.assertEqual(restore, {"state": "recovered", "units": ["a.sav", "b.sav"]})
                self.assertEqual(capture["state"], "unchanged")
                self.assertEqual(dirsaves.notes({"restore": restore, "capture": capture}), ["restored_previous"])

    def test_a_save_nested_too_deep_to_read_falls_back_to_the_previous_copy(self):
        self.first()
        self.session(lambda directory: (directory / "b.sav").write_bytes(unit("B2")))
        # Nested deeper than any reader recurses through: no save, and no reason to stop the session.
        (self.folder / "save.json").write_bytes(b"[" * 5000 + b"0" + b"]" * 5000)
        found, restore, capture = self.session()
        self.assertEqual(found, {"a.sav": unit("A1"), "b.sav": unit("B1")})
        self.assertEqual(restore, {"state": "recovered", "units": ["a.sav", "b.sav"]})
        self.assertEqual(capture["state"], "unchanged")

    def test_a_save_with_no_usable_copy_is_refused_whole_and_kept_aside_by_the_next_save(self):
        self.first()
        current = (self.folder / "save.json").read_bytes()
        (self.folder / "save.json").write_bytes(current.replace(b'"game": "game.moon"', b'"game": "game.other"'))
        found, restore, capture = self.session(lambda directory: (directory / "n.sav").write_bytes(unit("N1")))
        self.assertEqual((found, restore["state"], restore["code"]), ({}, "damaged", "save_damaged"))
        self.assertEqual(capture["state"], "saved")
        self.assertEqual(self.on_card(), {"n.sav": unit("N1")})
        self.assertEqual(sorted(path.name.split("-")[0] for path in self.folder.iterdir()),
                         ["save.json", "save.json.damaged"])

    def test_files_that_are_no_units_links_and_folders_are_not_saved(self):
        self.first()
        elsewhere = self.scratch / "elsewhere.sav"
        elsewhere.write_bytes(unit("OUTSIDE"))

        def play(directory):
            (directory / "notes.txt").write_text("not a unit")
            (directory / "cache").mkdir()
            (directory / "a.sav").unlink()
            (directory / "a.sav").symlink_to(elsewhere)             # a link in the place of a saved unit
            (directory / "linked.sav").symlink_to(elsewhere)        # and in the place of a new one
            (directory / "twice.sav").write_bytes(unit("TWICE"))
            os.link(directory / "twice.sav", self.scratch / "second-name")
            (directory / "folder.sav").mkdir()
            (directory / "b.sav").write_bytes(unit("B2"))
        _, _, capture = self.session(play)
        self.assertEqual(capture["state"], "saved")
        self.assertEqual(capture["outside"], ["cache", "notes.txt"])
        self.assertEqual([item["unit"] for item in capture["carried"]], ["a.sav"])
        self.assertEqual([item["unit"] for item in capture["left_out"]], ["folder.sav", "linked.sav", "twice.sav"])
        self.assertEqual(self.on_card(), {"a.sav": unit("A1"), "b.sav": unit("B2")})

    def test_units_beyond_the_declared_size_are_not_saved_and_the_card_keeps_what_it_had(self):
        self.first()
        held = (self.folder / "save.json").read_bytes()
        # 4096 bytes are declared; the two saved units and this one are more.
        _, _, capture = self.session(lambda directory: (directory / "big.bin").write_bytes(b"\x01" * 4096))
        self.assertEqual((capture["state"], capture["error"]["code"]), ("not_saved", "save_too_large"))
        self.assertEqual((self.folder / "save.json").read_bytes(), held)
        self.assertEqual(dirsaves.notes({"restore": {"state": "restored"}, "capture": capture}), ["not_saved"])
        self.assertFalse(dirsaves.trusted({"capture": capture}))
        _, _, capture = self.session(lambda directory: (directory / "fits.bin").write_bytes(b"\x01" * 1024))   # a control
        self.assertEqual(capture["state"], "saved")

    def test_a_save_directory_replaced_by_the_game_is_not_saved_and_the_card_keeps_its_save(self):
        # The game writes into its save directory, moves it (or the folder that holds it) aside and makes a
        # new one under the declared name. What is in the declared directory at the end is not what the
        # session watched: nothing of either is saved, and the next session gets the save before.
        for moved in ("the directory", "its parent"):
            with self.subTest(moved=moved):
                shutil.rmtree(self.scratch / "card", ignore_errors=True)       # each case from a new card
                self.first()
                held = (self.folder / "save.json").read_bytes()

                def play(directory, moved=moved):
                    (directory / "a.sav").write_bytes(unit("A-stale"))
                    aside = directory if moved == "the directory" else directory.parent
                    aside.rename(aside.with_name(aside.name + "-aside"))
                    directory.mkdir(parents=True)
                    (directory / "a.sav").write_bytes(unit("A2"))
                _, _, capture = self.session(play)
                self.assertEqual(capture["state"], "not_saved")
                self.assertEqual(capture["error"]["code"], "save_failed")
                self.assertIn("replaced", capture["error"]["detail"])
                self.assertFalse(dirsaves.trusted({"capture": capture}))
                self.assertEqual((self.folder / "save.json").read_bytes(), held)
                self.third({"a.sav": unit("A1"), "b.sav": unit("B1")})

    def test_a_save_directory_written_in_place_is_saved(self):
        # The control: the same writes with the directory where it was.
        self.first()
        _, _, capture = self.session(lambda directory: (directory / "a.sav").write_bytes(unit("A2")))
        self.assertEqual(capture["state"], "saved")
        self.third({"a.sav": unit("A2"), "b.sav": unit("B1")})

    @staticmethod
    def failing_sync(of_a_directory):
        """os.fsync, failing for a directory (after the new save is in place) or for a file (before)."""
        real = os.fsync

        def sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode) == of_a_directory:
                raise OSError(errno.EIO, "injected")
            return real(fd)
        return mock.patch.object(sim.os, "fsync", sync)

    def test_a_save_in_place_that_could_not_be_confirmed_is_said_to_be_unconfirmed(self):
        # The new save is in the card's folder when the folder cannot be synced, or when it cannot be read
        # back: the card may hold it. The run is not called saved, and does not say the card kept its save.
        def unreadable(card):
            raise OSError(errno.EIO, "injected")
        for case, capturing in (("folder not synced", lambda: self.failing_sync(True)),
                                ("not read back", lambda: mock.patch.object(sim.SimCard, "offered", unreadable))):
            with self.subTest(case=case):
                shutil.rmtree(self.scratch / "card", ignore_errors=True)
                self.first()
                _, restore, capture = self.session(lambda directory: (directory / "a.sav").write_bytes(unit("A2")),
                                                   capturing)
                self.assertEqual((capture["state"], capture["error"]["code"]), ("unconfirmed", "save_unconfirmed"))
                self.assertFalse(dirsaves.trusted({"capture": capture}))
                part = {"directory": ".moon/save", "restore": restore, "capture": capture}
                self.assertEqual(dirsaves.notes(part), ["save_unconfirmed"])
                said = "\n".join(dirsaves.describe(part))
                self.assertIn("could not be confirmed", said)
                self.assertNotIn("keeps what it had", said)
                # Here the write did reach the folder, and the next session is given it.
                self.third({"a.sav": unit("A2"), "b.sav": unit("B1")})

    def test_a_save_that_failed_before_it_was_in_place_leaves_the_card_as_it_was(self):
        # The control: the new save's own file cannot be synced, so it never replaces the save on the card.
        self.first()
        held = (self.folder / "save.json").read_bytes()
        _, _, capture = self.session(lambda directory: (directory / "a.sav").write_bytes(unit("A2")),
                                     lambda: self.failing_sync(False))
        self.assertEqual((capture["state"], capture["error"]["code"]), ("not_saved", "sync_failed"))
        self.assertIn("keeps what it had", "\n".join(dirsaves.describe({"directory": ".moon/save",
                                                                        "restore": {"state": "restored"},
                                                                        "capture": capture})))
        self.assertEqual((self.folder / "save.json").read_bytes(), held)
        self.third({"a.sav": unit("A1"), "b.sav": unit("B1")})

    def test_the_games_own_failure_comes_before_a_save_in_doubt(self):
        record = {"result": "exited", "exit_code": 0, "stop": {"requested": False},
                  "directory_saves": {"capture": {"state": "unconfirmed"}}}
        self.assertEqual(sim.status(record), 4)
        self.assertEqual(sim.status({**record, "result": "failed", "exit_code": 2}), 3)
        self.assertEqual(sim.status({**record, "directory_saves": {"capture": {"state": "saved"}}}), 0)

    def test_a_card_that_cannot_be_written_keeps_the_last_save(self):
        self.first()
        held = {path.name: path.read_bytes() for path in self.folder.iterdir()}
        with mock.patch.object(sim.os, "replace", side_effect=OSError(errno.EIO, "injected")):
            _, _, capture = self.session(lambda directory: (directory / "b.sav").write_bytes(unit("B2")))
        self.assertEqual((capture["state"], capture["error"]["code"]), ("not_saved", "sync_failed"))
        self.assertEqual({path.name: path.read_bytes() for path in self.folder.iterdir()}, held)
        self.third({"a.sav": unit("A1"), "b.sav": unit("B1")})

    def test_where_linux_does_not_let_the_games_processes_be_followed_the_session_is_refused_for_that(self):
        # On Linux the remedy is not another system: the refusal names what Linux would not do.
        self.first()
        held = {path.name: path.read_bytes() for path in self.folder.iterdir()}
        entry = self.scratch / "game"
        entry.write_text(f"#!{sys.executable}\n")
        entry.chmod(0o700)
        for unreadable, refused_adoption in (("injected", None), (None, "injected")):
            with self.subTest(unreadable=unreadable, refused_adoption=refused_adoption):
                with mock.patch.object(sys, "platform", "linux"), \
                        mock.patch.object(ended, "unavailable", return_value=unreadable), \
                        mock.patch.object(ended, "adopt_descendants", return_value=refused_adoption), \
                        mock.patch.object(sim.subprocess, "Popen", wraps=sim.subprocess.Popen) as start, \
                        self.assertRaises(MdkError) as refused:
                    sim.simulate(self.new_card(), sim.Launch(entry, "linux-arm64-v0", root=self.scratch),
                                 sim.StopPolicy(timeout=PATIENCE), log=lambda line: None, fresh=True)
                start.assert_not_called()
                self.assertEqual(refused.exception.code, "E-SIM-PROCESSES")
                self.assertEqual({path.name: path.read_bytes() for path in self.folder.iterdir()}, held)


GAME = r'''
import json, os, pathlib, signal, subprocess, sys, zlib
home = pathlib.Path(os.environ["HOME"]) / ".moon/save"
play = json.loads(os.environ.get("PLAY", "{}"))
shown = {}
if play.get("display"):
    shown["display"] = (pathlib.Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]).is_socket()
print("FOUND " + json.dumps({"units": {path.name: path.read_bytes().hex() for path in home.iterdir()},
                             "service": sorted(set(os.environ) & {"MUN_SAVE_FILE", "MUN_SAVE_SOCKET"}), **shown}),
      flush=True)
for name, content in play.get("write", {}).items():
    (home / name).write_bytes(bytes.fromhex(content))
if play.get("swap"):
    # Written in place, then the directory is moved aside and a new one made under its name.
    home.rename(home.with_name("aside"))
    home.mkdir()
    for name, content in play["swap"].items():
        (home / name).write_bytes(bytes.fromhex(content))
HELPER = """
import os, signal, sys, time
if sys.argv[2] == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
whole = bytes.fromhex(sys.argv[3])
with open(sys.argv[1], "wb") as unit:
    unit.write(whole[:len(whole) // 2])
    unit.flush()
    os.write(int(sys.argv[4]), b"1")        # the unit is open and half written
    while sys.argv[2] != "joined":          # a writer that outlives the game
        time.sleep(0.01)
    unit.write(whole[len(whole) // 2:])
"""
if play.get("helper"):
    told, tell = os.pipe()
    helper = subprocess.Popen([sys.executable, "-c", HELPER, str(home / "late.sav"), play["helper"], play["late"],
                               str(tell)], pass_fds=[tell], start_new_session=True)
    os.close(tell)
    os.read(told, 1)
    if play["helper"] == "joined":
        helper.wait()
if play.get("hang"):
    pathlib.Path(os.environ["MUN_SIM_READY_FILE"]).write_text("")
    signal.pause()
if play.get("abort"):
    os.abort()
sys.exit(play.get("exit", 0))
'''

NATIVE = ended.unavailable() is None


def sdk_environment() -> str:
    """"" when a session can be run in the SDK environment here; else why not."""
    try:
        return "" if container.image_exists() else "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message


def environment() -> str:
    """"" when a directory-save session can be run here, natively or in the SDK environment; else why not."""
    return "" if NATIVE else sdk_environment()


class Project(Scratch):
    """A project that declares directory saves, with a script for its game."""

    def setUp(self):
        super().setUp()
        self.project = new.create("moon-save", self.scratch / "moon-save", None, "game.moon", MUN_OS)
        with (self.project / "mun-project.toml").open("a", encoding="utf-8") as settings:
            settings.write(SETTINGS)
        self.entry = self.project / "build" / "moon-save"
        self.entry.parent.mkdir()
        # Inside the SDK environment the interpreter is that environment's.
        self.entry.write_text(f"#!{sys.executable if NATIVE else '/usr/bin/env python3'}\n{GAME}")
        self.entry.chmod(0o755)
        self.folder = self.project / "build" / "sim-card" / "saves" / "game.moon"

    def mdk_sim(self, *options, contained=not NATIVE):
        """`mdk sim --json`: its status, its record if it gave one, what the game found, and what was said."""
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--mun-os", str(MUN_OS),
             "--json", *(["--container"] if contained else []), *options], capture_output=True, text=True, timeout=600)
        found = [json.loads(line[6:]) for line in done.stderr.splitlines() if line.startswith("FOUND ")]
        record = json.loads(done.stdout) if done.stdout.strip() else None
        return done.returncode, record, (found[0] if found else None), done.stderr

    def play(self, *options, contained=not NATIVE, **play):
        return self.mdk_sim("--timeout", str(PATIENCE), "--env", "PLAY=" + json.dumps(play), *options,
                            contained=contained)

    def holds(self):
        return {path.name: path.read_bytes() for path in self.folder.iterdir()} if self.folder.is_dir() else {}

    def on_card(self):
        document = SAVES.parse_envelope((self.folder / "save.json").read_bytes())
        info = {"id": "game.moon", **dirsaves.declared(DECLARATION, osrepo.mun_card(MUN_OS))}
        self.assertIsNone(SAVES.envelope_problem(document, info, "mun-save/1"))
        return {entry["path"]: base64.b64decode(entry["data"]) for entry in document["payload"]["files"]}


class Refusals(Project):
    """What is refused before a session, with the card left as it was."""

    def setUp(self):
        super().setUp()
        card = sim.SimCard(self.project / "build" / "sim-card", "game.moon", "0.1.0", SAVES,
                           declared=dirsaves.declared(DECLARATION, osrepo.mun_card(MUN_OS)))
        kept = dirsaves.DirectorySaves(card, lambda line: None)
        self.addCleanup(kept.close)
        home = self.scratch / "home"
        home.mkdir()
        kept.prepare(home)
        (home / ".moon" / "save" / "a.sav").write_bytes(unit("A1"))
        self.assertEqual(kept.capture("searlier")["state"], "saved")
        self.held = self.holds()
        self.assertEqual(list(self.held), ["save.json"])

    def refused(self, *options):
        status, record, found, said = self.mdk_sim("--fresh", *options, contained=False)
        self.assertEqual((status, record, found), (1, None, None), said)
        self.assertIn("E-SIM-SAVES", said)
        self.assertIn(options[0], said)
        self.assertEqual(self.holds(), self.held)
        self.assertEqual(sorted(path.name for path in self.entry.parent.iterdir()), ["moon-save", "sim-card"])

    def test_what_belongs_to_the_save_service_is_refused_and_the_save_kept(self):
        for options in (["--stop-when", "saving"], ["--stop-when", "saved"], ["--fail", "no_space"],
                        ["--hold-saves"], ["--env", "MUN_SAVE_FILE=/tmp/x"], ["--env", "MUN_SAVE_SOCKET=/tmp/x"],
                        ["--env", "HOME=/tmp"]):
            with self.subTest(options=options):
                self.refused(*options)

    def test_a_card_s_delay_is_refused_for_directory_saves(self):
        # Refused before any session exists: no game runs, and nothing waits for the delay.
        self.refused("--save-delay", "1")

    def test_a_declaration_no_console_accepts_is_refused_and_the_save_kept(self):
        settings = self.project / "mun-project.toml"
        settings.write_text(settings.read_text().replace("max_bytes = 4096", "max_bytes = 12"))
        status, record, found, said = self.mdk_sim("--fresh", contained=False)
        self.assertEqual((status, record, found), (1, None, None), said)
        self.assertIn("E-SAVES", said)
        self.assertEqual(self.holds(), self.held)

    def test_a_game_that_is_not_built_is_refused_and_the_save_kept(self):
        self.entry.unlink()
        status, record, found, said = self.mdk_sim("--fresh", contained=False)
        self.assertEqual((status, record, found), (1, None, None), said)
        # Where the end of a session cannot be established the session is refused for that, with the way to run it.
        self.assertIn("E-ENTRY" if NATIVE else "E-SIM-SAVES", said)
        if not NATIVE:
            self.assertIn("mdk sim --container", said)
        self.assertEqual(self.holds(), self.held)

    def test_a_process_table_unreadable_at_the_start_refuses_the_session_and_keeps_the_save(self):
        started = self.scratch / "started"
        self.entry.write_text(f"#!{sys.executable}\nimport os, pathlib\npathlib.Path(os.environ['STARTED']).touch()\n")
        card = sim.SimCard(self.project / "build" / "sim-card", "game.moon", "0.1.0", SAVES,
                           declared=dirsaves.declared(DECLARATION, osrepo.mun_card(MUN_OS)))
        launch = sim.Launch(self.entry, project.load(self.project, MUN_OS).card["profile"], root=self.scratch,
                            extra_env={"STARTED": str(started)}, game_output=subprocess.DEVNULL)
        with mock.patch.object(ended, "unavailable", return_value=None), \
                mock.patch.object(ended, "adopt_descendants", return_value=None), \
                mock.patch.object(ended, "read_table", side_effect=OSError(errno.EIO, "injected")), \
                self.assertRaises(MdkError) as refused:
            sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE), log=lambda line: None, fresh=True)
        self.assertEqual(refused.exception.code, "E-SIM-PROCESSES")
        self.assertEqual(self.holds(), self.held)
        self.assertFalse(started.exists())

    def test_a_session_not_seen_to_end_takes_no_capture_and_is_not_a_success(self):
        # The game runs for real and saves a unit; what stands in is the answer about its processes.
        class NeverOver:
            def begin(self):
                pass

            def end(self):
                return {"verified": False, "left_running": 1, "killed": True, "reason": "1 process(es) of the game were still there"}
        self.entry.write_text(f"#!{sys.executable}\n{GAME}")
        card = sim.SimCard(self.project / "build" / "sim-card", "game.moon", "0.1.0", SAVES,
                           declared=dirsaves.declared(DECLARATION, osrepo.mun_card(MUN_OS)))
        launch = sim.Launch(self.entry, project.load(self.project, MUN_OS).card["profile"], root=self.scratch,
                            extra_env={"PLAY": json.dumps({"write": {"b.sav": unit("B1").hex()}})},
                            game_output=subprocess.DEVNULL)
        with mock.patch.object(ended, "unavailable", return_value=None), \
                mock.patch.object(ended, "adopt_descendants", return_value=None), \
                mock.patch.object(ended, "Session", NeverOver):
            record = sim.simulate(card, launch, sim.StopPolicy(timeout=PATIENCE), log=lambda line: None)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        part = record["directory_saves"]
        self.assertEqual((part["restore"]["state"], part["capture"]["state"]), ("restored", "unverified"))
        self.assertEqual(part["notes"], ["save_unverified"])
        self.assertEqual(sim.status(record), 4)
        self.assertIn("E-SIM-NOT-SAVED", sim.describe(record))
        self.assertEqual(self.holds(), self.held)


@needs(environment())
class Sessions(Project):
    """Whole sessions, with the game's processes real."""

    def test_three_sessions_give_back_what_was_saved_and_keep_a_slot_left_incomplete(self):
        status, record, found, said = self.play(write={"a.sav": unit("A1").hex(), "b.sav": unit("B1").hex()})
        self.assertEqual(status, 0, said)
        # No save file and no save service for such a game, and the notice of what is not simulated before it ran.
        self.assertEqual(found, {"units": {}, "service": []})
        self.assertLess(said.index(dirsaves.LIMITS), said.index("FOUND "))
        part = record["directory_saves"]
        self.assertEqual((part["mode"], part["limits"]), ("final-capture", dirsaves.LIMITS))
        self.assertEqual((part["restore"], part["capture"]["state"], part["notes"]), ({"state": "none"}, "saved", ["saved"]))
        self.assertEqual(record["notes"], part["notes"])     # where a session's notes are, whatever its saves
        self.assertEqual(list(record["stages"]), ["staged", "running", "result"])
        self.assertEqual(record["ended"], {"verified": True, "left_running": 0, "killed": False})
        self.assertNotIn("saves", record)
        self.assertEqual(self.on_card(), {"a.sav": unit("A1"), "b.sav": unit("B1")})

        status, record, found, said = self.play(write={"a.sav": torn("A2").hex(), "b.sav": unit("B2").hex()})
        self.assertEqual(status, 0, said)
        self.assertEqual(found["units"], {"a.sav": unit("A1").hex(), "b.sav": unit("B1").hex()})
        part = record["directory_saves"]
        self.assertEqual(part["restore"], {"state": "restored", "units": ["a.sav", "b.sav"]})
        self.assertEqual([item["unit"] for item in part["capture"]["carried"]], ["a.sav"])
        self.assertEqual(part["notes"], ["saved", "slot_kept_previous"])

        status, record, found, said = self.play()
        self.assertEqual(status, 0, said)
        self.assertEqual(found["units"], {"a.sav": unit("A1").hex(), "b.sav": unit("B2").hex()})
        self.assertEqual(record["directory_saves"]["capture"]["state"], "unchanged")

    def test_a_save_directory_the_game_replaced_is_not_saved_and_the_next_session_gets_the_save_before(self):
        status, _, _, said = self.play("--fresh", write={"a.sav": unit("A1").hex()})
        self.assertEqual(status, 0, said)
        status, record, found, said = self.play(write={"a.sav": unit("A-stale").hex()},
                                                swap={"a.sav": unit("A2").hex()})
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0), said)
        self.assertEqual(record["directory_saves"]["capture"]["state"], "not_saved")
        self.assertEqual(status, 4)
        self.assertIn("E-SIM-NOT-SAVED", sim.describe(record))
        status, record, found, said = self.play()
        self.assertEqual((status, found["units"]), (0, {"a.sav": unit("A1").hex()}), said)
        # The control: the same game writing in place.
        self.assertEqual(self.play(write={"a.sav": unit("A2").hex()})[0], 0)
        self.assertEqual(self.play()[2]["units"], {"a.sav": unit("A2").hex()})

    def test_a_session_with_a_display_server_keeps_it_while_the_games_processes_are_ended(self):
        # The display server runs before the game and is not the game's: the session's end leaves it
        # alone, and the game drew through it (its socket was there for the game to find). A system with
        # no display server of its own (no weston, as on a bare Linux) runs the session in the SDK
        # environment, which has one, with that environment's interpreter for the game.
        contained = not NATIVE or shutil.which("weston") is None
        if contained:
            missing = sdk_environment()
            if missing:
                unavailable(self, f"no display server on this system (weston), and {missing}")
            self.entry.write_text(f"#!/usr/bin/env python3\n{GAME}")
        settings = self.project / "mun-project.toml"
        text = settings.read_text()
        settings.write_text(text.replace(f'profile = "{project.load(self.project, MUN_OS).card["profile"]}"',
                                         'profile = "linux-arm64-wayland-v0"'))
        self.assertNotEqual(settings.read_text(), text)
        status, record, found, said = self.play(write={"b.sav": unit("B1").hex()}, display=True, contained=contained)
        self.assertEqual(status, 0, said)
        self.assertEqual(found["display"], True)
        self.assertEqual((record["display"]["lost"], record["ended"]),
                         (False, {"verified": True, "left_running": 0, "killed": False}))
        self.assertEqual(record["directory_saves"]["capture"]["state"], "saved")
        self.assertEqual(self.on_card(), {"b.sav": unit("B1")})

    def test_a_writer_that_outlives_the_game_is_ended_before_the_capture_and_its_half_file_is_not_saved(self):
        late = unit("LATE" * 100).hex()
        for helper, killed in (("late", False), ("stubborn", True)):
            with self.subTest(helper=helper):
                status, record, _, said = self.play(write={"b.sav": unit("B1").hex()}, helper=helper, late=late)
                self.assertEqual(status, 0, said)
                part = record["directory_saves"]
                self.assertEqual(record["ended"], {"verified": True, "left_running": 1, "killed": killed})
                self.assertEqual([item["unit"] for item in part["capture"]["left_out"]], ["late.sav"])
                self.assertEqual(self.on_card(), {"b.sav": unit("B1")})
        # The control: the game waits for its writer, and the whole unit is saved.
        status, record, _, said = self.play(helper="joined", late=late)
        self.assertEqual(status, 0, said)
        self.assertEqual(record["ended"], {"verified": True, "left_running": 0, "killed": False})
        self.assertEqual(self.on_card(), {"b.sav": unit("B1"), "late.sav": bytes.fromhex(late)})

    def test_the_games_result_stays_its_own_and_the_capture_is_judged_apart(self):
        wrote = {"b.sav": unit("B1").hex()}
        status, record, _, said = self.play(write=wrote, exit=7)
        self.assertEqual((status, record["result"], record["exit_code"]), (3, "failed", 7), said)
        self.assertEqual(record["directory_saves"]["capture"]["state"], "saved")
        self.assertEqual(self.on_card(), {"b.sav": unit("B1")})

        status, record, _, said = self.play("--fresh", write={"c.sav": unit("C1").hex()}, abort=True)
        self.assertEqual((status, record["result"], record["signal"]), (3, "crashed", "SIGABRT"), said)
        self.assertEqual(record["directory_saves"]["restore"], {"state": "none"})
        self.assertEqual(self.on_card(), {"c.sav": unit("C1")})

        # Stopped once it has said it is ready, and then ended by the simulator's own bound: the game is
        # ended as a console ends it, and its files are still copied.
        for options, reason, name in ((["--stop-when", "ready", "--timeout", str(PATIENCE)], "stop", "d.sav"),
                                      (["--timeout", "5"], "timeout", "e.sav")):
            with self.subTest(reason=reason):
                status, record, _, said = self.mdk_sim(*options, "--env", "PLAY=" + json.dumps(
                    {"write": {name: unit(name).hex()}, "hang": True}))
                self.assertEqual((record["stop"]["reason"], record["result"], record["signal"]),
                                 (reason, "crashed", "SIGTERM"), said)
                self.assertEqual(status, 3)
                self.assertEqual(self.on_card()[name], unit(name))
        self.assertEqual(sorted(self.on_card()), ["c.sav", "d.sav", "e.sav"])


if __name__ == "__main__":
    unittest.main()
