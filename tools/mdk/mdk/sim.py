# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A session simulator: run a game on a development computer with the
contracts a MUN console gives it, and nothing more.

What it reproduces, following MUN OS's documents (docs/runtime.md,
docs/saves.md) and the behaviour of its launcher and card service:

- the session's layout: a copy of the entry run with no arguments, `work/`
  as working directory and HOME, the facts in the environment;
- single-object saves: the restore rules, the request checks in their order,
  the stable codes with the console's sentences, one request per connection,
  one save at a time, the bounds on a line and on a payload and how they are
  measured, the envelope on the "card", the previous copy;
- the end of a session: SIGTERM, a grace period, SIGKILL; the result as the
  console words it (exited, failed, crashed).

It follows the MUN OS release named in mun-os.lock.json. An earlier console
may differ in a detail (the previews before v0.1.0-dev.5 measured a payload
with every character outside ASCII escaped, and read a shorter line).

What it does not reproduce, and therefore says nothing about: the sandbox
(user, device rules, read-only system, `noexec` content, memory and task
limits), the display, sound and input devices, the real card and its
failures, the shell. A game that passes here follows the contracts; whether
it runs on a console is established on a console.

Faults are injected by name (`fail`): the simulated console then answers a
save with that code, as the console would word it, or, for `closed`, closes
the connection without an answer. `no_space` here is an injected answer, not
a full file system."""

import errno
import functools
import json
import os
import selectors
import shutil
import signal
import socket
import subprocess  # nosec B404: starts the game a session is simulated for
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, cast

from . import dirsaves
from . import display as display_server
from . import ended
from . import frontpanel
from . import interrupt
from . import loaded
from . import osrepo
from .errors import MdkError
from .project import profile_record

SAVE_MAX_BYTES = 64 * 1024               # a game's payload, measured as compact JSON in UTF-8 (docs/saves.md)
# The request line the console accepts: the payload may spell every
# character as a \uXXXX escape, six bytes for one.
SAVE_LINE_MAX = 6 * SAVE_MAX_BYTES + 4096
JSON_MAX_DEPTH = 64                      # a line nested deeper is not read
SAVE_REQUEST_TIMEOUT = 10.0              # a connection that asks nothing for this long is closed
SAVE_CLIENTS_MAX = 8                     # connections held at once
SAVE_SERVICE_BOUND = 2.0                 # how long the save service is given to stop once its session is over
STOP_GRACE = ended.STOP_GRACE            # seconds between SIGTERM and SIGKILL (docs/runtime.md)
SAVE_FORMATS = {"earlier": "neptune-save/1", "mun": "mun-save/1"}
# The console's sentence for each code a card answers a save with.
CARD_FAULTS = {
    "no_space": "No hay espacio en la tarjeta para guardar la partida",
    "sync_failed": "La tarjeta devolvió un error al escribir",
    "write_failed": "No se pudo escribir la partida",
    "card_removed": "La tarjeta se retiró mientras se guardaba",
    "card_unavailable": "La tarjeta ya no está disponible",
    "card_mismatch": "La tarjeta activa no es la de la sesión",
    "save_path_unsafe": "La ruta de partidas de la tarjeta contiene un enlace o no es una carpeta",
}
# The card's code for a write that failed, by the system's error (an OSError may carry none): write_failed otherwise.
WRITE_FAILURES: Dict[Optional[int], str] = {errno.ENOSPC: "no_space", errno.EIO: "sync_failed"}
# Answered by the launcher before the card is asked.
LAUNCHER_FAULTS = {"reader_unavailable": "El lector de tarjetas no está disponible",
                   "save_failed": "El lanzador no pudo atender el guardado"}
TOO_LARGE = "La partida supera el tamaño permitido"
# Not a code: the console closes the connection without an answer, as it does
# when the session ends while a save is being asked.
CLOSED = "closed"
ANSWERED_FAULTS = {**CARD_FAULTS, **LAUNCHER_FAULTS}       # code -> the console's sentence
FAULTS = {**ANSWERED_FAULTS, CLOSED: "(the connection is closed without an answer)"}


class SimCard:
    """The save area of a card, as a directory: `<root>/saves/<id>/save.json`
    and its previous copy, written and read by the console's rules."""

    def __init__(self, root: Path, card_id: str, version: str, saves_rules, naming: str = "mun",
                 declared: Optional[Dict[str, Any]] = None):
        """`declared` is the card's declaration of directory saves, as MUN
        OS's rules name its parts (dirsaves.declared), for a card that has one."""
        self.root = Path(root)
        self.info = {"id": card_id, "version": version, **(declared or {})}
        self.format = SAVE_FORMATS[naming]
        self.rules = saves_rules            # mun_card.saves, from the MUN OS checkout
        self.insertion = uuid.uuid4().hex[:16]
        self.directory = self.root / "saves" / card_id

    # -- starting from no save --------------------------------------------
    def set_aside(self, tag: str) -> Optional[Path]:
        """Leave the card with no save, keeping what it held beside it under
        a name of this session's; gives that place, or None when the card
        held nothing. One rename: the card is whole or empty, never half."""
        aside = self.root.with_name(f"{self.root.name}.before-{tag}")
        try:
            os.rename(self.root, aside)
        except FileNotFoundError:
            return None
        return aside

    def put_back(self, aside: Path) -> None:
        """Undo `set_aside`, for a session that never began: nothing can have
        saved since, so the card's folder is at most an empty one."""
        if self.root.exists():
            self.root.rmdir()
        os.rename(aside, self.root)

    # -- reading ---------------------------------------------------------
    def _read(self, name: str) -> Optional[bytes]:
        path = self.directory / name
        if path.is_symlink() or not path.is_file():
            return None
        _, limit = self.rules.save_bounds(self.info)
        with open(path, "rb") as stream:
            return stream.read(limit + 1)

    def _parse_save(self, data: bytes):
        if self.info.get("saves_directory"):
            return self.rules.parse_envelope(data)
        return json.loads(data)

    def _is_envelope(self, data: Optional[bytes]) -> bool:
        _, limit = self.rules.save_bounds(self.info)
        if data is None or len(data) > limit:
            return False
        try:
            document = self._parse_save(data)
        except (ValueError, RecursionError):
            return False
        if not isinstance(document, dict) or document.get("format") != self.format:
            return False
        if document.get("payload_kind") == "files" or self.info.get("saves_directory"):
            # What a console restores and nothing less (docs/saves.md): this card's game, the schema and
            # the declared units, each with its size, its hash and its check. MUN OS's own rule.
            try:
                return self.rules.envelope_problem(document, self.info, self.format) is None
            except (ValueError, RecursionError):
                return False
        return True

    def _other_generation(self, data: Optional[bytes]) -> Optional[str]:
        try:
            document = self._parse_save(data) if data is not None else None
        except (ValueError, RecursionError):
            return None
        found = document.get("format") if isinstance(document, dict) else None
        return found if found in SAVE_FORMATS.values() and found != self.format else None

    def offered(self) -> "tuple[Dict[str, Any], Optional[bytes]]":
        """The save a session is given, by the console's restore rules, and
        what is said of it: nothing when there is none; the previous copy,
        marked, when the current one is missing or of the other naming
        generation and the previous one is a valid envelope. A save that is
        not intact is still handed to a single-object game, which reports
        it; a directory-save game cannot, so for it such a save falls back
        to the previous copy too, and is said to be damaged when there is
        none."""
        if not self.directory.is_dir():
            return {"present": False}, None
        data = self._read("save.json")
        other = self._other_generation(data)
        recovered = False
        if data is None or other or (self.info.get("saves_directory") and not self._is_envelope(data)):
            previous = self._read("save.json.prev")
            if previous is None or not self._is_envelope(previous):
                if other:
                    return {"present": True, "copied": False, "error": {
                        "code": "save_other_generation",
                        "message": "La partida de la tarjeta no corresponde a este juego"}}, None
                if data is not None:
                    return {"present": True, "copied": False, "error": {
                        "code": "save_damaged", "message": "La partida de la tarjeta está dañada",
                        "detail": "save.json no es una partida íntegra y no hay copia anterior válida"}}, None
                return {"present": False}, None
            data, recovered = previous, True
            document = self._parse_save(data)
            document["recovered_from"] = "save.json.prev"
            data = (json.dumps(document, ensure_ascii=False) + "\n").encode("utf-8")
        return {"present": True, "copied": True, "recovered": recovered, "bytes": len(data)}, data

    def restore(self, target: Path) -> Dict[str, Any]:
        """Give a single-object session its copy of the save it is offered."""
        outcome, data = self.offered()
        if data is not None:
            target.write_bytes(data)
            os.chmod(target, 0o600)
        return outcome

    # -- writing ---------------------------------------------------------
    def write(self, session: str, schema: int, payload: dict, kind: Optional[str] = None) -> Dict[str, Any]:
        """Write a save by the console's protocol: the new envelope under a
        temporary name, synced; the current one kept as save.json.prev (or
        set aside as damaged); one rename onto save.json; the directory
        synced. At every step the directory holds a loadable save. `kind` is
        the envelope's payload kind, for a save that is not one object."""
        envelope = {"format": self.format, "game": self.info["id"], "content_version": self.info["version"],
                    "schema": schema, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "session": session, "insertion": self.insertion, "payload": payload}
        if kind is not None:
            envelope["payload_kind"] = kind
        data = (json.dumps(envelope, ensure_ascii=False) + "\n").encode("utf-8")
        # The console measures what it is about to write against the bound it
        # reads with: a save it confirms is one it reads back whole.
        _, limit = self.rules.save_bounds(self.info)
        if len(data) > limit:
            return {"ok": False, "error": {"code": "save_too_large", "message": TOO_LARGE}}
        if kind is not None and not self._is_envelope(data):
            # Judged by the rule the next session restores with, before the card is touched: a save that
            # would not be given back is not put in the place of one that would.
            return {"ok": False, "error": {"code": "save_failed", "message": "El lanzador no pudo atender el guardado",
                                           "detail": "the save would not be restored by MUN OS's own rule"}}
        published = False
        temporary = self.directory / "save.json.tmp"
        current = self.directory / "save.json"
        unfinished = []
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if temporary.exists() or temporary.is_symlink():
                temporary.unlink()
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            unfinished.append(temporary)
            try:
                written = 0
                while written < len(data):
                    written += os.write(fd, data[written:])
                os.fsync(fd)
            finally:
                os.close(fd)
            if current.is_symlink() or current.exists():
                intact = current.is_file() and not current.is_symlink() and self._is_envelope(self._read("save.json"))
                keep = self.directory / ("save.json.prev" if intact else
                                         "save.json.damaged-" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()))
                if current.is_file() and not current.is_symlink():
                    link = Path(str(keep) + ".tmp")
                    if link.exists() or link.is_symlink():
                        link.unlink()
                    # A failed final rename can leave current and previous pointing at the same file.
                    # Renaming another link to that file over previous would leave the link in place.
                    if not (keep.is_file() and not keep.is_symlink() and keep.samefile(current)):
                        os.link(current, link)
                        unfinished.append(link)
                        os.replace(link, keep)
                        unfinished.remove(link)
                else:
                    os.replace(current, keep)
            os.replace(temporary, current)
            published = True
            unfinished.clear()
            directory_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as exc:
            for name in unfinished:
                try:
                    name.unlink()
                except OSError:
                    pass
            code = WRITE_FAILURES.get(exc.errno, "write_failed")
            if published and kind == "files":
                code = "save_unconfirmed"
                message = "No se pudo confirmar el guardado"
            else:
                message = CARD_FAULTS[code]
            return {"ok": False, "error": {"code": code, "message": message, "detail": str(exc)}}
        return {"ok": True, "bytes": len(data)}


