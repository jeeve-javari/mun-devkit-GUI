# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Directory saves in a simulated session: the game's own files, given back
before it starts and copied once when the session is over.

What this reproduces of a console (MUN OS's docs/saves.md): the save on the
card as the console writes and reads it, judged by MUN OS's own rules, which
are imported and never restated here; the restore before the game runs; the
last capture, taken once every process of the game has ended, with the
console's rules for a unit that is missing, incomplete or new.

What it does not: a console also copies the directory *during* a session,
at each instant it can show to be a save point (the game frozen, no file
open for writing). Nothing of that is simulated, so a session here says
nothing about what a console would hold if the game were cut short: by a
power cut, by the card being taken out, or by a save point that a console
would have refused. `LIMITS` is that sentence, said before every session
and kept in its record."""

import base64
import fnmatch
import hashlib
import os
import stat
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .errors import MdkError

MODE = "final-capture"
LIMITS = ("directory saves: the game's files are given back before it starts and copied once, when every process "
          "of the game has ended. The copies a console also makes during a session are not simulated: this run "
          "says nothing about a power cut, a card taken out or a save point in the middle of play.")
# What the single-object save service is asked with. A directory-save game is given no such service, so a run
# that names one of these would be a session no console has.
SERVICE_STATES = ("saving", "saved")
SERVICE_VARIABLES = ("MUN_SAVE_FILE", "MUN_SAVE_SOCKET")


def declared(saves: Optional[Dict[str, Any]], mun_card) -> Optional[Dict[str, Any]]:
    """A project's `[saves]` as MUN OS names its parts on a card, judged by
    the rule MUN OS reads a manifest with: the same function, so the two
    cannot disagree. None for a project that declares none.

    That function has no public name in MUN OS yet. This is the only place
    that calls it."""
    if saves is None:
        return None
    try:
        directory, units, checks, max_bytes = mun_card.validate._directory_saves(dict(saves), "game")
    except mun_card.errors.CardError as refused:
        said = refused.to_dict()
        raise MdkError("E-SAVES", f"[saves] is not a declaration of directory saves a console accepts: "
                       f"[{said.get('code')}] {said.get('message')}.",
                       "directory, units, checks and max_bytes go together: a folder under the game's home, up to "
                       f"{mun_card.validate.MAX_SAVE_UNITS} file name patterns, one check for each ("
                       f"{', '.join(mun_card.validate.SAVE_CHECKS)}) and a bound from 1024 to "
                       f"{mun_card.validate.DIRECTORY_SAVES_MAX_BYTES} bytes. See MUN OS's docs/saves.md.",
                       str(said.get("detail") or ""))
    return {"saves_directory": directory, "saves_units": units, "saves_checks": checks, "saves_max_bytes": max_bytes}


def refuse_options(stop_when: Optional[str], faults: Dict[str, Any], extra_env: Dict[str, str]) -> None:
    """Refuse what belongs to the save service of a single-object game, or
    would move the session's home from under the directory. `faults` is what
    was asked of that service, by the option that asked it."""
    asked = [f"--stop-when {stop_when}"] if stop_when in SERVICE_STATES else []
    asked += [option for option, value in faults.items() if value]
    asked += [f"--env {name}=..." for name in (*SERVICE_VARIABLES, "HOME") if name in extra_env]
    if asked:
        raise MdkError("E-SIM-SAVES", f"{', '.join(asked)}: not for a game that declares directory saves ([saves]).",
                       "Such a game is given no save file and no save service, and its saves are the files in "
                       "its own home: there is no save request to wait for, delay or fail. --stop-when ready, "
                       "--stop-after and --timeout end a session of this kind.")


class DirectorySaves:
    """One session's directory saves against a simulated card (sim.SimCard
    made with the card's declaration)."""

    def __init__(self, card, log: Callable[[str], None]):
        self.card, self.rules, self.log = card, card.rules, log
        self.patterns = list(zip(card.info["saves_units"], card.info["saves_checks"]))
        self.max_bytes = int(card.info["saves_max_bytes"])
        self.held: Dict[str, bytes] = {}        # what the card holds, unit by unit: restored, or written last
        self.dir_fd: Optional[int] = None
        self.home: Optional[Path] = None

    def check_of(self, name: str) -> Optional[str]:
        """The check of a file name that is a unit, or None."""
        return next((check for pattern, check in self.patterns if fnmatch.fnmatchcase(name, pattern)), None)

    # -- before the game runs ---------------------------------------------
    def prepare(self, home: Path) -> Dict[str, Any]:
        """Make the directory in the session's home and write into it the
        units of the save the card offers. Anything wrong with that save
        refuses the whole of it: the game then starts with an empty directory."""
        self.home = home
        directory = home / self.card.info["saves_directory"]
        directory.mkdir(parents=True, mode=0o700)
        self.dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        outcome, data = self.card.offered()
        if outcome.get("present") and not outcome.get("copied"):
            error = outcome.get("error", {})
            return {"state": "damaged", "code": error.get("code"), "detail": error.get("detail") or error.get("message")}
        if data is None:
            return {"state": "none"}
        files = self._units_of(data)
        for name, content in sorted(files.items()):
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=self.dir_fd)
            try:
                _write_all(fd, content)
            finally:
                os.close(fd)
        self.held = files
        return {"state": "recovered" if outcome.get("recovered") else "restored", "units": sorted(files)}

    def _units_of(self, envelope: bytes) -> Dict[str, bytes]:
        """The units of an envelope the card has already judged whole (SimCard.offered)."""
        document = self.rules.parse_envelope(envelope)
        return {entry["path"]: base64.b64decode(entry["data"]) for entry in document["payload"]["files"]}

    # -- once the session is over -----------------------------------------
    def capture(self, session: str) -> Dict[str, Any]:
        """Copy the directory to the card by the console's rules for its last
        capture. Call only when no process of the game is left: nothing here
        can tell a file that is still being written from one that is done."""
        try:
            found, outside, over = self._read_units()
        except OSError as exc:
            return self._not_saved("save_failed", f"the save directory could not be read: {exc.strerror or exc}")
        if over:
            return self._not_saved("save_too_large", f"the save units exceed {self.max_bytes} bytes or "
                                   f"{self.rules.FILES_PAYLOAD_MAX_FILES} files", outside=outside)
        inflating = sum(1 for name in found if self.check_of(name) in self.rules.INFLATING_CHECKS)
        share = self.rules.inflate_share(self.rules.inflate_limit(self.max_bytes), inflating)
        snapshot: Dict[str, bytes] = {}
        carried: List[Dict[str, str]] = []
        left_out: List[Dict[str, str]] = []
        torn: List[str] = []
        for name, content in found.items():
            problem = "not a regular file of its own" if content is None else \
                self.rules.unit_check(self.check_of(name) or "any", content, share)
            if content is not None and problem is None:
                snapshot[name] = content
            elif name in self.held:
                snapshot[name] = self.held[name]
                torn.append(name)
                carried.append({"unit": name, "reason": problem})
            else:
                left_out.append({"unit": name, "reason": problem})
        for name in sorted(set(self.held).difference(found)):
            snapshot[name] = self.held[name]        # a unit the game removed stays on the card
            carried.append({"unit": name, "reason": "absent from the directory"})
        said = {"carried": carried, "left_out": left_out, "outside": outside}
        if sum(len(content) for content in snapshot.values()) > self.max_bytes \
                or len(snapshot) > self.rules.FILES_PAYLOAD_MAX_FILES:
            return self._not_saved("save_too_large", "with the units kept from the card, the save exceeds "
                                   f"{self.max_bytes} bytes or {self.rules.FILES_PAYLOAD_MAX_FILES} files", **said)
        if not snapshot and not self.held:
            return {"state": "nothing", "units": [], **said}         # an empty save is never made
        if snapshot == self.held:
            return {"state": "unchanged", "units": sorted(snapshot), **said}
        payload = {"captured_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "files": [{"path": name, "size": len(content), "sha256": hashlib.sha256(content).hexdigest(),
                              "data": base64.b64encode(content).decode("ascii")}
                             for name, content in sorted(snapshot.items())],
                   "carried": sorted(torn)}
        written = self.card.write(session, self.rules.DIRECTORY_SAVE_SCHEMA, payload, kind="files")
        if not written["ok"]:
            error = written["error"]
            detail = error.get("detail") or error["message"]
            if error["code"] == "save_unconfirmed":
                return self._unconfirmed(detail, **said)
            return self._not_saved(error["code"], detail, **said)
        # Read back as the next session will be given it: said saved only when that is these bytes.
        try:
            outcome, back = self.card.offered()
            if back is None or outcome.get("recovered") or self._units_of(back) != snapshot:
                return self._unconfirmed("the save does not read back as written", **said)
        except (OSError, ValueError, RecursionError) as exc:
            return self._unconfirmed(f"the save could not be read back: {exc}", **said)
        self.held = snapshot
        return {"state": "saved", "units": sorted(snapshot), "bytes": written["bytes"], **said}

    @staticmethod
    def _unconfirmed(detail: str, **said) -> Dict[str, Any]:
        return {"state": "unconfirmed", "error": {"code": "save_unconfirmed", "detail": detail}, **said}

    def _not_saved(self, code: str, detail: str, **said) -> Dict[str, Any]:
        return {"state": "not_saved", "error": {"code": code, "detail": detail}, "units": sorted(self.held),
                "carried": [], "left_out": [], "outside": [], **said}

    def _verify_directory(self) -> None:
        """Reject files from a directory the game renamed or replaced, including through a parent."""
        if self.home is None or self.dir_fd is None:
            raise OSError("the session had no save directory")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        current = os.open(self.home, flags)
        try:
            for part in self.card.info["saves_directory"].split("/"):
                child = os.open(part, flags, dir_fd=current)
                os.close(current)
                current = child
            if not os.path.samestat(os.fstat(current), os.fstat(self.dir_fd)):
                raise OSError("the save directory was replaced")
        finally:
            os.close(current)

    def _read_units(self) -> Tuple[Dict[str, Optional[bytes]], List[str], bool]:
        """Every unit's bytes (None for one that is not a regular file with
        one link, or cannot be opened), the other names in the directory, and
        whether the units are more or larger than a save may be."""
        if self.dir_fd is None:
            raise OSError("the session had no save directory")
        self._verify_directory()
        # Listed through a descriptor opened for this listing, of the directory made at the start: the
        # game may have put a link or another folder under that name since, and neither is read.
        listing = os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=self.dir_fd)
        try:
            names = sorted(os.listdir(listing))
        finally:
            os.close(listing)
        found: Dict[str, Optional[bytes]] = {}
        outside: List[str] = []
        total = 0
        for name in names:
            if self.check_of(name) is None:
                outside.append(name)
                continue
            if len(found) >= self.rules.FILES_PAYLOAD_MAX_FILES:
                return found, outside, True
            found[name] = None
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.dir_fd)
            except OSError:
                continue
            try:
                status = os.fstat(fd)
                # Through a second link the file could be written under a name outside the directory.
                if not stat.S_ISREG(status.st_mode) or status.st_nlink != 1:
                    continue
                chunks, size = [], 0
                while size <= self.max_bytes - total:
                    chunk = os.read(fd, 1 << 20)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                total += size
                if total > self.max_bytes:
                    return found, outside, True
                found[name] = b"".join(chunks)
            finally:
                os.close(fd)
        return found, outside, False

    def close(self) -> None:
        if self.dir_fd is not None:
            os.close(self.dir_fd)
            self.dir_fd = None


