# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

extends Node
# Starts one wait about 600 ms before the engine's count of milliseconds,
# which has 32 bits, starts again from 0: 2^32 ms after the engine started.
# The console holds the save unanswered, so the wait can only end at its
# limit. CLOCK_PROBE names the wait: "stream", a blocking read of the
# engine module's UNIX-socket stream (its limit is 2,000 ms), or "adapter",
# a save through the adapter with a limit of 2,000 ms. The test runs the
# engine with tests/godot3-clock/shift.c, which brings that moment to a few
# seconds after the start. One line for each fact, for
# tests/test_godot3_build.py to read; times are the engine's microseconds.

const CROSSING_USEC := 4294967296000   # 2^32 ms
const LEAD_USEC := 600000
const LIMIT_MS := 2000
const NAMES := {OK: "OK", ERR_TIMEOUT: "ERR_TIMEOUT", ERR_FILE_EOF: "ERR_FILE_EOF"}


func _ready() -> void:
	var start := OS.get_ticks_usec()
	print("clock: start ", start)
	if start < CROSSING_USEC - 60000000 or start >= CROSSING_USEC - LEAD_USEC:
		print("clock: not where the test put it")
		get_tree().quit()
		return
	while OS.get_ticks_usec() < CROSSING_USEC - LEAD_USEC:
		yield(get_tree(), "idle_frame")
	if OS.get_environment("CLOCK_PROBE") == "stream":
		read_from_the_stream()
	else:
		save_through_the_adapter()


func read_from_the_stream() -> void:
	var peer = ClassDB.instance("StreamPeerUDS")
	print("clock: connect ", NAMES.get(peer.connect_to_host(OS.get_environment("MUN_SAVE_SOCKET")), "?"))
	print("clock: put ", NAMES.get(peer.put_data('{"type":"save","schema":1,"data":{"n":1}}\n'.to_utf8()), "?"))
	var before := OS.get_ticks_usec()
	var got: Array = peer.get_data(1)
	var after := OS.get_ticks_usec()
	print("clock: stream ", NAMES.get(got[0], str(got[0])), " from ", before, " to ", after)
	peer.disconnect_from_host()
	get_tree().quit()


func save_through_the_adapter() -> void:
	var before := OS.get_ticks_usec()
	var result: Dictionary = yield(Mun.save_write({"n": 1}, 1, LIMIT_MS), "completed")
	var after := OS.get_ticks_usec()
	var status := str(result["status"])
	for name in Mun.Status:
		if Mun.Status[name] == result["status"]:
			status = name
	print("clock: adapter ", status, " from ", before, " to ", after)
	get_tree().quit()