def _too_deep(line: bytes, limit: int = JSON_MAX_DEPTH) -> bool:
    """Whether the JSON in `line` nests arrays and objects deeper than `limit`."""
    depth, inside, escaped = 0, False, False
    for byte in line:
        if inside:
            if escaped:
                escaped = False
            elif byte == 0x5C:
                escaped = True
            elif byte == 0x22:
                inside = False
        elif byte == 0x22:
            inside = True
        elif byte in b"[{":
            depth += 1
            if depth > limit:
                return True
        elif byte in b"]}":
            depth -= 1
    return False


class _LineReader:
    """Newline-delimited JSON as the console's launcher reads it: a malformed
    line, one nested too deep or one that is not an object is skipped without
    an answer; a line over the limit, finished or not, is a protocol break
    (OverflowError)."""

    def __init__(self, limit: int):
        self.buffer = bytearray()
        self.limit = limit

    def feed(self, data: bytes) -> List[dict]:
        self.buffer.extend(data)
        messages: List[dict] = []
        while True:
            newline = self.buffer.find(b"\n")
            if newline < 0:
                break
            if newline > self.limit:
                self.buffer.clear()
                raise OverflowError("line over the limit")
            line = bytes(self.buffer[:newline])
            del self.buffer[:newline + 1]
            if _too_deep(line):
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if isinstance(message, dict):
                messages.append(message)
        if len(self.buffer) > self.limit:
            self.buffer.clear()
            raise OverflowError("unfinished line over the limit")
        return messages


