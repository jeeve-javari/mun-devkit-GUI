# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The simulator's front display: the endpoint a session's game sends its
pictures to, standing in for a console's display service.

It speaks `mun-display/1` as MUN OS's docs/front-display.md gives it: a
UNIX socket of sequenced packets (SOCK_SEQPACKET) named in
MUN_DISPLAY_SOCKET, one connection a session, a sixteen-byte header and,
for a frame, 8,192 bytes of picture. A hello is answered with the panel's
size; nothing else is answered, and a frame is never acknowledged.

This is the devkit's own code, written from that page. It refuses a
datagram for the reasons, and under the names, MUN OS's service does
(`short`, `magic`, `version`, ...); tests/test_front_panel.py holds the two
to each other, datagram by datagram and, on Linux, socket against socket
with MUN OS's own service code.

It is not the console's panel. It shows nothing: it counts what a game
sends and, when asked, writes the pictures as PNG files. Brightness,
dimming, the pixel shift that protects the panel and its sleep are the
console's own and are not imitated; `state` reproduces only what a game
can meet of them at its socket:

    present   frames are taken
    busy      the connection is taken and nothing is read or answered: a
              game that goes on sending finds its socket full, as when the
              service is behind
    lost      the endpoint goes away once the game has said it is ready,
              as when the console's service restarts: the game has no
              panel for the rest of the session
    asleep    frames are taken and none is shown, as when the panel sleeps
              or the player turned it off. The endpoint stays, and the
              game is not told

A console shows at most the rate its hello gives, the newest frame each
time, and never queues. The record counts that apart from what was
received: `shown_at_most` is how many frames a console showing at that
rate could have shown, one for each slot of 1 / rate seconds in which a
frame arrived. It is a ceiling worked out from arrival times, not a
measurement of a panel.

`absent`, the fifth thing a game must live with, needs no endpoint: the
session is given no MUN_DISPLAY_SOCKET at all (sim.py)."""

import os
import selectors
import socket
import struct
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import frontdisplay
from .errors import MdkError

MAGIC = b"MUND"
VERSION = 1
HELLO, FRAME, CLEAR = 1, 2, 3
HEADER = struct.Struct("<4sBBHII")          # magic, version, kind, flags (0), expiry in ms, spare (0)
STATES = ("present", "busy", "lost", "asleep")
# The most pictures one session writes. A game that draws a new one every frame for a long run would
# otherwise fill the project's folder; past it the record says how many were left unwritten.
PICTURES_MAX = 600
SCALE = 4                                   # the enlarged copy, to look at: the panel is 256 pixels wide


RUNS_MAX = 9999                             # the folders of earlier runs one --front-display folder may hold
# Why no picture was up when the game ended, in the record (up_at_the_end.why_not) and in words.
NOT_UP = {
    "none sent": "the game sent no frame",
    "cleared": "the game had cleared the panel",
    "expired": "the last frame had passed its expiry",
    "asleep": "the panel was asleep and showed nothing",
    "lost": "the panel had gone",
}


def pictures_target(folder: Path, within: Path) -> Path:
    """`folder`, resolved, as the place a session's pictures can go, or an
    error that says why not, before any session starts for it. It must be
    a folder inside the project `within`, wherever its name leads once
    links and `..` are followed: the pictures are written where the
    developer is working and nowhere else. Nothing is made here."""
    project = within.resolve()
    target = folder.resolve()
    if target == project or project not in target.parents:
        raise MdkError("E-SIM-FRONT-DISPLAY", f"--front-display must name a folder inside the project: {folder} is "
                       f"{'the project itself' if target == project else f'{target}, outside {project}'}.",
                       "Name a folder of the project, for example build/panel. No session was run.")
    if target.exists() and not target.is_dir():
        raise MdkError("E-SIM-FRONT-DISPLAY", f"--front-display names a file: {folder}.",
                       "Name the folder the pictures go in, for example build/panel.")
    if not target.parent.is_dir():
        raise MdkError("E-SIM-FRONT-DISPLAY", f"--front-display names a folder in {target.parent}, which is not a folder.",
                       "Make that folder first, or name one in a folder that exists.")
    return target


def unavailable() -> str:
    """"" where the endpoint can be made, else why not. Sequenced packets
    over a UNIX socket are Linux's; macOS has none."""
    if not hasattr(socket, "SOCK_SEQPACKET"):
        return "this system has no sequenced-packet sockets"
    try:
        socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET).close()
    except OSError as error:
        return f"this system gives no sequenced-packet UNIX socket ({error.strerror or error})"
    return ""


