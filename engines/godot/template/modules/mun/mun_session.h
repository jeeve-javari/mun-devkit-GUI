// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#ifndef MUN_SESSION_H
#define MUN_SESSION_H

#include "mun_stop.h"

#include "core/object/class_db.h"
#include "core/object/object.h"

// How a game ends on a console, for scripts and for a game's own engine
// module: the engine singleton `MunSession`.
//
// - `stop_requested` is emitted once, on the main thread, when the console
//   asks the game to end. With no hold taken the scene tree then quits with
//   status 0, in that same frame.
// - stop_hold() and stop_release() are for work that should finish first,
//   a save the console has not answered yet. While a hold is taken the
//   quit waits for the last release, for STOP_HOLD_MS at most: then the
//   tree quits with 0 all the same. A hold never moves the bound below.
// - quit(status) is the game's own quit: it bounds the end of the process
//   and asks the scene tree to quit with that status.
// - The bound (mun_stop.h): STOP_DEADLINE_MS after a stop or a quit() the
//   process is ended with FORCED_EXIT_STATUS if it is still there. A game
//   keeps that status for this use. STOP_HOLD_MS leaves the engine the rest
//   of that time to end after the last hold.
// - stop_is_handled() and stop_is_bounded() say what this process could set
//   up (mun_stop.h): a game that needs the bound can say so when it is not
//   there.
//
// Every method is for the main thread, as scripts call them; a game's
// module on another thread reads mun_stop_requested() instead. The object
// is the module's: it exists from the scene level of the engine until that
// level goes, and get_singleton() is null outside that time.
class MunSession : public Object {
    GDCLASS(MunSession, Object);

    static MunSession *singleton;

    int holds = 0;
    bool told = false;
    bool leaving = false;

    void _leave();

protected:
    static void _bind_methods();

public:
    enum {
        STOP_DEADLINE_MS = MUN_STOP_DEADLINE_MS,
        STOP_HOLD_MS = 1000,
        FORCED_EXIT_STATUS = MUN_FORCED_EXIT_STATUS,
    };

    static MunSession *get_singleton();
    // What mun_stop.cpp calls on the main thread when a stop has come.
    static void told_to_stop();

    bool stop_was_requested() const;
    bool stop_is_handled() const;
    bool stop_is_bounded() const;
    void stop_hold();
    void stop_release();
    void quit(int p_status = 0);

    MunSession();
    ~MunSession();
};

#endif // MUN_SESSION_H
