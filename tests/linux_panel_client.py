# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The front display's C client (client/c/mun_display.c) where the panel's
socket exists: run on Linux (the SDK environment) by test_panel_client.py,
which judges what this prints, one JSON line a case.

The client's test program (client/c/tests/mundisplay.c) is compiled here
and run against MUN OS's own endpoint (its display service's `games.Games`,
when the test put the service's Python files in /work/service), against the
simulator's (`frontpanel.Panel`) in each of its states, and against small
endpoints of this file's own that answer wrongly or late."""

import hashlib
import json
import os
import selectors
import shutil
import socket
import struct
import subprocess  # nosec B404: compiles and runs the client's own test program
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "mdk"))

from mdk import frontpanel  # after the path above, on purpose

CLIENT = ROOT / "client" / "c"
HEADER = struct.Struct("<4sBBHII")
# One conversation, for the service and for the simulator alike: a hello, a picture of each kind,
# a clear, a second open while the first is open, and the first panel used again after it.
CONVERSATION = ["open", "rate", "show:3:2000", "levels:5:0", "clear", "open2", "show:7:500", "close2", "close"]


def compiled(holder):
    """The test program, with the sanitizers when the compiler has them; how it was built is said."""
    compiler = shutil.which("cc")
    target = holder / "mundisplay"
    sources = [str(CLIENT / "tests" / "mundisplay.c"), str(CLIENT / "mun_display.c"), str(CLIENT / "mun.c")]
    common = [compiler, "-std=c11", "-Wall", "-Wextra", "-Wpedantic", "-Wshadow", "-Wconversion",
              "-Wno-sign-conversion", "-Werror", "-g", f"-I{CLIENT}"]
    said = ""
    for extra in (["-fsanitize=address,undefined", "-fno-sanitize-recover=all"], []):
        done = subprocess.run(common + extra + ["-o", str(target)] + sources, capture_output=True, text=True)  # nosec B603: the compiler which() found, on the devkit's own sources, no shell
        if done.returncode == 0:
            return target, bool(extra), said
        said += done.stderr
    raise RuntimeError("the client does not compile:\n" + said)


def run(program, steps, path=None, at=None):
    """The program's lines for `steps`, as [step, status, {name: value}]. `at` is (step, action): the
    action is given that step's line once the program has said it is done, and is taken before the
    program does the next step that waits for it (`after:FILE`)."""
    environment = {"PATH": os.environ.get("PATH", "")}
    if path is not None:
        environment["MUN_DISPLAY_SOCKET"] = str(path)
    game = subprocess.Popen([str(program), *steps], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment,  # nosec B603: the program compiled above, with this file's own steps and no shell
                            text=True)
    lines = []
    for line in game.stdout:
        step, status, *fields = line.split()
        lines.append([step, status, dict(field.split("=", 1) for field in fields)])
        if at and step == at[0]:
            at[1](lines[-1])
            at = None
    game.wait(timeout=60)
    return {"lines": lines, "returncode": game.returncode, "stderr": game.stderr.read()}


class Noting:
    """A player that notes what the service hands it."""

    def __init__(self):
        self.events = []

    def session_open(self, sid, now):
        pass

    def session_close(self, sid, now):
        pass

    def game_frame(self, sid, payload, expiry, now):
        self.events.append(["frame", hashlib.sha256(payload).hexdigest(), round(expiry * 1000)])

    def game_clear(self, sid, now):
        self.events.append(["clear"])


def with_the_service(holder, program):
    sys.path.insert(0, "/work/service")
    import games
    import journal
    journal.log = lambda *said: None
    selector, player, stop = selectors.DefaultSelector(), Noting(), threading.Event()
    service = games.Games(player, str(holder / "theirs"), selector)
    path = service.open("s1", os.getuid(), time.monotonic())["socket"]

    def loop():
        while not stop.is_set():
            for key, _ in selector.select(timeout=0.02):
                service.event(key, time.monotonic())
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    seen = run(program, CONVERSATION, path)
    stop.set()
    thread.join()
    while True:                                         # what the program left before it ended
        ready = selector.select(timeout=0)
        if not ready:
            break
        for key, _ in ready:
            service.event(key, time.monotonic())
    refused = service.endpoint.refused
    service.close_all(time.monotonic())
    return {"case": "service", **seen, "events": player.events, "refused": refused, "rate": games.FPS}


class Watched(frontpanel.Panel):
    """The simulator's panel, saying each time it takes a picture, so that a test can wait for the
    panel to have taken what the program handed over instead of for time to pass."""

    def __init__(self, *args, **kwargs):
        self.taking = threading.Condition()     # before the serving thread starts, in Panel's own __init__
        super().__init__(*args, **kwargs)

    def _frame(self, frame, expiry, now):
        super()._frame(frame, expiry, now)
        with self.taking:
            self.taking.notify_all()

    def took(self, count, within):
        """Whether the panel has taken `count` pictures, waiting at most `within` seconds for them."""
        with self.taking:
            return self.taking.wait_for(lambda: self.counts["received"] >= count, within)


