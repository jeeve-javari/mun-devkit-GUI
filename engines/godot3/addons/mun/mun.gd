# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0

extends Node
# What a MUN console gives a game session, for Godot 3: the session's
# facts, the save the console restored, and acknowledged saves the console
# keeps (MUN OS docs/runtime.md and docs/saves.md).
#
# Add it as an autoload named `Mun`:
#
#     [autoload]
#     Mun="*res://addons/mun/mun.gd"
#
# It is GDScript only. The console takes a save over a UNIX socket, and
# Godot 3 has no stream for one: the MUN build of the engine adds it
# (StreamPeerUDS, engines/godot3/template). With any other build, the
# editor's included, `save_write` answers UNAVAILABLE and nothing fails.
#
# Outside a MUN session (the editor, a desktop build) every fact is empty
# and the save functions report UNAVAILABLE.

enum Status {
	OK,
	UNAVAILABLE, # Not in a MUN session, this card has no such feature, or the engine build cannot do it.
	NO_SAVE,     # The card holds no save for this game: a new game.
	DAMAGED,     # A save file exists and is not a save this game can read.
	REFUSED,     # The console answered with an error; see `code`.
	TIMEOUT,     # No answer in time; the save may or may not be on the card.
	IO,          # The save could not be read, or the console closed without answering.
	PROTOCOL,    # An answer that cannot be read.
	ARGUMENT,    # A schema below 1, or data that cannot be written as JSON.
	TOO_LARGE,   # The payload exceeds SAVE_MAX_BYTES.
}

# The console's bound on a save's payload, measured as compact JSON in
# UTF-8, which is how a save is written.
const SAVE_MAX_BYTES := 65536
const SAVE_FORMAT := "mun-save/1"
const _SAVE_FILE_MAX_BYTES := 112 * 1024
const _REPLY_MAX_BYTES := 4096
# StreamPeerUDS and its states, by name and number: this script must also
# load in an engine that has no such class.
const _STREAM := "StreamPeerUDS"
const _CONNECTING := 1
const _CONNECTED := 2

# True inside a MUN game session.
var in_session := false
var card_id := ""
var content_version := ""
var session := ""
var runtime_profile := ""
# The card's content, read-only; empty unless the card mounts its content.
var content_dir := ""
# "WIDTHxHEIGHT": the display's mode as the game starts, when the console says.
var display_mode := ""
# The ID of the option of the game's menu ([menu.ID]) the player started it
# from; empty for Play.
var menu_entry := ""
# The console's language, as the console told it (MUN_LANGUAGE): a code of
# two lowercase letters, such as "en" or "es". Empty when none was told:
# outside a session, on a MUN OS that tells games no language, or when what
# was told is not such a code. Read once, as the adapter starts. A console
# tells only languages it has; which of them the game has, and what it
# shows otherwise, is the game's to decide.
var language := ""

var _save_file := ""
var _save_socket := ""
var _said_no_stream := false


func _init() -> void:
	session = OS.get_environment("MUN_SESSION")
	in_session = session != ""
	card_id = OS.get_environment("MUN_CARD_ID")
	content_version = OS.get_environment("MUN_CONTENT_VERSION")
	runtime_profile = OS.get_environment("MUN_RUNTIME_PROFILE")
	content_dir = OS.get_environment("MUN_CONTENT_DIR")
	display_mode = OS.get_environment("MUN_DISPLAY_MODE")
	menu_entry = OS.get_environment("MUN_MENU_ENTRY")
	language = _language_of(OS.get_environment("MUN_LANGUAGE")) if in_session else ""
	_save_file = OS.get_environment("MUN_SAVE_FILE")
	_save_socket = OS.get_environment("MUN_SAVE_SOCKET")


# What the console told, kept only as a language code: two letters a-z. The
# value comes from outside the game, so anything else is taken as nothing told.
static func _language_of(told: String) -> String:
	if told.length() != 2:
		return ""
	for letter in told:
		if letter < "a" or letter > "z":
			return ""
	return told


