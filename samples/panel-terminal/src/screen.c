/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: MIT-0
 */
#include "screen.h"

#include <SDL_opengl.h>
#include <stdio.h>
#include <stdlib.h>

#include "draw.h"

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

#define LOAD(name)                                                  \
    do {                                                            \
        *(void **)&p_##name = SDL_GL_GetProcAddress(#name);         \
        if (!p_##name) {                                            \
            fprintf(stderr, "screen: OpenGL has no %s\n", #name);   \
            return -1;                                              \
        }                                                           \
    } while (0)

/* The functions it draws with, and one texture the size of the panel. */
static int start_drawing(void)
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
    p_glTexImage2D(GL_TEXTURE_2D, 0, GL_LUMINANCE, PICTURE_WIDTH, PICTURE_HEIGHT, 0, GL_LUMINANCE, GL_UNSIGNED_BYTE, NULL);
    p_glEnable(GL_TEXTURE_2D);
    return 0;
}

int screen_open(struct screen *screen, const char *title, const char *windowed)
{
    screen->window = NULL;
    screen->gl = NULL;
    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS | SDL_INIT_TIMER | SDL_INIT_GAMECONTROLLER) != 0) {
        fprintf(stderr, "screen: SDL_Init: %s\n", SDL_GetError());
        return -1;
    }
    int w = 1024, h = 256;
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
    screen->window = SDL_CreateWindow(title, SDL_WINDOWPOS_UNDEFINED, SDL_WINDOWPOS_UNDEFINED, w, h, flags);
    screen->gl = screen->window ? SDL_GL_CreateContext(screen->window) : NULL;
    if (!screen->gl || start_drawing() != 0) {
        fprintf(stderr, "screen: no OpenGL window: %s\n", SDL_GetError());
        screen_close(screen);
        return -1;
    }
    SDL_GL_SetSwapInterval(1);
    SDL_ShowCursor(SDL_DISABLE);
    return 0;
}

void screen_show(struct screen *screen, const uint8_t *picture)
{
    int width = 0, height = 0;
    SDL_GL_GetDrawableSize(screen->window, &width, &height);
    int scale = width / PICTURE_WIDTH < height / PICTURE_HEIGHT ? width / PICTURE_WIDTH : height / PICTURE_HEIGHT;
    if (scale < 1)
        scale = 1;
    GLfloat w = (GLfloat)(PICTURE_WIDTH * scale), h = (GLfloat)(PICTURE_HEIGHT * scale);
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
    p_glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, PICTURE_WIDTH, PICTURE_HEIGHT, GL_LUMINANCE, GL_UNSIGNED_BYTE, picture);
    p_glEnableClientState(GL_VERTEX_ARRAY);
    p_glEnableClientState(GL_TEXTURE_COORD_ARRAY);
    p_glVertexPointer(2, GL_FLOAT, 0, corners);
    p_glTexCoordPointer(2, GL_FLOAT, 0, within);
    p_glDrawArrays(GL_TRIANGLES, 0, 6);
    SDL_GL_SwapWindow(screen->window);
}

void screen_close(struct screen *screen)
{
    if (screen->gl)
        SDL_GL_DeleteContext(screen->gl);
    if (screen->window)
        SDL_DestroyWindow(screen->window);
    screen->gl = NULL;
    screen->window = NULL;
    SDL_Quit();
}

void screen_say_ready(void)
{
    const char *ready = getenv("MUN_SIM_READY_FILE");
    FILE *file = ready ? fopen(ready, "w") : NULL;
    if (file)
        fclose(file);
}
