#!/usr/bin/env python3
# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""A stand-in for the console's save service that answers one request in a
way the simulator's service never does, for the adapter's tests.

    godot3_service.py SOCKET CASE

It listens at SOCKET, reads one request line and answers as CASE says:

    limit        a valid answer of exactly 4096 bytes before its end
    over         the same one byte longer, sent whole
    over-split   the same, sent in two parts
    odd-bytes    a valid answer whose `bytes` is not a number
    half-bytes   a valid answer whose `bytes` is not a whole number
    silent       no answer: the connection stays open until the game closes it"""

import socket
import sys

LIMIT = 4096


def line_of(length: int) -> bytes:
    start, end = b'{"type":"saved","ok":true,"bytes":7', b"}"
    return start + b" " * (length - len(start) - len(end)) + end + b"\n"


def main(path: str, case: str) -> int:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listening:
        listening.bind(path)
        listening.listen(1)
        connection, _ = listening.accept()
        with connection:
            request = b""
            while b"\n" not in request:
                chunk = connection.recv(65536)
                if not chunk:
                    return 0
                request += chunk
            if case == "limit":
                connection.sendall(line_of(LIMIT))
            elif case == "over":
                connection.sendall(line_of(LIMIT + 1))
            elif case == "over-split":
                answer = line_of(LIMIT + 1)
                connection.sendall(answer[:LIMIT - 10])
                connection.sendall(answer[LIMIT - 10:])
            elif case == "odd-bytes":
                connection.sendall(b'{"type":"saved","ok":true,"bytes":"many"}\n')
            elif case == "half-bytes":
                connection.sendall(b'{"type":"saved","ok":true,"bytes":7.5}\n')
            # In every case, and for "silent" at once: until the game closes.
            while connection.recv(65536):
                pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