# The path of a file in the card's content, or "" when there is no content
# or `relative` is not a plain relative path (no leading "/", no "." or
# ".." segment).
func content_path(relative: String) -> String:
	if content_dir == "" or relative == "" or relative.begins_with("/") or relative.ends_with("/"):
		return ""
	for segment in relative.split("/"):
		if segment == "" or segment == "." or segment == "..":
			return ""
	return content_dir.plus_file(relative)


# Reads the save the console restored for this session. Returns a
# Dictionary: `status` (a Status); and on OK, `schema` (the save schema the
# game declared), `recovered` (true when the console handed out the previous
# save because the current one was missing) and `data` (the game's own
# Dictionary, as saved). On DAMAGED, start without it and do not save over
# it unasked: the console keeps it until the player saves on purpose.
#
# Numbers come back as floating point, as JSON has one number type in the
# engine: convert with `int()` what was saved as an integer.
func save_load() -> Dictionary:
	if _save_file == "":
		return {"status": Status.UNAVAILABLE}
	var file := File.new()
	if not file.file_exists(_save_file):
		return {"status": Status.NO_SAVE}
	if file.open(_save_file, File.READ) != OK:
		return {"status": Status.IO}
	if file.get_len() > _SAVE_FILE_MAX_BYTES:
		file.close()
		return {"status": Status.DAMAGED}
	var text := file.get_as_text()
	file.close()
	var parsed := JSON.parse(text)
	if parsed.error != OK or typeof(parsed.result) != TYPE_DICTIONARY:
		return {"status": Status.DAMAGED}
	var envelope: Dictionary = parsed.result
	var format = envelope.get("format")
	var schema = envelope.get("schema")
	# Each type is looked at before its value. A save's content is not to be
	# trusted, and comparing values of two types is a script error: a debug
	# build stops there, and a release build goes on with no defined result.
	if typeof(format) != TYPE_STRING or format != SAVE_FORMAT or typeof(envelope.get("payload")) != TYPE_DICTIONARY \
			or typeof(schema) != TYPE_REAL or schema < 1 or schema != floor(schema):
		return {"status": Status.DAMAGED}
	return {"status": Status.OK, "schema": int(schema), "recovered": envelope.has("recovered_from"),
			"data": envelope["payload"]}


