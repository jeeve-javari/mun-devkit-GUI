# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0
#
# export-pack.sh's step that enables stable_ids.gd in its copy of a project,
# after the editor plugins the project enables itself:
#
#   godot --headless --path COPY --script enable.gd -- res://FOLDER/plugin.cfg
#
# Godot reads and writes the copy's project.godot itself, whatever its form;
# export-pack.sh puts the game's own file back before the export.
extends SceneTree


func _init() -> void:
	var told := OS.get_cmdline_user_args()
	var enabled: PackedStringArray = ProjectSettings.get_setting("editor_plugins/enabled", PackedStringArray())
	if told.size() != 1 or told[0] in enabled:
		printerr("enable.gd: give the path of one plugin.cfg the project does not enable yet")
		quit(1)
		return
	enabled.append(told[0])
	ProjectSettings.set_setting("editor_plugins/enabled", enabled)
	quit(0 if ProjectSettings.save() == OK else 1)
