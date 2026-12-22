# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0
# MUN Hello. Built by `mdk build` inside the SDK environment, which has the
# console's own library versions; `make host` builds it for the developer's
# own computer where SDL2 and OpenAL exist, for a look at it in a window.
# What runs on this computer (`make host`, `make test`) goes in a folder of
# its own, HOST_BUILD: BUILD holds only what the console gets, so neither
# build is ever taken for the other, whichever was made last.
MUN_DEVKIT ?= ../..
NAME       ?= hello-mun
BUILD      ?= build
HOST_BUILD ?= build-host
CC         ?= gcc
CFLAGS     ?= -O2 -g0
WARNINGS    = -std=c11 -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wno-sign-conversion
# The way to the devkit may have a space in it. make reads a space as the end
# of a name, so where that path is a prerequisite or an included file it is
# written with its spaces escaped (DEVKIT), and inside a command it is quoted.
empty      :=
space      := $(empty) $(empty)
DEVKIT      = $(subst $(space),\$(space),$(MUN_DEVKIT))
SRC         = src/main.c src/game.c src/draw.c src/sound.c src/config.c
CLIENT      = "$(MUN_DEVKIT)/client/c/mun.c"
HDR         = src/game.h src/draw.h src/sound.h src/config.h $(DEVKIT)/client/c/mun.h
SDL_CFLAGS ?= $(shell sdl2-config --cflags)
SDL_LIBS   ?= $(shell sdl2-config --libs)
ifeq ($(shell uname -s),Darwin)
AL_LIBS    ?= -framework OpenAL
else
AL_LIBS    ?= -lopenal
endif
# The options a console program is built with, each tried on this compiler
# first; `mdk check` reads the result from the program (build.hardening in
# mun-project.toml).
include $(DEVKIT)/mk/hardening.mk

all: $(BUILD)/$(NAME) content

# -D_GNU_SOURCE is not needed: the sources use C11, POSIX and the two libraries.
# The makefiles are prerequisites: a change of options builds the program again.
$(BUILD)/$(NAME): $(SRC) $(DEVKIT)/client/c/mun.c $(HDR) Makefile $(DEVKIT)/mk/hardening.mk
	mkdir -p $(BUILD)
	$(CC) $(WARNINGS) $(CFLAGS) $(MUN_HARDEN_CFLAGS) -I"$(MUN_DEVKIT)/client/c" $(SDL_CFLAGS) -o $@ $(SRC) $(CLIENT) $(MUN_HARDEN_LDFLAGS) $(SDL_LIBS) $(AL_LIBS) -lm

# The card's content: the configuration and a sound, made by a small script so
# that no binary file is kept in the repository.
content: $(BUILD)/content/hello.cfg $(BUILD)/content/sounds/blip.wav

$(BUILD)/content/hello.cfg: content/hello.cfg
	mkdir -p $(BUILD)/content
	cp content/hello.cfg $@

$(BUILD)/content/sounds/blip.wav: tools/make_blip.py
	mkdir -p $(BUILD)/content/sounds
	python3 tools/make_blip.py $@

host:
	$(MAKE) BUILD="$(HOST_BUILD)" all

test: src/game.c src/config.c tests/test_game.c $(DEVKIT)/client/c/mun.c
	mkdir -p $(HOST_BUILD)
	$(CC) $(WARNINGS) -I"$(MUN_DEVKIT)/client/c" -Isrc -o $(HOST_BUILD)/test_game tests/test_game.c src/game.c src/config.c $(CLIENT)
	$(HOST_BUILD)/test_game

clean:
	rm -rf $(BUILD) $(HOST_BUILD)

.PHONY: all content host test clean
