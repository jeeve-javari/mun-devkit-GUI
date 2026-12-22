# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Input mdk must not trust (SECURITY.md, "What is in scope"): what a build
leaves in build/, the program a project names as its entry and
mun-project.toml. None of it may make mdk write outside the project, crash
or hold far more memory than the file itself; each ends as a finding with
its code. Nothing here needs the build environment: the build is a stand-in
that leaves in build/ what a hostile one could."""

import contextlib
import io
import os
import shutil
import struct
import subprocess  # nosec B404: only for the type of a stand-in build's result
import tracemalloc
from pathlib import Path
from unittest.mock import patch

from support import MUN_OS, SAMPLE, Scratch

from mdk import checks, cli, container, elf, project
from mdk.errors import MdkError

PROFILE = project.profile_record("linux-arm64-gl-v0")
SHT_STRTAB = 3


def expect(condition: bool, message: str = "") -> None:
    if not condition:
        raise AssertionError(message)


def entry_with_tables(strings: bytes, imported: list, versions: list) -> bytes:
    """A 64-bit little-endian AArch64 executable with section headers alone:
    a string table, a dynamic symbol table whose undefined symbols name the
    offsets `imported`, and a .gnu.version_r whose one file requires the
    versions named at the offsets `versions`. What elf.read walks, and no
    more."""
    header_size, section_size = 64, 64
    symbols = b"".join(struct.pack("<IBBHQQ", offset, 0x12, 0, 0, 0, 0) for offset in imported)
    needs = struct.pack("<HHIII", 1, len(versions), 0, 16, 0)
    needs += b"".join(struct.pack("<IHHII", 0, 0, 0, offset, 16 if index + 1 < len(versions) else 0)
                      for index, offset in enumerate(versions))
    at_strings = header_size
    at_symbols = at_strings + len(strings)
    at_needs = at_symbols + len(symbols)
    at_sections = at_needs + len(needs)
    sections = bytes(section_size)                                                     # the null section
    sections += struct.pack("<IIQQQQIIQQ", 0, SHT_STRTAB, 0, 0, at_strings, len(strings), 0, 0, 1, 0)
    sections += struct.pack("<IIQQQQIIQQ", 0, elf.SHT_DYNSYM, 0, 0, at_symbols, len(symbols), 1, 0, 8, 24)
    sections += struct.pack("<IIQQQQIIQQ", 0, elf.SHT_GNU_VERNEED, 0, 0, at_needs, len(needs), 1, 1, 8, 0)
    ident = b"\x7fELF" + bytes([2, 1, 1, 0]) + bytes(8)
    header = ident + struct.pack("<HHIQQQIHHHHHH", 2, 183, 1, 0, 0, at_sections, 0, header_size, 56, 0,
                                 section_size, 4, 0)
    return header + strings + symbols + needs + sections


class TheEntry(Scratch):
    def entry(self, content: bytes) -> Path:
        path = self.scratch / "game"
        path.write_bytes(content)
        return path

    def test_version_names_that_are_not_numbers_say_nothing_of_glibc(self):
        names = [b"", b"GLIBC_2.17", b"GLIBC_2..5", b"GLIBC_2.", "GLIBC_\u00b2".encode(), b"GLIBC_PRIVATE"]
        strings, offsets = b"", []
        for name in names:
            offsets.append(len(strings))
            strings += name + b"\0"
        path = self.entry(entry_with_tables(strings, [], offsets[1:]))
        # Of those, only GLIBC_2.17 is a version as the GNU toolchain writes one.
        self.assertEqual(elf.read(path)["glibc"], "2.17")
        errors, _, facts = checks.check_entry(path, PROFILE)
        self.assertNotIn("E-NOT-ELF", [finding.code for finding in errors])
        self.assertEqual(facts["glibc"], "2.17")

    def test_many_symbols_that_name_one_long_string_cost_it_once(self):
        name = b"a" * 4095                          # the longest name the reader takes
        strings = b"\0" + name + b"\0"
        content = entry_with_tables(strings, [1] * 20000, [])
        path = self.entry(content)
        tracemalloc.start()
        try:
            info = elf.read(path)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(info["imports"], [name.decode()])
        # What the reader may hold: the file it read and, at most, the names it bounds.
        # Reading each entry's name anew would hold 20000 copies of 4095 bytes, some 80 MB.
        expect(peak < len(content) + elf.NAMES_LIMIT, f"the reader held {peak} bytes")

    def test_names_beyond_the_bound_are_a_damaged_file(self):
        # Every offset into three strings of 4095 bytes names a different string: from offset k
        # of one, 4095 - k bytes, each counted with the share of its entry.
        long = b"a" * 4095 + b"\0"
        strings = b"\0" + long * 3
        offsets = [1 + copy * len(long) + k for copy in range(3) for k in range(4095)]
        counted = sum(4095 - k + elf.NAME_SHARE for k in range(4095)) * 3
        expect(counted > elf.NAMES_LIMIT, "the file must name more than the bound")
        path = self.entry(entry_with_tables(strings, offsets, []))
        with self.assertRaises(elf.NotElf):
            elf.read(path)
        errors, _, _ = checks.check_entry(path, PROFILE)
        self.assertEqual([finding.code for finding in errors], ["E-NOT-ELF"])


class TheProjectFile(Scratch):
    def project_with(self, replace: str, by: str) -> Path:
        target = self.scratch / "game"
        target.mkdir()
        text = (SAMPLE / "mun-project.toml").read_text(encoding="utf-8")
        expect(replace in text, f"the sample's description has no {replace!r}")
        (target / "mun-project.toml").write_text(text.replace(replace, by, 1), encoding="utf-8")
        return target

    def refused(self, target: Path) -> str:
        with self.assertRaises(MdkError) as refusal:
            project.load(target, MUN_OS)
        return refusal.exception.code

    def test_a_profile_is_named_never_given_as_a_path(self):
        for name in ("../front-display", "/etc/hosts", "profiles/linux-arm64-gl-v0"):
            target = self.project_with('profile = "linux-arm64-gl-v0"', f'profile = "{name}"')
            self.assertEqual(self.refused(target), "E-PROFILE", name)
            shutil.rmtree(target)

    def test_paths_that_are_not_strings(self):
        target = self.project_with('content = "build/content"', 'content = 5')
        self.assertEqual(self.refused(target), "E-PROJECT")
        shutil.rmtree(target)
        target = self.project_with('[card]\n', '[card]\ncover = 5\n')
        self.assertEqual(self.refused(target), "E-PROJECT")


class TheBuildFolder(Scratch):
    def setUp(self):
        super().setUp()
        self.game = self.scratch / "game"
        self.game.mkdir()
        shutil.copy(SAMPLE / "mun-project.toml", self.game)
        self.outside = self.scratch / "outside"
        self.outside.mkdir()

    def build(self, leave, status: int, output: str = "make\n"):
        """`mdk build` with a stand-in for the environment: `leave` puts in
        the project what the build leaves there."""
        def stand_in(command, directory, mun_os, **_options):
            leave(Path(directory))
            return subprocess.CompletedProcess(command, status, stdout=output, stderr="")

        said = io.StringIO()
        with patch.object(container, "run", stand_in), \
                patch.object(container, "describe", lambda: {"image": "a stand-in"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
            code = cli.main(["build", "--project", str(self.game), "--mun-os", str(MUN_OS)])
        return code, said.getvalue()

    def test_links_left_at_the_build_s_files_are_replaced_not_written_through(self):
        kept = {name: self.outside / name for name in ("profile", "commands", "record")}
        for path in kept.values():
            path.write_text("the developer's own\n", encoding="utf-8")

        def leave(directory: Path):
            (directory / "build").mkdir()
            os.symlink(kept["profile"], directory / "build" / "build.log")
            os.symlink(kept["commands"], directory / "build" / checks.COMMANDS_FILE)
            os.symlink(kept["record"], directory / "build" / "BUILD-INFO.json")
            (directory / "build" / "hello-mun").write_bytes(b"not a program")

        code, _ = self.build(leave, 0, "make\ncc -O2 -c main.c -o build/main.o\necho done >> ~/.profile\n")
        self.assertNotEqual(code, 0)                  # the stand-in's entry is no program
        for path in kept.values():
            self.assertEqual(path.read_text(encoding="utf-8"), "the developer's own\n", path.name)
        for name in ("build.log", checks.COMMANDS_FILE, "BUILD-INFO.json"):
            written = self.game / "build" / name
            self.assertFalse(written.is_symlink(), name)
            self.assertTrue(written.is_file(), name)
        self.assertIn("echo done >> ~/.profile", (self.game / "build" / "build.log").read_text(encoding="utf-8"))

    def test_a_failed_build_s_log_goes_into_the_project_too(self):
        def leave(directory: Path):
            (directory / "build").mkdir()
            os.symlink(self.outside / "profile", directory / "build" / "build.log")

        code, said = self.build(leave, 1, "make\nsomething failed\n")
        self.assertEqual(code, 1)
        self.assertIn("E-BUILD", said)
        self.assertEqual(os.listdir(self.outside), [])
        self.assertIn("something failed", (self.game / "build" / "build.log").read_text(encoding="utf-8"))

    def test_a_build_folder_that_is_a_link_is_refused(self):
        code, said = self.build(lambda directory: os.symlink(self.outside, directory / "build"), 0)
        self.assertEqual(code, 1)
        self.assertIn("E-OUTPUT", said)
        self.assertEqual(os.listdir(self.outside), [])

    def test_the_package_s_folder_is_refused_when_it_is_a_link(self):
        found = project.load(self.game, MUN_OS)
        os.symlink(self.outside, self.game / "build")
        with self.assertRaises(MdkError) as refusal:
            found.output_folder()
        self.assertEqual(refusal.exception.code, "E-OUTPUT")
        self.assertEqual(os.listdir(self.outside), [])
