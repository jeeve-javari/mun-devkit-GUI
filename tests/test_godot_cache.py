# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Where the MUN build of Godot 4 keeps the shaders it compiles
(engines/godot/template/modules/mun, mun_cache.cpp): XDG_CACHE_HOME's
`godot` when the console names a cache, user:// otherwise.

The module's source is compiled as it is into tests/godot4-cache/probe.cpp,
which gives it what XDG_CACHE_HOME would hold and prints what it chose.
Every expected value is the contract in mun_cache.h. With the engine
itself, tests/test_godot.py (GodotDraws) reads the cache a session leaves
in the simulator.

Needs a C++ compiler on this computer; skipped without one, and failed
under MDK_REQUIRE_ALL=1."""

import shutil
import stat
import subprocess  # nosec B404: compiles and runs the test's own program
import tempfile
import unittest
from pathlib import Path

from support import ROOT, isolate_git, needs

MODULE = ROOT / "engines" / "godot" / "template" / "modules" / "mun"
PROBE = ROOT / "tests" / "godot4-cache" / "probe.cpp"
CXX = shutil.which("c++") or shutil.which("g++") or shutil.which("clang++")
NONE, KEPT, REFUSED = 0, 1, 2                    # MunCacheState, in that order
FOLDER = "godot"                                 # the engine's own folder in the console's cache
SAID = "mun: the console's cache {} cannot be used ("
INSTEAD = "; the engine keeps its shaders in user:// instead\n"


@needs("" if CXX else "no C++ compiler on this computer (c++, g++ or clang++)")
class CacheFolder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = Path(tempfile.mkdtemp(prefix="godot-cache-"))
        cls.addClassCleanup(shutil.rmtree, cls.holder, True)
        cls.program = cls.holder / "probe"
        done = subprocess.run(  # nosec B603: the compiler which() found, no shell, the test's own sources
            [str(CXX), "-std=c++17", "-Wall", "-Wextra", "-Werror", f"-I{MODULE}", str(PROBE),
             str(MODULE / "mun_cache.cpp"), "-o", str(cls.program)], capture_output=True, text=True, timeout=300)
        if done.returncode != 0:
            raise AssertionError(done.stderr)

    def setUp(self):
        isolate_git(self)
        self.scratch = Path(tempfile.mkdtemp(prefix="cache-", dir=self.holder))

    def choose(self, cache: str, *size: int):
        done = subprocess.run(  # nosec B603: the program compiled above, the test's own arguments
            [str(self.program), cache, *map(str, size)], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        state, folder = done.stdout.rstrip("\n").split(" ", 1)
        return int(state.removeprefix("state=")), folder.removeprefix("folder="), done.stderr

    def assertRefused(self, cache: str, chosen, why: str = ""):
        state, folder, said = chosen
        self.assertEqual((state, folder), (REFUSED, ""))
        self.assertTrue(said.startswith(SAID.format(cache)), said)
        self.assertTrue(said.endswith(INSTEAD), said)
        self.assertEqual(said.count("\n"), 1)                       # said once
        self.assertIn(why, said)

    def test_without_a_cache_from_the_console_the_engine_keeps_user_s(self):
        # Absent, empty, or not an absolute path: the XDG rules ignore a relative one.
        for cache in ("-", "", "cache", "./cache", "~/cache"):
            with self.subTest(cache=cache):
                self.assertEqual(self.choose(cache), (NONE, "", ""))
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_the_console_s_cache_gives_a_folder_of_the_engine_s_own_in_it(self):
        state, folder, said = self.choose(str(self.scratch))
        self.assertEqual((state, folder, said), (KEPT, str(self.scratch / FOLDER), ""))
        self.assertTrue(Path(folder).is_dir())
        self.assertEqual(stat.S_IMODE(Path(folder).stat().st_mode), 0o700)
        # A second start keeps what the first left: the folder is not emptied.
        (Path(folder) / "shader_cache").mkdir()
        (Path(folder) / "shader_cache" / "kept.cache").write_bytes(b"compiled")
        self.assertEqual(self.choose(str(self.scratch)), (KEPT, folder, ""))
        self.assertEqual((Path(folder) / "shader_cache" / "kept.cache").read_bytes(), b"compiled")

    def test_a_cache_not_there_yet_is_made_with_the_folders_above_it(self):
        cache = self.scratch / "session" / "cache"
        self.assertEqual(self.choose(str(cache)), (KEPT, str(cache / FOLDER), ""))
        for made in (self.scratch / "session", cache, cache / FOLDER):
            self.assertEqual(stat.S_IMODE(made.stat().st_mode), 0o700, made)

    def test_a_file_where_a_folder_must_be_is_refused_and_said_and_left_as_it_is(self):
        (self.scratch / FOLDER).write_bytes(b"not a folder")
        self.assertRefused(str(self.scratch), self.choose(str(self.scratch)))
        self.assertEqual((self.scratch / FOLDER).read_bytes(), b"not a folder")
        (self.scratch / "file").write_bytes(b"")
        cache = self.scratch / "file" / "cache"
        self.assertRefused(str(cache), self.choose(str(cache)))

    def test_a_path_longer_than_its_room_is_refused_and_nothing_is_made(self):
        cache = self.scratch / "cache"
        # The folder's path is the cache's, "/" and the folder's name, and its terminating NUL.
        needed = len(str(cache)) + 1 + len(FOLDER) + 1
        for size in (0, 1, needed - 1):
            with self.subTest(size=size):
                state, folder, said = self.choose(str(cache), size)
                self.assertEqual(state, REFUSED)
                # No room: the module writes nothing; some room: it leaves an empty path.
                self.assertEqual(folder, "untouched" if size == 0 else "")
                self.assertTrue(said.startswith(SAID.format(cache)) and "too long a path" in said, said)
        self.assertFalse(cache.exists())
        self.assertEqual(self.choose(str(cache), needed), (KEPT, str(cache / FOLDER), ""))


if __name__ == "__main__":
    unittest.main()
