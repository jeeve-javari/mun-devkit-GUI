/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * Shapes and letters on a picture the size of the front display: 256 x 64
 * bytes, row by row, 0 dark to 255 full. Each call paints its grey over
 * what is there, so a grey of 0 cuts a shape out; and a grey is one of the
 * panel's sixteen levels, 0 to 15, written into the picture as level * 17.
 *
 * A shape covers the pixels whose centres fall inside it: pixel (x, y)
 * spans x to x + 1 and y to y + 1, its centre at x + 0.5, y + 0.5. Angles
 * are in radians with y downwards, as a screen has them: pi is to the left,
 * 3 pi / 2 straight up.
 */
#ifndef DRAW_H
#define DRAW_H

#include <stdint.h>

#define PICTURE_WIDTH 256
#define PICTURE_HEIGHT 64

struct point {
    double x, y;
};

struct box {
    int x, y, width, height;
};

/* The part of a circle from angle `from` round to `to` (from <= to). */
struct arc {
    struct point centre;
    double radius, from, to;
};

void draw_clear(uint8_t *picture);
void draw_box(uint8_t *picture, struct box box, int grey);
void draw_disc(uint8_t *picture, struct point centre, double radius, int grey);
/* A straight stroke `width` pixels wide, its ends square. */
void draw_line(uint8_t *picture, struct point from, struct point to, double width, int grey);
void draw_arc(uint8_t *picture, struct arc arc, double width, int grey);

/* Letters five dots by seven, lower case; g, j, p, q and y reach two dots
 * lower. The letters a to z, the figures, a space, "/" and ">": anything
 * else is drawn as a space, and text_known says whether a text has only
 * these. `scale` pixels a dot. */
int text_known(const char *text);
int text_width(const char *text, int scale);
/* Text whose left edge is at `at.x`, its seven-dot height centred on `at.y`. */
void draw_text(uint8_t *picture, const char *text, struct point at, int scale, int grey);

#endif
