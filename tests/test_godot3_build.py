# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The MUN build of the Godot 3 engine (engines/godot3/template): the pinned
sources with the devkit's module and hardening options.

What this establishes, in the session simulator inside the SDK environment:
started with no arguments, as a console starts a game, the engine takes the
game's pack from the card's content; the adapter saves through the module's
UNIX-socket stream and the game hears every answer the console can give; a
console's stop ends it cleanly; and `mdk check` finds the program hardened
and inside the runtime profile. Nothing here ran on a console.

The adapter's logic runs with the debug file of the build, which reports
script errors; what is said about the program a game ships (its check, the
stop) uses the release file.

Skipped, with the reason, without the environment or the build
(`engines/godot3/template/build.sh`). The packer's own tests need neither."""

import importlib.util
import json
import shutil
import struct
import subprocess  # nosec B404: runs mdk and the packer as a developer would
import sys
import tempfile
import unittest
from pathlib import Path

from godot3 import GAME, LOCAL, PIN, PROJECT, Sessions, environment, fingerprint
from mdk.project import profile_record
from support import MUN_OS, ROOT, needs

TEMPLATE = ROOT / "engines" / "godot3" / "template"
BUILT = {"release": LOCAL / "mun" / "mun-godot3", "debug": LOCAL / "mun" / "mun-godot3-debug"}
STREAM_PROBE = """#!/bin/sh
cp -r /opt/mun-devkit/tests/godot3-stream "$HOME/project"
exec /opt/mun-devkit/.local/godot3/{release}/mun/mun-godot3-debug --path "$HOME/project"
"""
# The engine with its monotonic clock moved forward (tests/godot3-clock/shift.c,
# built here in the environment, beside the engine it is loaded into).
CLOCK_PROBE = """#!/bin/sh
set -e
cp -r /opt/mun-devkit/tests/godot3-clock "$HOME/project"
cp -r /opt/mun-devkit/engines/godot3/addons "$HOME/project/addons"
cc -shared -fPIC -o "$HOME/shift.so" /opt/mun-devkit/tests/godot3-clock/shift.c
export CLOCK_SHIFT_USEC={shift} LD_PRELOAD="$HOME/shift.so"
exec /opt/mun-devkit/.local/godot3/{release}/mun/mun-godot3-debug --path "$HOME/project"
"""


def setUpModule():
    global SAMPLE_BEFORE
    SAMPLE_BEFORE = fingerprint(ROOT / "samples" / "hello-mun-godot3")


def tearDownModule():
    # No test here may change the sample itself, its build folder included.
    after = fingerprint(ROOT / "samples" / "hello-mun-godot3")
    if after != SAMPLE_BEFORE:
        changed = sorted(set(SAMPLE_BEFORE.items()) ^ set(after.items()))
        raise AssertionError(f"the tests changed the sample's own folder: {changed[:6]}")


