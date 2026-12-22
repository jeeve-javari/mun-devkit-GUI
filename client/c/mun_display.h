// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

/* mun_display.h — static client for the console's front display.
 *
 * EXPERIMENTAL, as the front display is in MUN OS: the calls and the
 * contract they follow ("mun-display/1", docs/front-display.md in MUN OS)
 * can change. Compile mun_display.c into the game, beside mun.c or without
 * it; it needs only mun.h, for the statuses.
 *
 * The panel is 256 by 64 pixels of sixteen levels of grey. A game that
 * declares it ([front_display] in mun-project.toml) is given a socket for
 * the session, and puts pictures on the panel by sending them whole.
 *
 * The panel is an extra, and this client keeps it one:
 *   - Every call is safe with no panel: on a console without one, in an
 *     editor, with a NULL panel, after the panel went. It returns
 *     MUN_UNAVAILABLE and does nothing. A game needs no test of its own.
 *   - mun_display_open() waits about 100 ms at most for the panel's answer. No
 *     other call waits: a picture is handed over or dropped, at once. Call
 *     them from the loop that draws frames.
 *   - No threads, no signal handlers, no callbacks, no global state. The
 *     only allocation is the panel object: mun_display_open() makes it,
 *     mun_display_close() frees it. A panel that is gone raises no SIGPIPE.
 *   - One panel may be used from one thread at a time.
 *
 * What no call can tell a game:
 *   - MUN_OK means the picture was handed to the console, never that it was
 *     seen. The player may have turned the panel off, it may be asleep, and
 *     nothing says so.
 *   - The console decides brightness, dims a picture that stays still and
 *     moves it by a pixel to spare the panel. No game controls those, and
 *     none wakes the panel.
 *   - The panel shows mun_display_rate() pictures a second. A newer picture
 *     replaces one not yet shown, so sending faster shows nothing more.
 *   - A picture is not put back after the panel sleeps or the console shows
 *     something of its own. Send again while it matters (once a second is
 *     enough for one that does not change) instead of sending once.
 *   - If the panel goes away during a session it does not come back before
 *     the next one. This client does not connect again.
 *   - A session has one connection. A second mun_display_open() while a
 *     panel is open is refused by the console (MUN_UNAVAILABLE); the first
 *     panel is unharmed.
 */
#ifndef MUN_DISPLAY_H
#define MUN_DISPLAY_H

#include <stdint.h>

#include "mun.h"

#ifdef __cplusplus
extern "C" {
#endif

#define MUN_DISPLAY_API "mun-display/1"
#define MUN_DISPLAY_WIDTH 256
#define MUN_DISPLAY_HEIGHT 64
#define MUN_DISPLAY_LEVELS 16
/* A picture as mun_display_show() takes it: one byte a pixel. */
#define MUN_DISPLAY_PICTURE_BYTES (MUN_DISPLAY_WIDTH * MUN_DISPLAY_HEIGHT)
/* A picture as mun_display_show_levels() takes it: two pixels a byte. */
#define MUN_DISPLAY_FRAME_BYTES (MUN_DISPLAY_WIDTH * MUN_DISPLAY_HEIGHT / 2)
/* The longest a picture may be asked to stay, in milliseconds. */
#define MUN_DISPLAY_EXPIRY_MAX_MS 600000u

typedef struct mun_display mun_display; /* opaque; see mun_display_open() */

/* Connects to the session's panel (MUN_DISPLAY_SOCKET) and asks what it is.
 *
 *   MUN_OK           `*out` is a panel that answered.
 *   MUN_BUSY         `*out` is a panel that did not answer within 100 ms.
 *                    It can be used: pictures are handed over when it takes
 *                    them. mun_display_rate() is 0 until its answer is in.
 *   MUN_UNAVAILABLE  no panel this session: the console gave none, it could
 *                    not be reached, or the session's one connection is
 *                    already open. `*out` is NULL, which every call takes.
 *   MUN_PROTOCOL     something answered that is not a 256 x 64 panel of
 *                    sixteen levels as this client knows it. `*out` is NULL.
 *   MUN_NO_MEMORY, MUN_ARGUMENT (a NULL `out`) as named.
 *
 * Only MUN_OK and MUN_BUSY leave something to close. A game may ignore the
 * status altogether and call the others with whatever `*out` holds. */
mun_status mun_display_open(mun_display **out);

/* Hands the console one picture: MUN_DISPLAY_PICTURE_BYTES bytes, row by
 * row from the top, each pixel 0 (dark) to 255 (full). The panel has sixteen
 * levels: a pixel's level is its value divided by 16.
 *
 * The picture stays up for `expiry_ms` unless a newer one or
 * mun_display_clear() comes first; then the console takes it down. Give one
 * (at most MUN_DISPLAY_EXPIRY_MAX_MS): 0 means "until replaced", and leaves
 * the picture up if the game hangs.
 *
 *   MUN_OK           handed over.
 *   MUN_BUSY         the console is not keeping up: this picture is
 *                    dropped. Nothing to do; send the next when it is due.
 *   MUN_UNAVAILABLE  no panel, or it went. Later calls return the same.
 *   MUN_ARGUMENT     a NULL picture or an expiry beyond the maximum;
 *                    nothing was sent. */
mun_status mun_display_show(mun_display *panel, const uint8_t *picture, uint32_t expiry_ms);

/* The same for a picture already in the panel's own layout:
 * MUN_DISPLAY_FRAME_BYTES bytes, row by row, two pixels a byte with the left
 * one in the high four bits, each a level 0 to 15. */
mun_status mun_display_show_levels(mun_display *panel, const uint8_t *frame, uint32_t expiry_ms);

/* Takes the game's picture down. MUN_OK, MUN_BUSY or MUN_UNAVAILABLE as above. */
mun_status mun_display_clear(mun_display *panel);

/* Pictures a second the panel shows, as it answered; 0 with no panel or no
 * answer yet. */
int mun_display_rate(mun_display *panel);

/* Closes the connection. A picture that is up stays until its expiry or the
 * end of the session: call mun_display_clear() first to take it down now.
 * NULL is allowed. */
void mun_display_close(mun_display *panel);

#ifdef __cplusplus
}
#endif

#endif /* MUN_DISPLAY_H */
