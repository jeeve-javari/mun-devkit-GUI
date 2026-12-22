# Copyright 2026 Iván Moreno Mendoza
# SPDX-License-Identifier: Apache-2.0

"""Read what mdk needs from an ELF file: what it is built for, which shared
libraries it asks for, and which glibc it needs. Pure Python; the file is
untrusted input and every offset is checked against its size."""

import re
import struct
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

EM_NAMES = {3: "x86", 40: "arm", 62: "x86-64", 183: "aarch64", 243: "riscv"}
ET_NAMES = {1: "relocatable", 2: "executable", 3: "position-independent executable or shared object", 4: "core"}
PT_LOAD, PT_DYNAMIC, PT_INTERP = 1, 2, 3
PT_GNU_STACK, PT_GNU_RELRO, PT_GNU_PROPERTY = 0x6474E551, 0x6474E552, 0x6474E553
PF_X = 1
DT_NULL, DT_NEEDED, DT_STRTAB, DT_STRSZ, DT_RPATH, DT_RUNPATH = 0, 1, 5, 10, 15, 29
DT_BIND_NOW, DT_FLAGS, DT_FLAGS_1 = 24, 30, 0x6FFFFFFB
DF_BIND_NOW, DF_1_NOW, DF_1_PIE = 0x8, 0x1, 0x08000000
SHT_DYNSYM = 11
SHT_GNU_VERNEED = 0x6FFFFFFE
# The GNU property note of an AArch64 program: which control-flow protections
# every object in it was built with.
GNU_PROPERTY_AARCH64_FEATURE_1_AND = 0xC0000000
AARCH64_FEATURES = {1: "BTI", 2: "PAC"}
READ_LIMIT = 256 * 1024 * 1024
# What the names read from the file's tables (needed libraries, run paths,
# imported symbols, required versions) may add up to. A real program's come
# to kilobytes; the bound keeps a hostile file from making mdk hold far more
# than the file itself: a symbol table of 24-byte entries that all name one
# long string would otherwise grow some hundred times larger in memory. Each
# name counts its bytes and a fixed share for its own entry, so a great many
# short names are bounded too.
NAMES_LIMIT = 16 * 1024 * 1024
NAME_SHARE = 64
# A glibc symbol version, as the GNU toolchain writes it: GLIBC_2.17.
GLIBC_VERSION = re.compile(r"GLIBC_([0-9]+(?:\.[0-9]+)*)", re.ASCII)


class NotElf(ValueError):
    """The file is not an ELF file mdk can read; the message says why."""


def is_elf(path: Path) -> bool:
    try:
        with open(path, "rb") as stream:
            return stream.read(4) == b"\x7fELF"
    except OSError:
        return False


def _cstring(data: bytes, offset: int, limit: int = 4096) -> str:
    if offset < 0 or offset >= len(data):
        raise NotElf("a string lies outside the file")
    end = data.find(b"\0", offset, min(len(data), offset + limit))
    if end < 0:
        raise NotElf("an unterminated string")
    return data[offset:end].decode("utf-8", "replace")


def _aarch64_features(data: bytes, offset: int, size: int, order: str) -> List[str]:
    """The control-flow protections a GNU property note records: one note
    named "GNU" whose description is a list of (type, size, value) padded to
    eight bytes."""
    end = min(len(data), offset + size)
    if offset + 16 > end:
        return []
    name_size, description_size, _kind = struct.unpack_from(order + "III", data, offset)
    position = offset + 12 + ((name_size + 3) & ~3)
    position = (position + 7) & ~7 if (position - offset) % 8 else position
    stop = min(end, position + description_size)
    found: List[str] = []
    while position + 8 <= stop:
        kind, length = struct.unpack_from(order + "II", data, position)
        if kind == GNU_PROPERTY_AARCH64_FEATURE_1_AND and length >= 4 and position + 12 <= stop:
            bits = struct.unpack_from(order + "I", data, position + 8)[0]
            found = [word for bit, word in AARCH64_FEATURES.items() if bits & bit]
        position += 8 + ((length + 7) & ~7)
    return found


class _Names:
    """The names a file's tables point to: each string read once, however
    many entries name it, and all of them together within NAMES_LIMIT."""

    def __init__(self, data: bytes):
        self.data = data
        self.read: Dict[int, str] = {}
        self.room = NAMES_LIMIT

    def at(self, offset: int) -> str:
        if offset not in self.read:
            text = _cstring(self.data, offset)
            self.room -= len(text) + NAME_SHARE
            if self.room < 0:
                raise NotElf(f"the names in its tables add up to more than {NAMES_LIMIT // (1024 * 1024)} MiB")
            self.read[offset] = text
        return self.read[offset]


