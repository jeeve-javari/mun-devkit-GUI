/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 */
#include "terminal.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "draw.h"

const struct terminal_words TERMINAL_ENGLISH = {
    "3mb1 terminal", "tries", "access granted", "locked out",
    {"solar", "lucky", "cigar", "polar", "sonar", "laser", "lunar", "lunch"}, "lunar"};
const struct terminal_words TERMINAL_SPANISH = {
    "terminal de 3mb1", "intentos", "acceso concedido", "bloqueada",
    {"carta", "plano", "cable", "llave", "clase", "suave", "clave", "calle"}, "clave"};

const struct terminal_words *terminal_words_for(const char *own, const char *console)
{
    const char *language = own && *own ? own : console;
    return language && strcmp(language, "es") == 0 ? &TERMINAL_SPANISH : &TERMINAL_ENGLISH;
}

int terminal_likeness(const char *guess, const char *key)
{
    int same = 0;
    for (; *guess && *key; guess++, key++)
        same += *guess == *key;
    return same;
}

static const char *texts_problem(const struct terminal_words *words)
{
    const char *texts[] = {words->title, words->tries, words->granted, words->locked, words->key};
    for (size_t n = 0; n < sizeof texts / sizeof texts[0]; n++) {
        if (!texts[n])
            return "a text is missing";
        if (!text_known(texts[n]))
            return "a text has a letter the terminal cannot write";
    }
    return NULL;
}

/* What is wrong with the n-th word, given the ones before it. */
static const char *word_problem(const struct terminal_words *words, int n)
{
    const char *word = words->words[n];
    if (!word)
        return "fewer than eight words";
    for (const char *letter = word; *letter; letter++)
        if (*letter < 'a' || *letter > 'z')
            return "a word has a letter other than a to z";
    if (strlen(word) != strlen(words->key))
        return "the words differ in length";
    for (int before = 0; before < n; before++)
        if (strcmp(words->words[before], word) == 0)
            return "a word appears twice";
    return NULL;
}

const char *terminal_problem(const struct terminal_words *words)
{
    const char *problem = texts_problem(words);
    int has_key = 0;
    for (int n = 0; !problem && n < TERMINAL_WORDS; n++) {
        problem = word_problem(words, n);
        has_key = has_key || (!problem && strcmp(words->words[n], words->key) == 0);
    }
    if (problem)
        return problem;
    if (strlen(words->key) < 1 || strlen(words->key) > TERMINAL_LONGEST)
        return "the words are empty, or too long for their column";
    return has_key ? NULL : "the key is not among the words";
}

int terminal_start(struct terminal *terminal, const struct terminal_words *words)
{
    *terminal = (struct terminal){0};
    terminal->words = words;
    if (terminal_problem(words))
        return -1;
    for (int n = 0; n < TERMINAL_WORDS; n++)
        if (strcmp(words->words[n], words->key) == 0)
            terminal->key = n;
    return 0;
}

void terminal_move(struct terminal *terminal, int across, int down)
{
    if (terminal->state != TERMINAL_PLAYING)
        return;
    int column = terminal->chosen / TERMINAL_ROWS + across;
    int row = terminal->chosen % TERMINAL_ROWS + down % TERMINAL_ROWS;
    column = column < 0 ? 0 : column > 1 ? 1 : column;
    terminal->chosen = column * TERMINAL_ROWS + (row + TERMINAL_ROWS) % TERMINAL_ROWS;
}

int terminal_tries_left(const struct terminal *terminal)
{
    return TERMINAL_TRIES - terminal->tries;
}

enum terminal_answer terminal_guess(struct terminal *terminal)
{
    if (terminal->state != TERMINAL_PLAYING)
        return TERMINAL_IGNORED;
    for (int n = 0; n < terminal->tries; n++)
        if (terminal->tried[n] == terminal->chosen)
            return TERMINAL_AGAIN;
    terminal->tried[terminal->tries++] = terminal->chosen;
    /* A guess comes between two steps, and belongs to the next one. */
    if (terminal->chosen == terminal->key || terminal->tries == TERMINAL_TRIES)
        terminal->ended_at = terminal->steps + 1;
    if (terminal->chosen == terminal->key) {
        terminal->state = TERMINAL_GRANTED;
        return TERMINAL_RIGHT;
    }
    if (terminal->tries < TERMINAL_TRIES)
        return TERMINAL_WRONG;
    terminal->state = TERMINAL_LOCKED;
    return TERMINAL_LAST;
}

