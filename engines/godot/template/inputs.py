# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
"""What a MUN build of the Godot 4 engine is made from, as text.

build.sh calls this before a build: it refuses what a game may not give the
engine, and prints the list of everything the build reads, each file with
its SHA-256. That list goes into the build's record, and its own SHA-256 is
the record's `inputs:` line. With --stamp only that value is printed, for
the sources as they are now.

With --verify OUT the engine in OUT is checked before a game uses it: its
record must be there and name these sources (else the engine is stale), and
the engine's bytes, and those of its compile commands (commands.py), must
be the ones the record names (else they were replaced, cut short or changed
since it was built). With --copy-to FILE it is then copied to FILE through
a file beside it, whose bytes are checked again before it takes FILE's
place: FILE is the checked engine or stays as it was. Its compile commands
go the same way to compile-commands.json beside FILE, where `mdk check`
reads them when FILE is the project's entry. This guards against
mistakes, an old build, a copy of another game's
engine, a write cut short; not against someone who rewrites the engine and
its record together. Nothing here needs a container or the engine's source
archive.

    inputs.py --variant vulkan|gl --name NAME [--modules DIR] [--patches DIR]
              [--option KEY=yes|no]... [--stamp | --verify OUT [--copy-to FILE]]

Exit status: 0; 1 when the engine is not the one these sources make; 2 when
the arguments are refused.

A game may add engine modules, fixes to the engine and switches that take
engine features in or out. What makes the build a MUN build is not a
game's to change: the platform, the target, the renderer, the optimisation,
the compilers and their options are build.sh's, and that file is one of the
inputs listed here."""

import argparse
import hashlib
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
DEVKIT = HERE.parents[2]

# The engine's own switches for what it is built with (its SConstruct and
# platform/linuxbsd/detect.py), besides module_<name>_enabled.
SWITCHES = frozenset(
    "alsa pulseaudio dbus speechd fontconfig udev x11 wayland libdecor touch sdl minizip brotli deprecated "
    "disable_3d disable_advanced_gui disable_physics_2d disable_physics_3d disable_navigation_2d "
    "disable_navigation_3d disable_xr".split())
MODULE_SWITCH = re.compile(r"module_([a-z][a-z0-9_]*)_enabled")
MODULE_NAME = re.compile(r"[a-z][a-z0-9_]*")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]*")
PATCH_NAME = re.compile(r"[A-Za-z0-9._-]+\.patch")
# The module every MUN build has (modules/mun): never a game's.
OURS = "mun"
# The devkit's C client files the module compiles in (client/c; build.sh copies them).
CLIENT = ("mun.h", "mun.c", "mun_display.h", "mun_display.c")


class Refused(Exception):
    """An input a game may not give, or one that cannot be read."""


class NotThisEngine(Exception):
    """The engine there is not the one these sources make, or not the one
    its record names."""


def digest(path: Path, algorithm: str = "sha256") -> str:
    return hashlib.new(algorithm, path.read_bytes()).hexdigest()


def files(folder: Path) -> Iterator[Tuple[str, Path]]:
    """Every file under `folder`, links followed, by its path inside it in a
    fixed order. A link to nothing, or anything that is neither a file nor a
    folder, is refused: the build could not copy it either."""
    found = []
    for holder, _, names in os.walk(folder, followlinks=True):
        found += [Path(holder) / name for name in names]
    for path in sorted(found, key=lambda one: one.relative_to(folder).as_posix()):
        if not path.is_file():
            raise Refused(f"{path} is not a file the build can read")
        yield path.relative_to(folder).as_posix(), path


def listed(pairs: Iterator[Tuple[str, Path]]) -> List[str]:
    return [f"  {digest(path)}  {name}" for name, path in pairs]


def option(text: str) -> str:
    key, separator, value = text.partition("=")
    module = MODULE_SWITCH.fullmatch(key)
    if separator != "=" or value not in ("yes", "no") or not (module or key in SWITCHES):
        raise Refused(f"--option {text}: a game sets module_NAME_enabled or one of {' '.join(sorted(SWITCHES))}, "
                      "to yes or no; the rest of the build is the devkit's")
    if module and module.group(1) == OURS:
        raise Refused(f"--option {text}: the module {OURS} is part of every MUN build")
    return f"{key}={value}"


