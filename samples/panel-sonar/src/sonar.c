/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 */
#include "sonar.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static const double PI = 3.14159265358979323846;

void sonar_start(struct sonar *sonar)
{
    memset(sonar, 0, sizeof *sonar);
    sonar->beam_direction = 1;
    for (int n = 0; n < SONAR_PINGS; n++)
        sonar->pings[n] = -1.0;
}

int sonar_add(struct sonar *sonar, double bearing, double range, double speed)
{
    if (sonar->contact_count >= SONAR_CONTACTS || bearing < 0.0 || bearing > PI || range <= 0.0 || range > SONAR_RANGE)
        return -1;
    struct sonar_contact *contact = &sonar->contacts[sonar->contact_count];
    contact->bearing = bearing;
    contact->range = range;
    contact->speed = speed;
    contact->seen = 0.0;
    contact->fading = 0.0;
    return sonar->contact_count++;
}

int sonar_ping(struct sonar *sonar)
{
    for (int n = 0; n < SONAR_PINGS; n++)
        if (sonar->pings[n] < 0.0) {
            sonar->pings[n] = 0.0;
            return 1;
        }
    return 0;
}

int sonar_pings_out(const struct sonar *sonar)
{
    int out = 0;
    for (int n = 0; n < SONAR_PINGS; n++)
        out += sonar->pings[n] >= 0.0;
    return out;
}

static void detected(struct sonar_contact *contact, double memory)
{
    contact->seen = 1.0;
    contact->fading = 1.0 / memory;
}

/* Where the beam is after so many steps: from the right to the left in SONAR_SWEEP_STEPS, and back. */
static double beam_at(unsigned long steps)
{
    unsigned long phase = steps % (2 * SONAR_SWEEP_STEPS);
    if (phase > SONAR_SWEEP_STEPS)
        phase = 2 * SONAR_SWEEP_STEPS - phase;
    return PI * ((double)phase / SONAR_SWEEP_STEPS);
}

unsigned sonar_step(struct sonar *sonar)
{
    unsigned reached = 0;
    /* The contacts move first: what the beam and the pings meet is where they are now. One that
     * gets to the ship or to the edge of the range turns back. */
    for (int n = 0; n < sonar->contact_count; n++) {
        struct sonar_contact *contact = &sonar->contacts[n];
        contact->range += contact->speed * SONAR_STEP;
        if (contact->range < 6.0 || contact->range > SONAR_RANGE) {
            contact->range = contact->range < 6.0 ? 6.0 : SONAR_RANGE;
            contact->speed = -contact->speed;
        }
        contact->seen -= contact->fading * SONAR_STEP;
        if (contact->seen < 0.0)
            contact->seen = 0.0;
    }
    /* The beam: everything between where it was and where it is has been swept, whichever way it
     * goes, and also in the step in which it turns. Its place comes from the count of steps, not
     * from adding a little each time, so that it is at each side exactly when it should be. */
    double from = beam_at(sonar->steps), to = beam_at(sonar->steps + 1);
    sonar->beam = to;
    sonar->beam_direction = (sonar->steps + 1) % (2 * SONAR_SWEEP_STEPS) < SONAR_SWEEP_STEPS ? 1 : -1;
    for (int n = 0; n < sonar->contact_count; n++) {
        double bearing = sonar->contacts[n].bearing;
        /* Where the beam was belongs to the step before: a contact is seen once a pass. */
        if (to > from ? (bearing > from && bearing <= to) : (bearing < from && bearing >= to))
            detected(&sonar->contacts[n], SONAR_BEAM_MEMORY);
    }
    /* The pings: a contact is reached in the step in which the ring passes its range. Between two
     * steps nothing is missed, whatever a screen shows of it. */
    for (int p = 0; p < SONAR_PINGS; p++) {
        if (sonar->pings[p] < 0.0)
            continue;
        double before = sonar->pings[p];
        double after = before + SONAR_PING_SPEED * SONAR_STEP;
        for (int n = 0; n < sonar->contact_count; n++)
            if (sonar->contacts[n].range > before && sonar->contacts[n].range <= after) {
                detected(&sonar->contacts[n], SONAR_PING_MEMORY);
                reached |= 1u << n;
            }
        sonar->pings[p] = after > SONAR_PING_END ? -1.0 : after;
    }
    sonar->steps++;
    return reached;
}

int sonar_nearest_metres(const struct sonar *sonar)
{
    double nearest = -1.0;
    for (int n = 0; n < sonar->contact_count; n++)
        if (sonar->contacts[n].seen > 0.0 && (nearest < 0.0 || sonar->contacts[n].range < nearest))
            nearest = sonar->contacts[n].range;
    return nearest < 0.0 ? -1 : (int)lround(nearest * SONAR_METRES_A_PIXEL);
}

/* ---- the picture ---- */

