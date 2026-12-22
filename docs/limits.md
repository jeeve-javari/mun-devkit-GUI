# The bounds a game meets on a console

**English** · [Español](limits.es.md)

What MUN OS bounds for a game, and where the devkit tells you about each
one before a console does. MUN OS sets every figure here and its
[runtime page](https://github.com/Play-MUN/mun-os/blob/dev/docs/runtime.md)
("Bounds and their reasons") is the reference: it gives the reason for each
bound and where it is set. The devkit keeps the figures a check needs in
`contracts/profiles/`, and its tests compare them with the MUN OS it is
tested against.

`mdk check` ends with what the console allows the game's profile and what
the project takes of it:

```
limits   entry 0.07 of 64 MiB; launch store 128 MiB: 127.93 MiB left once the entry is copied
         memory 2 GiB, tasks 64, /dev/shm 512 MiB: provisional in MUN OS, not applied by mdk sim
```

## What is checked before a console

| Bound | Figure | Told by | When |
| --- | --- | --- | --- |
| The entry (the executable) | 64 MiB, an AArch64 ELF | `mdk check` (`E-SIZE`, `E-ARCH`, `E-NOT-ELF`) | before packing |
| The manifest, the cover | 64 KiB; 1 MiB and 1,024 pixels a side | MUN OS's validator, through `mdk check` and `mdk pack` (`E-CARD-INVALID`) | before packing |
| The content's tree | 64 levels, 65,536 entries, 16 MiB of paths | `mdk check` (`E-CONTENT-BOUNDS`), with a MUN OS that states them | before packing |
| The package's name | the names a console lists | `mdk check` (`E-PACKAGE-NAME`) | before packing |
| The package's size | at least 8 MiB, whole MiB; chosen by MUN OS's tool with room for the saves when `size_mib` is left out | `mdk check` (`E-PROJECT`), `mdk pack` | before packing |
| A save through the session | 64 KiB of the game's JSON | `mdk sim` answers `save_too_large` as a console does | while the game runs |
| Directory saves | 1 to 8 patterns, 1 KiB to 8 MiB, 64 files, 8 folders | `mdk check` for the declaration; `mdk sim` for what is saved | both |
| A MUN Shape package | 32 MiB, 4 MiB a PNG, 1 MiB a WAV | MUN OS's Shape check, through `mdk check` | before packing |

## What only a console applies

These are a console's own, and nothing in the devkit applies them. A game
that passes `mdk sim` has not been measured against them.

| Bound | Figure | What happens on a console |
| --- | --- | --- |
| The launch store | 128 MiB in RAM for one session: the entry's copy, the game's working directory and the saves being written | a write that does not fit fails with `ENOSPC` |
| Memory | 512 MiB (`linux-arm64-v0`), 2 GiB (`linux-arm64-gl-v0`), the graphics buffers included; provisional | the game is ended |
| Tasks | 32, 64; provisional | a new thread or process fails with `EAGAIN` |
| `/dev/shm` | 128 MiB, 512 MiB; provisional | a write that does not fit fails with `ENOSPC` |
| The first picture | 120 s after the start, where the console can tell it (`linux-arm64-gl-v0`) | the session ends as `no_image` |
| The library | 64 GiB a package; 256 packages a location, 1,024 in all | the rest are not listed |

The launch store is the one a project can plan for. `mdk check` says what
the entry's copy leaves of it. The game's working directory shares that
room with the saves the console is writing, so a game keeps there only
what it needs while it runs and puts nothing large in it: read-only data
belongs in the content, which is read from the package and takes none of
this room.

The simulator notes when the game says it is ready (`ready`). That is the
game's own word, not the first picture a console waits for, and the
simulator never ends a session for showing none.

*Provisional* is MUN OS's word: a laboratory figure, set from measurement
on the console before a release says otherwise. Do not size a game to the
last megabyte of one.
