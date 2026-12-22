// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#define _POSIX_C_SOURCE 200809L

#include "mun_display.h"

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0 /* a system without it has SO_NOSIGPIPE, set on the socket below */
#endif

/* The wire, from MUN OS's docs/front-display.md. Every message is one
 * datagram that starts with sixteen bytes, integers little-endian:
 *   "MUND", version (1), kind, flags (two bytes, 0), expiry in ms (four),
 *   reserved (four, 0)
 * A frame carries the picture after them. The answer to a hello carries
 * eight more: width and height (two bytes each), bits a pixel, pictures a
 * second, reserved (two). */
enum {
    HEADER_BYTES = 16,
    ANSWER_BYTES = HEADER_BYTES + 8,
    VERSION = 1,
    KIND_HELLO = 1,
    KIND_FRAME = 2,
    KIND_CLEAR = 3,
    BITS_A_PIXEL = 4,
    ANSWER_WAIT_MS = 100
};

struct mun_display {
    int fd;   /* -1 once the panel went */
    int rate; /* 0 until the panel's answer is read */
    /* The one message being sent, kept here so that no call needs 8 KiB of stack. */
    uint8_t message[HEADER_BYTES + MUN_DISPLAY_FRAME_BYTES];
};

static void put_header(uint8_t *at, uint8_t kind, uint32_t expiry_ms)
{
    memset(at, 0, HEADER_BYTES);
    memcpy(at, "MUND", 4);
    at[4] = VERSION;
    at[5] = kind;
    at[8] = (uint8_t)(expiry_ms & 0xff);
    at[9] = (uint8_t)((expiry_ms >> 8) & 0xff);
    at[10] = (uint8_t)((expiry_ms >> 16) & 0xff);
    at[11] = (uint8_t)((expiry_ms >> 24) & 0xff);
}

static void gone(mun_display *panel)
{
    close(panel->fd);
    panel->fd = -1;
}

/* Sends the first `length` bytes of the panel's message without waiting. A
 * full socket drops this one message. Any other failure means the console's
 * end is gone, and it does not come back within a session. */
static mun_status hand_over(mun_display *panel, size_t length)
{
    for (;;) {
        ssize_t sent = send(panel->fd, panel->message, length, MSG_NOSIGNAL);
        if (sent >= 0)
            return MUN_OK; /* a datagram goes whole or not at all */
        if (errno == EINTR)
            continue;
        if (errno == EAGAIN || errno == EWOULDBLOCK || errno == ENOBUFS)
            return MUN_BUSY;
        gone(panel);
        return MUN_UNAVAILABLE;
    }
}

/* Reads the panel's answer if it is there. MUN_OK with the rate kept,
 * MUN_BUSY when nothing has come yet, MUN_UNAVAILABLE when the console
 * closed the connection, MUN_PROTOCOL for an answer that is not this
 * panel's. */
static mun_status take_answer(mun_display *panel)
{
    uint8_t answer[64];
    ssize_t got;
    do {
        got = recv(panel->fd, answer, sizeof answer, 0);
    } while (got < 0 && errno == EINTR);
    if (got < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
        return MUN_BUSY;
    if (got <= 0)
        return MUN_UNAVAILABLE;
    if (got < ANSWER_BYTES || memcmp(answer, "MUND", 4) != 0 || answer[4] != VERSION || answer[5] != KIND_HELLO)
        return MUN_PROTOCOL;
    const uint8_t *said = answer + HEADER_BYTES;
    if ((said[0] | (said[1] << 8)) != MUN_DISPLAY_WIDTH || (said[2] | (said[3] << 8)) != MUN_DISPLAY_HEIGHT ||
        said[4] != BITS_A_PIXEL)
        return MUN_PROTOCOL;
    panel->rate = said[5];
    return MUN_OK;
}

static int milliseconds_until(const struct timespec *deadline)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return 0;
    long long left = (long long)(deadline->tv_sec - now.tv_sec) * 1000 + (deadline->tv_nsec - now.tv_nsec) / 1000000;
    return left > 0 ? (int)left : 0;
}

