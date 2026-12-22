# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Start a project: a copy of one of the devkit's samples under a new name,
ready for `mdk build`, `mdk check` and `mdk sim`, and for `mdk pack` where
its profile can be packed. There is one sample for each way of making a
game: C, Godot 3 and Godot 4 (ENGINES).

The copy is the project's own from then on: nothing links it back to the
devkit's sample, and a later change to the sample does not reach it. It
records the devkit revision it was started from (mun-devkit.lock.json)."""

import functools
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess  # nosec B404: asks Git for the devkit's own revision, once
from pathlib import Path
import tempfile
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple, Union

from . import __version__, osrepo, placing, project
from .errors import MdkError

TEMPLATE = osrepo.DEVKIT_ROOT / "samples" / "hello-mun"
NAME = re.compile(r"[a-z][a-z0-9-]{1,39}")
# A session that counts, saves and leaves: every sample understands these steps.
FIRST_SESSION = '--env "MUN_HELLO_SCRIPT=up up save wait quit"'
NEXT_SESSION = '--env "MUN_HELLO_SCRIPT=up save wait quit"'
README = """# {title}

{summary}

Run these from this folder. `{mdk}` is the devkit's tool, where it is from
here; with the devkit's folder on your `PATH`, write `mdk` instead.

```sh
{commands}
```

{files} `MUN_DEVKIT` names
the devkit this project builds with (`{devkit}` from here).

Day to day it is `build`, `check` and `sim` without `--fresh`: the simulated
save storage in `build/sim-card` keeps the save from one session to the next, and
`--fresh` empties it to start again.{own}
"""


def _pinned(file: str, key: str) -> str:
    """The value of `key=` in one of the devkit's own files, as its makefiles read it."""
    for line in (osrepo.DEVKIT_ROOT / file).read_text(encoding="utf-8").splitlines():
        if line.startswith(key + "="):
            return line[len(key) + 1:].strip()
    raise MdkError("E-NEW-TEMPLATE", f"{file} names no {key}.", "The devkit's files and `mdk new` disagree: report it.")


class Engine(NamedTuple):
    """One way of making a game, and the sample a project of that kind starts from."""

    says: str                               # for the help
    sample: Callable[[], Path]
    copied: Tuple[str, ...]                 # build outputs and the sample's own README stay behind
    local: Tuple[str, ...]                  # folders kept on one computer only (an editor's state, a build for it), as paths in the project
    summary: str
    files: str
    options: str                            # what `mdk sim` needs besides the session's steps
    make_engine: Optional[str]              # the devkit's script that builds the engine, when there is one
    engine: Optional[Callable[[], Path]]    # where that build leaves it
    rewrite: Callable[..., None]
    # What `mdk check` looks at in the game's data besides what it checks of every game: content folder -> findings.
    data: Optional[Callable[[Path], List[MdkError]]] = None


def _c(rewrite, name: str, title: str, card_id: str, relative: str) -> None:
    rewrite("mun-project.toml", [
        ('name = "hello-mun"', f'name = "{name}"'), ('id = "mun.hello"', f'id = "{card_id}"'),
        ('title = "MUN Hello"', f'title = "{title}"'), ('entry = "build/hello-mun"', f'entry = "build/{name}"'),
        ('run = "make"', f'run = "make NAME={name}"')],
        wording=[("# MUN Hello: the devkit's native sample. `mdk build`, `mdk check`, `mdk pack`\n"
                  "# and `mdk sim` read this file.", "# `mdk build`, `mdk check`, `mdk pack` and `mdk sim` read this file.")])
    rewrite("Makefile", [("MUN_DEVKIT ?= ../..", f"MUN_DEVKIT ?= {relative}"), ("NAME       ?= hello-mun", f"NAME       ?= {name}")])
    rewrite("content/hello.cfg", [("title = MUN HELLO", f"title = {title.upper()}")])


# In a sample game/addons/mun is a link to the devkit's adapter, and its
# makefile stages the game with the adapter itself. A project has its own copy
# of the adapter, so its game folder is exported as it is.
STAGED = ("\trm -rf $(BUILD)/game\n", "\tcp -R game/. $(BUILD)/game/\n", "\trm -rf $(BUILD)/game/addons/mun\n")
STAGING_SAID = ("# game/addons/mun is a link to the devkit's adapter, so that the sample has\n"
                "# the adapter as it is. The build environment sees this folder alone and the\n"
                "# link leads nowhere there: the project is staged with the adapter itself.\n")


