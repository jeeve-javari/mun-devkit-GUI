# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Packing the sample with MUN OS's card tool: the card is one a console's
validator accepts, it holds exactly the build, and making it again gives the
same image. Skipped, with the reason, without the sample's build or e2fsprogs."""

import contextlib
import errno
import hashlib
import io
import json
import os
import shutil
import subprocess  # nosec B404: runs mdk and MUN OS's card tool
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from support import MUN_OS, ROOT, SAMPLE, Scratch, needs, packed_as

from mdk import checks, cli, osrepo, pack, project
from mdk.errors import MdkError

ENTRY = SAMPLE / "build" / "hello-mun"
HELLO = packed_as("hello-mun")      # the package or the disk image, by the MUN OS in use


def e2fsprogs() -> bool:
    try:
        osrepo.mun_card(MUN_OS).image.find_tool("mke2fs")
        return True
    except Exception:
        return False


@needs("" if ENTRY.is_file() else f"{ENTRY.relative_to(ROOT)} is not built (run `make sample`)")
@needs("" if e2fsprogs() else "e2fsprogs (mke2fs, debugfs) is not installed")
class Pack(Scratch):
    def project_copy(self):
        """The sample's description and build, copied: packing never touches the sample itself."""
        target = self.scratch / "hello"
        (target / "build").mkdir(parents=True)
        shutil.copy(SAMPLE / "mun-project.toml", target)
        shutil.copy(ENTRY, target / "build")
        shutil.copytree(SAMPLE / "build" / "content", target / "build" / "content")
        return target

    def mdk(self, *arguments, timeout=None):
        return subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), *arguments], capture_output=True, text=True, timeout=timeout)

    def inspected(self, image: Path):
        """What MUN OS's own tool says of an image, asked here and not through mdk."""
        done = subprocess.run(  # nosec B603: this Python and the MUN OS checkout's card tool, no shell, on an image the test made
            osrepo.card_tool(MUN_OS) + ["inspect", str(image), "--json"], capture_output=True, text=True)
        return json.loads(done.stdout)

    def test_the_record_has_the_edition_mun_os_gives_the_card_and_none_of_its_own(self):
        """The edition is MUN OS's name for a game's content. mdk does not
        work it out: the record carries what `mun-card inspect` says, and
        nothing when the MUN OS in use does not tell editions (the published
        v0.1.0-dev.5 does not; with it this test shows only the absence)."""
        target = self.project_copy()
        record_file, image = target / "build" / "hello-mun.card.json", target / "build" / HELLO

        def packed():
            done = self.mdk("pack", "--project", str(target))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            return json.loads(record_file.read_text()), done.stdout

        record, said = packed()
        seen = self.inspected(image)
        self.assertEqual(record.get("edition"), seen.get("edition"))
        self.assertEqual("edition" in record, "edition" in seen)
        self.assertEqual("edition " in said, "edition" in seen)
        if "edition" not in seen:
            return
        self.assertIn(f"edition {seen['edition']}", said)
        self.assertEqual(packed()[0]["edition"], record["edition"])              # the same content, the same name
        (target / "build" / "content" / "added.txt").write_text("more of the game")
        changed, _ = packed()
        self.assertNotEqual(changed["edition"], record["edition"])               # other content, another name
        self.assertEqual(changed["edition"], self.inspected(image)["edition"])

    # Names a file system allows and a shell trips on. Every MUN OS the devkit packs with reads these.
    AWKWARD = ("with space.txt", "música/音楽.dat", "tab\there.txt", "-dash first", "back\\slash",
               "/".join(f"level{depth}" for depth in range(20)) + "/leaf")
    # These, only a MUN OS that reads every name byte for byte (v0.1.0-dev.6 on).
    QUOTED = ("quote's \"q\".txt",)

    def with_names(self, names) -> Path:
        target = self.project_copy()
        for number, name in enumerate(names):
            file = target / "build" / "content" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(f"file {number}", encoding="utf-8")
        return target

    def test_content_under_awkward_names_is_packed_whole_and_named_alike_at_any_size(self):
        """The edition is MUN OS's digest of what the game is and nothing
        else (its docs/library.md): the same content in a package of another
        size is the same edition, and each file's name is part of it, so a
        name read wrongly would show as another edition. The reference is
        MUN OS's own tool, asked apart from mdk."""
        target = self.with_names(self.AWKWARD)
        settings, image = target / "mun-project.toml", target / "build" / HELLO
        description = settings.read_text(encoding="utf-8")
        seen = {}
        for size in (None, 32):
            if size is not None:
                settings.write_text(self.sized(description, str(size)), encoding="utf-8")
            done = self.mdk("pack", "--project", str(target))
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            seen[size] = self.inspected(image)
            self.assertTrue(seen[size]["valid"], seen[size])
            record = json.loads((target / "build" / "hello-mun.card.json").read_text(encoding="utf-8"))
            self.assertEqual(record.get("edition"), seen[size].get("edition"))
        self.assertEqual(image.stat().st_size, 32 * 1024 * 1024)
        self.assertEqual(seen[None].get("edition"), seen[32].get("edition"))
        if "edition" not in seen[32]:
            return                              # a MUN OS that tells no edition: the packs above are the test
        # One of those names spelt otherwise is other content: were names not part of what is read, this would pass unseen.
        (target / "build" / "content" / "with space.txt").rename(target / "build" / "content" / "with  space.txt")
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotEqual(self.inspected(image)["edition"], seen[32]["edition"])

    def test_a_name_the_mun_os_in_use_cannot_read_back_is_refused_and_one_it_can_is_packed(self):
        """Quotation marks in a name: MUN OS reads them from v0.1.0-dev.6 on,
        and before that its tool refuses the image it has just made
        (`source_unreadable`). Which of the two this MUN OS does is asked of
        its own tool, on a card made by it alone; mdk must do the same and,
        when it refuses, leave nothing in place."""
        staged = self.scratch / "reference"
        staged.mkdir()
        (staged / self.QUOTED[0]).write_text("file", encoding="utf-8")
        reference = self.scratch / "reference.img"
        made = subprocess.run(  # nosec B603: this Python and the MUN OS checkout's card tool, no shell, on files the test wrote
            osrepo.card_tool(MUN_OS) + ["create", str(reference), "--variant", "game-gl", "--game", str(ENTRY),
                                        "--content", str(staged), "--size", "16", "--force"],
            capture_output=True, text=True)
        self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
        reads_it = self.inspected(reference).get("valid") is True

        target = self.with_names(self.QUOTED)
        done = self.mdk("pack", "--project", str(target))
        build = sorted(path.name for path in (target / "build").iterdir())
        if reads_it:
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertTrue(self.inspected(target / "build" / HELLO)["valid"])
        else:
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertIn("E-CARD-INVALID", done.stderr)
            self.assertEqual(build, ["content", "hello-mun"])

    DECLARED = ('\n[saves]\ndirectory = ".hello/save"\nunits = ["*.sav", "screen-*.zsc"]\n'
                'checks = ["zlib-xml", "zlib"]\nmax_bytes = 1048576\n')

    PROFILE = 'profile = "linux-arm64-gl-v0"\n'

    def sized(self, description: str, size: str) -> str:
        """`description`, a project's that names no size, with card.size_mib written as `size`."""
        self.assertEqual((description.count(self.PROFILE), description.count("size_mib")), (1, 0))
        return description.replace(self.PROFILE, f"{self.PROFILE}size_mib = {size}\n")

    def declaring(self, text: str) -> Path:
        target = self.project_copy()
        with (target / "mun-project.toml").open("a", encoding="utf-8") as settings:
            settings.write(text)
        return target

    def test_directory_saves_declared_in_the_project_are_what_a_console_reads_from_the_card(self):
        target = self.declaring(self.DECLARED)
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        wanted = {"directory": ".hello/save", "units": ["*.sav", "screen-*.zsc"], "checks": ["zlib-xml", "zlib"],
                  "max_bytes": 1048576}
        seen = self.inspected(target / "build" / HELLO)
        self.assertTrue(seen["valid"])
        self.assertEqual({key: seen["card"]["saves_" + key] for key in wanted}, wanted)
        self.assertEqual(json.loads((target / "build" / "hello-mun.card.json").read_text())["saves"], wanted)

    def test_a_card_with_no_such_declaration_says_nothing_of_it(self):
        target = self.project_copy()
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        self.assertNotIn("saves", json.loads((target / "build" / "hello-mun.card.json").read_text()))
        self.assertIsNone(self.inspected(target / "build" / HELLO)["card"]["saves_directory"])

    def test_a_declaration_a_console_would_refuse_is_refused_by_check_and_no_card_is_made(self):
        # Each differs from the accepted declaration above in one thing the contract rules out (MUN OS's
        # docs/saves.md): the four keys go together; at most eight patterns; one known check for each;
        # a folder under the game's home; a bound from 1 KiB to 8 MiB.
        refused = {
            "a key missing": self.DECLARED.replace("max_bytes = 1048576\n", ""),
            "nine patterns": self.DECLARED.replace('["*.sav", "screen-*.zsc"]', json.dumps([f"s{n}-*.sav" for n in range(9)])),
            "one check for two": self.DECLARED.replace('["zlib-xml", "zlib"]', '["zlib"]'),
            "an unknown check": self.DECLARED.replace('"zlib-xml"', '"crc"'),
            "outside the home": self.DECLARED.replace(".hello/save", "../save"),
            "over the bound": self.DECLARED.replace("1048576", str(8 * 1024 * 1024 + 1)),
        }
        for case, text in refused.items():
            with self.subTest(case=case):
                self.assertNotEqual(text, self.DECLARED)
                target = self.declaring(text)
                checked = self.mdk("check", "--project", str(target))
                self.assertEqual(checked.returncode, 2, checked.stdout + checked.stderr)
                self.assertIn("E-SAVES", checked.stdout)
                packed = self.mdk("pack", "--project", str(target))
                self.assertEqual(packed.returncode, 1)
                self.assertNotIn("Traceback", packed.stdout + packed.stderr)
                self.assertFalse((target / "build" / HELLO).exists())
                shutil.rmtree(target)
        target = self.declaring(self.DECLARED)                                   # a control
        self.assertEqual(self.mdk("check", "--project", str(target)).returncode, 0)

    def test_the_menu_declared_is_the_menu_a_console_reads_with_every_label_whole(self):
        # Labels the card tool's `--menu ID:LABEL[:ICON]` could cut (MUN OS's tools/mun-card/README.md): a colon
        # of their own, a last word that names an icon, accents, a quote and a backslash; in the file's order.
        settings = ('\n[menu.extras]\nlabel = "Extras: más niveles"\n'
                    '\n[menu.photos]\nlabel = "Photo: gallery"\n'
                    '\n[menu.quotes]\nlabel = "Say \\"hi\\" \\\\ bye"\nicon = "settings"\n'
                    '\n[menu.gallery]\nlabel = "Gallery"\nicon = "gallery"\n')
        if not hasattr(osrepo.mun_card(MUN_OS).validate, "_menu"):
            # dev.5 has only Play. Refuse the new declaration and leave the last good build untouched.
            target = self.project_copy()
            made = self.mdk("pack", "--project", str(target))
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
            image = target / "build" / HELLO
            record = target / "build" / "hello-mun.card.json"
            previous = self.inspected(image)
            self.assertTrue(previous["valid"])
            before = record.read_bytes()
            with (target / "mun-project.toml").open("a", encoding="utf-8") as description:
                description.write(settings)
            checked = self.mdk("check", "--project", str(target))
            self.assertEqual(checked.returncode, 2, checked.stdout + checked.stderr)
            self.assertIn("E-MENU", checked.stdout + checked.stderr)
            refused = self.mdk("pack", "--project", str(target))
            self.assertEqual(refused.returncode, 1, refused.stdout + refused.stderr)
            self.assertIn("E-MENU", refused.stdout + refused.stderr)
            self.assertEqual(self.inspected(image)["sha256"], previous["sha256"])
            self.assertEqual(record.read_bytes(), before)
            return
        target = self.declaring(settings)
        wanted = [{"id": "extras", "label": "Extras: más niveles", "icon": None},
                  {"id": "photos", "label": "Photo: gallery", "icon": None},
                  {"id": "quotes", "label": 'Say "hi" \\ bye', "icon": "settings"},
                  {"id": "gallery", "label": "Gallery", "icon": "gallery"}]
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        seen = self.inspected(target / "build" / HELLO)
        self.assertTrue(seen["valid"])
        self.assertEqual(seen["card"]["menu"], wanted)
        self.assertEqual(json.loads((target / "build" / "hello-mun.card.json").read_text())["card"]["menu"], wanted)
        self.assertIn('menu: Play, Extras: más niveles, Photo: gallery, Say "hi" \\ bye (settings), Gallery (gallery)',
                      done.stdout)

    def test_the_front_display_declared_is_what_a_console_reads_and_is_part_of_the_edition(self):
        """Without the table nothing of the panel is in the package or its
        record. With it, where the MUN OS in use has the panel, a console
        reads the API the project declares; the declaration is in the
        manifest, so the game's edition is another one (MUN OS's
        docs/library.md: the manifest is part of what an edition names), and
        the same one each time. Where the MUN OS has no panel, no package is
        made."""
        api = json.loads((ROOT / "contracts" / "front-display.json").read_text(encoding="utf-8"))["api"]
        plain = self.project_copy()
        self.assertEqual(self.mdk("pack", "--project", str(plain)).returncode, 0)
        without = self.inspected(plain / "build" / HELLO)
        self.assertIsNone(without["card"].get("front_display"))
        self.assertNotIn("front_display", json.loads((plain / "build" / "hello-mun.card.json").read_text())["card"])
        record_before = (plain / "build" / "hello-mun.card.json").read_bytes()
        target = plain                              # the same project, with the table added
        with (target / "mun-project.toml").open("a", encoding="utf-8") as settings:
            settings.write(f'\n[front_display]\napi = "{api}"\n')
        done = self.mdk("pack", "--project", str(target))
        if not hasattr(osrepo.mun_card(MUN_OS).validate, "_front_display"):
            self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
            self.assertIn("E-FRONT-DISPLAY", done.stdout + done.stderr)
            # The earlier package and its record stay exactly as they were.
            self.assertEqual(self.inspected(target / "build" / HELLO)["sha256"], without["sha256"])
            return self.assertEqual((target / "build" / "hello-mun.card.json").read_bytes(), record_before)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        seen = self.inspected(target / "build" / HELLO)
        self.assertTrue(seen["valid"])
        self.assertEqual(seen["card"]["front_display"], api)
        self.assertEqual(json.loads((target / "build" / "hello-mun.card.json").read_text())["card"]["front_display"], api)
        self.assertIn(f"panel: front display {api} (experimental)", done.stdout)
        self.assertNotEqual(seen["edition"], without["edition"])
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        self.assertEqual(self.inspected(target / "build" / HELLO)["edition"], seen["edition"])

    def test_a_menu_a_console_would_refuse_makes_no_card(self):
        target = self.declaring('\n[menu.gallery]\nlabel = "Gallery"\nicon = "heart"\n')
        checked = self.mdk("check", "--project", str(target))
        self.assertEqual(checked.returncode, 2, checked.stdout + checked.stderr)
        self.assertIn("E-MENU", checked.stdout)
        packed = self.mdk("pack", "--project", str(target))
        self.assertEqual(packed.returncode, 1)
        self.assertNotIn("Traceback", packed.stdout + packed.stderr)
        self.assertFalse((target / "build" / HELLO).exists())

    def test_the_card_is_valid_holds_the_build_and_is_reproducible(self):
        target = self.project_copy()
        first = self.mdk("pack", "--project", str(target))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        record = json.loads((target / "build" / "hello-mun.card.json").read_text())
        image = target / "build" / HELLO
        self.assertEqual(record["image_sha256"], checks.sha256_file(image))
        self.assertEqual(record["entry_sha256"], checks.sha256_file(ENTRY))
        self.assertEqual(record["card"], {"id": "mun.hello", "title": "MUN Hello", "version": "0.1.0", "kind": "game",
                                          "arch": "aarch64", "profile": "linux-arm64-gl-v0",
                                          "entry": "content/hello-mun", "access": "mount", "naming": "mun"})
        # The record says which MUN OS made the card and whether it is the pinned one.
        self.assertEqual(record["tools"]["mun_os"]["pin"], osrepo.identity(MUN_OS)["pin"])
        self.assertEqual(record["tools"]["mun_os"]["commit"], osrepo.identity(MUN_OS)["commit"])

        # What the card tool itself reads back from the image, file by file.
        tool = osrepo.card_tool(MUN_OS)
        listed = subprocess.run(  # nosec B603: this Python and the pinned checkout's card tool, no shell, on an image the test made
            tool + ["hash", str(image), "--files"], capture_output=True, text=True)
        self.assertEqual(listed.returncode, 0, listed.stderr)
        files = {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in listed.stdout.splitlines()}
        self.assertEqual(files["content/hello-mun"], record["entry_sha256"])
        self.assertEqual(files["content/hello.cfg"], checks.sha256_file(SAMPLE / "build" / "content" / "hello.cfg"))
        self.assertIn("content/sounds/blip.wav", files)
        self.assertIn("mun.toml", files)

        again = self.mdk("pack", "--project", str(target))
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual(checks.sha256_file(image), record["image_sha256"])

    def test_a_title_that_starts_with_a_dash_is_a_title(self):
        # The card tool has an option of that name: the title goes to it as a value.
        target = self.project_copy()
        description = target / "mun-project.toml"
        description.write_text(description.read_text().replace('title = "MUN Hello"', 'title = "--version"'))
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(json.loads((target / "build" / "hello-mun.card.json").read_text())["card"]["title"], "--version")

    def test_a_build_that_fails_the_checks_is_not_packed(self):
        target = self.project_copy()
        (target / "build" / "hello-mun").write_bytes(b"#!/bin/sh\n")
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 1)
        self.assertIn("E-NOT-ELF", done.stdout)
        self.assertIn("E-CHECK", done.stderr)
        self.assertFalse((target / "build" / HELLO).exists())

    def files_on(self, tool, image: Path):
        listed = subprocess.run(  # nosec B603: this Python and a MUN OS card tool, no shell, on an image the test made
            tool + ["hash", str(image), "--files"], capture_output=True, text=True)
        self.assertEqual(listed.returncode, 0, listed.stderr)
        return {line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in listed.stdout.splitlines()}

    def test_an_image_of_another_thing_than_the_game_is_refused_and_the_last_one_stays(self):
        """A card tool that makes something else than it was asked: a copy
        of MUN OS's, whose launcher makes its plain test card whatever game
        it is given. That is a valid image, which a console describes and
        never runs. Valid is not enough: the pack is refused and the last
        image and its record stay as they were. The test ends by asking that
        tool directly, so that the fault is known to be there."""
        target = self.project_copy()
        first = self.mdk("pack", "--project", str(target))
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        image, record = target / "build" / HELLO, target / "build" / "hello-mun.card.json"
        before = (checks.sha256_file(image), record.read_bytes(), sorted(path.name for path in image.parent.iterdir()))

        # The copy holds the card tool and the files the lock reads, without Git metadata: mdk says it
        # cannot verify it against the pin, which strict mode allows.
        changed = self.scratch / "mun-os"
        shutil.copytree(MUN_OS / "tools" / "mun-card", changed / "tools" / "mun-card",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for name in osrepo.lock()["files_sha256"]:
            (changed / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(MUN_OS / name, changed / name)
        (changed / "tools" / "mun-card" / "mun-card").write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "from pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parent))\n"
            "from mun_card.cli import main\n"
            "asked = sys.argv[1:]\n"
            "if asked[:1] == ['create']:          # the fault: the test card, whatever was asked for\n"
            "    asked = ['create', asked[1], '--variant', 'valid', '--force']\n"
            "raise SystemExit(main(asked))\n", encoding="utf-8")

        done = self.mdk("pack", "--project", str(target), "--mun-os", str(changed))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("E-CARD-INVALID", done.stderr)
        self.assertIn("kind is 'test', not 'game'", done.stderr)
        self.assertIn("runnable is False, not True", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual((checks.sha256_file(image), record.read_bytes(), sorted(p.name for p in image.parent.iterdir())),
                         before)

        # What that tool makes, asked directly: an image its own inspection calls valid, of a test card.
        made = self.scratch / "made.img"
        created = subprocess.run(  # nosec B603: this Python and the changed copy's card tool, no shell, into the scratch folder
            osrepo.card_tool(changed) + ["create", str(made), "--variant", "game-gl", "--game", str(ENTRY), "--force"],
            capture_output=True, text=True)
        self.assertEqual(created.returncode, 0, created.stdout + created.stderr)
        done = subprocess.run(  # nosec B603: this Python and the changed copy's card tool, no shell, on the image it made
            osrepo.card_tool(changed) + ["inspect", str(made), "--json"], capture_output=True, text=True)
        seen = json.loads(done.stdout)
        self.assertEqual((seen["valid"], seen["card"]["kind"], seen["card"]["runnable"]), (True, "test", False))

    def test_the_read_back_names_each_way_the_image_differs_from_the_game(self):
        """The read-back against what a console reads of a real pack: that
        passes, and each field changed alone is refused and named."""
        target = self.project_copy()
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        image = target / "build" / HELLO
        card = self.inspected(image)["card"]
        files = self.files_on(osrepo.card_tool(MUN_OS), image)
        found = project.load(target, MUN_OS)
        digest = checks.sha256_file(ENTRY)
        pack._is_the_game_asked_for(found, card, files, digest, [])              # the control: no menu declared

        other_file = next(path for path, sha in files.items() if sha != digest)
        cases = {"kind": ({"kind": "test"}, files), "runnable": ({"runnable": False}, files),
                 "id": ({"id": "mun.other"}, files), "title": ({"title": "Another"}, files),
                 "version": ({"version": "0.1.1"}, files), "profile": ({"profile": "linux-arm64-v0"}, files),
                 "its entry": ({"entry": None}, files),
                 "its menu": ({"menu": [{"id": "gallery", "label": "Gallery", "icon": None}]}, files)}
        cases["its entry (another file)"] = ({"entry": other_file}, files)
        cases["its entry (other bytes)"] = ({}, {**files, card["entry"]: "0" * 64})
        for case, (fields, listed) in cases.items():
            with self.subTest(case=case), self.assertRaises(MdkError) as refused:
                pack._is_the_game_asked_for(found, {**card, **fields}, listed, digest, [])
            self.assertEqual(refused.exception.code, "E-CARD-INVALID")
            self.assertIn(case.split(" (")[0] + " ", refused.exception.message)
        # The other way: an option asked for that the card does not carry (a tool that dropped it).
        with self.assertRaises(MdkError) as refused:
            pack._is_the_game_asked_for(found, card, files, digest, [{"id": "gallery", "label": "Gallery", "icon": None}])
        self.assertIn("its menu ", refused.exception.message)
        # The front display, either way: one the card carries unasked, and one asked for that it lacks.
        for case, (fields, panel) in {"carried unasked": ({"front_display": "mun-display/1"}, None),
                                      "asked for and absent": ({"front_display": None}, "mun-display/1"),
                                      "another API": ({"front_display": "mun-display/0"}, "mun-display/1")}.items():
            with self.subTest(case=case), self.assertRaises(MdkError) as refused:
                pack._is_the_game_asked_for(found, {**card, **fields}, files, digest, [], panel=panel)
            self.assertEqual(refused.exception.code, "E-CARD-INVALID")
            self.assertIn("its front display ", refused.exception.message)
        pack._is_the_game_asked_for(found, {**card, "front_display": "mun-display/1"}, files, digest, [],
                                    panel="mun-display/1")

    def test_the_pack_is_the_file_the_mun_os_in_use_reads_and_its_record_names_it(self):
        """With a MUN OS whose card tool writes game packages, `NAME.mun`;
        with one that does not, the disk image `NAME.img`, as before. Only
        that one file and its record: never both."""
        target = self.project_copy()
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        made = target / "build" / HELLO
        record = json.loads((target / "build" / "hello-mun.card.json").read_text())
        self.assertEqual((record["image"], record["image_sha256"]), (HELLO, checks.sha256_file(made)))
        other = "hello-mun.img" if HELLO.endswith(".mun") else "hello-mun.mun"
        self.assertFalse((target / "build" / other).exists())
        said = ("package  " if HELLO.endswith(".mun") else "card     ") + str(made.resolve())   # as mdk prints it, resolved
        self.assertIn(said, done.stdout)

    def test_the_same_inputs_give_the_same_bytes_and_an_earlier_package_name_reads_as_it(self):
        """Packed twice from the same build: the same bytes, and the same
        edition where the MUN OS in use tells one. A game package copied
        under the earlier suffix, `.mundisk`, which the console still reads,
        is the same game to MUN OS's own inspection; a MUN OS that writes no
        packages has no such name to read."""
        target = self.project_copy()
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        made = target / "build" / HELLO
        first = (checks.sha256_file(made), self.inspected(made).get("edition"))
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        self.assertEqual((checks.sha256_file(made), self.inspected(made).get("edition")), first)
        if not HELLO.endswith(".mun"):
            return
        earlier = self.scratch / "hello-mun.mundisk"
        shutil.copyfile(made, earlier)
        seen = self.inspected(earlier)
        self.assertTrue(seen["valid"])
        self.assertEqual((seen["sha256"], seen["edition"]), first)

    def test_a_package_name_the_console_does_not_read_is_refused_before_anything_is_written(self):
        """MUN OS's rule for a package's name (`package-name`), not mdk's.
        Each name here is one mdk's project rule allows (letters, digits,
        '-', '_') and the package rule refuses. Where the MUN OS in use writes
        packages, the pack is refused with a name that would do, and the
        last package and record stay; where it does not, there is no such
        rule, and the disk image is made under the project's name as
        before."""
        target = self.project_copy()
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        description = target / "mun-project.toml"
        original = description.read_text(encoding="utf-8")
        for name in ("-hello", "h" * 121, "héllo"):
            with self.subTest(name=name):
                before = self.files_in(target / "build")
                description.write_text(original.replace('name = "hello-mun"', f'name = "{name}"'), encoding="utf-8")
                done = self.mdk("pack", "--project", str(target))
                self.assertNotIn("Traceback", done.stderr)
                if not HELLO.endswith(".mun"):
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                    self.assertTrue((target / "build" / f"{name}.img").is_file())
                    continue
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("E-PACKAGE-NAME", done.stdout)                     # in the check's report
                self.assertIn("for instance", done.stdout)
                self.assertIn("E-CHECK", done.stderr)
                self.assertEqual(self.files_in(target / "build"), before)
                checked = self.mdk("check", "--project", str(target))            # and before any pack
                self.assertEqual(checked.returncode, 2, checked.stdout + checked.stderr)
                self.assertIn("E-PACKAGE-NAME", checked.stdout)

    def test_a_pack_with_another_revision_removes_the_earlier_file_of_the_other_kind(self):
        """A project packed with one MUN OS revision and then with another
        (`.img` with v0.1.0-dev.5, `.mun` with one that writes packages, or
        back) keeps one image and its record. The earlier file goes only
        when it is what the earlier record names, with the bytes that record
        gives: a file of the other kind with other bytes, or not named by
        the record, is left as it is."""
        other = "hello-mun.img" if HELLO.endswith(".mun") else "hello-mun.mun"
        for case in ("named, as written", "named, changed since", "not named"):
            with self.subTest(case=case):
                shutil.rmtree(self.scratch / "hello", ignore_errors=True)     # one project per case
                target = self.project_copy()
                self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
                build = target / "build"
                record = build / "hello-mun.card.json"
                earlier = json.loads(record.read_text(encoding="utf-8"))
                (build / HELLO).replace(build / other)          # as the other revision would have left it
                if case != "not named":
                    earlier["image"] = other
                if case == "named, changed since":
                    with open(build / other, "ab") as changed:
                        changed.write(b"\0")
                record.write_text(json.dumps(earlier), encoding="utf-8")
                before = checks.sha256_file(build / other)
                done = self.mdk("pack", "--project", str(target))
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                again = json.loads(record.read_text(encoding="utf-8"))
                self.assertEqual((again["image"], again["image_sha256"]), (HELLO, checks.sha256_file(build / HELLO)))
                if case == "named, as written":
                    self.assertFalse((build / other).exists(), "the earlier file of the other kind stayed")
                    self.assertIn(f"removed  {(build / other).resolve()}", done.stdout)
                else:
                    self.assertEqual(checks.sha256_file(build / other), before)

    def earlier_of_the_other_kind(self):
        """A project packed once, its image renamed to the other kind and its
        record naming that file, as a pack with the other MUN OS revision
        leaves them: the sample's `.img` and `.mun` hold the same bytes."""
        shutil.rmtree(self.scratch / "hello", ignore_errors=True)     # one project per case
        target = self.project_copy()
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        build = target / "build"
        record = build / "hello-mun.card.json"
        earlier = json.loads(record.read_text(encoding="utf-8"))
        other = build / ("hello-mun.img" if HELLO.endswith(".mun") else "hello-mun.mun")
        (build / HELLO).replace(other)
        earlier["image"] = other.name
        record.write_text(json.dumps(earlier), encoding="utf-8")
        return target, other

    def packed_in_process(self, target: Path, during=None):
        """`mdk pack` in this process, with `during` run once the new image
        is made and read back, before anything is put in place: a change the
        first look at the earlier file cannot have seen."""
        create = pack._create

        def created(*arguments, **options):
            made = create(*arguments, **options)
            if during is not None:
                during()
            return made

        out, err = io.StringIO(), io.StringIO()
        with patch.object(pack, "_create", created), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(["pack", "--project", str(target)])
        return status, out.getvalue(), err.getvalue()

    def assert_the_new_pair(self, target: Path):
        """The new image and its record are in place and name each other, and no folder of a pack is left."""
        build = target / "build"
        record = json.loads((build / "hello-mun.card.json").read_text(encoding="utf-8"))
        self.assertEqual((record["image"], record["image_sha256"]), (HELLO, checks.sha256_file(build / HELLO)))
        self.assertEqual(list(build.glob(".mdk-pack-*")), [])

    def test_a_change_to_the_earlier_file_while_packing_keeps_it(self):
        """The earlier file of the other kind is removed only if, when it is
        removed, it is still the file the earlier record named, with its
        bytes. Written to, replaced (also by the same bytes) or made a link
        after the pack first looked at it, it stays under its name as it is
        then, and the pack stands. The unchanged file is the control."""
        notes = self.scratch / "notes.txt"
        notes.write_bytes(b"the user's own notes")

        def written(other):
            with open(other, "ab") as file:
                file.write(b"a session's writes")

        def replaced(other, data=b"another file"):
            incoming = other.with_name("incoming")
            incoming.write_bytes(data)
            incoming.replace(other)

        def linked(other):
            other.unlink()
            other.symlink_to(notes)

        cases = {"unchanged": None, "written to": written, "replaced": replaced,
                 "replaced by the same bytes": lambda other: replaced(other, other.read_bytes()), "made a link": linked}
        for case, change in cases.items():
            with self.subTest(case=case):
                self.change_while_packing(change, notes)

    def change_while_packing(self, change, notes: Path):
        target, other = self.earlier_of_the_other_kind()
        changed = {}

        def during():
            if change is not None:
                change(other)
                changed["bytes"] = None if other.is_symlink() else other.read_bytes()

        status, out, err = self.packed_in_process(target, during)
        self.assertEqual(status, 0, out + err)
        self.assert_the_new_pair(target)
        self.assertNotIn("W-CARD-CLEANUP", err)
        self.assertEqual(list(other.parent.glob(".mdk-previous-*")), [])
        if change is None:
            self.assertFalse(os.path.lexists(other), "the unchanged earlier file stayed")
            self.assertIn(f"removed  {other.parent.resolve() / other.name}", out)
            return
        self.assertNotIn("removed  ", out)
        if changed["bytes"] is None:
            self.assertEqual((other.is_symlink(), os.readlink(other)), (True, str(notes)))
            self.assertEqual(notes.read_bytes(), b"the user's own notes")
        else:
            self.assertEqual(other.read_bytes(), changed["bytes"])

    def test_a_changed_earlier_file_whose_name_is_taken_meanwhile_is_kept_beside_it(self):
        """A changed earlier file is put back under its name only while the
        name is free, and never over what took it. When it cannot be put
        back (the name taken again, or a file system without hard links),
        both stay: the newcomer under the name, the earlier file in its own
        folder in build/, which outlives the pack, and the warning says
        where."""
        refusals = {"the name taken again": None, "no hard links": OSError(errno.EPERM, "Operation not permitted"),
                    "no hard links of that kind": NotImplementedError("link: follow_symlinks unavailable")}
        for case, refusal in refusals.items():
            with self.subTest(case=case):
                self.changed_and_not_put_back(refusal)

    def changed_and_not_put_back(self, refusal):
        """The earlier file is written to just as it is moved aside to be
        removed, so that the look there finds it changed. `refusal` is what
        linking it back under its name then raises; with none, the name has
        been taken again by then."""
        target, other = self.earlier_of_the_other_kind()
        expected = other.read_bytes() + b"a session's writes"
        rename = Path.rename

        def renamed(path, to):
            aside = Path(path).name == other.name and ".mdk-previous-" in str(to)
            if aside:
                with open(path, "ab") as file:
                    file.write(b"a session's writes")
            moved = rename(path, to)
            if aside and refusal is None:
                other.write_bytes(b"a newcomer")
            return moved

        link = patch.object(pack.os, "link", side_effect=refusal) if refusal is not None else contextlib.nullcontext()
        with patch.object(Path, "rename", renamed), link:
            status, out, err = self.packed_in_process(target)
        self.assertEqual(status, 0, out + err)
        self.assert_the_new_pair(target)
        kept = list(other.parent.glob(f".mdk-previous-*/{other.name}"))
        self.assertEqual(len(kept), 1, err)
        self.assertEqual(kept[0].read_bytes(), expected)
        self.assertIn("W-CARD-CLEANUP", err)
        self.assertIn(str(kept[0].parent.resolve() / other.name), err)
        if refusal is None:
            self.assertEqual(other.read_bytes(), b"a newcomer")
        else:
            self.assertFalse(os.path.lexists(other))

    def test_an_earlier_record_that_cannot_be_read_with_certainty_removes_nothing(self):
        """The earlier record is what names the file to remove: nested deeper
        than Python reads, not JSON, or a pipe (never waited on), it names
        nothing, the earlier file stays, and the pack stands with nothing of
        its own left over."""
        for case in ("nested 4096 deep", "not JSON", "a pipe"):
            with self.subTest(case=case):
                target, other = self.earlier_of_the_other_kind()
                before = checks.sha256_file(other)
                record = target / "build" / "hello-mun.card.json"
                if case == "a pipe":
                    record.unlink()
                    os.mkfifo(record)
                else:
                    record.write_text("[" * 4096 + "0" + "]" * 4096 if case == "nested 4096 deep" else "{",
                                      encoding="utf-8")
                done = self.mdk("pack", "--project", str(target), timeout=300)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assert_the_new_pair(target)
                self.assertEqual(checks.sha256_file(other), before)
                self.assertNotIn("removed  ", done.stdout)

    def files_in(self, folder: Path):
        """Every entry of a build folder by name: a file by its SHA-256, anything else as such."""
        return {path.name: checks.sha256_file(path) if path.is_file() else "not a file" for path in folder.iterdir()}

    def test_an_inspection_that_cannot_be_relied_on_puts_nothing_in_place(self):
        """The record is written from what MUN OS's card tool reads back
        (`inspect --json`). Here the real tool makes and reads a real image,
        and one part of its answer is changed on the way to mdk: each time
        the pack is refused and the earlier package and record stay, byte
        for byte, with nothing else left in build/. Unchanged, the same
        route packs (the control, first and last)."""
        target = self.project_copy()
        found = project.load(target, MUN_OS)
        image, record = target / "build" / HELLO, target / "build" / "hello-mun.card.json"
        real_run = subprocess.run

        def answering(change):
            def run(command, *args, **kwargs):
                done = real_run(command, *args, **kwargs)
                if "inspect" in command and "--json" in command:
                    seen = json.loads(done.stdout)
                    # The fault is planted on a sound answer, or it shows nothing.
                    self.assertEqual((done.returncode, seen["valid"], seen["unchanged"]), (0, True, True))
                    done.stdout = json.dumps(change(done, seen))
                    asked.append(command)
                return done
            return run

        def packed(change):
            asked.clear()
            with patch.object(subprocess, "run", answering(change)), contextlib.redirect_stdout(io.StringIO()):
                made = pack.pack(found, MUN_OS)
            self.assertEqual(len(asked), 1)
            return made

        def status(done, seen):
            done.returncode = 1
            return seen

        def given(**fields):
            return lambda done, seen: {**seen, **fields}

        def without(key):
            return lambda done, seen: {name: value for name, value in seen.items() if name != key}

        asked = []
        first = packed(lambda done, seen: seen)
        editions = "edition" in self.inspected(image)                            # by this MUN OS's own answer
        self.assertEqual(first["image_sha256"], checks.sha256_file(image))       # the bytes' own, read here
        self.assertEqual(first["image_bytes"], image.stat().st_size)
        cases = {
            "the inspection failed": (status, "E-CARD-TOOL", "status 1"),
            "not an object": (lambda done, seen: [seen], "E-CARD-TOOL", "could not be read"),
            "valid, as a word": (given(valid="yes"), "E-CARD-TOOL", "valid is 'yes'"),
            "no card": (given(card="mun.hello"), "E-CARD-TOOL", "describes no card"),
            "no sha256": (without("sha256"), "E-CARD-TOOL", "no SHA-256"),
            "a short sha256": (given(sha256="abc"), "E-CARD-TOOL", "no SHA-256"),
            "the sha256 of other bytes": (given(sha256="0" * 64), "E-CARD-INVALID",
                                          "the file holds"),
            "a short edition": (given(edition="abc"), "E-CARD-TOOL", "edition"),
            "an edition that is no digest": (given(edition="Z" * 64), "E-CARD-TOOL", "edition"),
            "an edition that is no text": (given(edition=7), "E-CARD-TOOL", "edition"),
            "the Shape account, as a word": (given(shape="ready"), "E-CARD-TOOL", "Shape"),
        }
        if editions:
            cases["no edition"] = (without("edition"), "E-CARD-TOOL", "no edition")
        (target / "build" / "content" / "more.txt").write_text("the game changed since the last pack")
        before = self.files_in(target / "build")
        for case, (change, code, said) in cases.items():
            with self.subTest(case=case):
                with self.assertRaises(MdkError) as refused:
                    packed(change)
                self.assertEqual(refused.exception.code, code)
                self.assertIn(said, refused.exception.message)
                self.assertEqual(self.files_in(target / "build"), before)
        again = packed(lambda done, seen: seen)                                  # the control: the same route packs
        self.assertNotEqual(again["image_sha256"], first["image_sha256"])
        self.assertEqual(again["image_sha256"], checks.sha256_file(image))
        self.assertEqual(json.loads(record.read_text(encoding="utf-8")), again)
        self.assertEqual("edition" in again, editions)

    def test_a_size_that_is_no_whole_number_of_mib_is_refused_when_the_project_is_read(self):
        """card.size_mib is a whole number of MiB, no less than the smallest
        image MUN OS's card tool makes (read from it here too). Anything
        else is refused by `mdk check`, before a build is looked at or an
        image made, and the earlier package and record stay; a real number
        is still the size the image gets."""
        least = osrepo.mun_card(MUN_OS).image.MIN_SIZE_MIB
        target = self.project_copy()
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        description = target / "mun-project.toml"
        original = description.read_text(encoding="utf-8")
        before = self.files_in(target / "build")
        for written in ("true", "false", '"96"', '""', str(least - 1), "0", "-64", '["64"]'):
            with self.subTest(size=written):
                description.write_text(self.sized(original, written), encoding="utf-8")
                for command in ("check", "pack"):
                    done = self.mdk(command, "--project", str(target))
                    self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                    self.assertIn("E-PROJECT", done.stderr)
                    self.assertIn("card.size_mib", done.stderr)
                    self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(self.files_in(target / "build"), before)
        for size in (least, 96):
            with self.subTest(size=size):
                description.write_text(self.sized(original, str(size)), encoding="utf-8")
                done = self.mdk("pack", "--project", str(target))
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual((target / "build" / HELLO).stat().st_size, size * 1024 * 1024)

    def test_content_past_what_a_console_reads_is_refused_by_check(self):
        """MUN OS bounds how deep a game's content goes; the figure is read
        from it. One folder inside the bound passes; one past it is refused
        by `mdk check` with MUN OS's own code, and `mdk pack` leaves the
        earlier package and record as they were. A MUN OS that states no
        such bound says nothing, and its card tool has the only word."""
        target = self.project_copy()
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        osrepo.mun_card(MUN_OS)
        try:
            import mun_card.edition as edition
            deepest = getattr(edition, "MAX_DEPTH", None)
        except ImportError:
            deepest = None
        if deepest is None:
            self.assertIsNone(osrepo.content_bounds(MUN_OS))
            return                                                               # with it, only the absence is shown
        content = target / "build" / "content"
        content.joinpath(*["d"] * deepest).mkdir(parents=True)                   # the root is level 0
        inside = self.mdk("check", "--project", str(target))
        self.assertEqual(inside.returncode, 0, inside.stdout + inside.stderr)
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        before = self.files_in(target / "build")
        content.joinpath(*["d"] * (deepest + 1)).mkdir()
        past = self.mdk("check", "--project", str(target))
        self.assertEqual(past.returncode, 2, past.stdout + past.stderr)
        self.assertIn("E-CONTENT-BOUNDS", past.stdout)
        self.assertIn("[edition_too_large]", past.stdout)
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("E-CONTENT-BOUNDS", done.stdout)
        self.assertEqual(self.files_in(target / "build"), before)

    def test_a_title_in_any_script_is_the_title_a_console_reads(self):
        """A title is the game's own, in its language: the package's file
        name has a rule, the title only MUN OS's (length, no control
        characters). Each is read back from the package as written."""
        target = self.project_copy()
        description = target / "mun-project.toml"
        original = description.read_text(encoding="utf-8")
        self.assertEqual(original.count('title = "MUN Hello"'), 1)
        for title in ("Música del año", "月の庭", "Ночь на Луне", "Ünïcödé — «ñ»"):
            with self.subTest(title=title):
                description.write_text(original.replace('title = "MUN Hello"', f'title = "{title}"'), encoding="utf-8")
                done = self.mdk("pack", "--project", str(target))
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(self.inspected(target / "build" / HELLO)["card"]["title"], title)
                recorded = json.loads((target / "build" / "hello-mun.card.json").read_text(encoding="utf-8"))
                self.assertEqual(recorded["card"]["title"], title)

    def test_the_answer_names_the_record_this_pack_wrote(self):
        """The record's digest in the answer is of the bytes this pack wrote.
        A record changed between its publication and the answer (here by a
        trailing line break, planted at that very point) must not be the
        one the answer vouches for: the digest stays that of what was
        published, so a tool comparing it with the file refuses the edit."""
        target = self.project_copy()
        path = target / "build" / "hello-mun.card.json"
        original = pack.made
        published = []

        def edit_then_answer(found, record):
            published.append(path.read_bytes())
            path.write_bytes(published[0] + b"\n")
            return original(found, record)

        out = io.StringIO()
        with patch.object(pack, "made", side_effect=edit_then_answer), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            status = cli.main(["pack", "--project", str(target), "--json"])
        self.assertEqual(status, 0)
        digest = json.loads(out.getvalue())["record_sha256"]
        self.assertEqual(digest, hashlib.sha256(published[0]).hexdigest())
        self.assertNotEqual(digest, checks.sha256_file(path))

    def test_how_a_pack_ended_is_answered_for_a_tool_on_standard_output_alone(self):
        """`mdk pack --json`: a tool that goes on from a pack reads one JSON
        object on standard output, never sentences. A pack that was made
        names the package and its record with the SHA-256 of each file as
        it is on disk, read here; one that fails says so, with mdk's code,
        and leaves the last pair. The command is given no path to write to,
        so nothing of the project is written but build/'s pair: the
        description, the build and the content are as they were. Without
        the option, standard output is for a person (the control)."""
        target = self.project_copy()
        image, record = target / "build" / HELLO, target / "build" / "hello-mun.card.json"
        plain = self.mdk("pack", "--project", str(target))
        self.assertEqual(plain.returncode, 0)
        with self.assertRaises(ValueError):
            json.loads(plain.stdout)
        inputs = [target / "mun-project.toml", target / "build" / "hello-mun", target / "build" / "content" / "hello.cfg"]
        (target / "build" / "content" / "more.txt").write_text("the game changed since the last pack")
        given = [checks.sha256_file(path) for path in inputs]
        earlier = checks.sha256_file(image)

        done = self.mdk("pack", "--project", str(target), "--json")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        said = json.loads(done.stdout)                                           # the whole of it: one object
        recorded = json.loads(record.read_text(encoding="utf-8"))
        wanted = {"format": "mdk-pack-result/1", "outcome": "made", "directory": str(image.parent.resolve()),
                  "package": HELLO, "package_sha256": checks.sha256_file(image), "package_bytes": image.stat().st_size,
                  "record": record.name, "record_sha256": checks.sha256_file(record),
                  "card": {"id": "mun.hello", "title": "MUN Hello", "version": "0.1.0"}}
        if "edition" in self.inspected(image):
            wanted["edition"] = self.inspected(image)["edition"]
        self.assertEqual(said, wanted)
        self.assertNotEqual(said["package_sha256"], earlier)                     # this run's, not the last one's
        self.assertEqual((recorded["image"], recorded["image_sha256"]), (said["package"], said["package_sha256"]))
        self.assertIn(f"sha256 {said['package_sha256']}", done.stderr)           # what a person reads, elsewhere
        self.assertEqual([checks.sha256_file(path) for path in inputs], given)
        self.assertEqual(sorted(path.name for path in (target / "build").iterdir()),
                         sorted(["content", "hello-mun", HELLO, record.name]))

        pair = (checks.sha256_file(image), checks.sha256_file(record))
        failures = {"E-CHECK": lambda: (target / "build" / "hello-mun").unlink(),          # no build to pack
                    "E-PROJECT": lambda: (target / "mun-project.toml").write_text("[project", encoding="utf-8")}
        for code, break_it in failures.items():
            with self.subTest(code=code):
                break_it()
                done = self.mdk("pack", "--project", str(target), "--json")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(code, done.stderr)
                said = json.loads(done.stdout)
                self.assertEqual((said["format"], said["outcome"], said["error"]["code"]),
                                 ("mdk-pack-result/1", "failed", code))
                self.assertNotIn("package", said)
                self.assertEqual((checks.sha256_file(image), checks.sha256_file(record)), pair)

    def test_an_answer_nobody_reads_ends_in_an_error_and_the_package_stays(self):
        """The answer is given once the package and its record are in
        place. Here nothing reads standard output (a pipe whose other end
        is closed): the command says so (E-PACK-RESULT) and ends with
        status 1, with no trace of a crash, and build/ holds the new
        package with the record that describes it. A tool that had been
        reading would have no answer, and so no package from this run."""
        target = self.project_copy()
        image, record = target / "build" / HELLO, target / "build" / "hello-mun.card.json"
        self.assertEqual(self.mdk("pack", "--project", str(target)).returncode, 0)
        earlier = checks.sha256_file(image)
        (target / "build" / "content" / "more.txt").write_text("the game changed since the last pack")
        reading, writing = os.pipe()
        os.close(reading)
        try:
            done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell
                [sys.executable, str(ROOT / "mdk"), "pack", "--project", str(target), "--json"], stdout=writing,
                stderr=subprocess.PIPE, text=True)
        finally:
            os.close(writing)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("E-PACK-RESULT", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertNotIn("Exception ignored", done.stderr)
        recorded = json.loads(record.read_text(encoding="utf-8"))
        self.assertNotEqual(checks.sha256_file(image), earlier)
        self.assertEqual((recorded["image"], recorded["image_sha256"]), (HELLO, checks.sha256_file(image)))

    def free_on(self, image: Path):
        """(bytes an ordinary writer may still use, free inodes) of an image, read here from its superblock
        with e2fsprogs' own dumpe2fs: free blocks less the reserved ones, times the block size."""
        tools = osrepo.mun_card(MUN_OS).image
        done = subprocess.run(  # nosec B603: e2fsprogs' dumpe2fs, no shell, on an image the test made
            [tools.find_tool("dumpe2fs"), "-h", str(image)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        said = {name.strip(): value.strip() for name, _, value in
                (line.partition(":") for line in done.stdout.splitlines())}
        blocks = int(said["Free blocks"]) - int(said["Reserved block count"])
        return blocks * int(said["Block size"]), int(said["Free inodes"])

    def test_a_project_that_names_no_size_gets_the_card_tool_s_with_room_for_its_saves(self):
        """No sample names a size, so no project `mdk new` makes does: MUN
        OS's card tool chooses. One that fits the image to the game keeps
        room for its saves, by its own figures (`saves_room`,
        `saves_inodes`), which are read from it here and compared with what
        the image's superblock says is free; an earlier one makes its one
        default size. A game that keeps its own save files, up to the
        largest a console allows, gets the room those need."""
        for sample in ("hello-mun", "hello-mun-godot3", "hello-mun-godot"):
            self.assertNotIn("size_mib", (ROOT / "samples" / sample / "mun-project.toml").read_text(encoding="utf-8"))
        tools = osrepo.mun_card(MUN_OS)
        default = getattr(tools.image, "DEFAULT_SIZE_MIB", None)                 # only a tool that does not fit has one
        largest = tools.validate.DIRECTORY_SAVES_MAX_BYTES
        cases = {"saves through the session": ("", None, False),
                 "its own save files": ('\n[saves]\ndirectory = ".hello/save"\nunits = ["*.sav"]\nchecks = ["any"]\n'
                                        f"max_bytes = {largest}\n", largest, True)}
        for case, (declared, max_bytes, in_files) in cases.items():
            with self.subTest(case=case):
                target = self.declaring(declared)
                done = self.mdk("pack", "--project", str(target))
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                image = target / "build" / HELLO
                size = image.stat().st_size
                free = self.free_on(image) if default is None else None
                shutil.rmtree(target)                                            # the next case's project goes there
                if free is None:
                    self.assertEqual(size, default * 1024 * 1024)
                    continue
                self.assertGreaterEqual(free[0], tools.image.saves_room(max_bytes))
                self.assertGreaterEqual(free[1], tools.image.saves_inodes(in_files))

    def test_the_card_tool_s_refusal_is_passed_on(self):
        target = self.project_copy()
        description = target / "mun-project.toml"
        description.write_text(self.sized(description.read_text(encoding="utf-8"), "64"), encoding="utf-8")
        (target / "build" / "content" / "big.bin").write_bytes(b"\xa5" * (70 * 1024 * 1024))   # more than the card holds
        done = self.mdk("pack", "--project", str(target))
        self.assertEqual(done.returncode, 1)
        self.assertIn("W-CARD-SIZE", done.stdout)
        self.assertIn("E-CARD-TOOL", done.stderr)


class EarlierFileOfTheOtherKind(Scratch):
    """The look at the earlier pack's file of the other kind and its
    removal, on small files: no sample, no MUN OS tool."""

    def found(self, data=b"an earlier image"):
        earlier, target, record = (self.scratch / name for name in ("play.img", "play.mun", "play.card.json"))
        earlier.write_bytes(data)
        record.write_text(json.dumps({"image": earlier.name, "image_sha256": hashlib.sha256(data).hexdigest()}),
                          encoding="utf-8")
        return earlier, target, record

    def test_only_a_record_read_with_certainty_names_a_file_to_remove(self):
        earlier, target, record = self.found()
        self.assertEqual(pack._superseded(record, target).path, earlier)              # the control
        good = record.read_text(encoding="utf-8")
        readings = {
            "nested 4096 deep": lambda: record.write_text("[" * 4096 + "0" + "]" * 4096, encoding="utf-8"),
            "not JSON": lambda: record.write_text("{", encoding="utf-8"),
            "too long": lambda: record.write_text(good[:-1] + " " * (2 * 1024 * 1024) + "}", encoding="utf-8"),
            "another file named": lambda: record.write_text(good.replace("play.img", "other.img"), encoding="utf-8"),
            "other bytes": lambda: earlier.write_bytes(b"changed"),
            "the record a link": lambda: (record.rename(self.scratch / "real.json"), record.symlink_to("real.json")),
            "the file a link": lambda: (earlier.rename(self.scratch / "real.img"), earlier.symlink_to("real.img")),
        }
        for case, make in readings.items():
            with self.subTest(case=case):
                for path in self.scratch.iterdir():
                    path.unlink()
                earlier, target, record = self.found()
                make()
                self.assertIsNone(pack._superseded(record, target))

    def test_a_pipe_for_a_record_is_never_waited_on(self):
        earlier, target, record = self.found()
        record.unlink()
        os.mkfifo(record)
        answer = []
        looking = threading.Thread(target=lambda: answer.append(pack._superseded(record, target)), daemon=True)
        looking.start()
        looking.join(20)
        self.assertFalse(looking.is_alive(), "reading a pipe as the record waited for a writer")
        self.assertEqual(answer, [None])

    def test_a_change_at_the_last_moment_keeps_the_file(self):
        """The file changed just as it is moved aside to be removed: written
        to, replaced (also by the same bytes) or made a link, it is back
        under its name as it is then. The unchanged file is removed."""
        for case in ("unchanged", "written to", "replaced", "replaced by the same bytes", "made a link"):
            with self.subTest(case=case):
                for path in self.scratch.iterdir():
                    shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
                self.changed_as_it_is_moved(case)

    def changed_as_it_is_moved(self, case: str):
        earlier, target, record = self.found()
        found = pack._superseded(record, target)
        rename = Path.rename

        def renamed(path, to):
            if Path(path) == earlier:
                if case == "written to":
                    with open(earlier, "ab") as file:
                        file.write(b" and more")
                elif case.startswith("replaced"):
                    incoming = self.scratch / "incoming"
                    incoming.write_bytes(b"an earlier image" if case.endswith("same bytes") else b"another")
                    incoming.replace(earlier)
                elif case == "made a link":
                    earlier.unlink()
                    earlier.symlink_to("missing")
            return rename(path, to)

        out, err = io.StringIO(), io.StringIO()
        with patch.object(Path, "rename", renamed), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            pack._drop_superseded(found)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(list(self.scratch.glob(".mdk-previous-*")), [])
        if case == "unchanged":
            self.assertFalse(os.path.lexists(earlier))
            self.assertIn("removed  ", out.getvalue())
        elif case == "made a link":
            self.assertEqual(os.readlink(earlier), "missing")
        else:
            expected = {"written to": b"an earlier image and more", "replaced": b"another",
                        "replaced by the same bytes": b"an earlier image"}[case]
            self.assertEqual(earlier.read_bytes(), expected)

    def test_mdk_pack_imports_on_its_own(self):
        done = subprocess.run(  # nosec B603: this Python, no shell, a fixed import
            [sys.executable, "-c", "import mdk.pack"], capture_output=True, text=True,
            env=dict(os.environ, PYTHONPATH=str(ROOT / "tools" / "mdk")))
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
