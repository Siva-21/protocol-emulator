# Toolchain: requirements from verification

> **Superseded (2026-12-16).** The approved assembler design and Image format in
> [software/docs/assembler_design.md](../../software/docs/assembler_design.md) and
> [software/docs/image_format.md](../../software/docs/image_format.md) define the tool.
> This file is kept unchanged because those documents refer to its requirement IDs
> (R-META, R-CHK, R-IN-3 and the "changes from the verification requirements"
> tables). Where the two differ, the software documents win: for example one C tool
> `proto-asm` for all cores, binary only, no separate packager, and no reset or start
> writes in the Image.

What verification needs from the Protocol Emulator software toolchain in `software/`:
the sub-core assembler now, then the main-core assembler, the packager and the
host loader. Written 2026-11-30 by verification; the design of every tool is the
software owner's.

There is **one** toolchain. Verification does not get its own assembler: the
testbenches use the same assemblers, the same files and the same reader as the host
software and the firmware.

**References.** Architecture 1.0 §4 (sub-core ISA, config map §4.11), §5 (main-core
ISA), §6.1–§6.3 (memory map, window, pin layer), §6.5 (bring-up), §6.7 (assembler
syntax), §7 (example programs); Sub-core Implementation Specification v1.0 §8.1
(programming rules P-1 to P-7); Main Subsystem Implementation Specification (SRAM
512 × 16 at 0x0000–0x01FF, LDB/STB at opcodes E/F); Integration Specification §5
(bring-up phases). Where the architecture and an implementation spec differ, the
implementation spec wins.

"Shall" is required by the tests; "should" is strongly wanted.

## 1. How the chip is programmed

The host loads the whole chip over the host link (SPI), one 16-bit write per frame,
while everything is halted (integration spec §5, architecture §6.5):

| Step | Writes | Address |
|---|---|---|
| 1 | main-core program and data | SRAM 0x0000–0x01FF |
| 2 | sub-core programs and configuration | window 0x1000 + 0x80·n |
| 3 | SOFT_RESET of each loaded sub-core | window CTRL |
| 4 | pin map | PAD_CFG 0x1800 + p |
| 5 | start: main core, sub-cores | SYS_CTRL[0], RUN_MASK |

A complete chip load is therefore one ordered list of `(address, data)` writes. The
toolchain is built around that list:

```
main.s ────> main-core assembler ──────> Image (SRAM)            ─┐
uart_tx.s ─> sub-core assembler --sc 0 ─> Image (SC0 + pads)     ─┼─> packager ──> chip load file ──> host loader ──> SPI
i2c.s ─────> sub-core assembler --sc 2 ─> Image (SC2 + pads)     ─┘   (adds steps 3 and 5, order, checks)
                     │                                  │
                     └──── JSON now, binary later ──────┴──── one reader: load(file) -> Image -> writes()
```

- **Image** (§2): the one data model every tool writes and reads.
- **Each assembler** produces only its own part, at absolute chip addresses.
- **The packager** (§4.2) is the only tool that knows the whole chip: it merges the
  Images, checks them, and adds the SOFT_RESET writes, the start writes and the bring-up order.
- **File formats** are views of the Image: JSON now, binary later, one reader for both.

| Consumer | Loads | How |
|---|---|---|
| [tb/subcore](../tb/subcore/README.md) (now) | sub-core Image | `assemble()` or `load()`, then window and pin-layer writes in bring-up order |
| whole-chip cocotb DV (later) | chip load file | SPI driver on the host link: the exact frames the host sends |
| host software (PC or board MCU) | chip load file | one host-link frame per write |
| main-core firmware (optional) | sub-core Image embedded in SRAM | copy loop into a halted sub-core's window (R-MC-4) |

| Phase | Software delivers | Unblocks |
|---|---|---|
| 1 | Image, reader and JSON format (§2); sub-core assembler (§3) | tb/subcore |
| 2 | binary format and round-trip test (R-FMT-2, R-FMT-3) | host loading, firmware |
| 3 | main-core assembler, packager, host loader (§4) | whole-chip DV, board bring-up |

