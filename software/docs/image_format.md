# PE Image: binary format (v1)

**Status:** approved by the owner 2026-12-16. This file is the single definition of the
format; the C code in `software/proto_asm/` and the Python reader both follow it.

The Image is the output file of `proto-asm`, the assembler for the sub-cores and the main
core ([assembler_design.md](assembler_design.md)). Every consumer (cocotb testbench, host
loader, board MCU, firmware) reads it. A complete
chip load is one ordered list of `(address, data)` bus writes; the Image is that list
plus metadata.

Contents: [1 Decisions](#1-decisions) · [2 Layout](#2-file-layout) ·
[3 Header](#3-header) · [4 Section table](#4-section-table) · [5 Words](#5-word-data) ·
[6 CRC](#6-crc) · [7 Metadata](#7-metadata-block) · [8 Loading](#8-loading-writes) ·
[9 Reader rules](#9-reader-rules) · [10 Flow](#10-effect-on-the-flow) ·
[11 Example](#11-example) · [12 Changes from the verification requirements](#12-changes-from-the-verification-requirements) ·
[13 Limitations and open points](#13-limitations-and-open-points)

## 1. Decisions

| # | Decision | Reason |
|---|---|---|
| F-1 | **Binary is the only file format.** No JSON Image file. | Binary is the end goal (host loader, MCU, firmware). Python reads it with `struct` from the standard library, so cocotb needs no JSON. |
| F-2 | **Metadata is a block of UTF-8 JSON text inside the binary file**, after the words. | Metadata (symbols, pin names, decoded configuration, source lines, warnings) is nested data with strings. As JSON it costs a small hand-written emitter in C and one `json.loads` in Python. Loaders never parse it and can strip it. |
| F-3 | **Readable views come from the tool, not the file**: `--lst` (listing) and `--dump` (prints any Image file as text). | Golden tests and debugging compare text, not bytes. |
| F-4 | **CRC32 of the header, section table and words** in the header, instead of the SHA-256 of the sources. | See §6. |
| F-5 | **Little-endian, naturally aligned.** | Every likely host (x86, ARM, RISC-V MCUs) is little-endian; a 32-bit MCU can read fields in place. |
| F-6 | **The file extension is configurable.** The tool writes whatever name `-o` gives; the default extension, used when `-o` is absent, is one build-time constant (`.pei` for now). | Readers identify an Image by its `magic`, never by its extension. |

## 2. File layout

```
offset 0              ┌──────────────────────────────┐ ─┐
                      │ header (32 bytes)            │  │
header_size           ├──────────────────────────────┤  │ covered by crc32
                      │ section table                │  │ (the crc32 field itself
                      │ (8 bytes × section_count)    │  │ counts as 0)
                      ├──────────────────────────────┤  │
                      │ word data                    │  │
                      │ (2 bytes × word_count)       │  │
                      ├──────────────────────────────┤ ─┘
meta_offset           │ metadata: UTF-8 JSON text    │  optional, strippable
                      │ (meta_length bytes)          │
                      └──────────────────────────────┘
```

Everything a loader needs is in the first three parts. The metadata is last, so
stripping it is a truncation plus a header update, including a new CRC.

## 3. Header

32 bytes, little-endian.

| Offset | Type | Field | Value / meaning |
|---|---|---|---|
| 0 | 4 × u8 | `magic` | `"KMSS"` (0x4B 0x4D 0x53 0x53) |
| 4 | u16 | `format_version` | 1. Incremented on any change an old reader cannot handle. |
| 6 | u16 | `header_size` | 32 in v1. The section table starts here. A later version may add fields at the end of the header; an older reader skips them. |
| 8 | u16 | `flags` | bit 0 `META`: metadata present. Other bits 0 in v1. |
| 10 | u16 | `section_count` | Number of sections (≥ 1). |
| 12 | u8 | `content` | 1 = one core (`--core`), 2 = chip file (a source with `.core` lines, any number of cores). |
| 13 | u8 | `target_sc` | For `content` 1: the sub-core (0–3), or 0xFF for the main core. For `content` 2: 0xFF. |
| 14 | u8 | `split01` | Program split of the pair `sc0`/`sc1`: 16, 24 or 32; 0 if neither is in the Image. An Image of `sc1` alone has 24 if its program uses `.base 8`. With 24 or 32, the rows `sc0` borrows are a `prog` section of block `sc1`. |
| 15 | u8 | `split23` | The same for `sc2`/`sc3`. |
| 16 | u32 | `word_count` | Total words over all sections (= sum of section `count`). |
| 20 | u32 | `meta_offset` | Byte offset of the metadata; 0 if `META` = 0. |
| 24 | u32 | `meta_length` | Metadata length in bytes; 0 if `META` = 0. |
| 28 | u32 | `crc32` | CRC32 of the header, section table and words (§6). |

`target_sc` and the splits are in the binary header, not only in the metadata, so a loader
or an MCU can check them without parsing JSON.

## 4. Section table

`section_count` entries of 8 bytes, in load order.

| Offset | Type | Field | Codes |
|---|---|---|---|
| 0 | u8 | `block` | 0 `mcu`, 1 `sc0`, 2 `sc1`, 3 `sc2`, 4 `sc3`, 5 `pin` |
| 1 | u8 | `kind` | 0 `sram`, 1 `prog`, 2 `cfg`, 3 `pad` |
| 2 | u16 | `base` | Absolute 16-bit word address of the first word (memory map §6.1) |
| 4 | u16 | `count` | Number of words (≥ 1) |
| 6 | u16 | reserved | 0 |

A section's words go to `base`, `base + 1`, …, `base + count − 1`, and must stay
inside 0x0000–0xFFFF. Pad sections come last. An Image holds no reset or start
commands: the loader issues those.

## 5. Word data

All sections' words, back to back in section order, as u16 little-endian. Word data
starts at `header_size + 8 × section_count` (always 2-byte aligned).

## 6. CRC

- **What:** `crc32` covers every byte from the start of the file to the end of the word
  data (header, section table, words), with the four bytes of the `crc32` field itself
  taken as 0. It does **not** cover the metadata. Because the header is covered,
  stripping the metadata means recomputing the CRC.
- **Algorithm:** CRC-32/ISO-HDLC (the zlib / Ethernet CRC: reflected polynomial
  0xEDB88320, initial value 0xFFFFFFFF, final XOR 0xFFFFFFFF; check value of
  `"123456789"` = 0xCBF43926). It is Python's `zlib.crc32` / `binascii.crc32` and the
  CRC-32 that the main core's CRC unit already computes (architecture §5.2), so firmware
  can check an embedded Image in hardware.
- **Who checks, when:**

  | Stage | Check |
  |---|---|
  | Python reader (`load`) | Recomputes the CRC; mismatch is an error. |
  | Host loader (later) | Recomputes the CRC before sending anything over SPI: a truncated or corrupted file is never half-loaded. |
  | Firmware / MCU (later, optional) | Same check, with the CRC unit or in software. |

- **Why CRC32 and not SHA-256:** the requirements put a SHA-256 of each source file in
  the header, for provenance only. Nothing in the chip or the flow checks it. The
  failure that matters for loading is accidental: a corrupted, truncated or wrongly
  copied file. CRC32 detects every burst error up to 32 bits and misses about one
  random change in 4 × 10⁹. It is about 20 lines of C, and the hardware has it.
  SHA-256 is cryptographically much stronger, but nothing here needs tamper
  resistance, and it would cost about 150 lines of C or a copied-in library.
- **Source change detection** (the useful part of the old SHA-256): the metadata lists each
  source file with its size and CRC32 (§7). A test can re-check the
  `.s` file and warn that an Image is stale. This is informational, not a load check.

## 7. Metadata block

Present when `flags.META` = 1. One UTF-8 JSON object, no BOM, no trailing NUL. Loaders
ignore it. It never changes the load content (§8). Tools that need it are the cocotb
testbench (pins by name, timing from the configuration, state numbers of MARK words),
and `--dump`.

Determinism: the writer emits keys in the fixed order below, integers in decimal, no
floating point, no timestamps and no absolute paths. The same sources and arguments
give a byte-identical file.

```json
{
  "tool":     {"name": "proto-asm", "version": "0.1.0", "commit": "abc1234"},
  "sources":  [{"file": "software/subcore/uart_tx.s", "size": 812, "crc32": "0x1a2b3c4d"}],
  "target":   {"cores": ["sc0"], "entry": {"sc0": 0}},
  "lines":    [[[0, 2], null, null, "…"], [[0, 4], [0, 4], "…"], [[0, 1]]],
  "symbols":  {"sc0": {"GO": 0, "RUN": 1}},
  "pins":     {"sc0": {"O0": {"pad": "uo2", "mode": "pp", "idle": 1, "init": "SA", "name": "TX"}}},
  "config":   {"sc0": {"T1_PER": 433, "T1_CTL.RLD": 1, "SA_CFG.N": 10, "SA_CFG.EV": "T1P"}},
  "warnings": []
}
```

| Key | Content |
|---|---|
| `tool` | Name, version, and the git commit the tool was built from (compiled in, so it is the same on every run of one build). |
| `sources` | Every source file read, includes too, with its size and CRC32. Each file is listed once. The path is the one on the command line or, for an include, the folder of the including file plus the path in the `.include`. |
| `target` | The cores in the Image (`"main"` first if it is there), and where each starts: 0 for the main core (the chip always starts it at address 0), the entry state for a sub-core. |
| `lines` | Per section (same order as the table), per word: `[file, line]` of the source that produced it (`file` is an index into `sources`), or `null` for defaults. Kept here, not in the binary, because only debugging uses it. |
| `symbols`, `pins`, `config`, `warnings` | As in the requirements R-META-1 to R-META-4; contents are defined by the assembler spec, not by this format. Config field names follow architecture §4.11 (`WORD.FIELD`). For the main core, `symbols.main` has its labels (word addresses) and `.equ` names with their values, e.g. `{"BUF": 240, "loop": 11}`; it has no `pins` or `config`. |

Values that look illustrative above (`"…"`, the CRC) are illustrative.

**Stripping** (`--strip`, later): clear `flags.META`, set `meta_offset` and
`meta_length` to 0, truncate the file at the end of the word data, and recompute
`crc32`.

## 8. Loading: `writes()`

The only definition of loading an Image: for each section in table order, for each
word `i` in `0 … count − 1`, write `(base + i, word[i])`. Every consumer (testbench,
host loader, firmware copy loop) uses this order. The loader adds what an Image leaves
out: halting, soft reset (before the pad sections) and start
([assembler_design.md §7](assembler_design.md#7-what-the-loader-must-do-later)).

## 9. Reader rules

`load(path) -> Image` (Python reader; the C reader behind `--dump` follows the same rules).
Each rule is an error that names the file and the problem. The CRC is checked as soon as the
sizes are known to be safe, so a damaged file is reported as damaged, not as a strange value:

1. File shorter than 32 bytes, or `magic` ≠ `"KMSS"`.
2. `format_version` ≠ 1 (unknown version: refuse, never guess).
3. `header_size` < 32, or the section table or word data run past the end of the file.
4. The sum of the section counts ≠ `word_count`, or `section_count` = 0.
5. `crc32` mismatch.
6. An unknown flag bit, `content` or split value, a `target_sc` that does not fit
   `content`, or a reserved field that is not 0.
7. A section with `count` = 0, an unknown `block` or `kind` code, or
   `base + count` > 0x10000.
8. `META` = 1: the metadata must start right after the word data and end at the end of the
   file. `META` = 0: `meta_offset` and `meta_length` must be 0 and nothing may follow the
   word data. The Python reader also requires valid UTF-8 JSON (an object); the C reader,
   used by `--dump`, prints the text without parsing it.

Overlapping addresses between sections are not a format error. The assembler makes sure
they cannot happen.

## 10. Effect on the flow

```
chip.s ──> proto-asm ──> chip.bin ──┬──> Python reader ──> cocotb TB (writes() + metadata)
               │                    ├──> proto-asm --dump ──> text (golden tests, debugging)
               └──> chip.lst        └──> loader (later) ──> SPI
```

| Consumer | Reads | Effect of choosing metadata-as-JSON (F-2) |
|---|---|---|
| cocotb testbench | header, table, words, metadata | `struct` for the binary part, `json.loads` for the metadata. Standard library only. The TB calls `proto-asm … -o -` (Image on stdout), so no file is written per test. |
| `--dump`, golden tests | everything | Text view of a binary file; golden files are dumps and listings, so diffs are readable. |
| Host loader, MCU, firmware (later) | header, table, words | Never parses JSON; may receive stripped Images. |

No C code ever parses JSON: the assembler only writes it.

## 11. Example

UART TX of architecture §7.1 on SC0, TX on `uo2`: three sections (SC0 configuration,
SC0 program, one pad).

```
header      4B 4D 53 53  01 00  20 00  01 00  03 00  01  00  10  00
            "KMSS"       v1     hdr32  META   3 sec  one SC0 16  no sc2/sc3
            43 00 00 00  BE 00 00 00  xx xx xx xx  xx xx xx xx
            67 words     meta @190    meta_length  crc32
section 0   01 02  10 10  22 00  00 00     sc0  cfg   base 0x1010  34 words
section 1   01 01  40 10  20 00  00 00     sc0  prog  base 0x1040  32 words
section 2   05 03  01 18  01 00  00 00     pin  pad   base 0x1801   1 word  (PAD_CFG uo2)
words       67 × u16 (134 bytes)
metadata    JSON text (§7)
```

Size: 32-byte header + 24-byte table + 134 bytes of words = 190 bytes, plus the
metadata. The CRC covers these 190 bytes.

## 12. Changes from the verification requirements

`verification/requirements/assembler_requirements.md` (branch `verif/subcore`) assumes
a Python toolchain with JSON first. This format differs as follows; the verification
owner should agree before the TB is written against it.

| Requirement | Was | Now |
|---|---|---|
| R-RD-2, R-API-1 | Python package; `assemble()` in Python | Assembler in C (C11). Python keeps only the reader. The TB gets an Image without a file by running `proto-asm … -o -`. |
| R-FMT-1, R-FMT-2, phases | JSON in phase 1, binary in phase 2 | Binary only, from phase 1. No JSON Image file (F-1). |
| R-FMT-3, R-TST-4 | JSON ↔ binary round-trip test | Not needed (one format). Replaced by the reader rules (§9) and `--dump` golden tests. |
| R-IMG-2 | `lines` part of each section | `lines` in the metadata (§7). |
| R-IMG-4 | SHA-256 of each source | CRC32 of the header, table and words in the header, and per-source size and CRC32 in the metadata (§6). |
| R-RD-1 | Reader accepts either format | One format. |

## 13. Limitations and open points

- **Command line:** the C tools use `getopt_long` (glibc, also macOS and the BSDs). It is
  not in C11, so a native Windows build needs a fallback. Not handled now; decide later.
- **Byte order** is little-endian only; a big-endian host must swap. No such host is planned.
- **Metadata integrity** is not covered by the CRC; corrupted metadata shows as a JSON
  parse error. A separate metadata CRC would need a header field. Not proposed.
- **Open:** where the Python reader lives in `software/`;
  the default file extension.
