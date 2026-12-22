# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0

extends Node
## What a MUN console gives a game session, for Godot 4.7: the session's
## facts, the save the console restored, and acknowledged saves the console
## keeps (MUN OS docs/runtime.md and docs/saves.md).
##
## Add it as an autoload named `Mun`:
##
##     [autoload]
##     Mun="*res://addons/mun/mun.gd"
##
## It is GDScript only: the engine's own UNIX-socket stream (StreamPeerUDS)
## speaks the console's save protocol, so no native code is needed for saves.
##
## Outside a MUN session (the editor, a desktop build) every fact is empty
## and the save functions report UNAVAILABLE; nothing fails.
##
## How the game ends is here too. A console stops a game with SIGTERM and
## kills it three seconds later. The MUN build of the engine turns that stop
## into `stop_requested` and the scene tree's own quit with status 0, and
## bounds every end: STOP_DEADLINE_MS after a stop, or after quit(), a
## process that is still there is ended with FORCED_EXIT_STATUS, so an end
## that hangs never keeps the console waiting and is never taken for a clean
## one. On another engine build (the editor, a desktop export) no stop is
## told, the holds do nothing and quit() is the scene tree's.

## The console asked the game to end. Emitted once, on the main thread;
## unless a hold is taken (stop_hold), the scene tree quits in this frame.
signal stop_requested

enum Status {
	OK,
	UNAVAILABLE, ## Not in a MUN session, or this card has no such feature.
	NO_SAVE,     ## The card holds no save for this game: a new game.
	DAMAGED,     ## A save file exists and is not a save this game can read.
	REFUSED,     ## The console answered with an error; see `code`.
	TIMEOUT,     ## No answer in time; the save may or may not be on the card.
	IO,          ## The socket failed, or the console closed it without answering.
	PROTOCOL,    ## An answer that cannot be read.
	ARGUMENT,    ## A schema below 1, or data that cannot be written as JSON.
	TOO_LARGE,   ## The payload exceeds SAVE_MAX_BYTES.
}

## The console's bound on a save's payload, measured as compact JSON in
## UTF-8, which is how this adapter writes it. (The previews before MUN OS
## v0.1.0-dev.5 counted every character outside ASCII as six bytes and could
## refuse a payload under this bound with "save_too_large".)
const SAVE_MAX_BYTES := 65536
const SAVE_FORMAT := "mun-save/1"
## After a stop or quit(), how long the process may take to end by itself.
const STOP_DEADLINE_MS := 2500
## After a stop, how long holds keep the scene tree from quitting.
const STOP_HOLD_MS := 1000
## The exit status of a process the engine had to end. A game does not use
## it for an exit of its own.
const FORCED_EXIT_STATUS := 70
const _SAVE_FILE_MAX_BYTES := 112 * 1024
const _REPLY_MAX_BYTES := 4096

## True inside a MUN game session.
var in_session := false
var card_id := ""
var content_version := ""
var session := ""
var runtime_profile := ""
## The card's content, read-only; empty unless the card mounts its content.
var content_dir := ""
## "WIDTHxHEIGHT": the display's mode as the game starts, when the console says.
var display_mode := ""
## The ID of the option of the game's menu ([menu.ID]) the player started it
## from; empty for Play.
var menu_entry := ""
## The console's language, as the console told it (MUN_LANGUAGE): a code of
## two lowercase letters, such as "en" or "es". Empty when none was told:
## outside a session, on a MUN OS that tells games no language, or when what
## was told is not such a code. Read once, as the adapter starts. A console
## tells only languages it has; which of them the game has, and what it
## shows otherwise, is the game's to decide.
var language := ""

var _save_file := ""
var _save_socket := ""
## The MUN build's own session object; null on any other engine build.
var _engine: Object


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
	if Engine.has_singleton("MunSession"):
		_engine = Engine.get_singleton("MunSession")
		_engine.connect("stop_requested", _on_stop_requested)


# What the console told, kept only as a language code: two letters a-z. The
# value comes from outside the game, so anything else is taken as nothing told.
static func _language_of(told: String) -> String:
	if told.length() != 2:
		return ""
	for letter in told:
		if letter < "a" or letter > "z":
			return ""
	return told


func _on_stop_requested() -> void:
	stop_requested.emit()


## True once the console has asked the game to end.
func stop_was_requested() -> bool:
	return _engine != null and _engine.stop_was_requested()


## True when a console's stop reaches the game as `stop_requested` and the
## scene tree's quit. False on another engine build, and in the MUN build
## when what it needs could not be set up (it says why on standard error):
## a stop then ends the game by the signal.
func stop_is_handled() -> bool:
	return _engine != null and _engine.stop_is_handled()


