// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#include "mun_front_display.h"

// A status as scripts read it: the client's own name for it (mun.c).
static String word(mun_status p_status) {
    return mun_status_name(p_status);
}

static bool expiry_fits(int64_t p_expiry_ms) {
    return p_expiry_ms >= 0 && p_expiry_ms <= static_cast<int64_t>(MUN_DISPLAY_EXPIRY_MAX_MS);
}

String MunFrontDisplay::open() {
    if (opened) {
        return "argument";
    }
    opened = true;
    return word(mun_display_open(&panel));
}

String MunFrontDisplay::show(const PackedByteArray &p_picture, int64_t p_expiry_ms) {
    // The client reads exactly this many bytes: a shorter array is never
    // handed to it, a longer one is not a picture of this panel.
    if (p_picture.size() != MUN_DISPLAY_PICTURE_BYTES || !expiry_fits(p_expiry_ms)) {
        return "argument";
    }
    return word(mun_display_show(panel, p_picture.ptr(), static_cast<uint32_t>(p_expiry_ms)));
}

String MunFrontDisplay::show_levels(const PackedByteArray &p_frame, int64_t p_expiry_ms) {
    if (p_frame.size() != MUN_DISPLAY_FRAME_BYTES || !expiry_fits(p_expiry_ms)) {
        return "argument";
    }
    return word(mun_display_show_levels(panel, p_frame.ptr(), static_cast<uint32_t>(p_expiry_ms)));
}

String MunFrontDisplay::clear() {
    return word(mun_display_clear(panel));
}

int MunFrontDisplay::rate() {
    return mun_display_rate(panel);
}

void MunFrontDisplay::close() {
    mun_display_close(panel);
    panel = nullptr;
}

MunFrontDisplay::~MunFrontDisplay() {
    close();
}

void MunFrontDisplay::_bind_methods() {
    ClassDB::bind_method(D_METHOD("open"), &MunFrontDisplay::open);
    ClassDB::bind_method(D_METHOD("show", "picture", "expiry_ms"), &MunFrontDisplay::show);
    ClassDB::bind_method(D_METHOD("show_levels", "frame", "expiry_ms"), &MunFrontDisplay::show_levels);
    ClassDB::bind_method(D_METHOD("clear"), &MunFrontDisplay::clear);
    ClassDB::bind_method(D_METHOD("rate"), &MunFrontDisplay::rate);
    ClassDB::bind_method(D_METHOD("close"), &MunFrontDisplay::close);

    BIND_CONSTANT(WIDTH);
    BIND_CONSTANT(HEIGHT);
    BIND_CONSTANT(LEVELS);
    BIND_CONSTANT(PICTURE_BYTES);
    BIND_CONSTANT(FRAME_BYTES);
    BIND_CONSTANT(EXPIRY_MAX_MS);
}
