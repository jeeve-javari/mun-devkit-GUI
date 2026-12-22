# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The simulator's front display where its socket exists: run on Linux (the
SDK environment) by test_front_panel.py, which judges what this prints.

Two things, each printed as JSON lines and decided nowhere here:

- `service` and `simulator`: one client, written here from MUN OS's
  docs/front-display.md, talks first to MUN OS's own endpoint (its display
  service's `games.Games`, loaded from the copy of the service's Python
  files the test puts in /work/service, with a player that only notes what
  it is handed) and then to the simulator's (`frontpanel.Panel`), and says
  what each answered and took.
- one line a session: a small game run by the simulator with the panel in
  each state, and what the game and the record saw."""

import hashlib
import json
import os
import selectors
import socket
import struct
import subprocess  # nosec B404: only names DEVNULL for the game's output; the simulator starts the game
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "mdk"))

from mdk import frontpanel, osrepo, sim  # after the path above, on purpose

HEADER = struct.Struct("<4sBBHII")
WIDTH, HEIGHT = 256, 64
FRAME_BYTES = WIDTH * HEIGHT // 2


def message(kind, expiry=0, payload=b"", magic=b"MUND", version=1, flags=0, spare=0):
    return HEADER.pack(magic, version, kind, flags, expiry, spare) + payload


def frame(level):
    return bytes([level * 17]) * FRAME_BYTES            # every pixel at `level`: both nibbles of each byte


# What the client sends after its hello, in order: frames a console takes, a clear, and one of each
# message it drops.
SENT = [
    ("frame", message(2, 2000, frame(3))),
    ("the same frame again", message(2, 2000, frame(3))),
    ("a frame with no expiry", message(2, 0, frame(9))),
    ("clear", message(3)),
    ("a frame for the longest time", message(2, 600_000, frame(15))),
    ("two bytes", b"MU"),
    ("another magic", message(2, 0, frame(1), magic=b"MUNX")),
    ("another version", message(2, 0, frame(1), version=2)),
    ("a flag", message(2, 0, frame(1), flags=1)),
    ("the spare field used", message(2, 0, frame(1), spare=1)),
    ("a frame one byte short", message(2, 0, frame(1)[:-1])),
    ("a frame one millisecond too long", message(2, 600_001, frame(1))),
    ("a hello with a payload", message(1, 0, b"x")),
    ("a clear with an expiry", message(3, 5)),
    ("a kind no console knows", message(9)),
    ("a frame one byte long", message(2, 0, frame(1) + b"x")),
]


def answer(connection, wait=1.0):
    """What comes back on `connection` within `wait`: the bytes in hex, "closed" or "nothing"."""
    connection.settimeout(wait)
    try:
        got = connection.recv(64)
    except socket.timeout:
        return "nothing"
    except OSError as error:
        return f"error {error.errno}"
    return got.hex() if got else "closed"


def talk(path):
    """The client's side of one conversation with the endpoint at `path`. It waits for answers,
    never for time: a hello is answered once everything sent before it has been attended."""
    said = {}
    first = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    first.connect(path)
    first.send(message(1))
    said["hello"] = answer(first)
    for _, datagram in SENT:
        first.send(datagram)
    second = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    try:                                                # a second connection while the first is open
        second.connect(path)
        second.send(message(1))
        said["second"] = answer(second)
    except OSError as error:
        said["second"] = f"refused {error.errno}"
    second.close()
    first.send(message(2, 1000, frame(5)))              # the first one is as it was
    first.send(message(1))
    said["first_after_the_second"] = answer(first)
    first.close()
    # One after the first is closed. The endpoint learns of the close in its own time, and until
    # then this is a second connection to it: asked again until it is the session's one.
    tries, until = 0, time.monotonic() + 10
    while True:
        tries += 1
        later = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            later.connect(path)
            later.send(message(1))
            said["later"] = answer(later)
        except OSError as error:
            said["later"] = f"refused {error.errno}"
        if said["later"] == said["hello"] or time.monotonic() > until:
            break
        later.close()
    later.send(message(2, 500, frame(7)))
    later.send(message(1))
    said["later_after_its_frame"] = answer(later)       # the frame before it has been attended
    later.close()
    return said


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


def with_the_service(holder):
    sys.path.insert(0, "/work/service")
    import games
    import journal
    logged = []
    journal.log = logged.append
    selector, player, stop = selectors.DefaultSelector(), Noting(), threading.Event()
    service = games.Games(player, str(holder / "theirs"), selector)
    path = service.open("s1", os.getuid(), time.monotonic())["socket"]

    def loop():
        while not stop.is_set():
            for key, _ in selector.select(timeout=0.02):
                service.event(key, time.monotonic())
    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    said = talk(path)
    stop.set()
    thread.join()
    while True:                                         # what the client left before it closed
        ready = selector.select(timeout=0)
        if not ready:
            break
        for key, _ in ready:
            service.event(key, time.monotonic())
    refused = service.endpoint.refused
    service.close_all(time.monotonic())
    # Why the service's own parser drops each message sent, asked of it apart from any socket.
    reasons = {}
    for name, datagram in SENT:
        try:
            if len(datagram) > games.DATAGRAM_MAX:
                raise ValueError("oversized")
            games.parse(datagram)
        except ValueError as why:
            reasons[name] = str(why)
    print(json.dumps({"case": "service", "said": said, "events": player.events, "refused": refused,
                      "reasons": reasons, "hello_reply": games.HELLO_REPLY.hex(), "rate": games.FPS}))


def with_the_simulator(holder):
    panel = frontpanel.Panel(holder / "ours.sock")
    said = talk(str(panel.path))
    panel.finish()
    record = panel.record(panel.since())
    panel.close()
    print(json.dumps({"case": "simulator", "said": said, "record": record}))


GAME = r'''
import json, os, pathlib, socket, struct, sys, time
out = pathlib.Path(os.environ["OUT"])
play = json.loads(os.environ["PLAY"])
seen = {"socket": "MUN_DISPLAY_SOCKET" in os.environ, "sends": [], "full_at": None}
head = lambda kind, expiry=0: struct.pack("<4sBBHII", b"MUND", 1, kind, 0, expiry, 0)
ramp = bytes(((x * 16 // 256) << 4) | ((x + 1) * 16 // 256) for x in range(0, 256, 2)) * 64
panel = None
if seen["socket"]:
    panel = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    panel.connect(os.environ["MUN_DISPLAY_SOCKET"])
    panel.send(head(1))
    panel.settimeout(0.3)
    try:
        seen["hello"] = panel.recv(64).hex()
    except OSError:
        seen["hello"] = None

def send(data):
    try:
        panel.send(data, socket.MSG_DONTWAIT)
        return "sent"
    except (BlockingIOError, socket.timeout):
        return "full"
    except OSError as error:
        return "gone" if error.errno in (32, 104, 107) else "error %d" % error.errno

if panel:
    for picture in (ramp, bytes(8192), ramp):
        seen["sends"].append(send(head(2, 2000) + picture))
    for n in range(play.get("flood", 0)):     # and as fast as it can
        if send(head(2, 2000) + bytes([n % 256]) * 8192) == "full":
            seen["full_at"] = n
            break
pathlib.Path(os.environ["MUN_SIM_READY_FILE"]).touch()
if panel and play.get("until_the_panel_goes"):
    panel.settimeout(30)                      # the end of the connection is the loss: waited for, not timed
    try:
        seen["at_the_loss"] = panel.recv(64).hex()
    except OSError as error:
        seen["at_the_loss"] = "error %s" % error.errno
if panel:
    seen["after_ready"] = send(head(2, 2000) + ramp)
out.write_text(json.dumps(seen))
'''


def session(holder, case, play=None, **launch):
    entry = holder / f"game-{case}"
    entry.write_text(f"#!{sys.executable}\n{GAME}")
    entry.chmod(0o755)
    out = holder / f"out-{case}.json"
    card = sim.SimCard(holder / f"card-{case}", "org.example.panel", "1.0.0", osrepo.mun_card(osrepo.find()).saves)
    line = {"case": case}
    try:
        record = sim.simulate(card, sim.Launch(entry, "linux-arm64-gl-v0", root=Path(tempfile.gettempdir()),
                                               extra_env={"OUT": str(out), "PLAY": json.dumps(play or {})},
                                               game_output=subprocess.DEVNULL, **launch),
                              sim.StopPolicy(timeout=60), log=lambda text: None)
        line.update(status=sim.status(record), result=record["result"], panel=record.get("front_display"),
                    game=json.loads(out.read_text()), described=sim.describe(record))
    except Exception as error:      # said, for the test to judge: a case that could not run is not a pass
        line["error"] = f"{type(error).__name__}: {getattr(error, 'code', '')} {error}"
    print(json.dumps(line))


def hello_and(*datagrams):
    """A client of the panel at the path given: says hello, waits for the answer, sends `datagrams`
    and a hello after them, and waits for that answer too, so that all of it has been attended."""
    def play(path):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        client.connect(str(path))
        for datagram in (message(1), *datagrams, message(1)):
            client.send(datagram)
        said = [answer(client), answer(client)] if datagrams else [answer(client)]
        return client, said
    return play


def kept(holder, case, datagrams):
    """A folder with a developer's own pictures, some under the very names the panel gives its own,
    named as the place for a session's pictures. What is there before and after, byte for byte."""
    project = holder / f"project-{case}"
    art = project / "art"
    art.mkdir(parents=True)
    mine = {name: f"mine: {name}".encode() for name in ("last.png", "0001.png", "0001@4x.png", "0999@9x.png", "ship.png")}
    for name, content in mine.items():
        (art / name).write_bytes(content)
    line = {"case": case}
    try:
        frontpanel.pictures_target(art, project)
        panel = frontpanel.Panel(holder / f"{case}.sock", "present", art)
        if datagrams:
            client, _ = hello_and(*datagrams)(panel.path)
            client.close()
        panel.finish()
        record = panel.record(panel.since())
        panel.close()
        line.update(pictures=record["pictures"], described=frontpanel.describe(record))
    except Exception as error:      # said, for the test to judge
        line["error"] = f"{type(error).__name__}: {getattr(error, 'code', '')} {error}"
    line["mine"] = {name: (art / name).read_bytes() == content if (art / name).is_file() else None
                    for name, content in mine.items()}
    line["there"] = sorted(str(path.relative_to(project)) for path in project.rglob("*"))
    print(json.dumps(line))


