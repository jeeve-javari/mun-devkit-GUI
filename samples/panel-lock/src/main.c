/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * MUN Panel Lock: a lock to pick on the console's front display
 * (experimental). The pick is aimed round the lock's face; held down, A
 * turns the lock, all the way only with the pick on its spot. Once open, the
 * next lock comes, with another spot.
 *
 * It shows how a game takes the player's input for a scene on the panel
 * without depending on the panel:
 *   - the lock (lock.c) knows nothing of screens or pads. It moves in steps
 *     of a sixtieth of a second, and when it opens is decided there;
 *   - the same picture goes to the panel and, enlarged, to the main screen;
 *   - a game that loses the player (its window loses focus, the pad goes)
 *     lets the lock go: it never opens for a press nobody is making;
 *   - a panel that goes during play is said once, and the game goes on:
 *     the main screen shows everything the panel did;
 *   - the player can turn with a press instead of a hold, and aim slower.
 *
 * Controls: left and right (the arrow keys, the pad's D-pad or its left
 * stick) aim the pick; A (the south button), Space or Return held turns the
 * lock, and let go it turns back; X or T makes A start and stop the turn on
 * a press instead; Y or S aims slower; B or Escape leaves.
 *
 * For automated checks, variables a console never sets:
 *   MUN_LOCK_HEADLESS=1   no window and no clock: the steps run one after
 *                         another, and the panel gets a picture every
 *                         thirty steps;
 *   MUN_LOCK_STEPS=N      leave after N steps;
 *   MUN_LOCK_INPUT="1:r33,2:d"
 *                         what the player does, and at which step (counted
 *                         from 1): r and l aim right and left a step, d and
 *                         u press and let go A, t and s switch toggle and
 *                         slow aim, f is the game losing the player, q
 *                         leaves; p waits, five seconds at most, until the
 *                         console has taken the panel away (a check whose
 *                         panel goes once the game is ready); a count
 *                         after the letter does it that many times;
 *   MUN_LOCK_WINDOW=WxH   a window of that size instead of the whole
 *                         screen, for a look on a desktop.
 * Without a window, every picture drawn is also told by a digest (FNV-1a):
 * the picture the main screen would show, for a check to compare.
 *
 * The picture's words are in the console's language, MUN_LANGUAGE ("es" or
 * "en"; English from a console that does not tell it); MUN_LOCK_LANGUAGE=es
 * or en chooses instead, for a check. It creates the file named in
 * MUN_SIM_READY_FILE, if the simulator set it, once its first picture is
 * drawn.
 *
 * Exit codes: 0 after leaving as asked; 2 no window or no OpenGL.
 */
#include <SDL.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "lock.h"
#include "mun_display.h"
#include "screen.h"

enum {
    PANEL_EVERY_STEPS = 2, /* thirty pictures a second */
    PANEL_EXPIRY_MS = 1000,
    STICK_DEAD_ZONE = 8000, /* of 32767 */
    STICK_AIM_STEPS_A_SECOND = 30 /* tilted all the way, the stick aims 30 steps a second */
};

struct game {
    struct lock lock;
    const struct lock_words *words;
    mun_display *panel;
    int panel_up;        /* the panel answered at the start and has not gone since */
    uint8_t *picture;    /* the last picture drawn */
    int quit;
    unsigned opened, handed, dropped;
    double stick;        /* the left stick's tilt beyond its dead zone, -1 to 1 */
    const char *script;  /* MUN_LOCK_INPUT, read as the steps come */
};

/* Hands the picture to the panel. A panel that goes is said once; the game
 * goes on, its main screen showing everything as before. */
