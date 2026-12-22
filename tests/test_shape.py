# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A card's MUN Shape package (MUN OS's docs/shape.md): named with
card.shape, judged by MUN OS's own checker in `mdk check`, put on the card by
MUN OS's card tool in `mdk pack`, and read back from the image.

The packages are MUN OS's own: its sample `sea`, and its defective fixtures,
each listed there with the block a console drops for it (none listed: the
package is not used at all). What a console would use of a card is asked of
MUN OS's tool on the image, apart from mdk."""

import hashlib
import io
import importlib
import json
import os
import shutil
import subprocess  # nosec B404: runs mdk and MUN OS's card tool
import sys
import unittest
from pathlib import Path, PurePosixPath
from unittest import mock

from support import MUN_OS, ROOT, SAMPLE, Scratch, needs, packed_as
from test_pack import ENTRY, e2fsprogs

from mdk import checks, osrepo, pack, project
from mdk.errors import MdkError

TOOLS = osrepo.mun_card(MUN_OS)
SHAPETOOLS = importlib.import_module("mun_card.shapetools")     # the module behind `mun-card shape`
SEA = MUN_OS / "examples" / "shape" / "sea"
HELLO = packed_as("hello-mun")      # the package or the disk image, by the MUN OS in use


def fixture(dropping: bool) -> str:
    """A defective package of MUN OS's own list: one whose fault drops a block,
    or one whose fault leaves the package unused."""
    return next(name for name, (_, _, block, _) in SHAPETOOLS.FIXTURES.items()
                if name not in SHAPETOOLS.FIXTURE_READY and bool(block) == dropping)


def codes(findings):
    return [finding.code for finding in findings]


PROJECT = ('[project]\nname = "shaped"\n[card]\nid = "mun.shaped"\ntitle = "Shaped"\nversion = "1.0.0"\n'
           'profile = "{profile}"\n{shape}[build]\nrun = "true"\nentry = "build/shaped"\n{content}')