def _write_all(fd: int, data: bytes) -> None:
    written = 0
    while written < len(data):
        written += os.write(fd, data[written:])


def unverified(ended: Dict[str, Any]) -> Dict[str, Any]:
    """The capture of a session that was not seen to end: none was taken."""
    return {"state": "unverified", "error": {"code": "save_unverified", "detail": ended.get("reason", "")},
            "carried": [], "left_out": [], "outside": []}


def notes(part: Dict[str, Any]) -> List[str]:
    """The console's notes for what happened (docs/saves.md), by their codes."""
    restore, capture = part.get("restore", {}), part.get("capture", {})
    codes = {"recovered": ["restored_previous"], "damaged": ["restore_damaged"]}.get(restore.get("state"), [])
    codes += {"saved": ["saved"], "not_saved": ["not_saved"], "unverified": ["save_unverified"],
              "unconfirmed": ["save_unconfirmed"]}.get(
        capture.get("state"), [])
    if any(item["reason"] != "absent from the directory" for item in capture.get("carried", [])):
        codes.append("slot_kept_previous")
    if capture.get("left_out"):
        codes.append("slot_left_out")
    return codes


def trusted(part: Optional[Dict[str, Any]]) -> bool:
    """Whether a session's directory saves ended in a state the card can be
    relied on to hold: there is no such part, or the capture was taken and
    nothing kept it from the card."""
    return part is None or part.get("capture", {}).get("state") in ("saved", "unchanged", "nothing")


