// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

// Where the engine keeps the shaders it compiles, on a console.
//
// Godot keeps the shaders it compiles in user://shader_cache. On a console
// user:// is in the session's home, which is in memory and goes when the
// session ends, so every start compiled them all again. A console that keeps
// a cache for a game between its sessions names it in XDG_CACHE_HOME, and is
// free to empty it before any launch: it is regenerable, never a save. Before
// the renderer starts, the engine is told to keep its shader cache in
// XDG_CACHE_HOME's `godot` (Engine::set_shader_cache_path(), which both the
// Vulkan and the OpenGL renderers read), so a later start loads what an
// earlier one compiled. The renderer itself makes `shader_cache` inside it.
//
// Saves stay where they are: a game saves through the console's save
// service, and nothing of a save is ever put here.
//
// A file of this cache cut short (a stop or the console's kill in the middle
// of a write, a full cache volume) is found short when the engine reads it,
// and that shader is compiled and written again.
//
// The engine's pipeline cache stays in user://vulkan: whether keeping it too
// gains anything beside the graphics driver's own cache, which Mesa keeps in
// XDG_CACHE_HOME by itself, is to be measured on a console first.
//
// Without XDG_CACHE_HOME (a console that gives no cache this time, or an
// earlier MUN OS), the engine keeps user://, as stock Godot does.

#include "mun_cache.h"

#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static MunCacheState refuse(const char *p_cache, const char *p_why, char *r_folder, size_t p_size) {
    fprintf(stderr, "mun: the console's cache %s cannot be used (%s); the engine keeps its shaders in user:// instead\n",
            p_cache, p_why);
    if (p_size) {
        r_folder[0] = '\0';
    }
    return MUN_CACHE_REFUSED;
}

// Makes the directory `p_path` names and those above it that are missing,
// 0700 as the XDG rules ask; 0 or the errno of the step that failed.
// `p_path` is cut at each separator in turn and put back as it was.
static int make_directories(char *p_path) {
    for (char *at = p_path + 1;; at++) {
        const char kept = *at;
        if (kept != '/' && kept != '\0') {
            continue;
        }
        *at = '\0';
        int failed = 0;
        if (mkdir(p_path, 0700) != 0) {
            struct stat found;
            if (errno != EEXIST) {
                failed = errno;
            } else if (stat(p_path, &found) != 0) {
                failed = errno;
            } else if (!S_ISDIR(found.st_mode)) {
                failed = ENOTDIR;
            }
        }
        *at = kept;
        if (failed || kept == '\0') {
            return failed;
        }
    }
}

MunCacheState mun_cache_folder(const char *p_cache, char *r_folder, size_t p_size) {
    if (p_size) {
        r_folder[0] = '\0';
    }
    if (p_cache == nullptr || p_cache[0] != '/') {
        return MUN_CACHE_NONE;
    }
    const int length = snprintf(r_folder, p_size, "%s/godot", p_cache);
    if (length < 0 || (size_t)length >= p_size) {
        return refuse(p_cache, "too long a path", r_folder, p_size);
    }
    const int failed = make_directories(r_folder);
    if (failed) {
        return refuse(p_cache, strerror(failed), r_folder, p_size);
    }
    // The renderer makes its folder in here and writes into it: a directory
    // the game cannot write would only have it say so and cache nothing.
    if (access(r_folder, W_OK | X_OK) != 0) {
        return refuse(p_cache, strerror(errno), r_folder, p_size);
    }
    return MUN_CACHE_KEPT;
}
