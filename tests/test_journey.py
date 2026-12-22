# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The whole way from nothing to a saved game, through `mdk` alone: start a
project, build it for a console, check it, make its card, play a session
that saves, and play another that restores.

Each step is the command a developer types. The sessions run in the session
simulator inside the SDK environment; the card is made and read back by
MUN OS's own tool. What it does not show is the game on a console.

Skipped, with the reason, without the SDK environment or e2fsprogs."""

import errno
import functools
import json
import os
import shlex
import shutil
import stat
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import MUN_OS, ROOT, isolate_git, needs, packed_as

from mdk import checks, container, elf, new, osrepo
from mdk.errors import MdkError

STAR_WELL = packed_as("star-well")      # the package or the disk image, by the MUN OS in use


def ready() -> str:
    try:
        if not container.image_exists():
            return "the SDK environment is not built (run `./mdk env build`)"
        osrepo.mun_card(MUN_OS).image.find_tool("mke2fs")
    except MdkError as exc:
        return exc.message
    except Exception as exc:
        return f"e2fsprogs is not installed ({exc})"
    return ""


def mdk(*arguments, cwd=None):
    return subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
        [sys.executable, str(ROOT / "mdk"), *arguments], capture_output=True, text=True,
        cwd=cwd, timeout=600)


@needs(ready())
class Journey(unittest.TestCase):
    def setUp(self):
        isolate_git(self)
        # Under the devkit, where the environment can reach it.
        (ROOT / ".local").mkdir(exist_ok=True)
        self.holder = Path(tempfile.mkdtemp(prefix="journey-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.holder, True)
        self.project = self.holder / "star-well"

    def step(self, *arguments):
        done = mdk(*arguments, cwd=self.project if self.project.is_dir() else self.holder)
        self.assertEqual(done.returncode, 0, f"mdk {' '.join(arguments)}\n{done.stdout}\n{done.stderr}")
        return done.stdout + done.stderr

    def test_create_build_check_pack_play_save_restore(self):
        self.step("new", "star-well", "--title", "Star Well", "--id", "org.example.star-well")
        lock = json.loads((self.project / "mun-devkit.lock.json").read_text())
        self.assertEqual(lock["profile"], "linux-arm64-gl-v0")

        self.step("build")
        checked = self.step("check")
        self.assertIn("check: passed", checked)
        # No finding of the check's own. That the MUN OS in use is not the pinned one is said on a line
        # of its own, by every command, and is no finding about the project.
        self.assertNotRegex(checked, r"(?m)^W-[A-Z]")
        self.assertNotIn("warning(s)", checked)
        # A started project compiles its own program: it requires the
        # devkit's hardening, and its build carried every option.
        self.assertIn('hardening = "required"', (self.project / "mun-project.toml").read_text())
        self.assertEqual([label for label, ok, _ in checks.hardening(elf.read(self.project / "build" / "star-well"))
                          if ok is not True], [])
        commands = json.loads((self.project / "build" / checks.COMMANDS_FILE).read_text())["commands"]
        self.assertTrue(commands)
        self.assertEqual(checks.check_build_commands(commands), [])
        for flag in ("-fstack-protector-strong", "-fstack-clash-protection", "-D_FORTIFY_SOURCE=3",
                     "-mbranch-protection=standard", "-Wl,-z,relro", "-Wl,-z,now", "-Wl,-z,noexecstack"):
            self.assertIn(flag, commands[0])
        packed = self.step("pack")
        self.assertIn("Star Well (org.example.star-well) v0.1.0, linux-arm64-gl-v0, entry content/star-well", packed)
        record = json.loads((self.project / "build" / "star-well.card.json").read_text())
        self.assertEqual(record["card"]["id"], "org.example.star-well")
        # The loader is named too: on AArch64 the stack protector's canary lives in it.
        self.assertEqual(record["entry_needs"], ["libSDL2-2.0.so.0", "libopenal.so.1", "libm.so.6", "libc.so.6",
                                                 "ld-linux-aarch64.so.1"])

        first = self.step("sim", "--container", "--fresh", "--timeout", "120", "--env", "MUN_HELLO_HEADLESS=1",
                          "--env", "MUN_HELLO_SCRIPT=up up up save wait quit")
        self.assertIn("card org.example.star-well", first)
        self.assertIn("content: hello.cfg read", first)
        self.assertIn("restore: no_save", first)
        self.assertIn("save confirmed", first)
        self.assertIn("game exited (0)", first)
        save = self.project / "build" / "sim-card" / "saves" / "org.example.star-well" / "save.json"
        self.assertEqual(json.loads(save.read_text())["payload"], {"count": 3, "saves": 1})

        second = self.step("sim", "--container", "--timeout", "120", "--env", "MUN_HELLO_HEADLESS=1",
                           "--env", "MUN_HELLO_SCRIPT=up save wait quit")
        self.assertIn("restore: ok (count 3, saves 1)", second)
        self.assertIn("save restored", second)
        self.assertEqual(json.loads(save.read_text())["payload"], {"count": 4, "saves": 2})

        # The same sources give the same program and the same package: the
        # project, copied without its build into two clean folders, is built
        # and packed in each. Each build log holds the compiler's command, so
        # each folder was compiled, not found up to date. A third copy built
        # with another optimisation level gives another program: the
        # comparison is one that can fail.
        entry = (self.project / "build" / "star-well").read_bytes()
        first, second = self.built_apart("again-1"), self.built_apart("again-2")
        self.assertEqual((first / "build" / "star-well").read_bytes(), entry)
        self.assertEqual((second / "build" / "star-well").read_bytes(), entry)
        for copy in (first, second):
            done = mdk("pack", cwd=copy)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            again = json.loads((copy / "build" / "star-well.card.json").read_text())
            self.assertEqual(again["image_sha256"], record["image_sha256"])
        other = self.built_apart("control", ("CFLAGS     ?= -O2 -g0", "CFLAGS     ?= -O1 -g0"))
        self.assertNotEqual((other / "build" / "star-well").read_bytes(), entry)

    def built_apart(self, name, change=None):
        """The project copied, without its build, beside it (so the way to the
        devkit its Makefile names still holds), with `change` (old, new) made
        to its Makefile, and built there."""
        copy = self.holder / name
        shutil.copytree(self.project, copy, ignore=shutil.ignore_patterns("build", "build-host"))
        if change:
            makefile = copy / "Makefile"
            text = makefile.read_text(encoding="utf-8")
            self.assertIn(change[0], text)
            makefile.write_text(text.replace(change[0], change[1]), encoding="utf-8")
        done = mdk("build", cwd=copy)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(checks.compiler_commands((copy / "build" / "build.log").read_text(encoding="utf-8")))
        return copy

    def test_the_commands_new_prints_and_writes_work_as_they_are_from_a_folder_with_spaces(self):
        # No mdk on the PATH, and a space in the way there: each line is given
        # to a shell exactly as mdk printed it and as the project's README has it.
        place = self.holder / "my games"
        place.mkdir()
        environment = {**os.environ, "PATH": "/usr/local/bin:/usr/bin:/bin"}
        made = mdk("new", "star-well", cwd=place)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        printed = [line[9:] for line in made.stdout.splitlines() if line.startswith(("next     ", "         "))]
        self.assertTrue(printed[0].startswith("cd "), made.stdout)
        done = subprocess.run(  # nosec B603, B607: a shell on purpose, with the lines a person is told to type
            ["sh", "-c", " && ".join(printed)], cwd=str(place), env=environment, capture_output=True, text=True,
            timeout=900)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("saves: 1 written", done.stdout)
        self.assertTrue((place / "star-well" / "build" / STAR_WELL).is_file())
        readme = (place / "star-well" / "README.md").read_text(encoding="utf-8")
        block = readme.split("```sh\n", 1)[1].split("```", 1)[0].splitlines()
        check = next(line.split("#")[0].strip() for line in block if " check" in line)
        done = subprocess.run(  # nosec B603, B607: a shell on purpose, with the README's own line
            ["sh", "-c", check], cwd=str(place / "star-well"), env=environment, capture_output=True, text=True,
            timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("check: passed", done.stdout)

    def test_names_and_places_new_refuses(self):
        for arguments, code in ((["new", "Star Well"], "E-NEW-NAME"), (["new", "x"], "E-NEW-NAME"),
                                (["new", "ok-name", "--id", "Bad Id"], "E-CARD-ID"),
                                (["new", "ok-name", "--title", 'a "quoted" title'], "E-CARD-TITLE")):
            done = mdk(*arguments, cwd=self.holder)
            self.assertEqual(done.returncode, 1, arguments)
            self.assertIn(code, done.stderr)
        self.assertEqual(list(self.holder.iterdir()), [])
        (self.holder / "taken").mkdir()
        (self.holder / "taken" / "file").write_text("mine")
        done = mdk("new", "taken", cwd=self.holder)
        self.assertIn("E-NEW-EXISTS", done.stderr)
        self.assertEqual((self.holder / "taken" / "file").read_text(), "mine")


def engine_built(engine: str) -> str:
    """Why a project of that kind cannot be built here, or "" when it can."""
    kind = new.ENGINES[engine]
    if ready():
        return ready()
    return "" if kind.engine().is_file() else f"the MUN build of the engine is not there (run {kind.make_engine})"


class EngineJourney:
    """The first steps of a project made with an engine, as a person who has
    never used the devkit is given them: the lines `mdk new` prints, typed as
    printed in a folder with a space in its name and with no mdk on the PATH."""

    ENGINE = ""
    PREFIX = ""  # what the sample's game writes before each of its lines

    def setUp(self):
        isolate_git(self)
        (ROOT / ".local").mkdir(exist_ok=True)
        self.place = Path(tempfile.mkdtemp(prefix="first-", dir=str(ROOT / ".local"))) / "my games"
        self.addCleanup(shutil.rmtree, self.place.parent, True)
        self.place.mkdir()
        self.environment = {**os.environ, "PATH": "/usr/local/bin:/usr/bin:/bin"}
        self.made = mdk("new", "star-well", "--engine", self.ENGINE, "--title", "Star Well", cwd=self.place)
        self.assertEqual(self.made.returncode, 0, self.made.stdout + self.made.stderr)
        self.project = self.place / "star-well"
        self.printed = [line[9:] for line in self.made.stdout.splitlines() if line.startswith(("next     ", "         "))]

    def shell(self, line: str, cwd: Path):
        return subprocess.run(  # nosec B603, B607: a shell on purpose, with a line a person is told to type
            ["sh", "-c", line], cwd=str(cwd), env=self.environment, capture_output=True, text=True, timeout=900)

    def walk(self) -> str:
        self.assertTrue(self.printed[0].startswith("cd "), self.made.stdout)
        said = []
        for line in self.printed[1:]:
            done = self.shell(line, self.project)
            self.assertEqual(done.returncode, 0, f"{line}\n{done.stdout}\n{done.stderr}")
            said.append(done.stdout + done.stderr)
        return "\n".join(said)

    def test_the_printed_commands_build_check_save_and_restore(self):
        said = self.walk()
        self.assertIn("check: passed", said)
        # The SDK environment has no sound card: the session says so once, and the engine has no device to complain of.
        self.assertIn("the session had a silent device", said)
        self.assertNotIn("ALSA lib", said)
        self.assertNotIn("audio drivers failed", said)
        # The first session starts with no save, counts to two and saves; the next restores it and saves three.
        self.assertIn(f"{self.PREFIX}: restore: no_save (count 0, saves 0)", said)
        self.assertIn(f"{self.PREFIX}: restore: ok (count 2, saves 1)", said)
        save = self.project / "build" / "sim-card" / "saves" / "game.starwell" / "save.json"
        self.assertEqual(json.loads(save.read_text())["payload"], {"count": 3, "saves": 2})

    def test_the_project_s_own_page_has_the_same_commands(self):
        readme = (self.project / "README.md").read_text(encoding="utf-8")
        block = readme.split("```sh\n", 1)[1].split("```", 1)[0].splitlines()
        self.assertEqual([line.split("   # ")[0].rstrip() for line in block], self.printed[1:])
        self.assertIn("# Star Well", readme)

    def test_the_game_is_the_project_s_own_from_the_first_moment(self):
        adapter = self.project / "game" / "addons" / "mun"
        self.assertTrue(adapter.is_dir() and not adapter.is_symlink())  # a copy: nothing leads back to the devkit
        self.assertIn('config/name="Star Well"', (self.project / "game" / "project.godot").read_text(encoding="utf-8"))
        lock = json.loads((self.project / "mun-devkit.lock.json").read_text())
        self.assertEqual(lock["engine"], self.ENGINE)
        self.assertEqual(lock["profile"], mdk_profile(self.project))


def mdk_profile(directory: Path) -> str:
    """The profile the project's own description names."""
    return next(line.split('"')[1] for line in (directory / "mun-project.toml").read_text(encoding="utf-8").splitlines()
                if line.startswith("profile = "))


