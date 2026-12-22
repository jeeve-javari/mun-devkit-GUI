# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The Godot adapter (engines/godot/addons/mun) and the Godot probe, run by
the pinned Godot release's Linux ARM64 build, headless, in the session
simulator inside the SDK environment.

What this establishes: that engine build has a UNIX-socket stream, and the
adapter's GDScript speaks the console's save protocol with it. It runs the
project with the engine's editor build, not an exported game, and draws
nothing: presentation, sound devices and controllers are not covered.

Skipped, with the reason, without the environment or the engine
(`engines/godot/fetch.sh`)."""

import hashlib
import json
import re
import shutil
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from godot3 import fingerprint
from pictures import pixel, read_png
from support import (HAS_MENU, LANGUAGE_KEPT, MUN_OS, ROOT, isolate_git, language_probe, language_wanted, needs,
                     refused_for_its_menu)

from mdk import checks, container, new, sim
from mdk.errors import MdkError

VERSION = "4.7.2-stable"
ENGINE = ROOT / ".local" / "godot" / VERSION / f"Godot_v{VERSION}_linux.arm64"
PROJECT = """[project]
name = "hello-mun-godot-dev"
[card]
id = "mun.hellogodot"
title = "MUN Hello (Godot)"
version = "0.1.0"
profile = "linux-arm64-gl-v0"
[build]
run = "true"
entry = "run.sh"
"""
RUN = f"""#!/bin/sh
cp -rL /opt/mun-devkit/samples/hello-mun-godot/game "$HOME/project"
exec /opt/mun-devkit/.local/godot/{VERSION}/{ENGINE.name} --headless --path "$HOME/project"
"""


def ready() -> str:
    if not ENGINE.is_file():
        return f"Godot {VERSION} is not fetched (run engines/godot/fetch.sh)"
    try:
        if not container.image_exists():
            return "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message
    return ""


@needs(ready())
class GodotProbe(unittest.TestCase):
    def setUp(self):
        isolate_git(self)
        # Inside the devkit so that the environment can reach it; a development
        # stand-in for an exported game: the entry starts the engine on the project.
        self.project = Path(tempfile.mkdtemp(prefix="godot-probe-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.project, True)
        (self.project / "mun-project.toml").write_text(PROJECT)
        (self.project / "run.sh").write_text(RUN)
        (self.project / "run.sh").chmod(0o755)
        self.save = self.project / "build" / "sim-card" / "saves" / "mun.hellogodot"

    def session(self, script, *options):
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container", "--json",
                   "--timeout", "240", "--env", f"MUN_HELLO_SCRIPT={script}", *options]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        # With --json, standard output is the record alone; the engine's words are on standard error.
        try:
            return json.loads(done.stdout), done.stderr
        except ValueError:
            self.fail(f"standard output is not one JSON value:\n{done.stdout}\n{done.stderr}")

    def test_the_engine_build_is_the_pinned_one_and_saves_from_gdscript(self):
        record, log = self.session("up up up save wait quit")
        self.assertIn("engine 4.7.2-stable (official)", log)
        self.assertEqual(record["result"], "exited")
        self.assertEqual(record["saves"], [{"ok": True, "bytes": (self.save / "save.json").stat().st_size}])
        self.assertIn("save confirmed", log)
        envelope = json.loads((self.save / "save.json").read_text())
        self.assertEqual((envelope["format"], envelope["schema"], envelope["payload"]),
                         ("mun-save/1", 1, {"count": 3, "saves": 1}))

        record, log = self.session("up save wait quit")
        self.assertIn("restore: ok (count 3, saves 1)", log)
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 4, "saves": 2})

    def test_a_refusal_reaches_the_game_with_the_console_s_code(self):
        record, log = self.session("up save wait quit", "--fail", "no_space")
        self.assertEqual(record["result"], "exited")
        self.assertIn("save not confirmed: refused (no_space) No hay espacio en la tarjeta", log)
        self.assertFalse((self.save / "save.json").exists())

    def test_a_save_the_console_could_not_attend_then_one_it_did(self):
        record, log = self.session("up save wait up save wait quit", "--fail", "save_failed:1")
        self.assertEqual(record["result"], "exited")
        self.assertEqual([save.get("code", "ok") for save in record["saves"]], ["save_failed", "ok"])
        self.assertIn("save not confirmed: refused (save_failed)", log)
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 2, "saves": 1})

    def test_a_console_that_closes_without_answering_does_not_hang_the_game(self):
        record, log = self.session("up save wait up save wait quit", "--fail", "closed:1")
        self.assertEqual(record["result"], "exited")
        self.assertEqual([save.get("code", "ok") for save in record["saves"]], ["closed", "ok"])
        self.assertIn("save not confirmed: io", log)
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 2, "saves": 1})

    def test_a_slow_card_does_not_stop_frames_and_a_second_save_waits(self):
        # The card keeps the first save unanswered for the whole session. The
        # game reaches its last step all the same, and never asks twice.
        record, log = self.session("up save up save up quit", "--hold-saves")
        self.assertEqual(record["result"], "exited")
        self.assertFalse(record["stop"]["requested"])
        self.assertEqual(record["saves"], [{"ok": True, "bytes": (self.save / "save.json").stat().st_size}])
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 1, "saves": 1})

    def test_a_damaged_save_and_a_failing_exit(self):
        self.save.mkdir(parents=True)
        (self.save / "save.json").write_bytes(b"{ torn")
        record, log = self.session("up fail")
        self.assertIn("restore: damaged (count 0, saves 0)", log)
        self.assertEqual((record["result"], record["exit_code"]), ("failed", 3))

    def test_the_engine_alone_does_not_end_cleanly_on_the_console_s_stop(self):
        # Godot installs no SIGTERM handler: the stock engine dies by the
        # signal instead of exiting 0. A game for a console needs the engine
        # built with a termination module; this records the stock behaviour.
        record, _ = self.session("up save wait idle:100000", "--stop-when", "saved")
        self.assertEqual((record["result"], record.get("signal")), ("crashed", "SIGTERM"))
        self.assertFalse(record["stop"]["killed"])


@needs(ready())
class Language(unittest.TestCase):
    """What the adapter keeps of the language a console tells, with the
    pinned engine in a session: the sample's scene script is replaced by
    tests/godot-language/main.gd, which gives a fresh adapter each value."""

    def test_only_a_code_of_two_letters_told_in_a_session_is_kept(self):
        isolate_git(self)
        project = Path(tempfile.mkdtemp(prefix="godot-language-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, project, True)
        (project / "mun-project.toml").write_text(PROJECT)
        (project / "run.sh").write_text(RUN.replace(
            "exec ", 'cp /opt/mun-devkit/tests/godot-language/main.gd "$HOME/project/main.gd"\nexec ', 1))
        (project / "run.sh").chmod(0o755)
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(project), "--container", "--json",
             "--timeout", "240", "--env", "PROBE_TOLD=" + "|".join(LANGUAGE_KEPT)],
            capture_output=True, text=True, timeout=900)
        self.assertEqual(json.loads(done.stdout)["result"], "exited", done.stderr)
        self.assertEqual(language_probe(done.stderr), language_wanted())


@needs(ready())
class EditorState(unittest.TestCase):
    """What the pinned editor really leaves when it opens the sample, and
    where that goes: nowhere. The editor runs in the SDK environment on a
    copy of the sample; no project of anyone's is opened."""

    def setUp(self):
        isolate_git(self)
        self.holder = Path(tempfile.mkdtemp(prefix="godot-editor-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.holder, True)

    def open_with_the_editor(self, project: Path):
        done = container.run([f"/opt/mun-devkit/.local/godot/{VERSION}/{ENGINE.name}", "--headless", "--path", "/work/game",
                              "--import"], project, MUN_OS, capture=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def files(self, folder: Path):
        return {str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file()}

    def offered(self, folder: Path):
        for arguments in (["init", "-q"], ["status", "--porcelain", "--untracked-files=all"]):
            done = subprocess.run(  # nosec B603, B607: git from the PATH, no shell, fixed arguments, in the test's own folder
                ["git", "-c", "core.excludesFile=", *arguments], cwd=str(folder), capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
        return {line[3:].strip('"') for line in done.stdout.splitlines()}

    def test_a_sample_the_editor_has_opened_gives_a_project_with_none_of_its_state(self):
        sample = self.holder / "hello-mun-godot"
        shutil.copytree(ROOT / "samples" / "hello-mun-godot", sample, ignore=shutil.ignore_patterns("build"))
        before = self.files(sample)
        self.open_with_the_editor(sample)
        left = self.files(sample) - before
        local = {name for name in left if name.startswith("game/.godot/")}
        self.assertTrue(local, "the editor left no state of its own: this test shows nothing")
        # Besides its own folder the editor writes identifiers beside the scripts: files of the game.
        self.assertEqual(sorted(name for name in left - local if not name.endswith(".uid")), [])
        self.assertEqual(sorted(name for name in self.offered(sample) if name.startswith("game/.godot/")), [])

        changed = {**new.ENGINES, "godot4": new.ENGINES["godot4"]._replace(sample=lambda: sample)}
        with mock.patch.object(new, "ENGINES", changed):
            made = new.create("clean-room", self.holder / "clean-room", None, None, MUN_OS, "godot4")
        self.assertEqual(sorted(name for name in self.files(made) if "/.godot/" in name), [])
        self.assertEqual(sorted(left - local - self.files(made)), [])          # the identifiers came along

        # The developer opens the new game: the editor's state is made again there, and Git is not offered it.
        self.open_with_the_editor(made)
        self.assertTrue((made / "game" / ".godot").is_dir())
        offered = self.offered(made)
        self.assertEqual(sorted(name for name in offered if name.startswith("game/.godot/")), [])
        self.assertIn("game/project.godot", offered)
        self.assertIn("game/export_presets.cfg", offered)


@needs(ready())
class ReproduciblePack(unittest.TestCase):
    """The guide's promise for a project whose scenes the pinned editor
    saved: two exports from fresh copies, each importing the project anew
    as `mdk build` does, give the same pack. A node without its `unique_id`
    gets a random one at each export, so this fails for such a scene."""

    def setUp(self):
        isolate_git(self)
        self.holder = Path(tempfile.mkdtemp(prefix="godot-repro-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.holder, True)

    def export(self, name: str) -> bytes:
        copy = self.holder / name
        shutil.copytree(ROOT / "samples" / "hello-mun-godot" / "game", copy / "game", symlinks=False,
                        ignore=shutil.ignore_patterns(".godot"))
        done = container.run(["sh", "/opt/mun-devkit/engines/godot/template/export-pack.sh", "game", "game.pck"],
                             copy, MUN_OS, capture=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return (copy / "game.pck").read_bytes()

    def test_two_fresh_exports_of_the_sample_give_the_same_pack(self):
        first, second = self.export("first"), self.export("second")
        self.assertEqual((len(first), hashlib.sha256(first).hexdigest()),
                         (len(second), hashlib.sha256(second).hexdigest()))


MUN_BUILD = ROOT / ".local" / "godot" / VERSION / "mun" / "mun-godot4"
CARD_PROJECT = """[project]
name = "hello-mun-godot"
[card]
id = "mun.hellogodot"
title = "MUN Hello (Godot)"
version = "0.1.0"
profile = "linux-arm64-wayland-v0"
[build]
run = "sh /opt/mun-devkit/engines/godot/template/export-pack.sh game build/content/game.pck"
entry = "build/mun-godot4"
content = "build/content"
hardening = "required"
"""
GALLERY = '\n[menu.gallery]\nlabel = "Gallery"\n'


def built() -> str:
    if not MUN_BUILD.is_file():
        return "the MUN build of Godot 4 is not there (run engines/godot/template/build.sh)"
    return ready()


@needs(built())
class GodotCard(unittest.TestCase):
    """The MUN build of the engine (engines/godot/template) as a game's
    entry: no arguments, the game's pack in the card's content. The session
    simulator has no display server, so the sample is exported here with the
    engine's headless display and no sound device; what is under test is the
    start from the content, saving, and the console's stop."""

    @classmethod
    def setUpClass(cls):
        cls.project = Path(tempfile.mkdtemp(prefix="godot-card-", dir=str(ROOT / ".local")))
        cls.addClassCleanup(shutil.rmtree, cls.project, True)
        shutil.copytree(ROOT / "samples" / "hello-mun-godot" / "game", cls.project / "game", symlinks=False)
        settings = cls.project / "game" / "project.godot"
        text = settings.read_text(encoding="utf-8")
        assert 'driver.linuxbsd="wayland"' in text, "the sample's display setting moved"   # nosec B101: a test's own guard
        settings.write_text(text.replace('driver.linuxbsd="wayland"', 'driver.linuxbsd="headless"')
                            + '\n[audio]\n\ndriver/driver="Dummy"\n', encoding="utf-8")
        # With one option of its own menu, which only the test below chooses: every other session starts as Play.
        # A MUN OS with Play alone refuses a project that declares one, so there the project declares none
        # and that test adds it for itself.
        (cls.project / "mun-project.toml").write_text(CARD_PROJECT + (GALLERY if HAS_MENU else ""))
        (cls.project / "build").mkdir()
        shutil.copyfile(MUN_BUILD, cls.project / "build" / "mun-godot4")
        (cls.project / "build" / "mun-godot4").chmod(0o755)
        # With the commands it was compiled with, as the sample's Makefile copies them.
        commands = MUN_BUILD.parent / f"compile-commands-{MUN_BUILD.name}.json"
        if not commands.is_file():
            raise AssertionError(f"{commands} is not there: build the engine again (engines/godot/template/build.sh)")
        shutil.copyfile(commands, cls.project / "build" / checks.COMMANDS_FILE)
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, fixed arguments
            [sys.executable, str(ROOT / "mdk"), "build", "--project", str(cls.project)],
            capture_output=True, text=True, timeout=900)
        cls.built = done.stdout + done.stderr
        if done.returncode != 0:
            raise AssertionError(cls.built)

    def setUp(self):
        isolate_git(self)
        self.save = self.project / "build" / "sim-card" / "saves" / "mun.hellogodot"
        shutil.rmtree(self.save, True)

    def session(self, script, *options):
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container", "--json",
                   "--timeout", "240", "--env", f"MUN_HELLO_SCRIPT={script}", *options]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        try:
            return json.loads(done.stdout), done.stderr
        except ValueError:
            self.fail(f"standard output is not one JSON value:\n{done.stdout}\n{done.stderr}")

    def test_the_engine_is_hardened_and_the_beta_profile_is_said_once(self):
        self.assertIn("branch protection: yes", self.built)
        self.assertIn("W-PROFILE-BETA", self.built)
        # Every object's command carried the devkit's options, stack-clash protection included.
        self.assertNotIn("W-HARDEN-BUILD", self.built)
        self.assertNotRegex(self.built, r"(?m)^E-[A-Z]")            # no error line
        self.assertIn("check: passed", self.built)

    def test_it_starts_the_pack_in_the_content_and_saves_and_restores(self):
        record, log = self.session("up up up save wait quit", "--fresh")
        self.assertIn("in a MUN session; card mun.hellogodot", log)
        self.assertIn(", menu entry -, language -;", log)   # Play: no MUN_MENU_ENTRY; the pinned MUN OS tells no language
        self.assertEqual(record["result"], "exited")
        self.assertEqual(record["saves"], [{"ok": True, "bytes": (self.save / "save.json").stat().st_size}])
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 3, "saves": 1})
        record, log = self.session("up save wait quit")
        self.assertIn("restore: ok (count 3, saves 1)", log)
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 4, "saves": 2})

    def test_the_option_of_the_menu_it_was_started_from_reaches_gdscript(self):
        if not HAS_MENU:
            settings = self.project / "mun-project.toml"
            self.addCleanup(settings.write_text, CARD_PROJECT)          # the other tests' project, as they found it
            settings.write_text(CARD_PROJECT + GALLERY)
            return refused_for_its_menu(self, self.project, "--container", "--env", "MUN_HELLO_SCRIPT=quit")
        record, log = self.session("quit", "--menu-entry", "gallery")
        self.assertIn(", menu entry gallery, language -;", log)
        self.assertEqual((record["result"], record["menu_entry"]), ("exited", "gallery"))

    def test_a_console_s_stop_is_the_engine_s_own_quit(self):
        # The stock engine dies by the signal (GodotProbe above). With the
        # module the tree is asked to quit and the process exits by itself.
        record, _ = self.session("up save wait idle:100000", "--fresh", "--stop-when", "saved")
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False))
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 1, "saves": 1})

    def test_a_stop_during_a_save_still_ends_in_time(self):
        record, _ = self.session("up up save idle:100000", "--fresh", "--hold-saves", "--stop-when", "saving")
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False))

    def test_no_disk_is_made_for_a_beta_profile(self):
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, fixed arguments
            [sys.executable, str(ROOT / "mdk"), "pack", "--project", str(self.project)],
            capture_output=True, text=True, timeout=300)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("E-PROFILE-BETA", done.stdout + done.stderr)
        self.assertEqual([*(self.project / "build").glob("*.img"), *(self.project / "build").glob("*.mun")], [])