def modules(folder: Path) -> List[str]:
    """A game's modules: each folder directly inside `folder` is one."""
    if not folder.is_dir():
        raise Refused(f"--modules {folder}: no such folder")
    names = sorted(found.name for found in folder.iterdir() if found.is_dir())
    if not names:
        raise Refused(f"--modules {folder}: no module in it (each folder directly inside it is one)")
    for name in names:
        if name == OURS or not MODULE_NAME.fullmatch(name):
            raise Refused(f"--modules {folder}: {name} cannot be a game's module "
                          f"(a lower-case name, digits and _; {OURS} is the devkit's)")
        for needed in ("SCsub", "config.py"):
            if not (folder / name / needed).is_file():
                raise Refused(f"--modules {folder}: {name} has no {needed}, which the engine's build reads")
    return listed(files(folder))


def patches(folder: Path) -> List[str]:
    """A game's fixes to the engine: the *.patch files directly in `folder`,
    applied in the order of their names."""
    if not folder.is_dir():
        raise Refused(f"--patches {folder}: no such folder")
    found = sorted(path for path in folder.glob("*.patch") if path.is_file())
    if not found:
        raise Refused(f"--patches {folder}: no *.patch file in it")
    for path in found:
        if not PATCH_NAME.fullmatch(path.name):
            raise Refused(f"--patches {folder}: {path.name}: letters, digits, '.', '_' and '-' only in a fix's name")
    return listed((path.name, path) for path in found)


def recipe() -> List[str]:
    """The devkit's part of the build: its steps and options, the build
    image's definition, its engine module, the C client the module compiles
    in and its fixes to the engine."""
    own = [(name, HERE / name) for name in ("Dockerfile", "build.sh", "commands.py", "inputs.py")]
    module = [(f"modules/{OURS}/{name}", path) for name, path in files(HERE / "modules" / OURS)]
    client = [(f"client/c/{name}", DEVKIT / "client" / "c" / name) for name in CLIENT]
    fixes = [(f"patches/{path.name}", path) for path in sorted((HERE / "patches").glob("*.patch"))]
    return listed(iter(own + module + client + fixes))


def source() -> str:
    """The engine's source archive, by the SHA-512 fetch.sh holds it to."""
    fetch = (HERE.parent / "fetch.sh").read_text(encoding="utf-8")
    version = re.search(r"^version=(\S+)$", fetch, re.MULTILINE)
    pinned = version and re.search(rf"^([0-9a-f]{{128}})  (godot-{re.escape(version.group(1))}\.tar\.xz)$", fetch,
                                   re.MULTILINE)
    if not pinned:
        raise Refused("fetch.sh no longer pins the engine's source archive")
    return f"  {pinned.group(1)}  {pinned.group(2)}"


def environment() -> str:
    """The SDK environment the build image is made on, by its tag: the tag
    is the hash of its definition (mdk's container.image_tag)."""
    sys.path.insert(0, str(DEVKIT / "tools" / "mdk"))
    from mdk import container
    return container.image_tag()


def manifest(arguments: argparse.Namespace) -> str:
    if not NAME.fullmatch(arguments.name):
        raise Refused(f"--name {arguments.name}: lower-case letters, digits, '.', '_' and '-', not starting with a sign")
    options = [option(text) for text in arguments.option]
    lines = [f"variant: {arguments.variant}", f"name: {arguments.name}", "source (sha512):", source(),
             "recipe (sha256):", *recipe(), f"environment: {environment()}"]
    if arguments.modules:
        lines += ["game modules (sha256):", *modules(Path(arguments.modules))]
    if arguments.patches:
        lines += ["game patches (sha256):", *patches(Path(arguments.patches))]
    if options:
        lines.append("game options: " + " ".join(options))
    return "\n".join(lines) + "\n"


def commands_of(name: str) -> str:
    """The file of the engine's compile commands, beside it (commands.py)."""
    return f"compile-commands-{name}.json"


# Where --copy-to puts the compile commands, beside the engine's copy: the
# name `mdk check` reads beside a project's entry (checks.COMMANDS_FILE).
COMMANDS_COPY = "compile-commands.json"


