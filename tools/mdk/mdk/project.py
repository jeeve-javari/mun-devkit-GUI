# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A project's description, mun-project.toml, read with the same strict TOML
subset MUN OS reads a card's manifest with.

    [project]
    name = "hello-mun"            # also the file name of the game's image

    [card]                         # what the card will say; MUN OS validates it
    id = "mun.hello"
    title = "MUN Hello"
    version = "0.1.0"
    profile = "linux-arm64-gl-v0"
    size_mib = 64                  # optional, and seldom wanted: without it MUN OS's card tool
                                   # chooses the size, and since v0.1.0-dev.5 fits it to the
                                   # game with room kept for its saves, which a size written
                                   # here is not held to
    shape = "shape"                # optional: a MUN Shape package folder (MUN OS's docs/shape.md),
                                   # put on the card as the console finds it; checked by MUN OS's rule
    shape_partial = true           # optional: make the card even if a console would drop part of it

    [build]
    run = "make"                   # run in the project directory, inside the SDK environment
    entry = "build/hello-mun"      # the executable the build leaves
    content = "build/content"      # optional: the data the game reads, mounted read-only
    hardening = "required"         # optional: "required" makes a missing hardening property
                                   # an error; "report" (the default) only says so

    [saves]                        # optional: only for a game that writes its own save files
    directory = ".mygame/save"     # (MUN OS's docs/saves.md, "Directory saves"). The four keys
    units = ["*.sav"]              # are the card manifest's own, with its meanings, and go
    checks = ["zlib"]              # together; MUN OS validates them. A game that saves through
    max_bytes = 1048576            # the session (the client library) declares none of this.

    [front_display]                # optional, experimental: the game puts pictures on the console's
    api = "mun-display/1"          # front display (MUN OS's docs/front-display.md; frontdisplay.py)

    [menu.gallery]                 # optional: an option of the game's menu besides Play, one table
    label = "Gallery"              # each, in the row's order (MUN OS's docs/game-cards.md, "The
    icon = "gallery"               # game's menu"). label and icon are the manifest's own keys;
                                   # MUN OS validates them (menu.py).
