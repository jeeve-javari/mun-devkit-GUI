# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

extends Node
## How a session ends, one case a run (tests/test_godot.py, GodotStop): it
## takes the place of the sample's main.gd in a copy of the sample.
## MUN_STOP_CASE names the case; with none, the game only waits for a stop.

const BLOCKED_MS := 20000   # far beyond every bound: a main thread that does not come back

var _case := OS.get_environment("MUN_STOP_CASE")
var _frames := 0
var _release_at := -1


func _ready() -> void:
	Mun.stop_requested.connect(_on_stop)
	print("stop-probe: case ", _case, "; deadline ", Mun.STOP_DEADLINE_MS, ", hold ", Mun.STOP_HOLD_MS,
			", forced ", Mun.FORCED_EXIT_STATUS, "; requested ", Mun.stop_was_requested(),
			"; handled ", Mun.stop_is_handled(), ", bounded ", Mun.stop_is_bounded())


func _on_stop() -> void:
	print("stop-probe: told; requested ", Mun.stop_was_requested())
	if _case == "release":
		Mun.stop_hold()
		_release_at = _frames + 20
	elif _case == "never-release":
		Mun.stop_hold()
	elif _case == "blocked":
		OS.delay_msec(BLOCKED_MS)


func _process(_delta: float) -> void:
	_frames += 1
	if _frames == _release_at:
		print("stop-probe: released")
		Mun.stop_release()
	if _frames != 5:
		return
	if _case == "quit-3":
		Mun.quit(3)
	elif _case == "quit-blocked":
		Mun.quit(0)
	elif _case == "tree-quit-4":
		get_tree().quit(4)
	else:
		# Tell the simulator the game is running: `mdk sim --stop-when ready` stops it then.
		var mark := FileAccess.open(OS.get_environment("MUN_SIM_READY_FILE"), FileAccess.WRITE)
		if mark != null:
			mark.close()
		if _case == "deaf":
			OS.delay_msec(BLOCKED_MS)


func _exit_tree() -> void:
	print("stop-probe: leaving the tree")
	if _case == "quit-blocked":
		OS.delay_msec(BLOCKED_MS)
