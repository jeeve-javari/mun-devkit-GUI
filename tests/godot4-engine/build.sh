#!/bin/sh
# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
# Build the Godot 4 engine the tests give the recipe as a game would: the
# module and the fix in this folder, and two switches. tests/test_godot_engine.py
# reads the result in .local/probe-engine; CI builds it the same way.
#
#   tests/godot4-engine/build.sh [--stamp | --verify [--copy-to FILE]]
#
# Needs what engines/godot/template/build.sh needs.
set -eu
root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
exec sh engines/godot/template/build.sh --out .local/probe-engine --name probe-godot4 \
    --modules tests/godot4-engine/modules --patches tests/godot4-engine/patches \
    --option module_mp3_enabled=no --option fontconfig=no "$@"