@needs(engine_built("godot3"))
class Godot3Journey(EngineJourney, unittest.TestCase):
    ENGINE, PREFIX = "godot3", "hello-mun-godot3"

    def test_its_profile_is_accepted_and_the_last_command_makes_the_disk(self):
        self.assertEqual(self.printed[-1].split()[-1], "pack")
        self.assertNotIn("note     ", self.made.stdout)
        self.walk()
        self.assertTrue((self.project / "build" / STAR_WELL).is_file())


    def test_a_pack_exported_outside_the_build_is_the_card_s_pack_and_is_never_written_to(self):
        # A stand-in for the editor's export: this game with one word of its script changed, packed by the
        # devkit's packer. No Godot 3 editor runs here; what is shown is the order of the steps and whose file is whose.
        staged = self.place / "as exported"
        shutil.copytree(self.project / "game", staged)
        script = (staged / "main.gd").read_text(encoding="utf-8")
        self.assertIn('"hello-mun-godot3: restore: "', script)
        (staged / "main.gd").write_text(script.replace('"hello-mun-godot3: ', '"from-the-editor: '), encoding="utf-8")
        exported = self.project / "export" / "game.pck"
        exported.parent.mkdir()
        packed = subprocess.run(  # nosec B603: this Python and the devkit's own packer, no shell, paths the test made
            [sys.executable, str(ROOT / "engines" / "godot3" / "template" / "pack.py"), str(staged), str(exported)],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(packed.returncode, 0, packed.stdout + packed.stderr)
        original = exported.read_bytes()
        tool = self.printed[1].rsplit(" ", 1)[0]

        def step(arguments):
            done = self.shell(f"{tool} {arguments}", self.project)
            self.assertEqual(done.returncode, 0, f"{arguments}\n{done.stdout}\n{done.stderr}")
            return done.stdout + done.stderr

        # A control: built as it was made, the card's pack is this project's own folder.
        step("build")
        built = self.project / "build" / "content" / "game.pck"
        self.assertNotEqual(built.read_bytes(), original)
        self.assertIn("hello-mun-godot3: restore:", step('sim --container --fresh --env "MUN_HELLO_SCRIPT=up quit"'))

        settings = self.project / "mun-project.toml"
        text = settings.read_text(encoding="utf-8")
        self.assertIn('run = "make"', text)
        settings.write_text(text.replace('run = "make"', 'run = "make PCK=export/game.pck"'), encoding="utf-8")
        for _ in range(2):                                    # a second build changes nothing either
            step("build")
            self.assertEqual(built.read_bytes(), original)
        self.assertIn("check: passed", step("check"))
        self.assertIn("from-the-editor: restore:", step('sim --container --fresh --env "MUN_HELLO_SCRIPT=up quit"'))
        step("pack")
        self.assertTrue((self.project / "build" / STAR_WELL).is_file())
        self.assertEqual(exported.read_bytes(), original)     # the studio's file, as it was left

        # A pack that was never exported (a name that never existed: the environment's view of a file just
        # removed on this computer can be a moment late).
        settings.write_text(text.replace('run = "make"', 'run = "make PCK=export/not-yet.pck"'), encoding="utf-8")
        refused = self.shell(f"{tool} build", self.project)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("export the pack with the Godot editor first", refused.stdout + refused.stderr)

    def test_a_file_that_is_no_pack_is_refused_before_it_can_reach_a_disk(self):
        tool = self.printed[1].rsplit(" ", 1)[0]
        settings = self.project / "mun-project.toml"
        text = settings.read_text(encoding="utf-8")
        image = self.project / "build" / STAR_WELL
        offered = {"empty.pck": b"", "settings.pck": (self.project / "game" / "project.godot").read_bytes()}
        (self.project / "export").mkdir()
        for name, data in offered.items():
            with self.subTest(offered=name):
                (self.project / "export" / name).write_bytes(data)
                settings.write_text(text.replace('run = "make"', f'run = "make PCK=export/{name}"'), encoding="utf-8")
                refused = self.shell(f"{tool} build", self.project)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("is not a pack this engine starts a game from", refused.stdout + refused.stderr)
                self.assertIn("Export it again with the Godot 3 editor", refused.stdout + refused.stderr)
                self.assertEqual((self.project / "export" / name).read_bytes(), data)
                self.assertFalse((self.project / "build" / "content" / "game.pck").exists())
        # A control, and then the same pack damaged after the build: what is checked is what would go on the disk.
        settings.write_text(text, encoding="utf-8")
        for step in ("build", "check"):
            done = self.shell(f"{tool} {step}", self.project)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        built = self.project / "build" / "content" / "game.pck"
        built.write_bytes(built.read_bytes()[:40])
        for step, status in (("check", 2), ("pack", 1)):
            refused = self.shell(f"{tool} {step}", self.project)
            self.assertEqual(refused.returncode, status, refused.stdout + refused.stderr)
            self.assertIn("E-GODOT-PACK", refused.stdout + refused.stderr)
        self.assertFalse(image.exists())
        # The same damaged pack, and a lock that no longer says what kind of project this is: as typed, check and
        # pack refuse it with mdk's own error, and no disk is made of a Godot 3 game taken for a program in C.
        lock = self.project / "mun-devkit.lock.json"
        said = lock.read_text(encoding="utf-8")
        for damaged in ('{"engine":', "[]", said.replace('"godot3"', '"godto3"'), said.replace('"godot3"', '["godot3"]')):
            self.assertNotEqual(damaged, said)
            lock.write_text(damaged, encoding="utf-8")
            for step, status in (("check", 2), ("pack", 1)):
                refused = self.shell(f"{tool} {step}", self.project)
                self.assertEqual(refused.returncode, status, refused.stdout + refused.stderr)
                self.assertIn("E-DEVKIT-LOCK", refused.stdout + refused.stderr)
                self.assertNotIn("Traceback", refused.stdout + refused.stderr)
            self.assertFalse(image.exists())


@needs(engine_built("godot4"))
class Godot4Journey(EngineJourney, unittest.TestCase):
    ENGINE, PREFIX = "godot4", "hello-mun-godot"

    def test_the_beta_is_said_before_the_first_command_and_no_disk_is_made(self):
        told = [line for line in self.made.stdout.splitlines() if line.startswith("note     ")]
        self.assertIn("is a beta", told[0])
        self.assertIn("`mdk pack` refuses it", told[0])
        self.assertIn("software", told[1])
        self.assertLess(self.made.stdout.index("note     "), self.made.stdout.index("next     "))
        self.assertIn("is a beta", (self.project / "README.md").read_text(encoding="utf-8"))
        self.assertEqual([line for line in self.printed if line.split()[-1] == "pack"], [])  # not among the steps
        self.walk()
        packing = self.printed[1].rsplit(" ", 1)[0] + " pack"  # the printed tool, asked for the disk all the same
        refused = self.shell(packing, self.project)
        self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
        self.assertIn("E-PROFILE-BETA", refused.stderr)
        self.assertEqual([*(self.project / "build").glob("*.img"), *(self.project / "build").glob("*.mun")], [])


class NewEngineProject(unittest.TestCase):
    """`mdk new` for an engine and the sample it starts from, with a changed
    sample put in the sample's place. No build: these need no environment."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="mdk-new-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)

    def with_a_copy_of_the_sample(self, engine: str) -> Path:
        copy = self.scratch / f"sample-{engine}"
        shutil.copytree(new.ENGINES[engine].sample(), copy, ignore=shutil.ignore_patterns("build"))
        changed = {**new.ENGINES, engine: new.ENGINES[engine]._replace(sample=lambda: copy)}
        patch = mock.patch.object(new, "ENGINES", changed)
        patch.start()
        self.addCleanup(patch.stop)
        return copy

    def test_each_engine_s_project_is_whole_and_builds_from_its_own_folder(self):
        for engine in ("godot3", "godot4"):
            with self.subTest(engine=engine):
                made = new.create("star-well", self.scratch / engine / "star-well", "Star Well", None, MUN_OS, engine)
                makefile = (made / "Makefile").read_text(encoding="utf-8")
                self.assertNotIn("$(BUILD)/game", makefile)      # exported as it is: nothing staged over it
                self.assertIn(" game $@", makefile)
                adapter = made / "game" / "addons" / "mun"
                self.assertFalse(adapter.is_symlink())
                source = new.ENGINES[engine].sample() / "game" / "addons" / "mun"
                self.assertEqual(sorted(path.name for path in adapter.iterdir()), sorted(path.name for path in source.iterdir()))
                self.assertIn('name = "star-well"', (made / "mun-project.toml").read_text(encoding="utf-8"))

    def test_rewording_a_sample_s_comments_does_not_stop_a_new_project(self):
        for engine in ("godot3", "godot4"):
            with self.subTest(engine=engine):
                copy = self.with_a_copy_of_the_sample(engine)
                for name, old in (("Makefile", "# game/addons/mun is a link to the devkit's adapter"),
                                  ("mun-project.toml", "the devkit's Godot")):
                    text = (copy / name).read_text(encoding="utf-8")
                    self.assertIn(old, text)
                    (copy / name).write_text(text.replace(old, "# Said another way"), encoding="utf-8")
                made = new.create("star-well", self.scratch / engine / "star-well", None, None, MUN_OS, engine)
                self.assertIn(" game $@", (made / "Makefile").read_text(encoding="utf-8"))

    def test_a_creation_that_fails_leaves_nothing_and_the_same_command_then_works(self):
        for engine in ("godot3", "godot4"):
            with self.subTest(engine=engine):
                copy = self.with_a_copy_of_the_sample(engine)
                good = (copy / "Makefile").read_text(encoding="utf-8")
                (copy / "Makefile").write_text(good.replace("MUN_DEVKIT ?= ../..", "MUN_DEVKIT ?= elsewhere"), encoding="utf-8")
                place = self.scratch / engine / "games"
                place.mkdir(parents=True)
                (place / "notes.txt").write_text("mine")
                with self.assertRaises(MdkError) as failed:
                    new.create("star-well", place / "star-well", None, None, MUN_OS, engine)
                self.assertEqual(failed.exception.code, "E-NEW-TEMPLATE")
                self.assertEqual(sorted(path.name for path in place.iterdir()), ["notes.txt"])
                (copy / "Makefile").write_text(good, encoding="utf-8")
                made = new.create("star-well", place / "star-well", None, None, MUN_OS, engine)
                self.assertTrue((made / "game" / "main.gd").is_file())
                self.assertEqual((place / "notes.txt").read_text(), "mine")

    def test_the_first_game_page_has_the_commands_mdk_prints_for_a_project_made_as_it_says(self):
        # The page makes the project inside the devkit's folder, so the tool is `../mdk` from it.
        page = (ROOT / "docs" / "first-game.md").read_text(encoding="utf-8")
        on_the_page = {" ".join(line.split("   # ")[0].split()) for block in page.split("```sh\n")[1:]
                       for line in block.split("```", 1)[0].splitlines()}
        for engine in new.ENGINES:
            with self.subTest(engine=engine):
                made = new.create("star-well", self.scratch / engine / "star-well", "Star Well", None, MUN_OS, engine)
                with mock.patch.object(new, "mdk_from", lambda directory: "../mdk"):
                    printed = new.next_steps(made, made.parent, MUN_OS)
                script = new.ENGINES[engine].make_engine
                self.assertEqual([line for line in printed if line not in on_the_page and not line.endswith("build.sh")], [])
                self.assertIn("./mdk new star-well --title \"Star Well\"" + ("" if engine == "c" else f" --engine {engine}"),
                              on_the_page)
                if script:
                    self.assertIn(script, on_the_page)
                    self.assertTrue((ROOT / script).is_file())

    def test_the_engine_s_build_is_the_first_step_only_while_the_engine_is_not_there(self):
        for engine in ("godot3", "godot4"):
            with self.subTest(engine=engine):
                made = new.create("star-well", self.scratch / engine / "my games" / "star-well", None, None, MUN_OS, engine)
                kind = new.ENGINES[engine]
                there = self.scratch / engine / "engine"
                with mock.patch.dict(new.ENGINES, {engine: kind._replace(engine=functools.partial(Path, there))}):
                    first = new.next_steps(made, made.parent, MUN_OS)[1]
                    self.assertEqual(Path(shlex.split(first)[0]).resolve(), (ROOT / kind.make_engine).resolve())
                    there.write_text("built")
                    self.assertTrue(new.next_steps(made, made.parent, MUN_OS)[1].endswith(" build"))

    # What an editor keeps on one computer, and what belongs to the game, as files a test can put there.
    # Nothing here is a real credential: each file holds its own name.
    LOCAL = {"godot4": ("game/.godot/export_credentials.cfg", "game/.godot/uid_cache.bin", "game/.godot/imported/icon.ctex"),
             "godot3": ("game/.import/icon.png-0123.stex", "game/.import/icon.png-0123.md5")}
    OF_THE_GAME = ("game/icon.png", "game/icon.png.import", "game/main.gd.uid", "game/export_presets.cfg",
                   "game/art/.hidden.cfg", "game/levels/.godot/kept.txt", "game/levels/.import/kept.txt")

    def offered(self, folder: Path):
        """The files Git would offer to add in `folder` as a new repository, with nothing ignored but by its own rules."""
        isolate_git(self)
        for arguments in (["init", "-q"], ["status", "--porcelain", "--untracked-files=all"]):
            done = subprocess.run(  # nosec B603, B607: git from the PATH, no shell, fixed arguments, in the test's own folder
                ["git", "-c", "core.excludesFile=", *arguments], cwd=str(folder), capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
        return {line[3:].strip('"') for line in done.stdout.splitlines()}

    def put(self, folder: Path, names):
        for name in names:
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            if not (folder / name).exists():
                (folder / name).write_text(name)

    def test_what_an_editor_left_in_a_sample_stays_out_of_a_new_project_and_out_of_git(self):
        for engine in ("godot3", "godot4"):
            with self.subTest(engine=engine):
                sample = self.with_a_copy_of_the_sample(engine)
                self.put(sample, self.LOCAL[engine] + self.OF_THE_GAME)
                made = new.create("star-well", self.scratch / engine / "star-well", None, None, MUN_OS, engine)
                for name in self.LOCAL[engine]:
                    self.assertFalse((made / name).exists(), name)
                self.assertFalse((made / Path(self.LOCAL[engine][0]).parent).exists())       # not even the empty folder
                for name in self.OF_THE_GAME:                     # as the sample has them, its own preset included
                    self.assertEqual((made / name).read_bytes(), (sample / name).read_bytes(), name)
                # Then the editor is opened on the new game, and leaves its own state there.
                self.put(made, self.LOCAL[engine])
                (made / "build").mkdir()
                (made / "build" / "content.pck").write_text("built")
                offered = self.offered(made)
                self.assertEqual(sorted(name for name in offered if name in self.LOCAL[engine] or name.startswith("build/")), [])
                self.assertEqual(sorted(set(self.OF_THE_GAME) - offered), [])
                self.assertIn("game/addons/mun/mun.gd", offered)
                # A control: without the project's rules, Git offers every one of those files.
                (made / ".gitignore").unlink()
                self.assertEqual(sorted(set(self.LOCAL[engine]) - self.offered(made)), [])

    def test_a_sample_s_own_rules_keep_the_editor_s_state_out_of_git(self):
        for engine in ("godot3", "godot4"):
            with self.subTest(engine=engine):
                source = new.ENGINES[engine].sample()
                sample = self.scratch / f"as-kept-{engine}"
                shutil.copytree(source, sample, ignore=shutil.ignore_patterns("build"))    # with its .gitignore
                self.put(sample, self.LOCAL[engine] + self.OF_THE_GAME)
                (sample / "build").mkdir()
                (sample / "build" / "game.pck").write_text("built")
                offered = self.offered(sample)
                self.assertEqual(sorted(name for name in offered if name in self.LOCAL[engine] or name.startswith("build/")), [])
                self.assertEqual(sorted(set(self.OF_THE_GAME) - offered), [])

    def test_a_kind_of_project_mdk_does_not_know_is_refused(self):
        with self.assertRaises(MdkError) as refused:
            new.create("star-well", self.scratch / "star-well", None, None, MUN_OS, "unreal")
        self.assertEqual(refused.exception.code, "E-NEW-ENGINE")
        self.assertFalse((self.scratch / "star-well").exists())


@needs("" if shutil.which("cc") and shutil.which("make") else "no C compiler or make on this computer")
class OwnComputer(unittest.TestCase):
    """The one step of a C project's README that runs on the developer's own
    computer, `make test`, typed as the README has it, wherever the devkit is."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="mdk own ")).resolve()     # a space on the way, as in "My Games"
        self.addCleanup(shutil.rmtree, self.scratch, True)

    def make_test(self, project: Path):
        readme = (project / "README.md").read_text(encoding="utf-8")
        line = next(line.split("   # ")[0].strip() for line in readme.splitlines() if line.startswith("make test"))
        return subprocess.run(  # nosec B603, B607: a shell on purpose, with the README's own line
            ["sh", "-c", line], cwd=str(project), env={**os.environ, "PATH": "/usr/local/bin:/usr/bin:/bin"},
            capture_output=True, text=True, timeout=300)

    def test_make_test_works_with_and_without_a_space_on_the_way_to_the_devkit(self):
        made = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS)
        makefile = (made / "Makefile").read_text(encoding="utf-8")
        plain = f"MUN_DEVKIT ?= {os.path.relpath(ROOT.resolve(), made)}"
        self.assertIn(plain + "\n", makefile)                       # a control: the way as mdk wrote it
        done = self.make_test(made)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        # The same devkit reached through a folder with a space in its name, as mdk would write that way.
        (self.scratch / "my sdk").symlink_to(ROOT.resolve(), target_is_directory=True)
        spaced = f"MUN_DEVKIT ?= {os.path.relpath(self.scratch / 'my sdk', made)}"
        self.assertIn(" ", spaced.split("?= ")[1])
        (made / "Makefile").write_text(makefile.replace(plain, spaced), encoding="utf-8")
        shutil.rmtree(made / "build-host")
        done = self.make_test(made)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue((made / "build-host" / "test_game").is_file())
        self.assertFalse((made / "build").exists())              # what the console gets is not touched

    def test_the_program_still_gets_every_hardening_option(self):
        # The sample's makefile takes the devkit's options from the devkit, wherever it is.
        makefile = (new.TEMPLATE / "Makefile").read_text(encoding="utf-8")
        self.assertIn("include $(DEVKIT)/mk/hardening.mk", makefile)
        self.assertIn("$(MUN_HARDEN_CFLAGS)", makefile)
        self.assertIn("$(MUN_HARDEN_LDFLAGS)", makefile)