@needs(built())
class GodotStop(unittest.TestCase):
    """How a session of the MUN build ends: the module is the one handler of
    the console's stop and bounds every end (modules/mun/mun_stop.h). The
    game is tests/godot4-stop/main.gd in a copy of the sample, with the
    engine's headless display. The figures are the module's own: holds keep
    the quit for 1 s at most, and 2.5 s after a stop or the game's quit a
    process still there is ended with status 70, before the console's kill
    at 3 s (STOP_GRACE): a forced end is the module's, never the console's."""

    HOLD, DEADLINE, FORCED, KILL = 1.0, 2.5, 70, sim.STOP_GRACE

    @classmethod
    def setUpClass(cls):
        cls.project = Path(tempfile.mkdtemp(prefix="godot-stop-", dir=str(ROOT / ".local")))
        cls.addClassCleanup(shutil.rmtree, cls.project, True)
        shutil.copytree(ROOT / "samples" / "hello-mun-godot" / "game", cls.project / "game", symlinks=False)
        shutil.copyfile(ROOT / "tests" / "godot4-stop" / "main.gd", cls.project / "game" / "main.gd")
        settings = cls.project / "game" / "project.godot"
        text = settings.read_text(encoding="utf-8")
        assert 'driver.linuxbsd="wayland"' in text, "the sample's display setting moved"   # nosec B101: a test's own guard
        settings.write_text(text.replace('driver.linuxbsd="wayland"', 'driver.linuxbsd="headless"')
                            + '\n[audio]\n\ndriver/driver="Dummy"\n', encoding="utf-8")
        (cls.project / "mun-project.toml").write_text(CARD_PROJECT)
        (cls.project / "build").mkdir()
        shutil.copyfile(MUN_BUILD, cls.project / "build" / "mun-godot4")
        (cls.project / "build" / "mun-godot4").chmod(0o755)
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, fixed arguments
            [sys.executable, str(ROOT / "mdk"), "build", "--project", str(cls.project)],
            capture_output=True, text=True, timeout=900)
        if done.returncode != 0:
            raise AssertionError(done.stdout + done.stderr)

    def setUp(self):
        isolate_git(self)

    def session(self, case, *options):
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container", "--json",
                   "--fresh", "--timeout", "60", "--env", f"MUN_STOP_CASE={case}", *options]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        try:
            return json.loads(done.stdout), done.stderr
        except ValueError:
            self.fail(f"standard output is not one JSON value:\n{done.stdout}\n{done.stderr}")

    def stopped(self, case):
        record, log = self.session(case, "--stop-when", "ready")
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False), log)                    # never left to the console's kill
        return record, log

    def test_the_adapter_states_the_module_s_figures(self):
        record, log = self.stopped("")
        self.assertIn(f"deadline {int(self.DEADLINE * 1000)}, hold {int(self.HOLD * 1000)}, forced {self.FORCED}; "
                      "requested false; handled true, bounded true", log)
        self.assertIn("stop-probe: told; requested true", log)
        self.assertEqual(log.count("stop-probe: told"), 1)
        self.assertIn("stop-probe: leaving the tree", log)              # the nodes had their notifications
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertLess(record["stop"]["seconds_to_end"], self.HOLD)    # nothing held it

    def test_a_hold_keeps_the_quit_until_its_release(self):
        record, log = self.stopped("release")
        self.assertLess(log.index("stop-probe: told"), log.index("stop-probe: released"))
        self.assertLess(log.index("stop-probe: released"), log.index("stop-probe: leaving the tree"))
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertLess(record["stop"]["seconds_to_end"], self.HOLD)

    def test_a_hold_never_released_ends_cleanly_when_its_time_is_over(self):
        record, log = self.stopped("never-release")
        self.assertNotIn("stop-probe: released", log)
        self.assertIn("stop-probe: leaving the tree", log)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertGreaterEqual(record["stop"]["seconds_to_end"], self.HOLD)
        self.assertLess(record["stop"]["seconds_to_end"], self.DEADLINE)

    def test_a_game_that_blocks_when_told_is_ended_at_the_bound_and_it_shows(self):
        record, _ = self.stopped("blocked")
        self.assertEqual((record["result"], record["exit_code"]), ("failed", self.FORCED))
        self.assertGreaterEqual(record["stop"]["seconds_to_end"], self.DEADLINE)
        self.assertLess(record["stop"]["seconds_to_end"], self.KILL)

    def test_a_game_that_never_hears_the_stop_is_ended_at_the_bound_too(self):
        # As a game that still loads on its main thread: no frame comes, so the stop cannot be answered.
        record, log = self.stopped("deaf")
        self.assertNotIn("stop-probe: told", log)
        self.assertEqual((record["result"], record["exit_code"]), ("failed", self.FORCED))
        self.assertGreaterEqual(record["stop"]["seconds_to_end"], self.DEADLINE)
        self.assertLess(record["stop"]["seconds_to_end"], self.KILL)
        self.assertFalse(record["stop"]["killed"])
        self.assertIn("that status came after the stop it was asked for, not by itself", sim.describe(record))

    def test_the_game_s_own_quit_keeps_its_status(self):
        for case, status in (("quit-3", 3), ("tree-quit-4", 4)):
            with self.subTest(case=case):
                record, log = self.session(case)
                self.assertFalse(record["stop"]["requested"])
                self.assertEqual((record["result"], record["exit_code"]), ("failed", status))
                self.assertIn("stop-probe: leaving the tree", log)

    def test_a_quit_that_blocks_is_ended_at_the_bound(self):
        # No stop and no time limit of the simulator's ends it (60 s): the module does, with its own status.
        record, _ = self.session("quit-blocked")
        self.assertFalse(record["stop"]["requested"])
        self.assertEqual((record["result"], record["exit_code"]), ("failed", self.FORCED))
        self.assertLess(record["seconds"], 30)
        self.assertIn(", by itself: no stop was asked", sim.describe(record))   # its own quit, not a stop



