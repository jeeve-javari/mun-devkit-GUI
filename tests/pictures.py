# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Reading a picture in a test, with the standard library only: a PNG of
8-bit RGB or RGBA, as the session's display server writes its screenshots,
and one of 8-bit grey, as the simulated front display writes its pictures."""

import struct
import zlib
from pathlib import Path
from typing import List, Tuple

Pixel = Tuple[int, int, int]


def read_png(path: Path) -> Tuple[int, int, List[bytes]]:
    """(width, height, rows): each row is its pixels' bytes, three a pixel."""
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{path} is not a PNG")
    width, height, depth, kind = struct.unpack(">IIBB", data[16:26])
    if depth != 8 or kind not in (2, 6):
        raise ValueError(f"{path}: only 8-bit RGB and RGBA are read here")
    size = 3 if kind == 2 else 4
    packed, at = b"", 8
    while at < len(data):
        length, name = struct.unpack(">I4s", data[at : at + 8])
        if name == b"IDAT":
            packed += data[at + 8 : at + 8 + length]
        at += 12 + length
    raw = zlib.decompress(packed)
    stride = width * size
    rows: List[bytes] = []
    before = bytearray(stride)
    for y in range(height):
        start = y * (stride + 1)
        method, line = raw[start], bytearray(raw[start + 1 : start + 1 + stride])
        for x in range(stride):
            left = line[x - size] if x >= size else 0
            up, corner = before[x], (before[x - size] if x >= size else 0)
            if method == 1:
                line[x] = (line[x] + left) & 255
            elif method == 2:
                line[x] = (line[x] + up) & 255
            elif method == 3:
                line[x] = (line[x] + (left + up) // 2) & 255
            elif method == 4:
                guess = left + up - corner
                near = min((abs(guess - left), 0, left), (abs(guess - up), 1, up), (abs(guess - corner), 2, corner))
                line[x] = (line[x] + near[2]) & 255
        before = line
        rows.append(bytes(line) if size == 3 else bytes(b for i, b in enumerate(line) if i % 4 != 3))
    return width, height, rows


def pixel(rows: List[bytes], x: int, y: int) -> Pixel:
    return tuple(rows[y][x * 3 : x * 3 + 3])  # type: ignore[return-value]


def read_grey_png(data: bytes) -> Tuple[int, int, List[bytes]]:
    """(width, height, rows) of an 8-bit greyscale PNG whose rows are not
    filtered: each row is its pixels' values. Every chunk's checksum is
    verified. Written apart from the code that makes such pictures."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    chunks, at = {}, 8
    while at < len(data):
        size, kind = struct.unpack(">I4s", data[at : at + 8])
        body = data[at + 8 : at + 8 + size]
        if struct.unpack(">I", data[at + 8 + size : at + 12 + size])[0] != zlib.crc32(kind + body):
            raise ValueError(f"the checksum of {kind!r} is wrong")
        chunks[kind] = chunks.get(kind, b"") + body
        at += 12 + size
    width, height, depth, colour = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    if (depth, colour) != (8, 0):
        raise ValueError("only 8-bit grey is read here")
    raw = zlib.decompress(chunks[b"IDAT"])
    if len(raw) != height * (width + 1):
        raise ValueError("the picture's data is not its size")
    rows = [raw[y * (width + 1) : (y + 1) * (width + 1)] for y in range(height)]
    if any(row[0] != 0 for row in rows):
        raise ValueError("a row is filtered")
    return width, height, [row[1:] for row in rows]
