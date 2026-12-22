# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: MIT-0
# MUN Panel Ramp. Built by `mdk build` inside the SDK environment, with the
# options a console program is compiled with. It needs no library beyond C's.
MUN_DEVKIT ?= ../..
BUILD      ?= build
CC         ?= gcc
CFLAGS     ?= -O2 -g0
WARNINGS    = -std=c11 -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wno-sign-conversion
CLIENT      = $(MUN_DEVKIT)/client/c
include $(MUN_DEVKIT)/mk/hardening.mk

$(BUILD)/panel-ramp: main.c $(CLIENT)/mun_display.c $(CLIENT)/mun_display.h $(CLIENT)/mun.c $(CLIENT)/mun.h Makefile $(MUN_DEVKIT)/mk/hardening.mk
	mkdir -p $(BUILD)
	$(CC) $(WARNINGS) $(CFLAGS) $(MUN_HARDEN_CFLAGS) -I$(CLIENT) -o $@ main.c $(CLIENT)/mun_display.c $(CLIENT)/mun.c $(MUN_HARDEN_LDFLAGS)

clean:
	rm -rf $(BUILD)

.PHONY: clean
