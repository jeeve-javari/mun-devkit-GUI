#!/bin/sh
# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
# Fetch the engine build named in engine.pin, its release and debug files,
# into .local/godot3/<release>/ and verify them. Each archive is verified
# every time, and its executable is unpacked again from the verified archive,
# so a file already there is never trusted unchecked. Needs curl, python3 and
# shasum or sha512sum.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
pin() { sed -n "s/^$1=//p" "$here/engine.pin"; }
frt=$(pin frt)
base=$(pin base)
if [ -z "$frt" ] || [ -z "$base" ]; then
    echo "engine.pin: frt and base are needed" >&2
    exit 1
fi
dest=$root/.local/godot3/$frt
mkdir -p "$dest"
cd "$dest"
if command -v sha512sum >/dev/null 2>&1; then sum="sha512sum -c -"; else sum="shasum -a 512 -c -"; fi

for kind in release debug; do
    file=frt_${frt}_arm64_$kind
    sha512=$(pin "sha512_$kind")
    [ -n "$sha512" ] || { echo "engine.pin: sha512_$kind is needed" >&2; exit 1; }
    # A download takes its name only once verified: a wrong one is never left to be found again.
    if [ ! -f "$file.xz" ]; then
        curl -fsSL -o "$file.xz.part" "$base/$frt/$file.xz"
        printf '%s  %s\n' "$sha512" "$file.xz.part" | $sum
        mv "$file.xz.part" "$file.xz"
    fi
    printf '%s  %s\n' "$sha512" "$file.xz" | $sum
    python3 -c 'import lzma, shutil, sys
with lzma.open(sys.argv[1]) as packed, open(sys.argv[2], "wb") as plain:
    shutil.copyfileobj(packed, plain)' "$file.xz" "$file.part"
    chmod +x "$file.part"
    mv "$file.part" "$file"
done
echo "FRT $frt is in $dest"