def describe(part: Dict[str, Any]) -> List[str]:
    """What a person is told of a session's directory saves."""
    restore, capture = part["restore"], part.get("capture", {})
    lines = ["  " + {
        "none": "directory saves: no save on the card (a new game)",
        "restored": f"directory saves: restored {_names(restore.get('units', []))} into {part['directory']}",
        "recovered": f"directory saves: restored {_names(restore.get('units', []))} into {part['directory']} "
                     "from the previous copy: the card's current save was missing or not intact",
        "damaged": f"directory saves: the card's save was refused whole ({restore.get('detail')}); the game "
                   "started with an empty directory",
    }[restore["state"]]]
    state = capture.get("state")
    if state == "saved":
        lines.append(f"  saved at the end of the session: {_names(capture['units'])} ({capture['bytes']} bytes on the card)")
    elif state == "unchanged":
        lines.append("  nothing to save: the directory holds what the card already has")
    elif state == "nothing":
        lines.append("  nothing to save: no save unit in the directory and none on the card")
    elif state == "not_saved":
        lines.append(f"  E-SIM-NOT-SAVED the directory was not saved ({capture['error']['code']}: "
                     f"{capture['error']['detail']}); the card keeps what it had")
    elif state == "unconfirmed":
        lines.append(f"  E-SIM-NOT-SAVED the write could not be confirmed ({capture['error']['detail']}). "
                     "The next session may see the new save.")
    elif state == "unverified":
        lines.append("  E-SIM-NOT-SAVED the session was not seen to end "
                     f"({capture['error']['detail']}), so no capture was taken; the card keeps what it had")
    for item in capture.get("carried", []):
        lines.append(f"  kept from the card: {item['unit']} ({item['reason']})")
    for item in capture.get("left_out", []):
        lines.append(f"  left out: {item['unit']} ({item['reason']}); it had no earlier version to keep")
    if capture.get("outside"):
        lines.append(f"  not save units, so not saved: {_names(capture['outside'])}")
    lines.append("  only this last capture is simulated; a console also copies at save points during the session")
    return lines


def _names(names: List[str], shown: int = 8) -> str:
    return ", ".join(names[:shown]) + (f" and {len(names) - shown} more" if len(names) > shown else "") or "no unit"
