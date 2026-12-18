"""PE Image reader and assembler call.

Written from software/docs/image_format.md (v1); the rule numbers below are its
§9 reader rules. Standard library only.

    img = image.assemble("software/proto_asm/examples/uart_tx.s", core="sc0")
    img = image.load("uart_tx.pei")          # or image.load(raw_bytes)

    img.header      dict of the header fields
    img.sections    [Section(block="sc0", kind="cfg", base=0x1010, words=[...]), ...]
    img.writes()    [(addr, data), ...] in load order (§8)
    img.meta        metadata dict (symbols, pins, config, ...) or {}
"""

import json
import os
import struct
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
PROTO_ASM = Path(os.environ.get("PROTO_ASM", REPO / "software/proto_asm/build/proto-asm"))

MAGIC = b"KMSS"
HEADER = struct.Struct("<4sHHHHBBBBIIII")      # 32 bytes (§3)
SECTION = struct.Struct("<BBHHH")              # 8 bytes (§4)
BLOCKS = ["mcu", "sc0", "sc1", "sc2", "sc3", "pin"]
KINDS = ["sram", "prog", "cfg", "pad"]
SPLITS = (0, 16, 24, 32)


class ImageError(Exception):
    pass


@dataclass
class Section:
    block: str
    kind: str
    base: int
    words: list

    def writes(self):
        return [(self.base + i, w) for i, w in enumerate(self.words)]


class Image:
    def __init__(self, header, sections, meta, name="<image>"):
        self.header = header
        self.sections = sections
        self.meta = meta
        self.name = name

    def writes(self):
        """All (address, data) writes, sections in table order (§8)."""
        return [w for s in self.sections for w in s.writes()]

    # metadata helpers (keys of §7; missing keys give empty dicts)
    def symbols(self, core):
        return self.meta.get("symbols", {}).get(core, {})

    def pins(self, core):
        return self.meta.get("pins", {}).get(core, {})

    def config(self, core):
        return self.meta.get("config", {}).get(core, {})

    def cores(self):
        return self.meta.get("target", {}).get("cores", [])

    def __repr__(self):
        secs = ", ".join(f"{s.block} {s.kind} 0x{s.base:04X}x{len(s.words)}" for s in self.sections)
        return f"Image({self.name}: {secs})"


def load(src):
    """Read an Image from a path or from bytes; raise ImageError on any §9 rule."""
    if isinstance(src, (bytes, bytearray)):
        data, name = bytes(src), "<bytes>"
    else:
        data, name = Path(src).read_bytes(), str(src)

    def fail(msg):
        raise ImageError(f"{name}: {msg}")

    # rule 1
    if len(data) < HEADER.size or data[:4] != MAGIC:
        fail("not an Image (shorter than 32 bytes or magic is not 'KMSS')")
    (magic, version, hsize, flags, nsec, content, target_sc, split01, split23,
     word_count, meta_off, meta_len, crc) = HEADER.unpack_from(data)
    # rule 2
    if version != 1:
        fail(f"format_version {version} is not supported (this reader: 1)")
    # rule 3
    words_off = hsize + SECTION.size * nsec
    words_end = words_off + 2 * word_count
    if hsize < HEADER.size or words_end > len(data):
        fail("header, section table or word data run past the end of the file")
    # rule 4
    table = [SECTION.unpack_from(data, hsize + SECTION.size * i) for i in range(nsec)]
    if nsec == 0 or sum(t[3] for t in table) != word_count:
        fail("section_count is 0 or the section counts do not add up to word_count")
    # rule 5
    calc = zlib.crc32(data[:28] + b"\0\0\0\0" + data[32:words_end])
    if calc != crc:
        fail(f"CRC mismatch (header 0x{crc:08X}, computed 0x{calc:08X})")
    # rule 6
    if flags & ~1:
        fail(f"unknown flag bits 0x{flags:04X}")
    if content not in (1, 2):
        fail(f"unknown content {content}")
    if not ((content == 1 and target_sc in (0, 1, 2, 3, 0xFF)) or (content == 2 and target_sc == 0xFF)):
        fail(f"target_sc {target_sc} does not fit content {content}")
    if split01 not in SPLITS or split23 not in SPLITS:
        fail(f"unknown split value ({split01}, {split23})")
    # rule 7
    sections, pos = [], words_off
    for i, (block, kind, base, count, reserved) in enumerate(table):
        if reserved:
            fail(f"section {i}: reserved field is not 0")
        if count == 0 or block >= len(BLOCKS) or kind >= len(KINDS) or base + count > 0x10000:
            fail(f"section {i}: count 0, unknown block/kind code or past 0xFFFF")
        words = list(struct.unpack_from(f"<{count}H", data, pos))
        pos += 2 * count
        sections.append(Section(BLOCKS[block], KINDS[kind], base, words))
    # rule 8
    meta = {}
    if flags & 1:
        if meta_off != words_end or meta_off + meta_len != len(data):
            fail("metadata must start after the word data and end at the end of the file")
        try:
            meta = json.loads(data[meta_off:].decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            fail(f"metadata is not valid UTF-8 JSON: {e}")
        if not isinstance(meta, dict):
            fail("metadata is not a JSON object")
    elif meta_off or meta_len or len(data) != words_end:
        fail("META = 0 but metadata fields are set or data follows the words")

    header = dict(version=version, header_size=hsize, flags=flags, section_count=nsec,
                  content=content, target_sc=target_sc, split01=split01, split23=split23,
                  word_count=word_count, meta_offset=meta_off, meta_length=meta_len, crc32=crc)
    return Image(header, sections, meta, name)


def assemble_bytes(src, core="sc0"):
    """Run proto-asm on a program (path relative to the repo root, or absolute)
    and return the Image bytes from its stdout. A non-zero exit raises
    ImageError with the assembler's message."""
    path = Path(src)
    if not path.is_absolute():
        path = REPO / path
    if not PROTO_ASM.exists():
        raise ImageError(f"{PROTO_ASM} not found: run `make -C software/proto_asm` (the Makefile does)")
    r = subprocess.run([str(PROTO_ASM), "--core", core, str(path), "-o", "-"],
                       capture_output=True, cwd=REPO)
    if r.returncode != 0:
        raise ImageError(f"proto-asm failed on {src}:\n{r.stderr.decode(errors='replace')}")
    return r.stdout


def assemble(src, core="sc0"):
    """assemble_bytes() + load(): the Image of one program on one sub-core."""
    img = load(assemble_bytes(src, core))
    img.name = str(src)
    return img