def _godot(sample: str, sample_id: str, sample_title: str, said: str, adapter: str, tool: str):
    def fill(rewrite, name: str, title: str, card_id: str, relative: str) -> None:
        rewrite("mun-project.toml", [
            (f'name = "{sample}"', f'name = "{name}"'), (f'id = "{sample_id}"', f'id = "{card_id}"'),
            (f'title = "{sample_title}"', f'title = "{title}"')],
            wording=[(f"# {said}: the devkit's", "# Started from the devkit's")])
        rewrite("Makefile", [("MUN_DEVKIT ?= ../..", f"MUN_DEVKIT ?= {relative}"),
                             *((line, "") for line in STAGED),
                             ("\tmkdir -p $(BUILD)/game $(BUILD)/content\n", "\tmkdir -p $(BUILD)/content\n"),
                             (f"\tcp -R {adapter} $(BUILD)/game/addons/mun\n", ""),
                             (f"{tool} $(BUILD)/game $@", f"{tool} game $@")],
                wording=[(STAGING_SAID, ""),
                         ("# In your own game the adapter is a copy, and", "# game/addons/mun is this game's own copy of the devkit's adapter, and")])
        rewrite("game/project.godot", [(f'config/name="{sample_title}"', f'config/name="{title}"')],
                wording=[(f"; {said}: the devkit's", "; Started from the devkit's")])
    return fill


def _godot3_pack(content: Path) -> List[MdkError]:
    """The pack the engine is started with, as it stands in the content now.
    The engine's folder knows the format (engines/godot3/template/pack.py);
    this asks it, so that a build and a check cannot disagree."""
    source = osrepo.DEVKIT_ROOT / "engines" / "godot3" / "template" / "pack.py"
    spec = importlib.util.spec_from_file_location("mun_godot3_pack", source)
    if spec is None or spec.loader is None:
        raise MdkError("E-NEW-TEMPLATE", f"{source} cannot be loaded.", "The devkit's files and mdk disagree: report it.")
    packs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packs)
    pack = content / "game.pck"
    found = "there is no such file" if not pack.is_file() else packs.problem(pack)
    if not found:
        return []
    return [MdkError("E-GODOT-PACK", f"content/{pack.name} is not a pack the engine starts a game from: {found}.",
                     "The engine would start and find no game. Export the pack again with the Godot 3 editor "
                     "(Project > Export > Export PCK/Zip), or build it from game/, then run `mdk build`.")]


ENGINES: Dict[str, Engine] = {
    "c": Engine(
        "a program in C, with SDL and OpenGL ES", lambda: TEMPLATE,
        ("Makefile", "mun-project.toml", "content", "src", "tests", "tools"), ("build-host",),
        "A MUN game, started from the MUN Devkit's native sample.",
        "`mun-project.toml` says what the card will say. `src/game.c` is the game;\n"
        "`src/main.c` holds the session, the save and the loop.",
        "--env MUN_HELLO_HEADLESS=1 ", None, None, _c),
    "godot3": Engine(
        "a Godot 3 project", lambda: osrepo.DEVKIT_ROOT / "samples" / "hello-mun-godot3",
        ("Makefile", "mun-project.toml", "game"), ("game/.import",),
        "A MUN game made with Godot 3, started from the MUN Devkit's sample.",
        "`mun-project.toml` says what the card will say. `game/` is the Godot project:\n"
        "open it with the Godot 3 editor. `game/addons/mun` talks to the console.",
        "", "engines/godot3/template/build.sh",
        lambda: osrepo.DEVKIT_ROOT / ".local" / "godot3" / _pinned("engines/godot3/engine.pin", "frt") / "mun" / "mun-godot3",
        _godot("hello-mun-godot3", "mun.hellogodotthree", "MUN Hello (Godot 3)", "MUN Hello for Godot 3", "$(ADDON)",
               "python3 $(MUN_DEVKIT)/engines/godot3/template/pack.py"),
        data=_godot3_pack),
    "godot4": Engine(
        "a Godot 4 project (beta: it can be built and simulated, not packed yet)",
        lambda: osrepo.DEVKIT_ROOT / "samples" / "hello-mun-godot",
        ("Makefile", "mun-project.toml", "game"), ("game/.godot",),
        "A MUN game made with Godot 4, started from the MUN Devkit's sample.",
        "`mun-project.toml` says what the card will say. `game/` is the Godot project:\n"
        "open it with the Godot 4 editor. `game/addons/mun` talks to the console.",
        "", "engines/godot/template/build.sh",
        lambda: osrepo.DEVKIT_ROOT / ".local" / "godot" / _pinned("engines/godot/fetch.sh", "version") / "mun" / "mun-godot4",
        _godot("hello-mun-godot", "mun.hellogodot", "MUN Hello (Godot)", "MUN Hello for Godot 4",
               "$(MUN_DEVKIT)/engines/godot/addons/mun",
               "sh $(MUN_DEVKIT)/engines/godot/template/export-pack.sh")),
}


