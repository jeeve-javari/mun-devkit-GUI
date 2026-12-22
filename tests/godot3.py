# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""What the Godot 3 tests share: the pinned engine build, and a project whose
sessions run in the session simulator inside the SDK environment, drawing
off screen with Mesa's software renderer."""

import hashlib
import json
import shutil
import subprocess  # nosec B404: runs mdk as a developer would
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT, isolate_git

from mdk import container
from mdk.errors import MdkError

PIN_FILE = ROOT / "engines" / "godot3" / "engine.pin"
CARD_ID = "mun.hellogodotthree"
GAME = ROOT / "samples" / "hello-mun-godot3" / "game"
PROJECT = """[project]
name = "hello-mun-godot3-dev"
[card]
id = "mun.hellogodotthree"
title = "MUN Hello (Godot 3)"
version = "0.1.0"
profile = "linux-arm64-gl-v0"
[build]
run = "true"
"""
# No display and no sound device in the environment: SDL draws to memory.
OFF_SCREEN = ("--env", "SDL_VIDEODRIVER=offscreen", "--env", "SDL_AUDIODRIVER=dummy")


def pin() -> dict:
    lines = PIN_FILE.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


PIN = pin()
LOCAL = ROOT / ".local" / "godot3" / PIN["frt"]


def fingerprint(directory: Path) -> dict:
    """Every file under `directory` with the SHA-256 of its content: what a
    test compares before and after to show it left a folder alone."""
    found = {}
    for path in sorted(Path(directory).rglob("*")):
        if path.is_file() and not path.is_symlink():
            found[str(path.relative_to(directory))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def environment() -> str:
    """Why the SDK environment cannot be used, or ""."""
    try:
        if not container.image_exists():
            return "the SDK environment is not built (run `./mdk env build`)"
    except MdkError as exc:
        return exc.message
    return ""


class Sessions(unittest.TestCase):
    """A scratch project inside the devkit, so that the environment can reach
    it, whose sessions the simulator runs. A subclass writes the project's
    [build] keys and files."""

    def setUp(self):
        isolate_git(self)
        self.project = Path(tempfile.mkdtemp(prefix="godot3-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.project, True)
        (self.project / "build").mkdir()
        self.save = self.project / "build" / "sim-card" / "saves" / CARD_ID

    def simulate(self, *options):
        command = [sys.executable, str(ROOT / "mdk"), "sim", "--project", str(self.project), "--container", "--json",
                   "--timeout", "240", *OFF_SCREEN, *options]
        done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with arguments the test wrote
            command, capture_output=True, text=True, timeout=900)
        # With --json, standard output is the record alone; the game's words are on standard error.
        try:
            return json.loads(done.stdout), done.stderr
        except ValueError:
            self.fail(f"standard output is not one JSON value:\n{done.stdout}\n{done.stderr}")

    def card_holds(self, text):
        self.save.mkdir(parents=True)
        (self.save / "save.json").write_text(text)

    def on_the_card(self):
        return json.loads((self.save / "save.json").read_text())
