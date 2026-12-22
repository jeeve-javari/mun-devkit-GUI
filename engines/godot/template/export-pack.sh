#!/bin/sh
# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
# Export a Godot 4 project's pack with the pinned editor, inside the SDK
# environment (`mdk build` runs it there):
#
#   export-pack.sh PROJECT_DIR OUT.pck [PRESET]
#
# The project is exported from a copy, links followed, so the editor's
# import cache is never written into the game's folder. PRESET is the name
# of a preset in the project's export_presets.cfg (default: MUN).
#
# OUT.pck must be outside the project's tree, as the copy reaches it: an
# output inside it, or the same file or folder as one of it under another
# name (`..`, a link, a folder the project links to), is refused before
# anything is made, written or removed. The pack is written beside OUT.pck
# under another name and takes OUT.pck's name only once it is whole and
# checked, so an export that fails leaves an earlier OUT.pck as it was and
# says so with its status, which the caller must read.
#
# A project with 3D models takes one step more, because Godot 4.7.2 gives
# the nodes of a scene it imports from one new, random identifiers at every
# import. The copy is imported first. Then stable-ids/stable_ids.gd, enabled
# after the project's own editor plugins in an editor session of its own,
# writes each imported scene again with identifiers derived from its paths.
# Before the export, the copy is put back as the import left it but for
# those scenes and the records of their imports, so neither the plugin nor
# anything else that session wrote reaches the export, which must not
# import the models again. A project without models is exported as it
# always was.
set -eu
project=${1:?usage: export-pack.sh PROJECT_DIR OUT.pck [PRESET]}
out=${2:?usage: export-pack.sh PROJECT_DIR OUT.pck [PRESET]}
preset=${3:-MUN}
here=$(cd "$(dirname "$0")" && pwd)
version=$(sed -n 's/^version=//p' "$here/../fetch.sh")
editor=$here/../../../.local/godot/$version/Godot_v${version}_linux.arm64
[ -x "$editor" ] || { echo "export-pack.sh: the pinned editor is not there: run engines/godot/fetch.sh" >&2; exit 1; }

refuse() {
    echo "export-pack.sh: $1" >&2
    exit 1
}

# Whether the project's tree, as the copy below reaches it (links followed),
# holds PATH itself: the same file or folder, whatever its name.
project_holds() {
    found=$(find -L "$project" -exec sh -c \
        'for entry do if [ "$entry" -ef "$0" ]; then echo "$entry"; exit 0; fi; done' "$1" {} + \
        2>/dev/null | head -n 1) || true
    [ -n "$found" ]
}