def recorded(record: Path, name: str) -> Tuple[str, str, str]:
    """The `inputs:` value, the engine's SHA-256 and that of its compile
    commands that a record of build.sh states, each on a line of its own:
    `inputs: <sha256>`, and under `sha256:` the lines `  <sha256>  NAME` and
    `  <sha256>  compile-commands-NAME.json`, two spaces before each (the
    inputs it lists are indented further)."""
    text = record.read_text(encoding="utf-8")
    inputs = re.findall(r"^inputs: ([0-9a-f]{64})$", text, re.MULTILINE)
    engine = re.findall(rf"^  ([0-9a-f]{{64}})  {re.escape(name)}$", text, re.MULTILINE)
    commands = re.findall(rf"^  ([0-9a-f]{{64}})  {re.escape(commands_of(name))}$", text, re.MULTILINE)
    if len(inputs) != 1 or len(engine) != 1 or len(commands) != 1:
        raise NotThisEngine(f"{record} is not a record of build.sh for {name}: build the engine again")
    return inputs[0], engine[0], commands[0]


def copy_checked(engine: Path, wanted: str, target: Path, mode: int = 0o755) -> None:
    """Copy `engine` to `target` through a file beside `target`, and let it
    take `target`'s place only once its own bytes have the SHA-256 `wanted`."""
    if target.is_dir():
        raise Refused(f"--copy-to {target}: a folder; name the file the engine is copied to")
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, part = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(handle, "wb") as copy, engine.open("rb") as source:
            while True:
                block = source.read(1 << 20)
                if not block:
                    break
                copy.write(block)
            copy.flush()
            os.fsync(copy.fileno())
        if digest(Path(part)) != wanted:
            raise NotThisEngine(f"{engine} changed while it was copied to {target}: {target} is left as it was")
        # The engine 0755: a program the game's user runs and only its owner writes. Its commands 0644: read only.
        os.chmod(part, mode)
        os.replace(part, target)
    finally:
        if os.path.exists(part):
            os.unlink(part)


def verify(stamp: str, out: Path, name: str, target: Optional[Path]) -> str:
    """Check the engine in `out` against these sources and its record, and
    copy it to `target` when one is given; what was established, in words."""
    engine, record, commands = out / name, out / f"build-{name}.txt", out / commands_of(name)
    if not record.is_file():
        raise NotThisEngine(f"{record}: no record of a build there: build the engine (build.sh ... --out {out})")
    if not engine.is_file():
        raise NotThisEngine(f"{engine}: no engine beside its record: build it again")
    inputs, wanted, wanted_commands = recorded(record, name)
    if inputs != stamp:
        raise NotThisEngine(f"{engine} was built from other sources than these (its record's inputs differ): "
                            "build it again")
    if digest(engine) != wanted:
        raise NotThisEngine(f"{engine} is not the engine its record names (another SHA-256): replaced, cut short or "
                            "changed since it was built; build it again")
    if not commands.is_file() or digest(commands) != wanted_commands:
        raise NotThisEngine(f"{commands}: not the compile commands the record names (missing or another SHA-256): "
                            "build the engine again")
    if target is None:
        return f"{engine}: built from these sources, and the engine its record names, with its compile commands"
    # The commands first: a copy cut short between the two leaves the earlier engine, never one beside
    # commands that are not its own (mdk check also compares the SHA-256 they name with the engine's).
    copy_checked(commands, wanted_commands, target.parent / COMMANDS_COPY, 0o644)
    copy_checked(engine, wanted, target)
    return (f"{target}: the engine built from these sources, checked after the copy (SHA-256 {wanted[:16]}...), "
            f"and its compile commands in {target.parent / COMMANDS_COPY}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--variant", choices=("vulkan", "gl"), required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--modules")
    parser.add_argument("--patches")
    parser.add_argument("--option", action="append", default=[])
    parser.add_argument("--stamp", action="store_true")
    parser.add_argument("--verify", metavar="OUT")
    parser.add_argument("--copy-to", metavar="FILE")
    arguments = parser.parse_args()
    try:
        if arguments.copy_to and not arguments.verify:
            raise Refused("--copy-to copies only an engine it has checked: give --verify too")
        text = manifest(arguments)
        stamp = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if arguments.verify:
            target = Path(arguments.copy_to) if arguments.copy_to else None
            print(verify(stamp, Path(arguments.verify), arguments.name, target))
            return 0
    except Refused as refused:
        print(f"build.sh: {refused}", file=sys.stderr)
        return 2
    except NotThisEngine as wrong:
        print(f"build.sh: {wrong}", file=sys.stderr)
        return 1
    sys.stdout.write(stamp + "\n" if arguments.stamp else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