@needs(built())
class GodotWayland(unittest.TestCase):
    """The sample as it is, its project untouched: it asks for a Wayland
    display, and the simulator gives the session one. The renderer is the
    engine's Vulkan one on Mesa's software device: what is under test is
    that the game draws and is shown, not a console's GPU."""

    @classmethod
    def setUpClass(cls):
        cls.project = Path(tempfile.mkdtemp(prefix="godot-wayland-", dir=str(ROOT / ".local"))) / "hello-mun-godot"
        cls.addClassCleanup(shutil.rmtree, cls.project.parent, True)
        shutil.copytree(ROOT / "samples" / "hello-mun-godot", cls.project, symlinks=True,
                        ignore=shutil.ignore_patterns("build"))
        cls.game = fingerprint(cls.project / "game")
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, fixed arguments
            [sys.executable, str(ROOT / "mdk"), "build", "--project", str(cls.project)],
            capture_output=True, text=True, timeout=900)
        if done.returncode != 0:
            raise AssertionError(done.stdout + done.stderr)

    def setUp(self):
        isolate_git(self)
        self.save = self.project / "build" / "sim-card" / "saves" / "mun.hellogodot"

    def session(self, script, *options):
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container", "--json",
                   "--timeout", "240", "--env", f"MUN_HELLO_SCRIPT={script}", *options]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        try:
            return json.loads(done.stdout), done.stderr
        except ValueError:
            self.fail(f"standard output is not one JSON value:\n{done.stdout}\n{done.stderr}")

    def test_the_project_under_test_is_the_sample_s_own(self):
        self.assertEqual(self.game, fingerprint(ROOT / "samples" / "hello-mun-godot" / "game"))
        self.assertIn('driver.linuxbsd="wayland"', (self.project / "game" / "project.godot").read_text(encoding="utf-8"))

    def test_it_draws_through_the_session_s_display_server_and_is_shown(self):
        record, log = self.session("up up idle:20 ready idle:100000", "--fresh", "--stop-when", "ready",
                                   "--screenshot", "build/screen.png")
        said = re.search(r"Vulkan (\d+)\.(\d+)\.\d+ - Forward Mobile - Using Device #0: (.+)", log)
        self.assertIsNotNone(said, log)
        self.assertGreaterEqual((int(said.group(1)), int(said.group(2))), (1, 3))
        self.assertIn("video Wayland", log)
        self.assertEqual((record["display"]["lost"], record["display"]["screenshot"]),
                         (False, {"file": "/work/build/screen.png", "taken": True}))
        # The display server's own picture: the sample's bar along the top, its background, and text.
        width, height, rows = read_png(self.project / "build" / "screen.png")
        self.assertEqual((width, height), (1920, 1080))
        self.assertEqual(pixel(rows, 960, 5), (227, 154, 99))           # the accent bar, #E39A63
        self.assertEqual(pixel(rows, 10, 500), (22, 32, 43))            # the background, #16202B
        self.assertGreater(len({pixel(rows, x, y) for y in range(0, height, 37) for x in range(0, width, 41)}), 2)
        # Stopped while drawing under the display server: the engine's own quit, in time.
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False))

    def test_a_picture_asked_for_and_not_taken_fails_the_run_and_keeps_the_earlier_file(self):
        # The game quits without ever saying it is ready: its own result is good, the request is not met.
        earlier = self.project / "build" / "earlier.png"
        earlier.write_bytes(b"an earlier picture")
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container", "--json",
                   "--fresh", "--timeout", "240", "--env", "MUN_HELLO_SCRIPT=up quit", "--screenshot", "build/earlier.png"]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        record = json.loads(done.stdout)                                   # still one JSON value
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual(record["display"]["screenshot"]["taken"], False)
        self.assertIn("before it said it was ready", record["display"]["screenshot"]["reason"])
        self.assertEqual(done.returncode, 4)
        self.assertEqual(earlier.read_bytes(), b"an earlier picture")

    def test_its_display_lost_while_it_draws_ends_the_session_and_is_not_a_success(self):
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container", "--json",
                   "--fresh", "--timeout", "240", "--env", "MUN_HELLO_SCRIPT=up ready idle:100000", "--lose-display"]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        record = json.loads(done.stdout)
        self.assertTrue(record["display"]["lost"])
        self.assertEqual(record["display"]["loss"], {"requested": True, "triggered": True})
        # What the engine does without its display is its own (it may end by a signal): never a success.
        self.assertEqual(done.returncode, 3 if record["result"] != "exited" or record["stop"].get("killed") else 4)

    def test_a_loss_asked_for_that_it_quits_before_fails_the_run_and_the_same_quit_alone_does_not(self):
        # The game quits by itself before it says it is ready: nothing was taken from it.
        for options, status in ((["--lose-display"], 4), ([], 0)):
            with self.subTest(options=options):
                command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container",
                           "--json", "--fresh", "--timeout", "240", "--env", "MUN_HELLO_SCRIPT=up quit", *options]
                done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
                    command, capture_output=True, text=True, timeout=900)
                record = json.loads(done.stdout)
                self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))  # the game's own, kept
                self.assertEqual((record["stop"]["requested"], record["display"]["lost"]), (False, False))
                self.assertEqual(record["display"].get("loss"),
                                 {"requested": True, "triggered": False} if options else None)
                self.assertEqual(done.returncode, status)

    def test_it_saves_and_restores_while_it_draws(self):
        record, log = self.session("up up up save wait quit", "--fresh")
        self.assertEqual(record["result"], "exited")
        self.assertEqual(json.loads((self.save / "save.json").read_text())["payload"], {"count": 3, "saves": 1})
        record, log = self.session("up save wait quit")
        self.assertIn("restore: ok (count 3, saves 1)", log)

    def test_stopped_again_and_again_while_drawing_it_ends_cleanly_each_time(self):
        # The engine's exit under Wayland could wait for ever (the fix in template/patches).
        for attempt in range(4):
            with self.subTest(attempt=attempt):
                record, _ = self.session("up ready idle:100000", "--fresh", "--stop-when", "ready")
                self.assertEqual((record["result"], record["exit_code"], record["stop"]["killed"]), ("exited", 0, False))

    def compiled(self, cache: Path):
        """Each shader the engine keeps in the cache: its size, when it was
        written and which file it is, to tell one loaded from one written."""
        files = sorted((cache / "godot" / "shader_cache").rglob("*.cache"))
        return {str(path.relative_to(cache)): (path.stat().st_size, path.stat().st_mtime_ns, path.stat().st_ino)
                for path in files}

    def test_the_shaders_it_compiles_are_kept_in_the_game_s_cache_and_loaded_at_the_next_start(self):
        cache = self.project / "build" / "sim-cache" / "mun.hellogodot"     # the simulator's, for this card
        shutil.rmtree(cache, ignore_errors=True)
        script = ("up up idle:20 ready idle:100000", "--stop-when", "ready")
        record, log = self.session(*script)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertNotIn("mun: the console's cache", log)
        first = self.compiled(cache)
        self.assertTrue(first, f"no compiled shader in {cache}")
        # The engine's pipelines stay in user://, in the session's home (mun_cache.cpp says why).
        self.assertFalse((cache / "godot" / "vulkan").exists())
        # The next start loads them: not one of them is written again.
        record, log = self.session(*script)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        again = self.compiled(cache)
        self.assertEqual({name: again.get(name) for name in first}, first)
        # One cut short, as by a kill in the middle of its write, is compiled again and written whole (not
        # byte for byte: the engine leaves some bytes of a shader's file as they fall), and the start after
        # loads it as it loads the others.
        name = sorted(first)[0]
        whole = (cache / name).read_bytes()
        (cache / name).write_bytes(whole[:len(whole) // 2])
        record, log = self.session(*script)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        after = self.compiled(cache)
        self.assertEqual(after[name][0], len(whole))
        self.assertEqual({other: after.get(other) for other in first if other != name},
                         {other: again[other] for other in first if other != name})
        record, log = self.session(*script)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual(self.compiled(cache)[name], after[name])

    def test_its_own_quit_while_drawing_ends_cleanly_each_time(self):
        for attempt in range(4):
            with self.subTest(attempt=attempt):
                record, _ = self.session("up idle:10 quit", "--fresh")
                self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
                self.assertFalse(record["stop"]["requested"])


if __name__ == "__main__":
    unittest.main()
