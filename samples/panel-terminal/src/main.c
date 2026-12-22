/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * MUN Panel Terminal: a locked terminal on the console's front display
 * (experimental). Eight words, one of them the password: each guess is
 * answered with how many of its letters stand in the right place, and four
 * different wrong guesses lock it. In Spanish its password is "clave".
 *
 * It shows a scene a player reads and answers:
 *   - the terminal (terminal.c) knows nothing of screens or pads, and the
 *     outcome of each guess is decided there, once;
 *   - the same picture goes to the panel and, enlarged, to the main screen;
 *   - the words are the game's data: a list in each language, refused with
 *     the reason when they cannot be played;
 *   - a panel that goes during play is said once, and the game goes on:
 *     the main screen shows everything the panel did.
 *
 * Controls: the arrow keys or the pad's D-pad move the choice (up and down
 * round a column, left and right across); A (the south button), Space or
 * Return tries the word; B or Escape leaves.
 *
 * For automated checks, variables a console never sets:
 *   MUN_TERMINAL_HEADLESS=1  no window and no clock: the steps run one after
 *                            another, and the panel gets a picture every
 *                            thirty steps;
 *   MUN_TERMINAL_STEPS=N     leave after N steps;
 *   MUN_TERMINAL_INPUT="1:r,2:a"
 *                            what the player does, and at which step
 *                            (counted from 1): u, d, l and r move, a tries
 *                            the word, p waits, five seconds at most, until
 *                            the console has taken the panel away (a check
 *                            whose panel goes once the game is ready); a
 *                            count after the letter does it that many times;
 *   MUN_TERMINAL_WINDOW=WxH  a window of that size instead of the whole
 *                            screen, for a look on a desktop.
 * Without a window, every picture drawn is also told by a digest (FNV-1a):
 * the picture the main screen would show, for a check to compare.
 *
 * It plays in the console's language, MUN_LANGUAGE ("es" or "en"; English
 * from a console that does not tell it); MUN_TERMINAL_LANGUAGE=es or en
 * chooses instead, for a check. It creates the file named in
 * MUN_SIM_READY_FILE, if the simulator set it, once its first picture is
 * drawn.
 *
 * Exit codes: 0 after leaving as asked; 2 no window or no OpenGL; 3 words
 * that cannot be played.
 */
#include <SDL.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mun_display.h"
#include "screen.h"
#include "terminal.h"

enum {
    PANEL_EVERY_STEPS = 2, /* thirty pictures a second */
    PANEL_EXPIRY_MS = 1000
};

struct game {
    struct terminal terminal;
    mun_display *panel;
    int panel_up;     /* the panel answered at the start and has not gone since */
    uint8_t *picture; /* the last picture drawn */
    int quit;
    unsigned solved, locked, handed, dropped;
    const char *script; /* MUN_TERMINAL_INPUT, read as the steps come */
};

/* Tries the chosen word, and tells what it got. */
static void guess(struct game *game)
{
    struct terminal *terminal = &game->terminal;
    const char *word = terminal->words->words[terminal->chosen];
    const char *key = terminal->words->words[terminal->key];
    unsigned long at = terminal->steps + 1;
    switch (terminal_guess(terminal)) {
    case TERMINAL_AGAIN:
        printf("panel-terminal: %s again at step %lu, no try spent, %d left\n", word, at, terminal_tries_left(terminal));
        break;
    case TERMINAL_WRONG:
        printf("panel-terminal: %s %d/%d at step %lu, %d left\n", word, terminal_likeness(word, key), (int)strlen(word), at,
               terminal_tries_left(terminal));
        break;
    case TERMINAL_RIGHT:
    case TERMINAL_LAST: {
        int right = terminal->state == TERMINAL_GRANTED;
        game->solved += right;
        game->locked += !right;
        printf("panel-terminal: %s %d/%d at step %lu: round %u %s\n", word, terminal_likeness(word, key), (int)strlen(word), at,
               terminal->round + 1, right ? "solved" : "locked");
        break;
    }
    default: break; /* the round is over */
    }
}

/* Hands the picture to the panel. A panel that goes is said once; the game
 * goes on, its main screen showing everything as before. */
