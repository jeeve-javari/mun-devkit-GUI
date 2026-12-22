# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0
# MUN Hello for Godot 3. Built by `mdk build` inside the SDK environment.
# The entry is the MUN build of the engine, which
# engines/godot3/template/build.sh makes once; the card's content is the
# game's pack, game.pck, which that engine starts on a console.
#
# This sample's resources are text, so the devkit's small packer writes the
# pack from game/. A game with imported resources (pictures, sounds, fonts)
# exports its pack with the Godot editor (Project > Export > Export PCK/Zip)
# to a file outside $(BUILD), and names it here: `make PCK=export/game.pck`,
# or `run = "make PCK=export/game.pck"` in mun-project.toml. That file is
# then the card's pack, copied as it is and never written to.
MUN_DEVKIT ?= ../..
BUILD      ?= build
# ENGINE=mun-godot3-debug is the build that reports script errors.
ENGINE     ?= mun-godot3
RELEASE    := $(shell sed -n 's/^frt=//p' $(MUN_DEVKIT)/engines/godot3/engine.pin)
BUILT       = $(MUN_DEVKIT)/.local/godot3/$(RELEASE)/mun/$(ENGINE)
ADDON       = $(MUN_DEVKIT)/engines/godot3/addons/mun
PCK        ?=

all: $(BUILD)/mun-godot3 $(BUILD)/content/game.pck licenses

# Looked at every time, by content: the entry is the engine that ENGINE names
# now, whichever one was put there before and whenever.
$(BUILD)/mun-godot3: $(BUILT) FORCE
	mkdir -p $(BUILD)
	cmp -s $(BUILT) $@ || cp $(BUILT) $@

# The engine is others' work, under their licences: the card carries their
# texts, beside the game's pack.
licenses: $(BUILT)
	mkdir -p $(BUILD)/content/licenses
	cp $(dir $(BUILT))licenses/*.txt $(BUILD)/content/licenses/

$(BUILT):
	@echo "The MUN build of the engine is not there: run engines/godot3/template/build.sh" >&2
	@exit 1

# Written again every time, from the folder as it is now: a file taken out
# of the game since the last build must not stay in the pack, and make, which
# looks at the files that exist, would not notice one that is gone.
#
# game/addons/mun is a link to the devkit's adapter, so that the sample has
# the adapter as it is. The build environment sees this folder alone and the
# link leads nowhere there: the project is staged with the adapter itself.
# In your own game the adapter is a copy, and the folder is packed as it is.
$(BUILD)/content/game.pck: FORCE
ifeq ($(strip $(PCK)),)
	rm -rf $(BUILD)/game
	mkdir -p $(BUILD)/game $(BUILD)/content
	cp -R game/. $(BUILD)/game/
	rm -rf $(BUILD)/game/addons/mun
	cp -R $(ADDON) $(BUILD)/game/addons/mun
	python3 $(MUN_DEVKIT)/engines/godot3/template/pack.py $(BUILD)/game $@
else
	@test -f "$(PCK)" || { echo "PCK names $(PCK), and there is no such file: export the pack with the Godot editor first" >&2; exit 1; }
	@python3 "$(MUN_DEVKIT)/engines/godot3/template/pack.py" --check "$(PCK)" || { echo "Export it again with the Godot 3 editor (Project > Export > Export PCK/Zip); $(PCK) was left as it is" >&2; exit 1; }
	mkdir -p $(BUILD)/content
	cmp -s "$(PCK)" $@ || cp "$(PCK)" $@
endif

clean:
	rm -rf $(BUILD)

FORCE:

.PHONY: all licenses clean FORCE
