# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
"""Install a packed game into a mun-os checkout and launch `mun play` (QEMU)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess  # nosec B404: starts mun play / mun get with a fixed argv
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

try:
    from .state import windows_explorer_path
except ImportError:  # unittest loads tools/gui on sys.path as flat modules
    from state import windows_explorer_path

# mun play --card NAME: 2–16 characters (same rule as mun-os).
_CARD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{1,15}$")

# Public preview a player downloads. Packing still uses the pinned tools.
DEFAULT_GET_URL = (
    "https://github.com/Play-MUN/mun-os/releases/download/"
    "v0.1.0-dev.6/release.json"
)

QEMU_HELP = {
    "win32-x86": "https://www.qemu.org/download/#windows",
    "win32-arm": "https://www.msys2.org",
    "darwin": "https://www.qemu.org/download/#macos",
    "linux": "https://www.qemu.org/download/#linux",
}


def sanitize_card_name(raw: str, fallback: str = "game") -> str:
    """Turn a project name into a legal short card stem for `mun play --card`."""
    text = (raw or "").strip().lower()
    text = re.sub(r"[^a-z0-9._-]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-._")
    if len(text) < 2:
        text = fallback
    if len(text) > 16:
        text = text[:16].rstrip("-._")
    if len(text) < 2:
        text = "game"
    if not _CARD_RE.match(text):
        text = "game"
    return text


def find_packed_image(project_dir: Path, project_name: Optional[str] = None) -> Path:
    """`build/<name>.mun` or `.img` after `mdk pack`, or the newest of either."""
    build = project_dir / "build"
    if project_name:
        for suffix in (".mun", ".img"):
            preferred = build / f"{project_name}{suffix}"
            if preferred.is_file():
                return preferred
    if not build.is_dir():
        raise FileNotFoundError(f"No build/ folder in {project_dir} — Pack the card first.")
    packages = list(build.glob("*.mun")) + list(build.glob("*.img"))
    packages.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    if not packages:
        raise FileNotFoundError(
            f"No .mun or .img in {build} — press Pack card first.")
    return packages[0]


def read_project_name(project_dir: Path) -> str:
    path = project_dir / "mun-project.toml"
    if not path.is_file():
        return "game"
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("name") and "=" in line:
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value:
                return value
    return "game"


def install_card_image(image: Path, mun_os: Path, card_name: str) -> Path:
    """Copy the packed image to mun-os `.local/gamecards/<card_name>.img`.

    A `.mun` package is the same disk image; the virtual console still
    attaches it as `.img`.
    """
    if not _CARD_RE.match(card_name):
        raise ValueError(
            f"Card name {card_name!r} must be 2–16 characters "
            "(letters, digits, . _ -).")
    if not (mun_os / "mun").is_file():
        raise FileNotFoundError(
            f"Not a mun-os checkout (no mun script):\n{mun_os}")
    if not image.is_file():
        raise FileNotFoundError(f"Packed card not found:\n{image}")
    dest_dir = mun_os / ".local" / "gamecards"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{card_name}.img"
    shutil.copy2(image, dest)
    return dest


def _in_wsl() -> bool:
    if not Path("/mnt/c").is_dir():
        return False
    version = Path("/proc/version")
    if not version.is_file():
        return False
    return "microsoft" in version.read_text(encoding="utf-8", errors="ignore").lower()


def console_image_ready(mun_os: Path) -> bool:
    """True when `mun get` has installed at least one QEMU image."""
    builds = mun_os / ".local" / "mun" / "builds"
    if not builds.is_dir():
        return False
    try:
        return any(builds.iterdir())
    except OSError:
        return False


def qemu_candidates() -> List[Path]:
    """Places QEMU may live on this computer, including Windows from WSL."""
    names = ("qemu-system-aarch64", "qemu-system-aarch64.exe")
    found: List[Path] = []
    for name in names:
        which = shutil.which(name)
        if which:
            found.append(Path(which))
    extras = [
        Path("/usr/bin/qemu-system-aarch64"),
        Path("/opt/homebrew/bin/qemu-system-aarch64"),
        Path("/usr/local/bin/qemu-system-aarch64"),
        Path("/mnt/c/Program Files/qemu/qemu-system-aarch64.exe"),
        Path("/mnt/c/Program Files/QEMU/qemu-system-aarch64.exe"),
        Path("/mnt/c/msys64/clangarm64/bin/qemu-system-aarch64.exe"),
        Path("C:/Program Files/qemu/qemu-system-aarch64.exe"),
        Path("C:/msys64/clangarm64/bin/qemu-system-aarch64.exe"),
    ]
    for path in extras:
        if path.is_file():
            found.append(path)
    # Unique, existing files only.
    seen = set()
    unique: List[Path] = []
    for path in found:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def qemu_ready() -> bool:
    """QEMU the virtual console will actually run: Windows QEMU when Play is launched from WSL."""
    if _in_wsl() or os.name == "nt":
        win = [
            Path("/mnt/c/Program Files/qemu/qemu-system-aarch64.exe"),
            Path("/mnt/c/Program Files/QEMU/qemu-system-aarch64.exe"),
            Path("/mnt/c/msys64/clangarm64/bin/qemu-system-aarch64.exe"),
            Path("C:/Program Files/qemu/qemu-system-aarch64.exe"),
            Path("C:/msys64/clangarm64/bin/qemu-system-aarch64.exe"),
        ]
        if any(path.is_file() for path in win):
            return True
        finder = "where.exe" if shutil.which("where.exe") else None
        if finder:
            try:
                done = subprocess.run(  # nosec B603: asks Windows where QEMU is
                    [finder, "qemu-system-aarch64"],
                    capture_output=True, text=True, timeout=10, check=False)
                if done.returncode == 0 and done.stdout.strip():
                    return True
            except (OSError, subprocess.TimeoutExpired):
                pass
        if os.name == "nt":
            return shutil.which("qemu-system-aarch64") is not None or shutil.which(
                "qemu-system-aarch64.exe") is not None
        # WSL without a Windows QEMU: a Linux qemu will not open the Windows mun play window.
        return False
    return bool(qemu_candidates())


def qemu_help_url() -> str:
    if os.name == "nt" or _in_wsl():
        machine = os.environ.get("PROCESSOR_ARCHITECTURE", "")
        try:
            uname = os.uname().machine.lower()  # type: ignore[attr-defined]
        except AttributeError:
            uname = ""
        arm = "ARM" in machine.upper() or "aarch64" in uname or "arm64" in uname
        return QEMU_HELP["win32-arm" if arm else "win32-x86"]
    if sys.platform == "darwin":
        return QEMU_HELP["darwin"]
    return QEMU_HELP["linux"]


def get_release_url(devkit: Optional[Path] = None) -> str:
    """Prefer the lock's release tag when it names a public preview."""
    if devkit is None:
        return DEFAULT_GET_URL
    lock = devkit / "mun-os.lock.json"
    try:
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_GET_URL
    release = str(data.get("release") or "")
    match = re.search(r"(v0\.\d+\.\d+-dev\.\d+)", release)
    if not match:
        return DEFAULT_GET_URL
    tag = match.group(1)
    return f"https://github.com/Play-MUN/mun-os/releases/download/{tag}/release.json"


