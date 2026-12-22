# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""What mdk can tell about a build before a card is made of it.

Each finding has a stable code, a sentence and a next step. Errors are things
the console is known to refuse or the game cannot work with; warnings are
things worth a look. None of this replaces the console: the card tool
validates the card, and a console runs the game."""

import hashlib
import json
import os
import re
import shlex
import stat
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import dirsaves, elf, frontdisplay, menu, new, osrepo
from .errors import MdkError
from .project import Project

MIB = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _version_tuple(text: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def check_entry(path: Path, profile: Dict[str, Any]) -> Tuple[List[MdkError], List[MdkError], Dict[str, Any]]:
    """The entry against the runtime profile: errors, warnings and the facts read."""
    errors: List[MdkError] = []
    warnings: List[MdkError] = []
    name = path.name
    if not path.is_file():
        return [MdkError("E-ENTRY", f"The entry {path} does not exist.", "Build the project first (`mdk build`).")], [], {}
    if not elf.is_elf(path):
        return [MdkError("E-NOT-ELF", f"{name} is not an ELF program.",
                         "The entry must be the game's executable, built for AArch64 Linux; "
                         "a script or a Windows or macOS program cannot be one.")], [], {}
    try:
        info = elf.read(path)
    except elf.NotElf as exc:
        return [MdkError("E-NOT-ELF", f"{name} is a damaged ELF file: {exc}.", "Rebuild it.")], [], {}
    facts = {"file": str(path), "sha256": sha256_file(path), **info}
    if info["bits"] != 64 or info["endian"] != "little" or info["machine"] != profile["machine"]:
        errors.append(MdkError(
            "E-ARCH", f"{name} is a {info['bits']}-bit {info['endian']}-endian {info['machine']} program. "
            "MUN runs 64-bit AArch64 Linux programs.",
            "Build or export it for Linux ARM64 (aarch64); a Windows, macOS or x86-64 build must be made again."))
        return errors, warnings, facts
    if "executable" not in info["type"]:
        errors.append(MdkError("E-NOT-PROGRAM", f"{name} is a {info['type']} file, not a program.",
                               "Name the linked executable as the entry."))
    limit = profile["entry_max_bytes"]
    if info["size"] > limit:
        errors.append(MdkError(
            "E-SIZE", f"{name} is {info['size'] / MIB:.1f} MiB; the console copies an entry of at most "
            f"{limit // MIB} MiB into memory.",
            "Strip debugging symbols, build with size options, or move data out of the executable into the content."))
    if not info["static"]:
        if info["interpreter"] != profile["interpreter"]:
            errors.append(MdkError(
                "E-INTERP", f"{name} asks for the loader {info['interpreter']}; the console has {profile['interpreter']}.",
                "Build with the SDK environment (`mdk build`) rather than another toolchain."))
        allowed = set(profile["base_libraries"]) | set(profile["libraries"])
        for library in info["needed"]:
            if library not in allowed:
                provided = ", ".join(sorted(profile["libraries"])) or "none beyond the C library"
                errors.append(MdkError(
                    "E-LIB", f"{name} needs {library}, which the profile {profile['profile']} does not provide.",
                    "Link it into the game statically, or drop the feature that uses it. The card's content is "
                    "read-only data: a library placed there cannot be loaded.",
                    f"The profile provides: {provided}."))
        if info["runpath"]:
            warnings.append(MdkError(
                "W-RUNPATH", f"{name} has a library search path ({':'.join(info['runpath'])}).",
                "Only the entry is copied to where it runs: nothing will be beside it. Libraries must be the "
                "console's own or linked in."))
        if info["glibc"] and _version_tuple(info["glibc"]) > _version_tuple(profile["glibc"]):
            errors.append(MdkError(
                "E-GLIBC", f"{name} needs glibc {info['glibc']}; the console has {profile['glibc']}.",
                "Build inside the SDK environment (`mdk build`), which has the console's own versions, "
                "instead of on the host."))
    return errors, warnings, facts


def hardening(info: Dict[str, Any]) -> List[Tuple[str, Any, str]]:
    """What a program's hardening can be read from the file itself:
    (property, True / False / None when the file cannot say, detail).

    A statically linked program imports nothing, so its stack protector and
    fortified calls cannot be seen; and nothing in a program shows whether it
    was built with stack-clash protection: that is in the build's commands."""
    fortified = [name for name in info.get("imports", [])
                 if name.startswith("__") and name.endswith("_chk")]
    seen = None if info.get("static") else True
    marks = info.get("branch_protection", [])
    return [
        ("position-independent executable", bool(info.get("pie")), ""),
        ("full RELRO (GNU_RELRO, BIND_NOW)", bool(info.get("relro") and info.get("bind_now")), ""),
        ("non-executable stack", info.get("nx_stack") if info.get("nx_stack") is not None else False, ""),
        ("stack protector (__stack_chk_fail)", seen and "__stack_chk_fail" in info.get("imports", []), ""),
        ("fortified calls", seen and bool(fortified), ", ".join(fortified[:4])),
        ("branch protection (BTI and PAC)", {"BTI", "PAC"} <= set(marks) if info.get("machine") == "aarch64" else None,
         "note: " + (" ".join(marks) or "none")),
    ]


