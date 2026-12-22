/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * The terminal itself: eight words, one of them the password. Each guess
 * is answered with how many of its letters stand in the right place, and
 * four different wrong guesses lock it. No screen, no panel, no clock and
 * no input device in here, so that it plays the same wherever it is
 * shown, and can be tried by a test.
 *
 * Time moves in steps of a sixtieth of a second (terminal_step); a round's
 * end shows for a moment before the next round, with another password.
 */
#ifndef TERMINAL_H
#define TERMINAL_H

#include <stdint.h>

#define TERMINAL_WIDTH 256
#define TERMINAL_HEIGHT 64
#define TERMINAL_STEPS_A_SECOND 60
#define TERMINAL_WORDS 8        /* two columns of four, counted down the first and then the second */
#define TERMINAL_ROWS 4
#define TERMINAL_TRIES 4        /* different wrong words before it locks */
#define TERMINAL_LONGEST 9      /* letters a word may have and still fit its column */
#define TERMINAL_BLINK_STEPS 21 /* once a round ends, the chosen word blinks for 0.35 s, */
#define TERMINAL_SHOW_STEPS 156 /* and the end shows until 2.6 s after it, before the next round */
#define TERMINAL_NEXT_KEY 5     /* the next password is five words on: all eight come before one comes back */

/* What the terminal says and the words it plays with, in one language. */
struct terminal_words {
    const char *title, *tries, *granted, *locked;
    const char *words[TERMINAL_WORDS];
    const char *key; /* the first round's password: one of the words */
};

extern const struct terminal_words TERMINAL_ENGLISH, TERMINAL_SPANISH;

/* The words for a language: `own`, the game's own choice, when it makes
 * one; else `console`, the console's language ("en" or "es", NULL from a
 * console that does not tell it); else English. "es" is Spanish and any
 * other value English. */
const struct terminal_words *terminal_words_for(const char *own, const char *console);

enum terminal_state { TERMINAL_PLAYING, TERMINAL_GRANTED, TERMINAL_LOCKED };

struct terminal {
    const struct terminal_words *words;
    int key;                   /* the password, as an index into words->words */
    int chosen;                /* the word the player is on */
    int tried[TERMINAL_TRIES]; /* the different words tried this round, in order */
    int tries;
    enum terminal_state state;
    unsigned long ended_at;    /* the step in which the round ended */
    unsigned round;
    unsigned long steps;
};

/* What a guess did, for the game to tell: a round ends once, with
 * TERMINAL_RIGHT or TERMINAL_LAST. */
enum terminal_answer {
    TERMINAL_IGNORED, /* the round is over: the next one has not begun */
    TERMINAL_AGAIN,   /* a word already tried: answered again, and no try spent */
    TERMINAL_WRONG,   /* a try spent, and tries left */
    TERMINAL_RIGHT,   /* the password, on whichever try: access granted */
    TERMINAL_LAST     /* the last try, wrong: locked out */
};

/* How many letters `guess` has in the same place as `key`. */
int terminal_likeness(const char *guess, const char *key);

/* What is wrong with a set of words for the terminal, or NULL: eight
 * different words of one length, of 1 to TERMINAL_LONGEST letters a to z,
 * the key among them, and every text one the letters of draw.h can write. */
const char *terminal_problem(const struct terminal_words *words);

/* The first round, on the first word. 0, or -1 for words that
 * terminal_problem refuses. */
int terminal_start(struct terminal *terminal, const struct terminal_words *words);

/* Moves the choice: across to the other column at the same row, down (or
 * up, negative) round the column. Nothing moves once the round is over. */
void terminal_move(struct terminal *terminal, int across, int down);

/* Tries the chosen word. */
enum terminal_answer terminal_guess(struct terminal *terminal);

int terminal_tries_left(const struct terminal *terminal);

/* One step of a sixtieth of a second. 1 in the step a new round begins. */
int terminal_step(struct terminal *terminal);

/* The picture: TERMINAL_WIDTH x TERMINAL_HEIGHT bytes, row by row, 0 dark
 * to 255 full, each a multiple of 17 (the panel's sixteen levels). */
void terminal_draw(const struct terminal *terminal, uint8_t *picture);

#endif
