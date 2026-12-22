/* Copyright 2026 Iván Moreno Mendoza
 * SPDX-License-Identifier: Apache-2.0
 *
 * For a test only, loaded into the engine with LD_PRELOAD: moves the
 * engine's monotonic clock forward by CLOCK_SHIFT_USEC microseconds, so that
 * a session reaches, within seconds, the moment 49.7 days after the engine
 * started when a 32-bit count of milliseconds starts again from 0.
 *
 * Godot 3 on Linux reads CLOCK_MONOTONIC_RAW and counts from the first
 * reading it takes (OS_Unix's _setup_clock(), as the engine starts). That
 * first reading is left as it is; every later one is moved forward. The
 * engine itself is the one games ship with, unchanged. The test's project
 * checks that the clock it sees did move, and says so if it did not. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>

typedef int (*clock_gettime_fn)(clockid_t, struct timespec *);

int clock_gettime(clockid_t id, struct timespec *now) {
    static clock_gettime_fn real;
    static int origin_taken;
    if (!real)   /* POSIX's way to take a function from dlsym() without a cast ISO C forbids */
        *(void **)&real = dlsym(RTLD_NEXT, "clock_gettime");
    int failed = real(id, now);
    if (failed || id != CLOCK_MONOTONIC_RAW || !__atomic_exchange_n(&origin_taken, 1, __ATOMIC_SEQ_CST))
        return failed;
    const char *text = getenv("CLOCK_SHIFT_USEC");
    uint64_t shift = text ? strtoull(text, NULL, 10) : 0;
    uint64_t usec = (uint64_t)now->tv_sec * 1000000u + (uint64_t)now->tv_nsec / 1000u + shift;
    now->tv_sec = (time_t)(usec / 1000000u);
    now->tv_nsec = (long)(usec % 1000000u) * 1000 + now->tv_nsec % 1000;
    return 0;
}
