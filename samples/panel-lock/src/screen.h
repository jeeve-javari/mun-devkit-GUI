/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * The main screen's side: a window with OpenGL that shows the panel's
 * picture as large as whole pixels allow, so that with no panel, or with
 * it off, busy or gone, the game is all there.
 */
#ifndef SCREEN_H
#define SCREEN_H

#include <SDL.h>
#include <stdint.h>

struct screen {
    SDL_Window *window;
    SDL_GLContext gl;
};

/* Starts SDL (video, events, timer and pads) and opens the window: the
 * whole screen, or a window of `windowed` ("WxH") for a look on a desktop.
 * 0, or -1 having said why on stderr and left nothing open. */
int screen_open(struct screen *screen, const char *title, const char *windowed);

/* Shows a picture of PICTURE_WIDTH x PICTURE_HEIGHT bytes (draw.h). */
void screen_show(struct screen *screen, const uint8_t *picture);

/* Closes the window and SDL. */
void screen_close(struct screen *screen);

/* Creates the file named in MUN_SIM_READY_FILE, if the simulator set it:
 * the game's first picture is drawn. */
void screen_say_ready(void);

#endif