static mun_status to_the_panel(struct game *game, const uint8_t *picture, unsigned long at)
{
    mun_status status = mun_display_show(game->panel, picture, PANEL_EXPIRY_MS);
    game->handed += status == MUN_OK;
    game->dropped += status == MUN_BUSY;
    if (status == MUN_UNAVAILABLE && game->panel_up) {
        game->panel_up = 0;
        printf("panel-lock: the front display went at step %lu; the main screen has it all\n", at);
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

/* One thing the player does, by its letter in MUN_LOCK_INPUT. */
static void act(struct game *game, char what)
{
    struct lock *lock = &game->lock;
    switch (what) {
    case 'r': lock_aim(lock, 1.0); break;
    case 'l': lock_aim(lock, -1.0); break;
    case 'd': lock_press(lock, 1); break;
    case 'u': lock_press(lock, 0); break;
    case 't': lock_choose(lock, !lock->toggle, lock->slow); break;
    case 's': lock_choose(lock, lock->toggle, !lock->slow); break;
    case 'q': game->quit = 1; break;
    case 'p': panel_taken(game, lock->steps + 1); break;
    case 'f':
        lock_let_go(lock);
        game->stick = 0.0;
        printf("panel-lock: the player was lost at step %lu; the lock is let go\n", lock->steps + 1);
        break;
    default: break;
    }
}

/* What MUN_LOCK_INPUT says for this step: "26:d,40:r3". */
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
    scripted(game, game->lock.steps + 1);
    if (game->stick != 0.0)
        lock_aim(&game->lock, game->stick * STICK_AIM_STEPS_A_SECOND * LOCK_STEP);
    switch (lock_step(&game->lock)) {
    case LOCK_OPENED:
        game->opened++;
        printf("panel-lock: lock %u opened at step %lu\n", game->lock.round + 1, game->lock.steps);
        break;
    case LOCK_NEXT: printf("panel-lock: lock %u at step %lu\n", game->lock.round + 1, game->lock.steps); break;
    default: break;
    }
}

/* FNV-1a, 32 bits. */
static uint32_t digest(const uint8_t *bytes, size_t count)
{
    uint32_t hash = 2166136261u;
    for (size_t n = 0; n < count; n++)
        hash = (hash ^ bytes[n]) * 16777619u;
    return hash;
}

/* What a key or a pad's button does, as the letter of act() for its press
 * and for its release (0: nothing). A key held down repeats its press only
 * where `repeats` says so: held, left and right go on aiming, but A is one
 * press however long it is held. */
struct binding {
    int code;
    char press, release;
    int repeats;
};

static const struct binding KEYS[] = {
    {SDLK_SPACE, 'd', 'u', 0}, {SDLK_RETURN, 'd', 'u', 0}, {SDLK_LEFT, 'l', 0, 1}, {SDLK_RIGHT, 'r', 0, 1},
    {SDLK_t, 't', 0, 0},       {SDLK_s, 's', 0, 0},        {SDLK_ESCAPE, 'q', 0, 0},
};

static const struct binding BUTTONS[] = {
    {SDL_CONTROLLER_BUTTON_A, 'd', 'u', 0},         {SDL_CONTROLLER_BUTTON_DPAD_LEFT, 'l', 0, 0},
    {SDL_CONTROLLER_BUTTON_DPAD_RIGHT, 'r', 0, 0}, {SDL_CONTROLLER_BUTTON_X, 't', 0, 0},
    {SDL_CONTROLLER_BUTTON_Y, 's', 0, 0},          {SDL_CONTROLLER_BUTTON_B, 'q', 0, 0},
};

static const struct binding *binding_of(const struct binding *bindings, size_t count, int code)
{
    for (size_t n = 0; n < count; n++)
        if (bindings[n].code == code)
            return &bindings[n];
    return NULL;
}

/* A pad sends each press once; a keyboard repeats a key held down. */
static void bound(struct game *game, const struct binding *binding, int down, int repeat)
{
    char what = !binding || (repeat && !binding->repeats) ? 0 : down ? binding->press : binding->release;
    if (what)
        act(game, what);
}

static void pad(struct game *game, const SDL_Event *event, SDL_GameController **controller)
{
    if (event->type == SDL_CONTROLLERDEVICEADDED && !*controller)
        *controller = SDL_GameControllerOpen(event->cdevice.which);
    else if (event->type == SDL_CONTROLLERDEVICEREMOVED && *controller &&
             event->cdevice.which == SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(*controller))) {
        SDL_GameControllerClose(*controller);
        *controller = NULL;
        act(game, 'f');
    } else if (event->type == SDL_CONTROLLERAXISMOTION && event->caxis.axis == SDL_CONTROLLER_AXIS_LEFTX) {
        int tilt = event->caxis.value;
        game->stick = abs(tilt) > STICK_DEAD_ZONE ? tilt / 32767.0 : 0.0;
    }
}

