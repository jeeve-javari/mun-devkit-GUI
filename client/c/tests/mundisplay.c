// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0

/* mundisplay: a command-line face of the front display's client, for the
 * tests. Each argument is one step, done in order on one of two panels (the
 * second is for the steps that end in "2"); each prints one line,
 * "<step> <status> [name=value ...]".
 *
 *   open | open2          mun_display_open(); ms= how long it took, panel= whether one was given
 *   show:K:EXPIRY         mun_display_show() of the picture whose pixel (x, y) is (x * K + y) mod 256
 *   levels:K:EXPIRY       mun_display_show_levels() of the frame whose byte i is (i * K + 1) mod 256
 *   flood:N               N pictures at once, picture n filled with n mod 256; how many got each status
 *   clear | rate | close | close2
 *   after:FILE            goes on once FILE exists (the test made it): a wait for a state, not for time
 *   nothing               every call on a NULL panel, and the arguments each call refuses
 */
#define _POSIX_C_SOURCE 200809L

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "mun_display.h"

static uint8_t picture[MUN_DISPLAY_PICTURE_BYTES];
static uint8_t frame[MUN_DISPLAY_FRAME_BYTES];

static double now_ms(void)
{
    struct timespec at;
    clock_gettime(CLOCK_MONOTONIC, &at);
    return (double)at.tv_sec * 1000.0 + (double)at.tv_nsec / 1e6;
}

static void nothing(void)
{
    mun_display *none = NULL;
    printf("nothing done show=%s levels=%s clear=%s rate=%d", mun_status_name(mun_display_show(none, picture, 1000)),
           mun_status_name(mun_display_show_levels(none, frame, 1000)), mun_status_name(mun_display_clear(none)),
           mun_display_rate(none));
    mun_display_close(none);
    printf(" open_null=%s show_null=%s levels_null=%s long_expiry=%s longest_expiry=%s\n",
           mun_status_name(mun_display_open(NULL)), mun_status_name(mun_display_show(none, NULL, 1000)),
           mun_status_name(mun_display_show_levels(none, NULL, 1000)),
           mun_status_name(mun_display_show(none, picture, MUN_DISPLAY_EXPIRY_MAX_MS + 1)),
           mun_status_name(mun_display_show(none, picture, MUN_DISPLAY_EXPIRY_MAX_MS)));
}

int main(int argc, char **argv)
{
    mun_display *panels[2] = {NULL, NULL};
    for (int i = 1; i < argc; i++) {
        char step[64];
        unsigned k = 0, expiry = 0;
        snprintf(step, sizeof step, "%s", argv[i]);
        int which = strcmp(step, "open2") == 0 || strcmp(step, "close2") == 0;
        mun_display **panel = &panels[which];
        if (strcmp(step, "open") == 0 || strcmp(step, "open2") == 0) {
            double before = now_ms();
            mun_status status = mun_display_open(panel);
            printf("%s %s ms=%.0f panel=%d\n", step, mun_status_name(status), now_ms() - before, *panel != NULL);
        } else if (sscanf(step, "show:%u:%u", &k, &expiry) == 2) {
            for (unsigned y = 0; y < MUN_DISPLAY_HEIGHT; y++)
                for (unsigned x = 0; x < MUN_DISPLAY_WIDTH; x++)
                    picture[y * MUN_DISPLAY_WIDTH + x] = (uint8_t)(x * k + y);
            printf("%s %s\n", step, mun_status_name(mun_display_show(panels[0], picture, expiry)));
        } else if (sscanf(step, "levels:%u:%u", &k, &expiry) == 2) {
            for (unsigned n = 0; n < MUN_DISPLAY_FRAME_BYTES; n++)
                frame[n] = (uint8_t)(n * k + 1);
            printf("%s %s\n", step, mun_status_name(mun_display_show_levels(panels[0], frame, expiry)));
        } else if (sscanf(step, "flood:%u", &k) == 1) {
            unsigned ok = 0, busy = 0, unavailable = 0, other = 0;
            double before = now_ms();
            for (unsigned n = 0; n < k; n++) {
                memset(picture, (int)(n & 0xff), sizeof picture);
                mun_status status = mun_display_show(panels[0], picture, 1000);
                if (status == MUN_OK)
                    ok++;
                else if (status == MUN_BUSY)
                    busy++;
                else if (status == MUN_UNAVAILABLE)
                    unavailable++;
                else
                    other++;
            }
            printf("%s done ok=%u busy=%u unavailable=%u other=%u ms=%.0f\n", step, ok, busy, unavailable, other,
                   now_ms() - before);
        } else if (strncmp(argv[i], "after:", 6) == 0) {
            int there = 0;
            for (int tries = 0; tries < 6000 && !there; tries++) { /* 30 s bound a failure */
                FILE *file = fopen(argv[i] + 6, "r");
                if (file) {
                    fclose(file);
                    there = 1;
                } else {
                    struct timespec pause = {0, 5000000L};
                    nanosleep(&pause, NULL);
                }
            }
            printf("after %s\n", there ? "done" : "never");
        } else if (strcmp(step, "clear") == 0) {
            printf("%s %s\n", step, mun_status_name(mun_display_clear(panels[0])));
        } else if (strcmp(step, "rate") == 0) {
            printf("%s done rate=%d\n", step, mun_display_rate(panels[0]));
        } else if (strcmp(step, "close") == 0 || strcmp(step, "close2") == 0) {
            mun_display_close(*panel);
            *panel = NULL;
            printf("%s done\n", step);
        } else if (strcmp(step, "nothing") == 0) {
            nothing();
        } else {
            printf("%s unknown-step\n", step);
            return 2;
        }
        fflush(stdout);
    }
    mun_display_close(panels[0]);
    mun_display_close(panels[1]);
    return 0;
}
