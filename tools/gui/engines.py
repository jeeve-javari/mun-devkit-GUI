# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
"""Engine lanes the GUI offers — every developer, not only one stack.

A MUN game is always an AArch64 Linux program on a Game Card. Engines differ
only in how far the SDK can walk someone from editor → card today.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# What Create project does for this lane.
ACTION_MDK_NEW = "mdk_new"          # `mdk new --engine …`
ACTION_COPY_SAMPLE = "copy_sample"  # copy a Devkit sample tree (tests / fallback)
ACTION_GUIDE = "guide"              # no scaffold yet — show the path clearly

STATUS_READY = "ready"        # can create + pack with current tools
STATUS_PARTIAL = "partial"    # sample / adapter exist; console package not ready
STATUS_PLANNED = "planned"    # hardware may allow it; SDK has no lane yet


@dataclass(frozen=True)
class EngineLane:
    id: str
    label: str
    status: str
    blurb: str
    next_steps: Tuple[str, ...]
    action: str
    sample_rel: Optional[str] = None   # under the Devkit root
    docs_rel: Optional[str] = None
    profile: str = "linux-arm64-gl-v0"
    mdk_engine: Optional[str] = None   # `mdk new --engine`

    @property
    def status_label(self) -> str:
        return {
            STATUS_READY: "Ready to start",
            STATUS_PARTIAL: "In progress",
            STATUS_PLANNED: "Planned",
        }.get(self.status, self.status)

    @property
    def combo_label(self) -> str:
        return f"{self.label}  ·  {self.status_label}"


# Order = how the Project tab lists them.
LANES: Tuple[EngineLane, ...] = (
    EngineLane(
        id="native",
        label="Native (C / SDL2)",
        status=STATUS_READY,
        blurb=("The reference path. Creates a small OpenGL game you can Build, "
               "Check, Pack, and run in QEMU today."),
        next_steps=(
            "Create project (`mdk new`).",
            "Setup → Build SDK environment if you have not.",
            "Build → Check → Pack → Play in MUN OS.",
        ),
        action=ACTION_MDK_NEW,
        docs_rel="samples/hello-mun/README.md",
        mdk_engine="c",
    ),
    EngineLane(
        id="godot3",
        label="Godot 3",
        status=STATUS_READY,
        blurb=("Official Godot 3 lane: MUN build of FRT plus game.pck. Create the "
               "hello-mun-godot3 sample, build the engine once, then Pack. A console "
               "has not been tried yet — the simulator has."),
        next_steps=(
            "Create project (`mdk new --engine godot3`).",
            "Setup → Build SDK environment if you have not.",
            "Press Build Godot 3 engine once (engines/godot3/template/build.sh).",
            "For a game with pictures or sounds, export game.pck from Godot 3.",
            "Build → Check → Pack → Play in MUN OS. See engines/godot3/README.md.",
        ),
        action=ACTION_MDK_NEW,
        sample_rel="samples/hello-mun-godot3",
        docs_rel="engines/godot3/README.md",
        mdk_engine="godot3",
    ),
    EngineLane(
        id="godot36",
        label="Godot 3.6+",
        status=STATUS_PARTIAL,
        blurb=("Still Godot 3 family. The official lane pins one FRT build "
               "(engines/godot3/engine.pin). Match that engine, or stay on Godot 3.5."),
        next_steps=(
            "Prefer the Godot 3 lane and the pinned engine today.",
            "Start from `mdk new --engine godot3` and retarget carefully.",
            "Report which 3.6.x pair worked so the pin can move.",
        ),
        action=ACTION_GUIDE,
        docs_rel="engines/godot3/README.md",
    ),
    EngineLane(
        id="godot4",
        label="Godot 4.7",
        status=STATUS_PARTIAL,
        blurb=("Official Godot 4.7.2 adapter and sample exist. A Godot 4 game needs "
               "a display server; that profile is beta, so `mdk pack` refuses it "
               "(E-PROFILE-BETA). You can create, build and simulate."),
        next_steps=(
            "Create project (`mdk new --engine godot4`).",
            "Build the Godot 4 engine once (engines/godot/template/build.sh).",
            "Build and Simulate. Do not expect Pack → Play until a console profile exists.",
            "Read engines/godot/README.md.",
        ),
        action=ACTION_MDK_NEW,
        sample_rel="samples/hello-mun-godot",
        docs_rel="engines/godot/README.md",
        profile="linux-arm64-wayland-v0",
        mdk_engine="godot4",
    ),
    EngineLane(
        id="unity",
        label="Unity",
        status=STATUS_PLANNED,
        blurb=("Board / image work may allow a Linux ARM64 player later. The SDK "
               "has no Unity export target or runtime profile extras yet."),
        next_steps=(
            "Build or obtain an AArch64 Linux player that fits a MUN profile.",
            "Entry ELF ≤ 64 MiB; card content/ is data only (noexec).",
            "Wire saves via MUN_SAVE_FILE / MUN_SAVE_SOCKET (see mun-os docs).",
            "Until a Unity lane exists, use Bring your own binary below.",
        ),
        action=ACTION_GUIDE,
        docs_rel="docs/gui.md",
    ),
    EngineLane(
        id="unreal",
        label="Unreal Engine",
        status=STATUS_PLANNED,
        blurb=("Same story as Unity: silicon may run it; MUN needs a profile "
               "(likely Vulkan), a cooked arm64 binary, and SDK packaging."),
        next_steps=(
            "Track runtime profile work with MUN OS (GL today; Vulkan may be needed).",
            "Cook a Linux ARM64 game that links only allowed libs (or static).",
            "Use Bring your own binary when you have an entry ELF + content tree.",
        ),
        action=ACTION_GUIDE,
        docs_rel="docs/gui.md",
    ),
    EngineLane(
        id="other",
        label="Bring your own binary",
        status=STATUS_READY,
        blurb=("Any engine or custom stack: if you can produce an AArch64 Linux "
               "ELF for a MUN runtime profile, the SDK can pack and play it."),
        next_steps=(
            "Create a folder with mun-project.toml (or start from Native and replace the binary).",
            "Point build.run / entry at your arm64 game; put data under content/.",
            "Check → Pack → Play in MUN OS.",
            "Read mun-os docs/guides/port-a-game.md for the contracts.",
        ),
        action=ACTION_MDK_NEW,
        docs_rel="samples/hello-mun/README.md",
        mdk_engine="c",
    ),
)

_BY_ID: Dict[str, EngineLane] = {lane.id: lane for lane in LANES}
_ALIASES = {"godot35": "godot3", "godot47": "godot4"}


def get_lane(lane_id: str) -> EngineLane:
    key = _ALIASES.get(lane_id, lane_id)
    try:
        return _BY_ID[key]
    except KeyError as exc:
        raise KeyError(f"Unknown engine lane: {lane_id!r}") from exc


def combo_choices() -> List[str]:
    return [lane.combo_label for lane in LANES]


def lane_from_combo(label: str) -> EngineLane:
    for lane in LANES:
        if lane.combo_label == label or lane.label == label or lane.id == label:
            return lane
    if label in _ALIASES:
        return get_lane(label)
    return get_lane("native")


def sample_skip_names() -> frozenset:
    """Dirs/files not copied when scaffolding from a sample."""
    return frozenset({
        ".git", ".import", "build", "__pycache__", ".godot",
        "README.md",
    })


def copy_sample_project(
    devkit: Path,
    sample_rel: str,
    dest: Path,
    *,
    title: str,
    name: str,
) -> Path:
    """Copy a sample into `dest` (must not exist or be empty)."""
    source = (devkit / sample_rel).resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"Sample missing: {source}")
    dest = Path(dest)
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise FileExistsError(f"{dest} already exists and is not empty")
    dest.mkdir(parents=True, exist_ok=True)
    skip = sample_skip_names()
    for item in source.iterdir():
        if item.name in skip:
            continue
        target = dest / item.name
        if item.is_dir():
            shutil.copytree(item, target, ignore=shutil.ignore_patterns(
                ".import", "build", "__pycache__", "*.pyc"))
        else:
            shutil.copy2(item, target)
    readme = dest / "README.md"
    readme.write_text(
        f"# {title}\n\n"
        f"Started from the sample `{sample_rel}` "
        f"(project name `{name}`).\n\n"
        f"See the docs for this engine lane, then Pack / Play.\n",
        encoding="utf-8",
    )
    return dest


def _pin_value(path: Path, key: str) -> str:
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip()
    raise FileNotFoundError(f"{path} names no {key}")


def godot3_engine(devkit: Path) -> Path:
    release = _pin_value(devkit / "engines" / "godot3" / "engine.pin", "frt")
    return devkit / ".local" / "godot3" / release / "mun" / "mun-godot3"


def godot4_engine(devkit: Path) -> Path:
    version = _pin_value(devkit / "engines" / "godot" / "fetch.sh", "version")
    return devkit / ".local" / "godot" / version / "mun" / "mun-godot4"


def engine_build_script(lane_id: str) -> Optional[str]:
    if lane_id in ("godot3", "godot35"):
        return "engines/godot3/template/build.sh"
    if lane_id in ("godot4", "godot47"):
        return "engines/godot/template/build.sh"
    return None


def engine_is_built(devkit: Path, lane_id: str) -> bool:
    if lane_id in ("godot3", "godot35"):
        try:
            return godot3_engine(devkit).is_file()
        except (OSError, FileNotFoundError):
            return False
    if lane_id in ("godot4", "godot47"):
        try:
            return godot4_engine(devkit).is_file()
        except (OSError, FileNotFoundError):
            return False
    return True


def detect_lane(project_dir: Path) -> Optional[str]:
    """Best-effort guess from an open project folder."""
    root = Path(project_dir)
    if not root.is_dir():
        return None
    lock = root / "mun-devkit.lock.json"
    if lock.is_file():
        try:
            engine = json.loads(lock.read_text(encoding="utf-8")).get("engine")
        except (OSError, ValueError, AttributeError):
            engine = None
        if engine == "godot3":
            return "godot3"
        if engine == "godot4":
            return "godot4"
        if engine == "c":
            return "native"
    godot = root / "game" / "project.godot"
    if not godot.is_file():
        godot = root / "project.godot"
    if godot.is_file():
        text = godot.read_text(encoding="utf-8", errors="ignore")
        if "config_version=5" in text or "Godot 4" in text:
            return "godot4"
        return "godot3"
    if (root / "src" / "main.c").is_file() and (root / "mun-project.toml").is_file():
        return "native"
    if (root / "mun-project.toml").is_file():
        return "other"
    return None


def summary_rows() -> List[Dict[str, str]]:
    """Rows for the Engines tab table."""
    return [
        {
            "engine": lane.label,
            "status": lane.status_label,
            "blurb": lane.blurb,
            "id": lane.id,
        }
        for lane in LANES
    ]