static mun_status to_the_panel(struct game *game, const uint8_t *picture, unsigned long at)
{
    mun_status status = mun_display_show(game->panel, picture, PANEL_EXPIRY_MS);
    game->handed += status == MUN_OK;
    game->dropped += status == MUN_BUSY;
    if (status == MUN_UNAVAILABLE && game->panel_up) {
        game->panel_up = 0;
        printf("panel-terminal: the front display went at step %lu; the main screen has it all\n", at);
    }
    return status;
}

/* 'p' in a check: waits, five seconds at most, until the console has taken
 * the panel away, handing it meanwhile the picture it already has. */
static void panel_taken(struct game *game, unsigned long at)
{
    for (int tries = 0; game->panel_up && tries < 500; tries++)
        if (to_the_panel(game, game->picture, at) != MUN_UNAVAILABLE)
            SDL_Delay(10);
}

/* One thing the player does, by its letter in MUN_TERMINAL_INPUT. */
static void act(struct game *game, char what)
{
    switch (what) {
    case 'u': terminal_move(&game->terminal, 0, -1); break;
    case 'd': terminal_move(&game->terminal, 0, 1); break;
    case 'l': terminal_move(&game->terminal, -1, 0); break;
    case 'r': terminal_move(&game->terminal, 1, 0); break;
    case 'a': guess(game); break;
    case 'p': panel_taken(game, game->terminal.steps + 1); break;
    default: break;
    }
}

/* What MUN_TERMINAL_INPUT says for this step: "1:r,2:a,4:d2". */
static void scripted(struct game *game, unsigned long next)
{
    while (game->script && *game->script) {
        char *end = NULL, *after = NULL;
        unsigned long at = strtoul(game->script, &end, 10);
        if (end == game->script || *end != ':' || !end[1]) {
            game->script = NULL; /* not understood: the rest is not read */
            return;
        }
        if (at > next)
            return;
        unsigned long times = strtoul(end + 2, &after, 10);
        if (after == end + 2)
            times = 1;
        for (unsigned long n = 0; at == next && n < times && n < 1000; n++)
            act(game, end[1]);
        game->script = *after == ',' ? after + 1 : after;
    }
}

static void step(struct game *game)
{
    scripted(game, game->terminal.steps + 1);
    if (terminal_step(&game->terminal))
        printf("panel-terminal: round %u at step %lu\n", game->terminal.round + 1, game->terminal.steps);
}

/* FNV-1a, 32 bits. */
static uint32_t digest(const uint8_t *bytes, size_t count)
{
    uint32_t hash = 2166136261u;
    for (size_t n = 0; n < count; n++)
        hash = (hash ^ bytes[n]) * 16777619u;
    return hash;
}

static void key(struct game *game, const SDL_KeyboardEvent *key)
{
    switch (key->keysym.sym) {
    case SDLK_UP: act(game, 'u'); break; /* held, the choice goes on moving */
    case SDLK_DOWN: act(game, 'd'); break;
    case SDLK_LEFT: act(game, 'l'); break;
    case SDLK_RIGHT: act(game, 'r'); break;
    case SDLK_SPACE:
    case SDLK_RETURN:
        if (!key->repeat) /* a key held down is one guess */
            act(game, 'a');
        break;
    case SDLK_ESCAPE: game->quit = 1; break;
    default: break;
    }
}

static void button(struct game *game, Uint8 which)
{
    switch (which) {
    case SDL_CONTROLLER_BUTTON_DPAD_UP: act(game, 'u'); break;
    case SDL_CONTROLLER_BUTTON_DPAD_DOWN: act(game, 'd'); break;
    case SDL_CONTROLLER_BUTTON_DPAD_LEFT: act(game, 'l'); break;
    case SDL_CONTROLLER_BUTTON_DPAD_RIGHT: act(game, 'r'); break;
    case SDL_CONTROLLER_BUTTON_A: act(game, 'a'); break;
    case SDL_CONTROLLER_BUTTON_B: game->quit = 1; break;
    default: break;
    }
}