def read(path: Path) -> Dict[str, Any]:
    """Describe the ELF file at `path`:
    class (32/64), endianness, machine, type, interpreter, needed libraries,
    run paths, the glibc symbol versions it requires and the highest of them;
    and what its hardening can be read from: `pie`, `relro`, `bind_now`,
    `nx_stack` (None when the file does not say), `imports` (the symbols it
    takes from libraries) and `branch_protection` (BTI, PAC)."""
    size = Path(path).stat().st_size
    with open(path, "rb") as stream:
        data = stream.read(min(size, READ_LIMIT))
    if len(data) < 20 or data[:4] != b"\x7fELF":
        raise NotElf("no ELF header")
    info: Dict[str, Any] = {"size": size, "bits": {1: 32, 2: 64}.get(data[4]),
                            "endian": {1: "little", 2: "big"}.get(data[5])}
    if info["bits"] is None or info["endian"] is None:
        raise NotElf("an invalid ELF identification")
    order = "<" if info["endian"] == "little" else ">"
    etype, machine = struct.unpack_from(order + "HH", data, 16)
    info["machine"] = EM_NAMES.get(machine, f"machine {machine}")
    info["type"] = ET_NAMES.get(etype, f"type {etype}")
    info.update({"interpreter": None, "needed": [], "runpath": [], "glibc_versions": [], "glibc": None,
                 "static": True, "pie": False, "relro": False, "bind_now": False, "nx_stack": None,
                 "imports": [], "branch_protection": []})
    name_at = _Names(data).at
    if info["bits"] != 64 or len(data) < 64:
        return info                      # enough to say what it is; not a MUN program anyway
    phoff, shoff = struct.unpack_from(order + "QQ", data, 32)
    phentsize, phnum, shentsize, shnum = struct.unpack_from(order + "HHHH", data, 54)
    loads: List[Tuple[int, int, int]] = []
    dynamic: Optional[Tuple[int, int]] = None
    for index in range(phnum):
        at = phoff + index * phentsize
        if phentsize < 56 or at + 56 > len(data):
            raise NotElf("program headers lie outside the file")
        ptype, _flags, offset, vaddr, _paddr, filesz = struct.unpack_from(order + "IIQQQQ", data, at)
        if ptype == PT_LOAD:
            loads.append((vaddr, offset, filesz))
        elif ptype == PT_DYNAMIC:
            dynamic = (offset, filesz)
        elif ptype == PT_INTERP:
            info["interpreter"] = _cstring(data, offset)
        elif ptype == PT_GNU_STACK:
            info["nx_stack"] = not _flags & PF_X
        elif ptype == PT_GNU_RELRO:
            info["relro"] = True
        elif ptype == PT_GNU_PROPERTY:
            info["branch_protection"] = _aarch64_features(data, offset, filesz, order)

    def file_offset(address: int) -> int:
        for vaddr, offset, filesz in loads:
            if vaddr <= address < vaddr + filesz:
                return offset + (address - vaddr)
        raise NotElf("an address outside every loaded segment")

    if dynamic is not None:
        info["static"] = False
        offset, filesz = dynamic
        if offset + filesz > len(data):
            raise NotElf("the dynamic section lies outside the file")
        def entries() -> Iterator[Tuple[int, int]]:
            # Read as they are walked, up to DT_NULL, which ends the array:
            # a list of every entry would be several times the section's size.
            for index in range(filesz // 16):
                tag, value = struct.unpack_from(order + "qQ", data, offset + index * 16)
                if tag == DT_NULL:
                    return
                yield tag, value

        flags = next((value for tag, value in entries() if tag == DT_FLAGS), 0)
        flags_1 = next((value for tag, value in entries() if tag == DT_FLAGS_1), 0)
        info["bind_now"] = bool(flags & DF_BIND_NOW or flags_1 & DF_1_NOW
                                or any(tag == DT_BIND_NOW for tag, _ in entries()))
        info["pie"] = etype == 3 and bool(flags_1 & DF_1_PIE or info["interpreter"])
        table = next((value for tag, value in entries() if tag == DT_STRTAB), None)
        if table is not None:
            strings = file_offset(table)
            for tag, value in entries():
                if tag == DT_NEEDED:
                    info["needed"].append(name_at(strings + value))
                elif tag in (DT_RPATH, DT_RUNPATH):
                    info["runpath"] += [part for part in name_at(strings + value).split(":") if part]
    # Symbol versions required: the .gnu.version_r section, when the section
    # headers are present (a stripped executable keeps them).
    imports: Set[str] = set()
    versions_named: Set[str] = set()
    for index in range(shnum):
        at = shoff + index * shentsize
        if shentsize < 64 or at + 64 > len(data):
            break
        _name, stype, _flags, _addr, offset, ssize, link, count = struct.unpack_from(order + "IIQQQQII", data, at)
        if stype == SHT_DYNSYM:
            link_at = shoff + link * shentsize
            if link_at + 64 <= len(data) and offset + ssize <= len(data):
                names = struct.unpack_from(order + "Q", data, link_at + 24)[0]
                for position in range(offset, offset + ssize - 23, 24):
                    name, _info, _other, section = struct.unpack_from(order + "IBBH", data, position)
                    if section == 0 and name:                # undefined here: taken from a library
                        imports.add(name_at(names + name))
            continue
        if stype != SHT_GNU_VERNEED:
            continue
        link_at = shoff + link * shentsize
        if link_at + 64 > len(data):
            break
        strings = struct.unpack_from(order + "Q", data, link_at + 24)[0]
        position = offset
        for _ in range(min(count, 256)):
            if position + 16 > len(data):
                break
            _version, aux_count, _file, aux, following = struct.unpack_from(order + "HHIII", data, position)
            aux_at = position + aux
            for _ in range(min(aux_count, 4096)):
                if aux_at + 16 > len(data):
                    break
                _hash, _flags2, _other, name, aux_next = struct.unpack_from(order + "IHHII", data, aux_at)
                versions_named.add(name_at(strings + name))
                if not aux_next:
                    break
                aux_at += aux_next
            if not following:
                break
            position += following
        _ = ssize
    # Any other name a version may have (GLIBC_PRIVATE, or one a hostile file
    # makes up, such as GLIBC_2..5) says nothing of which glibc is needed.
    matched = (GLIBC_VERSION.fullmatch(name) for name in versions_named)
    versions = sorted({tuple(int(part) for part in found.group(1).split(".")) for found in matched if found})
    info["imports"] = sorted(imports)
    info["glibc_versions"] = sorted(versions_named)
    info["glibc"] = ".".join(map(str, versions[-1])) if versions else None
    return info