[ -d "$project" ] || refuse "$project is not a folder"
[ ! -d "$out" ] || refuse "$out is a folder: give the pack's file"
root=$(cd -P "$project" && pwd -P)
# The nearest folder of the output's path that exists; the ones below it are made later.
above=$(dirname "$out")
while [ ! -d "$above" ]; do above=$(dirname "$above"); done
place=$(cd -P "$above" && pwd -P)
case $place/ in "$root"/*) refuse "$out is inside the project, $project: give a path outside it" ;; esac
if [ -e "$out" ] && project_holds "$out"; then
    refuse "$out is a file of the project, $project, under another name: give a path outside it"
fi
# A link in the project brings what it points to into the copy: the output's
# folder must not be in a folder the project reaches that way either.
if [ -n "$(find "$project" -type l | head -n 1)" ]; then
    folder=$place
    while :; do
        if project_holds "$folder"; then
            refuse "$out is in $folder, which the project $project reaches through a link: give a path outside it"
        fi
        [ "$folder" != / ] || break
        folder=$(dirname "$folder")
    done
fi

work=$(mktemp -d)
staged=
trap 'rm -rf "$work"; if [ -n "$staged" ]; then rm -rf "$staged"; fi' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
game=$work/game
cp -RL "$project" "$game"
mkdir -p "$(dirname "$out")"
target=$(cd "$(dirname "$out")" && pwd)/$(basename "$out")
# The pack, until it is whole and checked: beside the output, so that taking
# the output's name is a rename. Its name keeps the output's, whose extension
# tells the editor what to write.
staged=$(mktemp -d "$(dirname "$target")/.export-pack.XXXXXX")
pack=$staged/$(basename "$target")
# The step's own folder in the copy, under a name a project would not use.
helper=mun_devkit_stable_ids
tab=$(printf '\t')

# Show the end of what the editor said (the file given, if any), say why it
# is not enough, and stop. The output stays as it was.
fail() {
    if [ -n "$1" ] && [ -s "$1" ]; then tail -30 "$1" >&2; fi
    echo "export-pack.sh: $2" >&2
    exit 1
}

# Whether the copy has a file Godot 4.7.2's scene importer reads, or an
# import made by it (a plugin's format included), outside the editor's state.
has_models() {
    found=$(find "$game" -path "$game/.godot" -prune -o -type f \( -iname '*.gltf' -o -iname '*.glb' \
        -o -iname '*.fbx' -o -iname '*.dae' -o -iname '*.blend' -o -iname '*.obj' \) -print | head -n 1)
    [ -n "$found" ] && return 0
    found=$(find "$game" -path "$game/.godot" -prune -o -type f -name '*.import' \
        -exec grep -l -x 'importer="scene"' {} + 2>/dev/null | head -n 1) || true
    [ -n "$found" ]
}

# Each scene the step wrote, as "SCENE MD5 SOURCE" separated by tabs (a file's
# name may have spaces), the scene's path in the copy.
written() {
    while IFS=$tab read -r kind source dest _nodes md5; do
        if [ "$kind" = scene ]; then printf '%s\t%s\t%s\n' "${dest#res://}" "$md5" "$source"; fi
    done < "$work/ids.txt"
}

stabilise() {
    [ ! -e "$game/$helper" ] ||
        fail "" "the project has a file or folder named $helper, which this step needs for its own"
    "$editor" --headless --path "$game" --import > "$work/import.log" 2>&1 ||
        fail "$work/import.log" "the editor could not import the project"
    # What the export starts from again: the copy as the import left it.
    cp -R "$game" "$work/imported"
    mkdir "$game/$helper"
    cp "$here/stable-ids/stable_ids.gd" "$game/$helper/stable_ids.gd"
    printf '[plugin]\n\nname="Stable node identifiers"\ndescription="%s"\nauthor="mun-devkit"\nversion="1"\nscript="stable_ids.gd"\n' \
        "A step of export-pack.sh, in its copy of the project only" > "$game/$helper/plugin.cfg"
    "$editor" --headless --path "$game" --script "$here/stable-ids/enable.gd" -- "res://$helper/plugin.cfg" \
        > "$work/enable.log" 2>&1 || fail "$work/enable.log" "the step's editor plugin could not be enabled"
    # The plugin ends the session itself; the time limit is for an editor that never gets to it.
    MUN_STABLE_IDS_REPORT=$work/ids.txt timeout 900 "$editor" --headless --editor --path "$game" \
        > "$work/ids.log" 2>&1 || status=$?
    if [ -s "$work/ids.txt" ]; then
        while IFS=$tab read -r kind source reason; do
            case $kind in error | skipped) echo "export-pack.sh: $source: $reason" >&2 ;; esac
        done < "$work/ids.txt"
    fi
    if [ "${status:-0}" != 0 ] || [ "$(tail -n 1 "$work/ids.txt" 2>/dev/null | cut -f 1)" != "done" ]; then
        fail "$work/ids.log" "the imported scenes could not be given stable node identifiers"
    fi
    count=$(tail -n 1 "$work/ids.txt" | cut -f 2)
    [ "$(written | wc -l | tr -d ' ')" = "$count" ] || fail "$work/ids.txt" "the step's report does not add up"
    # Back to the import's state, but for the scenes written again and the records of their imports.
    mkdir "$work/written"
    written | while IFS=$tab read -r scene _md5 _source; do
        mkdir -p "$work/written/$(dirname "$scene")"
        cp "$game/$scene" "$work/written/$scene"
        cp "$game/${scene%.scn}.md5" "$work/written/${scene%.scn}.md5"
    done
    rm -rf "${game:?}"
    mv "$work/imported" "$game"
    cp -R "$work/written/." "$game/"
}

stable=no
if has_models; then
    stabilise
    stable=yes
fi
# The editor says a great deal while it imports; its words are kept for a failure.
"$editor" --headless --path "$game" --export-pack "$preset" "$pack" > "$work/export.log" 2>&1 ||
    fail "$work/export.log" "the editor could not export the project"
[ -s "$pack" ] || fail "$work/export.log" "no pack was written"
if [ "$stable" = yes ]; then
    # Had the export imported a model again, its scene would have new, random identifiers.
    written | while IFS=$tab read -r scene md5 source; do
        [ "$(md5sum < "$game/$scene" | cut -d ' ' -f 1)" = "$md5" ] ||
            fail "$work/export.log" "the export imported $source again, and gave its scene new identifiers"
    done
fi
mv -f "$pack" "$target"
if [ "$stable" = yes ]; then
    if [ "$count" = 1 ]; then scenes=scene; else scenes=scenes; fi
    echo "$out: $count imported $scenes with stable node identifiers"
fi
echo "$out: exported with Godot $version"
