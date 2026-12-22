# Compatibility with MUN OS

**English** · [Español](compatibility.es.md)

Which MUN OS the devkit works with, what changes with each, and what each
of its steps does and does not establish. The state of each part of the
devkit is in the README's [status](../README.md#status).

## The MUN OS in use

`mdk` takes the card format, its validator, the save rules and the card
tool from a MUN OS checkout and reimplements none of them. So what a
command does follows the MUN OS it finds, and `mdk` says which one that is
at each run.

| MUN OS | How the devkit treats it |
| --- | --- |
| The revision in `mun-os.lock.json` (a development revision of v0.1.0-dev.6) | The reference: every pull request's checks run against it, strictly |
| A later revision of MUN OS's `dev` | Works when its tools read as the devkit expects; `mdk` says that it differs from the pin. To hold a computer to one such revision as strictly as to the pin, see [another revision of MUN OS](../README.md#another-revision-of-mun-os) |
| v0.1.0-dev.5 (released) | Still packed for, with what that release has: see below |

What a game gets from each:

| | v0.1.0-dev.5 | the pinned revision |
| --- | --- | --- |
| What `mdk pack` writes | the disk image `NAME.img` | the game package `NAME.mun` |
| The game's edition in the record | none: that release names none | yes |
| A size left out of the project | MUN OS's default, 64 MiB | fitted to the content, with room for the saves |
| A game's own menu (`[menu.ID]`) | refused (`E-MENU`): that release has none | yes |
| Directory saves (`[saves]`) | yes | yes |
| The content's depth, entries and paths checked by `mdk check` | not stated by that MUN OS, so not checked | checked (`E-CONTENT-BOUNDS`) |
| Quotation marks in a file's name | packed | packed, and read back name by name |
| The front display (`[front_display]`, experimental) | refused (`E-FRONT-DISPLAY`): that release has none | declared, checked, packed and simulated ([more](front-display.md)); the simulated panel needs Linux (`--container`) |

A package made with one MUN OS is for consoles that run it or a later
one. A project is not tied to one: the same `mun-project.toml` packs with
each, and the record beside the package says which made it.

## What each step establishes

| Step | Establishes | Does not |
| --- | --- | --- |
| `mdk check` | The entry is a program a console can start, links only what its profile promises, and the project's description passes MUN OS's own rules | Anything about how the game runs |
| `mdk pack` | MUN OS's tool made the package, read it back whole, and a console would accept it; the record describes those very bytes | That the package was started on a console |
| `mdk sim` | The game follows the session's contracts: its arguments and folders, saving and restoring, the menu option it was started with, how it ends | The console's sandbox, its memory and task bounds, its devices, its storage, the first picture on a screen ([the bounds](limits.md)) |
| `mdk sim --container` | The same, with the libraries of the SDK environment and, for a beta profile, a display server and a software renderer | The console's GPU, its driver or its speed |
| A console | Everything else | |

Nothing the devkit makes has yet been started on a console's hardware.
What has only been seen on computers is marked as such in the README.

## The front display: what has been tried, and where

The front display is experimental in MUN OS and here. What the devkit's
own checks establish about it, and what only a console can:

| | Tried | Where |
| --- | --- | --- |
| The declaration (`[front_display]`) is judged by MUN OS's rule, packed, and read back from the package | yes | any computer, with MUN OS's own tools |
| The simulated panel takes and drops each message as MUN OS's display service does, and answers alike | yes | the SDK environment (Linux), against the service's own code |
| The C client hands the service and the simulated panel the pictures it was given, with no panel, a busy one, one that goes, one asleep, and a wrong or late answer | yes | the SDK environment, built with the address and undefined-behaviour sanitizers |
| `samples/panel-ramp`, `samples/panel-sonar`, `samples/panel-lock` and `samples/panel-terminal` in sessions with the panel present, absent, busy and asleep; the ramp with it lost, and the lock and the terminal with it lost mid-play | yes | `mdk sim --container` |
| The Godot 4 adapter: the client in the MUN build of the engine, its pictures as the panel takes them, its refusals, a cleared and a closed panel, a busy one, and a game without one | yes | `mdk sim --container`, the MUN build of Godot 4 with its headless display |
| The rules of the sonar, the lock and the terminal (`make test`) | yes | any computer |
| The drawing of the sonar, the lock and the terminal on the main screen | by hand only, with a software renderer and a virtual display | not part of the checks |
| A picture on a console's panel; its brightness, dimming, pixel shift and sleep; the rate it really shows | no | needs a console |
| The display service as the console runs it: its own user, its check of who connects, its restart in the middle of a session | no | needs a console |
| A pad's buttons and stick, and a loss of focus, reaching the scenes; their main screen on a television | no | needs a console |

So a game that passes all of the above speaks the panel's protocol as
MUN OS's code reads it and plays the same without the panel. Whether its
pictures look right on the panel itself is for a console to show.

## Engines

| Engine | State | Package |
| --- | --- | --- |
| C with SDL2, OpenGL and OpenAL | available | yes |
| Godot 3, the build `engines/godot3/engine.pin` names | available in the simulator; not yet validated on a console (below) | yes |
| Godot 4.7.2 | beta | no |
| A display server and Vulkan 1.3 (`linux-arm64-wayland-v0`) | beta | no |

Godot 4 and Vulkan stay in beta, and no package is made for them, until
MUN OS has an accepted runtime profile that gives a game a display server:
the beta profile is the devkit's own early reading of one. A picture drawn
by a software Vulkan device in the simulator says nothing about a console.

Godot 3 is still to be validated on a console. The engine opens
`libGLESv2.so.2` when it starts drawing, and SDL opens `libudev.so.1` to
find input devices; neither is in the program's own list of libraries.
The MUN OS revision the devkit is pinned to promises both to a game of
the GL profile (`libgles2` and `libudev1`), and the devkit takes a
profile's packages from the list of the MUN OS it checks against. Against
an earlier revision, such as MUN OS's `dev` at `9666e3292f91`, whose list
and system image have neither, `mdk sim --libraries` names them as not
promised, and a Godot 3 package is not expected to draw there. A Godot 3
package that passes `mdk check`, packs and plays in the simulator is still
not known to draw on a console: that is for a console with the pinned
revision to show.
