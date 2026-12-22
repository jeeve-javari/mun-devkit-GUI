# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A runtime profile is one record, and the record says what its owner says.

`contracts/profiles/NAME.json` is the only place mdk knows a profile from:
what a session's environment holds, whether the console mounts content,
which libraries exist. No module names a profile or branches on one, so a
new profile is a new record. And what a record repeats from MUN OS (the
launcher's table of profiles, the validator's list) is compared here with
MUN OS itself, at the revision the tests run against: the expected values
are the owner's, read from its source, never written here."""

import ast
import json
import re
import tempfile
import unittest
from pathlib import Path

from support import MUN_OS, ROOT

EVERY = {
    path.stem: json.loads(path.read_text(encoding="utf-8"))
    for path in sorted((ROOT / "contracts" / "profiles").glob("*.json"))
}
# What a released MUN OS implements, and what the devkit only offers to try.
RECORDS = {name: record for name, record in EVERY.items() if record["stage"] == "accepted"}
BETA = {name: record for name, record in EVERY.items() if record["stage"] == "beta"}
UNITS = {"M": "MiB", "G": "GiB"}


def launcher_profiles():
    """The launcher's PROFILES table, read from its source without running it."""
    source = MUN_OS / "services" / "mun-launchd" / "launchd.py"
    names, table = {}, None
    for node in ast.parse(source.read_text(encoding="utf-8")).body:
        # `NAME = value` and `NAME: Type = value` are the same statement to this reader.
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if not isinstance(target, ast.Name):
            continue
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            names[target.id] = value.value
        elif target.id == "PROFILES":
            table = value
    if not isinstance(table, ast.Dict):
        raise AssertionError(
            f"{source} has no PROFILES table this test can read: it is a top-level dictionary "
            "there, and the test compares the devkit's records with it"
        )
    profiles = {}
    for key, value in zip(table.keys, table.values):
        name = names.get(key.id) if isinstance(key, ast.Name) else getattr(key, "value", None)
        if name is None:
            raise AssertionError(f"{source}: a key of PROFILES is not a name this test can resolve: {ast.dump(key)}")
        try:
            profiles[name] = ast.literal_eval(value)
        except ValueError:
            # A constructor call with keyword arguments: the same facts, named.
            profiles[name] = {keyword.arg: ast.literal_eval(keyword.value) for keyword in value.keywords}
    return profiles


def product_of(source: Path, name: str) -> int:
    """The whole number `source` assigns to `name` at its top level, written
    there as a number or as a product of numbers (64 * 1024 * 1024)."""

    def value(node) -> int:
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            return value(node.left) * value(node.right)
        raise AssertionError(f"{source}: {name} is not a product of whole numbers: {ast.dump(node)}")

    found = [
        node.value
        for node in ast.parse(source.read_text(encoding="utf-8")).body
        if isinstance(node, ast.Assign) and [getattr(target, "id", None) for target in node.targets] == [name]
    ]
    if len(found) != 1:
        raise AssertionError(f"{source} assigns {name} {len(found)} times at its top level; this test reads one")
    return value(found[0])


def amount(text: str) -> str:
    """The launcher's "512M" as a record writes it: "512 MiB"."""
    return f"{text[:-1]} {UNITS[text[-1]]}"