def packer():
    spec = importlib.util.spec_from_file_location("godot3_pack", TEMPLATE / "pack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PACK = packer()


def built() -> str:
    if not all(engine.is_file() for engine in BUILT.values()):
        return "the MUN build of the engine is not there (run engines/godot3/template/build.sh)"
    return environment()


def read_pack(path: Path):
    """(engine version, {res:// path: content}) of a pack, read as the engine reads it."""
    data = path.read_bytes()
    magic, pack_format, major, minor, patch = struct.unpack_from("<5I", data, 0)
    if (magic, pack_format) != (0x43504447, 1):
        raise ValueError("not a pack")
    count, = struct.unpack_from("<I", data, 20 + 64)
    at, files = 20 + 64 + 4, {}
    for _ in range(count):
        length, = struct.unpack_from("<I", data, at)
        name = data[at + 4:at + 4 + length].decode("utf-8")
        offset, size = struct.unpack_from("<QQ", data, at + 4 + length)
        files[name] = data[offset:offset + size]
        at += 4 + length + 8 + 8 + 16
    return (major, minor, patch), files


class Packer(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="godot3-pack-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)

    def test_a_project_folder_is_packed_as_it_is_for_the_pinned_engine(self):
        project = self.scratch / "project"
        (project / "scenes").mkdir(parents=True)
        (project / ".import").mkdir()
        (project / "project.godot").write_text("config_version=4\n")
        (project / "scenes" / "ñu.tscn").write_bytes(b"\x00scene\xff")
        (project / "empty.txt").write_bytes(b"")
        (project / ".import" / "cache").write_text("left out")
        (project / ".hidden").write_text("left out")
        elsewhere = self.scratch / "addon"
        elsewhere.mkdir()
        (elsewhere / "mun.gd").write_text("extends Node\n")
        (project / "addons").symlink_to(elsewhere, target_is_directory=True)
        out = self.scratch / "game.pck"
        self.assertEqual(PACK.write_pack(project, out), 4)
        version, files = read_pack(out)
        self.assertEqual(".".join(map(str, version)), PIN["godot"].split("-")[0])
        self.assertEqual(files, {"res://addons/mun.gd": b"extends Node\n", "res://empty.txt": b"",
                                 "res://project.godot": b"config_version=4\n", "res://scenes/ñu.tscn": b"\x00scene\xff"})
        again = self.scratch / "again.pck"
        PACK.write_pack(project, again)
        self.assertEqual(out.read_bytes(), again.read_bytes())          # the same folder gives the same pack

    def test_the_sample_s_pack_holds_the_game_and_the_adapter(self):
        out = self.scratch / "game.pck"
        PACK.write_pack(GAME, out)
        _, files = read_pack(out)
        self.assertEqual(sorted(files), ["res://addons/mun/mun.gd", "res://main.gd", "res://main.tscn", "res://project.godot"])
        self.assertEqual(files["res://addons/mun/mun.gd"],
                         (ROOT / "engines" / "godot3" / "addons" / "mun" / "mun.gd").read_bytes())

    def test_a_link_that_leads_nowhere_is_refused_and_not_left_out(self):
        (self.scratch / "project.godot").write_text("config_version=4\n")
        (self.scratch / "addons").symlink_to(self.scratch / "missing")
        with self.assertRaisesRegex(ValueError, "addons is a link that leads nowhere"):
            PACK.write_pack(self.scratch, self.scratch.parent / "never.pck")

    def test_a_folder_that_is_not_a_project_is_refused(self):
        (self.scratch / "notes.txt").write_text("no project here")
        done = subprocess.run(  # nosec B603: this Python and this repository's packer, no shell, fixed arguments
            [sys.executable, str(TEMPLATE / "pack.py"), str(self.scratch), str(self.scratch / "out.pck")],
            capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not a Godot project", done.stderr)
        self.assertFalse((self.scratch / "out.pck").exists())


@needs(built())
class Godot3Card(Sessions):
    """A project as a game's is: the entry is the engine, with no arguments,
    and the content holds the game's pack."""

    def setUp(self):
        super().setUp()
        (self.project / "mun-project.toml").write_text(
            PROJECT + 'entry = "build/mun-godot3"\ncontent = "build/content"\nhardening = "required"\n')
        (self.project / "build" / "content").mkdir()
        PACK.write_pack(GAME, self.project / "build" / "content" / "game.pck")

    def session(self, script, *options, build="debug"):
        shutil.copyfile(BUILT[build], self.project / "build" / "mun-godot3")
        (self.project / "build" / "mun-godot3").chmod(0o755)
        return self.simulate("--env", f"MUN_HELLO_SCRIPT={script}", *options)

    def test_it_starts_the_pack_in_the_content_and_saves_from_gdscript(self):
        for build in ("debug", "release"):
            with self.subTest(build=build):
                shutil.rmtree(self.save, True)
                record, log = self.session("up up up save wait quit", build=build)
                self.assertIn(f"engine {PIN['godot']} (mun)", log)
                self.assertIn("in a MUN session; card mun.hellogodotthree, version 0.1.0, profile linux-arm64-gl-v0", log)
                self.assertNotIn("ERROR", log)
                self.assertEqual(record["result"], "exited")
                self.assertEqual(record["saves"], [{"ok": True, "bytes": (self.save / "save.json").stat().st_size}])
                self.assertIn(f"save confirmed: {record['saves'][0]['bytes']} bytes", log)
                envelope = self.on_the_card()
                self.assertEqual((envelope["format"], envelope["schema"], envelope["payload"]),
                                 ("mun-save/1", 1, {"count": 3, "saves": 1}))

        record, log = self.session("up save wait quit")
        self.assertIn("restore: ok (count 3, saves 1)", log)
        self.assertEqual(self.on_the_card()["payload"], {"count": 4, "saves": 2})

    def test_a_refusal_reaches_the_game_with_the_console_s_code(self):
        record, log = self.session("up save wait quit", "--fail", "no_space")
        self.assertEqual(record["result"], "exited")
        self.assertIn("save not confirmed: refused (no_space) No hay espacio en la tarjeta", log)
        self.assertNotIn("ERROR", log)
        self.assertFalse((self.save / "save.json").exists())

    def test_a_save_the_console_could_not_attend_then_one_it_did(self):
        record, log = self.session("up save wait up save wait quit", "--fail", "save_failed:1")
        self.assertEqual(record["result"], "exited")
        self.assertEqual([save.get("code", "ok") for save in record["saves"]], ["save_failed", "ok"])
        self.assertIn("save not confirmed: refused (save_failed)", log)
        self.assertEqual(self.on_the_card()["payload"], {"count": 2, "saves": 1})

    def test_a_console_that_closes_without_answering_does_not_hang_the_game(self):
        record, log = self.session("up save wait up save wait quit", "--fail", "closed:1")
        self.assertEqual(record["result"], "exited")
        self.assertEqual([save.get("code", "ok") for save in record["saves"]], ["closed", "ok"])
        self.assertIn("save not confirmed: io", log)
        self.assertNotIn("ERROR", log)
        self.assertEqual(self.on_the_card()["payload"], {"count": 2, "saves": 1})

    def test_a_slow_card_does_not_stop_frames_and_a_second_save_waits(self):
        # The card keeps the first save unanswered for the whole session. The
        # game reaches its last step all the same, and never asks twice.
        record, log = self.session("up save up save up quit", "--hold-saves")
        self.assertEqual(record["result"], "exited")
        self.assertFalse(record["stop"]["requested"])
        self.assertEqual(record["saves"], [{"ok": True, "bytes": (self.save / "save.json").stat().st_size}])
        self.assertEqual(self.on_the_card()["payload"], {"count": 1, "saves": 1})

    def test_a_console_s_stop_ends_the_shipped_engine_cleanly(self):
        # Stopped once the game has read its save's answer and counted it:
        # it says so itself. (The card holding the save is an earlier moment:
        # the answer may still be on its way to the game.)
        record, log = self.session("up save told idle:100000", "--stop-when", "ready", build="release")
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False))
        self.assertIn("hello-mun-godot3: leaving; count 1, saves confirmed 1", log)
        self.assertEqual(self.on_the_card()["payload"], {"count": 1, "saves": 1})

    def test_a_stop_as_soon_as_the_card_holds_the_save_is_clean_whatever_the_game_had_read(self):
        record, log = self.session("up save wait idle:100000", "--stop-when", "saved", build="release")
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False))
        self.assertIn("hello-mun-godot3: leaving; count 1, saves confirmed ", log)
        self.assertEqual(self.on_the_card()["payload"], {"count": 1, "saves": 1})

    def test_a_stop_during_a_save_still_ends_in_time_and_the_card_is_whole(self):
        # The card keeps the save unanswered, and the stop comes while it does.
        record, _ = self.session("up up save idle:100000", "--hold-saves", "--stop-when", "saving", build="release")
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual((record["stop"]["requested"], record["stop"]["reason"], record["stop"]["killed"]),
                         (True, "stop", False))
        # The write that was under way finished: the card holds that save, whole.
        self.assertEqual(self.on_the_card()["payload"], {"count": 2, "saves": 1})

    def answered(self, case, *options):
        """A session whose save service is the stand-in of tests/godot3_service.py."""
        shutil.copyfile(BUILT["debug"], self.project / "build" / "mun-godot3")
        (self.project / "build" / "mun-godot3").chmod(0o755)
        (self.project / "mun-project.toml").write_text(PROJECT + 'entry = "run.sh"\ncontent = "build/content"\n')
        (self.project / "run.sh").write_text(
            "#!/bin/sh\n"
            f'python3 /opt/mun-devkit/tests/godot3_service.py "$HOME/other.sock" {case} &\n'
            'until [ -S "$HOME/other.sock" ]; do :; done\n'
            'MUN_SAVE_SOCKET="$HOME/other.sock" exec /work/build/mun-godot3\n')
        (self.project / "run.sh").chmod(0o755)
        record, log = self.simulate("--env", "MUN_HELLO_SCRIPT=up save wait quit", *options)
        self.assertEqual(record["result"], "exited", log)
        self.assertNotIn("ERROR", log)
        return log

    def test_an_answer_of_the_longest_line_allowed_is_read(self):
        self.assertIn("save confirmed: 7 bytes", self.answered("limit"))

    def test_an_answer_one_byte_too_long_is_refused_however_it_arrives(self):
        for case in ("over", "over-split"):
            with self.subTest(case=case):
                self.assertIn("save not confirmed: protocol", self.answered(case))

    def test_a_confirmed_save_whose_size_cannot_be_read_is_still_a_save(self):
        for case in ("odd-bytes", "half-bytes"):
            with self.subTest(case=case):
                self.assertIn("save confirmed: 0 bytes", self.answered(case))

    def test_a_service_that_never_answers_ends_in_the_adapter_s_own_timeout(self):
        # The time is the adapter's own limit for this request, which is what
        # is under test; the game goes on to its last step after it.
        log = self.answered("silent", "--env", "MUN_HELLO_SAVE_TIMEOUT_MS=200")
        self.assertIn("save not confirmed: timeout", log)
        self.assertIn("exit 0; count 1, saves confirmed 0", log)

    def test_a_link_named_game_pck_is_not_followed(self):
        content = self.project / "build" / "content"
        (content / "game.pck").rename(content / "real.pck")
        (content / "game.pck").symlink_to("real.pck")
        record, log = self.session("quit", build="release")
        self.assertIn("mun: no readable game.pck in the card's content (", log)
        self.assertNotIn("hello-mun-godot3", log)

    def test_a_game_with_its_pack_inside_the_executable_and_other_data_in_the_content(self):
        # The other shape a game may have: the engine says the content has no
        # pack and starts as it always does, which finds the one it carries.
        engine = BUILT["release"].read_bytes()
        inside = self.project / "inside.pck"
        PACK.write_pack(GAME, inside, inside=len(engine))
        pack = inside.read_bytes()
        content = self.project / "build" / "content"
        (content / "game.pck").unlink()
        (content / "levels.dat").write_bytes(b"data of the game's own")
        (self.project / "build" / "mun-godot3").write_bytes(engine + pack + struct.pack("<QI", len(pack), 0x43504447))
        (self.project / "build" / "mun-godot3").chmod(0o755)
        record, log = self.simulate("--env", "MUN_HELLO_SCRIPT=up up save wait quit")
        self.assertIn("mun: no readable game.pck in the card's content (", log)
        self.assertIn("save confirmed: ", log)
        self.assertEqual((record["result"], record["exit_code"]), ("exited", 0))
        self.assertEqual(self.on_the_card()["payload"], {"count": 2, "saves": 1})

    def test_the_library_the_engine_opens_to_draw_is_judged_by_the_mun_os_list(self):
        # The engine asks SDL for OpenGL ES, and SDL opens libGLESv2.so.2 by
        # name: nothing in the program says so. Whether a console has it is
        # MUN OS's list of the profile's packages, which names libgles2 from
        # the revision the devkit is pinned to and not before. The session's
        # library report puts it outside the profile exactly when the list of
        # the MUN OS in use does not name its package.
        record, _ = self.session("quit", "--libraries", build="release")
        account = record["libraries"]
        self.assertTrue(account["judged"])
        self.assertIn("libGLESv2.so.2", account["loaded"])
        outside = {found["library"]: found["package"] for found in account["outside_profile"]}
        source = MUN_OS / profile_record("linux-arm64-gl-v0")["source"]
        listed = {line.split("#")[0].strip() for line in source.read_text(encoding="utf-8").splitlines()}
        self.assertEqual(outside.get("libGLESv2.so.2"), None if "libgles2" in listed else "libgles2")
        self.assertNotIn("libSDL2-2.0.so.0", outside)

    def test_content_without_a_pack_is_said_and_the_engine_does_not_start_a_game(self):
        (self.project / "build" / "content" / "game.pck").rename(self.project / "build" / "content" / "other.pck")
        record, log = self.session("quit", build="release")
        self.assertIn("mun: no readable game.pck in the card's content (", log)
        self.assertNotIn("hello-mun-godot3", log)
        self.assertEqual(record["result"], "failed")

    def test_the_sample_builds_as_a_developer_builds_it_with_the_adapter_in_its_pack(self):
        # A copy: the sample's own build folder holds whatever its user has
        # made there, a simulated disk's saves among it, and is not a test's.
        sample = self.project / "sample"
        shutil.copytree(ROOT / "samples" / "hello-mun-godot3", sample, symlinks=True,
                        ignore=shutil.ignore_patterns("build"))
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, fixed arguments
            [sys.executable, str(ROOT / "mdk"), "build", "--project", str(sample)],
            capture_output=True, text=True, timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("check: passed", done.stdout)
        self.assertEqual((sample / "build" / "mun-godot3").read_bytes(), BUILT["release"].read_bytes())
        _, files = read_pack(sample / "build" / "content" / "game.pck")
        self.assertEqual(sorted(files), ["res://addons/mun/mun.gd", "res://main.gd", "res://main.tscn", "res://project.godot"])
        # The engine's licence texts go on the card with the game.
        texts = sorted((sample / "build" / "content" / "licenses").iterdir())
        self.assertEqual([text.name for text in texts], ["frt-LICENSE.txt", "godot-COPYRIGHT.txt", "godot-LICENSE.txt"])
        for text in texts:
            self.assertEqual(text.read_bytes(), (LOCAL / "mun" / "licenses" / text.name).read_bytes())
            self.assertGreater(text.stat().st_size, 500)

    def test_a_file_taken_out_of_the_game_is_not_in_the_next_build_s_pack(self):
        sample = self.project / "sample"
        shutil.copytree(ROOT / "samples" / "hello-mun-godot3", sample, symlinks=True,
                        ignore=shutil.ignore_patterns("build"))
        old = sample / "game" / "old-dialogue.txt"

        def build():
            done = subprocess.run(  # nosec B603, B607: make from PATH, as a developer runs it, no shell, fixed arguments
                ["make", "-C", str(sample), f"MUN_DEVKIT={ROOT}"], capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            return read_pack(sample / "build" / "content" / "game.pck")[1]

        old.write_text("a line the game no longer says")
        self.assertIn("res://old-dialogue.txt", build())
        old.unlink()
        self.assertEqual(sorted(build()), ["res://addons/mun/mun.gd", "res://main.gd", "res://main.tscn", "res://project.godot"])

    def test_the_sample_s_entry_is_the_engine_asked_for_each_time(self):
        # make compares dates; the two engines have the same target. Asking
        # for the other one must replace it, in both directions, with no clean.
        sample = ROOT / "samples" / "hello-mun-godot3"
        out = self.project / "out"
        for engine in ("release", "debug", "release", "debug"):
            done = subprocess.run(  # nosec B603, B607: make from PATH, as a developer runs it, no shell, fixed arguments
                ["make", "-C", str(sample), f"BUILD={out}", f"ENGINE={BUILT[engine].name}", f"MUN_DEVKIT={ROOT}"],
                capture_output=True, text=True, timeout=300)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual((out / "mun-godot3").read_bytes(), BUILT[engine].read_bytes(), engine)

    def test_the_shipped_engine_is_hardened_and_inside_the_profile(self):
        shutil.copyfile(BUILT["release"], self.project / "build" / "mun-godot3")
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, fixed arguments
            [sys.executable, str(ROOT / "mdk"), "check", "--project", str(self.project), "--json"],
            capture_output=True, text=True, timeout=300)
        report = json.loads(done.stdout[done.stdout.index("{"):])
        self.assertEqual(report["errors"], [], done.stdout)
        # The one remark: mdk did not see this program compiled, so the option
        # that leaves no mark in a program is known from the build's record only.
        self.assertEqual([warning["code"] for warning in report["warnings"]], ["W-HARDEN-BUILD"])
        self.assertEqual(done.returncode, 0)
        record = (LOCAL / "mun" / "build.txt").read_text(encoding="utf-8")
        self.assertIn("-fstack-clash-protection", record)
        self.assertLess((self.project / "build" / "mun-godot3").stat().st_size, 64 * 1024 * 1024)