static void handle(struct game *game, const SDL_Event *event, SDL_GameController **controller)
{
    switch (event->type) {
    case SDL_QUIT: game->quit = 1; break; /* the window was closed, or the console asked the game to end */
    case SDL_WINDOWEVENT:
        if (event->window.event == SDL_WINDOWEVENT_FOCUS_LOST)
            act(game, 'f');
        break;
    case SDL_KEYDOWN:
    case SDL_KEYUP:
        bound(game, binding_of(KEYS, sizeof KEYS / sizeof KEYS[0], event->key.keysym.sym), event->type == SDL_KEYDOWN,
              event->key.repeat);
        break;
    case SDL_CONTROLLERBUTTONDOWN:
    case SDL_CONTROLLERBUTTONUP:
        bound(game, binding_of(BUTTONS, sizeof BUTTONS / sizeof BUTTONS[0], event->cbutton.button),
              event->type == SDL_CONTROLLERBUTTONDOWN, 0);
        break;
    default: pad(game, event, controller); break;
    }
}

/* No window and no clock: the steps one after another. */
static void play_headless(struct game *game, unsigned long last_step, uint8_t *picture)
{
    while (!last_step || game->lock.steps < last_step) {
        step(game);
        if (game->lock.steps % 30 == 0) {
            lock_draw(&game->lock, game->words, picture);
            printf("panel-lock: step %lu drawn, %08" PRIx32 "\n", game->lock.steps, digest(picture, LOCK_WIDTH * LOCK_HEIGHT));
            to_the_panel(game, picture, game->lock.steps);
            if (game->lock.steps == 30)
                screen_say_ready();
        }
    }
}

static int play(struct game *game, unsigned long last_step, uint8_t *picture)
{
    struct screen screen;
    if (screen_open(&screen, "MUN Panel Lock", getenv("MUN_LOCK_WINDOW")) != 0)
        return 2;
    SDL_GameController *controller = NULL;
    Uint64 frequency = SDL_GetPerformanceFrequency(), before = SDL_GetPerformanceCounter();
    double owed = 0.0; /* seconds of the game not yet played */
    int shown = 0;
    while (!game->quit && (!last_step || game->lock.steps < last_step)) {
        SDL_Event event;
        while (SDL_PollEvent(&event))
            handle(game, &event, &controller);
        Uint64 now = SDL_GetPerformanceCounter();
        owed += (double)(now - before) / (double)frequency;
        before = now;
        if (owed > 0.25)
            owed = 0.25; /* after a long stall the game goes on from here; it does not rush to catch up */
        while (owed >= LOCK_STEP) {
            step(game);
            owed -= LOCK_STEP;
            if (game->lock.steps % PANEL_EVERY_STEPS == 0) {
                lock_draw(&game->lock, game->words, picture);
                to_the_panel(game, picture, game->lock.steps);
            }
        }
        lock_draw(&game->lock, game->words, picture);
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
    static uint8_t picture[LOCK_WIDTH * LOCK_HEIGHT];
    const char *headless = getenv("MUN_LOCK_HEADLESS"), *limit = getenv("MUN_LOCK_STEPS");
    unsigned long last_step = limit ? strtoul(limit, NULL, 10) : 0;
    struct game game;
    memset(&game, 0, sizeof game);
    game.words = lock_words_for(getenv("MUN_LOCK_LANGUAGE"), getenv("MUN_LANGUAGE"));
    game.script = getenv("MUN_LOCK_INPUT");
    game.picture = picture;
    lock_start(&game.lock);

    mun_status opened = mun_display_open(&game.panel);
    game.panel_up = opened == MUN_OK || opened == MUN_BUSY;
    printf("panel-lock: %s\n", opened == MUN_OK ? "the front display is there" : "no front display; the main screen has it all");
    int status = 0;
    if (headless && *headless == '1')
        play_headless(&game, last_step, picture);
    else
        status = play(&game, last_step, picture);
    mun_display_clear(game.panel);
    mun_display_close(game.panel);
    if (status != 0)
        return status;
    printf("panel-lock: left after %lu steps; %u lock(s) opened; %u pictures handed to the panel, %u dropped\n",
           game.lock.steps, game.opened, game.handed, game.dropped);
    return 0;
}
