# mun-devkit-GUI

**English** · [Español](gui.es.md)

This is the unofficial desktop front-end for
[Play MUN's mun-devkit](https://github.com/Play-MUN/mun-devkit). It is not
an official Play MUN product. Buttons run `mdk` (and, for Play, `mun`) with
the same arguments you would type; the log pane shows that output.

```sh
./mdk-gui
# or
./mdk gui
```

Needs a display (a normal desktop session, or Windows 11 WSLg). Python 3.9+
with Tk (`python3-tk` on Debian/Ubuntu).

SDK questions still belong on
[Play-MUN/mun-devkit](https://github.com/Play-MUN/mun-devkit). This fork
follows that project's `dev` branch for the host tool, Godot lanes and
samples.

## First run

On a computer that has never built a MUN game:

1. Get this repository: clone it, or download
   [v0.3.0](https://github.com/jeeve-javari/mun-devkit-GUI/releases/tag/v0.3.0)
   and unzip `mun-devkit-gui-v0.3.0.zip`.
2. Open the window (above, or the Windows launcher below).
3. **Setup**: Check, Get MUN OS tools, Diagnose Docker, Build SDK
   environment, then **Get console image**. Install QEMU 8.2 or later if
   the checklist says QEMU is missing.
4. **Project**: pick an engine, Create project, Build, Check, Pack.
5. **Simulate**: Play in MUN OS. The virtual console is a QEMU window of
   MUN OS, not the SDK simulator.

`mdk os fetch` puts the pinned MUN OS checkout in `.local/mun-os`. Play
uses that folder by default. **Get console image** runs `mun get` against
the public preview:

```text
https://github.com/Play-MUN/mun-os/releases/download/v0.1.0-dev.6/release.json
```

Packing still uses the revision in `mun-os.lock.json`. A `.mun` package and
an older `.img` are both copied into that checkout as
`.local/gamecards/NAME.img` for `mun play --card`.

If Play fails immediately, the window shows the log at
`.local/mun/gui-play.log` inside the mun-os folder.

## What it can do

| Tab | Actions | Same as |
| --- | --- | --- |
| Setup | Check this computer, fetch MUN OS tools, build the SDK environment, fetch the console image; **Check for updates** / **Update & restart** | `mdk doctor`, `mdk os fetch`, `mdk env build`, `mun get`; `git fetch` + `git pull --ff-only` |
| Project | Pick an **engine lane**, create a project, build the Godot engine once, then build / check / pack | `mdk new --engine`; Godot `build.sh`; `build`, `check`, `pack` |
| Engines | Honest map of every lane (ready / partial / planned) | — |
| Simulate | **Play in MUN OS** (copy packed `.mun` / `.img` → `mun play --card`); or SDK container session | `mun play --card …` / `mdk sim --container …` |

**Update & restart** (also the header **Update…** button) fetches this
fork's git remote, fast-forwards your current branch, then reopens the
window. It refuses a dirty tree or a diverged branch. Needs a normal git
clone (not a zip without `.git`).

The hello-mun headless demo script is off unless the open project is the
native C sample.

### Engine lanes

A MUN game is always an **AArch64 Linux** program on a Game Card.

| Lane | Status | Create project |
| --- | --- | --- |
| Native (C / SDL2) | Ready | `mdk new` (hello-mun) |
| Godot 3 | Ready | `mdk new --engine godot3`; build the engine once with `engines/godot3/template/build.sh`. Packs as `game.pck` plus the MUN FRT build. Not tried on a console yet |
| Godot 3.6+ | Partial | guide only — stay on the pinned Godot 3 engine |
| Godot 4.7 | Partial | `mdk new --engine godot4`. Build and simulate; `mdk pack` refuses the beta display-server profile (`E-PROFILE-BETA`) |
| Unity | Planned | guide — need arm64 player + profile work |
| Unreal | Planned | guide — likely needs Vulkan profile later |
| Bring your own binary | Ready | scaffolds the native card shell; replace the entry ELF |

See [`engines/godot3/README.md`](../engines/godot3/README.md) and
[`engines/godot/README.md`](../engines/godot/README.md). Porting a custom
binary: [port a game](https://github.com/Play-MUN/mun-os/blob/dev/docs/guides/port-a-game.md).

## Windows (Snapdragon X Elite / ARM, and x86)

Native Windows is not a MUN build host: a console game is an AArch64 Linux
program, and `mdk build` / `mdk sim --container` need a container runtime
that runs `linux/arm64`. On Windows that path is **WSL 2 + Docker
Desktop**. Playing the virtual console also needs **QEMU**. Official MUN
OS notes that a QEMU window on Windows has not been tried.

| Your PC | What happens |
| --- | --- |
| Windows on ARM (Snapdragon X Elite and similar) | WSL 2 is ARM64; `linux/arm64` containers run natively. Windows QEMU on ARM uses MSYS2 CLANGARM64 |
| Windows x86-64 | Docker emulates `linux/arm64` (slower). QEMU 8.2+ from the QEMU Windows installer |

1. In elevated PowerShell, from the repo folder:
   `powershell -ExecutionPolicy Bypass -File .\scripts\windows\Install-MdkGui.ps1`
   That installs Tk in WSL when it can, puts **mun-devkit-GUI** on your
   Desktop, and tries to open the window.
2. Or double-click **`mun-devkit-GUI.bat`** in the repo root (`MUN Devkit.bat`
   is the same launcher, kept for old shortcuts).
3. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and
   enable WSL integration when you want to build / pack / simulate.
4. Install QEMU, then in the window press **Get console image** before Play.

The Project folder and Play paths are remembered in
`~/.config/mun-devkit/gui-state.json` when you close the window.

If the black console flashes and closes: run the launcher from PowerShell so the
error stays on screen (`.\scripts\windows\Launch-MdkGui.bat`). A copy of the
log is also written to `%TEMP%\mun-devkit-launch.log`. Most often Tk is missing
(`sudo apt install -y python3-tk` in Ubuntu) or WSLg needs `wsl --update`.

## Download

The current package is
[v0.3.0](https://github.com/jeeve-javari/mun-devkit-GUI/releases/tag/v0.3.0):
[`mun-devkit-gui-v0.3.0.zip`](https://github.com/jeeve-javari/mun-devkit-GUI/releases/download/v0.3.0/mun-devkit-gui-v0.3.0.zip).
Unzip, run the Windows script or `./mdk-gui` on macOS / Linux, and complete
Setup once. A zip has no `.git`, so **Update & restart** needs a clone.
Building still needs Docker (and on Windows, WSL). Playing still needs QEMU
and `mun get`. Later `v*` tags attach the same kind of zip.

Turn on **Issues** in this fork's GitHub settings if you want bug reports
here. Official SDK bugs belong on Play-MUN/mun-devkit.

## macOS and Linux

Same journey as the CLI. On Apple Silicon and Linux ARM64, containers
are native. On Linux x86-64, Docker uses emulation for `linux/arm64`.
Play uses `qemu-system-aarch64` on `PATH` (`brew install qemu` or the
distro package).
