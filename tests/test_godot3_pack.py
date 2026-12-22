# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A Godot 3 pack made elsewhere, before it is accepted as a game's data:
what `engines/godot3/template/pack.py --check` says of a file, and what
`mdk check` then says of a Godot 3 project whose content holds it.

The rules are the engine's own on opening a pack (core/io/
file_access_pack.cpp, PackedSourcePCK::try_open_pack, Godot 3.6): the mark
"GDPC" in the first four bytes, format 1, and a major.minor that is not
newer than the engine's; then that the index and the files are within the
file. The pack that passes is written by the devkit's packer; that the
pinned engine runs such a pack is shown where the engine runs
(tests/test_journey.py). No engine and no editor run here."""

import importlib.util
import json
import shutil
import struct
import subprocess  # nosec B404: runs the devkit's packer as a makefile does
import sys
import tempfile
import unittest
from pathlib import Path

from support import MUN_OS, ROOT

from mdk import checks, new, project

PACKER = ROOT / "engines" / "godot3" / "template" / "pack.py"
spec = importlib.util.spec_from_file_location("pack_under_test", PACKER)
packs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packs)

HEADER = 5 * 4 + 16 * 4 + 4        # mark, format, three version numbers; sixteen reserved words; the count of files


class Packs(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="mdk-pck-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)
        self.good = self.scratch / "good.pck"
        packs.write_pack(ROOT / "samples" / "hello-mun-godot3" / "game", self.good)
        self.bytes = self.good.read_bytes()
        self.engine = packs.engine_version()

    def said(self, data: bytes):
        offered = self.scratch / "offered.pck"
        offered.write_bytes(data)
        return packs.problem(offered)

    def with_version(self, format_=None, major=None, minor=None):
        mark, was_format, was_major, was_minor, patch = struct.unpack_from("<5I", self.bytes)
        return struct.pack("<5I", mark, was_format if format_ is None else format_, was_major if major is None else major,
                           was_minor if minor is None else minor, patch) + self.bytes[20:]

    def test_the_devkit_s_own_pack_passes(self):
        self.assertIsNone(packs.problem(self.good))

    def test_a_pack_of_this_or_an_earlier_engine_passes_and_a_newer_one_does_not(self):
        major, minor = self.engine[:2]
        self.assertGreater(minor, 0)                         # or there would be no earlier minor to try
        self.assertIsNone(self.said(self.with_version(minor=minor - 1)))
        self.assertIsNone(self.said(self.with_version(major=major - 1, minor=minor + 9)))
        self.assertIn("newer than this engine", self.said(self.with_version(minor=minor + 1)))
        self.assertIn("newer than this engine", self.said(self.with_version(major=major + 1, minor=0)))

    def test_what_is_not_a_pack(self):
        self.assertEqual(self.said(b""), "it is empty")
        settings = (ROOT / "samples" / "hello-mun-godot3" / "game" / "project.godot").read_bytes()
        for data in (settings, b"GD", b"PK\x03\x04" + bytes(200), self.bytes[4:]):
            self.assertIn("not a Godot pack", self.said(data))
        self.assertIn("pack format 2", self.said(self.with_version(format_=2)))      # as Godot 4 writes them

    def test_a_pack_cut_short_anywhere_is_refused(self):
        count, = struct.unpack_from("<I", self.bytes, HEADER - 4)
        self.assertGreater(count, 1)
        first_file, = struct.unpack_from("<Q", self.bytes, HEADER + 4 + struct.unpack_from("<I", self.bytes, HEADER)[0])
        for length, where in ((4, "header"), (HEADER - 1, "header"), (HEADER, "index"), (HEADER + 6, "index"),
                              (first_file - 1, "end of the file"), (len(self.bytes) - 17, "end of the file")):
            with self.subTest(length=length):
                found = self.said(self.bytes[:length])
                self.assertIsNotNone(found)
                self.assertIn("cut short", found)
                self.assertIn(where, found)

    def test_a_pack_with_no_project_in_it_is_refused(self):
        # The packer refuses to write such a pack, so one is put together here: one file, as the index says it.
        name = b"res://notes.txt"
        index = struct.pack("<I", len(name)) + name + struct.pack("<QQ", 0, 0) + bytes(16)
        self.assertIn("none is a project's settings",
                      self.said(self.bytes[:HEADER - 4] + struct.pack("<I", 1) + index))

    def test_a_file_that_is_not_there(self):
        self.assertIn("cannot be read", packs.problem(self.scratch / "never.pck"))

    def test_as_a_command_it_says_so_and_fails_and_leaves_the_file(self):
        offered = self.scratch / "empty.pck"
        offered.touch()
        for file, status in ((offered, 1), (self.good, 0)):
            before = file.read_bytes()
            done = subprocess.run(  # nosec B603: this Python and the devkit's own packer, no shell, paths the test made
                [sys.executable, str(PACKER), "--check", str(file)], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, status, done.stderr)
            self.assertEqual("it is empty" in done.stderr, bool(status))
            self.assertEqual(file.read_bytes(), before)


class Checked(unittest.TestCase):
    """`mdk check` on the pack that would go on the disk, whatever put it there."""

    def setUp(self):
        self.scratch = Path(tempfile.mkdtemp(prefix="mdk-pck-"))
        self.addCleanup(shutil.rmtree, self.scratch, True)

    def codes(self, folder: Path):
        report = checks.check_project(project.load(folder, MUN_OS), MUN_OS)
        return [finding.code for finding in report["errors"]], report

    def test_the_pack_in_the_content_is_looked_at_as_it_is_now(self):
        made = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS, engine="godot3")
        content = made / "build" / "content"
        content.mkdir(parents=True)
        self.assertIn("E-GODOT-PACK", self.codes(made)[0])                 # built, and no pack
        pack = content / "game.pck"
        packs.write_pack(made / "game", pack)
        self.assertNotIn("E-GODOT-PACK", self.codes(made)[0])
        for data in (b"", (made / "game" / "project.godot").read_bytes(), pack.read_bytes()[:40]):
            good = pack.read_bytes()
            pack.write_bytes(data)                                         # changed after the build
            codes, report = self.codes(made)
            self.assertIn("E-GODOT-PACK", codes)
            self.assertFalse(report["ok"])
            self.assertTrue(next(e for e in report["errors"] if e.code == "E-GODOT-PACK").remedy)
            pack.write_bytes(good)

    def godot3_with_an_empty_pack(self):
        made = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS, engine="godot3")
        (made / "build" / "content").mkdir(parents=True)
        (made / "build" / "content" / "game.pck").touch()
        return made, made / "mun-devkit.lock.json"

    def test_a_lock_that_is_damaged_or_names_no_known_engine_is_refused_and_not_taken_for_c(self):
        made, lock = self.godot3_with_an_empty_pack()
        written = json.loads(lock.read_text(encoding="utf-8"))
        self.assertEqual(written["engine"], "godot3")
        damaged = ('{"engine":', "[]", '"godot3"', "", json.dumps({**written, "engine": ["godot3"]}),
                   json.dumps({**written, "engine": "godto3"}), json.dumps({**written, "engine": None}))
        for text in damaged:
            with self.subTest(lock=text[:24]):
                lock.write_text(text, encoding="utf-8")
                codes, report = self.codes(made)
                self.assertIn("E-DEVKIT-LOCK", codes)
                self.assertFalse(report["ok"])
                self.assertTrue(next(e for e in report["errors"] if e.code == "E-DEVKIT-LOCK").remedy)
        lock.write_bytes(b"\xff\xfe not text")
        self.assertIn("E-DEVKIT-LOCK", self.codes(made)[0])
        lock.unlink()
        lock.mkdir()                                                       # there, and not a file that can be read
        self.assertIn("E-DEVKIT-LOCK", self.codes(made)[0])

    def test_a_linked_lock_must_be_readable(self):
        made, lock = self.godot3_with_an_empty_pack()
        saved = lock.rename(made / "metadata.json")
        lock.symlink_to(saved.name)
        self.assertIn("E-GODOT-PACK", self.codes(made)[0])
        saved.unlink()
        self.assertIn("E-DEVKIT-LOCK", self.codes(made)[0])
        lock.unlink()
        codes, _ = self.codes(made)
        self.assertNotIn("E-DEVKIT-LOCK", codes)
        self.assertNotIn("E-GODOT-PACK", codes)

    def test_a_project_from_before_engines_were_recorded_is_a_program_in_c_as_it_was(self):
        # No lock, or a lock with no engine in it: nothing is asked of its data, and nothing is said of its lock.
        made, lock = self.godot3_with_an_empty_pack()
        written = json.loads(lock.read_text(encoding="utf-8"))
        self.assertIn("E-GODOT-PACK", self.codes(made)[0])                 # a control: as written, the pack is looked at
        del written["engine"]
        lock.write_text(json.dumps(written), encoding="utf-8")
        for step in ("without the engine", "without the file"):
            with self.subTest(step=step):
                if step == "without the file":
                    lock.unlink()
                codes, _ = self.codes(made)
                self.assertNotIn("E-DEVKIT-LOCK", codes)
                self.assertNotIn("E-GODOT-PACK", codes)

    def test_a_game_in_c_with_a_damaged_lock_is_refused_too(self):
        made = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS)
        self.assertNotIn("E-DEVKIT-LOCK", self.codes(made)[0])
        (made / "mun-devkit.lock.json").write_text("[]")
        self.assertIn("E-DEVKIT-LOCK", self.codes(made)[0])

    def test_a_game_in_c_may_call_its_data_what_it_likes(self):
        made = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS)
        (made / "content" / "game.pck").write_text("this game's own format")
        self.assertNotIn("E-GODOT-PACK", self.codes(made)[0])


if __name__ == "__main__":
    unittest.main()