# Asks the console to save `data` under the game's save `schema` (1 or
# more) and waits for its answer across frames: nothing here waits on the
# socket. It always answers on a later frame, so call it with `yield`, from
# a node in the scene tree:
#
#     var result = yield(Mun.save_write(state(), SAVE_SCHEMA), "completed")
#
# The console answers only once the card holds the save, or with the reason
# it does not, so show "saved" only after OK.
#
# Returns a Dictionary: `status`; on OK, `bytes` (what the card now holds,
# or 0 if the console's answer did not say); on REFUSED, `code` (the
# console's stable code: "no_space", "card_removed", "save_busy", ...) and
# `message` (its sentence). After TIMEOUT or IO the
# outcome is unknown until the next start reads the save back. One save at
# a time per session: a second request while one is in flight is refused by
# the console with "save_busy". "save_failed" and "save_busy" are passing:
# the console could not attend this request and nothing was written. Do not
# retry in a loop; offer the save again at the game's next save point.
func save_write(data: Dictionary, schema: int, timeout_ms: int = 25000):
	yield(get_tree(), "idle_frame")
	if schema < 1:
		return {"status": Status.ARGUMENT}
	var payload := JSON.print(data)
	if payload == "" or not payload.begins_with("{"):
		return {"status": Status.ARGUMENT}
	if payload.to_utf8().size() > SAVE_MAX_BYTES:
		return {"status": Status.TOO_LARGE}
	if _save_socket == "":
		return {"status": Status.UNAVAILABLE}
	if not ClassDB.class_exists(_STREAM):
		if not _said_no_stream:
			_said_no_stream = true
			printerr("mun: this engine build has no UNIX-socket stream; the console's save service cannot be reached")
		return {"status": Status.UNAVAILABLE}
	var request: PoolByteArray = ('{"type":"save","schema":%d,"data":%s}\n' % [schema, payload]).to_utf8()
	# The engine's count of microseconds: its count of milliseconds starts
	# again after 49 days, and a deadline past that point would never come.
	var deadline := OS.get_ticks_usec() + int(max(timeout_ms, 1)) * 1000
	var peer = ClassDB.instance(_STREAM)
	if peer.connect_to_host(_save_socket) != OK:
		return {"status": Status.IO}
	while true:
		peer.poll()
		var state: int = peer.get_status()
		if state == _CONNECTED:
			break
		if state != _CONNECTING:
			return {"status": Status.IO}
		if OS.get_ticks_usec() >= deadline:
			peer.disconnect_from_host()
			return {"status": Status.TIMEOUT}
		yield(get_tree(), "idle_frame")
	var sent := 0
	while sent < request.size():
		var put: Array = peer.put_partial_data(request.subarray(sent, request.size() - 1))
		if put[0] != OK:
			peer.disconnect_from_host()
			return {"status": Status.IO}
		sent += int(put[1])
		if sent < request.size():
			if OS.get_ticks_usec() >= deadline:
				peer.disconnect_from_host()
				return {"status": Status.TIMEOUT}
			yield(get_tree(), "idle_frame")
	# The answer is one line of at most _REPLY_MAX_BYTES. No read takes more
	# than that line and its end could be, so the limit holds however the
	# bytes arrive.
	var reply := PoolByteArray()
	var end := -1
	while end < 0:
		peer.poll()
		var available: int = peer.get_available_bytes()
		if available > 0:
			var chunk: Array = peer.get_partial_data(int(min(available, _REPLY_MAX_BYTES + 1 - reply.size())))
			if chunk[0] != OK:
				peer.disconnect_from_host()
				return {"status": Status.IO}
			var bytes: PoolByteArray = chunk[1]
			for index in bytes.size():
				if bytes[index] == 10:
					end = reply.size() + index
					break
			reply.append_array(bytes)
			if end < 0 and reply.size() > _REPLY_MAX_BYTES:
				peer.disconnect_from_host()
				return {"status": Status.PROTOCOL}
		elif peer.get_status() != _CONNECTED:
			return {"status": Status.IO}          # closed without an answer
		if end < 0:
			if OS.get_ticks_usec() >= deadline:
				peer.disconnect_from_host()
				return {"status": Status.TIMEOUT}
			if available <= 0:
				yield(get_tree(), "idle_frame")
	peer.disconnect_from_host()
	if end == 0:
		return {"status": Status.PROTOCOL}
	var parsed := JSON.parse(reply.subarray(0, end - 1).get_string_from_utf8())
	if parsed.error != OK or typeof(parsed.result) != TYPE_DICTIONARY:
		return {"status": Status.PROTOCOL}
	var answer: Dictionary = parsed.result
	var kind = answer.get("type")
	if typeof(kind) != TYPE_STRING or kind != "saved" or typeof(answer.get("ok")) != TYPE_BOOL:
		return {"status": Status.PROTOCOL}
	if answer["ok"]:
		# The card holds the save: that is what `ok` says. The size is a
		# courtesy, and one that cannot be read does not undo the save.
		var size = answer.get("bytes", 0)
		var known: bool = typeof(size) == TYPE_REAL and size >= 0 and size == floor(size) and size <= 1 << 30
		return {"status": Status.OK, "bytes": int(size) if known else 0}
	var error = answer.get("error")
	if typeof(error) != TYPE_DICTIONARY or typeof(error.get("code")) != TYPE_STRING or error["code"] == "":
		return {"status": Status.PROTOCOL}
	return {"status": Status.REFUSED, "code": error["code"], "message": str(error.get("message", ""))}


# A short name for a status, for logs.
func status_name(status: int) -> String:
	return Status.keys()[status].to_lower() if status >= 0 and status < Status.size() else "unknown"
