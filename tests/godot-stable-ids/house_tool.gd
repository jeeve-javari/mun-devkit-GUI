# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
#
# The editor plugin of tests/test_godot_stable_ids.py's project, enabled in
# its project.godot as a game's own plugins are: it marks the root of every
# scene the scene importer writes, so the test can tell that the project's
# plugin took part in the import of the scenes in the pack.
@tool
extends EditorPlugin

var _mark := Mark.new()


func _enter_tree() -> void:
	add_scene_post_import_plugin(_mark)


func _exit_tree() -> void:
	remove_scene_post_import_plugin(_mark)


class Mark:
	extends EditorScenePostImportPlugin

	func _post_process(scene: Node) -> void:
		scene.set_meta("house_tool", "seen")
