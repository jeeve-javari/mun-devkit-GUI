# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0
# MUN Hello (Vulkan). Built by `mdk build` inside the SDK environment, with
# the options a console program is compiled with.
MUN_DEVKIT ?= ../..
BUILD      ?= build
CC         ?= gcc
CFLAGS     ?= -O2 -g0
WARNINGS    = -std=c11 -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wno-sign-conversion
SDL_CFLAGS ?= $(shell sdl2-config --cflags)
SDL_LIBS   ?= $(shell sdl2-config --libs)
include $(MUN_DEVKIT)/mk/hardening.mk

$(BUILD)/hello-vulkan: main.c choice.h Makefile $(MUN_DEVKIT)/mk/hardening.mk
	mkdir -p $(BUILD)
	$(CC) $(WARNINGS) $(CFLAGS) $(MUN_HARDEN_CFLAGS) $(SDL_CFLAGS) -o $@ main.c $(MUN_HARDEN_LDFLAGS) $(SDL_LIBS) -lvulkan

clean:
	rm -rf $(BUILD)

.PHONY: clean