def mun_python_command(mun_os: Path, args: Sequence[str]) -> Tuple[List[str], Path, str]:
    """Argv, cwd and a human label for `mun …` on this host."""
    mun_script = mun_os / "mun"
    if not mun_script.is_file():
        raise FileNotFoundError(f"No mun script in {mun_os}")
    win = windows_explorer_path(mun_os.resolve())
    if win and (_in_wsl() or os.name == "nt"):
        if os.name == "nt":
            command = ["py", "-3", "mun", *args]
            return command, mun_os, "py mun " + " ".join(args)
        quoted = " ".join("'" + a.replace("'", "''") + "'" for a in args)
        ps = f"Set-Location -LiteralPath '{win}'; py -3 mun {quoted}"
        command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps]
        return command, Path.cwd(), "powershell: py mun " + " ".join(args)
    command = [sys.executable, str(mun_script), *args]
    return command, mun_os, f"{sys.executable} mun " + " ".join(args)


def play_log_path(mun_os: Path) -> Path:
    folder = mun_os / ".local" / "mun"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "gui-play.log"


def launch_mun_play(mun_os: Path, card_name: str) -> Tuple[subprocess.Popen, str]:
    """Start `mun play --card` detached. Raises if it dies immediately."""
    if not _CARD_RE.match(card_name):
        raise ValueError(f"Bad card name: {card_name}")
    if not qemu_ready():
        raise FileNotFoundError(
            "QEMU (qemu-system-aarch64) was not found.\n\n"
            "Install QEMU 8.2 or later, then try Play again.\n"
            f"{qemu_help_url()}")
    if not console_image_ready(mun_os):
        raise FileNotFoundError(
            "No MUN OS image is installed in this checkout.\n\n"
            "On the Setup tab press Get console image (mun get), then Play again.")

    command, cwd, how = mun_python_command(mun_os, ["play", "--card", card_name])
    log = play_log_path(mun_os)
    handle = open(log, "w", encoding="utf-8")
    kwargs = {
        "cwd": str(cwd),
        "stdout": handle,
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
        )
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(command, **kwargs)  # nosec B603: fixed argv, no shell
    except OSError:
        handle.close()
        raise
    time.sleep(2.0)
    code = proc.poll()
    handle.close()
    if code not in (None, 0):
        detail = ""
        try:
            detail = log.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            detail = ""
        raise RuntimeError(
            f"`mun play` exited immediately (status {code}).\n"
            f"Log: {log}\n\n{detail or '(no output)'}")
    return proc, how


def install_and_play(project_dir: Path, mun_os: Path, card_name: Optional[str] = None) -> Tuple[Path, str]:
    """Copy the project's packed image into mun-os and launch QEMU. Returns (dest, how)."""
    name = read_project_name(project_dir)
    card = sanitize_card_name(card_name or name)
    image = find_packed_image(project_dir, name)
    dest = install_card_image(image, mun_os, card)
    _proc, how = launch_mun_play(mun_os, card)
    return dest, how
