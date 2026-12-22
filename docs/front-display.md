# The front display

**English** · [Español](front-display.es.md)

A MUN console can have a small panel on its front, beside the screen: 256
by 64 pixels, each one of sixteen levels of grey. A game may put pictures
on it while it is played: a score, a countdown, a map, a hint the main
screen does not give.

It is **experimental** in MUN OS, and so it is here: what follows can
change with it. MUN OS's
[page](https://github.com/Play-MUN/mun-os/blob/dev/docs/front-display.md)
is the reference for the panel and for the protocol a game speaks.

This page covers what the devkit does today: a project can say that its
game uses the panel, and `mdk check` and `mdk pack` carry that into the
game package, a C client and the Godot 4 adapter draw on the panel, and
`mdk sim` gives the game a simulated one. More examples and the Godot 3
adapter come next.

## The panel is an extra

Everything about it is optional, for the game and for the console:

- A console may have no panel. The player may turn it off. It sleeps, and
  it dims a picture that does not change.
- No game sets its brightness or wakes it up. The console decides both.
- A picture a game sends may never be seen, and the game is not told.
- A game must play the same without the panel, when it is busy and when
  it goes away in the middle of a session.

So use it for what adds to the game, never for something the player needs.

## Say that the game uses it

In `mun-project.toml`:

```toml
[front_display]
api = "mun-display/1"
```

That is the whole table. A console gives the panel only to a game whose
package declares it; a game that does not is started without it.

`mdk check` then says so:

```
panel    front display mun-display/1 (experimental): 256 x 64, 16 levels; a console may have none
```

and `mdk pack` writes the declaration into the package, reads the package
back and makes sure a console reads the same API from it. The record
beside the package carries it as `card.front_display`.

Three things to know:

- **The declaration is part of the game's edition.** It is in the
  package's manifest, and the edition names the manifest with the rest of
  the game. The same game with and without the table are two editions.
  Decide before you distribute, not between two copies of one release.
- **A project without the table is packed exactly as before.** Nothing
  about the panel is asked of a game that does not use it.
- **It needs a MUN OS that has the panel** (v0.1.0-dev.6 on). With
  v0.1.0-dev.5 a project that declares the table is refused, and no
  package is made without what the project declares.

## Draw on it

The client is two files beside `mun.h`: `client/c/mun_display.h` and
`mun_display.c`. Compile `mun_display.c` into the game. It is the devkit's
own, written from MUN OS's page, and experimental like the panel.

```c
#include "mun_display.h"

mun_display *panel = NULL;
mun_display_open(&panel);                  /* once; with no panel, every call below does nothing */

uint8_t picture[MUN_DISPLAY_PICTURE_BYTES];    /* 256 x 64, one byte a pixel: 0 dark, 255 full */
draw_score(picture, score);
mun_display_show(panel, picture, 2000);    /* up for 2 s at most, unless a newer one comes */

mun_display_clear(panel);                  /* take it down */
mun_display_close(panel);
```

That is the whole of it. The rules that make it safe to call from the
loop that draws:

- **A game never asks whether there is a panel.** Without one (a console
  that has none, an editor, a panel that went away) every call returns
  `MUN_UNAVAILABLE` and does nothing. The statuses are for a game that
  wants to say something in its log; none needs handling.
- **Nothing waits.** `mun_display_open` gives the panel about a tenth of
  a second to answer, once. Every other call hands its picture over or
  drops it, at once. `MUN_BUSY` means dropped: send the next one when it
  is due.
- **Send again, and give an expiry.** `MUN_OK` means handed over, never
  seen. A picture is not put back after the panel sleeps, so a game that
  wants it up sends it again (once a second is plenty for one that does
  not change). The expiry takes the picture down if the game hangs; 0
  means "until replaced", and leaves it there.
- **Sending faster than the panel shows gains nothing.** It shows
  `mun_display_rate(panel)` pictures a second (30), and a newer picture
  replaces one not yet shown.
- **A panel that goes is gone until the next session.** The client does
  not connect again, and the game goes on.
- **One panel a session.** A second `mun_display_open` while one is open
  gets no panel; the first is unharmed.
- A pixel's level is its value divided by 16. `mun_display_show_levels`
  takes a picture already packed as the panel has it, two pixels a byte.

`client/c/mun_display.h` documents every call and status.

### In Godot 4

The MUN build of Godot 4 has the same client compiled in, and the
adapter (`engines/godot/addons/mun`) gives it to scripts:

```gdscript
var panel := Mun.front_display()            # Mun is the adapter's autoload
panel.open()                                # once; with no panel, every call below does nothing

var picture := PackedByteArray()
picture.resize(256 * 64)                    # one byte a pixel: 0 dark, 255 full
draw_score(picture, score)
panel.show(picture, 2000)                   # "ok", "busy" or "unavailable"

panel.clear()                               # take it down
panel.close()
```

The calls are the client's, with the same rules, and each answers a word:
`"ok"`, `"busy"`, `"unavailable"`, `"argument"` (a picture of the wrong
size or an expiry out of range: nothing was sent), `"protocol"` or
`"no_memory"`. `show_levels` takes the panel's own layout, 8,192 bytes.
On another engine build (the editor, a desktop export) the object runs
the same checks of its arguments and answers `"unavailable"` to the rest,
so the game needs no test of its own. The engine's guide has
[more](../engines/godot/README.md#the-front-display).

### The first picture: `samples/panel-ramp`

The panel's sixteen levels in sixteen bands, and under them a count of
the seconds it has run, in digits of its own: the picture to judge a
panel by, in a hundred lines. It draws nothing on the main screen.

```sh
./mdk build --project samples/panel-ramp
./mdk sim   --project samples/panel-ramp --container --front-display build/panel \
            --env MUN_PANEL_RAMP_SECONDS=5
```

It leaves by itself after the five seconds asked for (without the
variable it runs until it is stopped), and the run names the folder of
its pictures: `/work` there is the project's folder, so the first run's
are in `samples/panel-ramp/build/panel/run-0001/`. Then run it with `--front-display-state absent`, `busy`, `lost` and `asleep`:
it runs the same in each, which is the one thing a game owes the panel.

### A scene: `samples/panel-sonar`

A beam sweeps the water ahead, A sends a ping, and what either reaches
shows for a moment with the distance to the nearest thing in sight. It is
the shape of a game that uses the panel well:

- **The game is in `sonar.c`, which knows nothing of screens.** It moves
  in steps of a sixtieth of a second, and what a ping reaches is decided
  there. `make -C samples/panel-sonar test` tries its rules on any
  computer: a ping reaches a still contact 34 pixels away in its 26th
  step, 170 m, whatever is drawn or dropped.
- **The same picture goes to the panel and, enlarged, to the main
  screen.** With no panel, or with it off, busy or gone, nothing of the
  game is missing.
- **The panel is sent a picture thirty times a second**, each with an
  expiry of a second. Whether one arrives changes nothing in the game.

```sh
./mdk build --project samples/panel-sonar
./mdk sim   --project samples/panel-sonar --container --front-display build/panel \
            --env MUN_SONAR_HEADLESS=1 --env MUN_SONAR_STEPS=300 --env MUN_SONAR_PRESSES=1,60
```

That runs it as the tests do, with no window: three hundred steps, A
pressed at the first and the sixtieth. Its drawing on the main screen
needs a console or a desktop with OpenGL, and has not been tried on a
console yet. [What has been tried, and where](compatibility.md#the-front-display-what-has-been-tried-and-where)
lists the rest.

### Scenes a player answers: `samples/panel-lock` and `samples/panel-terminal`

A lock to pick and a locked terminal, both played on the panel with the
pad. They keep the sonar's shape (the rules in a file that knows nothing
of screens, steps of a sixtieth of a second, the same picture on the panel
and, enlarged, on the main screen) and add what a scene that waits for
the player needs:

- **The lock is in `lock.c`.** Left and right aim a pick round the lock's
  face, and A held down turns the lock: all the way only with the pick
  within 0.1 radians of its spot, part of the way nearer than 0.8, not at
  all further off. On its spot a quarter turn takes 40 steps. It opens
  once, and the next lock turns only for a press made for it: one still
  held from the last does not count.
- **A game that loses the player lets go.** When its window loses focus
  or the pad goes, the lock is let go as if A were released: it never
  opens for a press nobody is making.
- **Two ways to play it.** X makes A start and stop the turn on a press
  instead of a hold, and Y aims slower: 0.02 radians a press instead of
  0.05.
- **A panel that goes is said once, and play goes on.** The main screen
  has everything the panel had, so a lock half turned or a round half
  played is finished there. In a check, the input letter `p` waits until
  the simulator has taken the panel away (`--front-display-state lost`
  takes it once the game says it is ready); the tests take it in the
  middle of a turn and of a round, and every picture drawn afterwards is
  the one a panel was given in the same play.
- **The terminal is in `terminal.c`.** Eight words in two columns, one of
  them the password. The D-pad moves the choice (up and down round a
  column, left and right across), A tries the word, and the answer is how
  many of its letters stand in the right place. A word tried again costs
  nothing; four different wrong words lock it, and the password opens it
  on any try, the fourth too. Each round's outcome is told once.
- **The words are the game's.** There is a list for each language, and
  `terminal_problem` refuses one that cannot be played and says why: not
  eight different words of one length, the password not among them, or a
  letter the terminal cannot write.

`make -C samples/panel-lock test` and `make -C samples/panel-terminal test`
try their rules on any computer.

```sh
./mdk build --project samples/panel-lock
./mdk sim   --project samples/panel-lock --container --front-display build/panel \
            --env MUN_LOCK_HEADLESS=1 --env MUN_LOCK_STEPS=240 --env MUN_LOCK_INPUT=1:r33,2:d
./mdk build --project samples/panel-terminal
./mdk sim   --project samples/panel-terminal --container --front-display build/panel \
            --env MUN_TERMINAL_HEADLESS=1 --env MUN_TERMINAL_STEPS=200 --env MUN_TERMINAL_LANGUAGE=es \
            --env MUN_TERMINAL_INPUT=1:r,2:a,3:a,4:l,5:d2,6:a,7:d,8:a,9:r,10:u,11:a
```

The first aims the pick 33 steps to the right, onto the first lock's
spot, and holds A from the second step: the lock opens in step 41. The
second plays a round in Spanish, whose password is *clave*: *clase*,
tried twice for one try, scores 4 of 5, *cable* 2 and *llave* 4, and
*clave* opens it on the fourth try.

They play in the console's language, `MUN_LANGUAGE` (`es` or `en`), when
the console tells it. The MUN OS revision this devkit is checked against
does not, nor does the simulator, and without it they play in English.
`MUN_LOCK_LANGUAGE` and `MUN_TERMINAL_LANGUAGE` (`es` or `en`) choose
instead, for a check. Their drawing on the main screen has been looked at
with a software renderer only, not on a console.

## What is refused, and why

All with `E-FRONT-DISPLAY`, before any package is made:

| | Why |
| --- | --- |
| An `api` MUN OS does not know (`"mun-display/2"`, a typing slip) | A console reads that as no declaration: the game would play without the panel and nothing would say why |
| A key other than `api` | MUN OS ignores it, which hides a key written wrong. No key sets brightness or wakes the panel: the console decides those |
| A table with no `api`, or one that is not text | MUN OS's own rule refuses it; its reason is shown |
| The table, with a MUN OS that has no panel | Its consoles give a game none |

## In the simulator

`mdk sim` gives a game that declares the panel one of its own, at the path
in `MUN_DISPLAY_SOCKET`, speaking the protocol of MUN OS's page. It is
the devkit's code, held to MUN OS's service by the tests: the same
messages taken and dropped, the same answers. Nothing is asked of a game
that declares no panel.

```sh
./mdk sim --container --front-display build/panel
```

```text
  front display: mun-display/1, experimental; the panel took 17 frame(s), 16 of them different
    pictures in /work/build/panel/run-0001: 16 written, each with a copy 4 times the size, and last.png, the one up at the end
    not shown here: a console's brightness, dimming, pixel shift and sleep
```

- **It needs Linux.** The panel's socket is of a kind macOS does not
  have, so use `--container` there. Without it the game still runs, as on
  a console without a panel, and the run says why; `--front-display` and
  `--front-display-state` are then refused instead of ignored
  (`E-SIM-FRONT-DISPLAY`).
- **`--front-display DIR`** writes each different picture the game sends
  as `0001.png`, `0002.png`, ... each with a copy four times the size
  (`0001@4x.png`), in a folder of this run's own: `DIR/run-0001`, then
  `DIR/run-0002` for the next run, and so on. `DIR` must be inside the
  project. Nothing already in it is ever removed or replaced, a run that
  sends no picture makes nothing, and at most 600 pictures are kept a
  session. `last.png` is the picture that was up when the game ended. It
  is written only if one was: not after a clear, not once the last
  frame's expiry has passed, not with the panel asleep or gone. The run
  says which, and `--json` has it as `front_display.up_at_the_end`.
- **`--front-display-state`** makes the session one a game must also
  take in its stride:

  | State | What the game meets |
  | --- | --- |
  | `present` (the default) | The panel answers the hello and takes frames |
  | `absent` | No `MUN_DISPLAY_SOCKET`: a console without a panel, or a game that declared none |
  | `busy` | The panel reads nothing: no answer to the hello, and sends that would block once the socket is full. A game must never wait for it |
  | `lost` | The panel goes once the game says it is ready: sends fail from then on, and the game has no panel for the rest of the session |
  | `asleep` | Frames are taken and none is shown. The game is not told, and nothing fails: this is not a lost panel |

- **What it reports** comes from what the session counted: frames taken
  and how many were different, how many can have been shown at the
  panel's 30 a second (a newer frame replaces one not yet shown, so
  sending faster shows nothing more), messages a console would drop and
  why, a second connection (a session has one; the first is unharmed), a
  frame left up with no expiry. `--json` has it all under
  `front_display`.
- **What it does not show**: brightness, dimming, the small shifts a
  console gives a still picture, and sleep. Those are the console's, and
  no game controls them.

A session ends with status 4 when the run asked for something that was
not done: `lost` with a game that ended before it was ready
(`E-SIM-NOT-DONE`), or pictures that could not be written.

`--env MUN_DISPLAY_SOCKET=...` is refused (`E-SIM-ENV`): the variable is
the session's to set, as on a console.
