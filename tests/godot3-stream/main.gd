# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

extends Node
# Drives StreamPeerUDS, the UNIX-socket stream of the MUN build of the
# engine, against the session's save service, with the calls that wait: the
# adapter itself only uses the ones that do not. One line for each fact, for
# tests/test_godot3_build.py to read.

const NAMES := {
	OK: "OK", ERR_UNCONFIGURED: "ERR_UNCONFIGURED", ERR_FILE_EOF: "ERR_FILE_EOF", ERR_TIMEOUT: "ERR_TIMEOUT",
	ERR_CANT_CONNECT: "ERR_CANT_CONNECT", ERR_CONNECTION_ERROR: "ERR_CONNECTION_ERROR",
	ERR_INVALID_PARAMETER: "ERR_INVALID_PARAMETER",
}
const STATES := ["none", "connecting", "connected", "error"]
const BLOCK_LIMIT_MS := 2000


func say(what: String, error: int) -> void:
	print("stream: ", what, ": ", NAMES.get(error, str(error)))


func _ready() -> void:
	var peer = ClassDB.instance("StreamPeerUDS")
	var socket := OS.get_environment("MUN_SAVE_SOCKET")
	say("a relative path", peer.connect_to_host("save.sock"))
	var too_long := "/"
	for _n in 200:
		too_long += "x"
	say("a path too long for a socket", peer.connect_to_host(too_long))
	say("no socket there", peer.connect_to_host(socket + ".none"))
	print("stream: then ", STATES[peer.get_status()])
	say("put while not connected", peer.put_data("x".to_utf8()))
	print("stream: available while not connected: ", peer.get_available_bytes())

	say("connect", peer.connect_to_host(socket))
	print("stream: then ", STATES[peer.get_status()])
	say("put", peer.put_data('{"type":"save","schema":1,"data":{"n":1}}\n'.to_utf8()))
	if OS.get_environment("STREAM_WRITE_ON") == "1":
		# The service closes on that request. Writing goes on until the
		# stream says so: an error to read here, where a signal would have
		# ended the game before the next line.
		var written := OK
		var rounds := 0
		while written == OK and rounds < 1000000:
			written = peer.put_data("x".to_utf8())
			rounds += 1
		say("writing to a peer that closed", written)
		print("stream: then ", STATES[peer.get_status()])
		get_tree().quit()
		return
	var started := OS.get_ticks_msec()
	var answer := ""
	var error := OK
	while error == OK and not answer.ends_with("\n"):
		var got: Array = peer.get_data(1)
		error = got[0]
		if error == OK:
			answer += got[1].get_string_from_ascii()
	say("get", error)
	if error == OK:
		print("stream: answer: ", answer.strip_edges())
	elif error == ERR_TIMEOUT:
		print("stream: waited its limit: ", OS.get_ticks_msec() - started >= BLOCK_LIMIT_MS)
	print("stream: then ", STATES[peer.get_status()])
	peer.disconnect_from_host()
	print("stream: after disconnecting: ", STATES[peer.get_status()])
	get_tree().quit()