class Check(Scratch):
    """What `mdk check` says of a package, by MUN OS's checker."""

    def project(self, shape='shape = "shape"\n', profile="linux-arm64-gl-v0", content='content = "build/content"\n'):
        (self.scratch / "mun-project.toml").write_text(PROJECT.format(profile=profile, shape=shape, content=content))
        (self.scratch / "build" / "content").mkdir(parents=True, exist_ok=True)
        return project.load(self.scratch, MUN_OS)

    def sea(self, folder="shape"):
        SHAPETOOLS.init_package(self.scratch / folder, example=SEA)

    def test_a_package_a_console_would_use_whole_passes_and_is_reported(self):
        self.sea()
        errors, warnings, used = checks.check_shape(self.project(), MUN_OS)
        self.assertEqual((errors, warnings), ([], []))
        declared = json.loads((SEA / "shape.json").read_text())["format"]
        self.assertEqual((used["folder"], used["state"], used["format"]), ("shape", "ready", declared))
        report = checks.check_project(self.project(), MUN_OS)
        self.assertEqual(report["shape"], used)
        self.assertIn(f"shape    shape: {declared}, a console would use all of it", checks.render(report))

    def test_a_package_a_console_would_use_in_part_or_not_at_all_is_refused_unless_allowed(self):
        for dropping, state in ((True, "partial"), (False, "unused")):
            name = fixture(dropping)
            code = SHAPETOOLS.FIXTURES[name][1]
            with self.subTest(fixture=name):
                folder = SHAPETOOLS.write_fixture(self.scratch / "fixtures", name).relative_to(self.scratch)
                errors, warnings, used = checks.check_shape(self.project(f'shape = "{folder}"\n'), MUN_OS)
                self.assertEqual((codes(errors), warnings, used["state"]), (["E-SHAPE"], [], state))
                self.assertIn(f"[{code}]", errors[0].message)
                allowed = self.project(f'shape = "{folder}"\nshape_partial = true\n')
                errors, warnings, used = checks.check_shape(allowed, MUN_OS)
                self.assertEqual((errors, codes(warnings), used["state"]), ([], ["W-SHAPE-PARTIAL"], state))
                self.assertIn(f"[{code}]", warnings[0].message)

    def test_a_folder_that_is_not_there_or_holds_no_package_is_refused(self):
        errors, _, used = checks.check_shape(self.project(), MUN_OS)
        self.assertEqual((codes(errors), used), (["E-SHAPE"], None))
        (self.scratch / "shape").mkdir()
        errors, _, used = checks.check_shape(self.project(), MUN_OS)
        # docs/shape.md: shape.json that is not a readable file is `shape_unreadable`, and the package unused.
        self.assertEqual((codes(errors), used["state"]), (["E-SHAPE"], "unused"))
        self.assertIn("[shape_unreadable]", errors[0].message)

    def test_a_path_through_a_file_is_not_a_folder_and_says_so_in_check_and_pack(self):
        (self.scratch / "plain").write_text("a file, not a folder\n")
        found = self.project('shape = "plain/package"\n')
        errors, _, used = checks.check_shape(found, MUN_OS)
        self.assertEqual((codes(errors), used), (["E-SHAPE"], None))
        self.assertIn("plain/package", errors[0].message)
        # Through the command line as a developer meets it: a finding, never a traceback. `mdk check`
        # exits 2 when it finds an error, and any other command 1 (cli.py; the README's commands).
        for command, status in (("check", 2), ("pack", 1)):
            with self.subTest(command=command):
                done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, on a project the test wrote
                    [sys.executable, str(ROOT / "mdk"), command, "--project", str(self.scratch)],
                    capture_output=True, text=True, env={**os.environ, "MUN_OS_DIR": str(MUN_OS)})
                said = done.stdout + done.stderr
                self.assertEqual((done.returncode, "Traceback" in said), (status, False), said)
                self.assertIn("E-SHAPE", said)

    def test_a_folder_that_cannot_be_read_is_reported_with_its_path(self):
        found = self.project()
        folder = found.shape
        examine = os.lstat

        def refused(path, *args, **kwargs):
            if Path(path) == folder:
                raise PermissionError(13, "Permission denied", str(path))
            return examine(path, *args, **kwargs)

        with mock.patch.object(checks.os, "lstat", refused):
            errors, _, used = checks.check_shape(found, MUN_OS)
        self.assertEqual((codes(errors), used), (["E-SHAPE"], None))
        self.assertIn(found.card["shape"], errors[0].message)
        self.assertIn("Permission denied", errors[0].detail or "")

    def test_a_package_inside_the_content_is_refused(self):
        # The name is MUN's, for the package the card tool puts there: with card.shape or without it.
        self.sea(f"build/content/{TOOLS.shape.PACKAGE_DIR}")
        for shape in ("", 'shape = "shape"\n'):
            with self.subTest(shape=shape):
                if shape:
                    self.sea()
                errors, _, _ = checks.check_shape(self.project(shape), MUN_OS)
                self.assertEqual(codes(errors), ["E-SHAPE"])

    def test_a_profile_without_content_cannot_carry_a_package(self):
        self.sea()
        errors, _, used = checks.check_shape(self.project(profile="linux-arm64-v0", content=""), MUN_OS)
        self.assertEqual((codes(errors), used["state"]), (["E-SHAPE"], "ready"))

    def test_the_project_file_says_what_shape_and_shape_partial_are(self):
        for shape in ("shape = 3\n", 'shape = ""\n', "shape_partial = true\n", 'shape = "shape"\nshape_partial = "yes"\n'):
            with self.subTest(shape=shape), self.assertRaises(MdkError) as refused:
                self.project(shape)
            self.assertEqual(refused.exception.code, "E-PROJECT")
        with self.assertRaises(MdkError) as outside:
            checks.check_shape(self.project('shape = "../elsewhere"\n'), MUN_OS)
        self.assertEqual(outside.exception.code, "E-PROJECT")


