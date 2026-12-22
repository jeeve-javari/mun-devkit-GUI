# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0
# MUN Hello for Godot 4. Built by `mdk build` inside the SDK environment.
# The entry is the MUN build of the engine, which
# engines/godot/template/build.sh makes once; the card's content is the
# game's pack, exported from game/ by the pinned editor.
MUN_DEVKIT ?= ../..
BUILD      ?= build
# ENGINE=mun-godot4-gl is the build with the OpenGL renderer and no Vulkan.
ENGINE     ?= mun-godot4
VERSION    := $(shell sed -n 's/^version=//p' $(MUN_DEVKIT)/engines/godot/fetch.sh)
BUILT       = $(MUN_DEVKIT)/.local/godot/$(VERSION)/mun/$(ENGINE)
# The command each of the engine's objects was compiled with, which
# `mdk check` reads beside the entry: build/compile-commands.json.
COMMANDS    = $(dir $(BUILT))compile-commands-$(ENGINE).json

all: $(BUILD)/mun-godot4 $(BUILD)/content/game.pck licenses

# Looked at every time, by content: the entry is the engine that ENGINE names now,
# with the commands it was compiled with.
$(BUILD)/mun-godot4: $(BUILT) FORCE
	mkdir -p $(BUILD)
	@test -f $(COMMANDS) || { echo "$(COMMANDS) is not there: build the engine again with engines/godot/template/build.sh" >&2; exit 1; }
	cp $(COMMANDS) $(BUILD)/compile-commands.json
	cmp -s $(BUILT) $@ || cp $(BUILT) $@

$(BUILT):
	@echo "The MUN build of the engine is not there: run engines/godot/template/build.sh" >&2
	@exit 1

# Exported again every time, from the folder as it is now.
#
# game/addons/mun is a link to the devkit's adapter, so that the sample has
# the adapter as it is. The build environment sees this folder alone and the
# link leads nowhere there: the project is staged with the adapter itself.
# In your own game the adapter is a copy, and game/ is exported as it is.
$(BUILD)/content/game.pck: FORCE
	rm -rf $(BUILD)/game
	mkdir -p $(BUILD)/game $(BUILD)/content
	cp -R game/. $(BUILD)/game/
	rm -rf $(BUILD)/game/addons/mun
	cp -R $(MUN_DEVKIT)/engines/godot/addons/mun $(BUILD)/game/addons/mun
	sh $(MUN_DEVKIT)/engines/godot/template/export-pack.sh $(BUILD)/game $@

# The engine is others' work, under their licences: the card carries their texts.
licenses: $(BUILT)
	mkdir -p $(BUILD)/content/licenses
	cp $(dir $(BUILT))licenses/*.txt $(BUILD)/content/licenses/

clean:
	rm -rf $(BUILD)

FORCE:

.PHONY: all licenses clean FORCE
