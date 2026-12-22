// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0

#include "register_types.h"

#include "core/object/class_db.h"
#include "core/object/object.h"
// The devkit's client, already in the engine (its module compiles it):
// a game module includes its header and compiles no copy of its own.
#include "modules/mun/client/mun.h"

// The header the fix in ../../patches adds to the engine: there only when
// the game's fixes were applied before its modules were compiled.
#if __has_include("core/mun_probe_fix.h")
#include "core/mun_probe_fix.h"
#endif

// What a script asks to learn that this module is in the engine it runs on.
class MunProbe : public Object {
    GDCLASS(MunProbe, Object);

protected:
    static void _bind_methods() {
        ClassDB::bind_static_method("MunProbe", D_METHOD("fix"), &MunProbe::fix);
        ClassDB::bind_static_method("MunProbe", D_METHOD("client", "status"), &MunProbe::client);
    }

public:
    // The number the fix defines, or 0 without it.
    static int fix() {
#ifdef MUN_PROBE_FIX
        return MUN_PROBE_FIX;
#else
        return 0;
#endif
    }

    // The client's name of a status, called from this module.
    static String client(int p_status) {
        return mun_status_name(static_cast<mun_status>(p_status));
    }
};

void initialize_mun_probe_module(ModuleInitializationLevel p_level) {
    if (p_level == MODULE_INITIALIZATION_LEVEL_SCENE) {
        GDREGISTER_CLASS(MunProbe);
    }
}

void uninitialize_mun_probe_module(ModuleInitializationLevel p_level) {
}