@needs(built())
class SocketStream(Sessions):
    """The module's stream itself, with the calls that wait, driven by a
    small project against the session's save service."""

    def facts(self, *options):
        (self.project / "mun-project.toml").write_text(PROJECT + 'entry = "run.sh"\n')
        (self.project / "run.sh").write_text(STREAM_PROBE.format(release=PIN["frt"]))
        (self.project / "run.sh").chmod(0o755)
        record, log = self.simulate(*options)
        self.assertEqual(record["result"], "exited", log)
        self.assertNotIn("ERROR:", log)                  # the engine's own reports; the stream's names have no colon
        return [line[len("stream: "):] for line in log.splitlines() if line.startswith("stream: ")]

    BEFORE = ["a relative path: ERR_INVALID_PARAMETER", "a path too long for a socket: ERR_INVALID_PARAMETER",
              "no socket there: ERR_CANT_CONNECT", "then error", "put while not connected: ERR_UNCONFIGURED",
              "available while not connected: 0", "connect: OK", "then connected", "put: OK"]

    def test_a_whole_request_and_its_answer(self):
        facts = self.facts()
        self.assertEqual(facts[:len(self.BEFORE)], self.BEFORE)
        self.assertEqual(facts[len(self.BEFORE)], "get: OK")
        answer = json.loads(facts[len(self.BEFORE) + 1][len("answer: "):])
        self.assertEqual((answer["type"], answer["ok"]), ("saved", True))
        self.assertEqual(facts[-1], "after disconnecting: none")
        self.assertEqual(self.on_the_card()["payload"], {"n": 1})

    def test_a_peer_that_closes_is_an_end_of_file(self):
        # The service closes the connection unanswered, and the read says so.
        facts = self.facts("--fail", "closed:1")
        self.assertEqual(facts[len(self.BEFORE):], ["get: ERR_FILE_EOF", "then none", "after disconnecting: none"])

    def test_writing_to_a_peer_that_closed_is_an_error_and_not_a_signal(self):
        # Without MSG_NOSIGNAL the process would die by SIGPIPE at that write.
        facts = self.facts("--fail", "closed:1", "--env", "STREAM_WRITE_ON=1")
        self.assertEqual(facts[len(self.BEFORE):], ["writing to a peer that closed: ERR_CONNECTION_ERROR", "then error"])

    def test_a_wait_for_an_answer_that_does_not_come_gives_up(self):
        # The card keeps the save unanswered. A call that waits must return:
        # a game stuck in it could not answer a console's stop.
        facts = self.facts("--hold-saves")
        self.assertEqual(facts[len(self.BEFORE):], ["get: ERR_TIMEOUT", "waited its limit: True", "then connected",
                                                    "after disconnecting: none"])



