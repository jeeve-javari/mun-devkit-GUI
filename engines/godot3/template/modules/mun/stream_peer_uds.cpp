// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#include "stream_peer_uds.h"

#include "core/os/os.h"

#include <errno.h>
#include <poll.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static bool would_block(int p_errno) {
    return p_errno == EAGAIN || p_errno == EWOULDBLOCK || p_errno == EINTR;
}

void StreamPeerUDS::_close(Status p_status) {
    if (fd >= 0) {
        ::close(fd);
        fd = -1;
    }
    status = p_status;
}

// A UNIX socket connects at once or not at all: when the service's queue is
// full the call fails with EAGAIN and nothing is left pending, so it is
// simply made again.
Error StreamPeerUDS::_try_connect() {
    if (::connect(fd, (const struct sockaddr *)&address, sizeof(address)) == 0 || errno == EISCONN) {
        status = STATUS_CONNECTED;
        return OK;
    }
    if (would_block(errno) || errno == EINPROGRESS || errno == EALREADY) {
        status = STATUS_CONNECTING;
        return OK;
    }
    _close(STATUS_ERROR);
    return ERR_CANT_CONNECT;
}

// The engine's monotonic clock in milliseconds, from its 64-bit count of
// microseconds: its own count of milliseconds has 32 bits and starts again
// after 49 days, which a limit computed from it would not survive.
static uint64_t now_ms() {
    return OS::get_singleton()->get_ticks_usec() / 1000;
}

// Waits until the socket can be read or written, for the blocking calls,
// and no later than `p_until_ms` on that clock. A signal ends the wait
// early and the caller tries again: the limit does not move.
Error StreamPeerUDS::_wait(short p_events, uint64_t p_until_ms) {
    uint64_t now = now_ms();
    if (now >= p_until_ms) {
        return ERR_TIMEOUT;
    }
    struct pollfd waited;
    waited.fd = fd;
    waited.events = p_events;
    waited.revents = 0;
    int ready = ::poll(&waited, 1, (int)(p_until_ms - now));
    if (ready == 0) {
        return ERR_TIMEOUT;
    }
    if (ready < 0 && errno != EINTR) {
        _close(STATUS_ERROR);
        return ERR_CONNECTION_ERROR;
    }
    return OK;
}

Error StreamPeerUDS::connect_to_host(const String &p_path) {
    disconnect_from_host();
    CharString path = p_path.utf8();
    if (path.length() == 0 || path.get_data()[0] != '/' || (size_t)path.length() >= sizeof(address.sun_path)) {
        return ERR_INVALID_PARAMETER;
    }
    fd = ::socket(AF_UNIX, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) {
        return ERR_CANT_CREATE;
    }
    memset(&address, 0, sizeof(address));
    address.sun_family = AF_UNIX;
    memcpy(address.sun_path, path.get_data(), path.length());
    return _try_connect();
}

void StreamPeerUDS::poll() {
    if (status == STATUS_CONNECTING) {
        _try_connect();
    } else if (status == STATUS_CONNECTED) {
        // A peer that closed leaves an end of file to read once its data is read.
        char byte;
        ssize_t got = ::recv(fd, &byte, 1, MSG_PEEK | MSG_DONTWAIT);
        if (got == 0) {
            _close(STATUS_NONE);
        } else if (got < 0 && !would_block(errno)) {
            _close(STATUS_ERROR);
        }
    }
}

StreamPeerUDS::Status StreamPeerUDS::get_status() const {
    return status;
}

void StreamPeerUDS::disconnect_from_host() {
    _close(STATUS_NONE);
}

Error StreamPeerUDS::put_partial_data(const uint8_t *p_data, int p_bytes, int &r_sent) {
    r_sent = 0;
    if (status != STATUS_CONNECTED) {
        return ERR_UNCONFIGURED;
    }
    if (p_bytes <= 0) {
        return OK;
    }
    // MSG_NOSIGNAL: a peer that closed is an error to return, not a signal that ends the game.
    ssize_t sent = ::send(fd, p_data, (size_t)p_bytes, MSG_NOSIGNAL | MSG_DONTWAIT);
    if (sent >= 0) {
        r_sent = (int)sent;
        return OK;
    }
    if (would_block(errno)) {
        return OK;
    }
    _close(STATUS_ERROR);
    return ERR_CONNECTION_ERROR;
}

Error StreamPeerUDS::get_partial_data(uint8_t *p_buffer, int p_bytes, int &r_received) {
    r_received = 0;
    if (status != STATUS_CONNECTED) {
        return ERR_UNCONFIGURED;
    }
    if (p_bytes <= 0) {
        return OK;
    }
    ssize_t got = ::recv(fd, p_buffer, (size_t)p_bytes, MSG_DONTWAIT);
    if (got > 0) {
        r_received = (int)got;
        return OK;
    }
    if (got == 0) {
        _close(STATUS_NONE);
        return ERR_FILE_EOF;
    }
    if (would_block(errno)) {
        return OK;
    }
    _close(STATUS_ERROR);
    return ERR_CONNECTION_ERROR;
}

Error StreamPeerUDS::put_data(const uint8_t *p_data, int p_bytes) {
    int done = 0;
    uint64_t until = now_ms() + BLOCK_LIMIT_MS;
    while (done < p_bytes) {
        int sent = 0;
        Error error = put_partial_data(p_data + done, p_bytes - done, sent);
        if (error != OK) {
            return error;
        }
        done += sent;
        if (sent > 0) {
            until = now_ms() + BLOCK_LIMIT_MS;
        } else {
            error = _wait(POLLOUT, until);
            if (error != OK) {
                return error;
            }
        }
    }
    return OK;
}

Error StreamPeerUDS::get_data(uint8_t *p_buffer, int p_bytes) {
    int done = 0;
    uint64_t until = now_ms() + BLOCK_LIMIT_MS;
    while (done < p_bytes) {
        int got = 0;
        Error error = get_partial_data(p_buffer + done, p_bytes - done, got);
        if (error != OK) {
            return error;
        }
        done += got;
        if (got > 0) {
            until = now_ms() + BLOCK_LIMIT_MS;
        } else {
            error = _wait(POLLIN, until);
            if (error != OK) {
                return error;
            }
        }
    }
    return OK;
}

int StreamPeerUDS::get_available_bytes() const {
    int available = 0;
    if (status != STATUS_CONNECTED || ::ioctl(fd, FIONREAD, &available) != 0 || available < 0) {
        return 0;
    }
    return available;
}

void StreamPeerUDS::_bind_methods() {
    ClassDB::bind_method(D_METHOD("connect_to_host", "path"), &StreamPeerUDS::connect_to_host);
    ClassDB::bind_method(D_METHOD("poll"), &StreamPeerUDS::poll);
    ClassDB::bind_method(D_METHOD("get_status"), &StreamPeerUDS::get_status);
    ClassDB::bind_method(D_METHOD("disconnect_from_host"), &StreamPeerUDS::disconnect_from_host);

    BIND_ENUM_CONSTANT(STATUS_NONE);
    BIND_ENUM_CONSTANT(STATUS_CONNECTING);
    BIND_ENUM_CONSTANT(STATUS_CONNECTED);
    BIND_ENUM_CONSTANT(STATUS_ERROR);
}

StreamPeerUDS::StreamPeerUDS() :
        fd(-1),
        status(STATUS_NONE) {
    memset(&address, 0, sizeof(address));
}

StreamPeerUDS::~StreamPeerUDS() {
    _close(STATUS_NONE);
}
