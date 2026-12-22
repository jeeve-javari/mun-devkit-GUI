// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#ifndef MUN_STOP_H
#define MUN_STOP_H

// A console stops a game with SIGTERM and kills it three seconds later.
// Stock Godot 4 installs no handler: the process dies by the signal,
// nothing of the game runs and the session ends as a crash. This is the
// one handler of that signal in a MUN build, and the bound on how long the
// process may take to end.
//
// - A stop is recorded, bounds the end (below) and is told on the main
//   thread through the function given to install(), which mun_session.cpp
//   turns into the game's notice and the scene tree's quit.
// - A bound, once set, is never moved later: MUN_STOP_DEADLINE_MS after the
//   first stop or the first mun_stop_bound(), whichever came first, a
//   thread of its own ends the process with MUN_FORCED_EXIT_STATUS if it is
//   still there. A process that ended by itself exits with the status it
//   was given; a forced end always has this one, so the two are told apart.
// - That thread takes no signals, reads two atomic values and the clock and
//   calls _exit: it writes nothing, so a blocked output cannot delay it,
//   and it needs nothing of the engine, so it holds while the engine is
//   being taken down. It sleeps until the bound, 200 ms at a time at most:
//   it can be late only by as long as it waits to be scheduled.
// - The deadline: in the simulator a 3D Godot 4 game took up to 1.1 s from
//   SIGTERM to its end after a long session, most of it the window and the
//   Vulkan device going; 2.5 s leaves more than twice that, and the forced
//   end half a second before the console's kill.
//
// What could not be set up is said on standard error once, at install(),
// and by mun_stop_state(): without its pipe, its thread that tells the
// main thread or the handler itself, a stop is not handled and ends the
// game by the signal, as in stock Godot; without the thread that enforces
// the bound, a stop is still the engine's quit, but nothing bounds the end
// before the console's kill. The state never claims more than holds: when
// the stop is not handled but that thread did start, a game's own
// mun_stop_bound() is still kept, and the state says only "unhandled".
//
// Threads: install() and remove() are called from the main thread, once
// the scene level of the engine exists and before it goes. After remove()
// the handler and the bound stay for the rest of the process: the end of
// the engine is what most needs a bound. requested(), state() and bound()
// may be called from any thread; bound() is also safe in a signal handler.

constexpr int MUN_STOP_DEADLINE_MS = 2500;
constexpr int MUN_FORCED_EXIT_STATUS = 70;

enum MunStopState {
    MUN_STOP_UNHANDLED = 0, // a stop ends the game by the signal
    MUN_STOP_UNBOUNDED = 1, // a stop is the engine's quit; nothing bounds the end
    MUN_STOP_BOUNDED = 2, // a stop is the engine's quit, and every end is bounded
};

void mun_stop_install(void (*p_told)());
void mun_stop_remove();
MunStopState mun_stop_state();
// Whether the console has asked the game to end.
bool mun_stop_requested();
// Bound the end of the process from now: for a game that quits by itself.
void mun_stop_bound();

#endif // MUN_STOP_H