## 2. Common: Image, formats, reader

### 2.1 Image

| ID | Requirement |
|---|---|
| R-IMG-1 | An Image is a header, an ordered list of sections and metadata. |
| R-IMG-2 | A section is `block` (`mcu`, `sc0`–`sc3`, `pin`, `sys`), `kind` (`sram`, `prog`, `cfg`, `pad`, `ctrl`), `base` (absolute 16-bit word address of the memory map §6.1), `words` (16-bit values, written at `base`, `base+1`, …) and `lines` (the source line of each word; null for defaults). |
| R-IMG-3 | `Image.writes()` returns the ordered `(addr, data)` list: sections in order, the words of a section in address order. This is the only definition of loading an Image; every consumer uses it. |
| R-IMG-4 | Header: `format_version`, tool name and version (and git commit if available), source file name(s) and SHA-256, target `sc`, `split`, `entry` state per sub-core. |
| R-IMG-5 | Metadata (symbols, pins, decoded configuration, warnings; contents per tool, §3.4) never changes `writes()` and can be stripped. |
| R-IMG-6 | Sections of kind `ctrl` (window CTRL, SYS_CTRL, RUN_MASK) appear only in packager output. Assemblers never emit run control, SOFT_RESET, FIFO pushes or mailbox writes. |
| R-IMG-7 | Deterministic: the same sources and arguments give byte-identical files. |

### 2.2 Formats and reader

| ID | Requirement |
|---|---|
| R-FMT-1 | **JSON**: the Image one to one (example §5). Phase 1. |
| R-FMT-2 | **Binary**: compact object for the host and firmware: header with magic number and format version, section table (block, kind, base, count), the 16-bit words, and an optional metadata block that can be stripped. Layout and file extension are the software owner's. Phase 2. |
| R-FMT-3 | Round-trip test in `software/`: for every program, the JSON and the binary file load to equal Images. |
| R-RD-1 | Reader `load(path) -> Image` accepts either format. |
| R-RD-2 | Python 3.12 standard library only, so it runs inside `pe-verif` without new packages. One package shared by the assemblers, the packager, the host loader and the testbenches. |
| R-RD-3 | Errors raise an exception carrying file, line and message. |

## 3. Sub-core assembler (phase 1)

### 3.1 Input

| ID | Requirement |
|---|---|
| R-IN-1 | The assembler shall accept the syntax of architecture §6.7: state lines, actions, directives (`.out .evu .tmr .cnt .shf .match .pre .ext .disp .pat .tap .sbit .entry .split .base`). |
| R-IN-2 | Every program of architecture §7 shall assemble unchanged. |
| R-IN-3 | `.out` (and `.evu`) should accept an optional `name=` (e.g. `name=TX`), carried only into the metadata (R-META-2), so tests find pins by name. |
| R-IN-4 | Comments (`;`) and labels as in §7. |

### 3.2 Invocation

| ID | Requirement |
|---|---|
| R-API-1 | Python API `assemble(path, sc=n, partner=None) -> Image`, usable from cocotb without writing a file. |
| R-API-2 | Command line, e.g. `<tool> prog.s --sc 0 [--partner part.s] -o prog.json [--lst prog.lst]`; output format from the file name or `--format`; exit code 0 on success, non-zero on any error. |
| R-API-3 | Target sub-core `sc` (0–3) is an argument, not part of the source: the same program assembles for any sub-core (§3.5). |

### 3.3 Image contents

| ID | Requirement |
|---|---|
| R-SC-1 | **Complete:** all 16 program rows of each target sub-core (32 words; unused rows 0) and all 34 configuration words (0x10–0x31; unused fields 0), so nothing left from a previous program survives. |
| R-SC-2 | Program row `s` is at window offset `0x40 + 2s` (bits 15:0) and `0x41 + 2s` (bits 31:16). |
| R-SC-3 | `PAD_CFG` (0x1800 + p) for every pad named by `.out pin=` and `.tap pins=`, with `SRC` and `MODE` (§6.3). Pads not named are not written. |
| R-SC-4 | Section order: program and configuration of every target sub-core, then the pad sections (bring-up steps 2 and 4; the loader or the packager puts step 3 between them). |

