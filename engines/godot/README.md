# Godot

For Godot 4.7, in **beta**: a Godot 4 game needs a display server, which
only a runtime profile MUN OS does not have yet would give, so what is here
may change and no game package is made yet (see below). Checked with
exactly one build: 4.7.2-stable, the official Linux ARM64 editor, which
`fetch.sh` downloads and verifies by its SHA-512.
No other version has been tried; a report of one that works, or does not,
is welcome.

Games on **Godot 3.5** (including FRT / handheld-style exports) use the
parallel track in [`engines/godot3`](../godot3/README.md). That path is
intentional: 4.7 is not required for every game.

| Part | State |
| --- | --- |
| `addons/mun/mun.gd`: session facts (the option of the game's menu included), restored save, acknowledged saves, in GDScript | Tested with the pinned engine build against the session simulator |
| `Mun.front_display()`: the console's front display, experimental as it is in MUN OS | The devkit's C client compiled into the MUN build of the engine. Tested in the simulator's panel: its pictures, refusals, a cleared, closed or busy panel, and a game without one. On another engine build it answers "unavailable" |
| `samples/hello-mun-godot`: the sample (count, sound, save, exit) | Builds with `mdk build`: the engine as entry, the exported pack as content. In the simulator it draws through the session's display server with the engine's Vulkan renderer on a software device, and the server's own screenshot shows it; never on a real display |
| `template/`: the MUN build of the engine | Built from the release's source archive in the SDK environment. In the simulator it starts the game's pack from the card's content with no arguments, saves, ends cleanly on SIGTERM, and ends one that hangs with status 70 within 2.5 s; `mdk check` finds it hardened |
| A game package for a console | **Not yet**: a Godot 4 game needs a display server, and the profile that would give one is a beta, the devkit's own reading of a profile MUN OS does not have yet. See below |

## The adapter

Copy or link `addons/mun` into the project and add the autoload. The
add-on is under MIT No Attribution: it becomes part of your project with
nothing to include.

```ini
[autoload]
Mun="*res://addons/mun/mun.gd"
```

```gdscript
func _ready() -> void:
    var loaded := Mun.save_load()
    if loaded["status"] == Mun.Status.OK and loaded["schema"] == SAVE_SCHEMA:
        apply(loaded["data"])

func save_progress() -> void:
    var result: Dictionary = await Mun.save_write(state(), SAVE_SCHEMA)
    if result["status"] == Mun.Status.OK:
        hud.show_saved()                      # only now: the card holds it
    elif result["status"] != Mun.Status.UNAVAILABLE:
        hud.show_not_saved(result.get("code", ""))
```

No native code is involved: Godot 4.7's `StreamPeerUDS` (part of the engine
core, so a reduced export template keeps it) speaks the console's save
socket, and `save_write` waits across frames instead of blocking one. In
the editor and in desktop builds every call reports `UNAVAILABLE`.

Numbers come back from a save as floating point, as JSON has one number
type in the engine: convert with `int()` what was saved as an integer.

