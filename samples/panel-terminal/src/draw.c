/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 */
#include "draw.h"

#include <math.h>
#include <string.h>

static const double PI = 3.14159265358979323846;

static void paint(uint8_t *picture, int x, int y, int grey)
{
    if (x < 0 || x >= PICTURE_WIDTH || y < 0 || y >= PICTURE_HEIGHT)
        return;
    grey = grey < 0 ? 0 : grey > 15 ? 15 : grey;
    picture[y * PICTURE_WIDTH + x] = (uint8_t)(grey * 17);
}

void draw_clear(uint8_t *picture)
{
    memset(picture, 0, PICTURE_WIDTH * PICTURE_HEIGHT);
}

void draw_box(uint8_t *picture, struct box box, int grey)
{
    for (int y = box.y; y < box.y + box.height; y++)
        for (int x = box.x; x < box.x + box.width; x++)
            paint(picture, x, y, grey);
}

void draw_disc(uint8_t *picture, struct point centre, double radius, int grey)
{
    for (int y = (int)floor(centre.y - radius); y <= (int)ceil(centre.y + radius); y++)
        for (int x = (int)floor(centre.x - radius); x <= (int)ceil(centre.x + radius); x++)
            if (hypot(x + 0.5 - centre.x, y + 0.5 - centre.y) <= radius)
                paint(picture, x, y, grey);
}

void draw_line(uint8_t *picture, struct point from, struct point to, double width, int grey)
{
    double dx = to.x - from.x, dy = to.y - from.y, length = hypot(dx, dy), reach = width / 2.0;
    if (length <= 0.0)
        return;
    for (int y = (int)floor(fmin(from.y, to.y) - reach); y <= (int)ceil(fmax(from.y, to.y) + reach); y++)
        for (int x = (int)floor(fmin(from.x, to.x) - reach); x <= (int)ceil(fmax(from.x, to.x) + reach); x++) {
            double px = x + 0.5 - from.x, py = y + 0.5 - from.y;
            double along = (px * dx + py * dy) / length;  /* from `from` towards `to` */
            double across = (px * dy - py * dx) / length; /* to one side or the other */
            /* Half-open on each side, so that a stroke three pixels wide covers three. */
            if (along >= 0.0 && along < length && across >= -reach && across < reach)
                paint(picture, x, y, grey);
        }
}

void draw_arc(uint8_t *picture, struct arc arc, double width, int grey)
{
    double reach = arc.radius + width / 2.0;
    for (int y = (int)floor(arc.centre.y - reach); y <= (int)ceil(arc.centre.y + reach); y++)
        for (int x = (int)floor(arc.centre.x - reach); x <= (int)ceil(arc.centre.x + reach); x++) {
            double px = x + 0.5 - arc.centre.x, py = y + 0.5 - arc.centre.y;
            double off = hypot(px, py) - arc.radius;
            if (off < -width / 2.0 || off >= width / 2.0)
                continue;
            double round_from = fmod(atan2(py, px) - arc.from, 2.0 * PI); /* how far round from `from` */
            if (round_from < 0.0)
                round_from += 2.0 * PI;
            if (round_from <= arc.to - arc.from)
                paint(picture, x, y, grey);
        }
}

/* ---- letters ---- */

struct glyph {
    char letter;
    const char *rows[9]; /* seven, or nine for a letter that reaches lower; '#' is a dot */
};