### 3.4 Metadata

| ID | Requirement |
|---|---|
| R-META-1 | **Symbols:** every label → state number, per sub-core (the TB decodes MARK words, which carry the state number, e.g. UART RX `FERR`). |
| R-META-2 | **Pins:** per output O0–O5 used: pad, mode (pp/od), idle, init, and `name` if given; per event unit and SB: the input pin (ui/uio name and IN index). Taps: first pad and count. |
| R-META-3 | **Decoded configuration:** every configuration field by name with its value (e.g. `T1_PER: 433`, `SA_CFG.N: 10`, `SA_CFG.EV: T1P`), so tests take timing and formats from the program instead of hard-coding them. |
| R-META-4 | Warnings (R-CHK-2) are listed in the metadata as well as printed. |

### 3.5 Relocation by target sub-core

| ID | Requirement |
|---|---|
| R-REL-1 | Window base `0x1000 + 0x80·n` for sub-core n. |
| R-REL-2 | Pad source codes follow n: output Ok of sub-core n is `SRC = 8 + 6n + k`; taps are `32 + j` (SC0) or `40 + j` (SC2). |
| R-REL-3 | `.tap` on SC1 or SC3 is an error; `.split` on SC1 or SC3 is an error (masters only). |
| R-REL-4 | SIG line numbers in `.ext sig=` are chip-wide (0–7) and are not relocated. |

### 3.6 Elastic pairs (§4.10)

| ID | Requirement |
|---|---|
| R-PAIR-1 | With `.split 24` or `.split 32` the master (SC0 or SC2) is assembled together with its partner's source (`--partner`, or none for 32/0) into one Image. |
| R-PAIR-2 | Master state `16 + k` is written to partner row k (partner window `0x40 + 2k`). In 24/8 the partner program uses states 8–15 only (`.base 8`). |
| R-PAIR-3 | `SEQ_CFG.SPLIT` is written in the master's configuration only. |

### 3.7 Checks

| ID | Requirement |
|---|---|
| R-CHK-1 | **Errors** (no output), with file and line: more than one pin action or more than two micro-ops in a state; more than one FIFO A consumer (`SA.LOAD`, `SA.SKIP`, `CNT.LDF`) in a state (P-2); `RLD > PER` on T1 or T2 (P-3); state numbers outside the split's range, a 24/8 partner state below 8 (P-4); a DISP state that is not unconditional or whose T is not aligned to 4 (width 2) or 8 (width 3) (P-4); `SA_CFG.UDF = 3` (P-5); `SB.PIN + LANES > 16` (P-5); SA N not a multiple of the lane count; a field value out of range; an undefined or duplicate label; a pad used twice in one Image. |
| R-CHK-2 | **Warnings:** both outputs of a pair `k, k xor 1` on `AUX = NPART` (P-7); an output on a `uo` pad with `mode=od` or `init=Z` (uo pads have no output enable, so it keeps driving). |

### 3.8 Listing

| ID | Requirement |
|---|---|
| R-LST-1 | Optional listing: one line per state with state number, label, the 32-bit word in hex, the decoded fields (COND, T, F, PE, OSEL, POP, OPA, OPB) and the source line; then every configuration word with its fields. Used to debug against waveforms. |

### 3.9 Tests in `software/`

| ID | Requirement |
|---|---|
| R-TST-1 | Golden encodings: every condition (C0–C31), micro-op (0–31), pin code, OSEL/POP form and configuration field, checked against hand-encoded words from §4. |
| R-TST-2 | All programs of §7 assemble; their Images are kept as golden files. |
| R-TST-3 | Every R-CHK error and warning has a failing example. |
| R-TST-4 | The round-trip test of R-FMT-3, once the binary format exists. |

