/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 */
#include "lock.h"

#include <math.h>
#include <string.h>

#include "draw.h"

const struct lock_words LOCK_ENGLISH = {"lock", "open", "toggle", "slow"};
const struct lock_words LOCK_SPANISH = {"cerradura", "abierta", "alternar", "lento"};

const struct lock_words *lock_words_for(const char *own, const char *console)
{
    const char *language = own && *own ? own : console;
    return language && strcmp(language, "es") == 0 ? &LOCK_SPANISH : &LOCK_ENGLISH;
}

double lock_spot(unsigned n)
{
    return LOCK_PI * (1.15 + 0.7 * fmod(0.68 + n * 0.618, 1.0));
}

void lock_start(struct lock *lock)
{
    *lock = (struct lock){0};
    lock->spot = lock_spot(0);
    lock->aim = LOCK_AIM_START;
    lock->opened_at = -1;
}

void lock_aim(struct lock *lock, double steps)
{
    double aim = lock->aim + steps * (lock->slow ? LOCK_SLOW_AIM_STEP : LOCK_AIM_STEP);
    lock->aim = aim < LOCK_AIM_LOW ? LOCK_AIM_LOW : aim > LOCK_AIM_HIGH ? LOCK_AIM_HIGH : aim;
}

void lock_press(struct lock *lock, int down)
{
    if (lock->opened_at >= 0)
        lock->pressing = 0; /* what turns the next lock is a press made for it */
    else if (!lock->toggle)
        lock->pressing = down;
    else if (down)
        lock->pressing = !lock->pressing;
}

void lock_let_go(struct lock *lock)
{
    lock->pressing = 0;
}

void lock_choose(struct lock *lock, int toggle, int slow)
{
    lock->toggle = toggle;
    lock->slow = slow;
    lock->pressing = 0;
}

double lock_most(const struct lock *lock)
{
    double off = fabs(lock->aim - lock->spot);
    return off < LOCK_GIVE ? LOCK_OPEN : LOCK_OPEN * LOCK_PART * fmax(0.0, 1.0 - off / LOCK_FEEL);
}

/* A thousandth of a radian short of a quarter turn is open: the turn is a
 * sum of steps, and need not land on LOCK_OPEN exactly. */
static const double CLOSE_ENOUGH = 1e-3;

int lock_forced(const struct lock *lock)
{
    return lock->opened_at < 0 && lock->pressing && lock->turn >= lock_most(lock) - CLOSE_ENOUGH;
}

enum lock_event lock_step(struct lock *lock)
{
    double most = lock_most(lock);
    lock->steps++;
    if (lock->opened_at >= 0) {
        if (lock->steps - (unsigned long)lock->opened_at <= LOCK_SHOW_STEPS)
            return LOCK_NOTHING;
        lock->round++;
        lock->spot = lock_spot(lock->round);
        lock->opened_at = -1;
        lock->turn = 0.0;
        return LOCK_NEXT;
    }
    if (!lock->pressing) {
        lock->turn = fmax(0.0, lock->turn - LOCK_BACK_SPEED * LOCK_STEP);
        return LOCK_NOTHING;
    }
    /* Pressed, it turns as far as the pick allows; moved further off, it falls back to that at once. */
    lock->turn = fmin(most, lock->turn + LOCK_TURN_SPEED * LOCK_STEP);
    if (lock->turn < LOCK_OPEN - CLOSE_ENOUGH)
        return LOCK_NOTHING;
    lock->turn = LOCK_OPEN;
    lock->opened_at = (long)lock->steps;
    lock->pressing = 0; /* the press is spent: while it is open, lock_press keeps it so */
    return LOCK_OPENED;
}

/* ---- the picture ---- */

/* Slow, quick, slow: from 0 to 1 as u goes from 0 to 1. */
static double eased(double u)
{
    u = u < 0.0 ? 0.0 : u > 1.0 ? 1.0 : u;
    return u < 0.5 ? 4.0 * u * u * u : 1.0 - pow(-2.0 * u + 2.0, 3.0) / 2.0;
}