static void handle(struct game *game, const SDL_Event *event, SDL_GameController **controller)
{
    switch (event->type) {
    case SDL_QUIT: game->quit = 1; break; /* the window was closed, or the console asked the game to end */
    case SDL_KEYDOWN: key(game, &event->key); break;
    case SDL_CONTROLLERBUTTONDOWN: button(game, event->cbutton.button); break; /* sent once a press */
    case SDL_CONTROLLERDEVICEADDED:
        if (!*controller)
            *controller = SDL_GameControllerOpen(event->cdevice.which);
        break;
    default: break;
    }
}

/* No window and no clock: the steps one after another. */
static void play_headless(struct game *game, unsigned long last_step, uint8_t *picture)
{
    while (!last_step || game->terminal.steps < last_step) {
        step(game);
        if (game->terminal.steps % 30 == 0) {
            terminal_draw(&game->terminal, picture);
            printf("panel-terminal: step %lu drawn, %08" PRIx32 "\n", game->terminal.steps,
                   digest(picture, TERMINAL_WIDTH * TERMINAL_HEIGHT));
            to_the_panel(game, picture, game->terminal.steps);
            if (game->terminal.steps == 30)
                screen_say_ready();
        }
    }
}

static int play(struct game *game, unsigned long last_step, uint8_t *picture)
{
    struct screen screen;
    if (screen_open(&screen, "MUN Panel Terminal", getenv("MUN_TERMINAL_WINDOW")) != 0)
        return 2;
    SDL_GameController *controller = NULL;
    Uint64 frequency = SDL_GetPerformanceFrequency(), before = SDL_GetPerformanceCounter();
    double owed = 0.0; /* seconds of the game not yet played */
    int shown = 0;
    while (!game->quit && (!last_step || game->terminal.steps < last_step)) {
        SDL_Event event;
        while (SDL_PollEvent(&event))
            handle(game, &event, &controller);
        Uint64 now = SDL_GetPerformanceCounter();
        owed += (double)(now - before) / (double)frequency;
        before = now;
        if (owed > 0.25)
            owed = 0.25; /* after a long stall the game goes on from here; it does not rush to catch up */
        while (owed >= 1.0 / TERMINAL_STEPS_A_SECOND) {
            step(game);
            owed -= 1.0 / TERMINAL_STEPS_A_SECOND;
            if (game->terminal.steps % PANEL_EVERY_STEPS == 0) {
                terminal_draw(&game->terminal, picture);
                to_the_panel(game, picture, game->terminal.steps);
            }
        }
        terminal_draw(&game->terminal, picture);
        screen_show(&screen, picture);
        if (!shown++)
            screen_say_ready();
    }
    if (controller)
        SDL_GameControllerClose(controller);
    screen_close(&screen);
    return 0;
}

int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    static uint8_t picture[TERMINAL_WIDTH * TERMINAL_HEIGHT];
    const char *headless = getenv("MUN_TERMINAL_HEADLESS"), *limit = getenv("MUN_TERMINAL_STEPS");
    const struct terminal_words *words = terminal_words_for(getenv("MUN_TERMINAL_LANGUAGE"), getenv("MUN_LANGUAGE"));
    unsigned long last_step = limit ? strtoul(limit, NULL, 10) : 0;
    struct game game;
    memset(&game, 0, sizeof game);
    game.script = getenv("MUN_TERMINAL_INPUT");
    game.picture = picture;
    if (terminal_start(&game.terminal, words) != 0) {
        fprintf(stderr, "panel-terminal: these words cannot be played: %s\n", terminal_problem(words));
        return 3;
    }

    mun_status opened = mun_display_open(&game.panel);
    game.panel_up = opened == MUN_OK || opened == MUN_BUSY;
    printf("panel-terminal: %s\n", opened == MUN_OK ? "the front display is there" : "no front display; the main screen has it all");
    int status = 0;
    if (headless && *headless == '1')
        play_headless(&game, last_step, picture);
    else
        status = play(&game, last_step, picture);
    mun_display_clear(game.panel);
    mun_display_close(game.panel);
    if (status != 0)
        return status;
    printf("panel-terminal: left after %lu steps; %u round(s) solved, %u locked; %u pictures handed to the panel, %u dropped\n",
           game.terminal.steps, game.solved, game.locked, game.handed, game.dropped);
    return 0;
}