def parse(datagram: bytes, panel: Dict[str, Any]) -> Tuple[int, int, bytes]:
    """(kind, expiry in ms, payload) of one datagram; ValueError names why a
    console drops it, in MUN OS's own words for each reason."""
    if len(datagram) < HEADER.size:
        raise ValueError("short")
    magic, version, kind, flags, expiry, spare = HEADER.unpack_from(datagram)
    payload = datagram[HEADER.size:]
    if magic != MAGIC:
        raise ValueError("magic")
    if version != VERSION:
        raise ValueError("version")
    if flags or spare:
        raise ValueError("reserved")
    if kind == FRAME:
        if len(payload) != panel["width"] * panel["height"] // 2:
            raise ValueError("frame length")
        if expiry > panel["expiry_max_ms"]:
            raise ValueError("expiry")
    elif kind in (HELLO, CLEAR):
        if payload or expiry:
            raise ValueError("payload")
    else:
        raise ValueError("kind")
    return kind, expiry, payload


def hello_reply(panel: Dict[str, Any]) -> bytes:
    """What a console answers a hello with: the panel's width and height,
    its bits a pixel and the frames a second it shows."""
    depth = panel["levels"].bit_length() - 1
    return (HEADER.pack(MAGIC, VERSION, HELLO, 0, 0, 0)
            + struct.pack("<HHBBH", panel["width"], panel["height"], depth, panel["frames_per_second"], 0))


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png(frame: bytes, width: int, height: int, scale: int = 1) -> bytes:
    """A frame as the wire carries it (two pixels a byte, the left one in
    the high four bits, rows from the top) as an 8-bit greyscale PNG, each
    pixel `scale` across and down. A level n of 15 becomes n * 17 of 255:
    black stays black and full stays white."""
    rows = []
    for y in range(height):
        packed = frame[y * width // 2:(y + 1) * width // 2]
        row = bytearray()
        for byte in packed:
            row += bytes([(byte >> 4) * 17]) * scale + bytes([(byte & 15) * 17]) * scale
        rows += [b"\x00" + bytes(row)] * scale
    header = struct.pack(">IIBBBBB", width * scale, height * scale, 8, 0, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
            + _chunk(b"IEND", b""))


class Panel:
    """One session's endpoint. Made before the game starts, closed when the
    session ends; `record()` is then what the session's record says of it.

    A thread of its own serves it, so that a game is never slowed by the
    simulator's other work. Times are seconds from `begun` (time.monotonic
    of the session's start), as the record's stages are."""

    def __init__(self, path: Path, state: str = "present", pictures: Optional[Path] = None):
        self.panel = frontdisplay.record()
        self.path, self.state, self.pictures = Path(path), state, pictures
        self._begun = time.monotonic()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._conn: Optional[socket.socket] = None
        self.counts: Dict[str, Any] = {"hello": False, "received": 0, "different": 0, "refused": 0, "refusals": {},
                                       "cleared": 0, "second_connections": 0, "slots": 0, "unwritten": 0,
                                       "lost": False}
        self.expiries: List[int] = []
        self._last: Optional[bytes] = None      # the frame that is up, or None: nothing, or cleared
        self._last_expiry = 0
        self._last_at: Optional[float] = None
        self._slot = -1                         # the last 1 / rate slot in which a frame arrived
        self.failed: Optional[str] = None       # why a picture could not be written, if one could not
        self._written = 0
        self._last_written = False
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            self.listener.bind(str(self.path))
            self.listener.listen(1)
            self.listener.setblocking(False)
        except OSError:
            self.listener.close()
            raise
        self._run: Optional[Path] = None        # this session's own folder in `pictures`, made for its first picture
        self._closed = False
        self._selector = selectors.DefaultSelector()
        self._selector.register(self.listener, selectors.EVENT_READ, "listen")
        self._thread = threading.Thread(target=self._serve, name="front-display", daemon=True)
        self._thread.start()

    def environment(self) -> Dict[str, str]:
        return {self.panel["variable"]: str(self.path)}

    def lose(self) -> None:
        """The endpoint goes away, as when the console's service restarts:
        the connection is closed under the game and the socket's name
        removed. Nothing brings it back in this session."""
        self.finish()
        self.counts["lost"] = True
        self.close()

    def finish(self) -> None:
        """Stops serving and takes what the game has already put in the
        socket. Called when the game has ended, or just before the panel
        goes: the record then counts everything the game sent, however late
        the serving thread came to it, and not by how long anyone waited."""
        self._stop.set()
        self._thread.join(timeout=5)
        if self._closed or self._thread.is_alive() or self.state == "busy":     # busy: nothing is ever read
            return
        while self.attend(0):
            pass

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        if not self._closed and not self._thread.is_alive():
            self._closed = True
            self._selector.close()
        with self._lock:
            for sock in (self._conn, self.listener):
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass
            self._conn = None
        try:
            os.unlink(self.path)
        except OSError:
            pass

    def _serve(self) -> None:
        while not self._stop.is_set():
            self.attend(0.05)

    def attend(self, wait: float) -> bool:
        """Attends what is ready within `wait` seconds; whether anything was."""
        ready = self._selector.select(timeout=wait)
        for key, _ in ready:
            if key.data == "listen":
                self._accept(self._selector)
            else:
                self._receive(self._selector)
        return bool(ready)

    def _accept(self, selector: selectors.BaseSelector) -> None:
        try:
            conn, _ = self.listener.accept()
        except OSError:
            return
        with self._lock:
            if self._conn is not None:              # one connection a session: a second is closed, the first kept
                self.counts["second_connections"] += 1
                conn.close()
                return
            conn.setblocking(False)
            self._conn = conn
        if self.state != "busy":
            # A busy panel keeps the connection and never reads it: the game's socket fills, which is
            # the point. Watching it for what will not be read would keep this loop turning without rest.
            selector.register(conn, selectors.EVENT_READ, "game")

    def _receive(self, selector: selectors.BaseSelector) -> None:
        conn = self._conn
        if conn is None:
            return
        size = HEADER.size + self.panel["width"] * self.panel["height"] // 2
        while True:
            try:
                datagram = conn.recv(size + 1)
            except BlockingIOError:
                return
            except OSError:
                datagram = b""
            if not datagram:                        # the game closed it: a later connection is its next one
                selector.unregister(conn)
                conn.close()
                with self._lock:
                    self._conn = None
                return
            self._handle(conn, datagram)

    def _handle(self, conn: socket.socket, datagram: bytes) -> None:
        now = time.monotonic() - self._begun
        try:
            if len(datagram) > HEADER.size + self.panel["width"] * self.panel["height"] // 2:
                raise ValueError("oversized")
            kind, expiry, payload = parse(datagram, self.panel)
        except ValueError as refused:
            with self._lock:
                self.counts["refused"] += 1
                self.counts["refusals"][str(refused)] = self.counts["refusals"].get(str(refused), 0) + 1
            return
        with self._lock:
            if kind == HELLO:
                self.counts["hello"] = True
                try:
                    conn.send(hello_reply(self.panel))
                except OSError:
                    pass
            elif kind == CLEAR:
                self.counts["cleared"] += 1
                self._last = None
            else:
                self._frame(payload, expiry, now)

    def _frame(self, frame: bytes, expiry: int, now: float) -> None:
        counts = self.counts
        counts["received"] += 1
        self.expiries.append(expiry)
        slot = int(now * self.panel["frames_per_second"])
        if slot != self._slot:                      # the newest frame of a slot is the one a console shows
            self._slot = slot
            counts["slots"] += 1
        if frame != self._last:
            counts["different"] += 1
            if self.pictures is not None:
                if self._written < PICTURES_MAX:
                    self._written += 1
                    self._write(f"{self._written:04d}", frame)
                else:
                    counts["unwritten"] += 1
        self._last, self._last_expiry, self._last_at = frame, expiry, now

    def _own_folder(self) -> Path:
        """This session's folder for its pictures, made now if it is not yet:
        the first `run-NNNN` that does not exist in the folder asked for.
        Making it is what claims it (mkdir fails on a name that is there),
        so nothing in it is anyone else's, and nothing outside it is touched."""
        if self._run is None:
            if self.pictures is None:
                raise OSError("no folder was asked for")
            self.pictures.mkdir(exist_ok=True)
            for number in range(1, RUNS_MAX + 1):
                run = self.pictures / f"run-{number:04d}"
                try:
                    run.mkdir()
                except FileExistsError:
                    continue
                self._run = run
                break
            else:
                raise OSError(f"{self.pictures} already holds {RUNS_MAX} runs")
        return self._run

    def _write(self, name: str, frame: bytes) -> None:
        if self.pictures is None or self.failed:
            return
        width, height = self.panel["width"], self.panel["height"]
        try:
            folder = self._own_folder()
            for filename, scale in ((f"{name}.png", 1), (f"{name}@{SCALE}x.png", SCALE)):
                with open(folder / filename, "xb") as picture:      # never over a file that is there
                    picture.write(png(frame, width, height, scale))
        except OSError as error:                    # said in the record; the game goes on
            self.failed = f"{name}.png: {error.strerror or error}"

    def _up_at(self, ended_at: float, lost: bool):
        """(the frame that was showing when the game ended or None, why none
        was): the one rule the record, last.png and the summary all follow.
        A frame is showing if the game sent one and has not cleared it, its
        expiry has not passed, and the panel was there and awake."""
        with self._lock:
            last, last_expiry, last_at, received = self._last, self._last_expiry, self._last_at, self.counts["received"]
        if lost:
            return None, "lost"
        if not received:
            return None, "none sent"
        if last is None:
            return None, "cleared"
        if self.state == "asleep":
            return None, "asleep"
        if last_expiry and (last_at or 0) + last_expiry / 1000 <= ended_at:
            return None, "expired"
        return last, None

    def record(self, ended_at: float) -> Dict[str, Any]:
        """What the session's record says of the panel. `ended_at`: seconds
        from the panel's start at which the game ended. Called once, when
        the session is over: it writes last.png if a frame was up then."""
        with self._lock:
            counts, expiries = dict(self.counts), list(self.expiries)
            last_expiry = self._last_expiry
        up, why_not = self._up_at(ended_at, counts["lost"])
        if up is not None and not self._last_written:
            self._last_written = True
            self._write("last", up)
        shown = 0 if self.state == "asleep" else counts["slots"]
        said: Dict[str, Any] = {
            "api": self.panel["api"], "given": True, "state": self.state, "hello": counts["hello"],
            "frames": {"received": counts["received"], "different": counts["different"], "shown_at_most": shown,
                       "refused": counts["refused"], "refusals": dict(sorted(counts["refusals"].items()))},
            "cleared": counts["cleared"],
            "second_connections": counts["second_connections"],
            "expiry_ms": ({"least": min(expiries), "most": max(expiries), "none": expiries.count(0)} if expiries
                          else None),
            "up_at_the_end": {"frame": up is not None, "without_expiry": up is not None and last_expiry == 0,
                              "why_not": why_not},
            "not_shown_here": "a console's brightness, dimming, pixel shift and sleep",
        }
        if self.state == "lost":
            said["loss"] = {"requested": True, "triggered": counts["lost"]}
        if self.pictures is not None:
            said["pictures"] = {"folder": str(self._run) if self._run else None, "asked": str(self.pictures),
                                "written": self._written, "last": up is not None and not self.failed,
                                "unwritten": counts["unwritten"], "failed": self.failed}
        return said

    def since(self) -> float:
        """Seconds since this panel was made."""
        return time.monotonic() - self._begun


def trusted(part: Optional[Dict[str, Any]]) -> bool:
    """Whether what the run asked of the panel was done: a loss asked for
    was carried out, and the pictures asked for were written. The panel
    itself never decides how a session ended: it is an extra."""
    if not part or not part.get("given"):
        return True
    return part.get("loss", {"triggered": True})["triggered"] and not (part.get("pictures") or {}).get("failed")


def describe(part: Dict[str, Any]) -> List[str]:
    """The lines `mdk sim` says of a session's front display, and its
    advice: each line of advice comes from something counted in this
    session, never from a guess."""
    if not part.get("given"):
        return [f"  front display: none this session ({part['why']})"]
    frames, rate = part["frames"], frontdisplay.record()["frames_per_second"]
    lines = [f"  front display: {part['api']}, experimental; the panel took {frames['received']} frame(s), "
             f"{frames['different']} of them different" + (f", and cleared it {part['cleared']} time(s)"
                                                           if part["cleared"] else "")]
    if not part["hello"] and frames["received"]:
        lines.append("    the game sent no hello: it never learnt the panel's size or rate")
    if part["state"] == "busy":
        lines.append("    the panel was busy, as asked: nothing the game sent was read or answered")
    elif part["state"] == "asleep":
        lines.append("    the panel was asleep, as asked: frames were taken and none was shown; a console does not "
                     "tell the game")
    elif frames["received"] > frames["shown_at_most"]:
        lines.append(f"    the panel's rate is {rate} a second and a newer frame replaces one not yet shown: at that "
                     f"rate at most {frames['shown_at_most']} of the {frames['received']} can have been shown")
    loss = part.get("loss")
    if loss and loss["triggered"]:
        lines.append("    the panel went away once the game was ready, as asked: the game has none for the rest of "
                     "the session; what it did then is above")
    elif loss:
        lines.append("  E-SIM-NOT-DONE the simulator could not take the front display away: the game ended before "
                     "it said it was ready")
    if frames["refused"]:
        reasons = ", ".join(f"{count} {why}" for why, count in frames["refusals"].items())
        lines.append(f"    {frames['refused']} message(s) were not ones a console takes ({reasons}): it drops them "
                     "without a word")
    if part["second_connections"]:
        lines.append(f"    {part['second_connections']} connection(s) beyond the first were closed: a session has one")
    if part["up_at_the_end"]["without_expiry"]:
        lines.append("    a frame with no expiry was up when the game ended: on a console such a frame stays if the "
                     "game hangs; give each frame an expiry")
    pictures = part.get("pictures")
    if pictures and pictures["failed"]:
        lines.append(f"  E-SIM-FRONT-DISPLAY the pictures could not all be written ({pictures['failed']})")
    elif pictures and not pictures["written"]:
        lines.append(f"    no picture to write in {pictures['asked']}: the game sent none; nothing was made there")
    elif pictures:
        lines.append(f"    pictures in {pictures['folder']}: {pictures['written']} written, each with a copy {SCALE} "
                     "times the size" + (", and last.png, the one up at the end" if pictures["last"] else
                                         f"; no last.png: {NOT_UP[part['up_at_the_end']['why_not']]}"))
        if pictures["unwritten"]:
            lines.append(f"    {pictures['unwritten']} more were not written: {PICTURES_MAX} is the most a session keeps")
    lines.append(f"    not shown here: {part['not_shown_here']}")
    return lines