@needs(built())
class ClockWrap(Sessions):
    """The engine's count of milliseconds has 32 bits: 2^32 ms after the
    engine started (49.7 days) it starts again from 0. A limit computed from
    it just before that moment never comes, or comes at once. Both waits
    that have a limit, the module's blocking read and the adapter's save,
    are started 600 ms before that moment with the console holding the save,
    so each can only end at its limit, after the moment has passed. The
    engine is the one games ship with; a library loaded for the test moves
    its clock forward so that the moment comes seconds after the start."""

    CROSSING = 2 ** 32 * 1000      # the moment, in the engine's microseconds: 4,294,967,296,000
    LIMIT = 2000 * 1000            # each wait's limit: the module's BLOCK_LIMIT_MS, the adapter's timeout_ms
    AHEAD = 8 * 1000 * 1000        # how long before the moment the clock is put at the start

    def wait(self, probe):
        (self.project / "mun-project.toml").write_text(PROJECT + 'entry = "run.sh"\n')
        (self.project / "run.sh").write_text(CLOCK_PROBE.format(shift=self.CROSSING - self.AHEAD,
                                                                release=PIN["frt"]))
        (self.project / "run.sh").chmod(0o755)
        # The console holds the save; the run's bound only ends a wait that never would.
        record, log = self.simulate("--hold-saves", "--timeout", "90", "--env", f"CLOCK_PROBE={probe}")
        self.assertFalse(record["stop"]["requested"], log)                          # it ended on its own
        facts = dict(line[len("clock: "):].split(" ", 1) for line in log.splitlines() if line.startswith("clock: "))
        start = int(facts["start"])
        self.assertTrue(self.CROSSING - self.AHEAD <= start < self.CROSSING, log)    # the clock did move
        self.assertIn(probe, facts, log)
        name, _, before, _, after = facts[probe].split(" ")
        before, after = int(before), int(after)
        self.assertLess(before, self.CROSSING, log)
        self.assertGreaterEqual(after, self.CROSSING, log)
        self.assertGreaterEqual(after - before, self.LIMIT, log)
        self.assertEqual(record["result"], "exited", log)
        self.assertNotIn("ERROR:", log)
        return name

    def test_the_stream_s_blocking_read_waits_its_limit_across_the_moment(self):
        self.assertEqual(self.wait("stream"), "ERR_TIMEOUT")

    def test_the_adapter_s_save_waits_its_limit_across_the_moment(self):
        self.assertEqual(self.wait("adapter"), "TIMEOUT")


if __name__ == "__main__":
    unittest.main()
