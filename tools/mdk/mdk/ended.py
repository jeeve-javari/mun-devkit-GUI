# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Whether a session is over: every process of the game gone, not only the
one the simulator started.

A console runs a game as one unit and ends the unit as a whole: when the
game's own process exits, whatever it left running is sent SIGTERM and,
after the grace period, SIGKILL (docs/runtime.md). Only then does it look
at the game's files. The simulator has no such unit, so it builds the same
guarantee from two things Linux gives an ordinary user:

- it makes itself the *child subreaper* of its descendants: a process whose
  parent exits is then handed to the simulator, never to a process outside
  it, however it detached itself. Every process the game started, and every
  one those started, stays a descendant;
- it reads the process table (/proc) for its descendants, leaving out those
  that were there before the game (the session's display server).

A pass over the table that finds none proves there is none. A process the
pass could have missed, because it was started behind the place the pass
had reached by a process that exited before the pass got to it, leaves that
parent in the table as a process ended and not yet collected: only this
module collects the simulator's own, and never during a pass. A pass that
cannot follow a process to its parent is not taken as an answer.

One difference in how it ends them: when a session is stopped (a stop
asked for, a timeout), a console signals every process of the game at once;
the simulator signals the game's own process first, as for any game, and
what it left running once that one is gone, each with the same grace period.

What is outside this guarantee, here as on a console: a process that some
service outside the session starts on the game's behalf.

Other systems give no equivalent an unprivileged program can rely on, so
`unavailable()` says why and the caller does not run such a session there."""

import ctypes
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

PR_SET_CHILD_SUBREAPER = 36              # <linux/prctl.h>
PR_GET_CHILD_SUBREAPER = 37
STOP_GRACE = 3.0                         # seconds between SIGTERM and SIGKILL (docs/runtime.md)
# How long past the SIGKILL the table is still read before the session is
# said not to have been seen to end. A killed process leaves at once; this
# only bounds the cases a signal cannot settle.
KILL_BOUND = 5.0
PROC = Path("/proc")

Table = Dict[int, Tuple[int, str]]       # process id -> (its parent's, its state letter)


def unavailable(proc: Path = PROC) -> Optional[str]:
    """Why the end of a session cannot be established on this computer, or None."""
    if not sys.platform.startswith("linux"):
        return "this system gives no way to keep track of every process a game starts"
    try:
        os.listdir(proc)
        (proc / str(os.getpid()) / "stat").read_bytes()
    except OSError as exc:
        return f"the process table ({proc}) cannot be read: {exc.strerror or exc}"
    return None


def adopt_descendants() -> Optional[str]:
    """Make this process the one orphaned descendants are handed to. Gives
    why it could not be done, or None once the kernel says it is in force."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
            return f"the kernel refused it: {os.strerror(ctypes.get_errno())}"
        state = ctypes.c_int(0)
        if libc.prctl(PR_GET_CHILD_SUBREAPER, ctypes.byref(state), 0, 0, 0) != 0 or state.value != 1:
            return "the kernel does not report it in force"
    except (OSError, AttributeError) as exc:
        return str(exc)
    return None


def read_table(proc: Path = PROC) -> Table:
    """Read one complete process table. An incomplete pass cannot prove the game stopped."""
    table: Table = {}
    for name in os.listdir(proc):
        if not name.isdigit():
            continue
        try:
            stat = (proc / name / "stat").read_bytes()
        except (FileNotFoundError, ProcessLookupError):
            # A process may leave after listdir. Only skip a vanished entry.
            if name in os.listdir(proc):
                raise
            continue
        # "pid (name) state parent ...": the name may hold spaces and brackets, so the fields are counted
        # from its last closing bracket.
        head, end, tail = stat.rpartition(b")")
        fields = tail.split()
        if not end or not head.startswith(name.encode() + b" (") or len(fields) < 2 or len(fields[0]) != 1:
            raise OSError(f"incomplete process record for {name}")
        try:
            table[int(name)] = (int(fields[1]), fields[0].decode("ascii"))
        except ValueError as exc:
            raise OSError(f"invalid process record for {name}") from exc
    return table


def descendants(table: Table, of: int, apart: Set[int]) -> Optional[List[int]]:
    """The processes of `table` that descend from `of`, without those in
    `apart` and what descends from them. None when some process cannot be
    followed to a parent in the table: it could be any process's."""
    found = []
    for pid in table:
        seen, at = set(), pid
        while at not in (of, 0) and at not in apart:
            if at not in table or at in seen:
                return None
            seen.add(at)
            at = table[at][0]
        if at == of and pid != of:
            found.append(pid)
    return sorted(found)


class Session:
    """The processes of one game: those that descend from this process and
    were not there when `begin()` was called."""

    def __init__(self, proc: Path = PROC, own: Optional[int] = None, send: Callable[[int, int], None] = os.kill):
        """`proc` is the process table, `own` the process the game descends
        from (this one) and `send` what signals a process: the three things
        this class takes from the system."""
        self.proc, self.send = proc, send
        self.own = os.getpid() if own is None else own
        self.apart: Set[int] = set()

    def begin(self) -> None:
        """Call just before the game is started: what descends from this
        process now (a display server) is not the game's."""
        found = descendants(read_table(self.proc), self.own, set())
        if found is None:
            raise OSError("the process table changed while it was read")
        self.apart = set(found)

    def running(self) -> Optional[List[Tuple[int, int, str]]]:
        """(process, parent, state) of every process of the game; None when this pass cannot tell."""
        try:
            table = read_table(self.proc)
        except OSError:
            return None
        found = descendants(table, self.own, self.apart)
        return None if found is None else [(pid, *table[pid]) for pid in found]

    def end(self, grace: float = STOP_GRACE, bound: float = KILL_BOUND) -> Dict[str, Any]:
        """End what the game left running as a console ends its unit, and
        say whether every process is gone: {"verified", "left_running",
        "killed", and "reason" when not verified}. Bounded by `grace` plus
        `bound`; it returns as soon as a pass finds no process."""
        started = time.monotonic()
        left: Set[int] = set()
        asked: Set[int] = set()
        killed: Set[int] = set()
        refused: Optional[str] = None
        while True:
            found = self.running()
            if found is not None and not found:
                return {"verified": True, "left_running": len(left), "killed": bool(killed)}
            now = time.monotonic()
            for pid, parent, state in found or ():
                if state == "Z":
                    if parent == self.own:
                        _collect(pid)        # ended; only its entry in the table is left
                    continue
                left.add(pid)
                try:
                    if pid not in asked:
                        self.send(pid, signal.SIGTERM)
                        asked.add(pid)
                    elif now - started >= grace and pid not in killed:
                        self.send(pid, signal.SIGKILL)
                        killed.add(pid)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    refused = f"process {pid} could not be signalled"
            if now - started >= grace + bound:
                reason = refused or ("the process table could not be read consistently" if found is None
                                     else f"{len(found)} process(es) of the game were still there")
                return {"verified": False, "left_running": len(left), "killed": bool(killed), "reason": reason}
            time.sleep(0.02)                 # between passes; no pass is taken for an answer because time went by


def _collect(pid: int) -> None:
    try:
        os.waitpid(pid, os.WNOHANG)
    except (ChildProcessError, OSError):
        pass
