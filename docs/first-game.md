# Your first MUN game

**English** · [Español](first-game.es.md)

From an empty folder to a game that runs, saves and gets its save back, on
your own computer. One page, in order. Pick how you want to make the game
when you reach step 3: in C, with Godot 3, or with Godot 4.

Nothing here needs a console. The game runs in the devkit's **session
simulator**, which starts it the way a MUN console does: the same
arguments, the same folders, the same save service, the same stop. What the
simulator cannot tell you is said at the end.

## 1. What you need

- A computer with macOS or Linux, `git` and Python 3.9 or later.
- A container runtime that runs `linux/arm64` images, with the `docker`
  command (Docker Desktop, OrbStack, Colima, or Docker itself on Linux).
  The game is built for the console inside it, and on a computer that is not
  ARM64 Linux it runs there too.
- To pack the game (step 6): e2fsprogs 1.47 or later (macOS: `brew install
  e2fsprogs`).
- For a Godot game: `curl` (and `unzip` for Godot 4), and the Godot editor of
  that version to work on your game afterwards. The steps here do not open
  the editor.
- Only for the C project's own `make test` and `make host`: a C compiler on
  your computer, and for `make host` SDL2 and OpenAL too (macOS: `brew install
  sdl2`; OpenAL comes with macOS).

You install nothing of the devkit: `mdk` is a file in its folder, and every
command below says where it is.

## 2. Once: get the devkit ready

Use the branch or tag shown above this guide on GitHub. The example
below uses `dev`. For a pull request from this repository, replace
`dev` with its source branch. If you already have the right checkout,
open its folder and start at `./mdk new --help`.

```sh
git clone --branch dev https://github.com/Play-MUN/mun-devkit
cd mun-devkit
./mdk new --help
```

Check that `./mdk new --help` lists `--engine` with `c`, `godot3` and
`godot4` before building the environment. If the option is missing,
check which branch or tag you cloned.

```sh
./mdk doctor        # what this computer has and what it lacks
./mdk os fetch      # MUN OS's own tools, at the revision the devkit names
./mdk env build     # the build environment (needs the network; a few minutes)
```

Run `./mdk doctor` again: every line should say `ok`. A line that says
`MISSING` also says what to do about it.

## 3. Start your game

One of these, from the devkit's folder. `star-well` is the project's name;
use your own (lowercase letters, digits and `-`).

### In C

```sh
./mdk new star-well --title "Star Well"
```

A small program with SDL and OpenGL ES: `src/game.c` is the game,
`src/main.c` the session, the save and the loop.

### With Godot 3

```sh
engines/godot3/template/build.sh     # once: the engine, built for MUN
./mdk new star-well --title "Star Well" --engine godot3
```

`game/` is a Godot 3 project you open with the editor. The first command
builds the engine a console runs, from the version `engines/godot3/engine.pin`
names; it is the longest step on this page and is done once.

### With Godot 4 (beta)

```sh
engines/godot/template/build.sh      # once: the engine, built for MUN
./mdk new star-well --title "Star Well" --engine godot4
```

`game/` is a Godot 4 project that draws with Vulkan through a display
server. **This is a beta**: MUN OS does not have the runtime profile it needs
yet; the devkit follows its own early reading of one. You can build, check and simulate the game today;
no image of it can be made yet, and `mdk new` says so before anything else.

`mdk new` ends by printing the commands of the next step, written for where
your project is. The project's own `README.md` has them too.

## 4. Build it and check it

```sh
cd star-well
../mdk build        # for a console, inside the build environment
../mdk check        # the build against what a console gives a game
```

`check` ends with `check: passed`. A Godot 3 project also gets the warning
`W-HARDEN-BUILD`: the engine was compiled earlier, so this build's compile
commands were not seen. The Godot 4 engine brings the commands it was
compiled with, which `check` judges instead; a Godot 4 project gets
`W-PROFILE-BETA`.

## 5. Play, save, and get the save back

The sample you started from can be driven by a list of steps, so that a
session plays itself: `up` adds one to a counter, `save` asks the console to
save, `wait` waits for the answer, `quit` leaves.

In C:

