// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#ifndef MUN_REGISTER_TYPES_H
#define MUN_REGISTER_TYPES_H

#include "modules/register_module_types.h"

void initialize_mun_module(ModuleInitializationLevel p_level);
void uninitialize_mun_module(ModuleInitializationLevel p_level);

#endif // MUN_REGISTER_TYPES_H
