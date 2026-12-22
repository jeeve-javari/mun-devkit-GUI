# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A game's own menu: the options it offers on its pre-screen besides Play.

A project declares them as the card manifest does, one `[menu.ID]` table
each (MUN OS's docs/game-cards.md, "The game's menu"). What an option may
be is MUN OS's to say: the rule it reads a manifest with is called here,
never restated. The console starts the game with the chosen option's ID in
MUN_MENU_ENTRY, and with no such variable for Play (MUN OS's
docs/runtime.md); the simulator does the same, and refuses an option the
project does not declare, as the console's launcher does (`entry_unknown`).

A menu is never left out without a word: a MUN OS without the rule (one
that predates the menu) refuses a project that declares one, rather than
making a game whose options are gone."""

from pathlib import Path
from typing import Any, Dict, List, Optional, TypedDict

from . import osrepo
from .errors import MdkError

# The console's variable, which only the console sets: a run that sets it itself would be a session no console gives.
VARIABLE = "MUN_MENU_ENTRY"


class Option(TypedDict):
    """One option as MUN OS's rule reads it, and as `mun-card inspect`
    reports it: its ID, its label as the row shows it, and its icon or
    None."""
    id: str
    label: str
    icon: Optional[str]


def declared(menu: Optional[Dict[str, Any]], mun_os: Path) -> List[Option]:
    """The project's options, in their order, as MUN OS's rule reads them:
    `id`, `label` as the row shows it and `icon` (None without one). An
    empty list for a project that declares none.

    That rule has no public name in MUN OS yet. This is the only place that
    calls it."""
    if not menu:
        return []
    mun_card = osrepo.mun_card(mun_os)
    rule = getattr(mun_card.validate, "_menu", None)
    if rule is None:
        name = osrepo.identity(mun_os).get("describe") or "the one in use (`mdk doctor` names it)"
        raise MdkError("E-MENU", f"The project declares a menu ([menu.*]), and this MUN OS revision, {name}, "
                       "has none: a console of that revision offers Play alone.",
                       "Use the MUN OS revision this devkit is pinned to (`mdk os fetch`), or take the "
                       "[menu.*] tables out. mdk does not make a game without the options it declares.")
    try:
        return rule({"menu": menu}, "game")
    except mun_card.errors.CardError as refused:
        said = refused.to_dict()
        raise MdkError("E-MENU", f"[menu.*] is not a menu a console accepts: [{said.get('code')}] {said.get('message')}.",
                       f"Up to {mun_card.validate.MENU_MAX} options besides Play, each [menu.ID] with a label of "
                       f"1-{mun_card.validate.MENU_LABEL_MAX_CHARS} characters and, if any, an icon among "
                       f"{', '.join(mun_card.validate.MENU_ICONS)}. See MUN OS's docs/game-cards.md.",
                       str(said.get("detail") or ""))


def create_options(options: List[Option]) -> List[str]:
    """`mun-card create` options for these options, in their order. The icon
    slot is always written, empty without an icon: the card tool reads a last
    `:WORD` as the icon when WORD is one, so a label that ends in such a word
    or holds a colon of its own is kept whole only that way."""
    return [f"--menu={option['id']}:{option['label']}:{option['icon'] or ''}" for option in options]


def chosen(options: List[Option], entry: Optional[str]) -> Optional[str]:
    """The option a session starts from: None for Play. An ID the project
    does not declare is refused as a console's launcher refuses it, before
    anything is prepared."""
    if entry is None:
        return None
    if entry == "":
        raise MdkError("E-ARGUMENT", "--menu-entry needs the ID of one of the project's options.",
                       "Without --menu-entry the session starts as Play does, with no MUN_MENU_ENTRY.")
    ids = [option["id"] for option in options]
    if entry not in ids:
        offered = ", ".join(ids) if ids else "none besides Play"
        raise MdkError("E-SIM-MENU", f"The project's menu has no option {entry!r}: a console refuses to start it "
                       "(entry_unknown).", f"Its options: {offered}. No session was run and the save is as it was.")
    return entry


def refuse_variable(extra_env: Dict[str, str]) -> None:
    """--env may not set the console's own variable for the menu."""
    if VARIABLE in extra_env:
        raise MdkError("E-SIM-MENU", f"--env {VARIABLE}=...: the console sets that variable, from the option the "
                       "player chose.", "Choose one of the project's options with --menu-entry ID; without it the "
                       "session starts as Play does, with no such variable.")


def describe(options: List[Option]) -> str:
    """The row as a console shows it, after Play: `Play, Gallery (gallery), Extras`."""
    return ", ".join(["Play"] + [option["label"] + (f" ({option['icon']})" if option["icon"] else "")
                                 for option in options])
