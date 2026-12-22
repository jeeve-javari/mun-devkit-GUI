# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A game's own MUN build of the Godot 4 engine (engines/godot/template):
its modules, its fixes to the engine and its switches, given to the recipe
that builds the standard engine.

What the recipe refuses, what it lists as its inputs and how it checks an
engine before a game takes it is read here on any computer: that part runs
no container and needs no engine source. What it builds is read from an
engine built with the module and the fix in tests/godot4-engine, when that
engine is there (`tests/godot4-engine/build.sh`, which CI runs too).

Skipped, with the reason, without that engine, with one built from other
sources than these, or without the SDK environment; under MDK_REQUIRE_ALL=1
those fail instead. The standard build's own journey is
tests/test_godot.py's."""

import hashlib
import importlib.util
import json
import shutil
import stat
import subprocess  # nosec B404: runs the recipe as a developer would
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Optional

from support import MUN_OS, ROOT, isolate_git, needs, unavailable

from mdk import checks, container, elf
from mdk.errors import MdkError

TEMPLATE = ROOT / "engines" / "godot" / "template"
GAME = ROOT / "tests" / "godot4-engine"
OUT = ROOT / ".local" / "probe-engine"
NAME = "probe-godot4"
SH = shutil.which("sh") or "/bin/sh"
ASKED = ["--name", NAME, "--modules", str(GAME / "modules"), "--patches", str(GAME / "patches"),
         "--option", "module_mp3_enabled=no", "--option", "fontconfig=no"]
# What the fix in tests/godot4-engine/patches defines, read from that file.
FIX = int((GAME / "patches" / "0001-probe-fix.patch").read_text(encoding="utf-8").split("#define MUN_PROBE_FIX ")[1].split()[0])