## 4. Later: main-core assembler, packager, host loader (phase 3)

Outline only, so the phase-1 Image does not have to change later. Details will follow
with the whole-chip DV.

### 4.1 Main-core assembler

| ID | Requirement |
|---|---|
| R-MC-1 | Emits the same Image, formats and reader: sections `block = mcu`, `kind = sram`, inside 0x0000–0x01FF; more than 512 words is an error. |
| R-MC-2 | ISA of architecture §5 with the Main Subsystem implementation spec changes (LDB/STB at opcodes E/F). |
| R-MC-3 | Should import a sub-core Image's metadata (window base, symbols, FIFO word formats) as constants, so firmware does not hard-code them. |
| R-MC-4 | Optional: embed a sub-core Image in SRAM as data, for firmware that reloads a halted sub-core at run time (copy loop into its window). Costs at least 66 SRAM words per Image. |

### 4.2 Packager

| ID | Requirement |
|---|---|
| R-PKG-1 | Input: at most one main-core Image, sub-core Images, and a start description (main core on or off, RUN_MASK). Output: the chip load file, itself an Image. |
| R-PKG-2 | Output order is bring-up §6.5: SRAM; sub-core program and configuration; SOFT_RESET of every loaded sub-core; pad sections; SYS_CTRL / RUN_MASK. |
| R-PKG-3 | Errors: overlapping addresses; a pad named by two Images; a sub-core loaded twice, or the partner of a 24/8 or 32/0 split loaded by another Image; SRAM over 512 words. |
| R-PKG-4 | Keeps the metadata of every input Image, by block. |

### 4.3 Host loader

| ID | Requirement |
|---|---|
| R-HOST-1 | Sends `writes()` of a chip load file as host-link frames, one per write (or bursts, if the host link has them), and can read back and compare. |
| R-HOST-2 | The frame encoding is shared with the whole-chip DV's SPI driver (shared code, or one written definition). |

## 5. Example: sub-core Image as JSON

```json
{
  "format_version": 1,
  "tool": {"name": "sc-asm", "version": "0.1.0", "commit": "abc1234"},
  "sources": [{"file": "software/subcore/uart_tx.s", "sha256": "…"}],
  "target": {"sc": 0, "split": 16, "entry": {"sc0": 0}},
  "sections": [
    {"block": "sc0", "kind": "cfg",  "base": 4112, "words": [433, 0, 0, "… 34 words"], "lines": [2, null, null, "…"]},
    {"block": "sc0", "kind": "prog", "base": 4160, "words": [0, 0, "… 32 words"],      "lines": [4, 4, "…"]},
    {"block": "pin", "kind": "pad",  "base": 6145, "words": [8],                       "lines": [1]}
  ],
  "meta": {
    "symbols": {"sc0": {"GO": 0, "RUN": 1}},
    "pins": {"sc0": {"O0": {"pad": "uo2", "mode": "pp", "idle": 1, "init": "SA", "name": "TX"}}},
    "config": {"sc0": {"T1_PER": 433, "T1_CTL.RLD": 1, "SA_CFG.N": 10, "SA_CFG.EV": "T1P", "SA_CFG.STREAM": 1, "SA_CFG.UDF": 1}},
    "warnings": []
  }
}
```

Addresses are decimal in JSON (0x1010 = 4112: SC0 config start, T1_PER; 0x1040 = 4160:
SC0 row 0; 0x1801 = 6145: PAD_CFG of uo2). The values and the `"…"` entries are
illustrative, not the real encoding.

## 6. Open points for the software owner

- Location and names in `software/` (common package, tool names, programs folder).
- Whether the decoded configuration (R-META-3) uses the field names of §4.11 exactly as above.
- Whether `name=` (R-IN-3) is acceptable as an addition to the §6.7 syntax.
- Binary layout and file extension (R-FMT-2).
- Whether the host link has burst frames (R-HOST-1); not checked by verification.
- Whether run-time reload of sub-cores by firmware (R-MC-4) is wanted.
