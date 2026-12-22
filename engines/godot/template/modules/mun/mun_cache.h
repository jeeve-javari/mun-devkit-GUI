// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

// Where the engine keeps the shaders it compiles, on a console
// (mun_cache.cpp has the reasons).
//
// Contract: mun_cache_folder() reads only its arguments and the file system,
// uses the C library alone, allocates nothing and keeps no state; the
// engine calls it once, on its main thread, before the renderer starts
// (register_types.cpp). It writes at most `size` bytes into `folder`, always
// ending them with a NUL when `size` is not 0; `folder` holds a path only when
// MUN_CACHE_KEPT is returned.

#pragma once

#include <stddef.h>

enum MunCacheState {
    // The console gave no cache: XDG_CACHE_HOME absent, empty or not an
    // absolute path (one that is not absolute is ignored, as the XDG Base
    // Directory rules say). The engine keeps user://, as it always has.
    MUN_CACHE_NONE,
    // `folder` is XDG_CACHE_HOME's `godot`, a directory the game can write,
    // made if it was not there.
    MUN_CACHE_KEPT,
    // The console named a cache and it cannot be used (too long a path, not
    // a directory, not writable, or not made). Said once on standard error,
    // in a line beginning `mun:`; the engine keeps user://.
    MUN_CACHE_REFUSED,
};

MunCacheState mun_cache_folder(const char *xdg_cache_home, char *folder, size_t size);