def check_hardening(name: str, info: Dict[str, Any], required: bool) -> List[MdkError]:
    """Findings for the properties the program lacks: errors when the project
    requires them (what the devkit itself compiles), one warning otherwise.
    An engine's or a library's objects are not the developer's to rebuild:
    for them mdk says what it sees and goes on."""
    missing = [label for label, ok, _ in hardening(info) if ok is False]
    if not missing:
        return []
    remedy = "Build with the devkit's options (`include $(MUN_DEVKIT)/mk/hardening.mk`)."
    marking = (" The linker marks a program for BTI and PAC only when every object in it is marked: an "
               "engine's or a library's own objects may not be yours to change.")
    if required:
        return [MdkError("E-HARDEN", f"{name} lacks: {label}.", remedy + (marking if "BTI" in label else ""))
                for label in missing]
    return [MdkError("W-HARDEN", f"{name} lacks: {'; '.join(missing)}.",
                     remedy + (marking if any("BTI" in label for label in missing) else "")
                     + "\nReported, not required: set build.hardening = \"required\" in "
                     "mun-project.toml for a program you compile yourself.")]


COMMANDS_FILE = "compile-commands.json"
COMPILER = re.compile(r"(?:[\w.+]+-)*(?:cc|gcc|g\+\+|c\+\+|clang|clang\+\+)(?:-[\d.]+)?")
SOURCES = (".c", ".cc", ".cpp", ".cxx", ".C", ".m", ".mm")
COMPILE_FLAGS = ("-fstack-protector-strong", "-fstack-clash-protection")
LINK_FLAGS = ("-Wl,-z,relro", "-Wl,-z,now", "-Wl,-z,noexecstack")


def compiler_commands(log: str) -> List[List[str]]:
    """The compiler's commands in a build's output, as arguments: the lines
    a build tool echoes before running them (make does; a tool that prints
    none leaves nothing to read). A line may hold several commands
    (`mkdir -p build && cc ...`), and a command may be written over several
    lines, each but the last ending in a backslash, as make echoes it."""
    found = []
    lines: List[str] = []
    for line in log.splitlines():
        if lines and lines[-1].rstrip().endswith("\\"):
            lines[-1] = lines[-1].rstrip()[:-1] + " " + line.strip()
        else:
            lines.append(line)
    for line in lines:
        if line.rstrip().endswith("\\"):   # the output ended there: nothing follows to join
            line = line.rstrip()[:-1]
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:                # not a command line: an unmatched quote
            continue
        words: List[str] = []
        for token in tokens + [";"]:
            if token and not set(token) - set("();<>|&"):          # an operator: the command ends here
                if words and words[-1].isdigit() and token[0] in "<>":
                    words.pop()               # the 2 of `2>&1` belongs to the redirection
                if words and COMPILER.fullmatch(Path(words[0]).name) and not {"-E", "-M", "-MM"} & set(words):
                    found.append(words)
                words = []
            else:
                words.append(token)
    return found


