// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#include "mun_stop.h"

#include "core/object/callable_mp.h"

#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <atomic>
#include <cstdint>

// A signal handler may do almost nothing. This one sets two atomic values
// and writes a byte to a pipe; a thread that waits on the pipe hands the
// notice to the main thread through the engine's message queue, which may
// be written from any thread, one the engine did not start included.
static int wake[2] = { -1, -1 };
static pthread_t waiter;
static bool waiting = false;
static void (*told)() = nullptr;
static std::atomic<int> state{ MUN_STOP_UNHANDLED };

static const char STOP = 's';
static const char LEAVE = 'l';

static std::atomic<bool> requested{ false };
// When the process must be gone, on CLOCK_MONOTONIC in nanoseconds; 0: no
// bound yet. Only ever set once from 0, or lowered.
static std::atomic<int64_t> deadline_ns{ 0 };
static_assert(std::atomic<bool>::is_always_lock_free, "a signal handler needs lock-free atomics");
static_assert(std::atomic<int64_t>::is_always_lock_free, "a signal handler needs lock-free atomics");

static const int64_t CHECK_NS = 200 * 1000000LL;

static int64_t now_ns() {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return static_cast<int64_t>(now.tv_sec) * 1000000000LL + now.tv_nsec;
}

// Safe in a signal handler: the clock and one atomic value.
void mun_stop_bound() {
    const int64_t wanted = now_ns() + MUN_STOP_DEADLINE_MS * 1000000LL;
    int64_t current = deadline_ns.load();
    while (current == 0 || wanted < current) {
        if (deadline_ns.compare_exchange_weak(current, wanted)) {
            return;
        }
    }
}

static void *enforce_the_bound(void *) {
    for (;;) {
        const int64_t deadline = deadline_ns.load();
        const int64_t now = now_ns();
        if (deadline != 0 && now >= deadline) {
            _exit(MUN_FORCED_EXIT_STATUS);
        }
        int64_t wait = CHECK_NS;
        if (deadline != 0 && deadline - now < wait) {
            wait = deadline - now;
        }
        struct timespec nap;
        nap.tv_sec = static_cast<time_t>(wait / 1000000000LL);
        nap.tv_nsec = static_cast<long>(wait % 1000000000LL);
        clock_nanosleep(CLOCK_MONOTONIC, 0, &nap, nullptr);
    }
    return nullptr;
}

static void on_signal(int) {
    int saved = errno;
    requested.store(true);
    mun_stop_bound();
    ssize_t ignored = ::write(wake[1], &STOP, 1);
    (void)ignored;
    errno = saved;
}

static void tell_on_the_main_thread() {
    if (told != nullptr) {
        told();
    }
}

static void *wait_for_the_signal(void *) {
    char byte = 0;
    ssize_t got;
    do {
        got = ::read(wake[0], &byte, 1);
    } while (got < 0 && errno == EINTR);
    if (got == 1 && byte == STOP) {
        callable_mp_static(&tell_on_the_main_thread).call_deferred();
    }
    return nullptr;
}

// A thread that takes no signals: they keep going to the game's threads.
static int start_quiet_thread(pthread_t *p_thread, void *(*p_run)(void *)) {
    sigset_t all, before;
    sigfillset(&all);
    pthread_sigmask(SIG_SETMASK, &all, &before);
    const int failed = pthread_create(p_thread, nullptr, p_run, nullptr);
    pthread_sigmask(SIG_SETMASK, &before, nullptr);
    return failed;
}

static void say_unhandled(const char *p_what, int p_error) {
    fprintf(stderr, "mun: SIGTERM is not handled: %s failed (%s); a console's stop ends this game by the signal\n",
            p_what, strerror(p_error));
}

static void close_the_pipe() {
    ::close(wake[0]);
    ::close(wake[1]);
    wake[0] = wake[1] = -1;
}

void mun_stop_install(void (*p_told)()) {
    if (waiting || state.load() != MUN_STOP_UNHANDLED) {
        return;
    }
    if (::pipe2(wake, O_CLOEXEC) != 0) {
        say_unhandled("its pipe", errno);
        return;
    }
    // The handler must never wait on a full pipe.
    ::fcntl(wake[1], F_SETFL, ::fcntl(wake[1], F_GETFL) | O_NONBLOCK);
    told = p_told;

    // Without this thread a stop is still the engine's quit, only unbounded.
    pthread_t enforcer;
    const int unbounded = start_quiet_thread(&enforcer, enforce_the_bound);
    if (unbounded == 0) {
        pthread_detach(enforcer);
    }
    // Without this one no stop would reach the game: the handler is not
    // installed, and a stop ends the game as in stock Godot.
    const int untold = start_quiet_thread(&waiter, wait_for_the_signal);
    if (untold != 0) {
        say_unhandled("the thread that tells the game", untold);
        close_the_pipe();
        return;
    }
    waiting = true;

    struct sigaction action = {};
    action.sa_handler = on_signal;
    sigemptyset(&action.sa_mask);
    action.sa_flags = SA_RESTART;
    if (::sigaction(SIGTERM, &action, nullptr) != 0) {
        say_unhandled("its handler", errno);
        mun_stop_remove();
        close_the_pipe();
        return;
    }
    if (unbounded != 0) {
        fprintf(stderr, "mun: a console's stop is the engine's quit, but nothing bounds the end: the thread that "
                        "would end it after %d ms could not be started (%s)\n",
                MUN_STOP_DEADLINE_MS, strerror(unbounded));
        state.store(MUN_STOP_UNBOUNDED);
    } else {
        state.store(MUN_STOP_BOUNDED);
    }
}

void mun_stop_remove() {
    if (!waiting) {
        return;
    }
    // The waiting thread uses the engine, which is going: it leaves on this
    // byte if no stop ever came. The handler, the pipe and the bound stay.
    // The pipe is not full: the handler writes one byte at most for a stop
    // that was never read, and the thread ends on the first byte it reads.
    ssize_t ignored = ::write(wake[1], &LEAVE, 1);
    (void)ignored;
    pthread_join(waiter, nullptr);
    waiting = false;
}

MunStopState mun_stop_state() {
    return static_cast<MunStopState>(state.load());
}

bool mun_stop_requested() {
    return requested.load();
}
