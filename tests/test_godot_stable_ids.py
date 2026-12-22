# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""export-pack.sh's stable node identifiers (engines/godot/template/stable-ids),
with the pinned editor in the SDK environment.

The project is made here. It has a glTF file with a texture of its own (a
PNG file beside it, which Godot imports apart) and an animation, and a GLB
file with its texture inside and a space in its name. One scene inherits
from the glTF one and changes it, and the main scene instances all three
and changes a node inside one. Both are written as the pinned editor
writes them, with the identifiers of the models' nodes that an editor on
another computer drew when it imported them. An editor plugin of the
project's own marks every import.

Two exports of it give the same pack, where two of the pinned editor's own
exports (the way export-pack.sh exported before this step) do not. Our
pack holds the same files as the editor's, and they differ in the
identifiers of the imported scenes' nodes alone, wherever a scene holds
one: ours has the ones the contract in stable_ids.gd derives, computed here
again, where the editor's has the random ones it drew. (The list of the
files' identifiers may also come in another order.) The game builds the
same tree from both packs. A project without models is exported as before;
a model the editor cannot import is said and left as the editor leaves it;
and an export that fails leaves an earlier pack as it was.

Where the pack may go is checked without the environment: an output in the
project's tree, however it is spelt, is refused before anything is written
(TheOutput, with a stand-in for the editor).

The other classes are skipped, with the reason, without the environment or
the engine (`engines/godot/fetch.sh`)."""

import base64
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess  # nosec B404: runs the devkit's own export script, as a build does
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Dict, List, Tuple

from support import MUN_OS, ROOT, isolate_git, needs
from test_godot import ENGINE, VERSION, ready

from mdk import container

EXPORT = "/opt/mun-devkit/engines/godot/template/export-pack.sh"
HERE = ROOT / "tests" / "godot-stable-ids"
EDITOR = f"/opt/mun-devkit/.local/godot/{VERSION}/{ENGINE.name}"
HELPER = "mun_devkit_stable_ids"        # the step's own folder in export-pack.sh's copy

PROJECT = """config_version=5

[application]

config/name="Stable node identifiers"
run/main_scene="res://main.tscn"
config/features=PackedStringArray("4.7", "Mobile")

[editor_plugins]

enabled=PackedStringArray("res://addons/house_tool/plugin.cfg")

[rendering]

renderer/rendering_method="mobile"
"""

PRESETS = """[preset.0]

name="MUN"
platform="Linux"
runnable=true
export_filter="all_resources"
include_filter=""
exclude_filter=""
export_path=""

[preset.0.options]

binary_format/architecture="arm64"
"""

PLUGIN = """[plugin]

name="House tool"
description="The project's own plugin"
author="A studio"
version="1.0"
script="house_tool.gd"
"""

# The identifiers below that name the models' nodes (Body, Arm, Leg) are
# the ones an editor drew when it imported the models on the developer's
# computer: they match the nodes of neither export, as no import ever gives
# the same random ones twice.
MAIN = """[gd_scene load_steps=5 format=3]

[ext_resource type="Script" path="res://main.gd" id="1"]
[ext_resource type="PackedScene" path="res://model.gltf" id="2"]
[ext_resource type="PackedScene" path="res://props/wooden crate.glb" id="3"]
[ext_resource type="PackedScene" path="res://inherited.tscn" id="4"]

[node name="Main" type="Node3D" unique_id=1203004001]
script = ExtResource("1")

[node name="Model" parent="." instance=ExtResource("2") unique_id=1203004002]

[node name="Crate" parent="." instance=ExtResource("3") unique_id=1203004003]
position = Vector3(4, 0, 0)

[node name="Variant" parent="." instance=ExtResource("4") unique_id=1203004004]
position = Vector3(-4, 0, 0)

[node name="Leg" parent="Model/Body" parent_id_path=PackedInt32Array(1203004002, 1830207141) index="1" unique_id=512330987]
position = Vector3(0, -2, 0)