int terminal_step(struct terminal *terminal)
{
    terminal->steps++;
    if (terminal->state == TERMINAL_PLAYING || terminal->steps - terminal->ended_at <= TERMINAL_SHOW_STEPS)
        return 0;
    terminal->round++;
    terminal->key = (terminal->key + TERMINAL_NEXT_KEY) % TERMINAL_WORDS;
    terminal->tries = 0;
    terminal->state = TERMINAL_PLAYING;
    return 1;
}

/* ---- the picture ---- */

static const int COLUMN[2] = {30, 92}; /* where the words' middles are */
static const int RULE = 124;           /* the dotted line between the words and the log */
static const int LOG = 132;

static int row_y(int row)
{
    return 21 + 11 * row;
}

static void text_centred(uint8_t *picture, const char *text, struct point middle, int scale, int grey)
{
    draw_text(picture, text, (struct point){middle.x - text_width(text, scale) / 2.0, middle.y}, scale, grey);
}

/* The terminal's name, and the tries left as squares. */
static void header(uint8_t *picture, const struct terminal *terminal)
{
    const int squares = TERMINAL_WIDTH - 4 - TERMINAL_TRIES * 6;
    draw_text(picture, terminal->words->title, (struct point){6, 6}, 1, 12);
    const char *tries = terminal->words->tries;
    draw_text(picture, tries, (struct point){squares - 4 - text_width(tries, 1), 6}, 1, 9);
    for (int n = 0; n < TERMINAL_TRIES; n++)
        draw_box(picture, (struct box){squares + n * 6, 3, 4, 6}, n < terminal_tries_left(terminal) ? 12 : 4);
}

static int was_tried(const struct terminal *terminal, int word)
{
    for (int n = 0; n < terminal->tries; n++)
        if (terminal->tried[n] == word)
            return 1;
    return 0;
}

/* The words: the chosen one lit as a block with the word cut out of it
 * (unless `chosen` is -1), the ones tried dimmed; and the log of guesses. */
static void grid(uint8_t *picture, const struct terminal *terminal, int chosen)
{
    for (int n = 0; n < TERMINAL_WORDS; n++) {
        const char *word = terminal->words->words[n];
        struct point middle = {COLUMN[n / TERMINAL_ROWS], row_y(n % TERMINAL_ROWS)};
        double half = text_width(word, 1) / 2.0 + 3.0;
        if (n == chosen)
            draw_box(picture, (struct box){(int)lround(middle.x - half), (int)middle.y - 6, (int)lround(2.0 * half), 12}, 15);
        text_centred(picture, word, middle, 1, n == chosen ? 0 : was_tried(terminal, n) ? 5 : 12);
    }
    for (int y = 14; y < 61; y += 2)
        draw_box(picture, (struct box){RULE, y, 1, 1}, 5);
    for (int n = 0; n < terminal->tries; n++) {
        char line[TERMINAL_LONGEST + 16];
        const char *word = terminal->words->words[terminal->tried[n]];
        snprintf(line, sizeof line, "%s %d/%d", word, terminal_likeness(word, terminal->words->words[terminal->key]),
                 (int)strlen(word));
        draw_text(picture, line, (struct point){LOG, row_y(n)}, 1, 12);
    }
}

void terminal_draw(const struct terminal *terminal, uint8_t *picture)
{
    unsigned long since = terminal->steps > terminal->ended_at ? terminal->steps - terminal->ended_at : 0;
    draw_clear(picture);
    if (terminal->state != TERMINAL_PLAYING && since > TERMINAL_BLINK_STEPS) {
        int granted = terminal->state == TERMINAL_GRANTED;
        char key[TERMINAL_LONGEST + 3];
        text_centred(picture, granted ? terminal->words->granted : terminal->words->locked,
                     (struct point){TERMINAL_WIDTH / 2, 26}, 2, 15);
        snprintf(key, sizeof key, "> %s", terminal->words->words[terminal->key]);
        if (granted)
            text_centred(picture, key, (struct point){TERMINAL_WIDTH / 2, 46}, 1, 9);
        return;
    }
    /* As the round ends the chosen word blinks, eight times a second. */
    int hidden = terminal->state != TERMINAL_PLAYING && (terminal->steps * 8 / TERMINAL_STEPS_A_SECOND) % 2 == 1;
    header(picture, terminal);
    grid(picture, terminal, hidden ? -1 : terminal->chosen);
}