@needs("" if ENTRY.is_file() else f"{ENTRY.relative_to(ROOT)} is not built (run `make sample`)")
@needs("" if e2fsprogs() else "e2fsprogs (mke2fs, debugfs) is not installed")
class Pack(Scratch):
    """The sample packed with a package: the card carries it as checked."""

    def project_copy(self, shape=""):
        target = self.scratch / "hello"
        if target.exists():
            shutil.rmtree(target)
        (target / "build").mkdir(parents=True)
        settings = (SAMPLE / "mun-project.toml").read_text()
        (target / "mun-project.toml").write_text(settings.replace("\n[build]", f"{shape}\n[build]", 1))
        shutil.copy(ENTRY, target / "build")
        shutil.copytree(SAMPLE / "build" / "content", target / "build" / "content")
        return target

    def mdk_pack(self, target):
        return subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "pack", "--project", str(target)], capture_output=True, text=True)

    def card_tool(self, *arguments):
        """MUN OS's own tool, asked here and not through mdk."""
        return subprocess.run(  # nosec B603: this Python and the MUN OS checkout's card tool, no shell, on an image the test made
            osrepo.card_tool(MUN_OS) + list(arguments), capture_output=True, text=True)

    def test_the_card_carries_the_package_and_the_record_says_what_a_console_reads(self):
        target = self.project_copy('shape = "shape"\n')
        SHAPETOOLS.init_package(target / "shape", example=SEA)
        done = self.mdk_pack(target)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        image = target / "build" / HELLO
        record = json.loads((target / "build" / "hello-mun.card.json").read_text())
        seen = json.loads(self.card_tool("inspect", str(image), "--json").stdout)
        self.assertEqual((record["shape"], record["shape"]["state"]), (seen["shape"], "ready"))
        self.assertEqual(self.card_tool("shape", "check", str(image)).returncode, 0)     # all of it used
        self.assertIn(f"Shape {seen['shape']['format']}, ready", done.stdout)
        # Without card.shape the card has no package, and the record says nothing of one.
        target = self.project_copy()
        self.assertEqual(self.mdk_pack(target).returncode, 0)
        self.assertNotIn("shape", json.loads((target / "build" / "hello-mun.card.json").read_text()))

    def test_a_package_used_in_part_goes_on_the_card_only_when_allowed(self):
        name = fixture(dropping=True)
        target = self.project_copy('shape = "shape"\n')
        shutil.copytree(SHAPETOOLS.write_fixture(self.scratch / "fixtures", name), target / "shape")
        image = target / "build" / HELLO
        refused = self.mdk_pack(target)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("E-SHAPE", refused.stdout + refused.stderr)
        self.assertFalse(image.exists())
        (target / "mun-project.toml").write_text((target / "mun-project.toml").read_text().replace(
            'shape = "shape"\n', 'shape = "shape"\nshape_partial = true\n'))
        done = self.mdk_pack(target)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        record = json.loads((target / "build" / "hello-mun.card.json").read_text())
        seen = json.loads(self.card_tool("inspect", str(image), "--json").stdout)
        self.assertEqual((record["shape"], record["shape"]["state"]), (seen["shape"], "partial"))
        self.assertEqual(self.card_tool("shape", "check", str(image)).returncode, 2)     # a part dropped

    def read_back_otherwise(self):
        """The card tool's inspection, with the package read as a card that lost it would read."""
        run = subprocess.run

        def inspected_otherwise(command, **options):
            done = run(command, **options)
            if "inspect" in command:
                seen = json.loads(done.stdout)
                seen["shape"]["state"] = "unused"
                done = subprocess.CompletedProcess(done.args, done.returncode, json.dumps(seen), done.stderr)
            return done
        return mock.patch.object(pack.subprocess, "run", side_effect=inspected_otherwise)

    def packed(self, target):
        """A first disk and its record, made as always, and what they hold. The project then names another
        version, so that a disk made after it is not the same, byte for byte."""
        done = self.mdk_pack(target)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        earlier = self.outputs(target)
        settings = target / "mun-project.toml"
        settings.write_text(settings.read_text().replace('version = "0.1.0"', 'version = "0.1.1"', 1))
        return earlier

    def outputs(self, target):
        """What the build folder holds of a pack, by SHA-256: the disk, its record, and any folder a pack
        worked in."""
        return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (target / "build").iterdir()
                if path.name in (HELLO, "hello-mun.card.json")} | \
            {path.name: None for path in (target / "build").iterdir() if path.name.startswith(".mdk-pack-")}

    def test_a_card_that_does_not_read_back_as_checked_is_refused(self):
        target = self.project_copy('shape = "shape"\n')
        SHAPETOOLS.init_package(target / "shape", example=SEA)
        with self.read_back_otherwise(), self.assertRaises(MdkError) as refused:
            pack.pack(project.load(target, MUN_OS), MUN_OS)
        self.assertEqual(refused.exception.code, "E-SHAPE")
        self.assertEqual(self.outputs(target), {})              # no disk, no record, nothing it was made in

    def on_card(self, image, name):
        """A file of the card's package, read with MUN OS's own reader, apart from mdk."""
        source = TOOLS.source.DebugfsSource(image, TOOLS.image.find_tool("debugfs"))
        return source.read(f"content/{TOOLS.shape.PACKAGE_DIR}/{name}", TOOLS.shape.PACKAGE_MAX_BYTES)

    def test_an_edit_after_the_check_does_not_reach_the_card_and_the_next_pack_takes_it(self):
        target = self.project_copy('shape = "shape"\n')
        SHAPETOOLS.init_package(target / "shape", example=SEA)
        manifest = target / "shape" / "shape.json"
        checked = manifest.read_bytes()
        edited = json.loads(checked)
        edited["palette"]["accent"] = "#AACC66" if edited["palette"].get("accent") != "#AACC66" else "#66AACC"
        check = checks.check_project

        def then_edited(*args, **options):
            report = check(*args, **options)
            manifest.write_text(json.dumps(edited))          # a valid package still, as the check would say
            return report

        with mock.patch.object(checks, "check_project", side_effect=then_edited):
            pack.pack(project.load(target, MUN_OS), MUN_OS)
        image = target / "build" / HELLO
        self.assertEqual(self.on_card(image, "shape.json"), checked)
        self.assertEqual(self.mdk_pack(target).returncode, 0)
        self.assertEqual(json.loads(self.on_card(image, "shape.json")), edited)

    def refused_when_changed(self, target, commands: str, said: str):
        """Pack `target` with its card changed by debugfs `commands` once the card tool has made it, and
        see it refused for `said`, with nothing left behind."""
        script = self.scratch / "commands"
        script.write_text(commands)
        debugfs = TOOLS.image.find_tool("debugfs")
        run = subprocess.run

        def changed_after(command, **options):
            done = run(command, **options)
            if "create" in command and done.returncode == 0:
                image = Path(command[command.index("create") + 1])
                run([debugfs, "-w", "-f", str(script), str(image)], capture_output=True, check=True)
            return done

        with mock.patch.object(pack.subprocess, "run", side_effect=changed_after), \
                self.assertRaises(MdkError) as refused:
            pack.pack(project.load(target, MUN_OS), MUN_OS)
        self.assertEqual(refused.exception.code, "E-SHAPE")
        self.assertIn(said, refused.exception.message)
        self.assertEqual(self.outputs(target), {})

    def test_a_card_whose_package_is_not_the_checked_one_byte_for_byte_is_refused(self):
        # The card is changed after the card tool made it, in ways that keep the package ready: one byte of
        # a sound's samples, or a file no manifest names. Only a comparison of what the card holds tells.
        package = f"/content/{TOOLS.shape.PACKAGE_DIR}"
        for case in ("a changed sound", "a file more"):
            with self.subTest(case=case):
                target = self.project_copy('shape = "shape"\n')
                SHAPETOOLS.init_package(target / "shape", example=SEA)
                local = self.scratch / "local"
                if case == "a changed sound":
                    sound = sorted((target / "shape").rglob("*.wav"))[0]
                    name = PurePosixPath(sound.relative_to(target / "shape").as_posix())
                    data = bytearray(sound.read_bytes())
                    data[len(data) // 2] ^= 1                    # within the samples: still a sound
                    local.write_bytes(bytes(data))
                    self.refused_when_changed(target, f'cd "{package}/{name.parent}"\nrm "{name.name}"\n'
                                                      f'write "{local}" "{name.name}"\n', str(name))
                else:
                    local.write_bytes(b"not named by the manifest\n")
                    self.refused_when_changed(target, f'cd "{package}"\nwrite "{local}" "extra.txt"\n', "extra.txt")

    def test_a_refused_card_leaves_the_last_disk_and_its_record_as_they_were(self):
        target = self.project_copy('shape = "shape"\n')
        SHAPETOOLS.init_package(target / "shape", example=SEA)
        earlier = self.packed(target)
        with self.read_back_otherwise(), self.assertRaises(MdkError) as refused:
            pack.pack(project.load(target, MUN_OS), MUN_OS)
        self.assertEqual(refused.exception.code, "E-SHAPE")
        self.assertEqual(self.outputs(target), earlier)

    def failing_replace(self, *failing):
        """Path.replace failing for a move onto, or out of, one of the paths named."""
        kind = type(self.scratch)
        replace = kind.replace
        failing = {Path(os.path.realpath(path)) for path in failing}

        def replaced(path, destination):
            if {Path(os.path.realpath(path)), Path(os.path.realpath(destination))} & failing:
                raise OSError(5, "Input/output error")
            return replace(path, destination)
        return mock.patch.object(kind, "replace", replaced)

    def test_a_folder_at_the_disk_path_and_its_contents_stay_in_place(self):
        target = self.project_copy('shape = "shape"\n')
        SHAPETOOLS.init_package(target / "shape", example=SEA)
        disk = target / "build" / HELLO
        disk.mkdir()
        note = disk / "project.txt"
        note.write_text("keep")
        record = disk.with_name("hello-mun.card.json")
        record.write_bytes(b"prior")
        done = self.mdk_pack(target)
        self.assertEqual(done.returncode, 1)
        self.assertIn("E-CARD-WRITE", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(note.read_text(), "keep")
        self.assertEqual(record.read_bytes(), b"prior")
        self.assertEqual(list(disk.parent.glob(".mdk-pack-*")), [])

    def test_a_disk_that_never_moved_needs_no_recovery(self):
        target = self.project_copy('shape = "shape"\n')
        SHAPETOOLS.init_package(target / "shape", example=SEA)
        earlier = self.packed(target)
        image = target / "build" / HELLO
        with self.failing_replace(image), self.assertRaises(MdkError) as refused:
            pack.pack(project.load(target, MUN_OS), MUN_OS)
        self.assertEqual(refused.exception.code, "E-CARD-WRITE")
        self.assertNotIn(".mdk-pack-", refused.exception.message)
        self.assertEqual(self.outputs(target), earlier)

    def test_a_link_at_the_disk_path_is_refused_and_left_as_it_is(self):
        # A link is not a disk a pack made: whether it names a file, a folder or nothing, it stays a link to
        # what it named, and what it names is neither moved nor written to.
        elsewhere = self.scratch / "elsewhere"
        for kind in ("a file", "a folder", "nothing"):
            with self.subTest(link_to=kind):
                target = self.project_copy()
                shutil.rmtree(elsewhere, ignore_errors=True)
                elsewhere.mkdir()
                named = elsewhere / "theirs"
                if kind == "a file":
                    named.write_bytes(b"theirs")
                elif kind == "a folder":
                    named.mkdir()
                    (named / "project.txt").write_text("keep")
                disk = target / "build" / HELLO
                disk.symlink_to(named)
                record = disk.with_name("hello-mun.card.json")
                record.write_bytes(b"prior")
                done = self.mdk_pack(target)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("E-CARD-WRITE", done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertTrue(disk.is_symlink())
                self.assertEqual(os.readlink(disk), str(named))
                self.assertEqual(record.read_bytes(), b"prior")
                self.assertEqual(list(disk.parent.glob(".mdk-pack-*")), [])
                if kind == "a file":
                    self.assertEqual(named.read_bytes(), b"theirs")
                elif kind == "a folder":
                    self.assertEqual([path.name for path in named.iterdir()], ["project.txt"])
                    self.assertEqual((named / "project.txt").read_text(), "keep")
                else:
                    self.assertFalse(os.path.lexists(named))

    def test_an_earlier_disk_is_replaced_and_its_record_follows(self):
        target = self.project_copy()
        earlier = self.packed(target)
        done = self.mdk_pack(target)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        now = self.outputs(target)
        self.assertEqual(set(now), {HELLO, "hello-mun.card.json"})     # no folder of a pack is left
        self.assertNotEqual(now[HELLO], earlier[HELLO])
        image = target / "build" / HELLO
        self.assertTrue(image.is_file() and not image.is_symlink())
        record = json.loads(image.with_name("hello-mun.card.json").read_text())
        self.assertEqual(record["image_sha256"], now[HELLO])

    def test_a_cleanup_error_keeps_the_new_pair_and_names_the_earlier_image(self):
        target = self.project_copy()
        earlier = self.packed(target)
        image = target / "build" / HELLO
        record = image.with_suffix(".card.json")
        left = []
        unlink = Path.unlink

        def fail_cleanup(path, *args, **kwargs):
            if path.name == "earlier" and path.parent.name.startswith(".mdk-pack-"):
                left.append(path)
                raise OSError(5, "Input/output error")
            return unlink(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", fail_cleanup), mock.patch.object(sys, "stderr", io.StringIO()) as err:
            report = pack.pack(project.load(target, MUN_OS), MUN_OS)
        self.assertEqual(len(left), 1)
        self.assertEqual(hashlib.sha256(left[0].read_bytes()).hexdigest(), earlier[image.name])
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        self.assertNotEqual(digest, earlier[image.name])
        self.assertEqual(report["image_sha256"], digest)
        self.assertEqual(json.loads(record.read_bytes())["image_sha256"], digest)
        self.assertIn("W-CARD-CLEANUP", err.getvalue())
        self.assertIn(str(left[0]), err.getvalue())

    def test_a_record_that_cannot_be_put_in_place_brings_the_earlier_disk_back(self):
        for first in (False, True):
            with self.subTest(earlier_disk=first):
                target = self.project_copy('shape = "shape"\n')
                SHAPETOOLS.init_package(target / "shape", example=SEA)
                earlier = self.packed(target) if first else {}
                record = target / "build" / "hello-mun.card.json"
                with self.failing_replace(record), self.assertRaises(MdkError) as refused:
                    pack.pack(project.load(target, MUN_OS), MUN_OS)
                self.assertEqual(refused.exception.code, "E-CARD-WRITE")
                self.assertEqual(self.outputs(target), earlier)

    def test_an_earlier_disk_that_cannot_be_put_back_is_kept_and_named(self):
        target = self.project_copy('shape = "shape"\n')
        SHAPETOOLS.init_package(target / "shape", example=SEA)
        earlier = self.packed(target)
        record = Path(os.path.realpath(target / "build" / "hello-mun.card.json"))
        image = Path(os.path.realpath(target / "build" / HELLO))
        aside = []
        replace = type(image).replace

        def replaced(path, destination):
            path, destination = Path(os.path.realpath(path)), Path(os.path.realpath(destination))
            if destination == record:
                raise OSError(5, "Input/output error")
            if destination == image and aside and path == aside[0]:
                raise OSError(5, "Input/output error")       # putting the earlier disk back fails too
            if path == image:
                aside.append(destination)
            return replace(path, destination)

        with mock.patch.object(type(image), "replace", replaced), self.assertRaises(MdkError) as refused:
            pack.pack(project.load(target, MUN_OS), MUN_OS)
        self.assertEqual(refused.exception.code, "E-CARD-WRITE")
        self.assertEqual(len(aside), 1)
        self.assertIn(str(aside[0]), refused.exception.message)
        digest = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (aside[0], record)}
        self.assertEqual(digest[aside[0]], earlier[HELLO])          # where the error says it is
        self.assertEqual(digest[record], earlier["hello-mun.card.json"])


if __name__ == "__main__":
    unittest.main()
