# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0

extends Control
# MUN Hello for Godot 3: the same small game as the native sample, through
# the Godot 3 adapter. A count the player changes, a sound on each change, a
# save the console confirms, and a clean exit.
#
# Controls: Up/Down or the D-pad or left stick change the count; Enter,
# Space or the south button save; Escape or the east button quit.
#
# For automated checks, variables the console never sets:
#   MUN_HELLO_SCRIPT="up up save wait quit"   one step a frame: up, down,
#   save, wait (for the save's answer), idle:N, quit, fail (exit code 3),
#   ready (tell the simulator the game is in its loop: `mdk sim --stop-when
#   ready` then stops it as a console does), told (the same once a save has
#   been answered and counted).
#   MUN_HELLO_SAVE_TIMEOUT_MS=N   how long a save waits for its answer.
#   MUN_HELLO_CAPTURE=FILE   write the last frame drawn to FILE, as a PPM
#   image, when the game exits.

const SAVE_SCHEMA := 1
const COUNT_MAX := 9999
const WIDTH := 1920.0

var count := 0
var saves := 0
var dirty := false
var saving := false
var _script_steps := []
var _script_idle := 0
var _stick_held := 0
var _count_label: Label
var _save_label: Label
var _blip: AudioStreamPlayer


func _ready() -> void:
	# A desktop build is asked before its window closes, and the game then
	# leaves by its own way out. A console's stop is different: see _exit_tree.
	get_tree().set_auto_accept_quit(false)
	_build_screen()
	_blip = AudioStreamPlayer.new()
	_blip.stream = _tone(880.0, 0.07)
	add_child(_blip)
	print("hello-mun-godot3: ", "in a MUN session" if Mun.in_session else "not in a MUN session",
			"; card ", Mun.card_id, ", version ", Mun.content_version, ", profile ", Mun.runtime_profile,
			", display ", Mun.display_mode, ", menu entry ", Mun.menu_entry if Mun.menu_entry else "-",
			", language ", Mun.language if Mun.language else "-", "; engine ", Engine.get_version_info()["string"],
			", video ", OS.get_video_driver_name(OS.get_current_video_driver()), ", window ", OS.window_size)
	_restore()
	for step in OS.get_environment("MUN_HELLO_SCRIPT").replace(",", " ").split(" ", false):
		_script_steps.append(step)
	_blip.play()   # one sound at start: a silent television is a finding
	_show()


func _restore() -> void:
	var loaded := Mun.save_load()
	var status: int = loaded["status"]
	var text := "NEW GAME"
	if status == Mun.Status.OK:
		var data: Dictionary = loaded["data"]
		if loaded["schema"] == SAVE_SCHEMA and typeof(data.get("count")) == TYPE_REAL \
				and typeof(data.get("saves")) == TYPE_REAL:
			count = int(clamp(data["count"], 0, COUNT_MAX))
			saves = int(max(data["saves"], 0))
			text = "RESTORED THE PREVIOUS SAVE" if loaded["recovered"] else "PROGRESS RESTORED"
		else:
			text = "SAVE OF SCHEMA %d NOT UNDERSTOOD" % loaded["schema"]
	elif status == Mun.Status.UNAVAILABLE:
		text = "NOT IN A MUN SESSION"
	elif status != Mun.Status.NO_SAVE:
		text = "THE SAVED PROGRESS IS DAMAGED"
	_save_label.text = text
	print("hello-mun-godot3: restore: ", Mun.status_name(status), " (count ", count, ", saves ", saves, ")")


func _change(delta: int) -> void:
	var next := int(clamp(count + delta, 0, COUNT_MAX))
	if next == count:
		return
	count = next
	dirty = true
	_blip.play()
	_show()


func _save() -> void:
	if saving:
		return   # one save at a time: the console would answer save_busy
	saving = true
	var saved_count := count
	var data := {"count": saved_count, "saves": saves + 1}
	_save_label.text = "SAVE: WRITING..."
	print("hello-mun-godot3: save requested: ", JSON.print(data))
	var patience := OS.get_environment("MUN_HELLO_SAVE_TIMEOUT_MS")
	var result: Dictionary = yield(Mun.save_write(data, SAVE_SCHEMA, int(patience) if patience != "" else 25000), "completed")
	saving = false
	if result["status"] == Mun.Status.OK:
		saves += 1
		dirty = count != saved_count   # the player may have moved on meanwhile
		_save_label.text = "PROGRESS SAVED (%d BYTES)" % result["bytes"]
		print("hello-mun-godot3: save confirmed: ", result["bytes"], " bytes")
	else:
		var why: String = result.get("code", Mun.status_name(result["status"]))
		_save_label.text = "NOT SAVED: " + why.to_upper()
		print("hello-mun-godot3: save not confirmed: ", Mun.status_name(result["status"]), " (",
				result.get("code", ""), ") ", result.get("message", ""))
	_show()