def busy_idles(holder):
    """A busy panel with a connection that has sent something: after the connection is taken, is
    there anything left for the panel's loop to attend? The loop itself is stopped and its turns are
    taken here one by one, so the answer is the selector's, not a measure of time."""
    panel = frontpanel.Panel(holder / "idle.sock", "busy")
    panel.finish()                                      # stops the serving thread; a busy panel reads nothing
    client = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    client.connect(str(panel.path))
    client.send(message(1))
    client.send(message(2, 1000, frame(3)))
    turns = [panel.attend(1) for _ in range(4)]         # the first takes the connection
    second = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    second.connect(str(panel.path))                     # the listener is still attended
    turns.append(panel.attend(1))
    record = panel.record(panel.since())
    print(json.dumps({"case": "busy idles", "turns": turns, "second_connections": record["second_connections"],
                      "received": record["frames"]["received"], "first_still_open": answer(client, 0.05)}))
    client.close()
    second.close()
    panel.close()


def at_the_end(holder, case, state, expiry, clear=False, lose=False, later=1.0):
    """One frame with `expiry`, then the session's end `later` seconds on (the record takes the end
    as a number: nothing waits). What the record, the folder and the summary each say was up."""
    folder = holder / f"end-{case}"
    folder.mkdir()
    (holder / f"end-{case}-project").mkdir()
    panel = frontpanel.Panel(holder / f"end-{case}.sock", state, folder)
    client, _ = hello_and(message(2, expiry, frame(2)), *([message(3)] if clear else []))(panel.path)
    if lose:
        panel.lose()
    panel.finish()
    record = panel.record(panel.since() + later)
    files = sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())
    print(json.dumps({"case": f"end {case}", "up": record["up_at_the_end"], "pictures": record["pictures"],
                      "loss": record.get("loss"), "files": files, "trusted": frontpanel.trusted(record),
                      "described": frontpanel.describe(record)}))
    client.close()
    panel.close()


