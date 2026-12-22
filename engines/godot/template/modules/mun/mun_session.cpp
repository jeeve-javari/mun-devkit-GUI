// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#include "mun_session.h"

#include "core/object/callable_mp.h"
#include "scene/main/scene_tree.h"

MunSession *MunSession::singleton = nullptr;

MunSession *MunSession::get_singleton() {
    return singleton;
}

void MunSession::_leave() {
    if (leaving) {
        return; // the game has quit by itself meanwhile, with its own status
    }
    leaving = true;
    SceneTree *tree = SceneTree::get_singleton();
    if (tree != nullptr) {
        tree->quit(0);
    }
}

void MunSession::told_to_stop() {
    MunSession *session = singleton;
    if (session == nullptr || session->told) {
        return;
    }
    session->told = true;
    // A game takes its holds while it is told: they are counted after.
    session->emit_signal(SNAME("stop_requested"));
    SceneTree *tree = SceneTree::get_singleton();
    if (session->holds == 0 || tree == nullptr) {
        session->_leave();
        return;
    }
    // Always processed and in real time: a paused or slowed game ends too.
    Ref<SceneTreeTimer> limit = tree->create_timer(static_cast<double>(STOP_HOLD_MS) / 1000.0, true, false, true);
    limit->connect("timeout", callable_mp(session, &MunSession::_leave));
}

bool MunSession::stop_was_requested() const {
    return mun_stop_requested();
}

bool MunSession::stop_is_handled() const {
    return mun_stop_state() != MUN_STOP_UNHANDLED;
}

bool MunSession::stop_is_bounded() const {
    return mun_stop_state() == MUN_STOP_BOUNDED;
}

void MunSession::stop_hold() {
    holds++;
}

void MunSession::stop_release() {
    ERR_FAIL_COND_MSG(holds == 0, "MunSession: stop_release() without a stop_hold() before it.");
    holds--;
    if (holds == 0 && told) {
        _leave();
    }
}

void MunSession::quit(int p_status) {
    ERR_FAIL_COND_MSG(p_status < 0 || p_status > 255, "MunSession: an exit status is 0 to 255.");
    SceneTree *tree = SceneTree::get_singleton();
    ERR_FAIL_NULL_MSG(tree, "MunSession: no scene tree to quit.");
    leaving = true;
    mun_stop_bound();
    tree->quit(p_status);
}

void MunSession::_bind_methods() {
    ClassDB::bind_method(D_METHOD("stop_was_requested"), &MunSession::stop_was_requested);
    ClassDB::bind_method(D_METHOD("stop_is_handled"), &MunSession::stop_is_handled);
    ClassDB::bind_method(D_METHOD("stop_is_bounded"), &MunSession::stop_is_bounded);
    ClassDB::bind_method(D_METHOD("stop_hold"), &MunSession::stop_hold);
    ClassDB::bind_method(D_METHOD("stop_release"), &MunSession::stop_release);
    ClassDB::bind_method(D_METHOD("quit", "status"), &MunSession::quit, DEFVAL(0));

    ADD_SIGNAL(MethodInfo("stop_requested"));

    BIND_CONSTANT(STOP_DEADLINE_MS);
    BIND_CONSTANT(STOP_HOLD_MS);
    BIND_CONSTANT(FORCED_EXIT_STATUS);
}

MunSession::MunSession() {
    singleton = this;
}

MunSession::~MunSession() {
    singleton = nullptr;
}