def check_build_commands(commands: List[List[str]], machine: str = "aarch64") -> List[MdkError]:
    """What a program does not show: that every object was compiled with the
    stack protector (the program shows only that some function has one),
    with stack-clash protection (no mark at all) and fortified (only the
    calls that could be show); and that it was linked with the three -z
    options. One finding per command that lacks an option."""
    findings = []
    for words in commands:
        compiles = any(word.endswith(SOURCES) for word in words if not word.startswith("-"))
        links = not {"-c", "-S"} & set(words)
        wanted: List[str] = []
        if compiles:
            wanted += COMPILE_FLAGS
            levels = [word for word in words if re.fullmatch(r"-O\w*", word)]
            if levels and levels[-1] != "-O0":           # the C library refuses to fortify an unoptimised build
                wanted.append("-D_FORTIFY_SOURCE=3")
            if machine == "aarch64":
                wanted.append("-mbranch-protection=standard")
        if links:
            wanted += LINK_FLAGS
        lacking = [flag for flag in wanted if flag not in words]
        if lacking:
            inputs = [word for word in words if not word.startswith("-") and word.endswith(SOURCES + (".o",))]
            findings.append(MdkError(
                "E-HARDEN-BUILD", f"A build command lacks {' '.join(lacking)}.",
                "Give every compile and link command the devkit's options: $(MUN_HARDEN_CFLAGS) and "
                "$(MUN_HARDEN_LDFLAGS) from mk/hardening.mk.",
                " ".join(inputs[:6]) or " ".join(words[:6])))
    return findings


def check_content(directory: Path, entry_name: str) -> Tuple[List[MdkError], List[MdkError], Dict[str, Any]]:
    """The data tree that will be the card's content."""
    errors: List[MdkError] = []
    warnings: List[MdkError] = []
    if not directory.is_dir():
        return [MdkError("E-CONTENT", f"The content directory {directory} does not exist.",
                         "Build the project first, or remove build.content from mun-project.toml.")], [], {}
    files = total = 0
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if path.is_symlink():
            errors.append(MdkError("E-CONTENT-LINK", f"content/{relative} is a symbolic link.",
                                   "A card holds files and folders only; copy the file itself."))
            continue
        if not path.is_file():
            continue
        files += 1
        total += path.stat().st_size
        if elf.is_elf(path):
            warnings.append(MdkError(
                "W-CODE", f"content/{relative} is program code inside the content.",
                "The console mounts the content read-only and not executable: this file can be read as data "
                "but never run or loaded as a library. Link what the game needs into the entry."))
    if (directory / entry_name).exists():
        errors.append(MdkError("E-CONTENT-ENTRY", f"The content already has something named {entry_name}, "
                               "the name the entry takes on the card.", "Rename or exclude it."))
    return errors, warnings, {"files": files, "bytes": total}


def output_file(project: Project, mun_os: Path) -> Path:
    """What `mdk pack` makes of `project` with the MUN OS at `mun_os`: the
    game package `build/NAME.mun` when that MUN OS's card tool writes them,
    which it shows by judging the name under the rule the console's library
    reads; otherwise the disk image `build/NAME.img`. A name the rule
    refuses is refused here, with one that would do."""
    judged = osrepo.package_name(mun_os, f"{project.name}.mun")
    if judged is None:
        return project.image
    if not judged["valid"]:
        suggested = judged.get("suggested")
        raise MdkError("E-PACKAGE-NAME", f"The game package of this project cannot be called {judged['name']}: "
                       f"{judged['problem']}.", "Rename the project (`name` under [project] in mun-project.toml) to one "
                       "the console reads" + (f"; for instance {Path(suggested).stem}." if suggested else "."))
    return project.output / judged["name"]


def check_package_name(project: Project, mun_os: Path) -> List[MdkError]:
    """The name the game's package would have, judged now and not only when
    it is made (output_file)."""
    try:
        output_file(project, mun_os)
    except MdkError as refused:
        return [refused]
    return []


def check_bounds(content: Path, mun_os: Path) -> List[MdkError]:
    """The content tree, held to the bounds every reader of a card holds it
    to (how deep, how many entries, how long its paths together), by MUN
    OS's own check and with its figures. A MUN OS without that check says
    nothing here. The image holds the entry and a Shape package besides: the
    card tool, which sees them all, has the last word."""
    bounded = osrepo.content_bounds(mun_os)
    if bounded is None:
        return []
    try:
        bounded(content, ".", named="content")
    except osrepo.mun_card(mun_os).errors.CardError as refused:
        return [MdkError("E-CONTENT-BOUNDS", "The content is more than a console reads of a game: "
                         f"[{refused.code}] {refused.message}.",
                         "See the bounds in MUN OS's docs/runtime.md; flatten or pack the data the game reads.",
                         str(refused.detail or ""))]
    return []