def with_the_simulator(holder, program, case, steps, state="present", pictures=None, at=None):
    panel = Watched(holder / f"{case}.sock", state, pictures)
    seen = run(program, steps, panel.path, (at[0], lambda line: at[1](panel, line)) if at else None)
    panel.finish()
    record = panel.record(panel.since())
    panel.close()
    return {"case": case, **seen, "record": record}


def with_an_endpoint(holder, program, case, steps, answer, late=None):
    """An endpoint that takes one connection and answers its hello with `answer`: at once, or, with
    `late` (a file it then makes), only when the first message after the hello has come."""
    path = holder / f"{case}.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    listener.bind(str(path))
    listener.listen(1)
    got = {"rest": []}

    def serve():
        connection, _ = listener.accept()
        connection.settimeout(30)
        try:
            got["hello"] = connection.recv(64).hex()
            if late:
                got["rest"].append(len(connection.recv(16384)))
            connection.send(answer)
            if late:
                late.touch()
            while True:
                more = connection.recv(16384)
                if not more:
                    break
                got["rest"].append(len(more))
        except OSError as error:
            got["error"] = str(error)
        connection.close()
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    seen = run(program, steps, path)
    thread.join(30)
    listener.close()
    return {"case": case, **seen, "endpoint": got}


def lost(holder, program):
    """The panel goes once the program has shown a picture, and the program goes on once it has."""
    gone = holder / "gone"

    def lose(panel, _line):
        panel.lose()
        gone.touch()
    return with_the_simulator(holder, program, "lost",
                              ["open", "show:1:1000", f"after:{gone}", "show:1:1000", "show:1:1000", "clear", "rate",
                               "close", "open", "close"], at=("show:1:1000", lose))


def flood(holder, program):
    """Pictures sent faster than the panel takes them, then one more once the panel has taken every
    picture the program handed over: with nothing left in the socket, that one must be taken too,
    whichever of the program and the panel's thread ran first. Waiting longer than `within` is a
    failure, said in the result."""
    taken, said = holder / "taken", {}
    within = 30                                         # the program's own bound on after:FILE

    def until_taken(panel, line):
        said["taken_all"] = panel.took(int(line[2]["ok"]), within)
        taken.touch()
    seen = with_the_simulator(holder, program, "flood", ["open", "flood:200", f"after:{taken}", "show:1:1000"],
                              at=("flood:200", until_taken))
    return {**seen, **said}


def main():
    holder = Path(tempfile.mkdtemp(prefix="c-", dir="/tmp"))  # nosec B108: a private mkdtemp directory; /tmp keeps the socket paths short
    cases = []
    try:
        program, sanitized, _ = compiled(holder)
    except Exception as error:      # said, for the test to judge
        print(json.dumps({"case": "compiled", "error": str(error)}))
        return
    print(json.dumps({"case": "compiled", "sanitized": sanitized}))
    good = frontpanel.hello_reply(frontpanel.frontdisplay.record())
    narrow = good[:16] + struct.pack("<HHBBH", 128, 64, 4, 30, 0)
    if Path("/work/service/games.py").is_file():
        cases.append(lambda: with_the_service(holder, program))
    cases += [
        lambda: with_the_simulator(holder, program, "simulator", CONVERSATION, pictures=Path("/work/client-pictures")),
        lambda: with_the_simulator(holder, program, "busy", ["open", "rate", "flood:3000", "clear", "rate"], "busy"),
        lambda: with_the_simulator(holder, program, "asleep", ["open", "show:1:1000", "clear"], "asleep"),
        lambda: lost(holder, program),
        lambda: flood(holder, program),
        lambda: {"case": "no variable", **run(program, ["open", "show:1:1000", "clear", "rate", "close", "nothing"])},
        lambda: {"case": "nothing there", **run(program, ["open", "show:1:1000"], holder / "nowhere.sock")},
        lambda: {"case": "a long path", **run(program, ["open"], holder / ("x" * 200))},
        lambda: with_an_endpoint(holder, program, "another panel", ["open", "show:1:1000"], narrow),
        lambda: with_an_endpoint(holder, program, "not an answer", ["open"], b"MUND" + bytes(8)),
        lambda: with_an_endpoint(holder, program, "a late answer",
                                 ["open", "rate", "show:1:1000", f"after:{holder / 'answered'}", "rate", "show:1:1000"],
                                 good, late=holder / "answered"),
    ]
    for case in cases:
        try:
            print(json.dumps(case()))
        except Exception as error:      # said, for the test to judge: a case that could not run is not a pass
            print(json.dumps({"case": "?", "error": f"{type(error).__name__}: {error}"}))


if __name__ == "__main__":
    main()