class Records(unittest.TestCase):
    def test_every_record_has_the_same_shape(self):
        keys = sorted(RECORDS["linux-arm64-v0"])
        self.assertEqual(sorted(EVERY), sorted(list(RECORDS) + list(BETA)))
        for name, record in EVERY.items():
            with self.subTest(profile=name):
                self.assertEqual(sorted(record), keys)
                self.assertEqual(record["profile"], name)
                self.assertEqual(sorted(record["session"]), ["display", "display_mode", "environment", "variables"])
                self.assertIsInstance(record["content"], bool)

    def test_the_profiles_are_the_ones_the_console_s_validator_and_launcher_know(self):
        from mdk import osrepo

        self.assertEqual(sorted(RECORDS), sorted(osrepo.mun_card(MUN_OS).validate.PROFILES))
        self.assertEqual(sorted(RECORDS), sorted(launcher_profiles()))

    def test_a_beta_profile_is_one_this_mun_os_does_not_know_yet(self):
        # The day MUN OS accepts one, this fails: the record then becomes an
        # accepted one, with the launcher's and the validator's values.
        from mdk import osrepo

        known = set(osrepo.mun_card(MUN_OS).validate.PROFILES) | set(launcher_profiles())
        self.assertEqual(sorted(set(BETA) & known), [])

    def test_a_session_s_environment_and_limits_are_the_launcher_s(self):
        for name, theirs in launcher_profiles().items():
            with self.subTest(profile=name):
                ours = RECORDS[name]
                self.assertEqual(ours["session"]["environment"], theirs["environment"])
                self.assertIn("shm_max", theirs)
                stated = {
                    "memory": amount(theirs["memory_max"]),
                    "tasks": int(theirs["tasks_max"]),
                    "shm": amount(theirs["shm_max"]),
                }
                self.assertEqual(ours["limits"], stated)

    def test_every_package_mun_os_lists_is_one_the_record_knows(self):
        # MUN OS's list of a profile's packages is what a console promises a game. The record names
        # each package as one a game's library comes from, or among the rest (drivers): a package the
        # list gained and the record did not would be on the console and refused by mdk check.
        for name, ours in RECORDS.items():
            with self.subTest(profile=name):
                if ours["source"] is None:  # a profile of the C library alone: MUN OS lists nothing for it
                    self.assertEqual((ours["libraries"], ours["packages"]), ({}, []))
                    continue
                text = (MUN_OS / ours["source"]).read_text(encoding="utf-8")
                listed = {line.split("#")[0].strip() for line in text.splitlines()} - {""}
                known = set(ours["base_packages"]) | set(ours["libraries"].values()) | set(ours["packages"])
                self.assertEqual(sorted(listed - known), [])

    def test_a_library_a_mun_os_does_not_list_is_not_promised_by_it(self):
        # The record as a MUN OS whose list lacks one of its packages: that package's library is not
        # promised there, and nothing else changes. The list here is the one at the tests' revision with
        # libgles2 taken out, as MUN OS's lists were before they named it.
        from mdk import project

        ours = EVERY["linux-arm64-gl-v0"]
        lines = (MUN_OS / ours["source"]).read_text(encoding="utf-8").splitlines()
        with tempfile.TemporaryDirectory() as folder:
            earlier = Path(folder) / ours["source"]
            earlier.parent.mkdir(parents=True)
            earlier.write_text("".join(line + "\n" for line in lines if line.strip() != "libgles2"), encoding="utf-8")
            there = project.profile_record("linux-arm64-gl-v0", Path(folder))
        here = project.profile_record("linux-arm64-gl-v0", MUN_OS)
        listed = {line.split("#")[0].strip() for line in lines} - {""}
        self.assertEqual(
            sorted(here["libraries"]), sorted(lib for lib, package in ours["libraries"].items() if package in listed)
        )
        self.assertEqual(sorted(there["libraries"]), sorted(set(here["libraries"]) - {"libGLESv2.so.2"}))
        self.assertEqual(there["packages"], here["packages"])
        self.assertEqual(project.profile_record("linux-arm64-gl-v0"), ours)  # without a MUN OS: the record

    def test_the_entry_s_bound_and_the_launch_store_are_the_console_s(self):
        # The card service's bound on what it copies into memory, and the size of the store it copies
        # into: each read from where MUN OS sets it (docs/runtime.md, "Bounds and their reasons").
        staged = product_of(MUN_OS / "services" / "mun-cardd" / "cardd.py", "STAGE_MAX_BYTES")
        mount = (MUN_OS / "services" / "mun-launchd" / "deploy" / "run-mun-launch.mount").read_text(encoding="utf-8")
        sizes = re.findall(r"^Options=.*\bsize=(\d+)M\b", mount, re.MULTILINE)
        self.assertEqual(len(sizes), 1, mount)
        for name, ours in EVERY.items():
            with self.subTest(profile=name):
                self.assertEqual(ours["entry_max_bytes"], staged)
                self.assertEqual(ours["launch_store_bytes"], int(sizes[0]) * 1024 * 1024)

    def test_no_module_of_mdk_names_a_profile(self):
        # Outside documentation strings: a name there is an example to read.
        named = []
        for path in sorted((ROOT / "tools" / "mdk" / "mdk").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            documentation = {
                id(node.body[0].value)
                for node in ast.walk(tree)
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef))
                and node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
            }
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in documentation
                    and any(name in node.value for name in EVERY)
                ):
                    named.append(f"{path.name}:{node.lineno}")
        self.assertEqual(named, [])


if __name__ == "__main__":
    unittest.main()
