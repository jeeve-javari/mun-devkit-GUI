/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * The lock's rules, tried without a screen or a panel. Each expected value
 * is worked out here from the constants of lock.h. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "draw.h"
#include "lock.h"

static int failures = 0;

#define CHECK(what)                                                    \
    do {                                                               \
        if (!(what)) {                                                 \
            printf("FAILED %s:%d: %s\n", __FILE__, __LINE__, #what);   \
            failures++;                                                \
        }                                                              \
    } while (0)

/* Runs `steps` steps; how many times the lock opened, and the step of the last. */
static int run(struct lock *lock, int steps, unsigned long *opened_at)
{
    int opened = 0;
    for (int n = 0; n < steps; n++)
        if (lock_step(lock) == LOCK_OPENED) {
            opened++;
            *opened_at = lock->steps;
        }
    return opened;
}

/* A quarter turn at 2.4 radians a second takes (pi / 2) / 2.4 = 0.6545 s:
 * 39.27 steps of a sixtieth, so the 40th is the one that opens it. Held for
 * a second, it opens once. */
static void on_its_spot_it_opens_in_the_40th_step(void)
{
    struct lock lock;
    unsigned long at = 0;
    lock_start(&lock);
    lock.aim = lock.spot;
    lock_press(&lock, 1);
    int expected = (int)ceil((LOCK_OPEN - 1e-3) / (LOCK_TURN_SPEED * LOCK_STEP));
    CHECK(expected == 40);
    CHECK(run(&lock, 60, &at) == 1);
    CHECK(at == 40);
    CHECK(lock.turn == LOCK_OPEN);
}

/* Off the spot it turns at most 0.8 * (1 - off / 0.8) of a quarter turn
 * once off is 0.1 or more: 0.6 at 0.2 off, 0.4 at 0.4, none at 0.8; on
 * either side, and it never opens. Pressed as far as it goes, it is forced. */
static void off_its_spot_it_turns_part_of_the_way(void)
{
    const double off[] = {0.2, 0.4, -0.4, 0.8, -0.8, 1.2};
    const double part[] = {0.6, 0.4, 0.4, 0.0, 0.0, 0.0};
    for (int n = 0; n < 6; n++) {
        struct lock lock;
        unsigned long at = 0;
        lock_start(&lock);
        lock.aim = lock.spot + off[n];
        lock_press(&lock, 1);
        CHECK(run(&lock, 60, &at) == 0);
        CHECK(fabs(lock.turn / LOCK_OPEN - part[n]) < 1e-9);
        CHECK(lock_forced(&lock));
    }
    struct lock lock; /* just inside the give, it opens */
    unsigned long at = 0;
    lock_start(&lock);
    lock.aim = lock.spot - 0.099;
    lock_press(&lock, 1);
    CHECK(run(&lock, 60, &at) == 1 && at == 40);
}

/* Let go when the game loses the player, it never opens, however long A
 * stays down: 20 steps had turned it 20 * 0.04 = 0.8, which unwinds at
 * 5 / 60 a step in 9.6 steps, so after the 10th. A new press turns it. */
static void let_go_it_never_opens_until_a_new_press(void)
{
    struct lock lock;
    unsigned long at = 0;
    lock_start(&lock);
    lock.aim = lock.spot;
    lock_press(&lock, 1);
    run(&lock, 20, &at);
    CHECK(fabs(lock.turn - 0.8) < 1e-9);
    lock_let_go(&lock);
    CHECK(run(&lock, 9, &at) == 0 && lock.turn > 0.0);
    CHECK(run(&lock, 1, &at) == 0 && lock.turn == 0.0);
    CHECK(run(&lock, 200, &at) == 0);
    lock_press(&lock, 1);
    CHECK(run(&lock, 40, &at) == 1 && at == 270);
}

/* An open lock shows for 2.6 s, 156 steps; the next one comes in the 157th
 * after it opened, shut, with the next spot. The press that opened the
 * first, still held, does not turn it, nor does one made while the first
 * was open: only one made for it. */
static void the_next_lock_needs_a_press_of_its_own(void)
{
    for (int pressed_while_open = 0; pressed_while_open < 2; pressed_while_open++) {
        struct lock lock;
        unsigned long at = 0;
        lock_start(&lock);
        lock.aim = lock.spot;
        lock_press(&lock, 1);
        run(&lock, 40, &at);
        if (pressed_while_open)
            lock_press(&lock, 1);
        int next_at = 0;
        for (int n = 0; n < LOCK_SHOW_STEPS + 1; n++)
            if (lock_step(&lock) == LOCK_NEXT)
                next_at = (int)lock.steps;
        CHECK(next_at == 40 + 157);
        CHECK(lock.round == 1 && lock.spot == lock_spot(1) && lock.opened_at == -1 && lock.turn == 0.0);
        lock.aim = lock.spot;
        CHECK(run(&lock, 60, &at) == 0 && lock.turn == 0.0);
        lock_press(&lock, 0);
        lock_press(&lock, 1);
        CHECK(run(&lock, 40, &at) == 1 && at == 197 + 60 + 40);
    }
}

/* With toggle, A turns it from one press to the next, and letting it go in
 * between changes nothing; with slow aim a press moves the pick 0.02. */
static void toggle_and_slow_aim(void)
{
    struct lock lock;
    unsigned long at = 0;
    lock_start(&lock);
    lock_choose(&lock, 1, 1);
    lock.aim = lock.spot - 0.05;
    lock_aim(&lock, 1.0);
    CHECK(fabs(lock.aim - (lock.spot - 0.03)) < 1e-12);
    lock_press(&lock, 1);
    lock_press(&lock, 0);
    run(&lock, 10, &at);
    lock_press(&lock, 1); /* the second press stops it */
    CHECK(run(&lock, 30, &at) == 0 && lock.turn == 0.0);
    lock_press(&lock, 1);
    CHECK(run(&lock, 40, &at) == 1 && at == 80);
    /* The pick stays in the top half, however far it is pushed. */
    lock_choose(&lock, 0, 0);
    lock_aim(&lock, -1000.0);
    CHECK(lock.aim == LOCK_AIM_LOW);
    lock_aim(&lock, 1000.0);
    CHECK(lock.aim == LOCK_AIM_HIGH);
}

/* Each spot lies between 1.15 pi and 1.85 pi, within the pick's reach. Two
 * locks in a row are 0.7 pi * 0.382 = 0.84 apart or more (the golden
 * ratio's fractional steps are 0.618 and 0.382), beyond LOCK_FEEL: aimed
 * where the last one opened, the next does not turn at all. */
static void every_spot_is_in_reach_and_far_from_the_last(void)
{
    for (unsigned n = 0; n < 200; n++) {
        double spot = lock_spot(n), gap = fabs(lock_spot(n + 1) - spot);
        CHECK(spot >= 1.15 * LOCK_PI - 1e-12 && spot <= 1.85 * LOCK_PI + 1e-12);
        CHECK(spot > LOCK_AIM_LOW && spot < LOCK_AIM_HIGH);
        CHECK(gap > 0.7 * LOCK_PI * 0.382 - 1e-3 && gap > LOCK_FEEL);
    }
}

/* What is decided does not depend on what is drawn; the picture shows how
 * far the lock turned, never where its spot is; and its levels are the
 * panel's sixteen. Shut, the shackle's top crosses x = 52 at y = 42 - 21 -
 * 11 = 10; open, 7 pixels higher, at 3. */
static void the_picture_shows_the_turn_and_never_the_spot(void)
{
    static uint8_t one[PICTURE_WIDTH * PICTURE_HEIGHT], other[PICTURE_WIDTH * PICTURE_HEIGHT];
    struct lock each, none, elsewhere;
    unsigned long at = 0;
    struct lock *all[3] = {&each, &none, &elsewhere};
    for (int n = 0; n < 3; n++) {
        lock_start(all[n]);
        all[n]->aim = 4.0;
    }
    elsewhere.spot = lock_spot(3);
    lock_draw(&each, &LOCK_ENGLISH, one);
    lock_draw(&elsewhere, &LOCK_ENGLISH, other);
    CHECK(memcmp(one, other, sizeof one) == 0);
    int off_level = 0;
    for (size_t n = 0; n < sizeof one; n++)
        off_level += one[n] % 17 != 0;
    CHECK(off_level == 0);
    CHECK(one[10 * PICTURE_WIDTH + 52] == 12 * 17 && one[3 * PICTURE_WIDTH + 52] == 0);
    for (int step = 0; step < 300; step++) {
        if (step == 5 || step == 150)
            for (int n = 0; n < 2; n++)
                lock_aim(all[n], step == 5 ? 20.0 : -3.0);
        if (step == 10 || step == 160)
            for (int n = 0; n < 2; n++)
                lock_press(all[n], 1);
        CHECK(lock_step(&each) == lock_step(&none));
        lock_draw(&each, &LOCK_ENGLISH, one);
    }
    CHECK(memcmp(&each, &none, sizeof each) == 0);
    each.aim = each.spot;
    lock_press(&each, 1);
    run(&each, 40 + LOCK_LIFT_STEPS, &at);
    lock_draw(&each, &LOCK_ENGLISH, one);
    CHECK(one[3 * PICTURE_WIDTH + 52] == 12 * 17 && one[10 * PICTURE_WIDTH + 52] == 0);
}

/* The game's own choice first, then the console's language, then English. */
static void the_language_is_the_game_s_then_the_console_s(void)
{
    CHECK(lock_words_for(NULL, NULL) == &LOCK_ENGLISH); /* a console that does not tell it */
    CHECK(lock_words_for(NULL, "es") == &LOCK_SPANISH);
    CHECK(lock_words_for(NULL, "en") == &LOCK_ENGLISH);
    CHECK(lock_words_for("", "es") == &LOCK_SPANISH); /* an empty choice is none */
    CHECK(lock_words_for("en", "es") == &LOCK_ENGLISH);
    CHECK(lock_words_for("es", NULL) == &LOCK_SPANISH);
    CHECK(lock_words_for(NULL, "fr") == &LOCK_ENGLISH); /* a language it has no words for */
}

int main(void)
{
    on_its_spot_it_opens_in_the_40th_step();
    off_its_spot_it_turns_part_of_the_way();
    let_go_it_never_opens_until_a_new_press();
    the_next_lock_needs_a_press_of_its_own();
    toggle_and_slow_aim();
    every_spot_is_in_reach_and_far_from_the_last();
    the_picture_shows_the_turn_and_never_the_spot();
    the_language_is_the_game_s_then_the_console_s();
    printf(failures ? "lock: %d check(s) failed\n" : "lock: all checks passed\n", failures);
    return failures ? 1 : 0;
}
