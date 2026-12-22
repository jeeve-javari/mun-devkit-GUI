#!/bin/sh
# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
# Build the MUN build of the Godot 4 engine: the release's own source archive
# (the one ../fetch.sh verifies), with the fixes in patches/, the module in
# modules/mun and the devkit's hardening options, in the SDK environment plus
# what the engine needs to be compiled (Dockerfile).
#
#   build.sh [vulkan|gl]     vulkan (the default): the Vulkan renderers, no OpenGL
#                            gl: the OpenGL renderer, no Vulkan
#
#   .local/godot/<version>/mun/mun-godot4[-gl]   what a game ships as its entry
#   .local/godot/<version>/mun/licenses/         the texts a game that ships the engine includes
#   .local/godot/<version>/mun/build-<name>.txt  what was built, with what
#   .local/godot/<version>/mun/compile-commands-<name>.json
#                                the command each object was compiled with,
#                                which `mdk check` reads (commands.py)
#
# A game that needs more of the engine has one of its own built, into a
# folder of its own:
#
#   build.sh [vulkan|gl] --out DIR [--name NAME] [--modules DIR] [--patches DIR]
#            [--option KEY=yes|no]... [--stamp]
#
#   --out DIR      where the engine, its licence texts, record and log go
#   --name NAME    the executable's name (default: mun-godot4, mun-godot4-gl)
#   --modules DIR  the game's engine modules: each folder directly in DIR
#                  is one, as the engine's custom_modules option reads them
#   --patches DIR  the game's fixes to the engine (*.patch), applied in the
#                  order of their names after the devkit's
#   --option ...   an engine feature in or out (inputs.py has the list)
#   --stamp        build nothing: print the `inputs:` value a build of
#                  these sources would record
#   --verify       build nothing: check that the engine in DIR is the one
#                  these sources make and the one its record names
#   --copy-to FILE with --verify: then copy it to FILE, checked again there,
#                  and its compile commands to compile-commands.json beside
#                  it, where `mdk check` reads them when FILE is the entry
#
# A game's build step uses --verify --copy-to, never the engine unchecked.
#
# Such an engine is built with the same steps, options and environment,
# then the game's; its build tree is a volume of its own, so two games
# never share objects, and nothing of it reaches the folder above.
#
# The engine is built for size, without the modules a console game cannot
# use (network play, XR, the editor's importers). The build tree is kept in a
# container volume (mun-godot4-build-<version>-<variant>, and for a game's
# engine the same name with a key of its folder) and is trusted as it was
# left: remove the volume for a build to rely on.
# Needs docker, curl, python3, and `./mdk env build` done. Takes a while:
# the whole engine is optimised at link time.
set -eu
variant=vulkan
case ${1:-} in
    vulkan | gl) variant=$1; shift ;;
    --* | "") ;;
    *) echo "build.sh: vulkan or gl, not $1" >&2; exit 2 ;;
esac
out=
name=
modules=
patches=
game_options=
stamp=no
verify=no
copy_to=
while [ $# -gt 0 ]; do
    case $1 in
        --stamp) stamp=yes; shift; continue ;;
        --verify) verify=yes; shift; continue ;;
        --out | --name | --modules | --patches | --option | --copy-to) ;;
        *) echo "build.sh: $1 is not an option (--out, --name, --modules, --patches, --option, --stamp, --verify, --copy-to)" >&2
           exit 2 ;;
    esac
    if [ $# -lt 2 ] || [ -z "$2" ]; then
        echo "build.sh: $1 needs a value" >&2
        exit 2
    fi
    case $1 in
        --out) out=$2 ;;
        --name) name=$2 ;;
        --modules) modules=$2 ;;
        --patches) patches=$2 ;;
        --copy-to) copy_to=$2 ;;
        --option)
            # Kept as words of one list: inputs.py says which a game may give.
            case $2 in *[!A-Za-z0-9_=]*) echo "build.sh: --option $2 is not KEY=yes or KEY=no" >&2; exit 2 ;; esac
            game_options="$game_options $2" ;;
    esac
    shift 2
done
if [ -z "$out" ] && [ -n "$name$modules$patches$game_options$copy_to${stamp#no}${verify#no}" ]; then
    echo "build.sh: a game's engine needs a folder of its own: --out DIR" >&2
    exit 2
fi
case $variant in
    vulkan) renderer="opengl3=no" ;;
    gl) renderer="opengl3=yes vulkan=no use_volk=no" ;;
esac
if [ -z "$name" ]; then
    name=mun-godot4
    [ "$variant" = vulkan ] || name=mun-godot4-gl
