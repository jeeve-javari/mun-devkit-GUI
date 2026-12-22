# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A person's stop of a command that runs a game: Ctrl-C (SIGINT), SIGTERM
sent to mdk, or the terminal closed under it (SIGHUP).

While a game runs, mdk takes these signals itself rather than dying at
once. The game runs in a session of its own, as a console starts it, so
the terminal's Ctrl-C reaches mdk alone; the simulator then stops the game
as a console does and still gives the session's record (sim.py). With
`--container`, mdk hands each signal to the container, which passes it to
the simulator inside, and waits for the record (container.py).

Python allows a signal handler in the main thread only: elsewhere, and
outside these moments, mdk keeps Python's own behaviour."""

import signal
import threading
from types import TracebackType
from typing import Any, Callable, Dict, Optional, Type

from .errors import MdkError

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def status(number: int) -> int:
    """The exit status of a command a signal stopped, as a shell gives it:
    128 + the signal's number (130 for Ctrl-C)."""
    return 128 + number


class Interrupted(MdkError):
    """mdk was asked to stop before the game started: no session was run."""

    def __init__(self, number: int):
        name = signal.Signals(number).name
        super().__init__("E-INTERRUPTED", f"Stopped ({name}) before the game started.",
                         "No session was run, and the save is as it was.")
        self.status = status(number)


class Taken:
    """`with Taken(react):` calls `react(number)` for each of SIGNALS that
    arrives, in place of what it would otherwise do, and gives the earlier
    handlers back on leaving. `react` runs in the main thread, between two
    steps of whatever it was doing, which then goes on."""

    def __init__(self, react: Callable[[int], None]):
        self.react = react
        self.earlier: Dict[int, Any] = {}

    def __enter__(self) -> "Taken":
        if threading.current_thread() is threading.main_thread():
            for number in SIGNALS:
                self.earlier[number] = signal.signal(number, self._take)
        return self

    def _take(self, number: int, frame: object) -> None:
        self.react(number)

    def __exit__(self, kind: Optional[Type[BaseException]], value: Optional[BaseException],
                 trace: Optional[TracebackType]) -> None:
        for number, handler in self.earlier.items():
            # None: a handler Python did not install, which it cannot give back; the default is.
            signal.signal(number, signal.SIG_DFL if handler is None else handler)