def check_saves(project: Project, mun_os: Path) -> List[MdkError]:
    """A declaration of directory saves, judged by the rule MUN OS reads a
    card's manifest with: the same function, so the two cannot disagree."""
    if project.saves is None:
        return []
    try:
        dirsaves.declared(project.saves, osrepo.mun_card(mun_os))
    except MdkError as refused:
        return [refused]
    return []


def check_shape(project: Project, mun_os: Path, snapshot: Optional[Path] = None
                ) -> Tuple[List[MdkError], List[MdkError], Optional[Dict[str, Any]]]:
    """The MUN Shape package the card will carry (MUN OS's docs/shape.md),
    judged by the checker a console reads it with: the same function, so the
    two cannot disagree. A package reaches the card only as card.shape names
    it: the card tool copies it to the content's mun-shape/, a name MUN keeps
    for it. Gives (errors, warnings, what a console would use).

    With `snapshot` (a path that does not exist yet), the package is first
    copied there by MUN OS's own staging, the files a card would take and no
    others, and that copy is what is judged: `mdk pack` then makes the card
    from it, so an edit to the folder meanwhile cannot reach the card."""
    errors: List[MdkError] = []
    warnings: List[MdkError] = []
    tools = osrepo.mun_card(mun_os)
    package = tools.shape.PACKAGE_DIR
    if project.content is not None and os.path.lexists(project.content / package):
        errors.append(MdkError("E-SHAPE", f"The content holds {package}/, the name MUN keeps for a card's Shape "
                               "package.", "Keep the package out of the content and name its folder with card.shape: "
                               "the card tool puts it there, checked."))
    folder = project.shape
    if folder is None:
        return errors, warnings, None
    named = project.card["shape"]
    if not project.profile["content"]:
        errors.append(MdkError("E-SHAPE", f"The profile {project.profile['profile']} has no content, and a Shape "
                               "package is part of a card's content.", "Use a profile with content, or leave out "
                               "card.shape."))
    try:
        found = os.lstat(folder)
    except (FileNotFoundError, NotADirectoryError):     # nothing there, or a file on the way to it
        found = None
    except OSError as exc:
        errors.append(MdkError("E-SHAPE", f"The folder card.shape names, {named}, cannot be read.",
                               "Check that the folder and the ones above it can be read.", str(exc)))
        return errors, warnings, None
    if found is None or not stat.S_ISDIR(found.st_mode):
        errors.append(MdkError("E-SHAPE", f"card.shape names {named}, which is not a folder.",
                               "Name the folder that holds shape.json; MUN OS's `mun-card shape init <folder>` "
                               "writes a template."))
        return errors, warnings, None
    if snapshot is not None:
        try:
            tools.shapetools.stage_package(folder, snapshot)
        except (OSError, tools.errors.CardError) as exc:
            errors.append(MdkError("E-SHAPE", f"The Shape package in {named} could not be copied to be packed: "
                                   f"{getattr(exc, 'message', None) or exc}.", "Check that its files can be read."))
            return errors, warnings, None
        folder = snapshot
    # Measured with the card's version, as the console's card service writes the package out.
    result = tools.shape.check_package(tools.source.DirectorySource(folder), version=project.card["version"])
    used = {"folder": named, "state": result.state,
            "format": result.shape.get("declared_format") if result.shape else None,
            "notes": [note.to_dict() for note in result.notes]}
    # A folder is the package itself, so its state is ready, partial or unused: "none" is a card's
    # (no mun-shape/ at all), and a folder without shape.json is unused, with the note that says so.
    if result.state != "ready":
        # What the console would drop, as MUN OS's card tool lists it when it refuses such a package.
        lost = "; ".join(f"[{note.code}] {note.where or note.block or 'the package'}" for note in result.notes
                         if note.level in ("unused", "dropped", "fallback"))
        how = "in part" if result.state == "partial" else "not at all"
        if project.card.get("shape_partial"):
            warnings.append(MdkError("W-SHAPE-PARTIAL", f"A console would use the Shape package in {named} {how}: "
                                     f"{lost}.", "card.shape_partial makes the card anyway: what is dropped comes "
                                     "from MUN's own look."))
        else:
            errors.append(MdkError("E-SHAPE", f"A console would use the Shape package in {named} {how}: {lost}.",
                                   "Fix what is listed (MUN OS's `mun-card shape check <folder>` says why each is "
                                   "dropped), or set card.shape_partial = true to make the card with what is used."))
    return errors, warnings, used


