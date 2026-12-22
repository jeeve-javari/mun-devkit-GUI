# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Make a project's game package, or its disk image, with MUN OS's own card
tool, and record what went into it.

mdk does not write a manifest or build a file system: `mun-card create` does,
with the validator the console runs, and `mun-card inspect` reads the result
back the way a console would. mdk adds the checks before, and a record after.

What it makes is the one the MUN OS in use reads: the game package
`build/NAME.mun` when its card tool writes them, the disk image
`build/NAME.img` otherwise (up to v0.1.0-dev.5). Either is made and read
back in a folder of its own beside the place it goes (`build/.mdk-pack-*`,
on the same file system), and put there, with its record
(`build/NAME.card.json`), only once it is the card that was checked: a pack
that is refused or fails leaves the last one and its record as they were."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess  # nosec B404: runs MUN OS's card tool from the pinned checkout
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, TextIO

from . import __version__, checks, frontdisplay, menu, osrepo
from .errors import MdkError
from .project import Project


# How a pack ended, for a tool that goes on from it (`mdk pack --json`, on standard output). "made": the
# package and its record are in place, and the answer names both with the SHA-256 of each file's bytes.
# "failed": nothing was put in place, and `error` says why, with mdk's code. mdk gives these two. A tool
# around mdk that decides to run no pack at all (a project with no console build yet) says "skipped" in the
# same format, so that what reads the answer tells the three apart without reading sentences. A tool takes a
# package only from a command that ended with status 0 and answered "made" in full: no answer, or any
# other, is no package.
RESULT_FORMAT = "mdk-pack-result/1"


def answer(stream: TextIO, result: Dict[str, Any]) -> None:
    """Write `result` to `stream` as the one JSON object of the answer."""
    stream.write(json.dumps({"format": RESULT_FORMAT, **result}, indent=2, ensure_ascii=False) + "\n")
    stream.flush()


