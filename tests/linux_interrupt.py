# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Ctrl-C at a terminal on Linux, in a session with a display server: run
in the SDK environment by test_interrupt.py, which judges what this prints.

`mdk sim` is started as a terminal starts a command, leading a process
group of its own, for the project and with the options given as
arguments. The stand-in game of test_interrupt.py, told to, sends SIGINT
to that group once its handlers are in place, as the terminal's Ctrl-C
does. This prints mdk's status, its record and the end of what it said, as
one JSON line. Nothing here decides a result."""

import json
import subprocess  # nosec B404: runs this repository's mdk, as a terminal does
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    done = subprocess.run(  # nosec B603: this Python and this repository's mdk, no shell, with the test's arguments
        [sys.executable, str(ROOT / "mdk"), "sim", "--json", *sys.argv[1:]],
        capture_output=True, text=True, timeout=300, start_new_session=True)
    print(json.dumps({"status": done.returncode, "said": done.stderr[-2000:],
                      "record": json.loads(done.stdout) if done.stdout.strip() else None}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