## True when every end of the process is bounded by STOP_DEADLINE_MS.
## False on another engine build, and in the MUN build when the thread that
## enforces the bound could not be started (said on standard error): an end
## that hangs then lasts until the console kills the game.
func stop_is_bounded() -> bool:
	return _engine != null and _engine.stop_is_bounded()


## Keeps the scene tree from quitting at a stop until stop_release(): for
## work that should finish first, such as a save the console has not
## answered yet. Take it before the work starts, or while `stop_requested`
## is emitted. Holds count: each needs its release. They hold for
## STOP_HOLD_MS after the stop at most; then the game ends all the same,
## cleanly, and what was pending is settled at the next start.
func stop_hold() -> void:
	if _engine != null:
		_engine.stop_hold()


func stop_release() -> void:
	if _engine != null:
		_engine.stop_release()


## The game's own quit, with `status` (0 to 255) as its exit status: the
## scene tree's quit, bounded by STOP_DEADLINE_MS in the MUN build.
func quit(status: int = 0) -> void:
	if _engine != null:
		_engine.quit(status)
	else:
		get_tree().quit(status)


## The console's front display, EXPERIMENTAL as it is in MUN OS: a new
## object with open(), show(picture, expiry_ms), show_levels(frame,
## expiry_ms), clear(), rate() and close() (docs/front-display.md). Each
## call answers a word: "ok", "busy" (that picture was dropped; send the
## next when it is due), "unavailable" (no panel this session, or it went),
## "protocol", "argument" (a picture of the wrong size, an expiry out of
## range; nothing was sent) or "no_memory". A game declares the panel in
## mun-project.toml ([front_display]), opens it once as it starts, sends at
## most rate() pictures a second, sends a picture that matters again while
## it does, and clears and closes it as it quits (a picture still up after
## close() stays until its expiry or the session's end). open() waits about
## 100 ms at most; no other call waits.
##
## On another engine build (the editor, a desktop export) the object is the
## one below: the same checks of its arguments, and "unavailable" otherwise,
## so a game needs no test of its own.
func front_display() -> RefCounted:
	if ClassDB.class_exists("MunFrontDisplay"):
		return ClassDB.instantiate("MunFrontDisplay")
	return NoFrontDisplay.new()


## The front display of an engine build without one.
class NoFrontDisplay:
	extends RefCounted

	const WIDTH := 256
	const HEIGHT := 64
	const LEVELS := 16
	const PICTURE_BYTES := WIDTH * HEIGHT
	const FRAME_BYTES := WIDTH * HEIGHT / 2
	const EXPIRY_MAX_MS := 600000

	var _opened := false

	func open() -> String:
		if _opened:
			return "argument"
		_opened = true
		return "unavailable"

	func show(picture: PackedByteArray, expiry_ms: int) -> String:
		return _sent(picture.size() == PICTURE_BYTES, expiry_ms)

	func show_levels(frame: PackedByteArray, expiry_ms: int) -> String:
		return _sent(frame.size() == FRAME_BYTES, expiry_ms)

	func clear() -> String:
		return "unavailable"

	func rate() -> int:
		return 0

	func close() -> void:
		pass

	func _sent(sized: bool, expiry_ms: int) -> String:
		return "unavailable" if sized and expiry_ms >= 0 and expiry_ms <= EXPIRY_MAX_MS else "argument"


## The path of a file in the card's content, or "" when there is no content
## or `relative` is not a plain relative path (no leading "/", no "." or
## ".." segment).
func content_path(relative: String) -> String:
	if content_dir == "" or relative == "" or relative.begins_with("/") or relative.ends_with("/"):
		return ""
	for segment in relative.split("/"):
		if segment == "" or segment == "." or segment == "..":
			return ""
	return content_dir.path_join(relative)


## Reads the save the console restored for this session. Returns a
## Dictionary: `status` (a Status); and on OK, `schema` (the save schema the
## game declared), `recovered` (true when the console handed out the previous
## save because the current one was missing) and `data` (the game's own
## Dictionary, as saved). On DAMAGED, start without it and do not save over
## it unasked: the console keeps it until the player saves on purpose.
func save_load() -> Dictionary:
	if _save_file == "":
		return {"status": Status.UNAVAILABLE}
	if not FileAccess.file_exists(_save_file):
		return {"status": Status.NO_SAVE}
	var file := FileAccess.open(_save_file, FileAccess.READ)
	if file == null:
		return {"status": Status.IO}
	if file.get_length() > _SAVE_FILE_MAX_BYTES:
		return {"status": Status.DAMAGED}
	var text := file.get_as_text()
	file.close()
	var json := JSON.new()
	if json.parse(text) != OK or typeof(json.data) != TYPE_DICTIONARY:
		return {"status": Status.DAMAGED}
	var envelope: Dictionary = json.data
	var schema = envelope.get("schema")
	if envelope.get("format") != SAVE_FORMAT or typeof(envelope.get("payload")) != TYPE_DICTIONARY \
			or typeof(schema) != TYPE_FLOAT or schema < 1 or schema != floor(schema):
		return {"status": Status.DAMAGED}
	return {"status": Status.OK, "schema": int(schema), "recovered": envelope.has("recovered_from"),
			"data": envelope["payload"]}


