# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""What a game loaded while it ran, and whether its profile promises it.

`mdk check` reads what a program links against. An engine also opens
libraries by name once it runs: a graphics API, a sound system, a window
system. Those leave no mark in the program, so the only way to know them is
to run it and ask the loader (`mdk sim --libraries`).

Each library loaded is then placed. The profile's record names the packages
a console has for it; a console also has whatever those packages need to be
installed. A library from one of those packages is promised. One from any
other package was found only because the SDK environment has more in it
than a console does: on a console the game would not find it.

The loader's report and the package database are glibc's and Debian's, so
this works where a session runs in the SDK environment (`--container`, or a
Linux ARM64 host). Elsewhere the list is given without a judgement."""

import re
import shutil
import subprocess  # nosec B404: asks the package database of the SDK environment; each call is reviewed on its line
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

# To the end of the line: a path may have spaces in it.
LOADED = re.compile(r"calling init: (.+?)\s*$", re.MULTILINE)
STEM = "loader"


def environment(directory: Path) -> Dict[str, str]:
    """What makes glibc's loader write its report under `directory`."""
    return {"LD_DEBUG": "libs", "LD_DEBUG_OUTPUT": str(Path(directory) / STEM)}


def read(directory: Path) -> List[str]:
    """Paths of the libraries the session's processes initialised, in order of first load."""
    seen: List[str] = []
    for report in sorted(Path(directory).glob(STEM + ".*")):
        for path in LOADED.findall(report.read_text(encoding="utf-8", errors="replace")):
            if path not in seen:
                seen.append(path)
    return seen


def _query(*arguments: str) -> Optional[str]:
    tool = shutil.which(arguments[0])
    if tool is None:
        return None
    done = subprocess.run(  # nosec B603: dpkg's own tools by their full path, no shell, arguments mdk wrote or read from the loader
        [tool, *arguments[1:]], capture_output=True, text=True
    )
    return done.stdout if done.returncode == 0 else ""


def promised_packages(roots: List[str]) -> Optional[Set[str]]:
    """`roots` and every package they need, as this system's package database
    has them. Of the alternatives of one requirement ("a | b") only the first
    is followed: it is the one a system gets unless someone chose otherwise,
    and that this environment has both installed says nothing of a console.
    None where there is no such database, or it did not answer."""
    listing = _query("dpkg-query", "-W", "-f", "${Package}\t${Depends}, ${Pre-Depends}\n")
    if not listing:
        return None
    needs: Dict[str, List[str]] = {}
    for line in listing.splitlines():
        name, _, depends = line.partition("\t")
        # "a (>= 1) | b, c:any": the first alternative of each requirement, its name only.
        needs[name] = [
            re.split(r"[ (:]", requirement.split("|")[0].strip(), 1)[0]
            for requirement in depends.split(",")
            if requirement.strip()
        ]
    found: Set[str] = set()
    pending = list(roots)
    while pending:
        name = pending.pop()
        if name in needs and name not in found:
            found.add(name)
            pending += needs[name]
    return found


def package_of(path: str) -> Optional[str]:
    """The package a file belongs to, or None. Debian records a library
    under /usr even when it is opened through the /lib link."""
    # A relative path names a file only from the loader's working directory
    # when it loaded it, which the simulator does not know; `dpkg -S` would
    # match it by suffix, and a game's own copy could be taken for the
    # system's. Its owner is not known, and is not guessed.
    if not Path(path).is_absolute():
        return None
    for candidate in (path, "/usr" + path, str(Path(path).resolve())):
        for line in (_query("dpkg", "-S", candidate) or "").splitlines():
            # "libc6:arm64: /usr/lib/...". A line about a diversion names no owner.
            if not line.startswith("diversion ") and ": " in line:
                return line.split(":", 1)[0]
    return None


def judge(paths: List[str], profile: Dict[str, Any]) -> Dict[str, Any]:
    """The session record's account of the libraries loaded.

    `loaded` is what was observed. With a package database each one is then
    placed: nothing is said of one whose package the profile's packages
    bring; `outside_profile` lists those of another package; `unplaced`
    lists those whose owning package could not be verified (none owns them,
    the loader named them by a relative path, or the database could not be
    asked): they are not known to be promised, and not known to be missing
    either."""
    names = [Path(path).name for path in paths]
    if not paths:
        # The loader said nothing: a static program, or no report was written.
        return {"loaded": [], "judged": False, "reason": "the loader reported no library"}
    roots = list(profile["base_packages"]) + sorted(set(profile["libraries"].values())) + list(profile["packages"])
    promised = promised_packages(roots)
    if promised is None:
        return {"loaded": names, "judged": False, "reason": "no package database answered here"}
    outside, unplaced = [], []
    for path in paths:
        package = package_of(path)
        if package is None:
            unplaced.append(Path(path).name)
        elif package not in promised:
            outside.append({"library": Path(path).name, "package": package})
    return {"loaded": names, "judged": True, "outside_profile": outside, "unplaced": unplaced}


def describe(account: Dict[str, Any], profile: str) -> List[str]:
    lines = [f"  libraries loaded: {len(account['loaded'])}"]
    if not account["judged"]:
        return lines + [
            f"    not judged: {account['reason']}. In the SDK environment (--container) a dynamic "
            "program's libraries are placed among what the profile promises"
        ]
    for found in account["outside_profile"]:
        lines.append(
            f"    W-LIB-LOADED {found['library']} (package {found['package']}) is not among what {profile} "
            "promises: a console may not have it"
        )
    for name in account["unplaced"]:
        lines.append(
            f"    W-LIB-UNPLACED {name}: mdk could not verify the package that owns it, and cannot say "
            "whether a console has it"
        )
    if not account["outside_profile"] and not account["unplaced"]:
        lines.append(f"    all of them are among what {profile} promises")
    return lines