@needs("" if shutil.which("make") else "no make on this computer")
class TwoBuilds(unittest.TestCase):
    """A C game has two builds: the console's (`mdk build`, which runs the
    project's `make` in the SDK environment) into `build/`, and this
    computer's (`make host`) into `build-host/`. Neither program stands in
    for the other, whichever was made last. The compilers here are stand-ins
    that write which build they are into the file they are asked for: what
    is tested is where each build writes and what make then thinks is up to
    date, the same with any real compiler."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="mdk two builds ")).resolve()
        self.addCleanup(shutil.rmtree, self.scratch, True)
        # A makefile's CC is a command, never quoted: its way has no space.
        tools = Path(tempfile.mkdtemp(prefix="mdk-cc-")).resolve()
        self.addCleanup(shutil.rmtree, tools, True)
        self.compilers = {}
        for build in ("console", "host"):
            compiler = tools / f"cc-{build}"
            compiler.write_text("#!/bin/sh\n"
                                "out=\n"
                                "while [ $# -gt 0 ]; do [ \"$1\" = -o ] && { out=$2; shift; }; shift; done\n"
                                f"[ -n \"$out\" ] && [ \"$out\" != /dev/null ] && echo {build} > \"$out\"\n"
                                "exit 0\n", encoding="utf-8")
            compiler.chmod(0o755)
            self.compilers[build] = str(compiler)

    def make(self, project: Path, build: str, *arguments: str):
        done = subprocess.run(  # nosec B603, B607: make, with a stand-in compiler the test wrote
            ["make", f"CC={self.compilers[build]}", "SDL_CFLAGS=", "SDL_LIBS=", "AL_LIBS=", *arguments],
            cwd=str(project), capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def programs(self, project: Path, name: str):
        console, host = project / "build" / name, project / "build-host" / name
        return (console.read_text().strip() if console.exists() else None,
                host.read_text().strip() if host.exists() else None)

    def each_order(self, project: Path, name: str, *arguments: str):
        # The console's build, this computer's, the console's again: nothing is rebuilt over the other.
        self.make(project, "console", *arguments)
        self.assertEqual(self.programs(project, name), ("console", None))
        self.make(project, "host", "host", *arguments)
        self.assertEqual(self.programs(project, name), ("console", "host"))
        self.make(project, "console", *arguments)
        self.assertEqual(self.programs(project, name), ("console", "host"))
        # The other way round, from nothing.
        self.make(project, "console", "clean", *arguments)
        self.assertEqual(self.programs(project, name), (None, None))
        self.make(project, "host", "host", *arguments)
        self.assertEqual(self.programs(project, name), (None, "host"))
        self.make(project, "console", *arguments)
        self.assertEqual(self.programs(project, name), ("console", "host"))
        self.make(project, "host", "host", *arguments)
        self.assertEqual(self.programs(project, name), ("console", "host"))

    def test_the_sample_keeps_its_two_builds_apart(self):
        copy = self.scratch / "hello-mun"
        shutil.copytree(new.TEMPLATE, copy, ignore=shutil.ignore_patterns("build", "build-host"))
        self.each_order(copy, "hello-mun", f"MUN_DEVKIT={ROOT.resolve()}")

    def test_a_new_project_keeps_its_two_builds_apart_and_out_of_git(self):
        made = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS)
        self.each_order(made, "star-well")
        self.assertEqual((made / ".gitignore").read_text(encoding="utf-8").splitlines(), ["build/", "build-host/"])
        readme = (made / "README.md").read_text(encoding="utf-8")
        launch = "make host && MUN_CONTENT_DIR=build-host/content MUN_HELLO_WINDOW=1280x720 build-host/"
        self.assertIn(launch + "star-well", readme)
        for page in ("docs/first-game.md", "docs/first-game.es.md"):
            self.assertIn(launch + "star-well", (ROOT / page).read_text(encoding="utf-8"))
        self.assertIn(launch + "hello-mun", (new.TEMPLATE / "README.md").read_text(encoding="utf-8"))
        content = made / "build-host" / "content"
        self.assertEqual((content / "hello.cfg").read_bytes(), (made / "content" / "hello.cfg").read_bytes())
        self.assertTrue((content / "sounds" / "blip.wav").is_file())


class NewProject(unittest.TestCase):
    """`mdk new` and the sample it starts from, with a changed sample put in
    the sample's place. No build: these need no environment."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="mdk-new-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.template = self.scratch / "template"
        shutil.copytree(new.TEMPLATE, self.template, ignore=shutil.ignore_patterns("build"))
        patch = mock.patch.object(new, "TEMPLATE", self.template)
        patch.start()
        self.addCleanup(patch.stop)

    def create(self, directory):
        return new.create("star-well", directory, None, None, MUN_OS)

    def test_rewording_the_sample_s_comment_does_not_stop_a_new_project(self):
        settings = self.template / "mun-project.toml"
        text = settings.read_text(encoding="utf-8")
        self.assertIn("# MUN Hello: the devkit's native sample.", text)
        settings.write_text(text.replace("# MUN Hello: the devkit's native sample.", "# MUN Hello, the first sample."),
                            encoding="utf-8")
        made = self.create(self.scratch / "games" / "star-well")
        self.assertIn('name = "star-well"', (made / "mun-project.toml").read_text(encoding="utf-8"))

    def test_a_creation_that_fails_leaves_nothing_and_the_same_command_then_works(self):
        settings = self.template / "mun-project.toml"
        good = settings.read_text(encoding="utf-8")
        settings.write_text(good.replace('id = "mun.hello"', 'id = "mun.renamed"'), encoding="utf-8")
        place = self.scratch / "games"
        place.mkdir()
        (place / "notes.txt").write_text("mine")
        with self.assertRaises(MdkError) as failed:
            self.create(place / "star-well")
        self.assertEqual(failed.exception.code, "E-NEW-TEMPLATE")
        self.assertEqual(sorted(path.name for path in place.iterdir()), ["notes.txt"])       # no half project, no leftovers
        settings.write_text(good, encoding="utf-8")
        made = self.create(place / "star-well")
        self.assertTrue((made / "src" / "main.c").is_file())
        self.assertEqual((place / "notes.txt").read_text(), "mine")
        self.assertEqual(sorted(path.name for path in place.iterdir()), ["notes.txt", "star-well"])

    def facts(self, folder):
        """What must not change about a folder that was there before: which folder it is, and its permissions."""
        found = folder.stat()
        return found.st_ino, stat.S_IMODE(found.st_mode)

    def test_the_folder_a_terminal_stands_in_is_filled_and_stays_the_same_folder(self):
        # As typed: `mdk new NAME --directory .`, then the same with the folder's whole path.
        for case, named in (("dot", lambda folder: "."), ("whole-path", str)):
            with self.subTest(case=case):
                folder = self.scratch / case / "my game"
                folder.mkdir(parents=True)
                folder.chmod(0o750)
                before = self.facts(folder)
                done = mdk("new", "orbit-probe", "--directory", named(folder), "--mun-os", str(MUN_OS), cwd=folder)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(self.facts(folder), before)                      # not removed and made again
                self.assertEqual(sorted(path.name for path in folder.iterdir()),
                                 sorted([".gitignore", "README.md", "mun-devkit.lock.json", *new.ENGINES["c"].copied]))
                self.assertIn('name = "orbit-probe"', (folder / "mun-project.toml").read_text(encoding="utf-8"))
                self.assertIn("next     cd .\n", done.stdout)                     # said from where the terminal still is
                self.assertEqual(sorted(path.name for path in folder.parent.iterdir()), ["my game"])

    def test_the_staging_folder_is_known_however_the_system_names_it(self):
        # Later Pythons give the staging folder back as a whole path even when the destination was named `.`.
        folder = self.scratch / "named-dot"
        folder.mkdir()
        make = tempfile.mkdtemp
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder)
        with mock.patch.object(new.tempfile, "mkdtemp", lambda **named: os.path.abspath(make(**named))):
            self.create(Path("."))
        self.assertTrue((folder / "mun-project.toml").is_file())
        self.assertEqual([path.name for path in folder.iterdir() if path.name.startswith(".mdk-new-")], [])

    def test_a_failure_inside_an_existing_folder_leaves_it_empty_and_the_same_command_then_works(self):
        settings = self.template / "mun-project.toml"
        good = settings.read_text(encoding="utf-8")
        settings.write_text(good.replace('id = "mun.hello"', 'id = "mun.renamed"'), encoding="utf-8")
        folder = self.scratch / "here"
        folder.mkdir()
        before = self.facts(folder)
        with self.assertRaises(MdkError) as failed:
            self.create(folder)
        self.assertEqual(failed.exception.code, "E-NEW-TEMPLATE")
        self.assertEqual((list(folder.iterdir()), self.facts(folder)), ([], before))
        settings.write_text(good, encoding="utf-8")
        self.assertTrue((self.create(folder) / "src" / "main.c").is_file())
        self.assertEqual(self.facts(folder), before)

    def test_a_file_that_appears_while_the_project_is_made_is_kept_and_nothing_of_the_project_stays(self):
        # Someone else's file arrives in the empty folder after mdk looked and before it puts the project there:
        # one with a name of its own, and one with a name the project also has.
        for theirs in ("notes.txt", "Makefile"):
            with self.subTest(theirs=theirs):
                folder = self.scratch / f"with-{theirs}"
                folder.mkdir()
                fill = new._fill

                def fill_then_arrive(directory, destination, *rest, theirs=theirs, fill=fill):
                    fill(directory, destination, *rest)
                    (destination / theirs).write_text("theirs")

                with mock.patch.object(new, "_fill", fill_then_arrive), self.assertRaises(MdkError) as refused:
                    self.create(folder)
                self.assertEqual(refused.exception.code, "E-NEW-EXISTS")
                self.assertEqual([path.name for path in folder.iterdir()], [theirs])
                self.assertEqual((folder / theirs).read_text(), "theirs")

    def at(self, target, act):
        """Run `act` once, immediately before the system call that would bring
        `target` into being, whichever call that is; the call itself then runs
        as it is (or `act` raises in its place). Gives the list that says
        whether it happened: a test that injects nothing proves nothing."""
        fired = []

        def hooked(real, where, creates=lambda args: True):
            def call(*args, **named):
                named_path = args[where] if len(args) > where else None
                if (not fired and isinstance(named_path, (str, os.PathLike)) and creates(args)
                        and Path(os.path.abspath(named_path)) == target):
                    fired.append(real.__name__)
                    act()
                return real(*args, **named)
            return call

        ways = [("rename", 1, lambda args: True), ("link", 1, lambda args: True), ("symlink", 1, lambda args: True),
                ("mkdir", 0, lambda args: True), ("open", 0, lambda args: bool(args[1] & os.O_CREAT))]
        for name, where, creates in ways:
            patch = mock.patch.object(os, name, hooked(getattr(os, name), where, creates))
            patch.start()
            self.addCleanup(patch.stop)
        return fired

    def no_room(self):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    def tree(self, folder):
        return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if not path.is_dir())

    def test_a_file_that_arrives_just_before_its_namesake_is_put_there_is_never_replaced(self):
        # After every look mdk takes, immediately before the project's own Makefile would be put in the folder.
        folder = self.scratch / "late"
        folder.mkdir()
        before = self.facts(folder)
        fired = self.at(folder / "Makefile", lambda: (folder / "Makefile").write_text("theirs"))
        with self.assertRaises(MdkError) as refused:
            self.create(folder)
        self.assertTrue(fired)
        self.assertEqual(refused.exception.code, "E-NEW-EXISTS")
        self.assertEqual((self.tree(folder), (folder / "Makefile").read_text()), (["Makefile"], "theirs"))
        self.assertEqual(self.facts(folder), before)

    def test_a_neighbour_that_arrives_while_the_project_is_put_there_stays_beside_it(self):
        folder = self.scratch / "neighbour"
        folder.mkdir()
        fired = self.at(folder / "Makefile", lambda: (folder / "notes.txt").write_text("theirs"))
        self.create(folder)
        self.assertTrue(fired)
        self.assertEqual((folder / "notes.txt").read_text(), "theirs")
        self.assertIn('name = "star-well"', (folder / "mun-project.toml").read_text(encoding="utf-8"))

    def test_a_failure_half_way_takes_back_everything_when_nobody_touched_it(self):
        folder = self.scratch / "half"
        folder.mkdir()
        before = self.facts(folder)
        fired = self.at(folder / "tests", self.no_room)
        with self.assertRaises(MdkError) as failed:
            self.create(folder)
        self.assertTrue(fired)
        self.assertEqual(failed.exception.code, "E-NEW-WRITE")
        self.assertIn(os.strerror(errno.ENOSPC), failed.exception.message)
        self.assertIn("nothing of this attempt was left behind", failed.exception.remedy)
        self.assertEqual((list(folder.iterdir()), self.facts(folder)), ([], before))
        self.assertTrue((self.create(folder) / "Makefile").is_file())            # and the same command then works

    def test_a_failure_half_way_keeps_what_someone_else_wrote_meanwhile(self):
        """The project's `src` and `Makefile` are already in the folder when a
        later entry fails. What someone did to them since is theirs."""
        def a_new_file(folder):
            (folder / "src" / "studio.txt").write_text("theirs")
            return "src/studio.txt"

        def an_edit_in_place(folder):
            (folder / "Makefile").write_text("theirs")
            return "Makefile"

        def a_saved_replacement(folder):                                         # as an editor saves: beside, then over
            (folder / "editor-save.tmp").write_text("theirs")
            os.replace(folder / "editor-save.tmp", folder / "Makefile")
            return "Makefile"

        def a_neighbour(folder):
            (folder / "arrived.txt").write_text("theirs")
            return "arrived.txt"

        for theirs in (a_new_file, an_edit_in_place, a_saved_replacement, a_neighbour):
            with self.subTest(theirs=theirs.__name__):
                folder = self.scratch / theirs.__name__
                folder.mkdir()
                kept = []

                def interferes(theirs=theirs, folder=folder, kept=kept):
                    kept.append(theirs(folder))
                    self.no_room()

                fired = self.at(folder / "tests", interferes)
                with self.assertRaises(MdkError) as failed:
                    self.create(folder)
                self.assertTrue(fired)
                self.assertEqual(failed.exception.code, "E-NEW-WRITE")
                self.assertEqual(self.tree(folder), kept)                        # theirs, and nothing of the project
                self.assertEqual((folder / kept[0]).read_text(), "theirs")
                if theirs is not a_neighbour:                                    # the folder is not as it was: say so
                    self.assertIn(kept[0], failed.exception.remedy)
                    self.assertNotIn("nothing of this attempt was left behind", failed.exception.remedy)

    def test_edited_files_that_cannot_go_back_to_their_names_are_each_kept_and_found_where_the_error_says(self):
        """A file system without hard links: an edited file cannot be returned
        to its name without the risk of replacing, so it stays where it was
        examined. Two files of one name in different folders, as a game may
        well have, with neither, one or both edited meanwhile."""
        for name in ("content", "src"):
            (self.template / name / "notes.txt").write_text(f"the sample's {name}/notes.txt")
        both = ("content/notes.txt", "src/notes.txt")
        for links in (False, True):
            for edited in ((), both[1:], both[:1], both):
                with self.subTest(links=links, edited=edited):
                    folder = self.scratch / f"links-{links}-{len(edited)}-{'-'.join(edited).replace('/', '_')}"
                    folder.mkdir()

                    def edits_then_fails(folder=folder, edited=edited):
                        for path in edited:
                            (folder / path).write_text(f"their {path}")
                        self.no_room()

                    fired = self.at(folder / "tests", edits_then_fails)
                    refusal = OSError(errno.EPERM, os.strerror(errno.EPERM))
                    link = mock.patch.object(new.placing.os, "link", side_effect=None if links else refusal,
                                             wraps=os.link if links else None)
                    with link, self.assertRaises(MdkError) as failed:
                        self.create(folder)
                    self.assertTrue(fired)
                    left = self.tree(folder)
                    # Every edit is there to be read, and nothing else is.
                    self.assertEqual(sorted((folder / path).read_text() for path in left),
                                     sorted(f"their {path}" for path in edited))
                    for path in left:
                        self.assertIn(path, failed.exception.remedy)             # said where it is now
                    for path in edited:
                        self.assertIn(path, failed.exception.remedy)             # and which file of the project it was
                        where = path if links else next(now for now in left if now.endswith("-kept/" + path))
                        self.assertEqual((folder / where).read_text(), f"their {path}")
                    if not edited:
                        self.assertIn("nothing of this attempt was left behind", failed.exception.remedy)

    def test_the_error_locates_an_edit_that_cannot_be_read_after_the_move(self):
        folder = self.scratch / "unreadable"
        folder.mkdir()
        read = Path.read_bytes

        def edit_then_fail():
            (folder / "README.md").write_bytes(b"my notes")
            self.no_room()

        def unreadable(path):
            if path.parent.name.endswith("-kept") and path.name == "README.md":
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))
            return read(path)

        fired = self.at(folder / "tests", edit_then_fail)
        with mock.patch.object(Path, "read_bytes", unreadable), self.assertRaises(MdkError) as failed:
            self.create(folder)
        self.assertTrue(fired)
        self.assertEqual(failed.exception.code, "E-NEW-WRITE")
        left, = self.tree(folder)
        self.assertEqual((folder / left).read_bytes(), b"my notes")
        self.assertIn(left, failed.exception.remedy)

    def test_a_file_cut_short_while_it_is_written_is_taken_back(self):
        folder = self.scratch / "cut-short"
        folder.mkdir()
        copy, count = shutil.copyfileobj, []

        def stops_at_the_second(source, target, *rest):
            count.append(target)
            if len(count) == 2:
                target.write(source.read(10))
                target.flush()
                self.no_room()
            copy(source, target, *rest)

        with mock.patch.object(new.placing.shutil, "copyfileobj", stops_at_the_second), \
                self.assertRaises(MdkError) as failed:
            self.create(folder)
        self.assertEqual((failed.exception.code, list(folder.iterdir())), ("E-NEW-WRITE", []))

    def test_a_folder_that_appears_where_a_new_project_goes_is_not_replaced(self):
        # The destination did not exist when mdk looked; someone makes it while the project is being made.
        fill = new._fill
        for case, holds in (("empty", None), ("taken", "notes.txt")):
            with self.subTest(case=case):
                folder = self.scratch / "appears" / case

                def fill_then_appear(directory, destination, *rest, holds=holds):
                    fill(directory, destination, *rest)
                    destination.mkdir()
                    destination.chmod(0o750)
                    if holds:
                        (destination / holds).write_text("theirs")

                with mock.patch.object(new, "_fill", fill_then_appear):
                    if holds:
                        with self.assertRaises(MdkError) as refused:
                            self.create(folder)
                        self.assertEqual(refused.exception.code, "E-NEW-EXISTS")
                        self.assertEqual(self.tree(folder), [holds])
                    else:
                        self.create(folder)
                        self.assertTrue((folder / "src" / "main.c").is_file())
                self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o750)     # the folder they made, as they made it
                self.assertEqual(sorted(path.name for path in folder.parent.iterdir()), ["empty", "taken"][:1 + bool(holds)])

    def test_a_new_project_s_files_are_as_the_sample_s(self):
        # A control for the way the project is put in place: contents and permissions of every file, both ways in.
        (self.scratch / "there").mkdir()
        for folder in (self.scratch / "there", self.scratch / "fresh"):
            made = self.create(folder)
            for item in new.ENGINES["c"].copied:
                for source in ([self.template / item] if (self.template / item).is_file()
                               else [path for path in (self.template / item).rglob("*") if path.is_file()]):
                    target = made / source.relative_to(self.template)
                    self.assertEqual(stat.S_IMODE(target.stat().st_mode), stat.S_IMODE(source.stat().st_mode), target)
                    if source.name not in ("Makefile", "mun-project.toml", "hello.cfg"):
                        self.assertEqual(target.read_bytes(), source.read_bytes(), target)
            self.assertEqual([path.name for path in folder.parent.iterdir() if path.name.startswith(".mdk-new-")], [])

    def test_a_place_that_cannot_be_written_is_an_error_of_mdk_with_a_remedy(self):
        # A new destination, and an existing empty folder: the staging folder cannot be made.
        (self.scratch / "empty-one").mkdir()
        for folder in (self.scratch / "new-one", self.scratch / "empty-one"):
            with self.subTest(folder=folder.name):
                refusal = PermissionError(errno.EACCES, os.strerror(errno.EACCES))
                with mock.patch.object(new.tempfile, "mkdtemp", side_effect=refusal), self.assertRaises(MdkError) as failed:
                    self.create(folder)
                self.assertEqual(failed.exception.code, "E-NEW-WRITE")
                self.assertTrue(failed.exception.remedy)
                self.assertEqual(list(folder.iterdir()) if folder.exists() else [], [])

    def test_a_destination_that_is_a_file_is_refused_untouched(self):
        (self.scratch / "plain").write_text("mine")
        with self.assertRaises(MdkError) as refused:
            self.create(self.scratch / "plain")
        self.assertEqual(refused.exception.code, "E-NEW-EXISTS")
        self.assertEqual((self.scratch / "plain").read_text(), "mine")

    def test_an_empty_folder_is_filled_and_one_with_a_file_is_refused_untouched(self):
        empty = self.scratch / "empty"
        empty.mkdir()
        self.assertTrue((self.create(empty) / "mun-project.toml").is_file())
        taken = self.scratch / "taken"
        taken.mkdir()
        (taken / "file").write_text("mine")
        with self.assertRaises(MdkError) as refused:
            self.create(taken)
        self.assertEqual(refused.exception.code, "E-NEW-EXISTS")
        self.assertEqual([path.name for path in taken.iterdir()], ["file"])


if __name__ == "__main__":
    unittest.main()
