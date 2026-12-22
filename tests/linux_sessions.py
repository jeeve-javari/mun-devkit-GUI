# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Sessions of a game that saves through the session service, with real
processes, where their end can be established: run on Linux (the SDK
environment) by test_session_end.py, which judges what this prints.

Each case runs one session of a small game that starts a helper process,
and prints, as one JSON line, what was seen once the simulator returned:
the record's parts, whether the helper is still there, what it had written,
what it was answered, and what the card gives the next session. Nothing
here decides a result."""

import json
import os
import subprocess  # nosec B404: only names DEVNULL for the game's output; the simulator starts the game
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "mdk"))

from mdk import osrepo, sim  # after the path above, on purpose

GAME = r'''
import json, os, pathlib, signal, socket, subprocess, sys
play = json.loads(os.environ["PLAY"])
out = pathlib.Path(os.environ["OUT"])
if play.get("display"):
    (out / "display").write_text(str((pathlib.Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]).is_socket()))
if play.get("ignore_term"):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if play.get("helper"):
    told, tell = os.pipe()
    helper = subprocess.Popen([sys.executable, os.environ["HELPER"], play["helper"], str(out),
                               os.environ["MUN_SAVE_SOCKET"], str(tell)], pass_fds=[tell], start_new_session=True)
    os.close(tell)
    os.read(told, 1)                        # the helper has its file open, half written
    if play["helper"] == "joined":
        helper.wait()
if "save" in play:
    with socket.socket(socket.AF_UNIX) as connection:
        connection.connect(os.environ["MUN_SAVE_SOCKET"])
        connection.sendall((json.dumps({"type": "save", "schema": 1, "data": play["save"]}) + "\n").encode())
        connection.makefile().readline()    # a held save is not answered while the session lasts
if play.get("ready"):
    pathlib.Path(os.environ["MUN_SIM_READY_FILE"]).touch()
    while True:
        signal.pause()
'''

# joined: finishes its file and leaves before the game does. late: is still
# there, its file half written, when the game leaves. stubborn: the same,
# and ignores SIGTERM. asks: the same, and asks for a save when told to end.
HELPER = r'''
import os, pathlib, signal, socket, sys
mode, out, address, tell = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])

def ask(number, frame):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.connect(address)
        connection.sendall(b'{"type": "save", "schema": 1, "data": {"late": true}}\n')
        (out / "answer").write_text(connection.makefile().readline())
    os._exit(0)

if mode == "asks":
    signal.signal(signal.SIGTERM, ask)
if mode == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
(out / "helper.pid").write_text(str(os.getpid()))
with open(out / "written", "wb", buffering=0) as unit:
    unit.write(b"A")
    os.write(tell, b"1")
    if mode == "joined":
        unit.write(b"B")
        sys.exit(0)
    while True:
        signal.pause()
'''

CASES = {
    "joined": ({"helper": "joined"}, {}),
    "late": ({"helper": "late"}, {}),
    "stubborn": ({"helper": "stubborn"}, {}),
    "asks": ({"helper": "asks"}, {}),
    "save held": ({"helper": "late", "save": {"n": 7}}, {"when": "saving", "hold": True}),
    "forced": ({"helper": "stubborn", "ignore_term": True, "ready": True}, {"when": "ready"}),
    "display": ({"helper": "late", "display": True}, {"profile": "linux-arm64-wayland-v0"}),
    "display lost": ({"helper": "late", "ready": True},
                     {"profile": "linux-arm64-wayland-v0", "lose_display": True}),
}


def state_of(pid: int):
    """The process's state letter, or None when it is gone."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_bytes()
    except FileNotFoundError:
        return None
    return stat[stat.rfind(b")") + 1:].split()[0].decode()


def run(name: str, play: dict, asked: dict, saves) -> dict:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        out = root / "out"
        out.mkdir()
        game, helper = root / "game", root / "helper"
        game.write_text(f"#!{sys.executable}\n{GAME}")
        game.chmod(0o700)
        helper.write_text(HELPER)
        card = sim.SimCard(root / "card", "mun.test", "1.0.0", saves)
        launch = sim.Launch(game, asked.get("profile", "linux-arm64-v0"), root=root, game_output=subprocess.DEVNULL,
                            extra_env={"PLAY": json.dumps(play), "OUT": str(out), "HELPER": str(helper)},
                            lose_display=asked.get("lose_display", False))
        record = sim.simulate(card, launch, sim.StopPolicy(when=asked.get("when"), timeout=60.0),
                              sim.SaveFaults(hold=asked.get("hold", False)), log=lambda line: None)
        # Read at once, before anything else can happen: what is there when the simulator has returned.
        pid = int((out / "helper.pid").read_text())
        seen = {"case": name, "status": sim.status(record), "result": record["result"], "stop": record["stop"],
                "ended": record.get("ended"), "saves": record.get("saves"), "display": record.get("display"),
                "helper": state_of(pid), "written": (out / "written").read_text(),
                "answer": json.loads((out / "answer").read_text()) if (out / "answer").exists() else None,
                "drew": (out / "display").read_text() if (out / "display").exists() else None}
        offered, data = card.offered()
        seen["next"] = json.loads(data)["payload"] if data is not None else None
        return seen


def main() -> int:
    saves = osrepo.mun_card(Path(os.environ["MUN_OS_DIR"])).saves
    for name, (play, asked) in CASES.items():
        print(json.dumps(run(name, play, asked, saves)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