def check_menu(project: Project, mun_os: Path) -> Tuple[List[MdkError], List[menu.Option]]:
    """The game's menu, judged by the rule MUN OS reads a card's manifest
    with, and the options as that rule reads them (menu.declared)."""
    try:
        return [], menu.declared(project.menu, mun_os)
    except MdkError as refused:
        return [refused], []


def limits(profile: Dict[str, Any], entry: Dict[str, Any]) -> Dict[str, Any]:
    """What a console allows a session of `profile`, as its record has it
    (contracts/profiles/), and what the entry's copy leaves of the launch
    store: the one share of it known before the game runs. The store also
    holds the game's working directory and the saves being written (MUN OS's
    docs/runtime.md, "Bounds and their reasons"). Memory, tasks and /dev/shm
    are a console's own: nothing in mdk applies them, and `stage` says whose
    figures they are (an accepted profile's are MUN OS's, provisional there;
    a beta profile's are this devkit's reading)."""
    store = profile["launch_store_bytes"]
    said = {"entry_max_bytes": profile["entry_max_bytes"], "launch_store_bytes": store, **profile["limits"],
            "stage": profile["stage"]}
    if "size" in entry:
        said["launch_store_left_bytes"] = max(store - entry["size"], 0)
    return said


def check_front_display(project: Project, mun_os: Path) -> Tuple[List[MdkError], Optional[str]]:
    """The game's use of the front display, judged by the rule MUN OS reads
    a card's manifest with, and the API as that rule reads it
    (frontdisplay.declared)."""
    try:
        return [], frontdisplay.declared(project.front_display, mun_os)
    except MdkError as error:
        return [error], None


