/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 *
 * MUN Panel Sonar: a small scene for the console's front display
 * (experimental). A beam sweeps the water ahead; A sends a ping; what the
 * beam or a ping reaches shows for a moment, and the distance to the
 * nearest thing in sight is written beside it.
 *
 * It shows how a game uses the panel without depending on it:
 *   - the sonar (sonar.c) knows nothing of screens. It moves in steps of a
 *     sixtieth of a second, and what it detects is decided there;
 *   - the same picture goes to the panel and, enlarged, to the main screen:
 *     with no panel, or with it off, busy or gone, the game is all there;
 *   - the panel is sent a picture thirty times a second, each with an
 *     expiry, and whether one arrives changes nothing in the game.
 *
 * Controls: A (the south button), Space or Return sends one ping a press;
 * B or Escape leaves. Until the first press the sonar pings by itself, 1.6 s
 * in and every 3.4 s after, so that there is something to see.
 *
 * For automated checks, variables a console never sets:
 *   MUN_SONAR_HEADLESS=1      no window and no clock: the steps run one after
 *                             another, and the panel gets a picture every
 *                             thirty steps;
 *   MUN_SONAR_STEPS=N         leave after N steps;
 *   MUN_SONAR_PRESSES="a,b"   press A at those steps (counted from 1);
 *   MUN_SONAR_WINDOW=WxH      a window of that size instead of the whole
 *                             screen, for a look on a desktop.
 * It creates the file named in MUN_SIM_READY_FILE, if the simulator set it,
 * once its first picture is drawn.
 *
 * Exit codes: 0 after leaving as asked; 2 no window or no OpenGL.
 */
#include <SDL.h>
#include <SDL_opengl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "mun_display.h"
#include "sonar.h"

enum {
    PANEL_EVERY_STEPS = 2,    /* thirty pictures a second */
    PANEL_EXPIRY_MS = 1000,
    FIRST_OWN_PING_STEP = 96, /* 1.6 s */
    OWN_PING_EVERY_STEPS = 204 /* 3.4 s */
};

static void (APIENTRY *p_glViewport)(GLint, GLint, GLsizei, GLsizei);
static void (APIENTRY *p_glClearColor)(GLfloat, GLfloat, GLfloat, GLfloat);
static void (APIENTRY *p_glClear)(GLbitfield);
static void (APIENTRY *p_glEnable)(GLenum);
static void (APIENTRY *p_glGenTextures)(GLsizei, GLuint *);
static void (APIENTRY *p_glBindTexture)(GLenum, GLuint);
static void (APIENTRY *p_glTexParameteri)(GLenum, GLenum, GLint);
static void (APIENTRY *p_glPixelStorei)(GLenum, GLint);
static void (APIENTRY *p_glTexImage2D)(GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const GLvoid *);
static void (APIENTRY *p_glTexSubImage2D)(GLenum, GLint, GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, const GLvoid *);
static void (APIENTRY *p_glMatrixMode)(GLenum);
static void (APIENTRY *p_glLoadIdentity)(void);
static void (APIENTRY *p_glOrtho)(GLdouble, GLdouble, GLdouble, GLdouble, GLdouble, GLdouble);
static void (APIENTRY *p_glEnableClientState)(GLenum);
static void (APIENTRY *p_glVertexPointer)(GLint, GLenum, GLsizei, const GLvoid *);
static void (APIENTRY *p_glTexCoordPointer)(GLint, GLenum, GLsizei, const GLvoid *);
static void (APIENTRY *p_glDrawArrays)(GLenum, GLint, GLsizei);