```sh
../mdk sim --container --fresh --env MUN_HELLO_HEADLESS=1 --env "MUN_HELLO_SCRIPT=up up save wait quit"
../mdk sim --container --env MUN_HELLO_HEADLESS=1 --env "MUN_HELLO_SCRIPT=up save wait quit"
```

With Godot 3 or Godot 4:

```sh
../mdk sim --container --fresh --env "MUN_HELLO_SCRIPT=up up save wait quit"
../mdk sim --container --env "MUN_HELLO_SCRIPT=up save wait quit"
```

The first session starts with no save (`--fresh`). Among its
lines:

```text
restore: no_save (count 0, saves 0)
save confirmed
game exited (0)
saves: 1 written
```

The second finds what the first left:

```text
restore: ok (count 2, saves 1)
```

That is the whole contract of a save: the game asks, the console writes it
and confirms, and the next session reads it. The game's own lines start with
the sample's name (`hello-mun`); the code is yours now, that name included.

## 6. Pack the game

For a game in C or with Godot 3:

```sh
../mdk pack         # build/star-well.mun (or .img), and a record of what is in it
```

It is made and read back by MUN OS's own tool, as the file the MUN OS in
use reads: the game package `build/star-well.mun` where it reads them, and
the disk image `build/star-well.img` with v0.1.0-dev.5. For a Godot 4 project
`mdk pack` answers `E-PROFILE-BETA` and makes nothing: that is the beta's
limit, not a fault of your game.

## Every day after

The first session above was a clean start on purpose. From now on:

```sh
../mdk build
../mdk check
../mdk sim --container
```

Without `--fresh` the simulated save storage (`build/sim-card`) keeps your save from
one session to the next, as a console's does; `--fresh` empties it to start
again. Without `MUN_HELLO_SCRIPT` nobody plays for you: the game runs until
it leaves or you stop it (Ctrl-C). The simulator then stops it as a console
does, with SIGTERM, and still gives the session's record. In the build
environment the game has no window, so keep a list of steps while you work
there. On a computer with no sound
card, which is the case inside the build environment, the session gets a
silent sound device and says so in one line.

To see a C game in a window and hear it while you work, build it for your
own computer, from the project's folder:

```sh
make host && MUN_CONTENT_DIR=build-host/content MUN_HELLO_WINDOW=1280x720 build-host/star-well
```

That program runs outside a session: it can be played, not saved, and it
says "NOT IN A MUN SESSION". It goes into `build-host/`, apart from
`build/`, which holds only what the console gets: `../mdk build` and
`make host` never replace each other's program, in either order.

With Godot 3, once your game has pictures, sounds or fonts, its pack is
exported by the Godot editor, not by the devkit: export it (Project > Export
> Export PCK/Zip) to a file outside `build/`, for example `export/game.pck`,
and name it in `mun-project.toml` with `run = "make PCK=export/game.pck"`.
Every `../mdk build` then copies that file into the game's content, and
`check`, `sim` and `pack` use it; your exported file is never changed.
Export again whenever the game changes, then build.

## What you have seen, and what you have not

| | C | Godot 3 | Godot 4 (beta) |
| --- | --- | --- | --- |
| Builds for a console, passes `mdk check` | yes | yes | yes, with the beta warning |
| Runs, saves and restores in the simulator | yes | yes | yes |
| Game package (or disk image) | yes | yes | not yet |
| On a console | not shown by this page | not shown by this page | not shown by this page |

The simulator draws with software, and in these steps the C game runs with
no window at all. It shows that your game starts as a console starts it,
finds its content, saves, restores and stops in time. It does not show how
fast a console runs it, nor what its GPU and drivers do.

## Next

- `../mdk sim --help` has the rest of the simulator: a save the console
  refuses, one it never answers, a stop when the game says it is ready.
- Saves from C: the [README](../README.md#saves-from-c). Godot:
  [engines/godot3](../engines/godot3/README.md) and
  [engines/godot](../engines/godot/README.md).
- Try the package in MUN OS's virtual console, or on a console whose
  library is enabled: the [README](../README.md#from-nothing-to-a-saved-game).
- Every code `mdk` can answer with: [errors.md](errors.md).