def _local_state(kind: Engine, sample: Path, folder: str, names: List[str]) -> List[str]:
    """Of `names` in `folder` of the sample, the ones that are the editor's local state (shutil.copytree's `ignore`)."""
    inside = os.path.relpath(folder, sample)
    return [name for name in names if os.path.normpath(os.path.join(inside, name)) in kind.local]


def engine_of(directory: Path) -> str:
    """Which of ENGINES a project is, as its `mun-devkit.lock.json` says.

    A project with no such file, or whose file names no engine, is one from
    before engines were recorded: a program in C. A file that is there and
    cannot be read, is not what `mdk new` writes, or names an engine mdk
    does not know raises E-DEVKIT-LOCK: taking such a project for a program
    in C would skip what is checked of its engine's data, without a word."""
    lock = Path(directory) / "mun-devkit.lock.json"

    def refuse(why: str) -> MdkError:
        kinds = ", ".join(f'"{name}"' for name in ENGINES)
        return MdkError("E-DEVKIT-LOCK", f"{lock.name} {why}.",
                        f'It says which kind of project this is: `"engine"` is one of {kinds}. Put the file back as '
                        "`mdk new` wrote it (Git has it), or take the line from a new project of the same kind.")

    # Only a missing directory entry implies a legacy project. A dangling link is still a lock.
    try:
        lock.lstat()
    except FileNotFoundError:
        return "c"
    except OSError as exc:
        raise refuse(f"cannot be inspected ({exc.strerror or exc})")
    try:
        text = lock.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        raise refuse(f"cannot be read ({getattr(exc, 'strerror', None) or exc})")
    try:
        said = json.loads(text)
    except ValueError as exc:
        raise refuse(f"is not JSON ({exc})")
    if not isinstance(said, dict):
        raise refuse("is not a JSON object")
    engine = said.get("engine", "c")
    if not isinstance(engine, str) or engine not in ENGINES:
        raise refuse(f"names the engine {json.dumps(engine)}, which is not one mdk knows")
    return engine


def devkit_revision() -> Optional[str]:
    try:
        done = subprocess.run(  # nosec B603, B607: no shell, fixed arguments and the devkit's own path; git from PATH on purpose: the developer's
            ["git", "-C", str(osrepo.DEVKIT_ROOT), "rev-parse", "HEAD"], capture_output=True,
            text=True, check=False, env=osrepo._git_environment())
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def create(name: str, directory: Path, title: Optional[str], card_id: Optional[str], mun_os: Path,
           engine: str = "c") -> Path:
    """Make the project `name` in `directory` (which must not exist or be empty)."""
    validate = osrepo.mun_card(mun_os).validate
    if engine not in ENGINES:
        raise MdkError("E-NEW-ENGINE", f"{engine!r} is not a kind of project mdk can start.",
                       "One of: " + ", ".join(ENGINES) + ".")
    if not NAME.fullmatch(name):
        raise MdkError("E-NEW-NAME", f"{name!r} cannot be a project name.",
                       "Use 2 to 40 lowercase letters, digits or '-', starting with a letter: star-well.")
    title = title or name.replace("-", " ").title()
    card_id = card_id or "game." + name.replace("-", "")
    if not validate.ID_PATTERN.fullmatch(card_id):
        raise MdkError("E-CARD-ID", f"card.id {card_id!r} is not valid.",
                       "3 to 64 characters: lowercase letters, digits, '.', '-' or '_'. It names the game's saves "
                       "wherever they are kept: choose it once (for example org.example.star-well).")
    if not title.strip() or len(title) > validate.TITLE_MAX_CHARS or '"' in title or "\\" in title or "\n" in title:
        raise MdkError("E-CARD-TITLE", "The title is empty, too long, or has a quote, backslash or line break.")
    destination = Path(directory)
    try:
        return _publish(destination, lambda staged: _fill(staged, destination, (name, title, card_id), mun_os, engine))
    except OSError as exc:
        raise _not_written(destination, exc, "Check that the folder and the one that holds it can be written to and "
                           "have room, then give the same command again: nothing of this attempt was left behind.")


def _not_written(destination: Path, exc: OSError, remedy: str) -> MdkError:
    return MdkError("E-NEW-WRITE", f"The project could not be written at {destination}: {exc.strerror or exc}.", remedy)