def recipe(*arguments: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(  # nosec B603: sh by the full path which() found, this repository's recipe, arguments the test wrote
        [SH, str(TEMPLATE / "build.sh"), *arguments], capture_output=True, text=True, cwd=cwd, timeout=120)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs_module():
    """The recipe's own reader of inputs and records, as a module."""
    spec = importlib.util.spec_from_file_location("godot4_inputs", TEMPLATE / "inputs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Asked(unittest.TestCase):
    """What a game may ask of the recipe, judged before anything is fetched
    or built."""

    def setUp(self):
        isolate_git(self)
        self.holder = Path(tempfile.mkdtemp(prefix="godot-engine-"))
        self.addCleanup(shutil.rmtree, self.holder, True)
        self.out = self.holder / "engine"

    def game(self) -> Path:
        """A copy of the tests' game inputs, to change."""
        shutil.copytree(GAME, self.holder / "game")
        return self.holder / "game"

    def refused(self, *arguments: str) -> str:
        done = recipe(*arguments)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertFalse(self.out.exists(), "a refused build left its folder")
        return done.stderr

    def stamp(self, *arguments: str, variant: str = "vulkan") -> str:
        done = recipe(variant, "--out", str(self.out), *arguments, "--stamp")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertRegex(done.stdout, r"\A[0-9a-f]{64}\n\Z")
        self.assertFalse(self.out.exists(), "--stamp builds nothing and makes no folder")
        return done.stdout.strip()

    def test_a_game_s_engine_never_goes_to_the_standard_folder(self):
        for arguments in (["--name", "mine"], ["--modules", str(GAME / "modules")], ["--patches", str(GAME / "patches")],
                          ["--option", "fontconfig=no"], ["--stamp"], ["gl", "--stamp"]):
            with self.subTest(arguments=arguments):
                self.assertIn("--out DIR", self.refused(*arguments))

    def test_what_makes_the_build_a_mun_build_is_not_a_game_s(self):
        for option in ("ccflags=-O0", "production=no", "target=editor", "optimize=speed", "lto=none", "vulkan=no",
                       "disable_path_overrides=yes", "custom_modules=/elsewhere", "linkflags=-static", "CC=clang",
                       "module_mun_enabled=no", "fontconfig=maybe", "fontconfig", "fontconfig=no extra=yes"):
            with self.subTest(option=option):
                self.assertIn(f"--option {option}", self.refused("--out", str(self.out), "--option", option))

    def test_the_words_it_does_not_know_are_said(self):
        self.assertIn("vulkan or gl, not metal", self.refused("metal"))
        self.assertIn("--fast is not an option", self.refused("--out", str(self.out), "--fast"))
        self.assertIn("--out needs a value", self.refused("--out"))
        self.assertIn("--name", self.refused("--out", str(self.out), "--name", "../engine"))

    def test_a_folder_that_holds_no_module_or_no_fix_is_refused(self):
        game = self.game()
        self.assertIn("no such folder", self.refused("--out", str(self.out), "--modules", str(game / "nowhere")))
        self.assertIn("no *.patch file", self.refused("--out", str(self.out), "--patches", str(game / "modules")))
        self.assertIn("no module in it", self.refused("--out", str(self.out), "--modules", str(game / "patches")))
        (game / "modules" / "mun_probe" / "SCsub").unlink()
        self.assertIn("mun_probe has no SCsub", self.refused("--out", str(self.out), "--modules", str(game / "modules")))

    def test_the_devkit_s_module_cannot_be_replaced(self):
        game = self.game()
        (game / "modules" / "mun_probe").rename(game / "modules" / "mun")
        self.assertIn("mun cannot be a game's module", self.refused("--out", str(self.out), "--modules", str(game / "modules")))

    def test_the_stamp_is_of_the_inputs_and_of_nothing_else(self):
        asked = self.stamp(*ASKED)
        self.assertEqual(self.stamp(*ASKED), asked)
        self.out = self.holder / "another folder"
        self.assertEqual(self.stamp(*ASKED), asked)                     # where the engine goes is not an input
        self.assertNotEqual(self.stamp(*ASKED, variant="gl"), asked)
        self.assertNotEqual(self.stamp(*ASKED[:-2]), asked)             # one switch fewer
        self.assertNotEqual(self.stamp(*ASKED, "--option", "x11=no"), asked)
        self.assertNotEqual(self.stamp("--name", "other", *ASKED[2:]), asked)

    def test_the_stamp_follows_every_file_a_game_gives(self):
        game = self.game()
        asked = ["--modules", str(game / "modules"), "--patches", str(game / "patches")]
        first = self.stamp(*asked)
        self.assertEqual(self.stamp("--modules", str(GAME / "modules"), "--patches", str(GAME / "patches")), first)
        source = game / "modules" / "mun_probe" / "register_types.cpp"
        source.write_text(source.read_text(encoding="utf-8") + "// changed\n", encoding="utf-8")
        second = self.stamp(*asked)
        self.assertNotEqual(second, first)
        fix = game / "patches" / "0001-probe-fix.patch"
        fix.write_text(fix.read_text(encoding="utf-8").replace(str(FIX), str(FIX + 1)), encoding="utf-8")
        third = self.stamp(*asked)
        self.assertNotEqual(third, second)
        (game / "modules" / "mun_probe" / "notes.txt").write_text("a file more\n", encoding="utf-8")
        self.assertNotEqual(self.stamp(*asked), third)

    def test_sources_a_module_links_in_are_read_through_the_link(self):
        game = self.game()
        kept = self.holder / "kept elsewhere"
        kept.mkdir()
        (kept / "rules.h").write_text("#define RULES 1\n", encoding="utf-8")
        copied = game / "modules" / "mun_probe" / "core"
        shutil.copytree(kept, copied)
        as_a_copy = self.stamp("--modules", str(game / "modules"))
        shutil.rmtree(copied)
        copied.symlink_to(kept, target_is_directory=True)
        self.assertEqual(self.stamp("--modules", str(game / "modules")), as_a_copy)
        (kept / "rules.h").write_text("#define RULES 2\n", encoding="utf-8")
        self.assertNotEqual(self.stamp("--modules", str(game / "modules")), as_a_copy)



class Verified(unittest.TestCase):
    """--verify, and --copy-to after it: a game takes its engine only when
    the engine's record names these sources and the bytes of the engine and
    of its compile commands are the ones the record names. The engine and
    its commands here are files of the test's own and its record holds the
    lines build.sh writes that the check reads (`  SHA256  NAME` and
    `  SHA256  compile-commands-NAME.json` under `sha256:`, and
    `inputs: STAMP`); the record of a real build is read the same way in
    Built below."""

    ENGINE = b"\x7fELF an engine, as far as this test goes\n" * 512
    COMMANDS = b'{"format": "mdk-compile-commands/1", "commands": [["cc", "-c", "a.c"]]}\n'

    def setUp(self):
        isolate_git(self)
        self.holder = Path(tempfile.mkdtemp(prefix="godot-verify-"))
        self.addCleanup(shutil.rmtree, self.holder, True)
        self.out = self.holder / "engine"
        self.out.mkdir()
        self.engine, self.record = self.out / NAME, self.out / f"build-{NAME}.txt"
        self.commands = self.out / f"compile-commands-{NAME}.json"
        self.engine.write_bytes(self.ENGINE)
        self.commands.write_bytes(self.COMMANDS)
        self.stamp = recipe("--out", str(self.out), *ASKED, "--stamp").stdout.strip()
        self.write_record(hashlib.sha256(self.ENGINE).hexdigest(), self.stamp)

    def write_record(self, engine: str, stamp: str, extra: str = "", commands: Optional[str] = None) -> None:
        commands = hashlib.sha256(self.COMMANDS).hexdigest() if commands is None else commands
        listed = f"  {commands}  {self.commands.name}\n" if commands else ""
        self.record.write_text(f"The MUN build of the Godot 4 engine: {NAME}\nsha256:\n  {engine}  {NAME}\n{listed}"
                               f"{extra}modules, in the order the engine starts them:\n  mun\ninputs: {stamp}\n"
                               f"  recipe (sha256):\n    {'0' * 64}  {NAME}\n", encoding="utf-8")

    def verify(self, *more: str, asked=ASKED):
        return recipe("--out", str(self.out), *asked, "--verify", *more)

    def not_this_engine(self, *more: str, asked=ASKED) -> str:
        done = self.verify(*more, asked=asked)
        self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
        return done.stderr

    def test_the_engine_its_record_names_built_from_these_sources_is_taken(self):
        done = self.verify()
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("built from these sources, and the engine its record names", done.stdout)

    def test_an_engine_built_from_other_sources_is_stale(self):
        self.assertIn("built from other sources than these", self.not_this_engine(asked=ASKED[:-2]))
        game = self.holder / "game"
        shutil.copytree(GAME, game)
        source = game / "modules" / "mun_probe" / "register_types.cpp"
        source.write_text(source.read_text(encoding="utf-8") + "// changed\n", encoding="utf-8")
        changed = ["--name", NAME, "--modules", str(game / "modules"), "--patches", str(GAME / "patches"), *ASKED[6:]]
        self.assertIn("built from other sources than these", self.not_this_engine(asked=changed))

    def test_an_engine_replaced_or_cut_short_is_not_the_one_built(self):
        for case, data in (("replaced, same length", self.ENGINE[:-1] + b"?"), ("cut short", self.ENGINE[:4096]),
                           ("empty", b""), ("another file", b"different executable\n")):
            with self.subTest(case=case):
                self.engine.write_bytes(data)
                self.assertIn("is not the engine its record names", self.not_this_engine())

    def test_without_its_engine_or_its_record_nothing_is_taken(self):
        self.engine.unlink()
        self.assertIn("no engine beside its record", self.not_this_engine())
        self.engine.write_bytes(self.ENGINE)
        self.record.unlink()
        self.assertIn("no record of a build there", self.not_this_engine())

    def test_a_record_that_names_the_engine_twice_or_not_at_all_is_no_record(self):
        good = hashlib.sha256(self.ENGINE).hexdigest()
        stamp = recipe("--out", str(self.out), *ASKED, "--stamp").stdout.strip()
        self.write_record(good, stamp, extra=f"  {'1' * 64}  {NAME}\n")
        self.assertIn("is not a record of build.sh", self.not_this_engine())
        self.write_record(good, stamp, extra=f"inputs: {stamp}\n")
        self.assertIn("is not a record of build.sh", self.not_this_engine())
        self.record.write_text(f"inputs: {stamp}\n", encoding="utf-8")
        self.assertIn("is not a record of build.sh", self.not_this_engine())

    def test_compile_commands_missing_changed_or_not_named_are_not_taken(self):
        target = self.holder / "build" / NAME
        for case, change in (("missing", lambda: self.commands.unlink()),
                             ("changed", lambda: self.commands.write_bytes(self.COMMANDS + b" "))):
            with self.subTest(case=case):
                change()
                self.assertIn("not the compile commands the record names", self.not_this_engine("--copy-to", str(target)))
                self.assertFalse(target.parent.exists())                # nothing copied, the commands included
                self.commands.write_bytes(self.COMMANDS)
        # A record of the recipe before it wrote them: no commands named.
        self.write_record(hashlib.sha256(self.ENGINE).hexdigest(), self.stamp, commands="")
        self.assertIn("is not a record of build.sh", self.not_this_engine())

    def test_the_copy_is_the_engine_checked_again(self):
        target = self.holder / "game" / "build" / NAME
        done = self.verify("--copy-to", str(target))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("checked after the copy", done.stdout)
        self.assertEqual(target.read_bytes(), self.ENGINE)
        self.assertTrue(target.stat().st_mode & stat.S_IXUSR)
        # Its compile commands beside it, under the name mdk check reads beside a project's entry.
        commands = target.parent / checks.COMMANDS_FILE
        self.assertEqual(commands.read_bytes(), self.COMMANDS)
        self.assertFalse(commands.stat().st_mode & stat.S_IXUSR)
        self.assertEqual(sorted(path.name for path in target.parent.iterdir()), sorted([NAME, checks.COMMANDS_FILE]))

    def test_an_engine_not_taken_is_not_copied_and_the_old_copy_stays(self):
        target = self.holder / "build" / NAME
        target.parent.mkdir()
        target.write_bytes(b"the copy from before\n")
        self.engine.write_bytes(self.ENGINE[:100])
        self.not_this_engine("--copy-to", str(target))
        self.assertEqual(target.read_bytes(), b"the copy from before\n")
        self.assertEqual(sorted(path.name for path in target.parent.iterdir()), [NAME])

    def test_a_copy_whose_bytes_differ_does_not_take_the_place_of_the_old_one(self):
        # What a copy that went wrong leaves, by the copy's own check: the
        # engine is changed between the check and the copy, as if replaced then.
        target = self.holder / "build" / NAME
        target.parent.mkdir()
        target.write_bytes(b"the copy from before\n")
        reader = inputs_module()
        wanted = hashlib.sha256(b"what the record named\n").hexdigest()
        with self.assertRaises(reader.NotThisEngine) as refused:
            reader.copy_checked(self.engine, wanted, target)
        self.assertIn("is left as it was", str(refused.exception))
        self.assertEqual(target.read_bytes(), b"the copy from before\n")
        self.assertEqual(sorted(path.name for path in target.parent.iterdir()), [NAME])

    def test_copy_only_what_is_checked_and_only_to_a_file(self):
        done = recipe("--out", str(self.out), *ASKED, "--copy-to", str(self.holder / "x"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("give --verify too", done.stderr)
        done = self.verify("--copy-to", str(self.holder))
        self.assertEqual(done.returncode, 2)
        self.assertIn("a folder", done.stderr)
        done = recipe("--out", str(self.out), *ASKED, "--verify", "--stamp")
        self.assertEqual(done.returncode, 2)
        self.assertIn("not both", done.stderr)
        self.assertFalse((self.holder / "x").exists())



class Commands(unittest.TestCase):
    """commands.py, which build.sh runs on the engine build's compilation
    database: each command as its arguments, in the order of the sources,
    with the SHA-256 of the program they built."""

    def setUp(self):
        self.holder = Path(tempfile.mkdtemp(prefix="godot-commands-"))
        self.addCleanup(shutil.rmtree, self.holder, True)
        self.program = self.holder / "engine"
        self.program.write_bytes(b"\x7fELF the engine\n")

    def convert(self, entries):
        database = self.holder / "compile_commands.json"
        database.write_text(json.dumps(entries), encoding="utf-8")
        return subprocess.run(  # nosec B603: this Python and this repository's script, fixed arguments
            [sys.executable, str(TEMPLATE / "commands.py"), str(database), str(self.program)],
            capture_output=True, text=True, timeout=60)

    def test_each_command_as_its_arguments_in_the_order_of_the_sources(self):
        done = self.convert([
            {"directory": "/build", "file": "core/b.cpp", "output": "core/b.o",
             "command": "g++ -o core/b.o -c -Os \"-DNAME=two words\" core/b.cpp"},
            {"directory": "/build", "file": "core/a.c", "arguments": ["gcc", "-o", "core/a.o", "-c", "core/a.c"]},
        ])
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        said = json.loads(done.stdout)
        self.assertEqual(said["format"], "mdk-compile-commands/1")
        self.assertEqual(said["program_sha256"], hashlib.sha256(self.program.read_bytes()).hexdigest())
        self.assertEqual(said["commands"], [["gcc", "-o", "core/a.o", "-c", "core/a.c"],
                                            ["g++", "-o", "core/b.o", "-c", "-Os", "-DNAME=two words", "core/b.cpp"]])
        self.assertEqual(len(done.stdout.splitlines()), 2 + len(said["commands"]) + 1)   # one command a line

    def test_a_database_with_no_command_gives_no_record(self):
        done = self.convert([])
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("lists no command", done.stderr)

def built() -> str:
    record = OUT / f"build-{NAME}.txt"
    if not (OUT / NAME).is_file() or not record.is_file():
        return "the engine of tests/godot4-engine is not built (run tests/godot4-engine/build.sh)"
    now = recipe("--out", str(OUT), *ASKED, "--stamp").stdout.strip()
    if f"inputs: {now}\n" not in record.read_text(encoding="utf-8"):
        return f"the engine in {OUT.relative_to(ROOT)} was built from other sources than these: build it again"
    try:
        if not container.image_exists():
            return "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message
    return ""


# The number client/c/mun.h gives MUN_BUSY, which the client names "busy"
# (mun_status_name()): what the game's module is asked to name.
BUSY = int((ROOT / "client" / "c" / "mun.h").read_text(encoding="utf-8").split("MUN_BUSY = ")[1].split()[0])
SCRIPT = """extends SceneTree


func _init() -> void:
	print("probe=", ClassDB.class_exists("MunProbe"), " mp3=", ClassDB.class_exists("AudioStreamMP3"))
	if ClassDB.class_exists("MunProbe"):
		print("fix=", ClassDB.class_call_static("MunProbe", "fix"))
		print("client=", ClassDB.class_call_static("MunProbe", "client", %d))
	quit()
""" % BUSY


@needs(built())
class Built(unittest.TestCase):
    """The engine the recipe made from the tests' module, fix and switches."""

    @classmethod
    def setUpClass(cls):
        cls.record = (OUT / f"build-{NAME}.txt").read_text(encoding="utf-8")

    def setUp(self):
        isolate_git(self)

    def said(self, engine: str) -> str:
        """What the script above prints, run by `engine` (a path inside the
        environment) with no display, in a project that holds nothing else."""
        work = Path(tempfile.mkdtemp(prefix="godot-engine-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, work, True)
        (work / "probe.gd").write_text(SCRIPT, encoding="utf-8")
        (work / "project.godot").write_text("config_version=5\n", encoding="utf-8")   # a release engine runs a project
        done = container.run([engine, "--headless", "--audio-driver", "Dummy", "--path", "/work", "--script",
                              "res://probe.gd"], work, MUN_OS, capture=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def test_the_folder_holds_the_engine_its_texts_and_its_record_and_nothing_else(self):
        self.assertEqual(sorted(path.name for path in OUT.iterdir()),
                         sorted([NAME, f"build-{NAME}.log", f"build-{NAME}.txt", f"compile-commands-{NAME}.json",
                                 "licenses"]))
        self.assertEqual(sorted(path.name for path in (OUT / "licenses").iterdir()),
                         ["godot-COPYRIGHT.txt", "godot-LICENSE.txt"])
        self.assertIn(f"  {sha256(OUT / NAME)}  {NAME}\n", self.record)

    def test_the_record_lists_every_file_the_game_gave(self):
        for folder, title in ((GAME / "modules", "game modules (sha256):"), (GAME / "patches", "game patches (sha256):")):
            self.assertIn(f"  {title}\n", self.record)
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    self.assertIn(f"    {sha256(path)}  {path.relative_to(folder).as_posix()}\n", self.record)
        self.assertIn("  game options: module_mp3_enabled=no fontconfig=no\n", self.record)
        # The devkit's own part, as for the standard engine: its options, its hardening and its module.
        self.assertIn("options: platform=linuxbsd target=template_release arch=arm64 production=yes", self.record)
        self.assertIn("compiler options: -fstack-protector-strong", self.record)
        self.assertIn(f"    {sha256(TEMPLATE / 'modules' / 'mun' / 'mun_main.cpp')}  modules/mun/mun_main.cpp\n", self.record)

    def test_the_engine_built_passes_its_own_check_and_its_copy_is_it(self):
        target = Path(tempfile.mkdtemp(prefix="godot-engine-")) / NAME
        self.addCleanup(shutil.rmtree, target.parent, True)
        done = subprocess.run(  # nosec B603: sh by the full path which() found, this repository's script, fixed arguments
            [SH, str(GAME / "build.sh"), "--verify", "--copy-to", str(target)], capture_output=True, text=True,
            timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sha256(target), sha256(OUT / NAME))
        self.assertIn(f"  {sha256(target)}  {NAME}\n", self.record)
        self.assertEqual(sha256(target.parent / checks.COMMANDS_FILE), sha256(OUT / f"compile-commands-{NAME}.json"))

    def test_every_object_was_compiled_with_the_devkit_s_options_and_the_record_says_so(self):
        commands = OUT / f"compile-commands-{NAME}.json"
        said = json.loads(commands.read_text(encoding="utf-8"))
        self.assertEqual(said["program_sha256"], sha256(OUT / NAME))
        self.assertIn(f"  {sha256(commands)}  {commands.name}\n", self.record)
        self.assertIn(f"the command of each of the engine's {len(said['commands'])} objects\n", self.record)
        # The same judgement mdk check makes of a C game's commands, and the game's own module among them.
        self.assertEqual(checks.check_build_commands(said["commands"], "aarch64"), [])
        compiled = {word for words in said["commands"] for word in words if word.endswith(".cpp")}
        for source in sorted((GAME / "modules" / "mun_probe").glob("*.cpp")):
            self.assertTrue(any(word.endswith(f"mun_probe/{source.name}") for word in compiled), source.name)

    def test_the_game_s_engine_is_hardened_as_the_standard_one(self):
        found = checks.hardening(elf.read(OUT / NAME))
        self.assertEqual([label for label, ok, _ in found if not ok], [])
        self.assertEqual(len(found), 6)                                 # every property mdk check reads

    def test_the_engine_starts_the_devkit_s_module_and_the_game_s(self):
        order = self.record.split("modules, in the order the engine starts them:\n")[1].split("inputs:")[0].split()
        self.assertIn("mun", order)
        self.assertIn("mun_probe", order)
        self.assertNotIn("mp3", order)

    def test_the_game_s_module_fix_and_switch_are_in_the_engine(self):
        said = self.said(f"/opt/mun-devkit/{(OUT / NAME).relative_to(ROOT).as_posix()}")
        self.assertIn("probe=true mp3=false\n", said)
        self.assertIn(f"fix={FIX}\n", said)
        self.assertIn("client=busy\n", said)                       # the engine's client, from the game's module

    def test_the_standard_engine_has_none_of_it(self):
        standard = ROOT / ".local" / "godot" / "4.7.2-stable" / "mun" / "mun-godot4"
        if not standard.is_file():
            return unavailable(self, "the MUN build of Godot 4 is not there (run engines/godot/template/build.sh)")
        self.assertIn("probe=false mp3=true\n", self.said(f"/opt/mun-devkit/{standard.relative_to(ROOT).as_posix()}"))
        self.assertEqual(sorted(path.name for path in standard.parent.iterdir() if NAME in path.name), [])


if __name__ == "__main__":
    unittest.main()
