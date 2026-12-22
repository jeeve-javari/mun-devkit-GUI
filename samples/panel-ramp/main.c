/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * MUN Panel Ramp: the first picture to put on the console's front display
 * (experimental). The top half is the panel's sixteen levels of grey, dark
 * to full, in sixteen bands; the bottom half counts the seconds the program
 * has run, in digits of its own. It draws nothing on the main screen: it is
 * a picture to judge a panel by, and the least code that uses one.
 *
 * It shows what a game does with the panel:
 *   - it opens it once and never asks whether there is one: with no panel,
 *     every call does nothing, and the program runs the same;
 *   - it sends its picture again and again (ten times a second here), each
 *     with an expiry, so that a picture comes back after the panel slept
 *     and does not stay if the program hangs;
 *   - it clears the panel when it leaves.
 *
 * For automated checks, a variable a console never sets:
 *   MUN_PANEL_RAMP_SECONDS=N   leave by itself after N seconds.
 * After its first picture it creates the file named in MUN_SIM_READY_FILE,
 * if the simulator set it (`mdk sim --stop-when ready`).
 */
#define _POSIX_C_SOURCE 200809L

#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "mun_display.h"

enum {
    BANDS_HEIGHT = 32, /* the ramp: rows 0 to 31 */
    GLYPH_WIDTH = 5,
    GLYPH_HEIGHT = 7,
    SCALE = 3,       /* each dot of a digit is 3 by 3 pixels */
    DIGITS_LEFT = 8, /* where the count starts, and its top row */
    DIGITS_TOP = 38,
    DIGIT_STEP = 18, /* from one digit to the next: 15 pixels and a gap of 3 */
    SENDS_A_SECOND = 10,
    EXPIRY_MS = 2000
};

/* The ten digits, five dots by seven: '#' is lit. */
static const char *const DIGITS[10][GLYPH_HEIGHT] = {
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
};

static volatile sig_atomic_t asked_to_leave = 0;

static void leave(int signal_number)
{
    (void)signal_number;
    asked_to_leave = 1;
}

/* The whole picture for `seconds`: one byte a pixel, 0 dark to 255 full. */
static void draw(uint8_t *picture, unsigned seconds)
{
    char count[16];
    memset(picture, 0, MUN_DISPLAY_PICTURE_BYTES);
    for (int y = 0; y < BANDS_HEIGHT; y++)
        for (int x = 0; x < MUN_DISPLAY_WIDTH; x++) {
            int level = x * MUN_DISPLAY_LEVELS / MUN_DISPLAY_WIDTH; /* 0 to 15, sixteen pixels a band */
            picture[y * MUN_DISPLAY_WIDTH + x] = (uint8_t)(level * 17); /* 0, 17, ... 255 */
        }
    int length = snprintf(count, sizeof count, "%u", seconds);
    for (int n = 0; n < length; n++) {
        const char *const *glyph = DIGITS[count[n] - '0'];
        for (int row = 0; row < GLYPH_HEIGHT * SCALE; row++)
            for (int column = 0; column < GLYPH_WIDTH * SCALE; column++)
                if (glyph[row / SCALE][column / SCALE] == '#')
                    picture[(DIGITS_TOP + row) * MUN_DISPLAY_WIDTH + DIGITS_LEFT + n * DIGIT_STEP + column] = 255;
    }
}

static double now(void)
{
    struct timespec at;
    clock_gettime(CLOCK_MONOTONIC, &at);
    return (double)at.tv_sec + (double)at.tv_nsec / 1e9;
}

int main(void)
{
    static uint8_t picture[MUN_DISPLAY_PICTURE_BYTES];
    const char *limit = getenv("MUN_PANEL_RAMP_SECONDS");
    const char *ready = getenv("MUN_SIM_READY_FILE");
    double leave_after = limit ? atof(limit) : 0.0;
    struct sigaction action;
    memset(&action, 0, sizeof action);
    action.sa_handler = leave;
    sigaction(SIGTERM, &action, NULL);
    sigaction(SIGINT, &action, NULL);

    mun_display *panel = NULL;
    mun_status opened = mun_display_open(&panel);
    if (opened == MUN_OK)
        printf("panel-ramp: a panel of %d x %d, %d pictures a second\n", MUN_DISPLAY_WIDTH, MUN_DISPLAY_HEIGHT,
               mun_display_rate(panel));
    else
        printf("panel-ramp: no panel to draw on (%s); running all the same\n", mun_status_name(opened));
    fflush(stdout);

    double started = now();
    unsigned sent = 0, dropped = 0;
    while (!asked_to_leave) {
        double elapsed = now() - started;
        if (leave_after > 0.0 && elapsed >= leave_after)
            break;
        draw(picture, (unsigned)elapsed);
        mun_status status = mun_display_show(panel, picture, EXPIRY_MS);
        sent += status == MUN_OK;
        dropped += status == MUN_BUSY;
        if (ready) {
            FILE *file = fopen(ready, "w");
            if (file)
                fclose(file);
            ready = NULL;
        }
        struct timespec pause = {0, 1000000000L / SENDS_A_SECOND};
        nanosleep(&pause, NULL);
    }
    mun_display_clear(panel);
    mun_display_close(panel);
    printf("panel-ramp: %u pictures handed over, %u dropped by a busy panel\n", sent, dropped);
    return 0;
}