def _publish(destination: Path, fill: Callable[[Path], None]) -> Path:
    """Make the project whole in a folder of its own and only then put it at
    `destination`: a failure half way leaves nothing of this attempt behind,
    so the same command can simply be given again.

    The destination may be a folder a terminal stands in and an editor has
    open, so it is never removed, renamed or replaced, and neither is
    anything in it. A destination that does not exist is made at the last
    moment; one that exists must be empty and stays the folder it was, with
    its own permissions. The project's entries are then made one by one,
    each refused if its name was taken meanwhile (`placing`). If the work
    stops, what this attempt put there and nobody touched is taken back;
    what someone edited, saved over or added is kept and named."""
    if os.path.lexists(destination) and not destination.is_dir():
        raise MdkError("E-NEW-EXISTS", f"{destination} already exists and is not a folder.", "Name another directory.")
    if destination.exists():
        _require_empty(destination)
        beside = destination                         # staged inside: where the folder can be written, its parent may not be
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        beside = destination.parent
    staged = Path(tempfile.mkdtemp(prefix=".mdk-new-", dir=str(beside)))
    placed = placing.Placement(staged, destination)
    made = False
    try:
        fill(staged)
        try:
            os.mkdir(destination)                    # as `mkdir` makes it; fails if someone made it meanwhile
            made = True
        except FileExistsError:
            if not destination.is_dir():
                raise MdkError("E-NEW-EXISTS", f"{destination} appeared while the project was being made and is not "
                               "a folder.", "Name another directory.") from None
        _require_empty(destination, but=staged)
        try:
            placed.place()
        except placing.Occupied as taken:            # it is not ours to replace
            raise MdkError("E-NEW-EXISTS", f"{taken.target} appeared while the project was being made.",
                           "Nothing of the project was left there. Name another directory, or empty this one.") from None
    except BaseException as cause:
        kept = placed.take_back()
        shutil.rmtree(staged, ignore_errors=True)
        if made and not kept:
            try:
                os.rmdir(destination)                # only if still empty
            except OSError:
                pass
        if kept and isinstance(cause, (MdkError, OSError)):
            raise _kept(destination, cause, kept) from cause
        raise
    shutil.rmtree(staged, ignore_errors=True)
    return destination


def _kept(destination: Path, cause: Union[MdkError, OSError], kept: List[placing.Kept]) -> MdkError:
    """The failure `cause`, said again for a folder that could not be left as
    it was found: no promise that the same command will now work."""
    def said(found: placing.Kept) -> str:
        origin, where = (os.path.relpath(path, destination) for path in found)
        # One that could not be put back under its own name is where it was examined, at the same path.
        return origin if where == origin else f"{origin} (it could not be put back: it is now at {where})"

    names = ", ".join(said(found) for found in kept)
    remedy = (f"These were changed or added in {destination} while the project was being made, and were kept as they "
              f"are: {names}. Everything else of this attempt was taken back. The folder is not empty now: look at "
              "them, then empty it or name another directory.")
    if isinstance(cause, MdkError):
        return MdkError(cause.code, cause.message, remedy)
    return _not_written(destination, cause, remedy)


def _require_empty(destination: Path, but: Optional[Path] = None) -> None:
    # By name: the staging folder may be given back as a whole path where the destination was named as `.`.
    others = [path.name for path in destination.iterdir() if but is None or path.name != but.name]
    if others:
        raise MdkError("E-NEW-EXISTS", f"{destination} already exists and is not empty.", "Name another directory.")


def mdk_from(directory: Path) -> str:
    """The devkit's tool as a command typed in `directory`, quoted for a shell."""
    relative = os.path.relpath(osrepo.DEVKIT_ROOT, Path(directory).resolve())
    # Beside or near the devkit, the short way there; from far away, the whole path reads better.
    near = relative.split(os.sep).count("..") <= 2
    return shlex.quote(os.path.join(relative if near else str(osrepo.DEVKIT_ROOT), "mdk"))


def commands(found: project.Project, engine: str, mdk: str, mun_os: Path) -> List[Tuple[str, str]]:
    """The project's first commands, typed in its folder with `mdk` as the
    devkit's tool from there, and what each is for. Each works as written,
    with no mdk on the PATH and whatever the folders are called. What `mdk
    pack` makes is what the MUN OS at `mun_os` reads (checks.output_file)."""
    kind = ENGINES[engine]
    lines = []
    if kind.make_engine and kind.engine and not kind.engine().is_file():
        script = shlex.quote(os.path.join(os.path.dirname(shlex.split(mdk)[0]), kind.make_engine))
        lines.append((script, "once: the engine, built for MUN (it takes a while)"))
    lines += [(f"{mdk} build", "for a console, inside the SDK environment"),
              (f"{mdk} check", "the build against its runtime profile"),
              (f"{mdk} sim --container --fresh {kind.options}{FIRST_SESSION}", "a first session: no save yet, and it saves"),
              (f"{mdk} sim --container {kind.options}{NEXT_SESSION}", "every session after: it keeps the save and restores it")]
    if found.profile["stage"] == "accepted":
        from .checks import output_file  # checks asks this module for the engine

        lines.append((f"{mdk} pack", f"build/{output_file(found, mun_os).name}"))
    return lines


