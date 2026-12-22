/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * The terminal's rules, tried without a screen or a panel. Each expected
 * value is worked out here, letter by letter or from the constants of
 * terminal.h. */
#include <stdio.h>
#include <string.h>

#include "draw.h"
#include "terminal.h"

static int failures = 0;

#define CHECK(what)                                                    \
    do {                                                               \
        if (!(what)) {                                                 \
            printf("FAILED %s:%d: %s\n", __FILE__, __LINE__, #what);   \
            failures++;                                                \
        }                                                              \
    } while (0)

/* Against "clave": carta has its c in place (1); plano its l and a (2);
 * cable its c and e (2); llave its l, a, v and e (4); clase its c, l, a and
 * e (4); suave its a, v and e (3); clave all five; calle its c and e (2).
 * Against "lunar": solar and polar their a and r (2); lucky its l and u
 * (2); cigar its a and r (2); sonar its n, a and r (3); laser its l and r
 * (2); lunch its l, u and n (3). */
static void a_guess_scores_the_letters_in_place(void)
{
    const int spanish[] = {1, 2, 2, 4, 4, 3, 5, 2}, english[] = {2, 2, 2, 2, 3, 2, 5, 3};
    for (int n = 0; n < TERMINAL_WORDS; n++) {
        CHECK(terminal_likeness(TERMINAL_SPANISH.words[n], "clave") == spanish[n]);
        CHECK(terminal_likeness(TERMINAL_ENGLISH.words[n], "lunar") == english[n]);
    }
    CHECK(terminal_problem(&TERMINAL_SPANISH) == NULL);
    CHECK(terminal_problem(&TERMINAL_ENGLISH) == NULL);
}

/* The words stand in two columns of four, counted down the first: carta
 * plano cable llave, then clase suave clave calle. From carta, right is
 * clase; left and down twice, cable; down, llave; right and up, clave. */
static void a_round_won_on_the_last_try(void)
{
    struct terminal terminal;
    CHECK(terminal_start(&terminal, &TERMINAL_SPANISH) == 0);
    CHECK(terminal.key == 6 && terminal.chosen == 0);
    terminal_move(&terminal, 1, 0);
    CHECK(terminal.chosen == 4 && terminal_guess(&terminal) == TERMINAL_WRONG && terminal_tries_left(&terminal) == 3);
    CHECK(terminal_guess(&terminal) == TERMINAL_AGAIN && terminal_tries_left(&terminal) == 3);
    terminal_move(&terminal, -1, 0);
    terminal_move(&terminal, 0, 1);
    terminal_move(&terminal, 0, 1);
    CHECK(terminal.chosen == 2 && terminal_guess(&terminal) == TERMINAL_WRONG && terminal_tries_left(&terminal) == 2);
    terminal_move(&terminal, 0, 1);
    CHECK(terminal.chosen == 3 && terminal_guess(&terminal) == TERMINAL_WRONG && terminal_tries_left(&terminal) == 1);
    terminal_move(&terminal, 1, 0);
    terminal_move(&terminal, 0, -1);
    CHECK(terminal.chosen == 6 && terminal_guess(&terminal) == TERMINAL_RIGHT && terminal_tries_left(&terminal) == 0);
    CHECK(terminal.state == TERMINAL_GRANTED && terminal.ended_at == 1);
    CHECK(terminal_guess(&terminal) == TERMINAL_IGNORED);
}

/* Four different wrong words lock it: carta, plano, cable, llave. After
 * that nothing is taken: no guess, no move. */
static void four_wrong_words_lock_it(void)
{
    struct terminal terminal;
    terminal_start(&terminal, &TERMINAL_SPANISH);
    for (int n = 0; n < 3; n++) {
        CHECK(terminal_guess(&terminal) == TERMINAL_WRONG);
        terminal_move(&terminal, 0, 1);
    }
    CHECK(terminal.chosen == 3 && terminal_guess(&terminal) == TERMINAL_LAST);
    CHECK(terminal.state == TERMINAL_LOCKED && terminal_tries_left(&terminal) == 0);
    terminal_move(&terminal, 1, 1);
    CHECK(terminal.chosen == 3 && terminal_guess(&terminal) == TERMINAL_IGNORED);
}

/* Up and down go round a column; left and right keep the row and stop at
 * the sides. */
static void the_choice_goes_round_a_column(void)
{
    struct terminal terminal;
    terminal_start(&terminal, &TERMINAL_ENGLISH);
    terminal_move(&terminal, 0, -1);
    CHECK(terminal.chosen == 3);
    terminal_move(&terminal, 0, 1);
    CHECK(terminal.chosen == 0);
    terminal_move(&terminal, -1, 0);
    CHECK(terminal.chosen == 0);
    terminal_move(&terminal, 1, 0);
    terminal_move(&terminal, 1, 0);
    CHECK(terminal.chosen == 4);
    terminal_move(&terminal, 0, -1);
    CHECK(terminal.chosen == 7);
}

/* A round's end shows for 156 steps; the next round begins in the 157th
 * after the step it ended in (a guess between two steps belongs to the
 * next, so 158 steps on from the guess), with the password five words on: from clave
 * (6), llave (3), then carta (0), suave (5), cable (2), calle (7), clase
 * (4), plano (1) and clave again: each word once in eight rounds. */
static void the_next_round_has_another_password(void)
{
    const int keys[] = {3, 0, 5, 2, 7, 4, 1, 6};
    struct terminal terminal;
    terminal_start(&terminal, &TERMINAL_SPANISH);
    for (int round = 0; round < 8; round++) {
        terminal.chosen = terminal.key; /* straight to it */
        CHECK(terminal_guess(&terminal) == TERMINAL_RIGHT);
        unsigned long ended = terminal.ended_at;
        int began_at = 0;
        for (int n = 0; n < TERMINAL_SHOW_STEPS + 2; n++)
            if (terminal_step(&terminal))
                began_at = (int)terminal.steps;
        CHECK(began_at == (int)ended + 157);
        CHECK(terminal.key == keys[round] && terminal.tries == 0 && terminal.state == TERMINAL_PLAYING);
    }
}

/* Words that cannot be played are refused, with the reason. */
static void words_that_cannot_be_played_are_refused(void)
{
    struct terminal_words words = TERMINAL_SPANISH;
    struct terminal terminal;
    words.words[3] = "carta";
    CHECK(strcmp(terminal_problem(&words), "a word appears twice") == 0);
    words.words[3] = "llaves";
    CHECK(strcmp(terminal_problem(&words), "the words differ in length") == 0);
    words = TERMINAL_SPANISH;
    words.key = "nuevo";
    CHECK(strcmp(terminal_problem(&words), "the key is not among the words") == 0);
    words = TERMINAL_SPANISH;
    words.words[0] = "Carta";
    CHECK(strcmp(terminal_problem(&words), "a word has a letter other than a to z") == 0);
    words.words[0] = NULL;
    CHECK(strcmp(terminal_problem(&words), "fewer than eight words") == 0);
    words = TERMINAL_SPANISH;
    words.title = "¡terminal!";
    CHECK(strcmp(terminal_problem(&words), "a text has a letter the terminal cannot write") == 0);
    const struct terminal_words long_ones = {"t", "t", "t", "t",
        {"aaaaaaaaaa", "bbbbbbbbbb", "cccccccccc", "dddddddddd", "eeeeeeeeee", "ffffffffff", "gggggggggg", "hhhhhhhhhh"},
        "aaaaaaaaaa"};
    CHECK(strcmp(terminal_problem(&long_ones), "the words are empty, or too long for their column") == 0);
    CHECK(terminal_start(&terminal, &long_ones) == -1);
}

/* The picture. The first word, carta, stands in the first column (its
 * middle at x = 30) and row (y = 21): five letters of five dots with a dot
 * between, 29 wide, so it starts at x = 30 - 14.5, rounded to 16, and its
 * top at 21 - 3.5, rounded to 18; its c's top stroke is the third row,
 * dots 1 to 4: pixel (17, 20) is in it. Chosen, the word is a block from
 * 30 - 17.5 (13) to 47 and from 15 to 26, the word cut out. */
static void the_picture_shows_the_choice_and_what_was_tried(void)
{
    static uint8_t picture[PICTURE_WIDTH * PICTURE_HEIGHT];
    struct terminal terminal;
    terminal_start(&terminal, &TERMINAL_SPANISH);
    terminal_draw(&terminal, picture);
    CHECK(picture[15 * PICTURE_WIDTH + 13] == 15 * 17 && picture[26 * PICTURE_WIDTH + 47] == 15 * 17);
    CHECK(picture[20 * PICTURE_WIDTH + 17] == 0 && picture[14 * PICTURE_WIDTH + 13] == 0);
    terminal_guess(&terminal);
    terminal_move(&terminal, 0, 1);
    terminal_draw(&terminal, picture);
    CHECK(picture[20 * PICTURE_WIDTH + 17] == 5 * 17 && picture[15 * PICTURE_WIDTH + 13] == 0);
    int off_level = 0;
    for (size_t n = 0; n < sizeof picture; n++)
        off_level += picture[n] % 17 != 0;
    CHECK(off_level == 0);
    /* Once more than 21 steps have passed since the step the round ended
     * in, the end alone: the squares of the tries (x 228 to 251, y 3 to 8)
     * are gone. */
    terminal.chosen = terminal.key;
    terminal_guess(&terminal);
    for (int n = 0; n < TERMINAL_BLINK_STEPS + 2; n++)
        terminal_step(&terminal);
    terminal_draw(&terminal, picture);
    CHECK(picture[3 * PICTURE_WIDTH + 228] == 0);
    int lit = 0;
    for (size_t n = 0; n < sizeof picture; n++)
        lit += picture[n] != 0;
    CHECK(lit > 0);
}

/* The game's own choice first, then the console's language, then English. */
static void the_language_is_the_game_s_then_the_console_s(void)
{
    CHECK(terminal_words_for(NULL, NULL) == &TERMINAL_ENGLISH); /* a console that does not tell it */
    CHECK(terminal_words_for(NULL, "es") == &TERMINAL_SPANISH);
    CHECK(terminal_words_for(NULL, "en") == &TERMINAL_ENGLISH);
    CHECK(terminal_words_for("", "es") == &TERMINAL_SPANISH); /* an empty choice is none */
    CHECK(terminal_words_for("en", "es") == &TERMINAL_ENGLISH);
    CHECK(terminal_words_for("es", NULL) == &TERMINAL_SPANISH);
    CHECK(terminal_words_for(NULL, "fr") == &TERMINAL_ENGLISH); /* a language it has no words for */
}

int main(void)
{
    a_guess_scores_the_letters_in_place();
    a_round_won_on_the_last_try();
    four_wrong_words_lock_it();
    the_choice_goes_round_a_column();
    the_next_round_has_another_password();
    words_that_cannot_be_played_are_refused();
    the_picture_shows_the_choice_and_what_was_tried();
    the_language_is_the_game_s_then_the_console_s();
    printf(failures ? "terminal: %d check(s) failed\n" : "terminal: all checks passed\n", failures);
    return failures ? 1 : 0;
}