"""

import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Set

from . import frontdisplay, osrepo
from .errors import MdkError

FILE_NAME = "mun-project.toml"
TABLES = {"project": {"name"}, "card": {"id", "title", "version", "profile", "size_mib", "cover", "accent", "background",
                                       "shape", "shape_partial"},
          "build": {"run", "entry", "content", "hardening"},
          "saves": {"directory", "units", "checks", "max_bytes"}}
# [menu.ID]: one table for each option, under the ID the game is started with.
MENU_KEYS = {"label", "icon"}
REQUIRED = {"project": ("name",), "card": ("id", "title", "version", "profile"), "build": ("run", "entry")}


def profile_record(name: str, mun_os: Optional[Path] = None) -> Dict[str, Any]:
    """The devkit's record of the runtime profile `name`. With `mun_os`, as
    that MUN OS promises it: a library or package of the record stays only
    where that MUN OS's list of the profile's packages (the record's
    `source`) names the package, so what a later MUN OS added is not taken
    as promised by an earlier one. A record that names no list (the C
    library's profile, a beta one) is the same with or without it."""
    records = osrepo.DEVKIT_ROOT / "contracts" / "profiles"
    known = sorted(p.stem for p in records.glob("*.json"))
    # One of the records by its name, and nothing else: a name is never a
    # path (../front-display, /etc/x) to another file.
    if name not in known:
        raise MdkError("E-PROFILE", f"mdk has no record of the runtime profile {name!r}.",
                       "Profiles a console implements today: " + ", ".join(known) + ".")
    path = records / f"{name}.json"
    record: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if mun_os is not None and record["source"]:
        listed = packages_listed(mun_os, record["source"])
        record["libraries"] = {library: package for library, package in record["libraries"].items() if package in listed}
        record["packages"] = [package for package in record["packages"] if package in listed]
    return record


def packages_listed(mun_os: Path, source: str) -> Set[str]:
    """The packages MUN OS's list `source` names, one a line after any `#`
    comment is taken off."""
    try:
        text = (mun_os / source).read_text(encoding="utf-8")
    except OSError as exc:
        raise MdkError("E-OS-TOOLS", f"The MUN OS at {mun_os} has no readable list of a profile's packages ({source}).",
                       "Point --mun-os or MUN_OS_DIR at a whole checkout of MUN OS: `mdk os fetch` makes one.",
                       str(exc)) from exc
    return {line.split("#", 1)[0].strip() for line in text.splitlines()} - {""}


class Project:
    def __init__(self, directory: Path, data: Dict[str, Any], mun_os: Optional[Path] = None):
        self.directory = directory
        self.name: str = data["project"]["name"]
        self.card: Dict[str, Any] = data["card"]
        self.build: Dict[str, Any] = data["build"]
        # A declaration of directory saves as written, or None; what it must be is MUN OS's to say (checks.py).
        self.saves: Optional[Dict[str, Any]] = data.get("saves") or None
        # The menu's options as written, in the file's order, or None; what they must be is MUN OS's to say (menu.py).
        self.menu: Optional[Dict[str, Any]] = data.get("menu") or None
        # The front display's table as written, or None; what it must be is MUN OS's to say (frontdisplay.py).
        # An empty table is still a declaration, and a wrong one.
        self.front_display: Optional[Dict[str, Any]] = data.get("front_display")
        self.profile = profile_record(self.card["profile"], mun_os)

    def path(self, relative: str) -> Path:
        """A path named in the description: relative and inside the project."""
        candidate = Path(relative)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise MdkError("E-PROJECT", f"{relative!r} in {FILE_NAME} must be a path inside the project.")
        return self.directory / candidate

    @property
    def entry(self) -> Path:
        return self.path(self.build["entry"])

    @property
    def content(self) -> Optional[Path]:
        return self.path(self.build["content"]) if self.build.get("content") else None

    @property
    def shape(self) -> Optional[Path]:
        """The folder of the card's MUN Shape package, or None."""
        return self.path(self.card["shape"]) if self.card.get("shape") else None

    @property
    def output(self) -> Path:
        return self.directory / "build"

    def output_folder(self) -> Path:
        """build/, made if it is missing, and refused unless it is a folder of
        the project's own. The build runs the project's commands and can leave
        anything there; were build/ a link, what mdk writes next (the build's
        record, the game's package) would land wherever the link points."""
        try:
            os.mkdir(self.output)
        except FileExistsError:
            pass
        except OSError as exc:
            raise MdkError("E-OUTPUT", f"{self.output} could not be made.", "", str(exc)) from None
        if not stat.S_ISDIR(self.output.lstat().st_mode):
            raise MdkError("E-OUTPUT", f"{self.output} is not a folder of the project: it is a link or a file.",
                           "mdk writes the build's record and the game's package only into a folder of the "
                           "project's own. Remove it, and run the command again.")
        return self.output

    def write_output(self, name: str, text: str) -> Path:
        """Write build/NAME whole. It is written beside, under a name of its
        own, and renamed into place: a link left at NAME is replaced, never
        written through."""
        folder = self.output_folder()
        descriptor, temporary = tempfile.mkstemp(prefix=f".{name}.", dir=str(folder))
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(text)
            # mkstemp makes it for its owner alone; the file gets the mode a plain write would give it.
            mask = os.umask(0)
            os.umask(mask)
            os.chmod(temporary, 0o666 & ~mask)
            os.replace(temporary, folder / name)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        return folder / name

    @property
    def image(self) -> Path:
        return self.output / f"{self.name}.img"


def _menu_keys(options: Dict[str, Any]) -> None:
    """Each [menu.ID] holds label and icon and nothing else. MUN OS reads no
    other key in an option and ignores it; here a key written wrong (`icn`)
    is said, rather than an icon dropped without a word."""
    for ident, option in options.items():
        unknown = sorted(set(option) - MENU_KEYS) if isinstance(option, dict) else []
        if unknown:
            raise MdkError("E-PROJECT", f"{FILE_NAME}: unknown key in [menu.{ident}]: {', '.join(unknown)}.",
                           "An option of the menu has a label and, if it shows one, an icon.")


def _size(value: Any, least: int) -> None:
    """card.size_mib is a whole number of MiB, no less than the smallest
    image MUN OS's card tool makes (`least`, read from it). Anything else is
    refused here: true is no size, and a size in quotes is one the card
    tool would never be given."""
    if type(value) is not int or value < least:      # a boolean is an int to isinstance, and no size
        raise MdkError("E-PROJECT", f"{FILE_NAME}: card.size_mib is a whole number of MiB, {least} or more, "
                       f"written without quotes; it is {value!r}.",
                       "Or leave it out: MUN OS's card tool then chooses the size.")


def load(directory: Path, mun_os: Path) -> Project:
    directory = Path(directory).resolve()
    path = directory / FILE_NAME
    if not path.is_file():
        raise MdkError("E-PROJECT", f"No {FILE_NAME} in {directory}.",
                       "Run mdk from a project directory, or name one with --project.")
    minitoml = osrepo.mun_card(mun_os).minitoml
    try:
        data = minitoml.loads(path.read_text(encoding="utf-8"))
    except (minitoml.TomlSyntaxError, UnicodeDecodeError) as exc:
        raise MdkError("E-PROJECT", f"{path} is not valid.", "It uses the card manifest's TOML subset: "
                       "tables, strings, integers, booleans and arrays of strings.", str(exc))
    for table, keys in data.items():
        if table == "menu" and isinstance(keys, dict):
            _menu_keys(keys)
            continue
        if table == "front_display":
            frontdisplay.written(keys, FILE_NAME)
            continue
        if table not in TABLES or not isinstance(keys, dict):
            raise MdkError("E-PROJECT", f"{FILE_NAME}: unknown table [{table}].",
                           "Known: " + ", ".join(TABLES) + ", front_display, and menu.ID for each option of the "
                           "game's menu.")
        unknown = sorted(set(keys) - TABLES[table])
        if unknown:
            raise MdkError("E-PROJECT", f"{FILE_NAME}: unknown key in [{table}]: {', '.join(unknown)}.")
    for table, keys in REQUIRED.items():
        missing = [key for key in keys if not isinstance(data.get(table, {}).get(key), str) or not data[table][key]]
        if missing:
            raise MdkError("E-PROJECT", f"{FILE_NAME}: [{table}] needs {', '.join(missing)}.")
    card = data["card"]
    for table, key in (("build", "content"), ("card", "cover")):
        if key in data[table] and not isinstance(data[table][key], str):
            raise MdkError("E-PROJECT", f"{FILE_NAME}: {table}.{key} is a path in the project, written as a string.")
    if "shape" in card and (not isinstance(card["shape"], str) or not card["shape"]):
        raise MdkError("E-PROJECT", f"{FILE_NAME}: card.shape is the folder of a Shape package, as a path in the project.")
    if "shape_partial" in card and (not isinstance(card["shape_partial"], bool) or "shape" not in card):
        raise MdkError("E-PROJECT", f"{FILE_NAME}: card.shape_partial is true or false, and goes with card.shape.")
    if "size_mib" in card:
        _size(card["size_mib"], osrepo.mun_card(mun_os).image.MIN_SIZE_MIB)
    if data["build"].get("hardening", "report") not in ("required", "report"):
        raise MdkError("E-PROJECT", f'{FILE_NAME}: build.hardening is "required" or "report".')
    name = data["project"]["name"]
    if not name.replace("-", "").replace("_", "").isalnum():
        raise MdkError("E-PROJECT", f"{FILE_NAME}: project.name must be letters, digits, '-' or '_'.")
    return Project(directory, data, mun_os)
