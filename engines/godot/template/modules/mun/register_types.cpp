// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#include "register_types.h"

#include "mun_cache.h"
#include "mun_front_display.h"
#include "mun_session.h"
#include "mun_stop.h"

#include "core/config/engine.h"
#include "core/object/class_db.h"

#include <stdlib.h>

static MunSession *session = nullptr;

void initialize_mun_module(ModuleInitializationLevel p_level) {
    // The engine starts its modules' servers level before it makes the
    // display and the renderer, which read the shader cache's path.
    if (p_level == MODULE_INITIALIZATION_LEVEL_SERVERS) {
        char folder[4096];
        if (mun_cache_folder(getenv("XDG_CACHE_HOME"), folder, sizeof folder) == MUN_CACHE_KEPT) {
            Engine::get_singleton()->set_shader_cache_path(String::utf8(folder));
        }
    }
    if (p_level == MODULE_INITIALIZATION_LEVEL_SCENE) {
        // Not for a script to make another: the one below is the session.
        GDREGISTER_ABSTRACT_CLASS(MunSession);
        session = memnew(MunSession);
        Engine::get_singleton()->add_singleton(Engine::Singleton("MunSession", session));
        mun_stop_install(&MunSession::told_to_stop);
        GDREGISTER_CLASS(MunFrontDisplay);
    }
}

void uninitialize_mun_module(ModuleInitializationLevel p_level) {
    if (p_level == MODULE_INITIALIZATION_LEVEL_SCENE) {
        // First the thread that would still call into the session.
        mun_stop_remove();
        Engine::get_singleton()->remove_singleton("MunSession");
        memdelete(session);
        session = nullptr;
    }
}
