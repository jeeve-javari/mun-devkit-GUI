/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * The sonar's rules, tried without a screen or a panel. Each expected value
 * is worked out here from the constants of sonar.h. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "sonar.h"

static int failures = 0;

#define CHECK(what)                                                    \
    do {                                                               \
        if (!(what)) {                                                 \
            printf("FAILED %s:%d: %s\n", __FILE__, __LINE__, #what);   \
            failures++;                                                \
        }                                                              \
    } while (0)

static const double PI = 3.14159265358979323846;

/* A still contact 34 pixels away is 34 * 5 = 170 m away. A ping at 80
 * pixels a second is 34 pixels wide after 34 / 80 = 0.425 s, which is 25.5
 * steps of a sixtieth: the 26th step is the one that reaches it, and no
 * other. */
static void a_ping_reaches_a_contact_in_the_step_that_crosses_it(void)
{
    struct sonar sonar;
    sonar_start(&sonar);
    int contact = sonar_add(&sonar, PI * 0.75, 34.0, 0.0); /* the beam, starting at the right, is far from it */
    CHECK(contact == 0);
    CHECK(sonar_nearest_metres(&sonar) == -1); /* nothing seen yet */
    CHECK(sonar_ping(&sonar) == 1);
    int reached_at = 0, times = 0;
    for (int step = 1; step <= 40; step++)
        if (sonar_step(&sonar) & 1u) {
            reached_at = step;
            times++;
        }
    CHECK(reached_at == (int)ceil(34.0 / SONAR_PING_SPEED * SONAR_STEPS_A_SECOND));
    CHECK(reached_at == 26);
    CHECK(times == 1);
    CHECK(sonar_nearest_metres(&sonar) == 34 * SONAR_METRES_A_PIXEL);
    CHECK(sonar_nearest_metres(&sonar) == 170);
}

/* What is detected does not depend on what is drawn: the same steps with a
 * picture drawn at every one, at every seventh and never give the same
 * sonar. */
static void drawing_or_not_changes_nothing(void)
{
    static uint8_t picture[SONAR_WIDTH * SONAR_HEIGHT];
    struct sonar each, some, none;
    struct sonar *all[3] = {&each, &some, &none};
    for (int n = 0; n < 3; n++) {
        sonar_start(all[n]);
        sonar_add(all[n], 1.0, 34.0, -3.0);
        sonar_add(all[n], 2.0, 50.0, 4.0);
        sonar_ping(all[n]);
    }
    for (int step = 0; step < 600; step++) {
        if (step == 200)
            for (int n = 0; n < 3; n++)
                sonar_ping(all[n]);
        unsigned reached = sonar_step(&each);
        CHECK(sonar_step(&some) == reached);
        CHECK(sonar_step(&none) == reached);
        sonar_draw(&each, picture);
        if (step % 7 == 0)
            sonar_draw(&some, picture);
    }
    CHECK(memcmp(&each, &some, sizeof each) == 0);
    CHECK(memcmp(&each, &none, sizeof each) == 0);
}

/* Six pings may be in the water. A seventh does not go, and one goes again
 * once the first is over: after 70 / 80 s, the 53rd step (52.5 rounded up). */
static void no_more_than_six_pings_are_out(void)
{
    struct sonar sonar;
    sonar_start(&sonar);
    for (int n = 0; n < SONAR_PINGS; n++) {
        CHECK(sonar_ping(&sonar) == 1);
        sonar_step(&sonar);
    }
    CHECK(sonar_pings_out(&sonar) == 6);
    CHECK(sonar_ping(&sonar) == 0);
    CHECK(sonar_pings_out(&sonar) == 6);
    int over_at = (int)floor(SONAR_PING_END / SONAR_PING_SPEED * SONAR_STEPS_A_SECOND) + 1;
    CHECK(over_at == 53);
    for (int step = SONAR_PINGS; step < over_at; step++) {
        CHECK(sonar_pings_out(&sonar) == 6);
        sonar_step(&sonar);
    }
    CHECK(sonar_pings_out(&sonar) == 5);
    CHECK(sonar_ping(&sonar) == 1);
}

/* The beam goes from one side to the other in 2.4 s, 144 steps, and back.
 * A contact is seen each time the beam passes it, in both directions and
 * in the step in which the beam turns, and forgotten 2.2 s (132 steps)
 * after. */
static void the_beam_sees_what_it_passes_both_ways(void)
{
    struct sonar sonar;
    sonar_start(&sonar);
    sonar_add(&sonar, PI / 2.0, 40.0, 0.0); /* straight ahead: passed at the 72nd step, and at the 216th coming back */
    sonar_add(&sonar, PI, 20.0, 0.0);       /* at the very left: where the beam turns, at the 144th */
    CHECK(SONAR_SWEEP_STEPS == (int)lround(2.4 * SONAR_STEPS_A_SECOND));
    for (int step = 1; step <= 71; step++)
        sonar_step(&sonar);
    CHECK(sonar_nearest_metres(&sonar) == -1);
    sonar_step(&sonar); /* the 72nd */
    CHECK(sonar_nearest_metres(&sonar) == 200);
    for (int step = 73; step <= 143; step++)
        sonar_step(&sonar);
    CHECK(sonar.contacts[1].seen == 0.0);
    sonar_step(&sonar); /* the 144th: the turn */
    CHECK(sonar.contacts[1].seen == 1.0);
    CHECK(sonar_nearest_metres(&sonar) == 100);
    CHECK(sonar.beam_direction == -1);
    /* The first one fades from the 72nd step over 132 steps (2.2 s): still there after 131, gone
     * after 133, before the beam is back at the 216th. */
    for (int step = 145; step <= 72 + 131; step++)
        sonar_step(&sonar);
    CHECK(sonar.contacts[0].seen > 0.0);
    sonar_step(&sonar);
    sonar_step(&sonar);
    CHECK(sonar.contacts[0].seen == 0.0);
    for (int step = 72 + 134; step <= 216; step++)
        sonar_step(&sonar);
    CHECK(sonar.contacts[0].seen > 0.9);
}

/* With no contact the sonar runs, pings and draws, and shows a dash. */
static void with_no_contact_it_shows_a_dash(void)
{
    static uint8_t picture[SONAR_WIDTH * SONAR_HEIGHT], with_one[SONAR_WIDTH * SONAR_HEIGHT];
    struct sonar sonar;
    sonar_start(&sonar);
    sonar_ping(&sonar);
    for (int step = 0; step < 300; step++)
        CHECK(sonar_step(&sonar) == 0);
    CHECK(sonar_nearest_metres(&sonar) == -1);
    sonar_draw(&sonar, picture);
    /* The dash is the middle row of its glyph, twice the size: rows 10 and 11 of the picture, ten
     * pixels wide, three glyph widths (36 pixels) before the right edge of the text at 250. */
    int lit = 0;
    for (int x = 250 - 36 + 2; x < 250 - 36 + 12; x++)
        lit += picture[10 * SONAR_WIDTH + x] == 255 && picture[11 * SONAR_WIDTH + x] == 255;
    CHECK(lit == 10);
    /* A contact out of the range, or at an impossible bearing, is not taken. */
    CHECK(sonar_add(&sonar, 1.0, SONAR_RANGE + 1.0, 0.0) == -1);
    CHECK(sonar_add(&sonar, -0.1, 10.0, 0.0) == -1);
    /* And a picture has only the panel's sixteen levels: every value a multiple of 17. */
    sonar_add(&sonar, 1.0, 30.0, 0.0);
    sonar_ping(&sonar);
    for (int step = 0; step < 90; step++)
        sonar_step(&sonar);
    sonar_draw(&sonar, with_one);
    int off_level = 0;
    for (int n = 0; n < SONAR_WIDTH * SONAR_HEIGHT; n++)
        off_level += with_one[n] % 17 != 0;
    CHECK(off_level == 0);
    CHECK(memcmp(picture, with_one, sizeof picture) != 0);
}

int main(void)
{
    a_ping_reaches_a_contact_in_the_step_that_crosses_it();
    drawing_or_not_changes_nothing();
    no_more_than_six_pings_are_out();
    the_beam_sees_what_it_passes_both_ways();
    with_no_contact_it_shows_a_dash();
    printf(failures ? "sonar: %d check(s) failed\n" : "sonar: all checks passed\n", failures);
    return failures ? 1 : 0;
}
