# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
#
# For tests/test_godot_stable_ids.py: what a pack holds of each scene the
# scene importer wrote, read as the game reads it, with the pack as res://:
#
#   godot --headless --main-pack PACK --script inspect.gd -- OUT_DIR
#
# For each one it prints a line "scene " and a JSON object: the source file,
# the scene, the paths of its nodes and their identifiers, in the scene's
# order. It writes the scene's bytes to OUT_DIR/NAME.raw, those of a
# compressed one ("RSCC") uncompressed: what follows its magic.
extends SceneTree


func _init() -> void:
	var out := OS.get_cmdline_user_args()[0]
	for source in _scene_imports("res://"):
		var settings := ConfigFile.new()
		settings.load(source + ".import")
		var scene_path: String = settings.get_value("remap", "path", "")
		var scene := load(scene_path) as PackedScene
		var state := scene.get_state()
		var paths := PackedStringArray()
		for i in state.get_node_count():
			paths.append(str(state.get_node_path(i)))
		var ids: PackedInt32Array = scene._get_bundled_scene()["node_ids"]
		_write_raw(FileAccess.get_file_as_bytes(scene_path), out.path_join(scene_path.get_file().get_basename() + ".raw"))
		print("scene ", JSON.stringify({"source": source, "scene": scene_path, "paths": paths, "ids": Array(ids)}))
	quit()


func _scene_imports(folder: String) -> PackedStringArray:
	var found := PackedStringArray()
	for name in DirAccess.get_files_at(folder):
		if name.ends_with(".import"):
			var settings := ConfigFile.new()
			if settings.load(folder.path_join(name)) == OK and settings.get_value("remap", "importer", "") == "scene":
				found.append(folder.path_join(name.trim_suffix(".import")))
	for name in DirAccess.get_directories_at(folder):
		if not name.begins_with("."):
			found.append_array(_scene_imports(folder.path_join(name)))
	return found


# A compressed resource ("RSCC") is Godot's compressed file with another
# magic: read through FileAccess as one, its bytes come out uncompressed.
func _write_raw(data: PackedByteArray, path: String) -> void:
	if data.slice(0, 4).get_string_from_ascii() == "RSCC":
		var copy := path + ".gcpf"
		var file := FileAccess.open(copy, FileAccess.WRITE)
		file.store_buffer("GCPF".to_ascii_buffer())
		file.store_buffer(data.slice(4))
		file.close()
		var packed := FileAccess.open_compressed(copy, FileAccess.READ, FileAccess.COMPRESSION_ZSTD)
		data = packed.get_buffer(packed.get_length())
		packed.close()
		DirAccess.remove_absolute(copy)
	var raw := FileAccess.open(path, FileAccess.WRITE)
	raw.store_buffer(data)
	raw.close()
