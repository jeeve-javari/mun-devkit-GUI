# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
#
# The main scene's script of tests/test_godot_stable_ids.py's project. It
# prints what the game built from its scenes, one line a node, then quits,
# so that what two packs build can be compared line for line.
extends Node3D

## What an animation's first track moves, by the track's type.
const KINDS := {Animation.TYPE_POSITION_3D: "position", Animation.TYPE_ROTATION_3D: "rotation",
		Animation.TYPE_SCALE_3D: "scale", Animation.TYPE_VALUE: "value"}


func _ready() -> void:
	for node in find_children("*", "", true, false):
		var line := "tree %s %s" % [get_path_to(node), node.get_class()]
		if node is Node3D:
			line += " at %s" % (node as Node3D).position
		if node.has_meta("house_tool"):
			line += " house_tool=%s" % node.get_meta("house_tool")
		if node is MeshInstance3D:
			line += _textures((node as MeshInstance3D).mesh)
		if node is AnimationPlayer:
			var player := node as AnimationPlayer
			for name in player.get_animation_list():
				var animation := player.get_animation(name)
				line += " animation %s, %d keys on %s (%s)" % [name, animation.track_get_key_count(0),
						animation.track_get_path(0), KINDS.get(animation.track_get_type(0), "other")]
		print(line)
	get_tree().quit()


# Each surface's texture, with the identifier the game knows its file by.
func _textures(mesh: Mesh) -> String:
	var said := ""
	for surface in (mesh.get_surface_count() if mesh != null else 0):
		var material := mesh.surface_get_material(surface) as BaseMaterial3D
		var texture := material.albedo_texture if material != null else null
		if texture != null:
			var uid := ResourceLoader.get_resource_uid(texture.resource_path)
			said += " texture %s %s" % [texture.resource_path, ResourceUID.id_to_text(uid)]
	return said
