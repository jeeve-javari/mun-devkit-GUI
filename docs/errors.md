# What `mdk` says when something is wrong

Every problem `mdk` reports has a code, a sentence that says what happened
and, where there is one, what to do about it. An `E-` code stops the step; a
`W-` code is a remark and the step goes on. This page lists them all: a test
fails if `mdk` can say a code that is not here.

`mdk check --json` gives the same reports as data, with the code in `code`.

## Your computer and the tools

| Code | When |
| --- | --- |
| `E-ENV-DOCKER` | No container runtime was found. Install one that runs `linux/arm64` containers |
| `E-ENV-RUNTIME` | A container runtime is installed and not running. Start it |
| `E-ENV` | The SDK build environment has not been built here yet: `mdk env build` |
| `E-ENV-BUILD` | Building that environment failed; the reason is printed above the report |
| `E-OS-TOOLS` | No MUN OS checkout was found, or the one named lacks what `mdk` reads of it (`tools/mun-card`, the list of a profile's packages): `mdk os fetch` |
| `E-OS-FETCH` | Git failed while fetching MUN OS |
| `E-OS-PIN` | With `MDK_STRICT_PIN=1`: the MUN OS found is not the very commit the lock names, whether its tools differ or only the commit does. Also after a fetch that did not bring what the lock describes |
| `E-TOOL` | A tool `mdk` runs (Git, the container runtime) ended with an error it did not expect; its own message follows |
| `E-OS-REFERENCE` | A development reference of MUN OS was asked for (`MDK_OS_REFERENCE=development`) and there is none here, or it could not be made from the checkout named |
| `E-HOST-ARCH` | The game cannot run on this computer: it is an AArch64 Linux program. Use `mdk sim --container` |

## The project

| Code | When |
| --- | --- |
| `E-PROJECT` | `mun-project.toml` is missing, or has a key or a value `mdk` does not understand |
| `E-PROFILE` | The runtime profile named is not one `mdk` or this MUN OS knows |
| `W-PROFILE-BETA` | The profile named is a beta: MUN OS does not have it yet, and the devkit follows its own early reading of it. What it promises may change, and no image of the game can be made for it yet |
| `E-CARD-ID`, `E-CARD-TITLE`, `E-CARD-VERSION` | The identifier, title or version is not one a console accepts. A version is judged by the MUN OS in use: after v0.1.0-dev.5 one longer than it carries is refused, with the two lengths, and never shortened |
| `E-NEW-NAME`, `E-NEW-EXISTS` | `mdk new`: the name cannot be a project's; or the destination is not a folder, is not empty, or something appeared in it while the project was being made. An existing empty folder is filled and kept as it is; nothing that was already there, or that arrives while the project is being made, is ever replaced or removed |
| `E-NEW-WRITE` | `mdk new`: the project could not be written (no permission, no room, a folder that went away). Nothing of the attempt is left and the same command can be given again, unless someone edited, saved over or added a file there meanwhile: that is kept as it is, and the message names it |
| `E-NEW-ENGINE` | `mdk new --engine` names a kind of project mdk cannot start. It starts a program in C (`c`), a Godot 3 project (`godot3`) or a Godot 4 project (`godot4`) |
| `E-NEW-TEMPLATE` | `mdk new`: the sample it copies has changed in a way the tool did not expect. A defect of the devkit: please report it |
| `E-ARGUMENT` | An option of `mdk sim` has a value it cannot use |
| `E-FAULT` | `mdk sim --fail` names a save fault that does not exist |
| `E-SIM-FRESH` | `mdk sim --fresh`: the simulated save could not be set aside (its folder cannot be written to). No session was run and the save is as it was |
| `E-SIM-ENV` | `mdk sim --env NAME=...` names a variable the session sets, as a console does (`HOME`, `MUN_CARD_ID`, `MUN_SESSION`, `MUN_SAVE_FILE`, `MUN_SAVE_SOCKET`, `MUN_DISPLAY_MODE`, `MUN_DISPLAY_SOCKET`, the console's language `MUN_LANGUAGE`, `LANG` and `LANGUAGE` (`--language`), and the others in MUN OS's `docs/runtime.md`, or the simulator's `MUN_SIM_READY_FILE`). `--env` is for the game's own variables. No session was run and the save is as it was |
| `E-SIM-LANGUAGE` | `mdk sim --language CODE` asks for a language the MUN OS in use would not tell: that MUN OS tells games no language (as up to the revision this devkit is pinned to), or does not have that one; the message lists those it has. No session was run and the save is as it was |
| `E-SIM-MENU` | `mdk sim --menu-entry ID` names an option the project's menu does not have, which a console refuses to start (`entry_unknown`); or `--env MUN_MENU_ENTRY=...`, a variable only the console sets, from the option chosen. No session was run and the save is as it was |
| `E-SIM-TEMPORARY` | `mdk sim`: the session's save socket could not be made under this computer's temporary folder, because that folder's path is too long for a UNIX socket (about 100 bytes) or because the system refused it there; the message says which. Point `TMPDIR` at a shorter one, or at one where a socket may be made. No session was run and the save is as it was |
| `E-SIM-SAVES` | `mdk sim` on a project that declares directory saves (`[saves]`), refused before anything is touched: on a computer where the simulator cannot establish that every process of the game has ended (anything but Linux: run it with `--container`), or with an option that belongs to the save service of a game that saves through the session (`--stop-when saving` or `saved`, `--fail`, `--save-delay`, `--hold-saves`, `--env` for `MUN_SAVE_FILE`, `MUN_SAVE_SOCKET` or `HOME`). No session was run |

## The build

| Code | When |
| --- | --- |
| `E-BUILD` | The project's own build command failed |
| `E-OUTPUT` | `build/` is a link or a file, not a folder of the project's own, or could not be made. `mdk build` and `mdk pack` write only into such a folder, and a link found at the name of a file they write is replaced, never written through |
| `E-ENTRY` | The entry named in `mun-project.toml` does not exist: build first |
| `E-NOT-ELF`, `E-NOT-PROGRAM` | The entry is not a program a console can start |
| `E-ARCH` | The entry is not a 64-bit AArch64 Linux program |
| `E-SIZE` | The entry is larger than a console copies into memory |
| `E-INTERP`, `E-GLIBC` | The entry was built with another toolchain than the SDK environment's |
| `E-LIB` | The entry is linked against a library the profile does not provide |
| `W-RUNPATH` | The entry has a library search path; nothing will be beside it on a console |
| `E-HARDEN`, `W-HARDEN` | The entry lacks a hardening property: an error with `hardening = "required"`, a remark otherwise |
| `E-HARDEN-BUILD` | A compile command lacks one of the devkit's options |
| `W-HARDEN-BUILD` | `mdk` did not see the compile commands, or those saved beside the entry or in `build/` (`compile-commands.json`) name another program, so it cannot vouch for the option that leaves no mark in a program |

## The content and the game's image

| Code | When |
| --- | --- |
| `E-CONTENT` | The content folder does not exist, or the profile has no content |
| `E-CONTENT-LINK` | The content holds a symbolic link; the game's image holds files and folders only |
| `E-CONTENT-ENTRY` | The content already has a file with the entry's name |
| `E-CONTENT-BOUNDS` | The content is more than a console reads of a game: too many levels of folders, too many entries, or paths too long together. The check and its figures are MUN OS's (its `docs/runtime.md`), and its code is in the message. A MUN OS that states no such bounds says nothing here |
| `E-DEVKIT-LOCK` | The project's `mun-devkit.lock.json` is there and cannot be read (a link whose target is missing is one such), is not the JSON object `mdk new` writes, or names an engine `mdk` does not know. That file says which kind of project this is, and so what is checked of its data; `mdk check` and `mdk pack` do not guess. A project with no such file, or with no `engine` in it, is taken for a program in C, as before engines were recorded |
| `E-FRONT-DISPLAY` | The front display's table (`[front_display]` in `mun-project.toml`) is not one a console would act on: an `api` MUN OS does not know (a console reads that as no declaration), a key other than `api`, a table MUN OS's rule refuses, or a MUN OS that has no front display (v0.1.0-dev.5). See [the front display](front-display.md) |
| `E-MENU` | The game's menu (`[menu.ID]` in `mun-project.toml`) is not one a console accepts, judged by the rule MUN OS reads a card's manifest with; the message carries its code and detail. Also when the MUN OS revision in use has no game menu (v0.1.0-dev.5 and earlier): a console of that revision offers Play alone, and mdk makes no game without the options it declares. Said by `mdk check`, `mdk build`, `mdk pack` and `mdk sim` |
| `E-SAVES` | `[saves]` in `mun-project.toml` is not a declaration of directory saves a console accepts. The four keys go together and are judged by the rule MUN OS reads a card's manifest with; the message carries its code |
| `E-SHAPE` | The MUN Shape package named by `card.shape` is not one a console would use whole: the folder is missing, not a folder or cannot be read (the reason follows), MUN OS's checker would drop part of it or all of it (each with the checker's code), or the profile has no content to carry it. Also when the content itself holds `mun-shape/`, the name MUN keeps for the package the card tool puts there, and in `mdk pack` when the package could not be copied to be packed, or the image does not read back as that copy was checked: in what a console would use of it, or in any file, folder or byte |
| `W-SHAPE-PARTIAL` | With `card.shape_partial = true`: a console would use the package in part or not at all, and the card is made with what is used. The remark lists what is dropped |
| `E-GODOT-PACK` | A Godot 3 project's `game.pck`, as it stands in the content, is not a pack the engine would start a game from: missing, empty, another kind of file, cut short, exported by a newer Godot or by Godot 4, or without the project's settings. Looked at by `mdk check` and so by `mdk pack`, also when the file changed after the build, for a project whose `mun-devkit.lock.json` says `"engine": "godot3"` (as `mdk new --engine godot3` writes it); never because of a file's name. It reads no resource: a pack that passes can still lack what the game loads |
| `W-CODE` | The content holds program code; a console never runs or loads anything from there |
| `W-CARD-SIZE` | The entry and content nearly fill the size the project gives the image (`card.size_mib`). Without that key MUN OS's card tool chooses the size |
| `E-PROFILE-BETA` | `mdk pack`: the project's profile is a beta, and no MUN OS revision can read an image made for it yet |
| `E-CHECK` | `mdk pack` did not make the game's image because the checks do not pass |
| `E-PACKAGE-NAME` | `mdk check` and `mdk pack`, with a MUN OS that writes game packages: the project's name, as `NAME.mun`, is not a name the console's library reads. The rule is MUN OS's, asked of its card tool; the message says why, and gives a name that would do. Nothing is written |
| `E-PACK-RESULT` | `mdk pack --json`: the package and its record are in place, and the answer could not be written to standard output (its reader closed it). Nothing is undone; a tool that reads the answer takes no package from that run, and runs the pack again |
| `E-CARD-TOOL` | MUN OS's own tool refused to make the game's image, and its reason is printed; or what it read back from the image it made cannot be relied on (it ended with an error, or its answer lacks the card, the image's SHA-256 or, with a MUN OS that gives one, a well-formed edition). The last image and its record are left as they were |
| `E-CARD-INVALID` | The image was made and a console would refuse it, or would read it as something other than the game asked for (another kind than a game, not runnable, another identity, version or profile, or an entry that is not the checked build), or it changed while MUN OS's card tool was reading it back, or the SHA-256 that tool read is not that of the file. The first two are a defect of the MUN OS tools in use or of the devkit: please report it. The last image and its record are left as they were |
| `E-CARD-WRITE` | The image was made and checked, and it or its record could not be put in place in `build/`. The earlier image is brought back; if even that fails, the message says where the earlier image, or the new one, is. An image path held by something other than a file (a folder, a link) is refused before anything moves, and left as it is |
| `W-CARD-CLEANUP` | The new image and its record are in place and the pack succeeded, but the previous image could not be removed: the one at the same path, or the previous pack's file of the other kind (`.img` or `.mun`, made with another MUN OS revision). Also when that file changed while the pack ran and could not be put back under its name (the name was taken again, or the file system has no hard links): it is then kept in a folder of its own in `build/`, `.mdk-previous-*`. The remark says where it is. Check it before deleting it |

## A session in the simulator

| Code | When |
| --- | --- |
| `E-SIM-DISPLAY` | The game's profile gives it a display server, and the simulator could not start its own: there is none on this computer (use `--container`), or it did not come up. Also `--lose-display` with a profile that has no display server |
| `E-SIM-DISPLAY-LOST` | The session's display server was lost while the game ran. The session is ended. `mdk sim` ends with status 4 if the game then exits with 0, and with 3 if the game fails or has to be killed |
| `E-SIM-PROCESSES` | On Linux (and with `--container`), the simulator could not tell that every process of the game had ended. Before the game started, the process table could not be read, which it needs to tell the game's processes from the others (its display server among them), or Linux would not hand the simulator what the game leaves running (`PR_SET_CHILD_SUBREAPER`): no session was run and the save is as it was, with `--fresh` too. At the end, a process of the game was still there after SIGKILL, or the table could not be read: the game's result is kept, and `mdk sim` ends with status 4, or with 3 if the game failed; a game with directory saves gets no capture (`E-SIM-NOT-SAVED`) |
| `E-SIM-SAVE-SERVICE` | A game that saves through the session: the save service was not seen to stop within 2 s of the session's end, so a request it was still refusing may be missing from the record's `saves` (`save_service.stopped` is false). No save can be taken once the session is over: what the card holds is what the record says was written. The game's own result is kept, and `mdk sim` ends with status 4, or with 3 if the game failed |
| `E-SIM-NOT-SAVED` | A game with directory saves: its files were not copied to the simulated card at the end of the session. The capture was refused (the units exceed `max_bytes`, the game moved aside or replaced its save directory or a folder that holds it, the card could not be written, the save did not read back as written), or the session was not seen to end: a process of the game was still there after SIGKILL, or the process table could not be read. The card keeps what it had. Also a save put in place on the card and not confirmed afterwards (its folder could not be synced, or it did not read back): the record's `capture.state` is then `unconfirmed`, with the note `save_unconfirmed`, and the card may hold that save; the next session shows which. The game's own result is kept, and `mdk sim` ends with status 4, or with 3 if the game failed |
| `E-SIM-FRONT-DISPLAY` | What the run asks of the front display cannot be met. Before any session (status 1, the save as it was): `--front-display` or `--front-display-state` for a project that declares no panel, on a computer that has no socket of the panel's kind (macOS: use `--container`), `--front-display` naming a folder outside the project (however it is reached: `..`, a link, the project itself), a file or a folder in something that is not one, or with the state `absent`. After a session: the pictures could not all be written; the game's own result is kept, and `mdk sim` ends with status 4, or with 3 if the game failed. Losing the panel with the state `lost` is not an error: it is what was asked ([front-display.md](front-display.md)) |
| `E-SIM-NOT-DONE` | The game or its display server stopped before the simulator could trigger `--lose-display`, or the game ended before it said it was ready and the front display's state `lost` could not be applied. This can also happen during a screenshot after the game signals readiness. The game's own result is kept, and `mdk sim` ends with status 4, or with 3 if the game failed |
| `E-SIM-SCREENSHOT` | `--screenshot` cannot be met: it names a folder or a file in something that is not one, the profile has no display server, or the picture was not taken (the game ended before it said it was ready, the tool failed, wrote something that is not a whole PNG, or did not answer). A destination refused before the session ends `mdk sim` with status 1; a picture not taken ends it with 4. Either way the file named is left as it was |
| `E-START` | The game could not be started |
| `E-INTERRUPTED` | `mdk` was stopped (Ctrl-C, SIGTERM sent to it, or the terminal closed under it) before the game started: no session was run, and the save is as it was, with `--fresh` too. `mdk` ends with 128 + the signal's number (130 for Ctrl-C). Stopped once the game runs, it is not an error: the game is stopped as a console stops it, and the record says so (`stop.reason` `interrupted`) |
| `W-LIB-UNPLACED` | With `mdk sim --libraries`: the game loaded a library whose owning package `mdk` could not verify in the SDK environment: none owns it (one of the game's own, or one from a path of its own), or the loader named it by a relative path, which is not matched by name. `mdk` cannot say whether a console has it |
| `W-LIB-LOADED` | With `mdk sim --libraries`: while it ran, the game loaded a library the profile does not promise. It was found only because the SDK environment has more in it than a console |

## How `mdk sim` ends

| Status | Meaning |
| --- | --- |
| 0 | The game exited with 0, by itself or when it was stopped, and everything asked of the simulator was done |
| 1 | The session was not run: a project, an option or a destination was refused before the game started (one of the errors above), or the simulator itself could not start |
| 3 | The game failed, crashed, or had to be killed after the grace period. This comes first: a game that fails after its display was lost ends with 3. A status other than 0 that answers a stop counts too, as the MUN build of Godot's 70 does when a stop cannot be finished within its bound (a game still loading on its main thread, [engines/godot](../engines/godot/README.md#telling-the-ends-apart)): the stop did not get a clean end. The record and the summary still tell that from a failure of the game's own |
| 128 + N | A person stopped the run; N is the signal (130 for Ctrl-C, 143 for SIGTERM, 129 for a closed terminal). The game, which runs in a session of its own as on a console, is stopped as a console stops it (SIGTERM, then SIGKILL after the grace period), and the record is given, `stop.interrupt` naming the signal. Before the game starts nothing is run (`E-INTERRUPTED`). This comes before 3 and 4 |
| 4 | The game ended well and the run is still not a success: its display server was lost (by itself or with `--lose-display`), a picture asked for with `--screenshot` was not taken, the simulator could not trigger the requested display loss, could not tell that every process of the game ended (`E-SIM-PROCESSES`) or did not see the save service stop (`E-SIM-SAVE-SERVICE`), or the files of a game with directory saves were not copied (`E-SIM-NOT-SAVED`) |

`mdk sim --json` gives each of these apart. Standard output is that one
JSON value, or nothing when no session was run (status 1, or 128 + N when
it was interrupted; the error is on standard error): `result` and `exit_code` or `signal` are the game's own, as its process ended; `stop`
says whether and why it was stopped (`stop`, `timeout`, `display_lost`,
`interrupted`, with the signal that stopped `mdk` in `interrupt`). With
`stop.requested` false, a `result` other than `exited` is a failure of the
game's own; with it true, it is how the game answered that stop;
`display.lost` says whether the display server was lost;
`display.loss` (`requested`, `triggered`) and `display.screenshot` (`file`,
`taken`, `reason`) say what was asked of the simulator and whether it was
done.

`mdk os info` only describes the MUN OS it finds: it ends with 2 when the
tools mdk reads differ from the lock's, and with 0 otherwise, also in
strict mode and also when the commit is another one with the same tools. To
gate on the revision, use a command that needs it, such as `mdk check`
with `MDK_STRICT_PIN=1`, which refuses anything but the very commit.