A game that offers options of its own menu (the main README's
[*The card*](../../README.md#the-card)) reads the one it was started from
in `Mun.menu_entry`: the option's ID, or empty for Play.

`Mun.language` is the console's language, as the console told it: a code
of two lowercase letters (`"en"`, `"es"`), or empty when none was told.
That is outside a session, on a MUN OS that tells games no language (the
revision the devkit is pinned to is one), or when what was told is not
such a code. It is read once, as the game starts. A console tells only
languages it has; which of them the game has, and what it shows for one it
lacks, is the game's to decide. `mdk sim --language CODE` tells it in the
simulator, as the MUN OS in use would.

## The MUN build of the engine

```sh
./mdk env build                    # the SDK environment, once
engines/godot/template/build.sh    # the Vulkan renderers; `build.sh gl` for OpenGL without Vulkan
```

It leaves `mun-godot4` (or `mun-godot4-gl`) in `.local/godot/<version>/mun/`,
with the engine's licence texts and a record of what was built. It is the
release's own source archive, built for size without what a console game
cannot use, with five things added:

- **The game's pack taken from the card's content.** A console starts the
  entry with no arguments. Started that way in a session, this build is
  given `--main-pack $MUN_CONTENT_DIR/game.pck`, the engine's own option.
  (`template/modules/mun`; the same as in the Godot 3 build.)
- **A console's stop as the engine's own quit, and a bound on every
  end.** The stock engine installs no handler for SIGTERM and dies by it.
  With the module the scene tree is asked to quit with status 0, nodes get
  their notifications, and the process exits by itself: 0.04 s in the
  simulator. An end that hangs is ended with status 70 before the console's
  kill ([*How a game ends*](#how-a-game-ends)).
- **A fix for an exit that never ends under Wayland**
  (`template/patches/`): the engine's thread that waits on the display
  could be left waiting for ever when the game closed. It follows the change
  proposed to the engine (godotengine/godot#123946) and goes when a release
  carries it. In the simulator, under its display server, the sample was
  stopped four times and quit four times in a row, each ending with status 0.
- **The shaders it compiles kept between sessions.** Stock Godot keeps
  them in `user://shader_cache`, which on a console is in the session's
  home and goes when the session ends. When the console names a cache for
  the game in `XDG_CACHE_HOME`, this build keeps them in its `godot`
  folder, so a start after the first loads them instead of compiling them
  again (`template/modules/mun/mun_cache.cpp`). Without `XDG_CACHE_HOME`
  the engine keeps `user://`; one it cannot use is said on standard error,
  in a line beginning `mun:`, and the engine keeps `user://` too.
- **The front display's client** (`client/c/mun_display.c`, and `mun.c`
  for the names of its statuses, compiled into the module as they are):
  the engine class `MunFrontDisplay`, which the adapter gives scripts
  ([*The front display*](#the-front-display)).

and the devkit's hardening options. The program links against `libm.so.6`
and `libc.so.6` only; everything else the engine opens by name once it
runs.

Beside it the build leaves `compile-commands-<name>.json`: the command
every object of the engine was compiled with, taken from the engine
build's own list of them (SCons' compilation database) and naming the
engine by its SHA-256. Stack-clash protection leaves no mark in a program,
so `mdk check` reads it from these commands. The sample copies them with
the engine to `build/compile-commands.json`, beside its entry. `mdk check`
reads them there, beside the entry, also when a game keeps its engine in a
folder of `build/` of its own (`build/mun/`, say), and judges them as it
judges those `mdk build` sees a C game's build print: every command
must carry the devkit's options, and they count only for the program they
name. A Godot 4 game's check therefore no longer warns `W-HARDEN-BUILD`;
it still does when the commands are missing or name another engine.

### An engine of the game's own

A game that needs more of the engine than the standard build gives (an
engine module of its own in C++, a fix to the engine, a feature in or out)
has its own engine built by the same recipe, into a folder of its own:

```sh
engines/godot/template/build.sh --out ../my-game/.local/engine --name my-game \
    --modules ../my-game/engine/modules --patches ../my-game/engine/patches \
    --option module_mp3_enabled=no --option fontconfig=no
```

- `--out DIR` is where the engine, the licence texts, the record
  (`build-NAME.txt`) and the build's log go. It is required: a game's engine
  never goes to the standard build's folder, and its build tree is a
  container volume of its own, which the script names. Two games do not
  share objects or results.
- `--modules DIR` holds the game's engine modules, each in a folder
  directly inside `DIR`, as the engine's `custom_modules` option reads them.
  The folder is copied with links followed, so a module can link in sources
  kept elsewhere in the game. The devkit's module, `mun`, is in every MUN
  build and cannot be replaced.
- `--patches DIR` holds the game's fixes to the engine (`*.patch`), applied
  after the devkit's in the order of their names. One that does not apply
  stops the build.
- `--option KEY=yes` or `KEY=no`, as many times as needed, takes an engine
  feature in or out: `module_NAME_enabled` and the engine's own switches
  that `template/inputs.py` lists. What makes the build a MUN build is not
  a game's to change: the platform and target, the renderer, the
  optimisation, the compilers and the hardening options are the same for
  every engine this recipe builds, the game's modules included.
- `--name NAME` names the executable (`mun-godot4` otherwise).

The record lists everything the build read, the game's files with their
SHA-256, the order the engine starts its modules in, the SHA-256 of the
engine and of its compile commands, and one `inputs:` value over
everything read. A game takes its
engine only through the check, which needs no container and so can run in
its `[build]` step:

```sh
sh "$MUN_DEVKIT/engines/godot/template/build.sh" --out .local/engine --name my-game \
    --modules engine/modules --patches engine/patches \
    --option module_mp3_enabled=no --option fontconfig=no \
    --verify --copy-to build/my-game
```

With the same options the engine was built with, `--verify` refuses (exit
status 1) an engine that is not there, one whose record is missing or
names other sources (a stale build: build it again), and one whose bytes,
or those of its compile commands, are not those its record names
(replaced, cut short or changed since it was built). `--copy-to FILE` then
copies it through a file beside `FILE` and checks the copy's bytes again
before it takes `FILE`'s place, so `FILE` is either the checked engine or
what it was before. Its compile commands go the same way, first, to
`compile-commands.json` beside `FILE`: with `FILE` the project's entry,
in `build/` or in a folder of it, that is where `mdk check` reads them. An engine built before the recipe wrote its
commands has none, and `--verify` asks for it to be built again. The check is
against mistakes, not against someone who rewrites an engine and its
record together. `--stamp` prints the `inputs:` value of the sources as
they are, without checking any engine.

The game's `mun-project.toml` then names that copy as its entry, as the
sample names `build/mun-godot4`.

Without `--out` the script builds the standard engine exactly as before.

## How a game ends

A console stops a game with SIGTERM and kills it three seconds later. In
the MUN build the engine module is the one handler of that signal, and it
bounds how long any end may take:

- **A stop.** The adapter emits `Mun.stop_requested` on the main thread,
  then the scene tree quits with status 0 in the same frame. Nodes get
  their notifications as on any quit.
- **Work that should finish first**, such as a save the console has not
  answered yet: call `Mun.stop_hold()` before it starts (or while
  `stop_requested` is emitted) and `Mun.stop_release()` when it is done.
  The quit waits for the last release, `Mun.STOP_HOLD_MS` (1 s) at most,
  and then comes all the same, with status 0. A save left unanswered is
  settled at the next start: the console keeps the last one it confirmed.
- **The game's own quit.** `Mun.quit(status)` is the scene tree's quit,
  bounded as a stop is. `get_tree().quit()` still works and is not bounded.
- **The bound.** `Mun.STOP_DEADLINE_MS` (2.5 s) after a stop or
  `Mun.quit()`, a process still there is ended with
  `Mun.FORCED_EXIT_STATUS` (70). An end the game reached by itself keeps
  its own status, so a forced end is never taken for a clean one; a game
  does not use 70 for anything else. In the simulator a 3D Godot 4 game
  took up to 1.1 s from SIGTERM to its end after a long session, most of
  it the window and the Vulkan device going: the bound leaves more than
  twice that, and the forced end half a second before the console's kill.
- **A stop while the game loads.** `stop_requested` and the quit come in
  a frame, and a frame comes only when the main thread is free. While the
  main thread is held for longer than the bound (a long `load()` of the
  first scene, or anything else done before the next frame), a stop cannot
  be answered: it ends the game with 70 when the bound runs out. This is
  a forced end, not a crash. A save the console has confirmed stays, and
  one still unanswered is settled at the next start; a hold does not
  help, since its release needs the main thread too. In the simulator, a
  3D game stopped 15 s into a cold start that held its main thread for
  about 48 s ended with 70 2.6 s after SIGTERM, not killed, and its next
  start restored its save. Loading in the background
  (`ResourceLoader.load_threaded_request()`, with the frames going on)
  keeps a stop during loading a quit like any other.
- **When the bound cannot be kept.** The module needs a pipe, two threads
  of its own and the signal's handler. If one cannot be set up it says so
  on standard error at start (a line beginning `mun:`), and
  `Mun.stop_is_handled()` or `Mun.stop_is_bounded()` is false: without the
  handler a stop ends the game by the signal, as in stock Godot; without
  the thread that enforces the bound, a stop is still the quit, and an end
  that hangs lasts until the console's kill.

Outside the MUN build (the editor, a desktop export) no stop is told,
`stop_is_handled()` and `stop_is_bounded()` are false, the holds do
nothing and `Mun.quit()` is the scene tree's. A game module in C++ reaches
the same through the engine singleton `MunSession`
(`template/modules/mun/mun_session.h`).

What is established, and where: the stop, the holds, the game's own quit
and the forced ends with the engine itself in the simulator
(`tests/test_godot.py`); a failed pipe, thread or handler with the
module's code compiled into a test program (`tests/test_godot_stop.py`).
Not yet on a console.

### Telling the ends apart

Three things are kept apart, and neither the simulator nor the console
rewrites one into another:

| | In `mdk sim`'s record | On a console |
| --- | --- | --- |
| Whether the end was asked for | `stop.requested`, and why in `stop.reason`: `stop` (`--stop-after` or `--stop-when`, standing for the player closing the game or another stop of the console's), `timeout`, `display_lost`, `interrupted` (`mdk` itself was stopped, as with Ctrl-C) | The session's result names the console's reason. The player holding the system button gives `cancelled` while the game is still being prepared or started, and `closed_by_player` once it runs; the console's own stops have their own reasons, such as `card_removed` or `no_image` |
| What the process did | `result`, with `exit_code` or `signal`, as they were: 0 for a clean end, 70 for an end the bound forced, a signal for a crash or the kill | The game's status is the session's result only when the game ended by itself |
| Whether the game failed by itself | A status other than 0, or a signal, with `stop.requested` false. The summary says so ("by itself: no stop was asked") | `failed` (a status other than 0) or `crashed` (a signal) |

So a stop during loading that ends with 70 is, in the simulator, a stop
asked for (`stop.requested` true, not `killed`) answered with the status
of a forced end. The summary says "that status came after the stop it
was asked for, not by itself". `mdk sim` still ends with 3, because the
stop did not get a clean end ([errors.md](../../docs/errors.md#how-mdk-sim-ends)).
On a console, the player who closes a game sees that close. MUN OS's
launcher records the reason when the button is held, before the game
ends, so a status the game then ends with does not replace it (MUN OS's
`docs/runtime.md`, *Session results*). This was read in the launcher at
the MUN OS revision the devkit is checked against, and not yet seen on a
console.

## The front display

A game that declares the console's front display (`[front_display]` in
`mun-project.toml`; [docs/front-display.md](../../docs/front-display.md))
draws on it through `Mun.front_display()`. It is experimental, as the
panel is in MUN OS.

```gdscript
var panel: RefCounted

func _ready() -> void:
	panel = Mun.front_display()
	panel.open()                          # waits about 100 ms at most, once

func _process(_delta: float) -> void:
	if time_for_a_picture():              # at most panel.rate() a second (30)
		panel.show(score_picture(), 2000) # "busy": dropped; send the next when it is due

func _exit_tree() -> void:
	panel.clear()
	panel.close()
```

- Each call answers a word: `"ok"`, `"busy"`, `"unavailable"`,
  `"argument"`, `"protocol"` or `"no_memory"`. None needs handling: with no
  panel (none declared, a console without one, a panel that went) every
  call is `"unavailable"` and does nothing.
- `show(picture, expiry_ms)` takes 16,384 bytes, one a pixel from the top
  row, 0 dark to 255 full (a pixel's level is its value divided by 16);
  `show_levels(frame, expiry_ms)` the panel's own layout, 8,192 bytes, two
  pixels a byte. A picture of another size or an expiry outside 0 to
  600,000 ms is `"argument"`, and nothing is sent.
- One object a session: `open()` connects once, and a second `open()` is
  `"argument"`. A picture still up after `close()` stays until its expiry
  or the end of the session: `clear()` first takes it down at once.
- In the MUN build the object is the engine class `MunFrontDisplay`, the
  devkit's C client (`client/c/mun_display.h` documents it); a game module
  in C++ uses that class or the client itself. The client (`mun.c` and
  `mun_display.c`) is already in the engine: a game module includes its
  headers (`modules/mun/client/`) and compiles no copy of its own, which
  would define its functions twice. On another engine build the object is
  the adapter's own stand-in, which runs the same checks of its arguments
  and answers `"unavailable"` to the rest.

What is established: every call, the pictures as the simulated panel
takes them, a busy panel and a game without one, with the MUN build in
`mdk sim --container` (`tests/test_godot_front_display.py`). Not yet on a
console.

## A game

To start one of your own, `./mdk new NAME --engine godot4` copies the sample
below under your name, with the adapter as the project's own copy;
[Your first MUN game](../../docs/first-game.md) walks through it.

[`samples/hello-mun-godot`](../../samples/hello-mun-godot) is the model:
the Godot project in `game/` with one export preset, and beside it a
`mun-project.toml` whose entry is the engine and whose content is the pack.
`mdk build` exports the pack with the pinned editor
(`template/export-pack.sh`) and checks the result.

`export-pack.sh PROJECT_DIR OUT.pck` never writes into the project:
an `OUT.pck` inside it, or the same file or folder as one of it under
another name (through `..`, a link, or a folder the project links to),
is refused before anything is made, written or removed. The pack is
written beside `OUT.pck` under another name and takes its name only once
it is whole and checked. An export that fails leaves an earlier `OUT.pck`
as it was and ends with a status other than 0, so a build that runs it
must stop on that status, as `make` does.

```sh
cd samples/hello-mun-godot
../../mdk build
../../mdk sim --container --env "MUN_HELLO_SCRIPT=up up save wait quit"
../../mdk sim --container --stop-when ready --screenshot build/screen.png \
    --env "MUN_HELLO_SCRIPT=up up idle:20 ready idle:100000"
```

The simulator gives the session a display server of its own, as a console
would, and the second line leaves the server's picture of the screen in
`build/screen.png`.

It also gives the game a cache of its own, `build/sim-cache/<card id>`,
kept from one run to the next: the second run loads the shaders the first
compiled. `--fresh` gives up the save and keeps the cache; remove the
folder to start without one. If that folder cannot be used (a file in its
place or in the place of a folder above it, or a folder you cannot write
to), the session says so, leaves what is there as it was and gives the game
a cache of its own that goes with the session.

### Caches are not saves

A cache holds what the game can make again: the engine's compiled shaders,
the graphics driver's own. The console may empty it before any launch, and
nothing in it is backed up or kept with the game. A game must start, more
slowly, with it empty. What the player must find again goes through the
console's save service (the adapter's `save_write()`), never into the
cache or `user://`: on a console `user://` is in the session's home and
goes when the session ends.

The editor keeps its own state in `game/.godot/` (its caches, and after an
export the export's credentials). It belongs to one computer: the sample
and a project made by `mdk new` leave it out of Git, and `mdk new` does not
copy it. The identifiers it writes beside scripts (`*.uid`) are files of the
game.

### Two exports, the same bytes

`mdk build` exports from a copy of `game/` without the editor's state, so
each export imports the project afresh. With the pinned editor, two exports
of the same files give the same pack, byte for byte, when:

- **Every scene was saved by the pinned editor.** Godot 4.7 gives each node
  of a scene an identifier (`unique_id=` on the node's line in the `.tscn`)
  and keeps it there. A node without one (a scene written by hand, or saved
  before the editor kept these identifiers) gets a new, random one at each
  export, and that scene in the pack differs by those bytes. Open and save
  such a scene once in the pinned editor, and keep what it writes.
- **The `*.uid` and `*.import` files are kept with the game, in Git.** They
  hold the identifiers that scenes and code refer to (`uid://…`). When one
  is missing, the 4.7.2 editor makes it again from the project's name, the
  file's path and its content: the same identifier while the file is
  unchanged, and after an edit one that the scenes saved before no longer
  name.

Two exports of the sample from fresh copies give the same pack; the
devkit's tests check it.

A scene the editor imports from a 3D file (glTF, GLB, FBX or Collada, or
an OBJ file imported as a scene) is the one case the project cannot settle:
Godot 4.7.2 gives its nodes new, random identifiers at every import. For a
project with such files, `export-pack.sh` takes one step more:

1. It imports its copy of the project, as the export would.
2. It opens the copy once in an editor session of its own, with
   `template/stable-ids/stable_ids.gd`, an editor plugin enabled after the
   project's own. The plugin writes each imported scene again, with node
   identifiers derived from the source file's path and the node's path:
   the first four bytes of the SHA-256 of `SOURCE\nNODE\nATTEMPT`, read
   little-endian, with the top bit cleared. Every other byte of the scene
   stays as the importer wrote it, the `uid://` of its textures included,
   which only an editor session knows.
3. It puts the copy back as the import left it but for those scenes and the
   records of their imports, and exports. The export must not import those
   files again: if it did, `export-pack.sh` fails.

`mdk build` then says how many imported scenes it gave stable identifiers.
The game's folder is never written and the editor is the pinned one,
unchanged. A project without 3D files is exported as before, without the
step. A file the editor cannot import stops neither the step nor the
export, as it does not stop the editor's own export: the step names it, and
it is exported as the editor leaves it.

The identifiers in the pack are not the ones the developer's own editor
drew when it imported the files. A scene that inherits from an imported
scene, or changes a node inside one, keeps those in its `.tscn`. Godot
finds such nodes by their names first, and the export gives the scene the
identifiers of the imported scene, so the game builds the same tree, and
that scene in the pack is the same from one export to the next as well.
The devkit's tests check it with a project that has a glTF file with a
texture file of its own and an animation, a GLB file with its texture
inside, a scene that inherits from one, a scene that changes a node inside
one and an editor plugin of its own: two exports give the same pack, which
differs from the pinned editor's own export in those identifiers alone,
and the game builds the same tree from both. The list of the files'
`uid://` identifiers in the pack (`.godot/uid_cache.bin`) may come in
another order: the editor writes it in the order it met the files, and
the export finds them imported already, as an export after an import does.

## Not settled

- **The profile.** A Godot 4 game draws through a display server, which
  `linux-arm64-gl-v0` does not have. The sample names
  `linux-arm64-wayland-v0`, a **beta**: the devkit's own early reading of a
  profile with a compositor and Vulkan 1.3, which MUN OS does not have yet;
  its name and what it promises may change. `mdk check` says so
  (`W-PROFILE-BETA`) and `mdk pack` makes no game package for it yet.
- **What the engine opens when it runs.** With a real display it loads the
  Wayland client libraries, `libxkbcommon.so.0`, `libvulkan.so.1` or
  `libEGL.so.1` with `libGLESv2.so.2`, and a sound library.
  `mdk sim --container --libraries` lists what a run did load and what of
  it the profile does not promise. With the headless display used in the
  simulator the list is short and says little about a console.
- **The cache.** The beta profile gives a game a cache kept between its
  sessions, one per game and edition on a console, bounded in size and
  dropped when the system changes; the simulator keeps one per game and
  bounds nothing. The engine's pipeline cache (`user://vulkan`) is not
  moved into it yet: whether it gains anything beside the graphics driver's
  own cache, which Mesa keeps in `XDG_CACHE_HOME` by itself, is to be
  measured on a console first.
- **A real display, a GPU, sound and a controller**: not tried here. The
  simulator's display server has no screen and its Vulkan device is
  software.

## Fetching the engine

`engines/godot/fetch.sh` downloads the pinned release into `.local/godot/`
and verifies it by SHA-512; `fetch.sh source` also fetches the source, for
building export templates.