class SaveGate:
    """The session's save socket. One thread accepts connections and reads
    requests; each accepted save is written by a worker, and answered only if
    the session is still running when the card has answered.

    A slow card is simulated in two ways. `save_delay` makes each save take
    that long. `hold` keeps each save in the card until release() or the end
    of the session: for whoever needs the save to be in flight while
    something else happens, and to know it (wait_saving()), not to guess it
    from the time passed. Either way a save the card has taken is written
    when the session ends, as a console's card service finishes a write
    that is under way.

    `clock` is the time the service reads to close a connection that asks
    nothing: monotonic seconds."""

    def __init__(self, path: Path, card: SimCard, session: str, fail: Optional[Dict[str, int]] = None,
                 save_delay: float = 0.0, log: Callable[[str], None] = lambda line: None,
                 request_timeout: float = SAVE_REQUEST_TIMEOUT, hold: bool = False,
                 clock: Callable[[], float] = time.monotonic):
        self.path, self.card, self.session, self.log = Path(path), card, session, log
        self.request_timeout = request_timeout
        self.clock = clock
        self.fail = dict(fail or {})        # code -> how many more saves fail with it (-1: all)
        self.save_delay = save_delay
        self.hold = hold
        self.running = True                 # the session's state, as the launcher sees it
        self.saving = False
        self.saves: List[Dict[str, Any]] = []       # in the order the answers came
        # The same, in the order the game asked: an answer belongs to its request (asked()). A request is
        # entered when it is refused, or when the card is asked for it; one the card has not answered yet
        # is an empty entry here, and none in `saves`.
        self._requests: List[Dict[str, Any]] = []
        self._lock = threading.Lock()
        self._state = threading.Condition(self._lock)      # told when `saving` or `saves` change
        self._release = threading.Event()
        self._stop = threading.Event()
        self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._listener.bind(str(self.path))
        os.chmod(self.path, 0o600)
        self._listener.listen(8)
        self._listener.setblocking(False)
        self._thread = threading.Thread(target=self._serve, name="save-gate", daemon=True)
        self._thread.start()

    # -- the launcher's checks, in its order -------------------------------
    def _take_fault(self, codes) -> Optional[str]:
        with self._lock:
            for code in codes:
                left = self.fail.get(code, 0)
                if left:
                    if left > 0:
                        self.fail[code] = left - 1
                    return code
        return None

    def _record(self, save: Dict[str, Any], saving: Optional[bool] = None,
                asked: Optional[Dict[str, Any]] = None) -> None:
        """Note the answer to a request: to `asked`, its entry among the
        requests, or to a new one for a request refused as it was read."""
        with self._state:
            if asked is None:
                self._requests.append(save)
            else:
                asked.update(save)
                save = asked
            self.saves.append(save)
            if saving is not None:
                self.saving = saving
            self._state.notify_all()

    def request(self, message: dict, reply: Callable[[Optional[dict]], None]) -> None:
        def refuse(code: str, text: str) -> None:
            self._record({"ok": False, "code": code})
            reply({"type": "saved", "ok": False, "error": {"code": code, "message": text}})
        if not self.running:
            return refuse("no_session", "No hay una sesión de juego en curso")
        if self._take_fault((CLOSED,)):
            self._record({"ok": False, "code": CLOSED})
            return reply(None)
        # `save_failed` is the launcher's own: it could not attend the save, or
        # (MUN OS after v0.1.0-dev.5) could not hand it to the card service.
        # Nothing was written and the session is not left busy: the next save
        # is attended.
        fault = self._take_fault(LAUNCHER_FAULTS)
        if fault:
            return refuse(fault, LAUNCHER_FAULTS[fault])
        if message.get("type") != "save" or not isinstance(message.get("data"), dict):
            return refuse("save_invalid", "La petición de guardado no es válida")
        schema = message.get("schema")
        if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
            return refuse("save_invalid", "La versión del esquema de guardado no es válida")
        # Measured as the card will hold it: compact, in UTF-8, every
        # character as itself however the line spelt it. Text UTF-8 cannot
        # carry (half of a surrogate pair, which JSON can spell) is no save.
        try:
            size = len(json.dumps(message["data"], separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        except UnicodeEncodeError:
            return refuse("save_invalid", "La partida contiene texto que no se puede guardar")
        if size > SAVE_MAX_BYTES:
            return refuse("save_too_large", TOO_LARGE)
        # The session may have ended while the request was checked: whether it is
        # taken is decided under the lock end_session() takes, so a save is either
        # taken before the end (and written, and waited for) or refused once.
        with self._state:
            running, busy = self.running, self.saving
            if running and not busy:
                # Taken: the card is asked for it from now on. Until here it was only being checked,
                # which is no write sent, and no request left unanswered.
                asked: Dict[str, Any] = {}
                self._requests.append(asked)
                self.saving = True
                self._state.notify_all()
        if not running:
            return refuse("no_session", "No hay una sesión de juego en curso")
        if busy:
            return refuse("save_busy", "Ya hay un guardado en curso")

        def work() -> None:
            if self.hold or self.save_delay:
                # The card has the save and has not answered: until it is
                # released (or the session ends), or for as long as it takes.
                self._release.wait(None if self.hold else self.save_delay)
            fault = self._take_fault(CARD_FAULTS)
            if fault:
                outcome: Dict[str, Any] = {"ok": False, "error": {"code": fault, "message": CARD_FAULTS[fault]}}
            else:
                outcome = self.card.write(self.session, schema, message["data"])
            self._record({"ok": bool(outcome.get("ok")), **({"bytes": outcome["bytes"]} if outcome.get("ok")
                                                             else {"code": outcome["error"]["code"]})},
                         saving=False, asked=asked)
            if not self.running:
                self.log("save answered after the session ended; not delivered")
                return
            reply({"type": "saved", "ok": bool(outcome.get("ok")),
                   **({"bytes": outcome.get("bytes")} if outcome.get("ok") else {"error": outcome.get("error")})})
        try:
            threading.Thread(target=work, name="save", daemon=True).start()
        except (RuntimeError, OSError):
            # The save was taken and no writer exists to give the slot back: it is given back here, once, as
            # the launcher's own failure (nothing was written), so the session can end and the next save be
            # attended. A writer that did start is left to finish, as always.
            self._record({"ok": False, "code": "save_failed"}, saving=False, asked=asked)
            if self.running:
                reply({"type": "saved", "ok": False,
                       "error": {"code": "save_failed", "message": LAUNCHER_FAULTS["save_failed"]}})

    # -- what the session can be asked about, and told ---------------------
    def release(self) -> None:
        """The held card answers: the save in it, and every later one, goes on."""
        self._release.set()

    def wait_saving(self, timeout: Optional[float] = None) -> bool:
        """Wait until a save is in the card and unanswered. False if `timeout` passed first."""
        with self._state:
            return self._state.wait_for(lambda: self.saving, timeout)

    def wait_saves(self, count: int, timeout: Optional[float] = None) -> bool:
        """Wait until `count` requests have had their outcome (written, refused or closed)."""
        with self._state:
            return self._state.wait_for(lambda: len(self.saves) >= count, timeout)

    def wait_idle(self, timeout: Optional[float] = None) -> bool:
        """Wait until no save is in the card: what it took is written, or
        refused, and recorded. One that is held stays held: release it, or
        end the session, first. False if `timeout` passed first."""
        with self._state:
            return self._state.wait_for(lambda: not self.saving, timeout)

    def asked(self) -> List[Dict[str, Any]]:
        """Every request, in the order the game asked, each with its answer
        as in `saves`, or empty while it has none."""
        with self._state:
            return [dict(request) for request in self._requests]

    @property
    def confirmed(self) -> int:
        """How many saves the card holds by this session."""
        return sum(1 for save in list(self.saves) if save["ok"])

    # -- the socket --------------------------------------------------------
    def _serve(self) -> None:
        selector = selectors.DefaultSelector()
        selector.register(self._listener, selectors.EVENT_READ, None)
        # Per connection: its reader until it has asked (then None), and the
        # time by which a connection that has asked nothing is closed.
        readers: Dict[socket.socket, Optional[_LineReader]] = {}
        deadlines: Dict[socket.socket, float] = {}

        def drop(connection: socket.socket) -> None:
            readers.pop(connection, None)
            deadlines.pop(connection, None)
            try:
                selector.unregister(connection)
            except (KeyError, ValueError):
                pass
            connection.close()

        def send(connection: socket.socket, message: Optional[dict]) -> None:
            if message is None:             # closed without an answer
                return drop(connection)
            try:
                connection.setblocking(True)
                connection.settimeout(2.0)
                connection.sendall((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8", "replace"))
            except OSError:
                pass

        while not self._stop.is_set():
            for key, _ in selector.select(timeout=0.05):
                if key.fileobj is self._listener:
                    try:
                        connection, _ = self._listener.accept()
                    except OSError:
                        continue
                    if len(readers) >= SAVE_CLIENTS_MAX:
                        # Room is made by the connection silent for longest;
                        # one waiting for its answer stays.
                        silent = [held for held, reader in readers.items() if reader is not None]
                        if not silent:
                            connection.close()
                            continue
                        drop(min(silent, key=lambda held: deadlines[held]))
                    connection.setblocking(False)
                    readers[connection] = _LineReader(SAVE_LINE_MAX)
                    deadlines[connection] = self.clock() + self.request_timeout
                    selector.register(connection, selectors.EVENT_READ, None)
                    continue
                # Only the listener and the connections it accepted are registered.
                connection = cast(socket.socket, key.fileobj)
                reader = readers.get(connection)
                try:
                    data = connection.recv(65536)
                    # Anything after the request line is read and dropped.
                    requests = reader.feed(data) if (data and reader) else []
                except OverflowError:
                    # No save needs a line that long: the game is told, then dropped.
                    self._record({"ok": False, "code": "save_too_large"})
                    send(connection, {"type": "saved", "ok": False,
                                      "error": {"code": "save_too_large", "message": TOO_LARGE}})
                    drop(connection)
                    continue
                except OSError:
                    data, requests = b"", []
                if not data:
                    drop(connection)
                    continue
                for message in requests[:1]:            # one request per connection
                    readers[connection] = None
                    self.request(message, functools.partial(send, connection))
            now = self.clock()
            for connection in [held for held, reader in readers.items()
                               if reader is not None and now > deadlines[held]]:
                drop(connection)
        for connection in list(readers):
            drop(connection)
        selector.close()

    def end_session(self) -> None:
        """The game has stopped: no new saves, pending answers undelivered.
        A save the card already has is written."""
        with self._state:
            self.running = False
        self._release.set()

    @property
    def stopped(self) -> bool:
        """Whether the thread that reads requests has stopped. Until it has, a
        request it is refusing can still be added to `saves` (an answer it is
        sending to a game that does not read it holds it for a while); no
        save can be taken once the session is over."""
        return not self._thread.is_alive()

    def close(self) -> None:
        """Stop the service: the session ends if it had not, the thread that
        reads requests is told to stop and waited for up to
        SAVE_SERVICE_BOUND (`stopped` says whether it did), the socket goes."""
        self.end_session()
        self._stop.set()
        self._thread.join(timeout=SAVE_SERVICE_BOUND)
        self._listener.close()
        try:
            self.path.unlink()
        except OSError:
            pass


# What a session can be stopped at (`mdk sim --stop-when`): a state of its
# saves, read from the service, or the game's own word that it is ready: it
# creates the file whose path the simulator gives it in READY_VARIABLE. The
# path is the session's own and outside the game's working directory, so no
# file of the game's can be taken for it, and only a regular file counts. A
# console sets no such variable: this is the simulator's, so that a game
# that does not save can be stopped at a known moment and not after a guess
# of how long it takes to start.
READY_VARIABLE = "MUN_SIM_READY_FILE"
# What a console sets for a session (MUN OS's docs/runtime.md, *The game's environment*), and the
# simulator's own variable above. A run may add variables of the game's (--env), never one of these:
# a game that passes with a card ID, a home or a socket the run invented has shown nothing about a
# console, which gives it no say in them. Those a session of this kind leaves absent are kept absent.
# The console's language is told as MUN_LANGUAGE, and as the LANG and LANGUAGE an engine reads, by a
# MUN OS whose launcher has languages (osrepo.game_languages), and only with --language here: a run
# that set any of the three would pass its own language off as the console's.
SESSION_VARIABLES = ("MUN_CARD_ID", "MUN_CONTENT_VERSION", "MUN_SESSION", "MUN_RUNTIME_PROFILE", "MUN_CONTENT_DIR",
                     "MUN_SAVE_FILE", "MUN_SAVE_SOCKET", "MUN_DISPLAY_MODE", "MUN_MENU_ENTRY", "MUN_DISPLAY_SOCKET",
                     "MUN_LANGUAGE", "LANG", "LANGUAGE", "HOME", READY_VARIABLE)
# The option that chooses what the console would set, where the simulator has one.
SESSION_OPTIONS = {"MUN_DISPLAY_MODE": "--display WIDTHxHEIGHT", "MUN_MENU_ENTRY": "--menu-entry ID",
                   "MUN_LANGUAGE": "--language CODE", "LANG": "--language CODE", "LANGUAGE": "--language CODE"}


class Language(NamedTuple):
    """The console's language, as a MUN OS tells it to a game."""
    code: str       # MUN_LANGUAGE and LANGUAGE
    locale: str     # LANG


def console_language(mun_os: Path, asked: Optional[str]) -> Optional[Language]:
    """The language `--language` asks the session to tell the game, as the
    MUN OS at `mun_os` tells it; None when none is asked. Refused before any
    session when that MUN OS tells games no language, or not that one: a
    run never tells a game what its console would not."""
    if asked is None:
        return None
    languages = osrepo.game_languages(mun_os)
    if languages is None:
        raise MdkError("E-SIM-LANGUAGE", f"--language {asked}: the MUN OS in use ({mun_os}) tells games no language.",
                       "Without --language the session tells none, as that MUN OS does: a game then shows its own "
                       "default. A MUN OS that tells games the console's language takes it. No session was run and "
                       "the save is as it was.")
    if asked not in languages:
        raise MdkError("E-SIM-LANGUAGE", f"--language {asked}: the MUN OS in use does not have that language.",
                       "It has: " + ", ".join(sorted(languages)) + ". No session was run and the save is as it was.")
    return Language(asked, languages[asked])


def refuse_session_variables(extra_env: Dict[str, str]) -> None:
    """Refuse a run that asks for a variable of the session's own."""
    asked = [name for name in extra_env if name in SESSION_VARIABLES]
    if not asked:
        return
    instead = [f"{SESSION_OPTIONS[name]} for {name}" for name in asked if name in SESSION_OPTIONS]
    raise MdkError("E-SIM-ENV", f"--env {', '.join(name + '=...' for name in asked)}: the session sets "
                   f"{'that variable' if len(asked) == 1 else 'those variables'}, as a console does, and a run "
                   "cannot change or add one.",
                   ("Use " + ", ".join(instead) + ". " if instead else "") + "--env is for the game's own "
                   "variables. No session was run and the save is as it was.")
# A game that saves by directory has no save service (gate None): neither state about its saves is asked of it.
STOP_STATES: Dict[Optional[str], Callable[[Optional[SaveGate], Path], bool]] = {
    None: lambda gate, ready: False,
    "saving": lambda gate, ready: gate is not None and gate.saving,
    "saved": lambda gate, ready: gate is not None and gate.confirmed > 0,
    "ready": lambda gate, ready: ready.is_file() and not ready.is_symlink(),
}
# A game's first picture, which MUN OS's launcher notes where it can tell it (`first_image`,
# docs/runtime.md), is never noted by the simulator: what it sees is the game's own word that it is
# ready and, when asked, a picture of a display server's output, and neither is a picture on a screen.
# Why, by how the profile's games draw:
FIRST_IMAGE_UNSEEN = {
    "kms": "MUN OS tells it from the buffer the display card shows, and the simulator has no display card",
    "framebuffer": "nothing tells it for this profile, on a console either",
    "wayland": "the session's display server is not watched for it, and MUN OS has no rule for this profile; "
               "a --screenshot is what that server held when the game said it was ready",
}


# What became of the save the card offered, among a console's notes.
RESTORE_NOTES = {"save_damaged": "restore_damaged", "save_other_generation": "save_other_generation"}


def saving_notes(restore: Dict[str, Any], requests: List[Dict[str, Any]]) -> List[str]:
    """The notes a console's result carries for a game that saves through
    the session (MUN OS's docs/saves.md, "What the player is told"), from
    what this session's card was asked and answered (SaveGate.asked()):
    what was restored, then the last save the game asked for, in the order
    it asked. As the console's launcher does, a request answered save_busy,
    or no_session once the session is over, is not counted. The last one
    confirmed is `saved`; refused, `not_saved`; never answered,
    `save_unconfirmed`; beside either of those two, an earlier confirmed
    save is `saved_earlier`. What the simulator does not do (take a card
    out, lose a reader, restart a launcher) has no note here."""
    notes = ["restored_previous"] if restore.get("recovered") else []
    refused = restore.get("error", {}).get("code")
    if refused in RESTORE_NOTES:
        notes.append(RESTORE_NOTES[refused])
    counted = [request for request in requests if request.get("code") not in ("save_busy", "no_session")]
    if not counted:
        return notes + ["no_save_asked"]
    if counted[-1].get("ok"):
        return notes + ["saved"]
    notes.append("not_saved" if "ok" in counted[-1] else "save_unconfirmed")
    if any(request.get("ok") for request in counted[:-1]):
        notes.append("saved_earlier")
    return notes


def _result_of(returncode: int) -> Dict[str, Any]:
    """A session's result in the console's words (docs/runtime.md)."""
    if returncode == 0:
        return {"result": "exited", "exit_code": 0}
    if returncode > 0:
        return {"result": "failed", "exit_code": returncode}
    try:
        name = signal.Signals(-returncode).name
    except ValueError:
        name = str(-returncode)
    return {"result": "crashed", "signal": name}


@dataclass(frozen=True)
class Launch:
    entry: Path
    profile: str
    content: Optional[Path] = None
    display: Optional[str] = "1920x1080"
    extra_env: Optional[Dict[str, str]] = None
    console_env: bool = False
    root: Optional[Path] = None
    libraries: bool = False        # ask the loader what the game loads (loaded.py)
    game_output: Optional[Any] = None   # where the game's standard output goes; None: this process's own
    screenshot: Optional[Path] = None   # where to write the display server's picture once the game says it is ready
    lose_display: bool = False          # stop the display server once the game says it is ready: what does the game do?
    menu_entry: Optional[str] = None    # the option of the game's menu chosen (menu.chosen); None: Play
    panel: Optional[str] = None         # the front display's API the game declares (frontdisplay.declared), or None
    panel_state: Optional[str] = None   # what the panel does this session (frontpanel.STATES) or "absent"; None: present
    panel_pictures: Optional[Path] = None   # the folder to write the game's pictures in (--front-display)
    panel_within: Optional[Path] = None     # the project that folder must be inside
    mun_os: Optional[Path] = None       # the MUN OS whose list says what the profile promises (project.profile_record)
    cache: Optional[Path] = None        # the game's cache, kept between its sessions; None: one of this session's
    language: Optional[Language] = None     # the console's language to tell (console_language); None: none told


@dataclass(frozen=True)
class StopPolicy:
    """Relative times in seconds. A requested stop takes precedence over a simultaneous timeout."""
    after: Optional[float] = None
    timeout: Optional[float] = None
    when: Optional[str] = None


@dataclass(frozen=True)
class SaveFaults:
    fail: Optional[Dict[str, int]] = None
    delay: float = 0.0
    hold: bool = False


def run_session(entry: Path, card: SimCard, profile: str, content: Optional[Path] = None,
                display: Optional[str] = "1920x1080", extra_env: Optional[Dict[str, str]] = None,
                console_env: bool = False, stop_after: Optional[float] = None, timeout: Optional[float] = None,
                fail: Optional[Dict[str, int]] = None, save_delay: float = 0.0,
                root: Optional[Path] = None, log: Callable[[str], None] = print,
                stop_when: Optional[str] = None, hold_saves: bool = False) -> Dict[str, Any]:
    """Run one session of `entry` against `card` and return its record.

    The game is ended as the console ends it (SIGTERM, then SIGKILL after
    the grace period) `stop_after` seconds from its start, or when what
    `stop_when` names has happened: "saving" (a save is in the card,
    unanswered), "saved" (the card holds a save of this session) or "ready"
    (the game has created the file named in its READY_VARIABLE).
    `hold_saves` makes the card keep each save unanswered while the session
    lasts. `timeout` is the simulator's own bound for a run nobody stops,
    after which the game is ended the same way and the record says so."""
    launch = Launch(entry, profile, content=content, display=display, extra_env=extra_env,
                    console_env=console_env, root=root)
    return simulate(card, launch, StopPolicy(after=stop_after, timeout=timeout, when=stop_when),
                    SaveFaults(fail=fail, delay=save_delay, hold=hold_saves), log)


def simulate(card: SimCard, launch: Launch, policy: StopPolicy = StopPolicy(),
             faults: SaveFaults = SaveFaults(), log: Callable[[str], None] = print,
             fresh: bool = False) -> Dict[str, Any]:
    """Run one session, draining pending writes before returning the record.

    `fresh` starts it from a card with no save. What the card held is given
    up only once the game has been started: a session that is refused, or
    whose game or display server cannot start, leaves the card as it was.

    A card that declares directory saves gets the session dirsaves.py
    describes: no save file and no save service, its units given back before
    the game starts and one capture once every process of the game is gone."""
    plan = _judge(card, launch, policy, faults)
    session = _Session(card, launch, plan, log)
    # From here a person's stop (Ctrl-C, SIGTERM or a closed terminal) is noted rather than obeyed at
    # once: the game is stopped as a console stops it, the session is accounted for as any other, and
    # the record says so (interrupt.py). Before the game starts, nothing is run.
    with interrupt.Taken(session.asked.append):
        try:
            environment = session.prepare(fresh, faults)
            stop = session.run(environment, policy)
            session.account(stop)
        finally:
            # Whatever ended this function (an error, an interruption), no game is
            # left running, no display server, no socket and no folder.
            session.close()
    return session.record


@dataclass(frozen=True)
class _Plan:
    """What a session may be, found by _judge before anything is touched."""
    by_directory: bool              # the card declares directory saves (dirsaves.py)
    tracked: bool                   # every process of the game is followed to its end (ended.py)
    no_panel: str                   # why a game that declares the front display gets none, or ""
    record_of: Dict[str, Any]       # the runtime profile's record (project.profile_record)


def _judge(card: SimCard, launch: Launch, policy: StopPolicy, faults: SaveFaults) -> _Plan:
    """Refuse a session that cannot be run as asked, before anything is
    touched: the save, the card and this computer stay as they were."""
    profile, stop_when = launch.profile, policy.when
    if stop_when not in STOP_STATES:
        raise MdkError("E-ARGUMENT", f"Unknown state to stop at: {stop_when!r}.",
                       "Known: " + ", ".join(state for state in STOP_STATES if state) + ".")
    by_directory = bool(card.info.get("saves_directory"))
    tracked = _ends_tracked(by_directory, policy, faults, launch)
    refuse_session_variables(launch.extra_env or {})
    no_panel = _front_display_asked(launch)
    record_of = profile_record(profile, launch.mun_os)
    session_of = record_of["session"]
    entry = Path(launch.entry)
    if not entry.is_file():
        raise MdkError("E-ENTRY", f"The entry {entry} does not exist.", "Build the project first (`mdk build`).")
    if launch.lose_display and session_of["display"] != "wayland":
        raise MdkError("E-SIM-DISPLAY", f"The profile {profile} has no display server to lose.",
                       "--lose-display is for a profile whose games draw through one.")
    if launch.screenshot is not None:
        if session_of["display"] != "wayland":
            raise MdkError("E-SIM-SCREENSHOT", f"The profile {profile} has no display server to take a picture from.",
                           "--screenshot is for a profile whose games draw through one.")
        display_server.screenshot_target(Path(launch.screenshot))
    return _Plan(by_directory, tracked, no_panel, record_of)


class _Session:
    """One session, from the folder it is given to its record. Each step
    keeps what it makes on the object (the game's copy, the save set aside,
    the save service, the panel, the display server, the game's processes),
    so that close() takes all of it away whatever ended the session: an
    error, an interruption or its end. Used once, from one thread."""

    def __init__(self, card: SimCard, launch: Launch, plan: _Plan, log: Callable[[str], None]):
        self.card, self.launch, self.plan, self.log = card, launch, plan, log
        self.session_of = plan.record_of["session"]
        # A short path: a UNIX socket's name is limited to about 100 bytes.
        self.holder = tempfile.mkdtemp(prefix="mun-", dir=str(launch.root) if launch.root else None)
        self.name = "s" + uuid.uuid4().hex[:10]
        self.dest = Path(self.holder) / self.name
        self.work = self.dest / "work"
        self.work.mkdir(parents=True)
        self.ready = self.dest / "ready"
        self.record: Dict[str, Any] = {"session": self.name, "profile": launch.profile, "card": card.info["id"],
                                       "menu_entry": launch.menu_entry,
                                       "language": launch.language.code if launch.language else None}
        # The steps the simulator takes, in seconds from here, named as the console's launch record names
        # the same steps (docs/runtime.md). The game's word that it is ready is kept apart, and no first
        # picture is ever noted (FIRST_IMAGE_UNSEEN).
        self.begun = time.monotonic()
        self.started = self.begun                   # the game's start, once run() has started it
        self.stages: Dict[str, float] = {}
        self.record.update(stages=self.stages, ready=None,
                           first_image={"seen": False, "why": FIRST_IMAGE_UNSEEN[self.session_of["display"]]})
        self.gate: Optional[SaveGate] = None
        self.panel: Optional[frontpanel.Panel] = None
        self.compositor: Optional["display_server.Compositor"] = None
        self.process: Optional["subprocess.Popen[bytes]"] = None
        self.earlier: Optional[Path] = None                     # what the card held, while it can still be given back
        self.kept: Optional[dirsaves.DirectorySaves] = None     # the directory saves of a card that declares them
        self.processes: Optional[ended.Session] = None          # and the processes of its game
        self.taken: Dict[str, Any] = {}                         # what was done of the display server, as asked
        self.asked: List[int] = []                              # the signals of a person's stop, as they came

    def said(self, line: str) -> None:
        self.log(f"session {self.name}: {line}")

    def reached(self, stage: str) -> None:
        self.stages[stage] = round(time.monotonic() - self.begun, 3)

    def prepare(self, fresh: bool, faults: SaveFaults) -> Dict[str, str]:
        """Stage the game and what a console gives its session, and return the
        game's environment. A fresh session's save is set aside here and given
        up only once the game has started (run())."""
        game = self.dest / "game"
        shutil.copyfile(Path(self.launch.entry), game)
        os.chmod(game, 0o500)                       # the console's copy is read-only; here, the user's alone
        self.reached("staged")
        if fresh:
            try:
                self.earlier = self.card.set_aside(self.name)
            except OSError as exc:
                raise MdkError("E-SIM-FRESH", f"The save in {self.card.root} could not be set aside to start from "
                               f"none: {exc.strerror or exc}.", "It was left as it was. Check that the folder that "
                               "holds it can be written to, or run without --fresh to go on from that save.")
        environment = self._environment(self._facts())
        self._services(environment, faults)
        return environment

    def _facts(self) -> Dict[str, str]:
        """What the console tells the game (MUN_*, without the prefix), with
        the save it gives it: a save file and the save service, or the game's
        directory saves."""
        card, launch, work = self.card, self.launch, self.work
        facts = {"CARD_ID": card.info["id"], "CONTENT_VERSION": card.info["version"], "SESSION": self.name,
                 "RUNTIME_PROFILE": launch.profile}
        if self.plan.by_directory:
            # Said before the game runs, and kept in the record: what this session does not show.
            self.said(dirsaves.LIMITS)
            self.kept = dirsaves.DirectorySaves(card, self.said)
            self.record["directory_saves"] = {"mode": dirsaves.MODE, "limits": dirsaves.LIMITS,
                                              "directory": card.info["saves_directory"],
                                              "restore": self.kept.prepare(work)}
        else:
            self.record["restore"] = card.restore(work / "save.json")
            facts.update(SAVE_FILE=str(work / "save.json"), SAVE_SOCKET=str(self.dest / "save.sock"))
        if launch.content is not None:
            facts["CONTENT_DIR"] = str(Path(launch.content).resolve())
        if launch.display and self.session_of["display_mode"]:
            facts["DISPLAY_MODE"] = launch.display
        if launch.menu_entry is not None:           # Play sets no such variable, not even an empty one
            facts["MENU_ENTRY"] = launch.menu_entry
        if launch.language is not None:             # none told sets none, as a MUN OS that tells no language
            facts["LANGUAGE"] = launch.language.code
        return facts

    def _environment(self, facts: Dict[str, str]) -> Dict[str, str]:
        """The game's whole environment from the console's facts, and the
        display server a profile whose games draw through one gives them."""
        launch, work = self.launch, self.work
        environment = {"MUN_" + name: value for name, value in facts.items()}
        environment["HOME"] = str(work)
        if launch.language is not None:
            # As MUN OS's launcher tells it, also in the variables an engine reads (Godot's OS.get_locale()).
            environment.update(LANG=launch.language.locale, LANGUAGE=launch.language.code)
        environment[READY_VARIABLE] = str(self.ready)
        environment["PATH"] = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
        if launch.console_env:
            environment.update(self.session_of["environment"])
        for name, value in _silent_sound(self.dest, self.record).items():
            environment.setdefault(name, value)             # what the console's session says stays
        environment.update(launch.extra_env or {})          # the game's own, and what it reads of SDL's or OpenAL's
        if launch.libraries:
            environment.update(loaded.environment(self.dest))
        if self.session_of["display"] == "wayland":
            # The console gives such a game a display server of its own; so does the simulator.
            self.compositor = display_server.start(self.dest / "runtime", launch.display or "1920x1080")
            environment.update(self.compositor.environment())
            environment["XDG_CACHE_HOME"] = str(self._cache())
        return environment

    def _cache(self) -> Path:
        """The game's cache, for a profile whose games draw through a display
        server: the one the run names, kept between the game's sessions as the
        profile's proposal keeps one (its shaders, the graphics driver's), or
        else one of this session's. Never inside the card's folder: a cache is
        regenerable and no save, and --fresh gives up the saves, not it. Made
        before the game starts, as a console gives it.

        A named cache that cannot be used (a file where it or a folder above
        it should be, or a folder this user cannot write to) costs the game
        nothing but the time to make it again: the session says so and has one
        of its own, and whatever is at that path is left as it was."""
        own = self.work / ".cache"
        named = self.launch.cache
        if named is not None:
            try:
                named.mkdir(mode=0o700, parents=True, exist_ok=True)
                if os.access(named, os.W_OK | os.X_OK):
                    return named
                why = "this user cannot write to it"
            except OSError as exc:
                why = exc.strerror or str(exc)
            self.said(f"the cache {named} cannot be used ({why}); this session has one of its own instead, "
                      "gone with it, and what is at that path was left as it was")
        own.mkdir(mode=0o700, exist_ok=True)
        return own

    def _services(self, environment: Dict[str, str], faults: SaveFaults) -> None:
        """The save service, the front display and the following of the game's
        processes, each added to `environment` as it needs."""
        if self.kept is None:
            self._save_service(faults)
        if self.launch.panel:
            self._front_display(environment)
        if self.plan.tracked:
            self._follow_processes()

    def _save_service(self, faults: SaveFaults) -> None:
        """The session's save service, for a game that saves through it."""
        try:
            self.gate = SaveGate(self.dest / "save.sock", self.card, self.name, fail=faults.fail,
                                 save_delay=faults.delay, hold=faults.hold, log=self.said)
        except OSError as exc:
            # The session's folder is made under the temporary folder this computer names (TMPDIR).
            # Python refuses a path past a UNIX socket's limit itself, with no error number; the
            # system's own refusals (no permission, a file system without sockets) carry one, and
            # a shorter path would not help them.
            remedy = ("A UNIX socket's path is limited to about 100 bytes: point TMPDIR at a folder "
                      "with a shorter path" if exc.errno is None else
                      "Point TMPDIR at a folder where this user may make a UNIX socket")
            raise MdkError("E-SIM-TEMPORARY", f"The session's save socket could not be made at "
                           f"{self.dest / 'save.sock'} ({exc.strerror or exc}).",
                           f"{remedy} and run it again. No session was run.") from exc

    def _front_display(self, environment: Dict[str, str]) -> None:
        """The panel of a game that declares one, or the record of why it has
        none this session."""
        launch, no_panel = self.launch, self.plan.no_panel
        if no_panel:
            # A console without a panel, or one that gives this game none: no variable at all.
            self.said(f"front display: none this session ({no_panel}); the game runs as on a console without one")
            self.record["front_display"] = {"api": launch.panel, "given": False, "state": "absent", "why": no_panel}
            return
        try:
            self.panel = frontpanel.Panel(self.dest / "display.sock", launch.panel_state or "present",
                                          _pictures_folder(launch))
        except OSError as exc:
            raise MdkError("E-SIM-FRONT-DISPLAY", f"The session's front display could not be made "
                           f"({exc.strerror or exc}).", "No session was run and the save is as it was. Check "
                           "that the folder for the pictures can be written to.") from exc
        environment.update(self.panel.environment())

    def _follow_processes(self) -> None:
        """Begin following the game's processes: everything already running
        (the display server) is not the game's."""
        self.processes = ended.Session()
        try:
            self.processes.begin()
        except OSError as exc:
            raise MdkError("E-SIM-PROCESSES", f"The game's processes cannot be told apart from the others: "
                           f"the process table could not be read before the game started ({exc}).",
                           "No session was run and the save is as it was. Run it again once the process "
                           "table can be read.") from exc

    def run(self, environment: Dict[str, str], policy: StopPolicy) -> Dict[str, Any]:
        """Start the game and wait for it to end, stopping it as `policy` says;
        return how it was stopped. Once the game has started, the save a fresh
        session set aside is given up."""
        entry = Path(self.launch.entry)
        if self.asked:                              # stopped while it was being prepared: close() puts the save back
            raise interrupt.Interrupted(self.asked[0])
        self.started = time.monotonic()
        try:
            # In a session of its own, as a console starts a game (a service with no terminal): the
            # terminal's Ctrl-C reaches mdk alone, which stops the game as a console does.
            process = subprocess.Popen(  # nosec B603: the developer's own entry, no arguments, no shell: running it is what a session is
                [str(self.dest / "game")], cwd=str(self.work), env=environment, stdin=subprocess.DEVNULL,
                stdout=self.launch.game_output, start_new_session=True)
        except OSError as exc:
            if exc.errno == errno.ENOEXEC:
                raise MdkError("E-HOST-ARCH", f"{entry} cannot run on this computer.",
                               "A MUN game is an AArch64 Linux program; run it in the SDK's environment "
                               "with `mdk sim --container`.", str(exc))
            raise MdkError("E-START", f"The game could not be started: {exc}.")
        self.process = process
        self.reached("running")
        if self.earlier is not None:                # the session has begun: the earlier save is given up
            shutil.rmtree(self.earlier, ignore_errors=True)
        return self._wait(process, policy, self._when_ready())

    def _when_ready(self) -> Callable[[], None]:
        """What is done once, when the game says it is ready: the moment noted,
        and the picture taken, the display server or the panel lost, as the
        run asked."""
        launch, compositor = self.launch, self.compositor
        shot: Optional[Callable[[], Any]] = None
        if compositor is not None and launch.screenshot is not None:
            shot = functools.partial(_take_picture, compositor, Path(launch.screenshot), self.taken)
        if compositor is not None and launch.lose_display:
            shot = functools.partial(_then, shot, functools.partial(_lose, compositor, self.taken))

        def when_ready() -> None:
            self.record["ready"] = round(time.monotonic() - self.begun, 3)
            if shot is not None:
                shot()
            if self.panel is not None and self.panel.state == "lost":
                self.panel.lose()
        return when_ready

    def _wait(self, process: "subprocess.Popen[bytes]", policy: StopPolicy,
              when_ready: Optional[Callable[[], Any]]) -> Dict[str, Any]:
        """Wait for the game to end, stopping it as `policy` says. `when_ready`
        is called once, when the game has said it is ready (the file is looked
        for every 20 ms while the game runs) and before any stop. One look a
        round serves both: a stop at that word (`--stop-when ready`) never
        comes without what the word asks for, whenever in a round it came.

        A session's display server is watched while the game runs. If it is
        lost, the session is over whatever the game goes on doing: the game is
        ended as on any stop, with the reason "display_lost", and never waited
        for longer than the grace period.

        A person's stop (interrupt.py) comes before any other reason, and
        the game is ended as on any stop. A second one does not cut the
        grace period short: a console gives it in full."""
        stop: Dict[str, Any] = {"requested": False}
        while process.poll() is None:
            now = time.monotonic()
            said = STOP_STATES["ready"](self.gate, self.ready)
            if when_ready is not None and said:
                when_ready()
                when_ready = None
            reason = self._why(policy, now, said)
            if reason is None:
                time.sleep(0.02)
                continue
            stop = {"requested": True, "reason": reason, "signal": "SIGTERM"}
            if reason == "interrupted":
                stop["interrupt"] = signal.Signals(self.asked[0]).name
            asked = time.monotonic()
            stop["killed"] = _end(process)
            if not stop["killed"]:
                stop["seconds_to_end"] = round(time.monotonic() - asked, 3)
        return stop

    def _why(self, policy: StopPolicy, now: float, said: bool) -> Optional[str]:
        """Why the game is to be stopped at `now`, if it is: a person's stop,
        a lost display server, a stop `policy` asks for, then its time limit.
        `said` is this round's one look at the game's word: looked at a second
        time, a word said meanwhile would stop the game before its picture."""
        if self.asked:
            return "interrupted"
        if self.compositor is not None and not self.compositor.alive():
            return "display_lost"
        at_stop = said if policy.when == "ready" else STOP_STATES[policy.when](self.gate, self.ready)
        if (policy.after is not None and now >= self.started + policy.after) or at_stop:
            return "stop"
        if policy.timeout is not None and now >= self.started + policy.timeout:
            return "timeout"
        return None

    def account(self, stop: Dict[str, Any]) -> None:
        """Write the session's record once the game has ended: its result and
        stop, then each part the simulator gave it, every part judged only
        once nothing of the game can still change it."""
        record, launch = self.record, self.launch
        if self.panel is not None:
            self.panel.finish()             # the game has ended: what it left in the socket is counted too
            record["front_display"] = self.panel.record(self.panel.since())
        if self.gate is not None:
            # The session is over: a save asked for from now on is refused, and one the card has already
            # taken goes on, as on a console.
            self.gate.end_session()
        record.update(_result_of(cast("subprocess.Popen[bytes]", self.process).returncode))
        self.reached("result")
        record["seconds"] = round(time.monotonic() - self.started, 3)
        record["stop"] = stop
        if self.processes is not None:
            # What the game left running is ended as a console ends it, before anything of the session
            # is accounted for: nothing of the game outlives the run.
            record["ended"] = self.processes.end()
            self.processes = None
        if self.gate is not None:
            self.gate.wait_idle()                   # a write under way finishes, as the console accounts for it
        if self.kept is not None:
            # The game's own result is above and stays as it is, whatever it was: what becomes of its
            # files is judged apart, and only once nothing of the game can still be writing them.
            part = record["directory_saves"]
            over = record["ended"]
            part["capture"] = self.kept.capture(self.name) if over["verified"] else dirsaves.unverified(over)
            record["notes"] = part["notes"] = dirsaves.notes(part)
        if launch.libraries:
            record["libraries"] = loaded.judge(loaded.read(self.dest), self.plan.record_of)
        if self.compositor is not None:
            record["display"] = self._display(self.compositor, stop)

    def _display(self, compositor: "display_server.Compositor", stop: Dict[str, Any]) -> Dict[str, Any]:
        """The display server's part of the record."""
        launch = self.launch
        # Lost: gone while the game ran (the session was then ended), or found gone at its end.
        shown: Dict[str, Any] = {"server": "weston, headless", "mode": launch.display or "1920x1080",
                                 "lost": stop.get("reason") == "display_lost" or not compositor.alive()}
        if launch.lose_display:
            # Asked for and done are two things: a game that ends before it
            # says it is ready leaves the loss asked for and never tried.
            shown["loss"] = {"requested": True, "triggered": bool(self.taken.get("lost_on_request"))}
        if launch.screenshot is not None:
            # Asked for by name: it is there, whole and new, or the record says why it is not.
            failed = self.taken["failed"] if self.taken.get("asked") else "the game ended before it said it was ready"
            shown["screenshot"] = {"file": str(launch.screenshot), "taken": failed is None,
                                   **({} if failed is None else {"reason": failed})}
        return shown

    def close(self) -> None:
        """Take away what the session made: the game if it still runs, the
        display server, the panel, the save service (its count goes into the
        record), what the game left running, and the session's folder. A
        fresh session's save goes back on the card when the game never
        started."""
        process, record = self.process, self.record
        if process is not None and process.poll() is None:
            _end(process)
        if self.compositor is not None:
            self.compositor.stop()
        if self.panel is not None:
            self.panel.close()
        if self.gate is not None:
            # The saves are counted once the service has stopped: a request it was still refusing is
            # among them. If it was not seen to stop, the count may be short, and the record says so.
            self.gate.close()
            record["save_service"] = {"stopped": self.gate.stopped}
            record["saves"] = list(self.gate.saves)
            record["notes"] = saving_notes(record["restore"], self.gate.asked())
        if self.processes is not None and process is not None:
            self.processes.end()                    # nothing of the game outlives an interrupted session either
        if self.kept is not None:
            self.kept.close()
        if self.earlier is not None and process is None:
            try:
                self.card.put_back(self.earlier)
            except OSError as exc:                  # said, and never in the place of what ended the session
                self.log(f"session {self.name}: the save the card held could not be put back ({exc}); "
                         f"it is in {self.earlier}")
        shutil.rmtree(self.holder, ignore_errors=True)


def status(record: Dict[str, Any]) -> int:
    """The exit status of `mdk sim` for a session's record: 0 when the game
    exited with 0 by itself or on a stop, and the simulator's own parts held;
    3 when the game failed, crashed or had to be killed; 4 when the game's
    own result is good and the session is still not one to trust: its display
    server was lost under it (asked for with --lose-display or not), or
    something the run asked of the simulator was not done: a picture not
    taken, a loss of the display never tried, the game's processes not all
    seen to end, the save service not seen to stop (its count of saves may
    be short), or the directory saves of a game that declares them not
    copied (the capture was refused, or the session was not seen to end).
    The record has each apart.

    A session a person stopped (Ctrl-C, SIGTERM or a closed terminal; the
    record's `stop.interrupt`) ends with 128 + that signal's number, 130 for
    Ctrl-C, whatever the rest of the record says."""
    if record["stop"].get("interrupt"):
        return interrupt.status(signal.Signals[record["stop"]["interrupt"]])
    if record["result"] != "exited" or record["stop"].get("killed"):
        return 3
    shown = record.get("display", {})
    unmet = (not shown.get("screenshot", {"taken": True})["taken"]         # a picture asked for and not taken
             or not shown.get("loss", {"triggered": True})["triggered"])   # a loss asked for and never tried
    over = (record.get("ended", {"verified": True})["verified"]
            and record.get("save_service", {"stopped": True})["stopped"])
    if shown.get("lost") or unmet or not over or not dirsaves.trusted(record.get("directory_saves")):
        return 4
    if not frontpanel.trusted(record.get("front_display")):     # asked of the panel and not done
        return 4
    return 0


def _front_display_asked(launch: Launch) -> str:
    """Why this session has no front display, or "" when it has one or the
    game declares none. What the run asks of a panel that cannot be there is
    refused before anything is touched: a game that declares none has no
    panel on a console either, and elsewhere than Linux there is no socket
    of the kind to give it."""
    asked = launch.panel_state is not None or launch.panel_pictures is not None
    if launch.panel is None:
        if asked:
            raise MdkError("E-SIM-FRONT-DISPLAY", "The project declares no front display, so a console gives its "
                           "game none and there is nothing to capture or to change the state of.",
                           'Declare it in mun-project.toml ([front_display] api = "mun-display/1"), or run '
                           "without --front-display and --front-display-state. No session was run.")
        return ""
    if launch.panel_state is not None and launch.panel_state != "absent" and launch.panel_state not in frontpanel.STATES:
        raise MdkError("E-ARGUMENT", f"Unknown state of the front display: {launch.panel_state!r}.",
                       "Known: " + ", ".join(frontpanel.STATES) + ", absent.")
    if launch.panel_state == "absent":
        if launch.panel_pictures is not None:
            raise MdkError("E-SIM-FRONT-DISPLAY", "--front-display with --front-display-state absent: a session "
                           "without a panel has no pictures to write.", "Ask for one or the other.")
        return "asked for with --front-display-state absent"
    if launch.panel_pictures is not None:
        _pictures_folder(launch)
    why = frontpanel.unavailable()
    if why and asked:
        raise MdkError("E-SIM-FRONT-DISPLAY", f"The front display cannot be simulated on this computer: {why}.",
                       "Run it with --container: the SDK environment is Linux, where a console's panel socket "
                       "exists. No session was run and the save is as it was.")
    return why


def _pictures_folder(launch: Launch) -> Optional[Path]:
    """The folder --front-display names, resolved and judged (inside the
    project, a folder or the name of one to make), or None when none was
    asked for."""
    if launch.panel_pictures is None:
        return None
    if launch.panel_within is None:
        raise MdkError("E-SIM-FRONT-DISPLAY", "The front display's pictures need the project they belong to.",
                       "Give the project's folder with the folder for the pictures.")
    return frontpanel.pictures_target(Path(launch.panel_pictures), Path(launch.panel_within))


def _ends_tracked(by_directory: bool, policy: StopPolicy, faults: SaveFaults, launch: Launch) -> bool:
    """Whether this session's end is established for every process of the
    game (ended.py). On Linux it always is: a Linux that does not allow it
    (no process table to read, or the kernel refusing to hand the simulator
    what the game leaves running) has the session refused before anything is
    touched, as a session that cannot be judged must not give up the save
    --fresh sets aside. Elsewhere a session follows the game's own process,
    as it always has, except one with directory saves: its files may be
    copied only when the session is over, so it is refused, before anything
    is touched, as is one asked for with what belongs to the save service of
    other games."""
    if by_directory:
        dirsaves.refuse_options(policy.when, {"--fail": faults.fail, "--save-delay": faults.delay,
                                              "--hold-saves": faults.hold}, launch.extra_env or {})
    why = ended.unavailable() or ended.adopt_descendants()
    if why and sys.platform.startswith("linux"):
        raise MdkError("E-SIM-PROCESSES", f"The game's processes cannot be followed on this Linux: {why}.",
                       "No session was run and the save is as it was. The simulator reads the process table "
                       "(/proc) and is handed what the game leaves running (PR_SET_CHILD_SUBREAPER), which "
                       "Linux allows an ordinary user; run it where both are allowed, as the SDK's environment "
                       "does.")
    if why and by_directory:
        raise MdkError("E-SIM-SAVES", "This project declares directory saves ([saves]), and such a session cannot "
                       f"be simulated on this computer: {why}.",
                       "Its files are copied only once every process of the game has ended, which the simulator "
                       "establishes on Linux. Run it in the SDK's environment: `mdk sim --container`.")
    return why is None


def _end(process) -> bool:
    """End a game as a console does: SIGTERM, then SIGKILL after the grace
    period. Returns whether it had to be killed. The process is waited for."""
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=STOP_GRACE)
        return False
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        return True


SOUND_CARDS = Path("/proc/asound/cards")
SILENT_SOUND = "pcm.!default { type null }\nctl.!default { type null }\n"


def _silent_sound(dest: Path, record: Dict[str, Any]) -> Dict[str, str]:
    """Where there is no sound card (the SDK environment, most build
    machines) a game that opens the default ALSA device gets a page of
    errors that say nothing about the game. The session is then given a
    default device that takes the sound and plays nothing, and the record
    says so. Where there is a card nothing is changed.

    Two more things keep that session quiet. OpenAL Soft is asked for ALSA,
    as the console asks it, so it goes to that device and does not first try
    sound servers that are not there. And the session gets a runtime folder
    of its own, for it alone: sound libraries look for one before anything
    else and complain of its absence. A session with a display server has
    that server's folder instead (the caller sets it afterwards)."""
    try:
        cards = SOUND_CARDS.read_text(encoding="utf-8", errors="replace")
    except OSError:
        cards = ""
    if cards.strip() and "no soundcards" not in cards:
        return {}
    (dest / "asound.conf").write_text(SILENT_SOUND, encoding="utf-8")
    runtime = dest / "run"
    runtime.mkdir(mode=0o700)
    record["sound"] = {"device": "silent", "reason": "no sound card on this computer"}
    return {"ALSA_CONFIG_PATH": str(dest / "asound.conf"), "ALSOFT_DRIVERS": "alsa", "XDG_RUNTIME_DIR": str(runtime)}


def _lose(server: "display_server.Compositor", taken: Dict[str, Any]) -> None:
    """Stop the display server because the run asked for it, and say so."""
    taken["lost_on_request"] = server.stop()


def _then(first: Optional[Callable[[], Any]], second: Callable[[], Any]) -> None:
    if first is not None:
        first()
    second()


def _take_picture(server: "display_server.Compositor", target: Path, taken: Dict[str, Any]) -> None:
    taken["asked"], taken["failed"] = True, server.screenshot(target)


def parse_fail(values: Optional[List[str]]) -> Dict[str, int]:
    """`CODE` (every save) or `CODE:N` (the next N saves)."""
    plan: Dict[str, int] = {}
    for value in values or []:
        code, _, count = value.partition(":")
        if code not in FAULTS:
            raise MdkError("E-FAULT", f"Unknown save fault {code!r}.", "Known: " + ", ".join(sorted(FAULTS)) + ".")
        try:
            plan[code] = int(count) if count else -1
        except ValueError:
            raise MdkError("E-FAULT", f"{value!r}: the count after ':' must be a number.")
    return plan


def _whose_end(record: Dict[str, Any]) -> str:
    """Whether a game that did not end with 0 was asked to end, said beside
    what its process did, which the record keeps as it was. A status other
    than 0 after a stop (in the MUN build of Godot, 70 when the stop could not
    be finished within its bound, as while the game still loads) is the game's
    answer to that stop, not a failure of its own accord; a status or a signal
    with no stop asked is one. Neither is ever taken for a clean end."""
    if record["result"] == "exited":
        return ""
    stop = record.get("stop", {})
    if not stop.get("requested"):
        return ", by itself: no stop was asked"
    if stop.get("killed"):
        return ""                       # the kill is said in the line already
    return ": that status came after the stop it was asked for, not by itself"


def describe(record: Dict[str, Any]) -> str:
    restore = record.get("restore", {})
    by_directory = record.get("directory_saves")
    if by_directory:
        restored = "a game with directory saves"
    elif not restore.get("present"):
        restored = "no save on the card (a new game)"
    elif not restore.get("copied"):
        restored = "the card's save was not used: " + restore.get("error", {}).get("code", "?")
    else:
        restored = "save restored" + (" from the previous copy" if restore.get("recovered") else "")
    if record["result"] == "exited":
        ending = "exited (0)"
    elif record["result"] == "failed":
        ending = f"failed (exit code {record['exit_code']})"
    else:
        ending = f"crashed ({record['signal']})"
    stop = record.get("stop", {})
    if stop.get("requested"):
        ending += ((f"; interrupted ({stop['interrupt']}) and" if stop.get("interrupt") else ";") +
                   " stopped with SIGTERM, " +
                   ("KILLED after the 3 s grace period" if stop.get("killed")
                    else f"ended in {stop.get('seconds_to_end')} s"))
    saves = record.get("saves", [])
    good = sum(1 for save in saves if save["ok"])
    refused = [save["code"] for save in saves if not save["ok"]]
    lines = [f"session {record['session']}: {restored}",
             f"  game {ending} after {record['seconds']} s{_whose_end(record)}"]
    if record.get("menu_entry"):
        lines.insert(1, f"  started from the menu's option {record['menu_entry']} (MUN_MENU_ENTRY), not Play")
    if record.get("language"):
        lines.insert(1, f"  told the console's language, {record['language']} (MUN_LANGUAGE, LANG and LANGUAGE)")
    if record.get("ready") is not None:
        lines.append(f"  said it was ready at {record['ready']} s: the game's own word, not a sign that a picture "
                     "was on screen")
    if by_directory:
        lines += dirsaves.describe(by_directory)
    else:
        lines.append(f"  saves: {good} written" + (f", {len(refused)} refused ({', '.join(refused)})" if refused else ""))
    if record.get("notes"):
        lines.append("  notes: " + ", ".join(record["notes"]))
    if not record.get("save_service", {"stopped": True})["stopped"]:
        lines.append(f"  E-SIM-SAVE-SERVICE the save service did not stop within {SAVE_SERVICE_BOUND:g} s of the "
                     "session's end: a request it was refusing may be missing above, and this run is not one to trust")
    left = record.get("ended", {})
    if left.get("left_running") and left.get("verified"):
        lines.insert(2, f"  {left['left_running']} process(es) of the game were still running when it ended; they "
                        "were ended as a console ends them (SIGTERM" + (", then SIGKILL)" if left.get("killed") else ")"))
    elif left and not left["verified"]:
        lines.insert(2, f"  E-SIM-PROCESSES the game's processes were not all seen to end ({left.get('reason')}): "
                        "some may still be running, and this run is not one to trust")
    shown = record.get("display")
    asked = (shown or {}).get("loss")
    if asked and asked["triggered"]:
        lines.append("  display server: stopped once the game was ready, as asked (--lose-display); what the game did "
                     "then is above")
    elif shown and shown["lost"]:
        lines.append("  E-SIM-DISPLAY-LOST the session's display server was lost while the game ran, and the session "
                     "was ended: this run says nothing good about the game, whatever its own exit")
    if asked and not asked["triggered"]:
        lines.append("  E-SIM-NOT-DONE the simulator could not trigger the requested display loss before the "
                     "game or its display server stopped")
    if record.get("sound"):
        lines.append("  sound: no sound card here, so the session had a silent device: nothing was played")
    picture = (shown or {}).get("screenshot")
    if picture:
        lines.append(f"  screenshot: {picture['file']}" if picture["taken"] else
                     f"  E-SIM-SCREENSHOT the picture asked for was not taken: {picture['reason']}; {picture['file']} "
                     "is as it was")
    if "libraries" in record:
        lines += loaded.describe(record["libraries"], record["profile"])
    if "front_display" in record:
        lines += frontpanel.describe(record["front_display"])
    return "\n".join(lines)
