# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
#
# export-pack.sh's step between the import and the export of a project with
# 3D models. Godot 4.7.2 gives each node of a scene its scene importer writes
# (from a glTF, GLB, FBX or Collada file, or an OBJ file imported as a scene)
# a random identifier, drawn again at every import, so two exports of the
# same files differ in those bytes. This plugin writes each such scene again
# with identifiers derived from the source file's path and the node's path,
# and leaves every other byte as the importer wrote it.
#
# It is an editor plugin because only inside the editor does Godot know the
# identifiers (uid://) of the files a scene refers to, its textures for
# instance, and write them back into the scene: a script started with
# --script writes none. It acts only in the editor session export-pack.sh
# starts on its copy of the project, which names the file to report to in
# MUN_STABLE_IDS_REPORT; enabled anywhere else, it does nothing.
#
# The report has one line a source file, its fields separated by tabs:
# "scene", the source file, the scene written, its node count and the MD5 of
# the file written. A file the editor could not import is "skipped", with the
# reason: it is left as the editor left it, as the export takes it without
# this step. Then "done" and the number of scenes written. On a failure the
# line is "error", the source file and the reason, and there is no "done".
@tool
extends EditorPlugin

## How long the editor may take to look at the project before the step gives up.
const LOOK_LIMIT_MS := 600000


func _enter_tree() -> void:
	var report := OS.get_environment("MUN_STABLE_IDS_REPORT")
	if not report.is_empty():
		_run.call_deferred(report)


func _run(report: String) -> void:
	var files := EditorInterface.get_resource_filesystem()
	var own := (get_script() as Script).resource_path.get_base_dir()
	var started := Time.get_ticks_msec()
	# The editor may not have begun its first look at the project when the
	# plugin enters: wait until that look is over and has seen this folder.
	while files.is_scanning() or files.is_importing() or files.get_filesystem_path(own) == null:
		if Time.get_ticks_msec() - started > LOOK_LIMIT_MS:
			_finish(report, PackedStringArray([_error("res://", "the editor did not finish looking at the project")]))
			return
		await get_tree().process_frame
	var imports := {}
	_scene_imports(files.get_filesystem(), imports)
	var sources := PackedStringArray(imports.keys())
	sources.sort()
	var lines := PackedStringArray()
	for source in sources:
		if imports[source]:
			lines.append(_stabilise(source))
		else:
			lines.append("skipped\t%s\tthe editor could not import it, and it is exported as the editor leaves it" % source)
	if not Array(lines).any(func(line: String) -> bool: return line.begins_with("error\t")):
		lines.append("done\t%d" % Array(lines).filter(func(line: String) -> bool: return line.begins_with("scene\t")).size())
	_finish(report, lines)


func _finish(report: String, lines: PackedStringArray) -> void:
	var file := FileAccess.open(report, FileAccess.WRITE)
	if file != null:
		file.store_string("\n".join(lines) + "\n")
		file.close()
	var done := file != null and lines.size() > 0 and lines[lines.size() - 1].begins_with("done\t")
	get_tree().quit(0 if done else 1)


func _error(source: String, reason: String) -> String:
	return "error\t%s\t%s" % [source, reason]


# Every file the scene importer imports, with whether its import worked, in
# the folders the editor looks at (it skips hidden ones and .gdignore).
func _scene_imports(folder: EditorFileSystemDirectory, found: Dictionary) -> void:
	for i in folder.get_file_count():
		var path := folder.get_file_path(i)
		var settings := ConfigFile.new()
		if settings.load(path + ".import") == OK and settings.get_value("remap", "importer", "") == "scene":
			found[path] = folder.get_file_import_is_valid(i)
	for i in folder.get_subdir_count():
		_scene_imports(folder.get_subdir(i), found)


func _stabilise(source: String) -> String:
	var settings := ConfigFile.new()
	settings.load(source + ".import")
	var dest: String = settings.get_value("remap", "path", "")
	var dests: PackedStringArray = settings.get_value("deps", "dest_files", PackedStringArray())
	if not dest.ends_with(".scn") or dests != PackedStringArray([dest]):
		return _error(source, "its import wrote other than one scene (%s)" % ", ".join(dests))
	# The record the editor compares the scene with, to tell whether to import the file again.
	var record := dest.get_basename() + ".md5"
	var said := FileAccess.get_file_as_string(record)
	var before := FileAccess.get_md5(dest)
	if before.is_empty() or said.find('dest_md5="%s"' % before) < 0:
		return _error(source, "its scene is not the one the editor's import recorded")
	var scene := ResourceLoader.load(dest, "PackedScene", ResourceLoader.CACHE_MODE_IGNORE) as PackedScene
	if scene == null:
		return _error(source, "the scene its import wrote cannot be read")
	var state := scene.get_state()
	var ids := PackedInt32Array()
	var taken := {}
	for i in state.get_node_count():
		ids.append(_derived(source, str(state.get_node_path(i)), taken))
	var bundled: Dictionary = scene._get_bundled_scene()
	if PackedInt32Array(bundled.get("node_ids", PackedInt32Array())).size() != ids.size():
		return _error(source, "the scene does not give each of its nodes an identifier")
	bundled["node_ids"] = ids
	# Written as the importer wrote it: a new scene, and its built-in resources
	# without the names the importer's save gave them, which the saver draws
	# again, in the same order, from a generator it seeds with the scene's path
	# (Resource::seed_scene_unique_id), so they come out the same.
	var fresh := PackedScene.new()
	fresh._set_bundled_scene(bundled)
	_forget_names(bundled.get("variants", []), {})
	var compressed := FileAccess.get_file_as_bytes(dest).slice(0, 4).get_string_from_ascii() == "RSCC"
	if ResourceSaver.save(fresh, dest, ResourceSaver.FLAG_COMPRESS if compressed else 0) != OK:
		return _error(source, "its scene cannot be written again")
	var after := FileAccess.get_md5(dest)
	var file := FileAccess.open(record, FileAccess.WRITE)
	if file == null:
		return _error(source, "the editor's record of its import cannot be written")
	file.store_string(said.replace('dest_md5="%s"' % before, 'dest_md5="%s"' % after))
	file.close()
	return "scene\t%s\t%s\t%d\t%s" % [source, dest, ids.size(), after]


# A positive, non-zero identifier, as PackedScene.pack() draws them, from the
# two paths: the first 4 bytes of the SHA-256 of "SOURCE\nNODE\nATTEMPT", read
# little-endian, the top bit cleared. The next attempt, for one already taken
# in the scene or for 0.
func _derived(source: String, node: String, taken: Dictionary) -> int:
	var attempt := 0
	while true:
		var id := ("%s\n%s\n%d" % [source, node, attempt]).sha256_buffer().decode_u32(0) & 0x7FFFFFFF
		if id != 0 and not taken.has(id):
			taken[id] = true
			return id
		attempt += 1
	return 0


# Clear the scene-unique name of every built-in resource reachable from `value`.
func _forget_names(value: Variant, seen: Dictionary) -> void:
	if value is Resource:
		var resource: Resource = value
		if seen.has(resource) or (resource.resource_path != "" and not resource.resource_path.contains("::")):
			return
		seen[resource] = true
		resource.resource_scene_unique_id = ""
		for property in resource.get_property_list():
			if property["usage"] & PROPERTY_USAGE_STORAGE:
				_forget_names(resource.get(property["name"]), seen)
	elif value is Array:
		for item in value:
			_forget_names(item, seen)
	elif value is Dictionary:
		for key in value:
			_forget_names(key, seen)
			_forget_names(value[key], seen)