def saved_commands(path: Path) -> Tuple[List[List[str]], Optional[str]]:
    """The commands a COMMANDS_FILE holds and the SHA-256 of the program it
    names, None when it names none (as `mdk build` writes it): ([], None)
    for a file that is not there or not one."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        return [words for words in record["commands"] if isinstance(words, list)], record.get("program_sha256")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [], None


def check_saved_commands(project: Project, entry: Dict[str, Any]) -> Tuple[List[MdkError], List[MdkError]]:
    """The compile commands saved for the project's entry, judged for it
    (`entry` as check_entry describes it): (errors, warnings).

    Two places are read: beside the entry, where `build.sh --verify
    --copy-to` puts an engine built earlier with its commands (a game may
    keep its engine in a folder of build/ of its own), and the build folder,
    where `mdk build` writes those it saw the build print. Commands that
    name a program by its SHA-256 (engines/godot/template/commands.py) are
    judged only for that program: those naming the entry are taken first,
    wherever they are; then those naming none, as `mdk build` saves them;
    those naming another program are said, never counted."""
    places = list(dict.fromkeys((project.entry.parent / COMMANDS_FILE, project.output / COMMANDS_FILE)))
    found = [(place, *saved_commands(place)) for place in places]
    found = [(place, commands, program) for place, commands, program in found if commands]
    for wanted in (entry["sha256"], None):
        for _place, commands, program in found:
            if program == wanted:
                return check_build_commands(commands, entry.get("machine", "")), []
    if found:
        return [], [MdkError(
            "W-HARDEN-BUILD", "The compile commands saved are those of another program.",
            f"{', '.join(str(place) for place, _, _ in found)} "
            f"{'names' if len(found) == 1 else 'name'} a program with another SHA-256 than "
            f"{project.entry.name}. Copy the engine with its commands (build.sh --verify --copy-to), "
            "or build again with `mdk build`.")]
    return [], [MdkError(
        "W-HARDEN-BUILD", "The build's compile commands were not seen.",
        "Stack-clash protection leaves no mark in a program: mdk reads it from the commands "
        f"`mdk build` saw the build print ({COMMANDS_FILE} in build/), or from those an engine built "
        f"earlier brings ({COMMANDS_FILE} beside the entry). Build with `mdk build`, with a tool that "
        "prints them, or copy the engine with its commands (build.sh --verify --copy-to).")]


def check_project(project: Project, mun_os: Path, shape_snapshot: Optional[Path] = None) -> Dict[str, Any]:
    """Everything mdk checks for a project. Returns a report:
    {"ok", "errors", "warnings", "entry", "content", "card", "shape", "menu",
    "front_display", "limits"}.
    `shape_snapshot`: where to copy the Shape package to judge it (check_shape)."""
    validate = osrepo.mun_card(mun_os).validate
    errors: List[MdkError] = []
    warnings: List[MdkError] = []
    card = project.card
    if not validate.ID_PATTERN.fullmatch(card["id"]):
        errors.append(MdkError("E-CARD-ID", f"card.id {card['id']!r} is not valid.",
                               "3 to 64 characters: lowercase letters, digits, '.', '-' or '_', starting with a "
                               "letter or digit. Keep one id for every edition of the same game: it names the save."))
    # After v0.1.0-dev.5 MUN OS also bounds a version's length, under its own rule: asked here, so a
    # version this check passes is one the card is made with. Before, the pattern was the whole rule.
    carried = getattr(validate, "valid_version", None)
    if not validate.VERSION_PATTERN.fullmatch(card["version"]):
        errors.append(MdkError("E-CARD-VERSION", f"card.version {card['version']!r} is not valid.",
                               "Use up to four dot-separated numbers, for example 1.2.0."))
    elif carried is not None and not carried(card["version"]):
        errors.append(MdkError("E-CARD-VERSION", f"card.version has {len(card['version'])} characters: this MUN OS "
                               f"carries a version of up to {validate.VERSION_MAX_CHARS}.",
                               "Use a shorter one. A console refuses such a card whole and never shortens a "
                               "version: a save names the version it was written by."))
    if not card["title"].strip() or len(card["title"]) > validate.TITLE_MAX_CHARS:
        errors.append(MdkError("E-CARD-TITLE", "card.title is empty or longer than "
                               f"{validate.TITLE_MAX_CHARS} characters."))
    # A beta profile is one MUN OS does not have yet: that is said once, as a remark (below).
    if card["profile"] not in validate.PROFILES and project.profile["stage"] == "accepted":
        errors.append(MdkError("E-PROFILE", f"This MUN OS revision's validator does not know the profile "
                               f"{card['profile']!r}.", "It knows: " + ", ".join(validate.PROFILES) + "."))
    if project.profile["stage"] != "accepted":
        warnings.append(MdkError(
            "W-PROFILE-BETA", f"The profile {project.profile['profile']} is a beta: {project.profile['status']}.",
            "Use it to try a build early. What it promises may change, and no image of the game can be made for it "
            "until MUN OS has it."))
    errors += check_package_name(project, mun_os)
    errors += check_saves(project, mun_os)
    menu_errors, options = check_menu(project, mun_os)
    errors += menu_errors
    panel_errors, panel = check_front_display(project, mun_os)
    errors += panel_errors
    shape_errors, shape_warnings, shape = check_shape(project, mun_os, shape_snapshot)
    errors += shape_errors
    warnings += shape_warnings
    try:
        of_engine = new.ENGINES[new.engine_of(project.directory)].data
    except MdkError as unknown:          # which kind of project this is cannot be told: nothing passes on a guess
        errors.append(unknown)
        of_engine = None
    entry_errors, entry_warnings, entry = check_entry(project.entry, project.profile)
    errors += entry_errors
    warnings += entry_warnings
    if entry and not entry_errors:
        required = project.build.get("hardening") == "required"
        (errors if required else warnings).extend(check_hardening(project.entry.name, entry, required))
        if required:
            commands_errors, commands_warnings = check_saved_commands(project, entry)
            errors += commands_errors
            warnings += commands_warnings
    content: Dict[str, Any] = {}
    if project.content is not None:
        if not project.profile["content"]:
            errors.append(MdkError("E-CONTENT", f"The profile {project.profile['profile']} has no content: the "
                                   "console mounts none for it.",
                                   "Use a profile with content, or keep the data inside the entry."))
        content_errors, content_warnings, content = check_content(project.content, project.entry.name)
        errors += content_errors
        warnings += content_warnings
        # A game made with an engine has data only that engine can judge: the kind of project says which.
        if of_engine is not None and not content_errors:
            errors += of_engine(project.content)
        if not content_errors:
            errors += check_bounds(project.content, mun_os)
    size_mib = card.get("size_mib")
    if entry and isinstance(size_mib, int):
        need = entry.get("size", 0) + content.get("bytes", 0)
        # The file system's own structures and room for saves: a rough margin,
        # stated as such. The card tool has the last word.
        if need + 6 * MIB > size_mib * MIB:
            warnings.append(MdkError(
                "W-CARD-SIZE", f"The entry and content take {need / MIB:.1f} MiB of a {size_mib} MiB card.",
                "Leave room for the file system and the saves: raise card.size_mib, or leave it out and MUN OS's "
                "card tool chooses the size."))
    return {"ok": not errors, "errors": errors, "warnings": warnings, "entry": entry, "content": content, "card": card,
            "shape": shape, "menu": options, "front_display": panel, "limits": limits(project.profile, entry)}


def render(report: Dict[str, Any]) -> str:
    lines: List[str] = []
    entry = report.get("entry") or {}
    if entry:
        linkage = "static" if entry.get("static") else "needs " + (", ".join(entry.get("needed", [])) or "nothing")
        lines.append(f"entry    {Path(entry['file']).name}: {entry['size'] / MIB:.2f} MiB, {entry['machine']}, {linkage}"
                     + (f", glibc {entry['glibc']}" if entry.get("glibc") else ""))
        lines.append(f"         sha256 {entry['sha256']}")
        if entry.get("machine") == "aarch64" and "pie" in entry:
            words = {True: "yes", False: "NO", None: "cannot tell"}
            said = [f"{label.split(' (')[0]}: {words[ok]}" for label, ok, _ in hardening(entry)]
            lines.append("hardening " + "; ".join(said[:3]) + ";")
            lines.append("          " + "; ".join(said[3:]))
    content = report.get("content") or {}
    if content:
        lines.append(f"content  {content['files']} files, {content['bytes'] / MIB:.2f} MiB")
    if report.get("menu"):
        lines.append(f"menu     {menu.describe(report['menu'])}")
    if report.get("front_display"):
        lines.append(f"panel    {frontdisplay.describe(report['front_display'])}")
    shape = report.get("shape")
    if shape:
        lines.append(f"shape    {shape['folder']}: {shape['format'] or 'no format read'}, a console would use "
                     + {"ready": "all of it", "partial": "part of it", "unused": "none of it"}.get(shape["state"],
                                                                                                 "nothing"))
    bounds = report.get("limits")
    if bounds:
        store = f"launch store {bounds['launch_store_bytes'] // MIB} MiB"
        if "launch_store_left_bytes" in bounds:
            lines.append(f"limits   entry {entry['size'] / MIB:.2f} of {bounds['entry_max_bytes'] // MIB} MiB; {store}: "
                         f"{bounds['launch_store_left_bytes'] / MIB:.2f} MiB left once the entry is copied")
        else:
            lines.append(f"limits   entry of at most {bounds['entry_max_bytes'] // MIB} MiB; {store}")
        whose = "provisional in MUN OS" if bounds["stage"] == "accepted" else "this devkit's reading of a beta profile"
        lines.append(f"         memory {bounds['memory']}, tasks {bounds['tasks']}, /dev/shm {bounds['shm']}: {whose}, "
                     "not applied by mdk sim")
    for finding in report["warnings"] + report["errors"]:
        lines.append(finding.render())
    lines.append("check: " + ("passed" if report["ok"] else f"{len(report['errors'])} error(s)")
                 + (f", {len(report['warnings'])} warning(s)" if report["warnings"] else ""))
    return "\n".join(lines)