func _quit(code: int = 0) -> void:
	print("hello-mun-godot3: exit ", code, "; count ", count, ", saves confirmed ", saves)
	var capture := OS.get_environment("MUN_HELLO_CAPTURE")
	if capture != "":
		_capture(capture)
	get_tree().quit(code)


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed:
		match event.scancode:
			KEY_UP: _change(+1)
			KEY_DOWN: _change(-1)
			KEY_ENTER, KEY_KP_ENTER, KEY_SPACE:
				if not event.echo:
					_save()
			KEY_ESCAPE: _quit()
	elif event is InputEventJoypadButton and event.pressed:
		match event.button_index:
			JOY_DPAD_UP: _change(+1)
			JOY_DPAD_DOWN: _change(-1)
			JOY_BUTTON_0, JOY_START: _save()   # button 0 is the south button, whatever is printed on it
			JOY_BUTTON_1: _quit()


func _notification(what: int) -> void:
	if what == MainLoop.NOTIFICATION_WM_QUIT_REQUEST:
		_quit()


# The last code of the game that runs, however it ends. On a console's stop
# the engine build ends its loop without asking the game, so this is the
# only place that sees it: keep it short, and do not start a save here.
func _exit_tree() -> void:
	print("hello-mun-godot3: leaving; count ", count, ", saves confirmed ", saves)


func _process(_delta: float) -> void:
	# The left stick behaves as a D-pad that repeats while it is held.
	var y := 0.0
	for pad in Input.get_connected_joypads():
		y = Input.get_joy_axis(pad, JOY_AXIS_1)
		break
	if abs(y) > 0.5:
		if _stick_held % 11 == 0:
			_change(-1 if y > 0 else +1)
		_stick_held += 1
	else:
		_stick_held = 0
	_play_script()


func _play_script() -> void:
	if _script_idle > 0:
		_script_idle -= 1
		return
	if _script_steps.empty():
		return
	var step: String = _script_steps[0]
	if (step == "wait" or step == "told") and saving:
		return   # stay on this step until the save is answered
	_script_steps.pop_front()
	if step == "up":
		_change(+1)
	elif step == "down":
		_change(-1)
	elif step == "save":
		_save()
	elif step == "quit":
		_quit()
	elif step == "fail":
		_quit(3)
	elif step == "ready" or step == "told":
		var mark := File.new()
		if mark.open(OS.get_environment("MUN_SIM_READY_FILE"), File.WRITE) == OK:
			mark.close()
	elif step.begins_with("idle:"):
		_script_idle = int(step.trim_prefix("idle:"))


# ------------------------------------------------------------------ picture and sound

# The engine's built-in font has one small size, so a line is made larger by
# scaling its label: `scale` times the font, centred across the screen.
func _label(text: String, scale: float, y: float, colour: Color) -> Label:
	var label := Label.new()
	label.text = text
	label.align = Label.ALIGN_CENTER
	label.add_color_override("font_color", colour)
	label.rect_position = Vector2(0, y)
	label.rect_size = Vector2(WIDTH / scale, 0)
	label.rect_scale = Vector2(scale, scale)
	add_child(label)
	return label


func _build_screen() -> void:
	var ink := Color("#EFE9DD")
	var accent := Color("#E39A63")
	var background := ColorRect.new()
	background.color = Color("#16202B")
	background.set_anchors_and_margins_preset(Control.PRESET_WIDE)
	add_child(background)
	var bar := ColorRect.new()
	bar.color = accent
	bar.rect_size = Vector2(WIDTH, 20)
	add_child(bar)
	_label("MUN HELLO (GODOT 3)", 5, 80, ink)
	_count_label = _label("0", 22, 250, accent)
	_save_label = _label("", 3.5, 700, ink)
	_label("UP/DOWN: CHANGE    ENTER OR A: SAVE    ESC OR B: QUIT", 2.5, 880, ink)
	_label("GAME %s  VERSION %s  PROFILE %s  DISPLAY %s  GODOT %s" % [
			Mun.card_id if Mun.card_id else "-", Mun.content_version if Mun.content_version else "-",
			Mun.runtime_profile if Mun.runtime_profile else "-", Mun.display_mode if Mun.display_mode else "-",
			Engine.get_version_info()["string"]], 2, 960, ink.darkened(0.4))


func _show() -> void:
	_count_label.text = "%d%s" % [count, " *" if dirty else ""]


# A short tone as a sound the engine can play: 16-bit mono at 48 kHz.
func _tone(frequency: float, seconds: float) -> AudioStreamSample:
	var rate := 48000
	var frames := int(rate * seconds)
	var samples := StreamPeerBuffer.new()
	for n in frames:
		var envelope := min(1.0, min(n / 240.0, (frames - n) / 960.0))
		samples.put_16(int(32767.0 * 0.5 * envelope * sin(TAU * frequency * n / rate)))
	var stream := AudioStreamSample.new()
	stream.format = AudioStreamSample.FORMAT_16_BITS
	stream.mix_rate = rate
	stream.data = samples.data_array
	return stream


# The frame on the screen, as a binary PPM (P6): a format read without a library.
func _capture(path: String) -> void:
	var image := get_viewport().get_texture().get_data()
	image.flip_y()
	image.convert(Image.FORMAT_RGB8)
	var file := File.new()
	if file.open(path, File.WRITE) != OK:
		print("hello-mun-godot3: cannot write ", path)
		return
	file.store_string("P6\n%d %d\n255\n" % [image.get_width(), image.get_height()])
	file.store_buffer(image.get_data())
	file.close()
	print("hello-mun-godot3: frame written: ", image.get_width(), "x", image.get_height())
