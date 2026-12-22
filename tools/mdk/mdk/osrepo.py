# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""The MUN OS checkout mdk works with: where it is, which revision it is,
and its card tool.

The card format, its validator and the save rules belong to MUN OS; the
console runs the same code. mdk never reimplements them: it imports the
`mun_card` package and runs the `mun-card` tool from a MUN OS checkout, and
reports which revision that was against the one this devkit was checked with
(mun-os.lock.json)."""

import ast
import hashlib
import json
import os
import subprocess  # nosec B404: asks Git about the MUN OS checkout and fetches it; each call is reviewed on its line
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .errors import MdkError

DEVKIT_ROOT = Path(__file__).resolve().parents[3]
LOCK_FILE = DEVKIT_ROOT / "mun-os.lock.json"
# Where `mdk os fetch` puts the pinned MUN OS: the devkit's own copy.
FETCHED = DEVKIT_ROOT / ".local" / "mun-os"


# A development reference: the same facts as the lock, about another exact
# revision of MUN OS, kept on this computer only (`mdk os reference`). It is
# used only when asked for by name, so that work against a MUN OS that is
# not released yet is checked as strictly as work against the released one,
# and nothing about that revision is written into the devkit.
REFERENCE_FILE = DEVKIT_ROOT / ".local" / "mun-os.reference.json"
REFERENCE_VARIABLE = "MDK_OS_REFERENCE"
DEVELOPMENT = "development"


def development() -> bool:
    """Whether this run was asked to check against the development reference."""
    asked = os.environ.get(REFERENCE_VARIABLE, "")
    if asked not in ("", DEVELOPMENT):
        raise MdkError("E-OS-REFERENCE", f"{REFERENCE_VARIABLE}={asked!r} is not a reference mdk knows.",
                       f"Unset it for the published pin, or set it to {DEVELOPMENT!r}.")
    return asked == DEVELOPMENT


def lock() -> Dict[str, Any]:
    """What MUN OS is checked against: the published pin, or the development
    reference when this run asks for it."""
    if not development():
        return json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    try:
        return json.loads(REFERENCE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MdkError("E-OS-REFERENCE", "There is no development reference of MUN OS on this computer to check against.",
                       "Make one from the checkout you mean, with `mdk os reference --mun-os DIR`, or unset "
                       f"{REFERENCE_VARIABLE} to use the published pin.", str(exc))


def write_reference(root: Path) -> Dict[str, Any]:
    """Record `root`, a MUN OS checkout, as this computer's development
    reference: its commit, the trees and the hashes of the files the
    published lock names. The parts mdk reads must be committed there: a
    reference is an exact revision, not a state of a working folder."""
    published = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    commit = _git(root, "rev-parse", "HEAD")
    if commit is None:
        raise MdkError("E-OS-REFERENCE", f"{root} is not a Git checkout of MUN OS.",
                       "A development reference is made from a checkout: it records a commit.")
    trees, files = {}, {}
    for tree in published["trees"]:
        if _git(root, "status", "--porcelain", "--", tree):
            raise MdkError("E-OS-REFERENCE", f"{tree} has uncommitted changes in {root}.",
                           "Commit them there first: a reference is an exact revision.")
        trees[tree] = _git(root, "rev-parse", f"HEAD:{tree}")
    for name in published["files_sha256"]:
        if _git(root, "status", "--porcelain", "--", name):
            raise MdkError("E-OS-REFERENCE", f"{name} has uncommitted changes in {root}.",
                           "Commit them there first: a reference is an exact revision.")
        files[name] = _sha256(root / name)
    reference = {"_comment": "A development reference of MUN OS for this computer only (mdk os reference). Not the "
                             "published pin, which is mun-os.lock.json.",
                 "repository": published["repository"],
                 "release": "development " + _revision_name(root, commit),
                 "commit": commit, "trees": trees, "files_sha256": files}
    REFERENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
    REFERENCE_FILE.write_text(json.dumps(reference, indent=2) + "\n", encoding="utf-8")
    return reference


def find(explicit: Optional[str] = None) -> Path:
    """The MUN OS checkout: --mun-os, then MUN_OS_DIR, then the copy `mdk os
    fetch` made (.local/mun-os), then ../mun-os beside the devkit. It must
    hold the card tool."""
    candidates = [explicit, os.environ.get("MUN_OS_DIR"), str(FETCHED), str(DEVKIT_ROOT.parent / "mun-os")]
    for candidate in candidates:
        if not candidate:
            continue
        root = Path(candidate).expanduser().resolve()
        if (root / "tools" / "mun-card" / "mun_card" / "__init__.py").is_file():
            return root
        if candidate is explicit or candidate == os.environ.get("MUN_OS_DIR"):
            raise MdkError("E-OS-TOOLS", f"{root} is not a MUN OS checkout (no tools/mun-card).",
                           "Point --mun-os or MUN_OS_DIR at a checkout of " + lock()["repository"] + ".")
    raise MdkError("E-OS-TOOLS", "No MUN OS checkout found.",
                   "Run `mdk os fetch` to get the pinned revision, or set MUN_OS_DIR to a checkout of "
                   f"{lock()['repository']}.\n"
                   f"This devkit was checked against {lock()['release']} ({lock()['commit'][:12]}).")


def fetch(source: Optional[str] = None) -> Path:
    """Put the pinned MUN OS revision in .local/mun-os: a clone of the
    repository the lock names (or of `source`, a path or URL, to avoid the
    network), at the pinned commit. An existing copy is brought to the pin,
    never trusted as it is. Returns the checkout, verified against the pin."""
    pinned = lock()
    origin = source or pinned["repository"]

    def run(*arguments: str, cwd: Optional[Path] = None) -> None:
        done = subprocess.run(  # nosec B603, B607: no shell; the source follows `--`; git from PATH on purpose: the developer's
            ["git", *arguments], cwd=str(cwd) if cwd else None, capture_output=True, text=True,
            check=False, env=_git_environment())
        if done.returncode != 0:
            raise MdkError("E-OS-FETCH", f"`git {' '.join(arguments[:2])}` failed while fetching MUN OS.",
                           f"Check that {origin} is reachable and holds {pinned['commit'][:12]} ({pinned['release']}).",
                           (done.stderr or done.stdout).strip())

    if not (FETCHED / ".git").exists():
        FETCHED.parent.mkdir(parents=True, exist_ok=True)
        # After `--` the source is a repository's name whatever it looks
        # like: one that starts with '-' is not read as an option of Git's.
        run("clone", "--quiet", "--no-checkout", "--", origin, str(FETCHED))
    elif _git(FETCHED, "cat-file", "-e", pinned["commit"] + "^{commit}") is None:
        run("fetch", "--quiet", "--tags", "--", origin, cwd=FETCHED)
    run("-c", "advice.detachedHead=false", "checkout", "--quiet", "--detach", pinned["commit"], cwd=FETCHED)
    found = identity(FETCHED)
    if found["pin"] != "match":
        raise MdkError("E-OS-PIN", "The fetched MUN OS is not what the lock describes.",
                       "The lock's commit, trees and file hashes must agree; see mun-os.lock.json.",
                       "\n".join(found["differences"]))
    return FETCHED


def _git_environment() -> Dict[str, str]:
    """The environment for a Git command aimed at a checkout: this process's
    without the variables with which Git points a command at a repository
    (GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE and the rest of `git rev-parse
    --local-env-vars`). A Git hook exports them, and whatever it starts
    inherits them: `git -C DIR` would then still answer for the hook's
    repository, and mdk would report its revision as MUN OS's."""
    try:
        local = subprocess.run(  # nosec B603, B607: no shell, fixed arguments; git from PATH on purpose: the developer's
            ["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True,
            check=False).stdout.split()
    except OSError:
        local = []
    return {key: value for key, value in os.environ.items() if key not in set(local)}


def _revision_name(root: Path, commit: str) -> str:
    """How a checkout's revision is named to a reader: its tag when HEAD is
    exactly a tagged commit, otherwise the commit's first 12 characters.
    Never the nearest earlier tag with a distance: on a branch whose history
    does not descend from the latest tags, `git describe` would name an old
    release beside the one the lock gives (v0.1.0-dev.1-36-g… against
    v0.1.0-dev.6), which reads as two versions at once."""
    return _git(root, "describe", "--tags", "--exact-match") or commit[:12]


def _git(root: Path, *args: str) -> Optional[str]:
    try:
        done = subprocess.run(  # nosec B603, B607: no shell; this module's own arguments on a checkout; git from PATH on purpose: the developer's
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False,
            env=_git_environment())
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _sha256(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def identity(root: Path) -> Dict[str, Any]:
    """What this checkout is, and whether it is what the devkit was checked
    against. Two answers, kept apart:

    `pin` is about the tools mdk reads from it (the trees and files the lock
    names): "match", "differs", or "unverified" (no Git metadata, as inside
    the build container, where the host has already reported it).

    `exact` is about the revision itself: True when HEAD is the very commit
    the lock names, False when it is another commit, even one with the same
    tools (a change to the launcher alone, say), None when there is no Git
    metadata to tell."""
    pinned = lock()
    commit = _git(root, "rev-parse", "HEAD")
    found: Dict[str, Any] = {"path": str(root), "commit": commit,
                             "describe": _revision_name(root, commit) if commit else None,
                             "pinned_release": pinned["release"], "pinned_commit": pinned["commit"], "differences": []}
    found["exact"] = None if commit is None else commit == pinned["commit"]
    if commit is None:
        found["pin"] = "unverified"
    else:
        for tree, wanted in pinned["trees"].items():
            have = _git(root, "rev-parse", f"HEAD:{tree}")
            if have != wanted:
                found["differences"].append(f"{tree} is tree {have}, pinned {wanted}")
            if _git(root, "status", "--porcelain", "--", tree):
                found["differences"].append(f"{tree} has uncommitted changes")
    for name, wanted in pinned["files_sha256"].items():
        have = _sha256(root / name)
        if have is None and commit is None:
            continue                     # a partial copy (the build environment mounts only the card tool)
        if have != wanted:
            found["differences"].append(f"{name} has SHA-256 {have}, pinned {wanted}")
    if commit is not None or found["differences"]:
        found["pin"] = "differs" if found["differences"] else "match"
    return found


def describe(found: Dict[str, Any]) -> str:
    revision = found["describe"] or (found["commit"][:12] if found["commit"] else "a copy without Git metadata")
    against = "this computer's development reference" if development() else "the pinned tools"
    words = {"match": f"matches {against}", "unverified": "not verified here",
             "differs": f"DIFFERS from {against}"}[found["pin"]]
    if found["pin"] == "match" and found["exact"] is False:
        words += f", at another revision than {found['pinned_commit'][:12]}"
    return f"MUN OS tools: {found['path']} at {revision}; {words} ({found['pinned_release']})"


def require(explicit: Optional[str] = None, quiet: bool = False) -> Path:
    """The checkout, after reporting its revision. Tools that differ from the
    pin are a warning; the same tools at another revision are said without
    one. With MDK_STRICT_PIN=1 both are errors: strict means the very commit
    the lock names, whatever changed since."""
    root = find(explicit)
    found = identity(root)
    strict = os.environ.get("MDK_STRICT_PIN") == "1"
    if strict and found["pin"] == "match" and found["exact"] is False:
        raise MdkError("E-OS-PIN", "The MUN OS checkout is another revision than the one this devkit was checked against.",
                       f"Check out {found['pinned_commit'][:12]} ({found['pinned_release']}), or unset MDK_STRICT_PIN: "
                       "the tools mdk reads are the same there, and without strict mode that is enough.",
                       f"HEAD is {found['commit']}, the lock names {found['pinned_commit']}")
    if found["pin"] == "differs":
        detail = "\n".join(found["differences"])
        if strict:
            raise MdkError("E-OS-PIN", "The MUN OS checkout is not the revision this devkit was checked against.",
                           f"Check out {found['pinned_commit'][:12]} ({found['pinned_release']}), or unset MDK_STRICT_PIN.",
                           detail)
        print(f"warning: {describe(found)}\n  " + detail.replace("\n", "\n  "), file=sys.stderr)
    elif not quiet:
        print(describe(found), file=sys.stderr)
    return root


def mun_card(root: Path):
    """The console's own card package, imported from the checkout."""
    path = str(root / "tools" / "mun-card")
    if path not in sys.path:
        sys.path.insert(0, path)
    import mun_card  # and each submodule by name: the package initialises them lazily
    import mun_card.image
    import mun_card.minitoml
    import mun_card.saves
    import mun_card.errors
    import mun_card.shape
    import mun_card.shapetools
    import mun_card.source
    import mun_card.validate
    return mun_card


def tells_editions(root: Path) -> bool:
    """Whether the card tool at `root` gives a card its edition: it has the
    module that reads one, which v0.1.0-dev.5 does not."""
    return (root / "tools" / "mun-card" / "mun_card" / "edition.py").is_file()


def content_bounds(root: Path) -> Optional[Callable[..., None]]:
    """MUN OS's own check that a content tree is within the bounds every
    reader of a card holds it to (`edition.check_tree`), or None when the
    MUN OS at `root` has no such check: its card tool then has the only
    word, when the image is made."""
    mun_card(root)
    try:
        import mun_card.edition as edition
    except ImportError:
        return None
    return getattr(edition, "check_tree", None)


# The launcher that tells a game the console's language, and the table of the languages it has: each
# code with the locale it gives the game as LANG (MUN OS's docs/runtime.md).
LAUNCHER = "services/mun-launchd/launchd.py"
LANGUAGES_NAME = "GAME_LANGUAGES"


def game_languages(root: Path) -> Optional[Dict[str, str]]:
    """The languages the MUN OS at `root` tells its games, as its launcher
    has them: {code: the locale it sets as LANG}. None when that MUN OS
    tells games no language: its launcher has no such table, as up to the
    revision this devkit is pinned to, or it is not there to read.

    The table is read as the literal it is in the launcher's source, never
    by running the launcher, which needs the console's services. A launcher
    that is there and cannot be read, or a table that is not a literal of
    codes and locales, is refused: it would be a guess to say which
    languages that MUN OS has."""
    unreadable = MdkError("E-OS-TOOLS", f"The MUN OS at {root} has a launcher ({LAUNCHER}) whose table of the "
                          f"languages it tells games ({LANGUAGES_NAME}) mdk cannot read.",
                          "Run `mdk doctor` to see which MUN OS is in use; if it is a released one, please report it.")
    try:
        tree = ast.parse((root / LAUNCHER).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError) as exc:
        raise unreadable from exc
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == LANGUAGES_NAME
                                                for target in node.targets):
            try:
                table = ast.literal_eval(node.value)
            except ValueError:
                table = None
            if not (isinstance(table, dict) and table
                    and all(isinstance(code, str) and isinstance(locale, str) for code, locale in table.items())):
                raise unreadable
            return table
    return None


def card_tool(root: Path) -> List[str]:
    return [sys.executable, str(root / "tools" / "mun-card" / "mun-card")]


def package_name(root: Path, file_name: str) -> Optional[Dict[str, Any]]:
    """What the card tool at `root` says of `file_name` as the name of a game
    package, by the rule the console's library reads (`mun-card package-name
    --json`): whether it is valid, why not, and a name that would do. None
    when the tool has no such command, as up to v0.1.0-dev.5: that MUN OS
    reads no game packages, and a pack of it stays a disk image."""
    done = subprocess.run(  # nosec B603: this Python and the checkout's card tool, no shell; the name follows `--`
        card_tool(root) + ["package-name", "--json", "--", file_name], capture_output=True, text=True, check=False)
    if done.returncode == 2 and not done.stdout and "invalid choice" in done.stderr and "package-name" in done.stderr:
        return None
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = None
    # The command's contract: exit 0 for a valid name and 1 for one it refuses, with its answer either way.
    if not isinstance(answer, dict) or done.returncode not in (0, 1) or answer.get("valid") is not (done.returncode == 0):
        raise MdkError("E-CARD-TOOL", "MUN OS's card tool gave no answer mdk can read about a game package's name.",
                       "Run `mdk doctor` to see which MUN OS is in use; if it is a released one, please report it.",
                       (done.stderr or done.stdout).strip())
    return answer
