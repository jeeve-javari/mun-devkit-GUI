# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Put the contents of one folder into another that other programs may be
writing to at the same moment, and take them back if the work cannot finish.

Two rules hold whatever happens meanwhile. Nothing that is in the destination
is ever replaced: every entry is made with a system call that fails if the
name is taken, so there is no moment between looking and writing. And taking
back removes only what is still as this run made it: a file that was edited,
saved over or added since stays, and the caller is told which."""

import os
import shutil
import stat
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple


class Occupied(Exception):
    """`target` came to exist in the destination before this run could make it."""

    def __init__(self, target: Path):
        super().__init__(str(target))
        self.target = target


class _Put(NamedTuple):
    target: Path
    source: Path
    identity: Tuple[int, int]            # device and inode, as made


class Kept(NamedTuple):
    """Something that stayed after taking back: the name it had in the
    destination, and where it is now (the same, unless it could not go back)."""
    origin: Path
    where: Path


def _identity(found: os.stat_result) -> Tuple[int, int]:
    return found.st_dev, found.st_ino


class Placement:
    """One attempt to put what `staged` holds into `destination`. `staged`
    must stay as it is until `take_back` has run or is no longer wanted: it
    is what a placed file is compared with."""

    def __init__(self, staged: Path, destination: Path):
        self.staged, self.destination = Path(staged), Path(destination)
        self._put: List[_Put] = []
        self._unfinished: Optional[Path] = None
        # Where a file is examined on the way out. Inside the destination: it must be on the same file system.
        self._aside = self.destination / (self.staged.name + "-kept")

    def place(self) -> None:
        """Copy everything, folders first. Raises `Occupied` for a name that
        is taken and `OSError` as the system gives it; either way what was
        placed so far is still there, for `take_back`."""
        self._place(self.staged, self.destination)

    def _place(self, folder: Path, into: Path) -> None:
        for source in sorted(folder.iterdir()):
            target = into / source.name
            found = source.lstat()
            try:
                if stat.S_ISDIR(found.st_mode):
                    os.mkdir(target)
                    self._put.append(_Put(target, source, _identity(target.lstat())))
                    self._place(source, target)
                    os.chmod(target, stat.S_IMODE(found.st_mode))
                elif stat.S_ISLNK(found.st_mode):
                    os.symlink(os.readlink(source), target)
                    self._put.append(_Put(target, source, _identity(target.lstat())))
                else:
                    self._copy(source, target, stat.S_IMODE(found.st_mode))
            except FileExistsError:
                raise Occupied(target) from None

    def _copy(self, source: Path, target: Path, mode: int) -> None:
        # O_EXCL: made here or not at all, also where the name is a link to somewhere else.
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as written:
            self._put.append(_Put(target, source, _identity(os.fstat(descriptor))))
            self._unfinished = target
            with open(source, "rb") as data:
                shutil.copyfileobj(data, written)
            os.fchmod(descriptor, mode)
        self._unfinished = None

    def take_back(self) -> List[Kept]:
        """Remove what this run placed and nobody touched since. Returns what
        stayed instead: everything that was changed, replaced or added under
        a folder of this run's, or that could not be examined, each with
        where it is now. Empty means the destination holds nothing of this
        attempt."""
        kept: List[Kept] = []
        for put in reversed(self._put):          # a folder after what it holds
            try:
                kept.extend(self._remove(put, kept))
            except OSError:                      # not known to be ours any more: it stays
                kept.append(Kept(put.target, put.target))
        self._put.clear()
        # Of the folder things were examined in, only what still holds something stays.
        for folder, _, _ in os.walk(self._aside, topdown=False):
            try:
                os.rmdir(folder)
            except OSError:
                pass
        return sorted(kept)

    def _remove(self, put: _Put, kept: List[Kept]) -> List[Kept]:
        """Take one entry back; gives what stays in its place."""
        try:
            now = os.lstat(put.target)
        except FileNotFoundError:
            return []
        if _identity(now) != put.identity:       # saved over, or something else by that name: never moved
            return [Kept(put.target, put.target)]
        if stat.S_ISDIR(now.st_mode):
            try:
                os.rmdir(put.target)             # only ever an empty one
            except OSError:
                known = {found.where for found in kept}
                return [Kept(path, path) for path in sorted(put.target.iterdir()) if path not in known]
            return []
        # Looking and then removing would leave a moment for a save to land in between. So the name is taken
        # out of the folder first, whatever it holds by now, and what was taken is examined where nothing else writes.
        # Each entry has a place of its own there, at its own path: two files of one name in different folders
        # never meet, and a file that has to stay there is found where its path says.
        held = self._aside / put.target.relative_to(self.destination)
        os.makedirs(held.parent, mode=0o700, exist_ok=True)
        if os.path.lexists(held):                # nothing of this run's is there; whatever it is, it is not replaced
            return [Kept(put.target, put.target)]
        try:
            os.rename(put.target, held)
        except FileNotFoundError:
            return []
        try:
            if self._as_made(held, put):
                os.unlink(held)
                return []
        except OSError:
            # The rename succeeded. If comparison or cleanup fails, the file is already here.
            return [Kept(put.target, held)]
        return [Kept(put.target, self._give_back(held, put.target))]

    def _as_made(self, held: Path, put: _Put) -> bool:
        found = os.lstat(held)
        if _identity(found) != put.identity:
            return False
        if stat.S_ISLNK(found.st_mode):
            return os.readlink(held) == os.readlink(put.source)
        made, placed = put.source.read_bytes(), held.read_bytes()
        # The one file that was being written when the work stopped holds only the start of its source.
        return made.startswith(placed) if put.target == self._unfinished else made == placed

    def _give_back(self, held: Path, target: Path) -> Path:
        """Return someone else's file to its name, without replacing what may
        have arrived there since; where it cannot go back it stays where it
        was examined. Gives where it is."""
        try:
            if held.is_dir() and not held.is_symlink():
                os.rename(held, target)          # a folder cannot be linked; this replaces nothing but an empty one
            else:
                os.link(held, target, follow_symlinks=False)
                os.unlink(held)
        except (OSError, NotImplementedError):
            return held
        return target