/* Says hello and waits, at most ANSWER_WAIT_MS in all, for the answer. */
static mun_status greet(mun_display *panel)
{
    put_header(panel->message, KIND_HELLO, 0);
    mun_status status = hand_over(panel, HEADER_BYTES);
    if (status != MUN_OK)
        return status;
    struct timespec deadline;
    if (clock_gettime(CLOCK_MONOTONIC, &deadline) != 0)
        return MUN_BUSY;
    deadline.tv_nsec += ANSWER_WAIT_MS * 1000000L;
    if (deadline.tv_nsec >= 1000000000L) {
        deadline.tv_sec += 1;
        deadline.tv_nsec -= 1000000000L;
    }
    for (;;) {
        struct pollfd waiting = {panel->fd, POLLIN, 0};
        int left = milliseconds_until(&deadline);
        int ready = poll(&waiting, 1, left);
        if (ready > 0)
            return take_answer(panel);
        if (ready == 0 || errno != EINTR || left == 0)
            return MUN_BUSY;
    }
}

/* A socket connected to the panel at `path` that never blocks and is not
 * handed to a program the game starts, or -1. */
static int connected(const char *path)
{
    struct sockaddr_un address;
    size_t length = strlen(path);
    if (length == 0 || length >= sizeof address.sun_path)
        return -1;
    memset(&address, 0, sizeof address);
    address.sun_family = AF_UNIX;
    memcpy(address.sun_path, path, length);
    int fd = socket(AF_UNIX, SOCK_SEQPACKET, 0);
    if (fd < 0)
        return -1; /* also a system with no sockets of this kind */
    int flags = fcntl(fd, F_GETFL);
#ifdef SO_NOSIGPIPE
    int on = 1;
    (void)setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);
#endif
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) != 0 || fcntl(fd, F_SETFD, FD_CLOEXEC) != 0 ||
        connect(fd, (const struct sockaddr *)&address, sizeof address) != 0) {
        close(fd);
        return -1;
    }
    return fd;
}

mun_status mun_display_open(mun_display **out)
{
    if (!out)
        return MUN_ARGUMENT;
    *out = NULL;
    const char *path = getenv("MUN_DISPLAY_SOCKET");
    if (!path || !*path)
        return MUN_UNAVAILABLE;
    mun_display *panel = calloc(1, sizeof *panel);
    if (!panel)
        return MUN_NO_MEMORY;
    panel->fd = connected(path);
    mun_status status = panel->fd < 0 ? MUN_UNAVAILABLE : greet(panel);
    if (status != MUN_OK && status != MUN_BUSY) {
        mun_display_close(panel);
        return status;
    }
    *out = panel;
    return status;
}

static mun_status refused_before_sending(const mun_display *panel, const uint8_t *pixels, uint32_t expiry_ms)
{
    if (!pixels || expiry_ms > MUN_DISPLAY_EXPIRY_MAX_MS)
        return MUN_ARGUMENT;
    return panel && panel->fd >= 0 ? MUN_OK : MUN_UNAVAILABLE;
}

mun_status mun_display_show(mun_display *panel, const uint8_t *picture, uint32_t expiry_ms)
{
    mun_status status = refused_before_sending(panel, picture, expiry_ms);
    if (status != MUN_OK)
        return status;
    put_header(panel->message, KIND_FRAME, expiry_ms);
    uint8_t *packed = panel->message + HEADER_BYTES;
    for (size_t i = 0; i < MUN_DISPLAY_FRAME_BYTES; i++)
        packed[i] = (uint8_t)((picture[2 * i] & 0xf0) | (picture[2 * i + 1] >> 4));
    return hand_over(panel, sizeof panel->message);
}

mun_status mun_display_show_levels(mun_display *panel, const uint8_t *frame, uint32_t expiry_ms)
{
    mun_status status = refused_before_sending(panel, frame, expiry_ms);
    if (status != MUN_OK)
        return status;
    put_header(panel->message, KIND_FRAME, expiry_ms);
    memcpy(panel->message + HEADER_BYTES, frame, MUN_DISPLAY_FRAME_BYTES);
    return hand_over(panel, sizeof panel->message);
}

mun_status mun_display_clear(mun_display *panel)
{
    if (!panel || panel->fd < 0)
        return MUN_UNAVAILABLE;
    put_header(panel->message, KIND_CLEAR, 0);
    return hand_over(panel, HEADER_BYTES);
}

int mun_display_rate(mun_display *panel)
{
    if (!panel)
        return 0;
    /* A panel that was busy at mun_display_open() may have answered since. */
    if (panel->rate == 0 && panel->fd >= 0) {
        mun_status status = take_answer(panel);
        if (status != MUN_OK && status != MUN_BUSY)
            gone(panel);
    }
    return panel->rate;
}

void mun_display_close(mun_display *panel)
{
    if (!panel)
        return;
    if (panel->fd >= 0)
        close(panel->fd);
    free(panel);
}