static const struct glyph GLYPHS[] = {
    {' ', {"...", "...", "...", "...", "...", "...", "..."}},
    {'/', {"....#", "....#", "...#.", "..#..", ".#...", "#....", "#...."}},
    {'>', {"#...", ".#..", "..#.", "...#", "..#.", ".#..", "#..."}},
    {'a', {".....", ".....", ".###.", "....#", ".####", "#...#", ".####"}},
    {'b', {"#....", "#....", "####.", "#...#", "#...#", "#...#", "####."}},
    {'c', {".....", ".....", ".####", "#....", "#....", "#....", ".####"}},
    {'d', {"....#", "....#", ".####", "#...#", "#...#", "#...#", ".####"}},
    {'e', {".....", ".....", ".###.", "#...#", "#####", "#....", ".###."}},
    {'f', {"..##.", ".#...", "####.", ".#...", ".#...", ".#...", ".#..."}},
    {'g', {".....", ".....", ".####", "#...#", "#...#", "#...#", ".####", "....#", ".###."}},
    {'h', {"#....", "#....", "####.", "#...#", "#...#", "#...#", "#...#"}},
    {'i', {".#.", "...", "##.", ".#.", ".#.", ".#.", "###"}},
    {'j', {"..#", "...", ".##", "..#", "..#", "..#", "..#", "..#", "##."}},
    {'k', {"#....", "#....", "#..#.", "#.#..", "##...", "#.#..", "#..#."}},
    {'l', {"##.", ".#.", ".#.", ".#.", ".#.", ".#.", "###"}},
    {'m', {".....", ".....", "##.#.", "#.#.#", "#.#.#", "#.#.#", "#.#.#"}},
    {'n', {".....", ".....", "#.##.", "##..#", "#...#", "#...#", "#...#"}},
    {'o', {".....", ".....", ".###.", "#...#", "#...#", "#...#", ".###."}},
    {'p', {".....", ".....", "####.", "#...#", "#...#", "#...#", "####.", "#....", "#...."}},
    {'q', {".....", ".....", ".####", "#...#", "#...#", "#...#", ".####", "....#", "....#"}},
    {'r', {".....", ".....", "#.##.", "##..#", "#....", "#....", "#...."}},
    {'s', {".....", ".....", ".####", "#....", ".###.", "....#", "####."}},
    {'t', {".#...", ".#...", "####.", ".#...", ".#...", ".#..#", "..##."}},
    {'u', {".....", ".....", "#...#", "#...#", "#...#", "#..##", ".##.#"}},
    {'v', {".....", ".....", "#...#", "#...#", "#...#", ".#.#.", "..#.."}},
    {'w', {".....", ".....", "#...#", "#...#", "#.#.#", "#.#.#", ".#.#."}},
    {'x', {".....", ".....", "#...#", ".#.#.", "..#..", ".#.#.", "#...#"}},
    {'y', {".....", ".....", "#...#", "#...#", "#...#", "#...#", ".####", "....#", ".###."}},
    {'z', {".....", ".....", "#####", "...#.", "..#..", ".#...", "#####"}},
    {'0', {".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."}},
    {'1', {"..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."}},
    {'2', {".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"}},
    {'3', {".###.", "#...#", "....#", "..##.", "....#", "#...#", ".###."}},
    {'4', {"...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."}},
    {'5', {"#####", "#....", "####.", "....#", "....#", "#...#", ".###."}},
    {'6', {".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."}},
    {'7', {"#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."}},
    {'8', {".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."}},
    {'9', {".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."}},
};

/* The glyph of a letter, or NULL when there is none. */
static const struct glyph *glyph_of(char letter)
{
    for (size_t n = 0; n < sizeof GLYPHS / sizeof GLYPHS[0]; n++)
        if (GLYPHS[n].letter == letter)
            return &GLYPHS[n];
    return NULL;
}

int text_known(const char *text)
{
    for (; *text; text++)
        if (!glyph_of(*text))
            return 0;
    return 1;
}

static int glyph_width(const struct glyph *glyph)
{
    return (int)strlen((glyph ? glyph : &GLYPHS[0])->rows[0]); /* an unknown letter is a space */
}

int text_width(const char *text, int scale)
{
    int width = 0;
    for (const char *letter = text; *letter; letter++)
        width += (glyph_width(glyph_of(*letter)) + 1) * scale;
    return width > 0 ? width - scale : 0; /* no gap after the last */
}

void draw_text(uint8_t *picture, const char *text, struct point at, int scale, int grey)
{
    int left = (int)lround(at.x), top = (int)lround(at.y - 3.5 * scale);
    for (; *text; text++) {
        const struct glyph *glyph = glyph_of(*text);
        int width = glyph_width(glyph);
        for (int row = 0; glyph && row < 9 && glyph->rows[row]; row++)
            for (int column = 0; column < width; column++)
                if (glyph->rows[row][column] == '#')
                    draw_box(picture, (struct box){left + column * scale, top + row * scale, scale, scale}, grey);
        left += (width + 1) * scale;
    }
}