#define LOAD(name)                                                    \
    do {                                                              \
        *(void **)&p_##name = SDL_GL_GetProcAddress(#name);           \
        if (!p_##name) {                                              \
            fprintf(stderr, "panel-sonar: OpenGL has no %s\n", #name); \
            return -1;                                                \
        }                                                             \
    } while (0)

/* The main screen's side: one texture the size of the panel, drawn as large
 * as whole pixels allow. */
static int screen_start(void)
{
    GLuint texture = 0;
    LOAD(glViewport);
    LOAD(glClearColor);
    LOAD(glClear);
    LOAD(glEnable);
    LOAD(glGenTextures);
    LOAD(glBindTexture);
    LOAD(glTexParameteri);
    LOAD(glPixelStorei);
    LOAD(glTexImage2D);
    LOAD(glTexSubImage2D);
    LOAD(glMatrixMode);
    LOAD(glLoadIdentity);
    LOAD(glOrtho);
    LOAD(glEnableClientState);
    LOAD(glVertexPointer);
    LOAD(glTexCoordPointer);
    LOAD(glDrawArrays);
    p_glGenTextures(1, &texture);
    p_glBindTexture(GL_TEXTURE_2D, texture);
    p_glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    p_glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    p_glPixelStorei(GL_UNPACK_ALIGNMENT, 1);
    p_glTexImage2D(GL_TEXTURE_2D, 0, GL_LUMINANCE, SONAR_WIDTH, SONAR_HEIGHT, 0, GL_LUMINANCE, GL_UNSIGNED_BYTE, NULL);
    p_glEnable(GL_TEXTURE_2D);
    return 0;
}

static void screen_show(const uint8_t *picture, int width, int height)
{
    int scale = width / SONAR_WIDTH < height / SONAR_HEIGHT ? width / SONAR_WIDTH : height / SONAR_HEIGHT;
    if (scale < 1)
        scale = 1;
    GLfloat w = (GLfloat)(SONAR_WIDTH * scale), h = (GLfloat)(SONAR_HEIGHT * scale);
    GLfloat x = ((GLfloat)width - w) / 2, y = ((GLfloat)height - h) / 2;
    const GLfloat corners[] = {x, y, x + w, y, x, y + h, x + w, y, x + w, y + h, x, y + h};
    static const GLfloat within[] = {0, 0, 1, 0, 0, 1, 1, 0, 1, 1, 0, 1};
    p_glViewport(0, 0, width, height);
    p_glMatrixMode(GL_PROJECTION);
    p_glLoadIdentity();
    p_glOrtho(0, width, height, 0, -1, 1);
    p_glMatrixMode(GL_MODELVIEW);
    p_glLoadIdentity();
    p_glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
    p_glClear(GL_COLOR_BUFFER_BIT);
    p_glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, SONAR_WIDTH, SONAR_HEIGHT, GL_LUMINANCE, GL_UNSIGNED_BYTE, picture);
    p_glEnableClientState(GL_VERTEX_ARRAY);
    p_glEnableClientState(GL_TEXTURE_COORD_ARRAY);
    p_glVertexPointer(2, GL_FLOAT, 0, corners);
    p_glTexCoordPointer(2, GL_FLOAT, 0, within);
    p_glDrawArrays(GL_TRIANGLES, 0, 6);
}

struct game {
    struct sonar sonar;
    mun_display *panel;
    int own_pings;        /* until the player's first press */
    int quit;
    unsigned handed, dropped;
    const char *presses;  /* MUN_SONAR_PRESSES, read as the steps come */
};

/* The player's ping: one a press. */
static void press(struct game *game)
{
    game->own_pings = 0;
    if (sonar_ping(&game->sonar))
        printf("panel-sonar: ping at step %lu\n", game->sonar.steps + 1);
    else
        printf("panel-sonar: no ping at step %lu: %d are out\n", game->sonar.steps + 1, SONAR_PINGS);
}

static void step(struct game *game)
{
    unsigned long next = game->sonar.steps + 1;
    while (game->presses && *game->presses) { /* "26,40": the steps at which the check presses A */
        char *end = NULL;
        unsigned long at = strtoul(game->presses, &end, 10);
        if (end == game->presses || at > next)
            break;
        if (at == next)
            press(game);
        game->presses = *end == ',' ? end + 1 : end;
    }
    if (game->own_pings && next >= FIRST_OWN_PING_STEP && (next - FIRST_OWN_PING_STEP) % OWN_PING_EVERY_STEPS == 0)
        sonar_ping(&game->sonar);
    unsigned reached = sonar_step(&game->sonar);
    for (int n = 0; n < game->sonar.contact_count; n++)
        if (reached & (1u << n))
            printf("panel-sonar: a ping reached contact %d at step %lu, %d m away\n", n, game->sonar.steps,
                   (int)(game->sonar.contacts[n].range * SONAR_METRES_A_PIXEL + 0.5));
}

static void to_the_panel(struct game *game, const uint8_t *picture)
{
    mun_status status = mun_display_show(game->panel, picture, PANEL_EXPIRY_MS);
    game->handed += status == MUN_OK;
    game->dropped += status == MUN_BUSY;
}

static void say_ready(void)
{
    const char *ready = getenv("MUN_SIM_READY_FILE");
    FILE *file = ready ? fopen(ready, "w") : NULL;
    if (file)
        fclose(file);
}

static void handle(struct game *game, const SDL_Event *event, SDL_GameController **controller)
{
    switch (event->type) {
    case SDL_QUIT: game->quit = 1; break; /* the window was closed, or the console asked the game to end */
    case SDL_KEYDOWN:
        if (event->key.repeat)
            break; /* a key held down is one press */
        if (event->key.keysym.sym == SDLK_SPACE || event->key.keysym.sym == SDLK_RETURN)
            press(game);
        else if (event->key.keysym.sym == SDLK_ESCAPE)
            game->quit = 1;
        break;
    case SDL_CONTROLLERDEVICEADDED:
        if (!*controller)
            *controller = SDL_GameControllerOpen(event->cdevice.which);
        break;
    case SDL_CONTROLLERBUTTONDOWN: /* sent once a press */
        if (event->cbutton.button == SDL_CONTROLLER_BUTTON_A)
            press(game);
        else if (event->cbutton.button == SDL_CONTROLLER_BUTTON_B)
            game->quit = 1;
        break;
    default: break;
    }
}

