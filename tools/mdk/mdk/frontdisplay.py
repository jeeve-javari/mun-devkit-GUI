# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A game's use of the console's front display: the small panel beside the
screen, 256 x 64 pixels in sixteen levels of grey.

A project says it uses the panel as the card manifest does, with one table
(MUN OS's docs/front-display.md):

    [front_display]
    api = "mun-display/1"

Which APIs exist and what the table may be is MUN OS's to say: the rule it
reads a manifest with is called here, never restated. The panel is an
extra. A console may have none, the player may turn it off, and a game
must play the same without it; so nothing here is ever required of a
project, and a project without the table is packed exactly as before.

Two things MUN OS lets pass are refused here, while the game is being made:
an `api` it does not know (a console reads that as no declaration, and the
game plays without the panel with no word of why), and a key other than
`api` (MUN OS ignores it, which hides a key written wrong).

The feature is experimental in MUN OS, and is said to be wherever it is
named. A MUN OS without the rule (v0.1.0-dev.5) refuses a project that
declares the table, rather than making a game whose panel is gone."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import osrepo
from .errors import MdkError

KEYS = {"api"}
PAGE = "MUN OS's docs/front-display.md"


def record() -> Dict[str, Any]:
    """What mdk says of the panel, from contracts/front-display.json: the
    only place it knows the figures from (tests hold them to MUN OS's own)."""
    path = osrepo.DEVKIT_ROOT / "contracts" / "front-display.json"
    return json.loads(path.read_text(encoding="utf-8"))


def written(table: Any, file_name: str) -> None:
    """Refuse, as the project is read, a [front_display] that is not a table
    of the keys the manifest has."""
    if not isinstance(table, dict):
        raise MdkError("E-FRONT-DISPLAY", f"{file_name}: front_display is a table, [front_display], with one key.",
                       f'Write it as\n[front_display]\napi = "{record()["api"]}"')
    unknown = sorted(set(table) - KEYS)
    if unknown:
        raise MdkError("E-FRONT-DISPLAY", f"{file_name}: unknown key in [front_display]: {', '.join(unknown)}.",
                       "The table has one key, api. MUN OS reads no other and would ignore this one without a word.")


def declared(table: Optional[Dict[str, Any]], mun_os: Path) -> Optional[str]:
    """The API the project declares, as MUN OS's rule reads it, or None for
    a project without the table.

    That rule has no public name in MUN OS yet. This is the only place that
    calls it."""
    if table is None:
        return None
    validate = osrepo.mun_card(mun_os).validate
    rule = getattr(validate, "_front_display", None)
    if rule is None:
        name = osrepo.identity(mun_os).get("describe") or "the one in use (`mdk doctor` names it)"
        raise MdkError("E-FRONT-DISPLAY", f"The project declares the front display ([front_display]), and this MUN OS "
                       f"revision, {name}, has none: its consoles give a game no panel.",
                       "Use the MUN OS revision this devkit is pinned to (`mdk os fetch`), or take the "
                       "[front_display] table out: the game must play the same without the panel. mdk does not "
                       "make a game without what it declares.")
    known = ", ".join(f'"{api}"' for api in validate.FRONT_DISPLAY_APIS)
    try:
        api = rule({"front_display": table}, "game")
    except osrepo.mun_card(mun_os).errors.CardError as refused:
        said = refused.to_dict()
        raise MdkError("E-FRONT-DISPLAY", "[front_display] is not a declaration a console accepts: "
                       f"[{said.get('code')}] {said.get('message')}.",
                       f"The table has one key, api, a string: {known}. See {PAGE}.", str(said.get("detail") or ""))
    if api is None:
        raise MdkError("E-FRONT-DISPLAY", f"[front_display] api = {table.get('api')!r}: this MUN OS knows no such API. "
                       "A console reads that as no declaration: the game would play without the panel.",
                       f"It knows: {known}.")
    return str(api)


def create_options(api: Optional[str]) -> List[str]:
    """`mun-card create` options for the declaration. The tool's option
    takes no value: which API it writes is checked when the package is read
    back (pack.py), never assumed."""
    return ["--front-display"] if api else []


def describe(api: str) -> str:
    """One line for a person: the API, that it is experimental, the panel's
    size, and that a console may have none."""
    panel = record()
    return (f"front display {api} ({panel['state']}): {panel['width']} x {panel['height']}, {panel['levels']} levels; "
            "a console may have none")