## Asks the console to save `data` under the game's save `schema` (1 or
## more) and waits for its answer without blocking frames: call it with
## `await`. The console answers only once the card holds the save, or with
## the reason it does not, so show "saved" only after OK.
##
## Returns a Dictionary: `status`; on OK, `bytes` (what the card now holds);
## on REFUSED, `code` (the console's stable code: "no_space", "card_removed",
## "save_busy", ...) and `message` (its sentence). After TIMEOUT or IO the
## outcome is unknown until the next start reads the save back. One save at
## a time per session: a second request while one is in flight is refused by
## the console with "save_busy". "save_failed" and "save_busy" are passing:
## the console could not attend this request and nothing was written. Do not
## retry in a loop; offer the save again at the game's next save point.
func save_write(data: Dictionary, schema: int, timeout_ms: int = 25000) -> Dictionary:
	if schema < 1:
		return {"status": Status.ARGUMENT}
	if _save_socket == "":
		return {"status": Status.UNAVAILABLE}
	var payload := JSON.stringify(data)
	if payload == "" or not payload.begins_with("{"):
		return {"status": Status.ARGUMENT}
	if payload.to_utf8_buffer().size() > SAVE_MAX_BYTES:
		return {"status": Status.TOO_LARGE}
	var request := ('{"type":"save","schema":%d,"data":%s}\n' % [schema, payload]).to_utf8_buffer()
	var deadline := Time.get_ticks_msec() + maxi(timeout_ms, 1)
	var peer := StreamPeerUDS.new()
	if peer.connect_to_host(_save_socket) != OK:
		return {"status": Status.IO}
	while true:
		peer.poll()
		var state := peer.get_status()
		if state == StreamPeerSocket.STATUS_CONNECTED:
			break
		if state != StreamPeerSocket.STATUS_CONNECTING:
			return {"status": Status.IO}
		if Time.get_ticks_msec() >= deadline:
			peer.disconnect_from_host()
			return {"status": Status.TIMEOUT}
		await get_tree().process_frame
	if peer.put_data(request) != OK:
		peer.disconnect_from_host()
		return {"status": Status.IO}
	var reply := PackedByteArray()
	while true:
		peer.poll()
		var available := peer.get_available_bytes()
		if available > 0:
			var chunk: Array = peer.get_data(available)
			if chunk[0] != OK:
				peer.disconnect_from_host()
				return {"status": Status.IO}
			reply.append_array(chunk[1])
			if reply.find(10) >= 0:
				break
			if reply.size() > _REPLY_MAX_BYTES:
				peer.disconnect_from_host()
				return {"status": Status.PROTOCOL}
		elif peer.get_status() != StreamPeerSocket.STATUS_CONNECTED:
			return {"status": Status.IO}          # closed without an answer
		elif Time.get_ticks_msec() >= deadline:
			peer.disconnect_from_host()
			return {"status": Status.TIMEOUT}
		else:
			await get_tree().process_frame
	peer.disconnect_from_host()
	var json := JSON.new()
	if json.parse(reply.slice(0, reply.find(10)).get_string_from_utf8()) != OK or typeof(json.data) != TYPE_DICTIONARY:
		return {"status": Status.PROTOCOL}
	var answer: Dictionary = json.data
	if answer.get("type") != "saved" or typeof(answer.get("ok")) != TYPE_BOOL:
		return {"status": Status.PROTOCOL}
	if answer["ok"]:
		return {"status": Status.OK, "bytes": int(answer.get("bytes", 0))}
	var error = answer.get("error")
	if typeof(error) != TYPE_DICTIONARY or typeof(error.get("code")) != TYPE_STRING or error["code"] == "":
		return {"status": Status.PROTOCOL}
	return {"status": Status.REFUSED, "code": error["code"], "message": str(error.get("message", ""))}


## A short name for a status, for logs.
func status_name(status: int) -> String:
	return Status.keys()[status].to_lower() if status >= 0 and status < Status.size() else "unknown"
