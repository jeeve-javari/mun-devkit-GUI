# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
"""The engine's compile commands, in the form `mdk check` reads.

Stack-clash protection leaves no mark in a program, so `mdk check` reads it,
and the other compile options, from the commands that built the program
(tools/mdk/mdk/checks.py, check_build_commands). The engine's build does not
print its commands, and a build that reuses its objects would print only
the few it compiled again. SCons keeps its own list of every object's
command (the compilation database, compile_commands.json, which the
engine's `compiledb` option writes from the same options without building
anything), and SCons compiles an object again whenever its command
changes: so that list is the command of every object in the program.

build.sh runs this in the build's container, once the engine is built:

    commands.py compile_commands.json PROGRAM > compile-commands-NAME.json

It writes each command as its list of arguments, in the order of the
source files, with the SHA-256 of PROGRAM: `mdk check` judges the commands
only for the program they name."""

import hashlib
import json
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List


def arguments(entry: Dict[str, Any]) -> List[str]:
    """A database entry's command as arguments: SCons writes `command`, a
    single string; the format also allows `arguments`, a list."""
    if isinstance(entry.get("arguments"), list):
        return [str(word) for word in entry["arguments"]]
    return shlex.split(entry["command"])


def record(database: Path, program: Path) -> Dict[str, Any]:
    entries = json.loads(database.read_text(encoding="utf-8"))
    entries = sorted(entries, key=lambda entry: (entry["file"], entry.get("output", "")))
    return {"format": "mdk-compile-commands/1",
            "program_sha256": hashlib.sha256(program.read_bytes()).hexdigest(),
            "commands": [arguments(entry) for entry in entries]}


def write(said: Dict[str, Any]) -> str:
    """One command a line, so that two records can be compared line by line."""
    lines = ",\n".join(json.dumps(words, ensure_ascii=False) for words in said["commands"])
    return (f'{{"format": {json.dumps(said["format"])}, "program_sha256": {json.dumps(said["program_sha256"])},\n'
            f'"commands": [\n{lines}\n]}}\n')


def main(argv: List[str]) -> int:
    if len(argv) != 3:
        print("usage: commands.py compile_commands.json PROGRAM", file=sys.stderr)
        return 2
    said = record(Path(argv[1]), Path(argv[2]))
    if not said["commands"]:
        print(f"commands.py: {argv[1]} lists no command", file=sys.stderr)
        return 1
    sys.stdout.write(write(said))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
