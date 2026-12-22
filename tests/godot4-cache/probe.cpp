// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0

// The engine module's choice of where the shader cache goes
// (engines/godot/template/modules/mun/mun_cache.cpp), compiled as it is into
// a program of its own (tests/test_godot_cache.py):
//
//   probe CACHE [SIZE]
//
// CACHE is what XDG_CACHE_HOME holds, or "-" for the variable absent. SIZE
// is the room given for the folder's path, 4096 otherwise, as the module
// gives it. It prints `state=N folder=PATH`, N in the order of MunCacheState.
#include "mun_cache.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    char folder[4096];
    if (argc < 2 || argc > 3) {
        fprintf(stderr, "usage: probe CACHE [SIZE]\n");
        return 2;
    }
    const char *cache = strcmp(argv[1], "-") == 0 ? nullptr : argv[1];
    const size_t size = argc == 3 ? strtoul(argv[2], nullptr, 10) : sizeof folder;
    if (size > sizeof folder) {
        fprintf(stderr, "probe: SIZE is at most %zu\n", sizeof folder);
        return 2;
    }
    // What the module must leave alone when it is given no room at all.
    strcpy(folder, "untouched");
    const MunCacheState state = mun_cache_folder(cache, folder, size);
    printf("state=%d folder=%s\n", (int)state, folder);
    return 0;
}
