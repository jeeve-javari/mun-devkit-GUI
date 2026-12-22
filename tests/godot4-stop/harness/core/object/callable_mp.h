// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0

// What mun_stop.cpp takes from the engine, for the harness beside it: a
// call deferred to the main thread is kept until the harness's main loop,
// which stands for the engine's, takes it.
#ifndef HARNESS_CALLABLE_MP_H
#define HARNESS_CALLABLE_MP_H

#include <atomic>

extern std::atomic<void (*)()> harness_deferred;

struct HarnessDeferred {
    void (*call)();
    void call_deferred() const { harness_deferred.store(call); }
};

inline HarnessDeferred callable_mp_static(void (*p_call)()) {
    return HarnessDeferred{ p_call };
}

#endif // HARNESS_CALLABLE_MP_H
