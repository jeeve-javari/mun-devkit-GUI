# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The console's language in a session: which languages a MUN OS tells its
games (its launcher's table, read by osrepo.game_languages), what
`mdk sim --language` tells a game with them, and that a run tells none a
console would not.

MUN OS tells a game its console's language from a revision after the one
this devkit is pinned to (its launcher's `GAME_LANGUAGES`; docs/runtime.md
there): MUN_LANGUAGE=CODE, LANG the code's locale and LANGUAGE=CODE, and
nothing when none is told. The MUN OS copies below are the pinned card tool
with a launcher written by the test, one with that table as MUN OS writes
it and one without: mocks of a MUN OS, said as such, never the pinned
revision passed off as one that tells a language."""

import hashlib
import json
import os
import shutil
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import unittest
from pathlib import Path
from unittest import mock

from support import MUN_OS, PATIENCE, ROOT, Scratch, needs

from mdk import new, osrepo, sim
from mdk.errors import MdkError

# The table as MUN OS's launcher writes it, with what is around it in that file: a comment and a
# function that reads it. Its codes and locales are those MUN OS gives (docs/runtime.md there).
TABLE = ('# The console\'s language, as the shell sends it with the launch.\n'
         'GAME_LANGUAGES = {"en": "en_US.UTF-8", "es": "es_ES.UTF-8"}\n\n\n'
         'def requested_language(request):\n'
         '    language = request.get("language")\n'
         '    return language if isinstance(language, str) and language in GAME_LANGUAGES else None\n')
TOLD = {"en": "en_US.UTF-8", "es": "es_ES.UTF-8"}
WITHOUT = '"""A launcher with no languages."""\n\nPROFILES = {"linux-arm64-v0": {}}\n'


def launcher_pinned() -> str:
    """Why the MUN OS in use cannot show what the pinned launcher says, or ""."""
    lock = osrepo.lock()["files_sha256"].get(osrepo.LAUNCHER)
    try:
        have = hashlib.sha256((MUN_OS / osrepo.LAUNCHER).read_bytes()).hexdigest()
    except OSError:
        have = None
    return "" if lock is not None and have == lock else "the MUN OS in use does not hold the pinned launcher"


class Table(Scratch):
    """What osrepo.game_languages reads from a launcher."""

    def launcher(self, text):
        root = self.scratch / "mun-os"
        (root / osrepo.LAUNCHER).parent.mkdir(parents=True, exist_ok=True)
        if text is not None:
            (root / osrepo.LAUNCHER).write_text(text, encoding="utf-8")
        return root

    def test_the_table_is_read_as_the_launcher_has_it(self):
        self.assertEqual(osrepo.game_languages(self.launcher(TABLE)), TOLD)

    def test_a_launcher_without_the_table_or_no_launcher_tells_no_language(self):
        self.assertIsNone(osrepo.game_languages(self.launcher(WITHOUT)))
        (self.scratch / "mun-os" / osrepo.LAUNCHER).unlink()
        self.assertIsNone(osrepo.game_languages(self.scratch / "mun-os"))

    def test_a_table_that_is_not_a_literal_of_codes_and_locales_is_refused(self):
        for table in ('GAME_LANGUAGES = dict(en="en_US.UTF-8")\n', 'GAME_LANGUAGES = {"en": 1}\n',
                      "GAME_LANGUAGES = {}\n", 'GAME_LANGUAGES = ["en"]\n'):
            with self.subTest(table=table), self.assertRaises(MdkError) as refused:
                osrepo.game_languages(self.launcher(table))
            self.assertEqual(refused.exception.code, "E-OS-TOOLS")

    def test_a_launcher_that_cannot_be_read_is_refused(self):
        for text in ("def broken(:\n", b"\xff\xfe".decode("latin-1")):
            with self.subTest(text=text), self.assertRaises(MdkError) as refused:
                root = self.launcher(None)
                (root / osrepo.LAUNCHER).write_bytes(text.encode("latin-1"))
                osrepo.game_languages(root)
            self.assertEqual(refused.exception.code, "E-OS-TOOLS")

    @needs(launcher_pinned())
    def test_the_pinned_mun_os_tells_no_language(self):
        self.assertIsNone(osrepo.game_languages(MUN_OS))


class Asked(unittest.TestCase):
    """What sim.console_language makes of `--language`."""

    def test_none_asked_reads_nothing_and_tells_nothing(self):
        with mock.patch.object(osrepo, "game_languages") as read:
            self.assertIsNone(sim.console_language(Path("/nowhere"), None))
        read.assert_not_called()

    def test_a_language_of_the_mun_os_in_use_is_told_with_its_locale(self):
        with mock.patch.object(osrepo, "game_languages", return_value=TOLD):
            self.assertEqual(sim.console_language(Path("/nowhere"), "es"), sim.Language("es", "es_ES.UTF-8"))

    def test_a_language_a_console_would_not_tell_is_refused(self):
        for languages, asked, said in ((None, "es", "tells games no language"),
                                       (TOLD, "fr", "It has: en, es."), (TOLD, "ES", "It has: en, es.")):
            with self.subTest(asked=asked), mock.patch.object(osrepo, "game_languages", return_value=languages), \
                    self.assertRaises(MdkError) as refused:
                sim.console_language(Path("/nowhere"), asked)
            self.assertEqual(refused.exception.code, "E-SIM-LANGUAGE")
            self.assertIn(said, refused.exception.message + " " + refused.exception.remedy)


class Session(Scratch):
    """`mdk sim --language` on a project whose game writes down what it was
    given, against copies of MUN OS that do and do not tell a language."""

    def setUp(self):
        super().setUp()
        self.project = new.create("star-well", self.scratch / "star-well", None, None, MUN_OS)
        self.told = self.scratch / "told"
        entry = self.project / "build" / "star-well"
        entry.parent.mkdir()
        entry.write_text(f"#!{sys.executable}\nimport json, os\njson.dump(dict(os.environ), open({str(self.told)!r}, 'w'))\n")
        entry.chmod(0o755)

    def mun_os(self, launcher):
        """The pinned card tool and the files the lock names, without Git metadata, and `launcher` as its
        launcher: a mock of a MUN OS, which strict pinning would refuse (its launcher is not the pinned one)."""
        root = self.scratch / "mun-os"
        if root.exists():
            shutil.rmtree(root)
        shutil.copytree(MUN_OS / "tools" / "mun-card", root / "tools" / "mun-card",
                        ignore=shutil.ignore_patterns("__pycache__"))
        for name in osrepo.lock()["files_sha256"]:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(MUN_OS / name, root / name)
        (root / osrepo.LAUNCHER).write_text(launcher, encoding="utf-8")
        return root

    def sim(self, mun_os, *options):
        environment = {name: value for name, value in os.environ.items() if name != "MDK_STRICT_PIN"}
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--mun-os", str(mun_os),
             "--json", "--timeout", str(PATIENCE), *options], capture_output=True, text=True, timeout=600,
            env=environment)
        return done.returncode, (json.loads(done.stdout) if done.stdout.strip() else None), done.stderr

    def test_a_language_is_told_as_a_mun_os_with_languages_tells_it(self):
        status, record, errors = self.sim(self.mun_os(TABLE), "--language", "es")
        self.assertEqual((status, record["result"], record["language"]), (0, "exited", "es"), errors)
        seen = json.loads(self.told.read_text())
        self.assertEqual({name: seen.get(name) for name in ("MUN_LANGUAGE", "LANG", "LANGUAGE")},
                         {"MUN_LANGUAGE": "es", "LANG": "es_ES.UTF-8", "LANGUAGE": "es"})
        summary = sim.describe(record)
        self.assertIn("told the console's language, es (MUN_LANGUAGE, LANG and LANGUAGE)", summary)

    def test_without_the_option_none_is_told(self):
        for launcher in (TABLE, WITHOUT):
            with self.subTest(launcher=launcher[:20]):
                if self.told.exists():
                    self.told.unlink()
                status, record, errors = self.sim(self.mun_os(launcher))
                self.assertEqual((status, record["language"]), (0, None), errors)
                seen = json.loads(self.told.read_text())
                self.assertEqual([name for name in ("MUN_LANGUAGE", "LANG", "LANGUAGE") if name in seen], [])
                self.assertNotIn("console's language", sim.describe(record))

    def test_a_language_the_mun_os_in_use_would_not_tell_is_refused_before_anything(self):
        for launcher, asked in ((WITHOUT, "es"), (TABLE, "fr")):
            with self.subTest(asked=asked):
                status, record, errors = self.sim(self.mun_os(launcher), "--fresh", "--language", asked)
                self.assertEqual((status, record), (1, None), errors)
                self.assertIn("E-SIM-LANGUAGE", errors)
                self.assertFalse(self.told.exists())
                self.assertFalse((self.project / "build" / "sim-card").exists())

    def test_the_run_cannot_set_the_language_s_variables_itself(self):
        for name in ("MUN_LANGUAGE", "LANG", "LANGUAGE"):
            with self.subTest(name=name):
                status, record, errors = self.sim(self.mun_os(TABLE), "--env", f"{name}=es")
                self.assertEqual((status, record), (1, None), errors)
                self.assertIn("E-SIM-ENV", errors)
                self.assertIn("--language CODE", errors)
                self.assertFalse(self.told.exists())