fi
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
version=$(sed -n 's/^version=//p' "$here/../fetch.sh")
src=$root/.local/godot/$version

# What the build reads, said and refused before anything is fetched or built.
set -- --variant "$variant" --name "$name"
[ -z "$modules" ] || set -- "$@" --modules "$modules"
[ -z "$patches" ] || set -- "$@" --patches "$patches"
for option in $game_options; do set -- "$@" --option "$option"; done
if [ "$stamp" = yes ] && [ "$verify" = yes ]; then
    echo "build.sh: --stamp or --verify, not both" >&2
    exit 2
elif [ "$stamp" = yes ]; then
    exec python3 "$here/inputs.py" "$@" --stamp
elif [ "$verify" = yes ]; then
    exec python3 "$here/inputs.py" "$@" --verify "$out" ${copy_to:+--copy-to "$copy_to"}
elif [ -n "$copy_to" ]; then
    echo "build.sh: --copy-to copies only an engine it has checked: give --verify too" >&2
    exit 2
fi
python3 "$here/inputs.py" "$@" > /dev/null

"$here/../fetch.sh" source
volume=mun-godot4-build-$version-$variant
if [ -z "$out" ]; then
    out=$src/mun
    mkdir -p "$out"
else
    mkdir -p "$out"
    out=$(cd "$out" && pwd)
    volume=$volume-$(python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:12])' "$out")
    echo "The build tree of this engine is the volume $volume"
fi

