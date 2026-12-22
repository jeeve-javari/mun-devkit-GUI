// Copyright 2026 Iván Moreno Mendoza
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception

#ifndef MUN_STREAM_PEER_UDS_H
#define MUN_STREAM_PEER_UDS_H

#include "core/io/stream_peer.h"

#include <sys/socket.h>
#include <sys/un.h>

// A client stream over a UNIX-domain socket: what a game speaks to the
// console's save service with. Godot 3 has none; this has the name and the
// part of the interface of Godot 4's class that a client uses.
//
// Nothing here blocks unless it says so. connect_to_host() and the partial
// calls return at once; poll() moves a pending connection on and notices a
// peer that closed. The whole-chunk calls of StreamPeer (put_data, get_data)
// wait, as their contract says, but give up with ERR_TIMEOUT once
// BLOCK_LIMIT_MS have passed with no byte moved: a game that waited for ever
// could not answer a console's stop. Part of the chunk may have moved by
// then and the call does not say how much, so after ERR_TIMEOUT the only
// sound thing to do with the connection is to disconnect it.
//
// An object owns its socket and closes it when it disconnects or is freed.
// It is used from one thread at a time, like every StreamPeer.
class StreamPeerUDS : public StreamPeer {
    GDCLASS(StreamPeerUDS, StreamPeer);
    OBJ_CATEGORY("Networking");

public:
    enum Status {
        STATUS_NONE,       // Not connected: never was, disconnected, or the peer closed.
        STATUS_CONNECTING, // The service could not take the connection yet; poll() tries again.
        STATUS_CONNECTED,
        STATUS_ERROR,      // The socket failed; it is closed.
    };

    enum {
        BLOCK_LIMIT_MS = 2000,
    };

private:
    int fd;
    Status status;
    struct sockaddr_un address;

    void _close(Status p_status);
    Error _try_connect();
    Error _wait(short p_events, uint64_t p_until_ms);

protected:
    static void _bind_methods();

public:
    // Starts connecting to the socket at `p_path`, an absolute path shorter
    // than a socket address allows (about 100 bytes). OK means connected or
    // connecting: get_status() says which.
    Error connect_to_host(const String &p_path);
    void poll();
    Status get_status() const;
    void disconnect_from_host();

    virtual Error put_data(const uint8_t *p_data, int p_bytes);
    virtual Error put_partial_data(const uint8_t *p_data, int p_bytes, int &r_sent);
    virtual Error get_data(uint8_t *p_buffer, int p_bytes);
    virtual Error get_partial_data(uint8_t *p_buffer, int p_bytes, int &r_received);
    virtual int get_available_bytes() const;

    StreamPeerUDS();
    ~StreamPeerUDS();
};

VARIANT_ENUM_CAST(StreamPeerUDS::Status);

#endif // MUN_STREAM_PEER_UDS_H
