// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0

// The engine module's stop (engines/godot/template/modules/mun/mun_stop.cpp),
// compiled as it is into a program of its own, with one step of its set-up
// made to fail when asked (tests/test_godot_stop.py):
//
//   harness FAULT CASE
//
// FAULT: none, pipe, enforcer (the thread that bounds the end), waiter (the
// thread that tells the main thread) or handler (sigaction). CASE: clean (a
// stop, and the main loop ends the program when told), blocked (a stop, and
// the main loop never comes back) or quit-blocked (the game's own quit
// bounded, and the main loop never comes back). It prints what install()
// left, then lives at most HARNESS_LIMIT_MS and exits 42 if nothing ended it.
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <atomic>

std::atomic<void (*)()> harness_deferred{ nullptr };

static const char *fault = "none";
static int threads_started = 0;

static bool failing(const char *p_step) {
    return strcmp(fault, p_step) == 0;
}

static int harness_pipe2(int p_fds[2], int p_flags) {
    if (failing("pipe")) {
        errno = EMFILE;
        return -1;
    }
    if (pipe(p_fds) != 0) {
        return -1;
    }
    if (p_flags & O_CLOEXEC) {
        fcntl(p_fds[0], F_SETFD, FD_CLOEXEC);
        fcntl(p_fds[1], F_SETFD, FD_CLOEXEC);
    }
    return 0;
}

// mun_stop.cpp starts the thread that bounds the end first, then the one
// that tells the main thread.
static int harness_pthread_create(pthread_t *p_thread, const pthread_attr_t *p_attr, void *(*p_run)(void *), void *p_arg) {
    const int which = threads_started++;
    if ((which == 0 && failing("enforcer")) || (which == 1 && failing("waiter"))) {
        return EAGAIN;
    }
    return pthread_create(p_thread, p_attr, p_run, p_arg);
}

static int harness_sigaction(int p_signal, const struct sigaction *p_action, struct sigaction *p_before) {
    if (failing("handler")) {
        errno = EINVAL;
        return -1;
    }
    return sigaction(p_signal, p_action, p_before);
}

#define pipe2(fds, flags) harness_pipe2(fds, flags)
#define pthread_create(thread, attr, run, arg) harness_pthread_create(thread, attr, run, arg)
#define sigaction(sig, action, before) harness_sigaction(sig, action, before)
#ifdef __APPLE__
// macOS has no clock_nanosleep; a relative sleep is what the module asks for.
#define clock_nanosleep(clock, flags, wanted, left) nanosleep(wanted, left)
#endif
#include "mun_stop.cpp"
#undef pipe2
#undef pthread_create
#undef sigaction

static const int HARNESS_LIMIT_MS = 3500;
static std::atomic<bool> told_flag{ false };

static void on_told() {
    told_flag.store(true);
}

static void nap_ms(int p_ms) {
    struct timespec wait = { p_ms / 1000, (p_ms % 1000) * 1000000L };
    nanosleep(&wait, nullptr);
}

int main(int argc, char **argv) {
    if (argc != 3) {
        fprintf(stderr, "usage: harness FAULT CASE\n");
        return 2;
    }
    fault = argv[1];
    const char *which = argv[2];
    mun_stop_install(on_told);
    printf("state=%d\n", (int)mun_stop_state());
    fflush(stdout);
    if (strcmp(which, "quit-blocked") == 0) {
        mun_stop_bound();
    } else {
        kill(getpid(), SIGTERM);
    }
    const bool blocked = strcmp(which, "clean") != 0;
    for (int waited = 0; waited < HARNESS_LIMIT_MS; waited += 5) {
        void (*deferred)() = harness_deferred.exchange(nullptr);
        if (!blocked && deferred != nullptr) {
            deferred();
        }
        if (told_flag.load()) {
            printf("told, requested=%d\n", (int)mun_stop_requested());
            fflush(stdout);
            mun_stop_remove();
            return 0;
        }
        nap_ms(5);
    }
    printf("nothing ended it\n");
    fflush(stdout);
    return 42;
}