static void dot(uint8_t *picture, int x, int y, int grey)
{
    if (x < 0 || x >= SONAR_WIDTH || y < 0 || y >= SONAR_HEIGHT)
        return;
    uint8_t *pixel = &picture[y * SONAR_WIDTH + x];
    if (grey > *pixel) /* the brighter of what is drawn at a place stays */
        *pixel = (uint8_t)grey;
}

/* The upper half of a circle around the ship. */
static void arc(uint8_t *picture, double radius, int grey)
{
    int steps = (int)(radius * PI) + 2; /* a dot a pixel of its length, and no gaps */
    for (int n = 0; n <= steps; n++) {
        double angle = PI * n / steps;
        dot(picture, SONAR_CENTRE_X + (int)lround(radius * cos(angle)), SONAR_CENTRE_Y - (int)lround(radius * sin(angle)),
            grey);
    }
}

static void ray(uint8_t *picture, double angle, int grey)
{
    for (int r = 0; r <= SONAR_RANGE; r++)
        dot(picture, SONAR_CENTRE_X + (int)lround(r * cos(angle)), SONAR_CENTRE_Y - (int)lround(r * sin(angle)), grey);
}

/* Digits, a dash and an "m", five dots by seven. */
static const char *const GLYPHS[12][7] = {
    {".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."},
    {"..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."},
    {".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"},
    {".###.", "#...#", "....#", "..##.", "....#", "#...#", ".###."},
    {"...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."},
    {"#####", "#....", "####.", "....#", "....#", "#...#", ".###."},
    {".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."},
    {"#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."},
    {".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."},
    {".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."},
    {".....", ".....", ".....", "#####", ".....", ".....", "....."},
    {".....", ".....", "##.#.", "#.#.#", "#.#.#", "#.#.#", "#.#.#"},
};

/* Text that ends at `right`, each dot `scale` pixels wide. */
static void text_right(uint8_t *picture, int right, int top, const char *text, int scale, int grey)
{
    int length = (int)strlen(text);
    int x = right - length * 6 * scale + scale;
    for (int n = 0; n < length; n++, x += 6 * scale) {
        int glyph = text[n] >= '0' && text[n] <= '9' ? text[n] - '0' : text[n] == '-' ? 10 : text[n] == 'm' ? 11 : -1;
        if (glyph < 0)
            continue; /* a space */
        for (int row = 0; row < 7 * scale; row++)
            for (int column = 0; column < 5 * scale; column++)
                if (GLYPHS[glyph][row / scale][column / scale] == '#')
                    dot(picture, x + column, top + row, grey);
    }
}

void sonar_draw(const struct sonar *sonar, uint8_t *picture)
{
    char distance[16];
    memset(picture, 0, SONAR_WIDTH * SONAR_HEIGHT);
    for (int ring = 1; ring <= 3; ring++) /* rings at a third, two thirds and the whole range */
        arc(picture, (double)(SONAR_RANGE * ring + 1) / 3.0, 4 * 17);
    for (int x = SONAR_CENTRE_X - SONAR_RANGE; x <= SONAR_CENTRE_X + SONAR_RANGE; x++)
        dot(picture, x, SONAR_CENTRE_Y, 4 * 17);
    /* The beam, and behind it the part it has just swept, fainter the longer ago. */
    for (int behind = 12; behind >= 0; behind--) {
        double angle = sonar->beam - sonar->beam_direction * behind * 0.02;
        if (angle >= 0.0 && angle <= PI)
            ray(picture, angle, (12 - behind) * 17);
    }
    for (int p = 0; p < SONAR_PINGS; p++)
        if (sonar->pings[p] >= 0.0) /* a ping fades as it widens */
            arc(picture, sonar->pings[p], 15 * 17 - (int)(sonar->pings[p] / SONAR_PING_END * 9.0) * 17);
    for (int n = 0; n < sonar->contact_count; n++) {
        const struct sonar_contact *contact = &sonar->contacts[n];
        int level = (int)ceil(contact->seen * 15.0);
        if (level <= 0)
            continue;
        int x = SONAR_CENTRE_X + (int)lround(contact->range * cos(contact->bearing));
        int y = SONAR_CENTRE_Y - (int)lround(contact->range * sin(contact->bearing));
        for (int dy = -1; dy <= 1; dy++)
            for (int dx = -1; dx <= 1; dx++)
                dot(picture, x + dx, y + dy, level * 17);
    }
    int metres = sonar_nearest_metres(sonar);
    if (metres < 0)
        snprintf(distance, sizeof distance, "- m");
    else
        snprintf(distance, sizeof distance, "%d m", metres);
    text_right(picture, 250, 4, distance, 2, 15 * 17);
    /* What is out, as small marks at the left: one a ping in the water. */
    for (int n = 0; n < sonar_pings_out(sonar); n++)
        for (int dy = 0; dy < 3; dy++)
            for (int dx = 0; dx < 3; dx++)
                dot(picture, 6 + n * 5 + dx, 6 + dy, 10 * 17);
}