[editable path="Model"]
"""

INHERITED = """[gd_scene load_steps=2 format=3]

[ext_resource type="PackedScene" path="res://model.gltf" id="1"]

[node name="Variant" instance=ExtResource("1") unique_id=740112395]

[node name="Arm" parent="Body" parent_id_path=PackedInt32Array(1830207141) index="0" unique_id=1938402711]
position = Vector3(3, 0, 0)

[node name="Extra" type="Node3D" parent="Body" parent_id_path=PackedInt32Array(1830207141) unique_id=1203004105]
position = Vector3(0, 0, 5)
"""


def png(width: int, height: int) -> bytes:
    """A small RGBA picture, a different colour at each pixel."""
    rows = b"".join(b"\0" + b"".join(bytes((x * 60, y * 60, 200, 255)) for x in range(width))
                    for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


def quad() -> Tuple[bytes, List[dict], List[dict]]:
    """A square's positions, texture coordinates and indices: the buffer, its views and accessors."""
    positions = struct.pack("<12f", 0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0)
    coords = struct.pack("<8f", 0, 1, 1, 1, 1, 0, 0, 0)
    indices = struct.pack("<6H", 0, 1, 2, 0, 2, 3)
    views = [{"buffer": 0, "byteOffset": 0, "byteLength": 48}, {"buffer": 0, "byteOffset": 48, "byteLength": 32},
             {"buffer": 0, "byteOffset": 80, "byteLength": 12}]
    accessors = [{"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
                 {"bufferView": 1, "componentType": 5126, "count": 4, "type": "VEC2"},
                 {"bufferView": 2, "componentType": 5123, "count": 6, "type": "SCALAR"}]
    return positions + coords + indices, views, accessors


MESH = {"name": "Square", "primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0}]}


def model_gltf() -> str:
    """Four nodes, a texture in texture.png beside it and an animation of the arm."""
    blob, views, accessors = quad()
    times, moves = struct.pack("<3f", 0, 0.5, 1), struct.pack("<9f", 1, 0, 0, 1, 1, 0, 1, 0, 0)
    views += [{"buffer": 0, "byteOffset": len(blob), "byteLength": 12},
              {"buffer": 0, "byteOffset": len(blob) + 12, "byteLength": 36}]
    accessors += [{"bufferView": 3, "componentType": 5126, "count": 3, "type": "SCALAR", "min": [0], "max": [1]},
                  {"bufferView": 4, "componentType": 5126, "count": 3, "type": "VEC3"}]
    blob += times + moves
    return json.dumps({
        "asset": {"version": "2.0", "generator": "test_godot_stable_ids.py"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0, 3]}],
        "nodes": [{"name": "Body", "mesh": 0, "children": [1, 2]},
                  {"name": "Arm", "translation": [1, 0, 0]},
                  {"name": "Leg", "mesh": 0, "translation": [0, -1, 0]},
                  {"name": "Lamp", "translation": [0, 2, 0]}],
        "meshes": [MESH],
        "materials": [{"name": "Painted", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "textures": [{"source": 0}],
        "images": [{"uri": "texture.png"}],
        "animations": [{"name": "Wave", "channels": [{"sampler": 0, "target": {"node": 1, "path": "translation"}}],
                        "samplers": [{"input": 3, "output": 4, "interpolation": "LINEAR"}]}],
        "buffers": [{"byteLength": len(blob), "uri": "data:application/octet-stream;base64," + base64.b64encode(blob).decode()}],
        "bufferViews": views,
        "accessors": accessors,
    }, indent=1) + "\n"


def crate_glb() -> bytes:
    """Two nodes in a GLB file, its texture inside it."""
    blob, views, accessors = quad()
    picture = png(2, 2)
    views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(picture)})
    blob += picture + b"\0" * (-len(picture) % 4)
    document = json.dumps({
        "asset": {"version": "2.0", "generator": "test_godot_stable_ids.py"},
        "scene": 0,
        "scenes": [{"name": "Scene", "nodes": [0]}],
        "nodes": [{"name": "Crate", "mesh": 0, "children": [1]}, {"name": "Lid", "mesh": 0, "translation": [0, 1, 0]}],
        "meshes": [MESH],
        "materials": [{"name": "Wood", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "textures": [{"source": 0}],
        "images": [{"bufferView": 3, "mimeType": "image/png"}],
        "buffers": [{"byteLength": len(blob)}],
        "bufferViews": views,
        "accessors": accessors,
    }).encode()
    document += b" " * (-len(document) % 4)
    chunks = struct.pack("<I4s", len(document), b"JSON") + document + struct.pack("<I4s", len(blob), b"BIN\0") + blob
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def make_project(root: Path) -> None:
    (root / "addons" / "house_tool").mkdir(parents=True)
    (root / "props").mkdir()
    (root / "project.godot").write_text(PROJECT, encoding="utf-8")
    (root / "export_presets.cfg").write_text(PRESETS, encoding="utf-8")
    (root / "model.gltf").write_text(model_gltf(), encoding="utf-8")
    (root / "texture.png").write_bytes(png(4, 4))
    (root / "props" / "wooden crate.glb").write_bytes(crate_glb())
    (root / "main.tscn").write_text(MAIN, encoding="utf-8")
    (root / "inherited.tscn").write_text(INHERITED, encoding="utf-8")
    shutil.copy(HERE / "main.gd", root / "main.gd")
    (root / "addons" / "house_tool" / "plugin.cfg").write_text(PLUGIN, encoding="utf-8")
    shutil.copy(HERE / "house_tool.gd", root / "addons" / "house_tool" / "house_tool.gd")


def expect(holds: bool, said: object) -> None:
    """A failure of the test where a helper outside a test method finds one."""
    if not holds:
        raise AssertionError(said)


def pack_files(path: Path) -> Dict[str, bytes]:
    """The files of a Godot 4.7 pack, by path (core/io/file_access_pack.cpp:
    the header, the offset of the directory, then each file's path, offset,
    size, MD5 and flags)."""
    data = path.read_bytes()
    expect(data[:4] == b"GDPC", path)
    version, _major, _minor, _patch, _flags, base, directory = struct.unpack_from("<IIIIIQQ", data, 4)
    expect(version >= 3, version)
    (count,) = struct.unpack_from("<I", data, directory)
    at, files = directory + 4, {}
    for _ in range(count):
        (length,) = struct.unpack_from("<I", data, at)
        name = data[at + 4:at + 4 + length].rstrip(b"\0").decode()
        offset, size = struct.unpack_from("<QQ", data, at + 4 + length)
        files[name] = data[base + offset:base + offset + size]
        at += 4 + length + 16 + 16 + 4
    return files


def derived(source: str, paths: List[str]) -> List[int]:
    """The contract in stable_ids.gd, computed again: for each node in order,
    the first 4 bytes of SHA-256("SOURCE\\nNODE\\nATTEMPT"), little-endian,
    the top bit cleared; the next attempt for 0 or one already taken."""
    taken, ids = set(), []
    for node in paths:
        attempt = 0
        while True:
            digest = hashlib.sha256(f"{source}\n{node}\n{attempt}".encode()).digest()
            value = int.from_bytes(digest[:4], "little") & 0x7FFFFFFF
            if value and value not in taken:
                break
            attempt += 1
        taken.add(value)
        ids.append(value)
    return ids


class Exports:
    """Runs export-pack.sh and the pinned editor in the SDK environment, in a holder folder."""

    def __init__(self, holder: Path):
        self.holder = holder

    def run(self, *argv: str):
        return container.run(list(argv), self.holder, MUN_OS, capture=True)

    def stable(self, name: str, project: str = "game") -> Tuple[Path, str]:
        """export-pack.sh's export, and what it said on both streams."""
        done = self.run("sh", EXPORT, project, f"{name}.pck")
        expect(done.returncode == 0, done.stdout + done.stderr)
        return self.holder / f"{name}.pck", done.stdout + done.stderr

    def plain(self, name: str, project: str = "game") -> Path:
        """The pinned editor's own export, from a fresh copy: export-pack.sh before this step."""
        done = self.run("sh", "-c", 'w=$(mktemp -d) && cp -RL "$1" "$w/game" && '
                        'exec "$2" --headless --path "$w/game" --export-pack MUN "/work/$3.pck"',
                        "sh", project, EDITOR, name)
        expect(done.returncode == 0, done.stdout + done.stderr)
        return self.holder / f"{name}.pck"

    def inspect(self, pack: Path) -> Dict[str, dict]:
        """What the pack holds of each imported scene (inspect.gd), by scene, with its raw bytes."""
        out = self.holder / f"{pack.stem}-raw"
        out.mkdir()
        done = self.run(EDITOR, "--headless", "--main-pack", f"/work/{pack.name}",
                        "--script", "/opt/mun-devkit/tests/godot-stable-ids/inspect.gd", "--", f"/work/{out.name}")
        expect(done.returncode == 0, done.stdout + done.stderr)
        scenes = {}
        for line in done.stdout.splitlines():
            if line.startswith("scene "):
                scene = json.loads(line[len("scene "):])
                scene["raw"] = (out / (Path(scene["scene"]).stem + ".raw")).read_bytes()
                scenes[scene["scene"]] = scene
        return scenes

    def tree(self, pack: Path) -> List[str]:
        """The tree the game builds from the pack (main.gd), one line a node."""
        done = self.run(EDITOR, "--headless", "--main-pack", f"/work/{pack.name}")
        expect(done.returncode == 0, done.stdout + done.stderr)
        return [line for line in done.stdout.splitlines() if line.startswith("tree ")]


def tree_digest(folder: Path) -> Dict[str, str]:
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*")) if path.is_file()}


def renumbered(data: bytes, renamed: Dict[int, int]) -> bytes:
    """`data` with each identifier in `renamed` replaced, wherever it is
    stored as a scene stores one (a 32-bit integer, little-endian)."""
    table = {struct.pack("<I", old): struct.pack("<I", new) for old, new in renamed.items()}
    return re.sub(b"|".join(re.escape(key) for key in table), lambda found: table[found.group(0)], data)


def uid_entries(data: bytes) -> List[Tuple[int, str]]:
    """The entries of a .godot/uid_cache.bin (core/io/resource_uid.cpp,
    encode_binary_cache): their count, then for each the identifier (64
    bits) and its file's path (its length, then its UTF-8 bytes)."""
    (count,) = struct.unpack_from("<I", data)
    at, entries = 4, []
    for _ in range(count):
        uid, length = struct.unpack_from("<qI", data, at)
        entries.append((uid, data[at + 12:at + 12 + length].decode()))
        at += 12 + length
    expect(at == len(data), "more after the entries")
    return entries


@needs(ready())
class WithModels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.holder = Path(tempfile.mkdtemp(prefix="godot-stable-ids-", dir=str(ROOT / ".local")))
        cls.addClassCleanup(shutil.rmtree, cls.holder, True)
        make_project(cls.holder / "game")
        cls.source = tree_digest(cls.holder / "game")
        exports = Exports(cls.holder)
        cls.first, cls.said = exports.stable("first")
        cls.second = exports.stable("second")[0]
        cls.stock, cls.stock_again = exports.plain("stock"), exports.plain("stock-again")
        cls.files = {name: pack_files(path) for name, path in (("first", cls.first), ("stock", cls.stock))}
        cls.scenes = {"first": exports.inspect(cls.first), "stock": exports.inspect(cls.stock)}
        cls.trees = {"first": exports.tree(cls.first), "stock": exports.tree(cls.stock)}

    def setUp(self):
        isolate_git(self)

    def test_two_exports_give_the_same_pack(self):
        first, second = self.first.read_bytes(), self.second.read_bytes()
        self.assertEqual((len(first), hashlib.sha256(first).hexdigest()),
                         (len(second), hashlib.sha256(second).hexdigest()))
        self.assertIn("first.pck: 2 imported scenes with stable node identifiers", self.said)

    def test_without_the_step_two_exports_differ(self):
        # What the step is for, seen on this project: the pinned editor's own exports differ.
        self.assertNotEqual(hashlib.sha256(self.stock.read_bytes()).hexdigest(),
                            hashlib.sha256(self.stock_again.read_bytes()).hexdigest())

    def test_the_pack_holds_the_files_of_the_editor_s_own_export(self):
        ours, stock = self.files["first"], self.files["stock"]
        self.assertEqual(sorted(ours), sorted(stock))
        self.assertEqual([name for name in ours if HELPER in name], [])
        self.assertEqual(len(self.scenes["stock"]), 2, self.scenes["stock"].keys())

    def test_they_differ_in_the_imported_nodes_identifiers_and_no_other_value(self):
        ours, stock = self.scenes["first"], self.scenes["stock"]
        renamed = {}
        for name, scene in stock.items():
            self.assertEqual((ours[name]["source"], ours[name]["paths"]), (scene["source"], scene["paths"]))
            renamed.update(zip(scene["ids"], ours[name]["ids"]))
        # Each file that differs, uncompressed: an imported scene, compressed, which inspect.gd
        # uncompressed, or a scene that refers to the nodes of one, which the export converts to an
        # uncompressed binary scene, copying into it the identifiers the imported scene gives them.
        changed = []
        for name, theirs in self.files["stock"].items():
            mine = self.files["first"][name]
            if mine == theirs:
                continue
            changed.append(name)
            scene = "res://" + name
            with self.subTest(name):
                if name == ".godot/uid_cache.bin":
                    # The files' identifiers, in the order the export's editor session met the files:
                    # here it imports them, ours finds them imported (as an export after an import does).
                    self.assertEqual(sorted(uid_entries(theirs)), sorted(uid_entries(mine)))
                    continue
                if scene in stock:
                    self.assertEqual((theirs[:4], mine[:4]), (b"RSCC", b"RSCC"))
                    theirs, mine = stock[scene]["raw"], ours[scene]["raw"]
                else:
                    self.assertEqual((theirs[:4], mine[:4]), (b"RSRC", b"RSRC"))
                self.assertEqual(renumbered(theirs, renamed), mine)
        self.assertLessEqual({scene[len("res://"):] for scene in stock}, set(changed))

    def test_the_identifiers_are_derived_from_the_paths(self):
        for name, scene in self.scenes["first"].items():
            with self.subTest(name):
                self.assertEqual(scene["ids"], derived(scene["source"], scene["paths"]))

    def test_the_game_builds_the_same_tree_from_both_packs(self):
        ours, stock = self.trees["first"], self.trees["stock"]
        self.assertEqual(ours, stock)
        said = "\n".join(ours)
        # What the comparison covers: the project's plugin took part in each import, the
        # glTF's texture is its own file, known by its identifier, the animation is there,
        # and the changes the scenes make to the models' nodes are made.
        self.assertEqual(said.count("house_tool=seen"), 3, said)
        self.assertRegex(said, r"tree Model/Body MeshInstance3D at \([^)]*\) texture res://texture\.png uid://\w+")
        self.assertIn("animation Wave, 3 keys on Body/Arm (position)", said)
        self.assertIn("tree Model/Body/Leg MeshInstance3D at (0.0, -2.0, 0.0)", said)
        self.assertIn("tree Variant/Body/Arm Node3D at (3.0, 0.0, 0.0)", said)
        self.assertIn("tree Variant/Body/Extra Node3D", said)

    def test_the_game_s_own_files_are_left_as_they_were(self):
        self.assertEqual(tree_digest(self.holder / "game"), self.source)


@needs(ready())
class WithoutModels(unittest.TestCase):
    """The sample has no model: it is exported as before, with no step."""

    def setUp(self):
        isolate_git(self)
        self.holder = Path(tempfile.mkdtemp(prefix="godot-no-models-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.holder, True)
        shutil.copytree(ROOT / "samples" / "hello-mun-godot" / "game", self.holder / "game", symlinks=False,
                        ignore=shutil.ignore_patterns(".godot"))

    def test_the_sample_is_exported_as_the_editor_exports_it(self):
        exports = Exports(self.holder)
        ours, said = exports.stable("ours")
        self.assertNotIn("stable node identifiers", said)
        self.assertEqual(ours.read_bytes(), exports.plain("stock").read_bytes())


@needs(ready())
class AModelTheEditorCannotImport(unittest.TestCase):
    """The editor exports a project with such a file and says so; so does the step."""

    def setUp(self):
        isolate_git(self)
        self.holder = Path(tempfile.mkdtemp(prefix="godot-stable-ids-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.holder, True)
        make_project(self.holder / "game")
        # A GLB file's 12-byte header (its magic, version 2 and its length) and nothing after it,
        # where the format wants a JSON chunk.
        (self.holder / "game" / "broken.glb").write_bytes(struct.pack("<4sII", b"glTF", 2, 12))

    def test_it_is_said_and_left_as_the_editor_leaves_it(self):
        exports = Exports(self.holder)
        ours, said = exports.stable("ours")
        self.assertIn("export-pack.sh: res://broken.glb: the editor could not import it", said)
        self.assertIn("ours.pck: 2 imported scenes with stable node identifiers", said)
        self.assertEqual(sorted(pack_files(ours)), sorted(pack_files(exports.plain("stock"))))


@needs(ready())
class Failures(unittest.TestCase):
    def setUp(self):
        isolate_git(self)
        self.holder = Path(tempfile.mkdtemp(prefix="godot-stable-ids-", dir=str(ROOT / ".local")))
        self.addCleanup(shutil.rmtree, self.holder, True)
        make_project(self.holder / "game")
        self.exports = Exports(self.holder)

    def test_an_export_that_fails_leaves_an_earlier_pack_as_it_was(self):
        (self.holder / "game.pck").write_bytes(b"an earlier export")
        done = self.exports.run("sh", EXPORT, "game", "game.pck", "No such preset")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("export-pack.sh: the editor could not export the project", done.stderr)
        self.assertEqual((self.holder / "game.pck").read_bytes(), b"an earlier export")
        self.assertEqual(sorted(path.name for path in self.holder.glob(".export-pack.*")), [])

    def test_a_project_with_a_folder_of_the_step_s_name_is_refused(self):
        (self.holder / "game" / HELPER).mkdir()
        done = self.exports.run("sh", EXPORT, "game", "game.pck")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(f"the project has a file or folder named {HELPER}", done.stderr)
        self.assertFalse((self.holder / "game.pck").exists())


# A stand-in for the pinned editor: it notes each call in $STAND_IN_CALLS,
# exits 85 when $STAND_IN_FAILS is set, and otherwise writes a pack where
# --export-pack asks for one.
STAND_IN = """#!/bin/sh
printf '%s\\n' "$*" >> "$STAND_IN_CALLS"
[ -z "${STAND_IN_FAILS:-}" ] || exit 85
while [ $# -gt 0 ]; do
    if [ "$1" = --export-pack ]; then printf 'a new pack' > "$3"; exit 0; fi
    shift
done
"""


class TheOutput(unittest.TestCase):
    """Where export-pack.sh writes, with the devkit's own script and a
    stand-in for the editor, on the machine that runs the tests: an output
    in the project's tree, however its path is spelt, is refused before the
    editor is called or anything is made, written or removed; an export
    that fails leaves an earlier pack as it was."""

    def setUp(self):
        self.holder = Path(tempfile.mkdtemp(prefix="godot-output-"))
        self.addCleanup(shutil.rmtree, self.holder, True)
        devkit = self.holder / "devkit"
        (devkit / "engines" / "godot").mkdir(parents=True)
        shutil.copy(ROOT / "engines" / "godot" / "fetch.sh", devkit / "engines" / "godot" / "fetch.sh")
        shutil.copytree(ROOT / "engines" / "godot" / "template", devkit / "engines" / "godot" / "template")
        editor = devkit / ".local" / "godot" / VERSION / ENGINE.name
        editor.parent.mkdir(parents=True)
        editor.write_text(STAND_IN, encoding="utf-8")
        editor.chmod(0o755)
        self.script = devkit / "engines" / "godot" / "template" / "export-pack.sh"
        self.calls = self.holder / "calls.txt"
        self.project = self.holder / "game"
        self.project.mkdir()
        (self.project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        self.before = tree_digest(self.project)

    def export(self, out: Path, fails: bool = False) -> subprocess.CompletedProcess:
        environment = {**os.environ, "STAND_IN_CALLS": str(self.calls)}
        if fails:
            environment["STAND_IN_FAILS"] = "1"
        return subprocess.run(  # nosec B603, B607: sh from the PATH runs the devkit's own script, no shell between
            ["sh", str(self.script), str(self.project), str(out)], capture_output=True, text=True,
            env=environment, timeout=60)

    def refused(self, out: Path, said: str) -> None:
        done = self.export(out)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(said, done.stderr)
        self.assertFalse(self.calls.exists(), "the editor was called")
        self.assertEqual(tree_digest(self.project), self.before)
        self.assertEqual(sorted(str(path) for path in self.holder.rglob(".export-pack.*")), [])

    def test_a_file_of_the_project_is_refused_however_its_path_is_spelt(self):
        (self.project / "original.pck").write_bytes(b"a file of the game")
        self.before = tree_digest(self.project)
        for out in (self.project / "original.pck", self.project / ".." / "game" / "original.pck",
                    self.project / "project.godot", self.project / "." / "new.pck"):
            with self.subTest(str(out)):
                self.refused(out, "is inside the project")

    def test_a_folder_in_the_project_is_neither_made_nor_used(self):
        self.refused(self.project / "build" / "content" / "game.pck", "is inside the project")
        self.assertFalse((self.project / "build").exists())
        self.refused(self.project, "is a folder")

    def test_a_link_to_a_file_of_the_project_is_refused(self):
        link = self.holder / "link.pck"
        link.symlink_to(self.project / "project.godot")
        self.refused(link, "is a file of the project")
        self.assertTrue(link.is_symlink())

    def test_another_name_of_a_file_of_the_project_is_refused(self):
        other = self.holder / "other.pck"
        os.link(self.project / "project.godot", other)
        self.refused(other, "is a file of the project")

    def test_a_folder_that_links_to_the_project_is_refused(self):
        alias = self.holder / "alias"
        alias.symlink_to(self.project, target_is_directory=True)
        self.refused(alias / "game.pck", "is inside the project")

    def test_a_folder_the_project_links_to_is_refused(self):
        # The copy follows the link and would carry the pack into the game.
        shared = self.holder / "shared"
        shared.mkdir()
        (self.project / "shared").symlink_to(shared, target_is_directory=True)
        self.before = tree_digest(self.project)
        self.refused(shared / "game.pck", "which the project")

    def test_an_export_that_fails_leaves_an_earlier_pack_as_it_was(self):
        out = self.holder / "build" / "game.pck"
        out.parent.mkdir()
        out.write_bytes(b"an earlier export")
        done = self.export(out, fails=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("the editor could not export the project", done.stderr)
        self.assertTrue(self.calls.exists())
        self.assertEqual(out.read_bytes(), b"an earlier export")
        self.assertEqual(sorted(path.name for path in out.parent.iterdir()), ["game.pck"])

    def test_an_export_takes_the_output_s_name_once_it_is_whole(self):
        out = self.holder / "build" / "game.pck"
        out.parent.mkdir()
        out.write_bytes(b"an earlier export")
        done = self.export(out)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(out.read_bytes(), b"a new pack")
        self.assertEqual(sorted(path.name for path in out.parent.iterdir()), ["game.pck"])
        self.assertEqual(tree_digest(self.project), self.before)


if __name__ == "__main__":
    unittest.main()