int main(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    static uint8_t picture[SONAR_WIDTH * SONAR_HEIGHT];
    const char *headless = getenv("MUN_SONAR_HEADLESS");
    const char *limit = getenv("MUN_SONAR_STEPS");
    unsigned long last_step = limit ? strtoul(limit, NULL, 10) : 0;
    struct game game;
    memset(&game, 0, sizeof game);
    game.own_pings = 1;
    game.presses = getenv("MUN_SONAR_PRESSES");
    sonar_start(&game.sonar);
    /* Three things in the water, the game's own: one ahead and still, one coming closer on the
     * left, one going away on the right. */
    sonar_add(&game.sonar, 1.5708, 34.0, 0.0);
    sonar_add(&game.sonar, 2.4, 52.0, -2.5);
    sonar_add(&game.sonar, 0.6, 20.0, 1.5);

    mun_status opened = mun_display_open(&game.panel);
    printf("panel-sonar: %s\n", opened == MUN_OK ? "the front display is there" : "no front display; the main screen has it all");

    if (headless && *headless == '1') {
        /* No window and no clock: the steps one after another. */
        while (!last_step || game.sonar.steps < last_step) {
            step(&game);
            if (game.sonar.steps % 30 == 0) {
                sonar_draw(&game.sonar, picture);
                to_the_panel(&game, picture);
                if (game.sonar.steps == 30)
                    say_ready();
            }
        }
    } else {
        if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS | SDL_INIT_TIMER | SDL_INIT_GAMECONTROLLER) != 0) {
            fprintf(stderr, "panel-sonar: SDL_Init: %s\n", SDL_GetError());
            mun_display_close(game.panel);
            return 2;
        }
        int w = 1024, h = 256;
        const char *windowed = getenv("MUN_SONAR_WINDOW");
        Uint32 flags = SDL_WINDOW_OPENGL;
        SDL_DisplayMode display;
        if (!(windowed && sscanf(windowed, "%dx%d", &w, &h) == 2 && w > 0 && h > 0)) {
            flags |= SDL_WINDOW_FULLSCREEN;
            if (SDL_GetCurrentDisplayMode(0, &display) == 0 && display.w > 0 && display.h > 0) {
                w = display.w;
                h = display.h;
            }
        }
        SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 1);
        SDL_Window *window = SDL_CreateWindow("MUN Panel Sonar", SDL_WINDOWPOS_UNDEFINED, SDL_WINDOWPOS_UNDEFINED, w, h, flags);
        SDL_GLContext gl = window ? SDL_GL_CreateContext(window) : NULL;
        if (!gl || screen_start() != 0) {
            fprintf(stderr, "panel-sonar: no OpenGL window: %s\n", SDL_GetError());
            mun_display_close(game.panel);
            SDL_Quit();
            return 2;
        }
        SDL_GL_SetSwapInterval(1);
        SDL_ShowCursor(SDL_DISABLE);
        SDL_GameController *controller = NULL;
        Uint64 frequency = SDL_GetPerformanceFrequency(), before = SDL_GetPerformanceCounter();
        double owed = 0.0; /* seconds of the game not yet played */
        int shown = 0;
        while (!game.quit && (!last_step || game.sonar.steps < last_step)) {
            SDL_Event event;
            while (SDL_PollEvent(&event))
                handle(&game, &event, &controller);
            Uint64 now = SDL_GetPerformanceCounter();
            owed += (double)(now - before) / (double)frequency;
            before = now;
            if (owed > 0.25)
                owed = 0.25; /* after a long stall the game goes on from here; it does not rush to catch up */
            while (owed >= SONAR_STEP) {
                step(&game);
                owed -= SONAR_STEP;
                if (game.sonar.steps % PANEL_EVERY_STEPS == 0) {
                    sonar_draw(&game.sonar, picture);
                    to_the_panel(&game, picture);
                }
            }
            sonar_draw(&game.sonar, picture);
            SDL_GL_GetDrawableSize(window, &w, &h);
            screen_show(picture, w, h);
            SDL_GL_SwapWindow(window);
            if (!shown++)
                say_ready();
        }
        if (controller)
            SDL_GameControllerClose(controller);
        SDL_GL_DeleteContext(gl);
        SDL_DestroyWindow(window);
        SDL_Quit();
    }
    mun_display_clear(game.panel);
    mun_display_close(game.panel);
    int nearest = sonar_nearest_metres(&game.sonar);
    printf("panel-sonar: left after %lu steps; nearest in sight %d m; %u pictures handed to the panel, %u dropped\n",
           game.sonar.steps, nearest, game.handed, game.dropped);
    return 0;
}
