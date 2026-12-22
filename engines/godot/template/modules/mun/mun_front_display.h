// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#ifndef MUN_FRONT_DISPLAY_H
#define MUN_FRONT_DISPLAY_H

#include "client/mun_display.h"

#include "core/object/class_db.h"
#include "core/object/ref_counted.h"

// The console's front display, for scripts and for a game's own engine
// module: the engine class `MunFrontDisplay`. EXPERIMENTAL, as the panel is
// in MUN OS. It is the devkit's C client (client/c/mun_display.h) as it is,
// compiled into the engine, with its rules:
//
// - The panel is an extra. Every call is safe with no panel (no
//   `[front_display]` in the project, a console without one, a panel that
//   went): it answers "unavailable" and does nothing.
// - open() waits about 100 ms at most for the panel's answer; no other call
//   waits. A picture the console cannot take now is dropped ("busy").
// - A session has one connection to the panel: one object of this class
//   opened at a time. The connection is closed when the object goes.
//
// Every call answers in a word, the client's own name of its status
// (mun_status_name()): "ok", "busy", "unavailable", "protocol",
// "argument" or "no_memory". A picture of the wrong size or an expiry
// out of range is "argument" and sends nothing. Calls are for one
// thread at a time, as scripts make them.
class MunFrontDisplay : public RefCounted {
    GDCLASS(MunFrontDisplay, RefCounted);

    mun_display *panel = nullptr;
    bool opened = false;

protected:
    static void _bind_methods();

public:
    enum {
        WIDTH = MUN_DISPLAY_WIDTH,
        HEIGHT = MUN_DISPLAY_HEIGHT,
        LEVELS = MUN_DISPLAY_LEVELS,
        PICTURE_BYTES = MUN_DISPLAY_PICTURE_BYTES,
        FRAME_BYTES = MUN_DISPLAY_FRAME_BYTES,
        EXPIRY_MAX_MS = MUN_DISPLAY_EXPIRY_MAX_MS,
    };

    // Connects to the session's panel. "ok": it answered; "busy": it has not
    // answered yet and can be used all the same; anything else: no panel
    // this session. A second open() on the same object is "argument".
    String open();
    // One picture: PICTURE_BYTES bytes, row by row from the top, each pixel
    // 0 (dark) to 255 (full). It stays up `expiry_ms` unless a newer one or
    // clear() comes first; 0 is "until replaced".
    String show(const PackedByteArray &p_picture, int64_t p_expiry_ms);
    // The same in the panel's own layout: FRAME_BYTES bytes, two pixels a
    // byte, the left one in the high four bits, each a level 0 to 15.
    String show_levels(const PackedByteArray &p_frame, int64_t p_expiry_ms);
    // Takes the game's picture down.
    String clear();
    // Pictures a second the panel shows; 0 with no panel or no answer yet.
    int rate();
    // Closes the connection. A picture that is up stays until its expiry or
    // the end of the session: clear() first to take it down now.
    void close();

    ~MunFrontDisplay();
};

#endif // MUN_FRONT_DISPLAY_H