def notes(found: project.Project) -> List[str]:
    """What a person should know before the first command: today, that a
    profile not accepted yet cannot be packed, and what its simulation shows."""
    if found.profile["stage"] == "accepted":
        return []
    return [f"The profile {found.profile['profile']} is a beta ({found.profile['status']}): this project can be "
            "built, checked and simulated, and `mdk pack` refuses it until MUN OS has the profile.",
            "The simulator draws with software: it shows that the game runs, never how fast a console runs it."]


def next_steps(made: Path, here: Path, mun_os: Path) -> List[str]:
    """What to type after `mdk new`, from `here`: each line works as printed."""
    listed = commands(project.load(made, mun_os), engine_of(made), mdk_from(made), mun_os)
    # Both as the system names them: a folder reached through a link is still the one a terminal stands in.
    return [f"cd {shlex.quote(os.path.relpath(Path(made).resolve(), Path(here).resolve()))}"] + [line for line, _ in listed]


def _fill(directory: Path, destination: Path, card: Tuple[str, str, str], mun_os: Path, engine: str) -> None:
    """Write the project into `directory`, as it will stand at `destination`."""
    name, title, card_id = card
    kind = ENGINES[engine]
    for item in kind.copied:
        source = kind.sample() / item
        if source.is_dir():
            # Links followed: a sample's adapter is a link into the devkit, a project's is its own copy.
            # What an editor left in the sample on this computer (its import cache, and with it the
            # credentials of an export) is not part of the sample: it stays behind, by its exact place.
            # A resource's own import settings and identifiers (*.import, *.uid) are files of the game.
            shutil.copytree(source, directory / item, ignore=functools.partial(_local_state, kind, kind.sample()))
        else:
            shutil.copy(source, directory / item)
    relative = os.path.relpath(osrepo.DEVKIT_ROOT, destination.resolve())

    def rewrite(path: str, replacements, wording=()) -> None:
        """`replacements` are settings the project cannot start without;
        `wording` is prose of the sample's, replaced where it still reads so."""
        target = directory / path
        text = target.read_text(encoding="utf-8")
        for old, new in wording:
            text = text.replace(old, new)
        for old, new in replacements:
            if old not in text:
                raise MdkError("E-NEW-TEMPLATE", f"The sample's {path} no longer has {old!r}.",
                               "The devkit's project template and `mdk new` disagree: report it.")
            text = text.replace(old, new)
        target.write_text(text, encoding="utf-8")

    kind.rewrite(rewrite, name, title, card_id, relative)
    (directory / ".gitignore").write_text("".join(f"{path}/\n" for path in ("build", *kind.local)), encoding="utf-8")
    found = project.load(directory, mun_os)
    lock = {"_comment": "The MUN Devkit revision this project was started from or last checked with.",
            "repository": "https://github.com/Play-MUN/mun-devkit", "commit": devkit_revision() or "unknown",
            "mdk": __version__, "engine": engine, "profile": found.card["profile"]}
    (directory / "mun-devkit.lock.json").write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    # The same commands `mdk new` prints, as they are typed where the project will stand.
    listed = commands(found, engine, mdk_from(destination), mun_os)
    if engine == "c":
        listed.append(("make test", "the game's own logic, on this computer"))
        listed.append((f"make host && MUN_CONTENT_DIR=build-host/content MUN_HELLO_WINDOW=1280x720 build-host/{found.name}",
                       "a look at it in a window, on this computer"))
    width = max(len(line) for line, _ in listed)
    (directory / "README.md").write_text(
        README.format(title=title, summary="\n\n".join([kind.summary, *notes(found)]), devkit=relative,
                      mdk=mdk_from(destination), files=kind.files,
                      own=" `make test` needs a C compiler on this computer, and `make host` SDL2 and\n"
                          "OpenAL too. Both build into `build-host/`, apart from `build/`, which holds\n"
                          "only what the console gets." if engine == "c" else "",
                      commands="\n".join(f"{line:<{width}}   # {why}" for line, why in listed)),
        encoding="utf-8")