def edges(holder):
    for case in (lambda: kept(holder, "kept-no-frame", []),
                 lambda: kept(holder, "kept-frames", [message(2, 0, frame(4)), message(2, 0, frame(5))]),
                 lambda: busy_idles(holder),
                 lambda: at_the_end(holder, "unexpired", "present", 5000),
                 lambda: at_the_end(holder, "no-expiry", "present", 0),
                 lambda: at_the_end(holder, "expired", "present", 20),
                 lambda: at_the_end(holder, "cleared", "present", 0, clear=True),
                 lambda: at_the_end(holder, "asleep", "asleep", 0),
                 lambda: at_the_end(holder, "lost", "lost", 0, lose=True),
                 lambda: at_the_end(holder, "loss-not-triggered", "lost", 0)):
        try:
            case()
        except Exception as error:      # said, for the test to judge: a case that could not run is not a pass
            print(json.dumps({"case": "edge?", "error": f"{type(error).__name__}: {error}"}))


def main():
    holder = Path(tempfile.mkdtemp(prefix="p-", dir="/tmp"))  # nosec B108: a private mkdtemp directory; /tmp keeps the socket paths short
    print(json.dumps({"case": "unavailable", "why": frontpanel.unavailable()}))
    with_the_service(holder)
    with_the_simulator(holder)
    api = "mun-display/1"
    session(holder, "undeclared")
    session(holder, "present", panel=api, panel_pictures=Path("/work/pictures"), panel_within=Path("/work"))
    session(holder, "fast", play={"flood": 60}, panel=api)
    session(holder, "lost", play={"until_the_panel_goes": True}, panel=api, panel_state="lost")
    session(holder, "busy", play={"flood": 2000}, panel=api, panel_state="busy")
    session(holder, "asleep", panel=api, panel_state="asleep")
    session(holder, "absent", panel=api, panel_state="absent")
    edges(holder)


if __name__ == "__main__":
    main()