/* The padlock: its body with the keyhole cut out, and its shackle, lifted
 * out of the body as it opens (`open` from 0 to 1). */
static void padlock(uint8_t *picture, double open)
{
    const double x = LOCK_PADLOCK_X, y = LOCK_PADLOCK_Y, r = LOCK_SHACKLE_RADIUS;
    double lift = LOCK_LIFT * open, top = y - 21.0 - lift;
    draw_box(picture, (struct box){LOCK_PADLOCK_X - 15, LOCK_PADLOCK_Y - 10, 30, 22}, 12);
    draw_disc(picture, (struct point){x, y - 1.0}, 3.0, 0);
    draw_box(picture, (struct box){LOCK_PADLOCK_X - 1, LOCK_PADLOCK_Y, 2, 6}, 0);
    draw_line(picture, (struct point){x - r, y - 10.0}, (struct point){x - r, top}, 3.0, 12);
    draw_arc(picture, (struct arc){{x, top}, r, LOCK_PI, 2.0 * LOCK_PI}, 3.0, 12);
    /* Its free end leaves the body as soon as it starts to rise. */
    draw_line(picture, (struct point){x + r, top}, (struct point){x + r, y - 10.0 - (open > 0.0 ? lift + 3.0 : 0.0)}, 3.0, 12);
}

/* The lock's face: marks round its top half, its rim (shaking when forced),
 * how far it has turned drawn round it, its keyway turning with it, and the
 * pick. */
static void face(uint8_t *picture, const struct lock *lock, double shake)
{
    const struct point middle = {LOCK_FACE_X, LOCK_FACE_Y}, shaken = {LOCK_FACE_X + shake, LOCK_FACE_Y};
    for (int n = 0; n <= 12; n++) {
        double a = LOCK_PI + LOCK_PI * n / 12.0, r = LOCK_FACE_RADIUS + 4.0;
        draw_box(picture, (struct box){(int)lround(middle.x + r * cos(a)), (int)lround(middle.y + r * sin(a)), 1, 1}, 6);
    }
    draw_arc(picture, (struct arc){shaken, LOCK_FACE_RADIUS, 0.0, 2.0 * LOCK_PI}, 1.5, 12);
    if (lock->turn > 0.0)
        draw_arc(picture, (struct arc){middle, LOCK_FACE_RADIUS + 8.0, 1.5 * LOCK_PI, 1.5 * LOCK_PI + lock->turn}, 2.0, 15);
    struct point along = {-12.0 * sin(lock->turn), 12.0 * cos(lock->turn)}; /* upright when shut */
    draw_line(picture, (struct point){shaken.x - along.x, shaken.y - along.y},
              (struct point){shaken.x + along.x, shaken.y + along.y}, 4.0, 8);
    double a = lock->aim + 0.03 * shake;
    draw_line(picture, middle, (struct point){middle.x + LOCK_PICK_LENGTH * cos(a), middle.y + LOCK_PICK_LENGTH * sin(a)},
              2.0, 15);
}

static void text_right(uint8_t *picture, const char *text, struct point right, int scale, int grey)
{
    draw_text(picture, text, (struct point){right.x - text_width(text, scale), right.y}, scale, grey);
}

void lock_draw(const struct lock *lock, const struct lock_words *words, uint8_t *picture)
{
    double since = lock->opened_at >= 0 ? (double)(lock->steps - (unsigned long)lock->opened_at) : 0.0;
    double shake = lock_forced(lock) ? sin((double)lock->steps * LOCK_STEP * 70.0) * 0.7 : 0.0;
    draw_clear(picture);
    padlock(picture, lock->opened_at >= 0 ? eased(since / LOCK_LIFT_STEPS) : 0.0);
    face(picture, lock, shake);
    text_right(picture, words->title, (struct point){250, 6}, 1, 12);
    if (lock->opened_at >= 0)
        text_right(picture, words->open, (struct point){252, 34}, 2, 15);
    if (lock->slow)
        text_right(picture, words->slow, (struct point){250, 48}, 1, 8);
    if (lock->toggle)
        text_right(picture, words->toggle, (struct point){250, 58}, 1, 8);
}
