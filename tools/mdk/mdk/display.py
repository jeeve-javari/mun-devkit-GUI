# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The display server of a simulated session.

A profile whose games draw through a display server gets one from the
console: a compositor of its own for each session, with the game as its only
client. The simulator does the same with Weston and no screen behind it
(its headless backend): the game connects, makes its surface and draws as
it would, and nothing is shown. It is started before the game, on a socket
in a folder of the session's own, and stopped after it.

Weston is part of the SDK environment, so such a session runs there
(`mdk sim --container`, or a Linux ARM64 host that has it). It stands for a
console's compositor in what a game can ask of it, not in speed, and not in
what the console's own will be once MUN OS has chosen it."""

import os
import shutil
import struct
import subprocess  # nosec B404: starts the session's display server
import tempfile
import time
import zlib
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .errors import MdkError

SOCKET = "mun-display"
START_PATIENCE = 20.0  # seconds: bounds a compositor that never comes up; never decides a result
SCREENSHOT_PATIENCE = 20.0  # seconds: bounds a screenshot tool that never answers
PNG = b"\x89PNG\r\n\x1a\n"


def png_fault(data: bytes) -> Optional[str]:
    """Why `data` is not a whole PNG picture, or None when it is one: the
    signature, then chunks each of the length it says with the checksum it
    carries, the header first and the end last, and image data that unpacks
    to exactly the rows the header describes. A file cut short anywhere, or
    with anything after its end, is not whole."""
    if data[:8] != PNG:
        return "no PNG signature"
    at, kinds, packed, header = 8, [], b"", b""
    while at < len(data):
        if len(data) - at < 12:
            return "cut short in a chunk's frame"
        length, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + length]
        if len(body) != length or len(data) < at + 12 + length:
            return "cut short in a chunk"
        if zlib.crc32(kind + body) != struct.unpack(">I", data[at + 8 + length : at + 12 + length])[0]:
            return "a chunk's checksum does not match"
        kinds.append(kind)
        if kind == b"IHDR":
            header = body
        elif kind == b"IDAT":
            packed += body
        at += 12 + length
        if kind == b"IEND":
            break
    if not kinds or kinds[0] != b"IHDR" or kinds[-1] != b"IEND" or at != len(data) or len(header) != 13:
        return "no header first, no end last, or bytes after the end"
    width, height, depth, colour, _, _, interlace = struct.unpack(">IIBBBBB", header)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(colour)
    if width == 0 or height == 0 or channels is None or interlace != 0:
        return "a header this reader does not take"
    try:
        rows = zlib.decompress(packed)
    except zlib.error:
        return "its image data does not unpack"
    if len(rows) != height * (1 + (width * channels * depth + 7) // 8):
        return "its image data is not the size its header says"
    return None


def screenshot_target(target: Path) -> Path:
    """`target` as a place a picture can be written to, or an error that
    says why not, before any session starts for it."""
    if target.is_dir():
        raise MdkError(
            "E-SIM-SCREENSHOT",
            f"--screenshot names a folder: {target}.",
            "Name the file the picture goes in, for example build/screen.png.",
        )
    if not target.parent.is_dir():
        raise MdkError(
            "E-SIM-SCREENSHOT",
            f"--screenshot names a file in {target.parent}, which is not a folder.",
            "Make that folder first, or name a file in one that exists.",
        )
    return target


STOP_GRACE = 3.0


def command(mode: str) -> List[str]:
    """Weston with no screen, one output of `mode` ("WIDTHxHEIGHT") and the
    shell that gives its whole output to one client."""
    width, _, height = mode.partition("x")
    if not (width.isdigit() and height.isdigit()):
        raise MdkError("E-ARGUMENT", f"--display needs WIDTHxHEIGHT, not {mode!r}.")
    # The software renderer, so that there is a picture of the screen to take
    # (screenshot()); --debug is what lets a client ask for it.
    return [
        "--backend=headless",
        "--renderer=pixman",
        "--shell=kiosk",
        f"--socket={SOCKET}",
        f"--width={width}",
        f"--height={height}",
        "--no-config",
        "--idle-time=0",
        "--debug",
    ]


class Compositor:
    """A running display server and the folder its socket is in. The folder
    is the session's own: nothing else connects to this server."""

    def __init__(self, process: "subprocess.Popen[bytes]", runtime: Path):
        self.process = process
        self.runtime = runtime

    def environment(self) -> Dict[str, str]:
        """What a client needs to find this server."""
        return {"XDG_RUNTIME_DIR": str(self.runtime), "WAYLAND_DISPLAY": SOCKET}

    def alive(self) -> bool:
        return self.process.poll() is None

    def log(self) -> str:
        try:
            return (self.runtime / "weston.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def screenshot(self, target: Path) -> Optional[str]:
        """Write the screen as the display server has it now to `target`, a
        PNG. It is the server's own picture, not the game's account of what it
        drew. Returns None when `target` now holds that picture, and otherwise
        the reason it does not.

        Only `target` is ever given up, and only for a whole picture. The
        tool writes into a folder of this call's own; what it wrote is read
        as a PNG from its first byte to its last; it is then copied to a file
        beside `target` that this call creates and no other can have, and
        moved over `target` in one step. On any failure `target` is as it
        was, and so is every other file beside it, whatever it is called."""
        tool = shutil.which("weston-screenshooter")
        if tool is None:
            return "there is no screenshot tool here (weston-screenshooter)"
        if not self.alive():
            return "the display server was gone"
        staged: Optional[Path] = None
        try:
            shots = Path(tempfile.mkdtemp(prefix="shot-", dir=str(self.runtime)))
            done = subprocess.run(  # nosec B603: Weston's own tool by the full path which() found, no shell, no arguments
                [tool],
                cwd=str(shots),
                env={**self.environment(), "PATH": "/usr/local/bin:/usr/bin:/bin"},
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=SCREENSHOT_PATIENCE,
            )
            taken = sorted(shots.glob("*.png"))
            if done.returncode != 0 or not taken:
                said = done.stderr.decode("utf-8", "replace").strip().splitlines()
                return "the screenshot tool failed" + (f": {said[-1]}" if said else "")
            picture = taken[-1].read_bytes()
            fault = png_fault(picture)
            if fault is not None:
                return f"the screenshot tool wrote something that is not a whole PNG ({fault})"
            handle, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".part", dir=str(target.parent))
            staged = Path(name)
            with os.fdopen(handle, "wb") as beside:
                beside.write(picture)
            os.replace(staged, target)
            staged = None
        except subprocess.TimeoutExpired:
            return f"the screenshot tool did not answer within {SCREENSHOT_PATIENCE:g} s"
        except OSError as exc:
            return f"the picture could not be written: {exc}"
        finally:
            if staged is not None:  # this call's own file, and no other
                try:
                    staged.unlink()
                except OSError:
                    pass
        return None

    def stop(self) -> bool:
        """Return whether the server was still running when asked to stop."""
        if not self.alive():
            return False
        self.process.terminate()
        try:
            self.process.wait(timeout=STOP_GRACE)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        return True


def start(runtime: Path, mode: str, clock: Callable[[], float] = time.monotonic) -> Compositor:
    """Start the session's display server and return once a client can
    connect to it. `runtime` is made here, for this user alone."""
    weston = shutil.which("weston")
    if weston is None:
        raise MdkError(
            "E-SIM-DISPLAY",
            "This game's profile gives it a display server, and there is none to start here.",
            "Run the session in the SDK environment, which has one: `mdk sim --container`.",
        )
    arguments = command(mode)
    runtime.mkdir(mode=0o700)
    with open(runtime / "weston.log", "wb") as log:
        process = subprocess.Popen(  # nosec B603: Weston by the full path which() found, no shell, arguments made above
            [weston, *arguments],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env={"XDG_RUNTIME_DIR": str(runtime), "HOME": str(runtime), "PATH": "/usr/local/bin:/usr/bin:/bin"},
            # As the game: the terminal's Ctrl-C is mdk's to act on, and the display server is stopped
            # once the session is over, not under a game that is still being stopped.
            start_new_session=True,
        )
    compositor = Compositor(process, runtime)
    until = clock() + START_PATIENCE
    while not (runtime / SOCKET).is_socket():
        if not compositor.alive() or clock() >= until:
            said = compositor.log().strip().splitlines()[-6:]
            compositor.stop()
            raise MdkError(
                "E-SIM-DISPLAY",
                "The session's display server did not start.",
                "This is the simulator's own; the game was not started. Its last words follow.",
                "\n".join(said),
            )
        time.sleep(0.02)
    return compositor
