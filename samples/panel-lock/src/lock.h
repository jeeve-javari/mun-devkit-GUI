/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * The lock itself: where its spot is, how far it turns and when it opens,
 * and how it is drawn. No screen, no panel, no clock and no input device in
 * here, so that it plays the same wherever it is shown, and can be tried by
 * a test.
 *
 * The pick is aimed round the top half of the lock's face. Pressed, the lock
 * turns: all the way only with the pick on its spot, part of the way near
 * it, and not at all far off. Time moves in steps of LOCK_STEP seconds
 * (lock_step), however often a picture is drawn: when the lock opens never
 * depends on which pictures were shown, or on whether there is a panel.
 *
 * Angles are in radians as a screen has them, y downwards: pi is the left
 * of the face, 3 pi / 2 straight up and 2 pi the right.
 */
#ifndef LOCK_H
#define LOCK_H

#include <stdint.h>

#define LOCK_WIDTH 256
#define LOCK_HEIGHT 64
#define LOCK_STEPS_A_SECOND 60
#define LOCK_STEP (1.0 / LOCK_STEPS_A_SECOND)
#define LOCK_PI 3.14159265358979323846
#define LOCK_OPEN (LOCK_PI / 2)       /* a quarter turn opens it */
#define LOCK_GIVE 0.1                 /* this near the spot, it turns all the way */
#define LOCK_PART 0.8                 /* just outside that, at most this part of the way, */
#define LOCK_FEEL 0.8                 /* falling to none this far from the spot */
#define LOCK_TURN_SPEED 2.4           /* radians a second while pressed */
#define LOCK_BACK_SPEED 5.0           /* and back once let go */
#define LOCK_AIM_LOW (1.04 * LOCK_PI) /* where the pick can go */
#define LOCK_AIM_HIGH (1.96 * LOCK_PI)
#define LOCK_AIM_START (1.1 * LOCK_PI)
#define LOCK_AIM_STEP 0.05            /* one press of left or right */
#define LOCK_SLOW_AIM_STEP 0.02       /* the same with slow aim */
#define LOCK_SHOW_STEPS 156           /* an open lock shows for 2.6 s before the next one */
#define LOCK_LIFT_STEPS 18            /* its shackle rises for 0.3 s, */
#define LOCK_LIFT 7                   /* this many pixels */

/* Where things are drawn: the padlock's middle, and the lock's face with
 * the pick in it. */
#define LOCK_PADLOCK_X 52
#define LOCK_PADLOCK_Y 42
#define LOCK_SHACKLE_RADIUS 11 /* its top, shut, at LOCK_PADLOCK_Y - 21 - LOCK_SHACKLE_RADIUS */
#define LOCK_FACE_X 132
#define LOCK_FACE_Y 32
#define LOCK_FACE_RADIUS 25
#define LOCK_PICK_LENGTH 36

struct lock {
    unsigned round;  /* which lock this is, from 0: its spot is lock_spot(round) */
    double spot;     /* where the pick must be */
    double aim;      /* where it is */
    double turn;     /* how far the lock has turned, from 0 to LOCK_OPEN */
    int pressing;    /* the player is turning it */
    long opened_at;  /* the step in which it opened, or -1 while it is shut */
    int toggle;      /* the player's choice: A starts turning on one press and stops on the next */
    int slow;        /* and slow aim: a press moves the pick LOCK_SLOW_AIM_STEP */
    unsigned long steps;
};

/* What a step did, for the game to tell. */
enum lock_event {
    LOCK_NOTHING,
    LOCK_OPENED,  /* the lock opened in this step: once a lock */
    LOCK_NEXT     /* the open lock gave way to the next one, shut */
};

/* The first lock, shut, the pick at LOCK_AIM_START, held while A is. */
void lock_start(struct lock *lock);

/* The spot of the n-th lock: spread over the top half by the golden ratio,
 * so that no two in a row are close. */
double lock_spot(unsigned n);

/* Moves the pick by `steps` aim steps (LOCK_AIM_STEP each, or
 * LOCK_SLOW_AIM_STEP with slow aim), negative to the left; never past
 * LOCK_AIM_LOW or LOCK_AIM_HIGH. A stick moves it by a fraction a step. */
void lock_aim(struct lock *lock, double steps);

/* A pressed (down = 1) or let go (0). Held, the lock turns while A is
 * down; with toggle, from one press to the next. An open lock takes no
 * press: the next lock turns only for a press made once it is there, never
 * for one still held from before. */
void lock_press(struct lock *lock, int down);

/* The game lost the player's attention (its window lost focus, the pad
 * went): the lock is let go as if A were, and only a new press turns it. */
void lock_let_go(struct lock *lock);

/* The player's choices, toggle and slow aim. Changing them lets the lock go. */
void lock_choose(struct lock *lock, int toggle, int slow);

/* One step of LOCK_STEP seconds. */
enum lock_event lock_step(struct lock *lock);

/* How far the lock can turn with the pick where it is. */
double lock_most(const struct lock *lock);

/* Pressed as far as it goes, short of open: the dial shakes. */
int lock_forced(const struct lock *lock);

/* What the picture says, in the game's language. */
struct lock_words {
    const char *title, *open, *toggle, *slow;
};

extern const struct lock_words LOCK_ENGLISH, LOCK_SPANISH;

/* The words for a language: `own`, the game's own choice, when it makes
 * one; else `console`, the console's language ("en" or "es", NULL from a
 * console that does not tell it); else English. "es" is Spanish and any
 * other value English. */
const struct lock_words *lock_words_for(const char *own, const char *console);

/* The picture: LOCK_WIDTH x LOCK_HEIGHT bytes, row by row, 0 dark to 255
 * full, each a multiple of 17 (the panel's sixteen levels). It shows how far
 * the lock turns, never where its spot is. */
void lock_draw(const struct lock *lock, const struct lock_words *words, uint8_t *picture);

#endif