def _record_bytes(record: Dict[str, Any]) -> bytes:
    """The record as it is written to its file: the one serialisation the
    file and the answer's digest of it (made()) are both made from."""
    return (json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def made(project: Project, record: Dict[str, Any]) -> Dict[str, Any]:
    """The answer of a pack that put `record` and its package in place: where
    they are, their names, and the SHA-256 of each as this pack wrote it.
    The package's is the record's own, which the pack held to the file's
    bytes. The record's is of the bytes this pack serialised, never of the
    file read again: were it edited or unreadable after it was put in
    place, a reader that checks the digest must see that the record it
    opens is not the one this run wrote."""
    record_path = project.output / f"{project.name}.card.json"
    result = {"outcome": "made", "directory": str(project.output), "package": record["image"],
              "package_sha256": record["image_sha256"], "package_bytes": record["image_bytes"],
              "record": record_path.name, "record_sha256": hashlib.sha256(_record_bytes(record)).hexdigest(),
              "card": {key: record["card"][key] for key in ("id", "title", "version")}}
    if "edition" in record:
        result["edition"] = record["edition"]
    return result


def pack(project: Project, mun_os: Path) -> Dict[str, Any]:
    if project.shape is None:
        return _pack(project, mun_os, None)
    # The Shape package is judged and packed from one private copy (checks.check_shape), gone with the pack.
    with tempfile.TemporaryDirectory(prefix="mdk-shape-") as private:
        return _pack(project, mun_os, Path(private) / "shape")


def _pack(project: Project, mun_os: Path, snapshot: Optional[Path]) -> Dict[str, Any]:
    report = checks.check_project(project, mun_os, snapshot)
    print(checks.render(report))
    if not report["ok"]:
        raise MdkError("E-CHECK", "The game's image was not made: the build does not pass mdk's checks.",
                       "Fix the errors above and run `mdk pack` again.")
    if project.profile["stage"] != "accepted":
        raise MdkError("E-PROFILE-BETA", f"No image of the game can be made for the profile {project.profile['profile']}: "
                       f"{project.profile['status']}.",
                       "Build, check and simulate against it meanwhile; the image comes once MUN OS has the profile.")
    target = checks.output_file(project, mun_os)
    record_path = project.output / f"{project.name}.card.json"
    work = Path(tempfile.mkdtemp(prefix=".mdk-pack-", dir=str(project.output_folder())))
    aside = work / "earlier"
    try:
        superseded = _superseded(record_path, target)
        made = work / target.name
        record = _create(project, mun_os, report, made, snapshot)
        written = work / record_path.name
        written.write_bytes(_record_bytes(record))
        _put_in_place(made, written, target, record_path, aside)
    finally:
        # Gone with the pack, unless it holds the earlier disk: one that could not be put back (the error
        # says so) or not removed once the new pair was in place (the W-CARD-CLEANUP remark says so).
        if not os.path.lexists(aside):
            shutil.rmtree(work, ignore_errors=True)
    if superseded is not None:
        _drop_superseded(superseded)
    print(f"{'package' if target.suffix == '.mun' else 'card':<8} {target}")
    print(f"         sha256 {record['image_sha256']}")
    print(f"         a console reads it as: {record['card']['title']} ({record['card']['id']}) "
          f"v{record['card']['version']}, {record['card']['profile']}, entry {record['card']['entry']}")
    if record["card"].get("menu"):
        print(f"         menu: {menu.describe(record['card']['menu'])}")
    if record["card"].get("front_display"):
        print(f"         panel: {frontdisplay.describe(record['card']['front_display'])}")
    if "edition" in record:
        print(f"         edition {record['edition']}")
    if "shape" in record:
        print(f"         Shape {record['shape'].get('format')}, {record['shape']['state']}")
    print(f"record   {record_path}")
    return record


class _EarlierPack(NamedTuple):
    """The earlier pack's file of the other kind, as it was found: where it
    is, what the file system said of it then, and the SHA-256 its record
    gives, which its bytes had."""
    path: Path
    info: os.stat_result
    digest: str


# A record is a few kilobytes; one longer than this is not one mdk wrote.
_RECORD_MAX_BYTES = 1024 * 1024


def _superseded(record_path: Path, target: Path) -> Optional[_EarlierPack]:
    """The earlier pack's file when it is of the other kind than `target`:
    the disk image `NAME.img` a MUN OS without game packages made, before a
    `NAME.mun`, or back. Taken only when the earlier record, a regular file
    read as it is (never followed through a link, never waited on as a
    pipe), names it and gives the SHA-256 its bytes have, and when it is a
    regular file. Evidence that cannot be read with certainty (no record,
    one too long, not JSON, nested deeper than Python reads, naming another
    file; a file that is a link or has other bytes) removes nothing."""
    path = target.with_suffix(".img" if target.suffix == ".mun" else ".mun")
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            return None
        descriptor = os.open(record_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            text = stream.read(_RECORD_MAX_BYTES + 1)
        if len(text) > _RECORD_MAX_BYTES:
            return None
        earlier = json.loads(text.decode("utf-8"))
        if not isinstance(earlier, dict) or earlier.get("image") != path.name:
            return None
        digest = earlier.get("image_sha256")
        if not isinstance(digest, str) or checks.sha256_file(path) != digest:
            return None
    except (OSError, ValueError, RecursionError):
        return None
    return _EarlierPack(path, info, digest)


def _unchanged(earlier: _EarlierPack, now: os.stat_result) -> bool:
    """Whether `now` describes the very file `earlier` was found as: a
    regular file, the same one on the same file system, of the same size
    and last written at the same time."""
    return (stat.S_ISREG(now.st_mode) and os.path.samestat(earlier.info, now)
            and earlier.info.st_size == now.st_size and earlier.info.st_mtime_ns == now.st_mtime_ns)


def _drop_superseded(earlier: _EarlierPack) -> None:
    """Remove the earlier pack's file of the other kind once the new image
    and its record are in place, only if it is still the file that was
    found. Its name is never removed on the strength of an earlier look:
    the file is first moved, under its own name, into a folder of its own
    beside it (`build/.mdk-previous-*`, which no pack empties), and looked at
    there again (the same file, size and time, and the SHA-256 its record
    gives). Only then is it removed. A file that changed, was replaced or
    became a link meanwhile is put back under its name, as a new link to it
    that never replaces whatever has taken that name since; if that cannot
    be done (the name is taken, or the file system has no such links), it
    stays in that folder. Cleanup only: what it cannot finish is a warning
    (W-CARD-CLEANUP) that says where the file is. Writes through a file
    already open elsewhere are not seen: two writers at once are not
    provided for."""
    path = earlier.path
    try:
        if not _unchanged(earlier, path.lstat()):
            return
        folder = Path(tempfile.mkdtemp(prefix=".mdk-previous-", dir=str(path.parent)))
    except FileNotFoundError:
        return
    except OSError as exc:
        _not_removed(path, exc, path)
        return
    held = folder / path.name
    try:
        path.rename(held)
    except OSError as exc:
        _remove_empty(folder)
        if not isinstance(exc, FileNotFoundError):
            _not_removed(path, exc, path)
        return
    try:
        same = (_unchanged(earlier, held.lstat()) and checks.sha256_file(held) == earlier.digest
                and _unchanged(earlier, held.lstat()))
    except OSError:
        same = False
    if same:
        try:
            held.unlink()
        except OSError as exc:
            _not_removed(path, exc, held)
            return
        _remove_empty(folder)
        print(f"removed  {path} (the previous pack's, made with another MUN OS revision)")
        return
    try:
        os.link(held, path, follow_symlinks=False)
        held.unlink()
    except (OSError, NotImplementedError) as exc:
        print(MdkError("W-CARD-CLEANUP", f"The new image and its record are in place. The previous pack's {path.name} "
                       f"changed while the pack ran, so it was kept, and it could not be put back at {path} "
                       f"({getattr(exc, 'strerror', None) or exc}): it is at {held}.",
                       "Look at it before you delete it or move it back: the record names the new image.").render(),
              file=sys.stderr)
        return
    _remove_empty(folder)


def _not_removed(path: Path, exc: OSError, where: Path) -> None:
    print(MdkError("W-CARD-CLEANUP", f"The new image and its record are in place; the previous pack's {path.name} "
                   f"could not be removed ({exc.strerror or exc}) and is at {where}.",
                   "Delete it once you no longer need it: the record names the new image.").render(),
          file=sys.stderr)


def _remove_empty(folder: Path) -> None:
    try:
        folder.rmdir()      # only ever an empty folder: anything in it stays, and so does the folder
    except OSError:
        pass


def _put_in_place(made: Path, written: Path, image: Path, record: Path, aside: Path) -> None:
    """Put a checked disk, then its record, where the last ones are. The
    earlier disk is moved aside first and brought back if the record cannot
    follow. Only a regular file at the disk path is taken for an earlier
    disk: anything else there (a folder, a link, whatever it names) is
    refused before anything moves, and left as it is. Once both are in place
    the pack stands: an earlier disk that cannot then be removed is left
    where it was moved, and a warning (W-CARD-CLEANUP) says where. Two moves
    are not one: a computer that stops between them leaves the new disk
    beside the earlier record, which names another image_sha256; and two
    packs of one project at once are not provided for."""
    moved = placed = False
    try:
        if _earlier_disk(image):
            image.replace(aside)
            moved = True
        made.replace(image)
        placed = True
        written.replace(record)
    except OSError as exc:
        try:
            if moved:
                aside.replace(image)
            elif placed:
                image.unlink()
        except OSError as again:
            where = f"the earlier image is in {aside}" if moved else f"the new image is at {image} with no record"
            raise MdkError("E-CARD-WRITE", f"The image was made and checked, and could not be put in place with its "
                           f"record ({exc.strerror or exc}); undoing that failed too ({again.strerror or again}): "
                           f"{where}.", "Put it back by hand, or remove it, then run `mdk pack` again.") from exc
        raise MdkError("E-CARD-WRITE", f"The image was made and checked, and could not be put in place with its "
                       f"record ({exc.strerror or exc}). The last image and its record are as they were.",
                       f"Check that {image.parent} can be written to, then run `mdk pack` again.") from exc
    if moved:
        _drop_earlier(aside)


def _drop_earlier(aside: Path) -> None:
    """Remove the earlier disk once the new one and its record are both in
    place. This is only cleanup: a failure undoes nothing and is not an
    error. It is said on standard error (W-CARD-CLEANUP) with where that
    disk is, and pack() keeps its folder for it."""
    try:
        aside.unlink(missing_ok=True)
    except OSError as exc:
        print(MdkError("W-CARD-CLEANUP", f"The new image and its record are in place; the previous image could not "
                       f"be removed ({exc.strerror or exc}) and is at {aside}.",
                       "Delete it, with the folder that holds it, once you no longer need it.").render(),
              file=sys.stderr)


def _earlier_disk(image: Path) -> bool:
    """Whether an earlier disk is at `image`: a regular file is one, and
    nothing there is none. Anything else (a folder, a link, whatever it
    names) is not a disk a pack made, and is refused (E-CARD-WRITE) so that
    the caller moves nothing. An error reading the path is the caller's
    OSError."""
    try:
        previous = image.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(previous.st_mode):
        raise MdkError("E-CARD-WRITE", f"The image's path {image} holds something other than a file (such as a "
                       "folder or a link); mdk does not replace it.",
                       f"Move or rename {image.name} in {image.parent}, then run `mdk pack` again: the image "
                       "always goes to build/, named after the project.")
    return True


def _create(project: Project, mun_os: Path, report: Dict[str, Any], image: Path,
            snapshot: Optional[Path]) -> Dict[str, Any]:
    """Make the disk at `image` with MUN OS's card tool, read it back with
    its inspection, and give the record of what a console reads there.
    `snapshot`: the checked copy of the Shape package, or None."""
    tool = osrepo.card_tool(mun_os)
    card = project.card
    command = tool + ["create", str(image), "--variant", project.profile["card_variant"],
                      "--game", str(project.entry), f"--title={card['title']}", f"--id={card['id']}",
                      f"--version={card['version']}", "--force"]       # =VALUE: a title may start with '-'
    if project.content is not None:
        command += ["--content", str(project.content)]
    if "size_mib" in card:                        # a whole number, checked when the project was read
        command += ["--size", str(card["size_mib"])]
    if project.saves is not None:                 # checked above, by MUN OS's own rule
        command += [f"--saves-directory={project.saves['directory']}", f"--saves-max-bytes={project.saves['max_bytes']}"]
        command += [f"--saves-unit={unit}:{check}" for unit, check in zip(project.saves["units"], project.saves["checks"])]
    for option in ("cover", "accent", "background"):
        if card.get(option):
            value = str(project.path(card[option])) if option == "cover" else card[option]
            command.append(f"--{option}={value}")
    command += menu.create_options(report["menu"])     # checked above, by MUN OS's own rule, and in its order
    command += frontdisplay.create_options(report["front_display"])    # checked above, by the same
    if snapshot is not None:                      # the copy checked above, by MUN OS's own rule
        command.append(f"--shape={snapshot}")
        if card.get("shape_partial"):
            command.append("--shape-partial")
    created = subprocess.run(  # nosec B603: this Python and the pinned card tool, no shell; values go as --name=VALUE or absolute paths
        command, capture_output=True, text=True, check=False)
    print(created.stdout, end="")
    if created.returncode != 0:
        raise MdkError("E-CARD-TOOL", "MUN OS's card tool refused to make the game's image.",
                       "Its message is above; the codes are listed in MUN OS's docs/game-cards.md.",
                       (created.stderr or created.stdout).strip())
    seen = _read_back(tool, image, osrepo.tells_editions(mun_os))
    _is_the_game_asked_for(project, seen["card"], _files_on(tool, image), report["entry"]["sha256"], report["menu"],
                           panel=report["front_display"])
    tool_line = next((line.strip() for line in created.stdout.splitlines() if line.strip().startswith("mke2fs:")), "")
    record = {
        "format": "mdk-card-record/1",
        "image": image.name,
        "image_sha256": seen["sha256"],           # the bytes' own: the read-back was held to it
        "image_bytes": image.stat().st_size,
        "card": {key: seen["card"].get(key) for key in ("id", "title", "version", "kind", "arch", "profile", "entry",
                                                         "access", "naming")},
        "entry_sha256": report["entry"]["sha256"],
        "entry_bytes": report["entry"]["size"],
        "entry_needs": report["entry"]["needed"],
        "content": report["content"],
        "tools": {"mdk": __version__, "mun_os": osrepo.identity(mun_os), "mke2fs": tool_line.replace("mke2fs: ", "")},
    }
    if report["menu"]:                            # the menu, as a console reads it from the card (checked above)
        record["card"]["menu"] = seen["card"]["menu"]
    if report["front_display"]:                   # the front display's API, as a console reads it (checked above)
        record["card"]["front_display"] = seen["card"]["front_display"]
    if seen["card"].get("saves_directory"):       # directory saves, as a console reads them from the card
        record["saves"] = {key: seen["card"].get("saves_" + key) for key in ("directory", "units", "checks", "max_bytes")}
    # The content's own name, the same wherever the game is kept (MUN OS's docs/library.md). A MUN OS that
    # does not tell editions yet says nothing of it, and neither does the record.
    if "edition" in seen:                         # 64 hexadecimal digits (_read_back)
        record["edition"] = seen["edition"]
    if snapshot is not None:
        # The package as a console reads it from the card itself, which must be what was checked: in
        # what a console would use of it, and file by file.
        on_card = seen.get("shape") or {"state": "none"}
        if on_card.get("state") != report["shape"]["state"]:
            raise MdkError("E-SHAPE", f"The Shape package reads from the card as {on_card.get('state')}, and its folder "
                           f"was checked as {report['shape']['state']}: the card does not carry what was checked.",
                           "Run `mdk pack` again; MUN OS's `mun-card shape check` on the image says what it finds.")
        _holds_as_checked(osrepo.mun_card(mun_os), image, seen["card"]["root"], snapshot)
        record["shape"] = on_card
    return record


_SHA256 = re.compile(r"[0-9a-f]{64}")


def _read_back(tool: List[str], image: Path, with_edition: bool) -> Dict[str, Any]:
    """What MUN OS's card tool reads from the image it made (`inspect
    --json`), once that answer can be relied on. The record is written from
    it, so each part the record takes is held to what the tool promises
    before anything is put in place:

    - the inspection ended well and answered an object in which the image is
      valid, was not written to while it was read, and has a card;
    - the SHA-256 it gives is the SHA-256 of the file's bytes, read again
      here: the record names the package by it;
    - the edition is 64 hexadecimal digits, and is there whenever the tool
      gives editions (`with_edition`). A MUN OS that gives none
      (v0.1.0-dev.5) says nothing of it, and neither does the record. The
      edition itself is MUN OS's to compute: none is computed here.

    An answer that falls short is the tool's fault or the file's, never a
    package: E-CARD-TOOL, or E-CARD-INVALID when the tool itself says a
    console would refuse the image."""
    inspected = subprocess.run(  # nosec B603: this Python and the checkout's card tool, no shell, on the image just made
        tool + ["inspect", str(image), "--json"], capture_output=True, text=True, check=False)
    try:
        seen = json.loads(inspected.stdout)
    except (ValueError, RecursionError):
        seen = None
    if not isinstance(seen, dict):
        raise MdkError("E-CARD-TOOL", "The card tool's inspection of the new card could not be read.",
                       detail=(inspected.stderr or inspected.stdout).strip())
    if seen.get("valid") is False:
        error = seen.get("error")
        error = error if isinstance(error, dict) else {}
        raise MdkError("E-CARD-INVALID", f"The card was made, and a console would refuse it: [{error.get('code')}] "
                       f"{error.get('message')}.", "See MUN OS's docs/game-cards.md for that code.",
                       str(error.get("detail") or ""))
    faults = []
    if inspected.returncode != 0:
        faults.append(f"it ended with status {inspected.returncode}")
    if seen.get("valid") is not True:
        faults.append(f"valid is {seen.get('valid')!r}")
    if not isinstance(seen.get("card"), dict):
        faults.append("it describes no card")
    if not isinstance(seen.get("sha256"), str) or not _SHA256.fullmatch(seen["sha256"]):
        faults.append("it gives no SHA-256 of the image")
    if seen.get("shape") is not None and not isinstance(seen["shape"], dict):
        faults.append("its account of the Shape package is not one")
    if "edition" in seen or with_edition:
        if "edition" not in seen:
            faults.append("it gives no edition, which this MUN OS gives every card")
        elif not isinstance(seen["edition"], str) or not _SHA256.fullmatch(seen["edition"]):
            faults.append(f"the edition it gives is not one ({seen['edition']!r})")
    if faults:
        raise MdkError("E-CARD-TOOL", "The card tool's inspection of the new card cannot be relied on: "
                       + "; ".join(faults) + ".",
                       "Nothing was put in place: the last image and its record are as they were. The MUN OS tools "
                       "in use read it (`mdk doctor` names their revision): please report it.",
                       inspected.stderr.strip())
    if seen.get("unchanged") is not True:
        raise MdkError("E-CARD-INVALID", "The card changed while MUN OS's card tool was reading it back, so what it "
                       "read is not known to be what the card holds.", "Run `mdk pack` again, with nothing else "
                       "writing in the build folder.")
    held = checks.sha256_file(image)
    if seen["sha256"] != held:
        raise MdkError("E-CARD-INVALID", f"MUN OS's card tool read the new card as {seen['sha256']}, and the file "
                       f"holds {held}: what it read is not known to be what the card holds.",
                       "Nothing was put in place. Run `mdk pack` again, with nothing else writing in the build folder.")
    return seen


def _files_on(tool, image: Path) -> Dict[str, str]:
    """Every regular file on the image by its path, with its SHA-256, as
    MUN OS's card tool reads them (`hash --files`)."""
    listed = subprocess.run(  # nosec B603: this Python and the pinned checkout's card tool, no shell, on the image just made
        tool + ["hash", str(image), "--files"], capture_output=True, text=True, check=False)
    if listed.returncode != 0:
        raise MdkError("E-CARD-TOOL", "MUN OS's card tool could not list the files of the image it made.",
                       "Nothing was put in place. Run `mdk pack` again; if it says so again, please report it.",
                       (listed.stderr or listed.stdout).strip())
    return {path: digest for digest, _, path in (line.partition("  ") for line in listed.stdout.splitlines()) if path}


def _is_the_game_asked_for(project: Project, card: Dict[str, Any], files: Dict[str, str], entry_sha256: str,
                           options: List[menu.Option], *, panel: Optional[str] = None) -> None:
    """The image as a console reads it, against what the card tool was asked
    to make: a game (`kind` "game", runnable) with the project's identity,
    version and exact profile, whose entry is the build that was checked,
    byte for byte, and whose menu is the project's `options`, in their order
    (none: a MUN OS that predates the menu reports no `menu` at all) and
    whose front display is the API the project declares (`panel`; none
    declared, none read). Where
    the tool puts the entry is its own rule; that the file there is this
    build is the devkit's to check. A tool that made
    something else (a test card, which a console describes and never runs)
    still made a valid image, which no other check here refuses: it is
    refused before anything is put in place."""
    wanted = {"kind": "game", "runnable": True, "id": project.card["id"], "title": project.card["title"],
              "version": project.card["version"], "profile": project.profile["profile"]}
    differ = [f"{key} is {card.get(key)!r}, not {value!r}" for key, value in wanted.items() if card.get(key) != value]
    if (card.get("menu") or []) != options:
        differ.append(f"its menu is {card.get('menu')!r}, not {options!r}")
    if card.get("front_display") != panel:
        differ.append(f"its front display is {card.get('front_display')!r}, not {panel!r}")
    entry = card.get("entry")
    if not isinstance(entry, str) or files.get(entry) != entry_sha256:
        differ.append(f"its entry ({entry!r}) is not the build that was checked")
    if differ:
        raise MdkError("E-CARD-INVALID", "The image was made, and a console would read it as something other than "
                       "the game asked for: " + "; ".join(differ) + ".",
                       "Nothing was put in place: the last image and its record are as they were. The MUN OS tools "
                       "in use made it (`mdk doctor` names their revision): please report it.")


def _holds_as_checked(tools, image: Path, root: str, snapshot: Path) -> None:
    """The card's package, against the copy that was checked and handed to
    the card tool: the same files and folders, each file the same bytes. The
    package is read off the card in one pass, with the debugfs MUN OS's tools
    use (`rdump`), rather than a reader started for every file."""
    package = tools.shape.PACKAGE_DIR
    with tempfile.TemporaryDirectory(prefix="mdk-readback-") as held:
        subprocess.run(  # nosec B603: the debugfs MUN OS's tools use, no shell, reading the image just made
            [tools.image.find_tool("debugfs"), "-R", f'rdump "/{root.strip("/")}/{package}" "{held}"', str(image)],
            capture_output=True, check=False)
        on_card = _inventory(Path(held) / package)
    checked = _inventory(snapshot)
    differ = sorted(name for name in set(on_card) | set(checked) if on_card.get(name) != checked.get(name))
    if differ:
        raise MdkError("E-SHAPE", "The Shape package on the card is not the copy that was checked: "
                       + ", ".join(differ[:8]) + (f" and {len(differ) - 8} more" if len(differ) > 8 else "") + ".",
                       "Nothing was put in place. Run `mdk pack` again; if it says so again, please report it.")


def _inventory(folder: Path) -> Dict[str, str]:
    """Every entry under `folder` by its path inside it: a file by its
    SHA-256, a folder as such, anything else (a link) as neither. Links are
    never followed. Nothing at all when there is no folder."""
    found: Dict[str, str] = {}
    for top, folders, files in os.walk(folder):
        for name in folders + files:
            path = Path(top) / name
            kind = os.lstat(path).st_mode
            found[path.relative_to(folder).as_posix()] = (
                "folder" if stat.S_ISDIR(kind) else
                hashlib.sha256(path.read_bytes()).hexdigest() if stat.S_ISREG(kind) else "not a file")
    return found
