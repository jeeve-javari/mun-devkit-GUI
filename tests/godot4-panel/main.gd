# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

extends Node
## The front display through the adapter, one case a run
## (tests/test_godot_front_display.py): it takes the place of the sample's
## main.gd in a copy of the sample. MUN_PANEL_CASE names the case. Every
## case prints what each call answered, then tells the simulator it is
## ready (`mdk sim --stop-when ready` stops it then).
##
## The pictures are the test's: `ramp`, one byte a pixel, every pixel of
## column x at the value x (0 to 255); `stripes`, the panel's own layout,
## every pixel of row y at the level y % 16.

var _case := OS.get_environment("MUN_PANEL_CASE")
var _panel: RefCounted


func _ready() -> void:
	_panel = Mun.front_display()
	var said := PackedStringArray()
	if _case == "busy":
		said = _flood()
	else:
		said = _calls()
	print("panel-probe: ", "; ".join(said))
	var mark := FileAccess.open(OS.get_environment("MUN_SIM_READY_FILE"), FileAccess.WRITE)
	if mark != null:
		mark.close()


func _constant(name: String) -> int:
	if ClassDB.class_exists("MunFrontDisplay"):
		return ClassDB.class_get_integer_constant("MunFrontDisplay", name)
	return _panel.get_script().get_script_constant_map()[name] if _panel.get_script() != null else -1


func _ramp() -> PackedByteArray:
	var picture := PackedByteArray()
	picture.resize(_constant("PICTURE_BYTES"))
	var width := _constant("WIDTH")
	for at in picture.size():
		picture[at] = at % width
	return picture


func _stripes() -> PackedByteArray:
	var frame := PackedByteArray()
	frame.resize(_constant("FRAME_BYTES"))
	var row_bytes := _constant("WIDTH") / 2
	for at in frame.size():
		var level := (at / row_bytes) % 16
		frame[at] = (level << 4) | level
	return frame


func _calls() -> PackedStringArray:
	var said := PackedStringArray()
	said.append("constants %d %d %d %d %d %d" % [_constant("WIDTH"), _constant("HEIGHT"), _constant("LEVELS"),
			_constant("PICTURE_BYTES"), _constant("FRAME_BYTES"), _constant("EXPIRY_MAX_MS")])
	said.append("class " + _panel.get_class() + (" " + str(ClassDB.class_exists("MunFrontDisplay"))))
	said.append("open " + _panel.open())
	said.append("again " + _panel.open())
	said.append("rate %d" % _panel.rate())
	var ramp := _ramp()
	said.append("short " + _panel.show(ramp.slice(1), 0))
	said.append("long " + _panel.show(ramp + PackedByteArray([0]), 0))
	said.append("negative " + _panel.show(ramp, -1))
	said.append("beyond " + _panel.show(ramp, _constant("EXPIRY_MAX_MS") + 1))
	said.append("short-levels " + _panel.show_levels(_stripes().slice(1), 0))
	if _case == "stripes":
		said.append("ramp " + _panel.show(ramp, 0))
		said.append("stripes " + _panel.show_levels(_stripes(), 0))
	elif _case == "clear":
		said.append("ramp " + _panel.show(ramp, 0))
		said.append("clear " + _panel.clear())
	elif _case == "close":
		said.append("ramp " + _panel.show(ramp, 0))
		_panel.close()
		said.append("after-close " + _panel.show(ramp, 0) + " " + _panel.clear() + " " + str(_panel.rate()))
	else:
		said.append("stripes " + _panel.show_levels(_stripes(), 0))
		said.append("ramp " + _panel.show(ramp, 0))
	return said


## A panel that does not read: every picture is handed over or dropped at
## once, and none is waited for.
func _flood() -> PackedStringArray:
	var said := PackedStringArray()
	said.append("open " + _panel.open())
	var ramp := _ramp()
	var answers := {}
	var slowest := 0
	for i in 200:
		var started := Time.get_ticks_usec()
		var answer: String = _panel.show(ramp, 2000)
		slowest = maxi(slowest, Time.get_ticks_usec() - started)
		answers[answer] = answers.get(answer, 0) + 1
	var words := answers.keys()
	words.sort()
	for word in words:
		said.append("%s %d" % [word, answers[word]])
	said.append("slowest-us %d" % slowest)
	return said
