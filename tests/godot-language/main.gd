# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

extends Control
# What the adapter keeps of the language a console tells, run in place of a
# sample's main scene script by tests/test_godot.py (Godot 4) and
# tests/test_godot3.py (Godot 3); the same GDScript for both.
#
# First what the autoload read as the session began, then a fresh adapter
# for each value of PROBE_TOLD ("|" between them) told in a session, one
# told empty, and one told outside a session. Each line says what was told
# and what the adapter kept, both in brackets.


func _ready() -> void:
	print("language-probe: autoload -> [", Mun.language, "]")
	var adapter = load("res://addons/mun/mun.gd")
	for told in OS.get_environment("PROBE_TOLD").split("|"):
		OS.set_environment("MUN_LANGUAGE", told)
		_say(adapter, "[" + told + "]")
	OS.set_environment("MUN_LANGUAGE", "")
	_say(adapter, "empty")
	OS.set_environment("MUN_SESSION", "")
	OS.set_environment("MUN_LANGUAGE", "es")
	_say(adapter, "outside")
	get_tree().quit()


func _say(adapter, case: String) -> void:
	var mun = adapter.new()
	print("language-probe: ", case, " -> [", mun.language, "]")
	mun.free()