# The game's part is built from a copy, links followed: what is listed in
# the record is what was compiled, whatever changes meanwhile.
# It is kept in the output folder, which the container is given anyway.
stage=$(mktemp -d "$out/.inputs.XXXXXX")
trap 'rm -rf "$stage"' EXIT
[ -z "$modules" ] || { cp -RL "$modules" "$stage/modules"; set -- "$@" --modules "$stage/modules"; }
if [ -n "$patches" ]; then
    mkdir "$stage/patches"
    cp -L "$patches"/*.patch "$stage/patches/"
    set -- "$@" --patches "$stage/patches"
fi
# The later --modules and --patches are the ones read: the copies.
python3 "$here/inputs.py" "$@" > "$stage/inputs.txt"
python3 "$here/inputs.py" "$@" --stamp > "$stage/inputs.sha256"

base=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from mdk import container; print(container.image_tag())' "$root/tools/mdk")
docker image inspect "$base" >/dev/null 2>&1 || { echo "The SDK environment ($base) is not built: run ./mdk env build" >&2; exit 1; }
image=mun-devkit-godot4-build:$(python3 -c 'import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read() + sys.argv[2].encode()).hexdigest()[:12])' "$here/Dockerfile" "$base")
docker image inspect "$image" >/dev/null 2>&1 ||
    docker build --platform linux/arm64 -t "$image" --build-arg "BASE=$base" -f "$here/Dockerfile" "$here"

# The devkit's hardening options (mk/hardening.mk), which `mdk check` then
# reads back from the program.
harden_cc="-fstack-protector-strong -fstack-clash-protection -D_FORTIFY_SOURCE=3 -mbranch-protection=standard"
harden_ld="-Wl,-z,relro -Wl,-z,now -Wl,-z,noexecstack"
# disable_path_overrides=no: a production build refuses --main-pack, which is
# how this build is told where the game's pack is (modules/mun/mun_main.cpp).
options="platform=linuxbsd target=template_release arch=arm64 production=yes accesskit=no $renderer \
disable_path_overrides=no \
optimize=size deprecated=no disable_advanced_gui=yes \
module_text_server_adv_enabled=no module_text_server_fb_enabled=yes \
module_camera_enabled=no module_csg_enabled=no module_enet_enabled=no module_fbx_enabled=no \
module_gltf_enabled=no module_gridmap_enabled=no module_jsonrpc_enabled=no module_mobile_vr_enabled=no \
module_multiplayer_enabled=no module_objectdb_profiler_enabled=no module_openxr_enabled=no \
module_raycast_enabled=no module_theora_enabled=no module_upnp_enabled=no module_webrtc_enabled=no \
module_websocket_enabled=no module_webxr_enabled=no module_lightmapper_rd_enabled=no"

docker run --rm --init --platform linux/arm64 --network none \
    -v "$volume:/build" -v "$src:/src:ro" -v "$here:/template:ro" -v "$root/client/c:/client:ro" \
    -v "$stage:/game:ro" -v "$out:/out" \
    -e "VERSION=$version" -e "NAME=$name" -e "OPTIONS=$options" -e "GAME_OPTIONS=$game_options" \
    -e "HARDEN_CC=$harden_cc" -e "HARDEN_LD=$harden_ld" \
    "$image" sh -euc '
cd /build
game_fixes=$(find /game/patches -name "*.patch" 2>/dev/null | sort)
# shellcheck disable=SC2086  # a list of paths: inputs.py refuses a name with a space in it
stamp=$(cat "/src/godot-$VERSION.tar.xz" /template/patches/*.patch $game_fixes | sha256sum | cut -c1-64)
if [ "$(cat .mun-sources 2>/dev/null || true)" != "$stamp" ]; then
    find . -mindepth 1 -delete
    tar xJf "/src/godot-$VERSION.tar.xz" --strip-components=1
    for fix in /template/patches/*.patch; do
        echo "patch: $(basename "$fix")"
        patch -p1 --no-backup-if-mismatch < "$fix"
    done
    for fix in $game_fixes; do
        echo "patch (the game): $(basename "$fix")"
        patch -p1 --no-backup-if-mismatch < "$fix"
    done
    echo "$stamp" > .mun-sources
fi
rm -rf modules/mun
cp -r /template/modules/mun modules/mun
# The C client of the front display, compiled into the module as it is (its SCsub).
mkdir modules/mun/client
cp /client/mun.h /client/mun.c /client/mun_display.h /client/mun_display.c modules/mun/client/
# The engine writes the objects of a module beside its sources: those of
# the game are compiled from a copy this container forgets, so never from
# objects of an earlier build.
if [ -d /game/modules ]; then
    cp -R /game/modules /game-modules
    OPTIONS="$OPTIONS custom_modules=/game-modules custom_modules_recursive=no"
fi
OPTIONS="$OPTIONS$GAME_OPTIONS"
echo "building $NAME ..."
# shellcheck disable=SC2086  # the options are a list of words
scons -j"$(nproc)" $OPTIONS "ccflags=$HARDEN_CC" "linkflags=$HARDEN_LD" > "/out/build-$NAME.log" 2>&1 ||
    { tail -40 "/out/build-$NAME.log" >&2; exit 1; }
cp bin/godot.linuxbsd.template_release.arm64 "/out/$NAME"
# The command of every object in the engine, from SCons'"'"' own list of them
# (its compilation database), written with the same options and nothing
# built: stack-clash protection leaves no mark in a program, so `mdk check`
# reads it from these (commands.py).
# shellcheck disable=SC2086  # the options are a list of words
scons $OPTIONS "ccflags=$HARDEN_CC" "linkflags=$HARDEN_LD" compiledb=yes compiledb_gen_only=yes \
    >> "/out/build-$NAME.log" 2>&1 || { tail -40 "/out/build-$NAME.log" >&2; exit 1; }
python3 /template/commands.py compile_commands.json "/out/$NAME" > "/out/compile-commands-$NAME.json"
mkdir -p /out/licenses
cp LICENSE.txt /out/licenses/godot-LICENSE.txt
cp COPYRIGHT.txt /out/licenses/godot-COPYRIGHT.txt
{
    echo "The MUN build of the Godot 4 engine: $NAME"
    echo "source: godot-$VERSION.tar.xz, with patches:"
    (cd /template/patches && sha256sum ./*.patch | sed "s/^/  /")
    echo "options: $OPTIONS"
    echo "compiler options: $HARDEN_CC"
    echo "linker options: $HARDEN_LD, and the module'"'"'s -Wl,--wrap=main"
    echo "module sha256:"
    (cd modules/mun && sha256sum SCsub config.py ./*.cpp ./*.h client/* | sed "s/^/  /")
    echo "environment:"
    sed "s/^/  /" /etc/mun-devkit-env
    echo "compile commands: compile-commands-$NAME.json, the command of each of the engine'"'"'s $(grep -c "^\[" "/out/compile-commands-$NAME.json") objects"
    echo "sha256:"
    (cd /out && sha256sum "$NAME" "compile-commands-$NAME.json" | sed "s/^/  /")
    # Every module the engine found is named in the generated list, built
    # or not: the ones built, in the order the engine starts them.
    echo "modules, in the order the engine starts them:"
    sed -n "s/^#define MODULE_\(.*\)_ENABLED$/\1/p" modules/modules_enabled.gen.h | tr "A-Z" "a-z" > /tmp/enabled
    sed -n "s/^[[:space:]]*initialize_\(.*\)_module(p_level);/\1/p" modules/register_module_types.gen.cpp |
        grep -Fx -f /tmp/enabled | sed "s/^/  /"
    echo "inputs: $(cat /game/inputs.sha256)"
    sed "s/^/  /" /game/inputs.txt
} > "/out/build-$NAME.txt"
'
echo "The MUN build of Godot $version ($variant) is in $out"
