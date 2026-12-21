# proto-asm: one assembler for the whole chip

**Status:** design approved by the owner 2026-12-16; implemented in full in proto-asm v0.5
(2026-12-21, `software/proto_asm/`). The output file is defined in [image_format.md](image_format.md);
this file covers everything else: what the tool does, the command line, both source languages,
the checks and messages, the outputs, how it is tested, and what is still open.

Contents: 1 What it does · 2 Command line · 3 Source files and languages · 4 Checks ·
5 Error messages · 6 Effect on the Image format · 7 What the loader must do · 8 Changes from the
verification requirements · 9 Open points · 10 Outputs · 11 Code and tests · 12 Versions

## 1. What it does

One program assembles the sub-cores and the main core, checks that they fit together,
and writes one Image file. It replaces the separate sub-core assembler, main-core
assembler and packager of the verification requirements.

```
chip.s ──┐
main.s ──┤   read and   ┌─> sub-core assembler ─┐   chip-wide   write
uart.s ──┼─> include ──>│                       ├─> checks ───> Image ──> loader (later)
i2c.s  ──┘   files      └─> main-core assembler ┘
                 any error: report, write no file
```

Sub-cores are assembled before the main core, whatever their order in the source, so
main-core code can use sub-core labels (§3.3).

**Not its job:** resetting, starting or stopping cores. The loader does that over
SPI and is designed later (§7).

**Done (v0.5):** both languages complete (§3.7, §3.8), whole chip or one core, every check of §4,
listing and metadata (§10). **Not done:** the loader (§7), stripping the metadata (`--strip`), and the
open points of §9.

## 2. Command line

The tool is called `proto-asm` for now; its folder is `software/proto_asm/`.

```
proto-asm chip.s                                 whole chip -> chip.pei
proto-asm --core sc0 uart_tx.s -o uart.pei       one sub-core
proto-asm --core main prog.s --lst prog.lst      main core, with a listing
proto-asm --dump chip.pei                        print an Image as text
proto-asm --version | --help
```

| Option | Meaning |
|---|---|
| `--core X` | Assemble the file as the program of core X: `main` or `sc0`–`sc3`, the same names as `.core`. Without it, the file is a chip file with `.core` lines. (It was `--sc 0` in our discussion; this form also covers the main core.) |
| `-o FILE` | Output file. Default: the source name with `.pei` (a build-time constant), in the current folder. `-o -` writes to standard output, for the testbench. |
| `--lst FILE` | Also write a listing (§10.2). |
| `--dump FILE` | Check an Image (all rules of image_format.md §9) and print it as text. |

| Rule |
|---|
| Both the whole chip and a single core can be assembled. |
| Exit code 0 on success, also with warnings. 1 on any error: no output file is written. 2 for a wrong command line. |
| The tool refuses to write its output over one of its source files, includes too. |
| Linux and other POSIX systems only (it uses `getopt_long`); Windows is not supported for now. No libraries beyond the C standard library. |

## 3. Source files and languages

### 3.1 `.core` and `.include`

```
; chip.s
.core main
.include "main.s"

.core sc0
.include "uart_tx.s"

.core sc2
.include "i2c.s"
```

- `.core X`: everything up to the next `.core` belongs to core X.
- `.include "file"`: the file's text is read as if it were written at that place.
- Code may also be written directly under `.core`, so a whole chip fits in one file.
- A file may list any subset of the cores. Cores not listed are not written.

### 3.2 Rules

| Rule |
|---|
| A core's own file never says which sub-core it runs on. Only `.core` or `--core` does. |
| Cores are named `main`, `sc0`, `sc1`, `sc2`, `sc3`. |
| Labels belong to their core: two cores may both have a label `IDLE`. |
| `.core` is only allowed in the top file, so an included file cannot switch cores. |
| An include path is relative to the file that contains the `.include`. |
| `.core` cannot be used together with `--core`. |
| A chip file starts with a `.core`: a line before the first one is an error. |
| Each core is given once, with all its lines under one `.core`. |
| An included file can include others, but never itself, directly or through another file. |

### 3.3 Sub-core labels in main-core code

The main core may write `sc0.FERR` for the state number of label `FERR` on `sc0`. It
needs this to recognise the error markers a sub-core sends. It only works
when `sc0` is in the same run; with `--core main` alone it is an error that says so.
States are numbered as in §3.6: with `.base 8` the first state is 8, with `.split` the states past 15
keep their numbers (16-31). It is a value like any other: `LI r1, sc0.FERR`, `.word sc0.IDLE`. If the
sub-core has errors itself, the main core says nothing more about its labels.

### 3.4 The same program on two sub-cores

A pin clash is an error; `chip.s` cannot override pins. So a file that names
its pins can be used once per chip. To use a program twice, keep the `.out` line out of
the shared file:

```
.core sc0
.out O0 pin=uo2 mode=pp idle=1 init=SA
.include "uart_tx_body.s"

.core sc1
.out O0 pin=uo3 mode=pp idle=1 init=SA
.include "uart_tx_body.s"
```

This needs no extra feature: it is ordinary `.include`.

### 3.5 Shared program memory (pairs)

`sc0` can borrow program space from `sc1`, and `sc2` from `sc3`, with `.split 24` or
`.split 32`. Both cores of a pair are in the same source, so the `--partner` option of the
requirements is not needed: to test a pair, write a small file with those two cores.

| In the source | Effect |
|---|---|
| `.split 24` on `sc0` | `sc0` has states 0 to 23. States 16 to 23 are stored in rows 0 to 7 of `sc1`. |
| `.split 32` on `sc0` | `sc0` has states 0 to 31, and `sc1` cannot run a program. |
| `.base 8` on `sc1` | The states of `sc1` are 8 to 15, and it starts at state 8 unless `.entry` names another. |

`sc2` and `sc3` work the same way. With `--core sc0`, the Image also has the rows borrowed from `sc1`.

### 3.6 State numbers

A state's number is its position in the sub-core's program memory: state 5 is stored in
row 5, and every jump to it stores the number 5. The assembler numbers states in the
order they are written, starting at **0** and adding 1 for each new state, through
includes as well.

- **Why 0 and not 1:** normally the rows are 0 to 15. Starting at 1 would leave row 0 unused, so
  only 15 states would fit. A sub-core also starts at state 0 after a reset, unless
  `.entry` names another state.
- **Exception:** when `sc0` uses `.split 24`, `sc1` only keeps rows 8 to 15, so its
  program starts at 8, with `.base 8`. Same for `sc2` and `sc3`.
- **The order matters for `DISP`** (the multi-way branch): its first target must have a number
  divisible by 4 or 8. The assembler never reorders states to fix this. It reports an error
  that says how far off the target is.
- Programmers use labels, not numbers. The numbers appear in the listing, and in the error
  markers a sub-core sends (§3.3).

### 3.7 Main-core language

The instructions and their encoding are fixed by the chip: Appendix A of the Main Subsystem
implementation specification. The architecture defines no directives, and its reference
assembler (`mc11.py`) has none: constants are passed in from Python. This section fills the gap with the
usual names of RISC assemblers (GNU, RISC-V). It is only about the language: nothing here
changes the chip or the Image format.

Left out on purpose, because no document or known program needs them: text strings (`.ascii`), reserved
space (`.space`) and fixed addresses (`.org`).

```
.equ  FIFO_SPACE, 1             ; WAIT bit: sc0 FIFO A has space
.equ  LEN, 9

start:  LA   r1, 0x1000         ; sc0 window
        LA   r2, msg
        LI   r3, LEN
loop:   LD   r4, [r2+0]
        LI   r5, FIFO_SPACE
        WAIT r5, r5
        ST   r4, [r1+4]         ; push into sc0 FIFO A
        ADDI r2, r2, 1
        ADDI r3, r3, -1
        BNE  r3, r0, loop
        HALT

msg:    .word '1', '2', '3', '4', '5', '6', '7', '8', '9'
```

**Lines.** `label: INSTRUCTION operands ; comment`. A label may stand on its own line. Instructions
are written as in Appendix A and the reference assembler, e.g. `SHI r6, r4, SRL 4` and
`LD r4, [r2+5]`, so its programs assemble unchanged once their constants are written as `.equ`.

| Directive | Meaning |
|---|---|
| `.equ NAME, value` | Names a number. It takes no memory. |
| `.word v, v, ...` | One 16-bit word for each value. |
| `.byte v, v, ...` | Two bytes to a word, low byte first, as `LDB` reads them. An odd last byte is followed by 0. |

| Rule |
|---|
| The program starts at address 0: the chip always starts the main core there. Code and data follow in the order they are written. |
| A label is a **word** address. `LDB` and `STB` take a byte address, which is `label*2`. |
| A value is a number (`10`, `0x1F`, `-1`), a character (`'A'`), an `.equ` name, a label, or these joined with `+`, `-` and `*`. |
| `sc0.FERR` is the state number of a sub-core label (§3.3). |
| `.equ` and labels may be used before the line that defines them. |
| A buffer shared with the host is an `.equ` with its address, e.g. `.equ BUF, 0xF0`. The assembler does not reserve the space. |
| `LI` only reaches -256 to 255. `LA rd, value` loads any 16-bit value; it always becomes two instructions, `LI` (low byte) and `LIH` (high byte). It is the only instruction that is not one word. |
| A value or a jump that does not fit is an error, never cut off. `BEQ`, `BNE` and `BLTU` reach 32 words back and 31 forward from the next instruction. |
| Register names for the chip's addresses (such as the CRC unit) come from an ordinary `.include` file of `.equ` lines, not from the assembler. |
| Instruction and register names may be written in either case (`ld R1, [r2]`), as the reference assembler accepts them. Labels and `.equ` names are case-sensitive. |
| `[rs]` is `[rs+0]`. A character is one ASCII character, or one of `'\n' '\r' '\t' '\0' '\\' '\''`. |

Implemented in v0.5, with `sc0.FERR` (§3.3). The three main-core
programs of the reference models are in `examples/main/`; their words are the same as those of
the reference assembler `mc11.py`.

### 3.8 Sub-core language

The sub-core language is the one of architecture 1.0 §6 and the sub-core programming guide; this is
a summary of what proto-asm accepts, with the additions of §4.7. One line is a comment (`; ...`), a
directive (`.name ...`) or a state.

**States.** A state is one program row; its number is its position (§3.6).

```
LABEL : COND ? T : F | actions      if COND go to T, else to F
LABEL : -> T | actions              always go to T
```

| Part | Values |
|---|---|
| Conditions | `E0`–`E3`, `T1P`, `T1C`, `T2P`, `T2C`, `SAD`, `SBD`, `CNT0`, `SBIT`, `MATCH`, `TXNE`, `TXTAG`, `EXT`, and a pin `ui0`–`ui7`, `uio0`–`uio7` |
| Pin action (at most one) | `Ok=0`, `Ok=1`, `Ok=Z`, `Ok=SA`, `Ok=AUX`, `Ok=IDLE`, `Ok^` (toggle) for output `O0`–`O5`; `LANES=...` with the same values except `^`; `PAT1`–`PAT5`; `ALL=Z`, `ALL=IDLE` |
| Micro-ops (at most two) | `NOP SA.LOAD SA.STEP SA.STOP SB.ARM SB.STEP SB.PUSH SB.STOP T1.GO T1.STOP T2.GO T2.STOP CNT.LDP CNT.LDF CNT.LDB CNT.DEC CLR.E0 CLR.E1 CLR.E2 CLR.E3 CLR.EXT SIG0 SIG1 NTF1 NTF2 NTF3 MARK SA.SKIP HALT CNT.INC CAP DISP` |
| Flag | `[PE]`: the gated `.pre` jumps are allowed in this state |

Actions are separated by commas, in any order: `GO : -> RUN | T1.GO, SA.LOAD, O0=SA`.

**Directives.** Each sets configuration words of the core; anything not given keeps its default (§4.7).

| Directive | Parameters |
|---|---|
| `.out Ok` | `pin=` an output pin, `mode=pp\|od`, `idle=0\|1`, `inv=0\|1`, `init=IDLE\|SA\|AUX\|Z`, `aux=CLK1\|CLK2\|MANCH\|NPART\|SBBIT\|E0LVL\|E1LVL\|ZERO`, `lane=0-7`, `oe=lane`, `name=` |
| `.evu Ek` | `pin=` an input, `edge=level\|rise\|fall\|both`, `sticky=0\|1`, `qual=PIN:LEVEL` (e.g. `uio0:1`), `name=` |
| `.tmr T1` / `T2` | `per=`, `cmp=` (0-65535), `rld=` (0-15, not above `per`), `psc=0-3`, `rst=E0-E3\|OTHERP\|OTHERC`, `oneshot=`, `gate=`, `frac=0-255` |
| `.shf SA` / `SB` | `order=lsb\|msb`, `n=1-16`, `lanes=1\|2\|4\|8`, `ev=T1P\|T1C\|T2P\|T2C\|E0-E3`, `stream=0\|1`; SA also `skip1=`, `udf=0\|1\|hold`; SB also `pin=` |
| `.cnt` | `pre=0-65535`, `dec=` / `inc=` an event (`E0-E3`, `T1P`, `T2P`, `SA.SHIFT`, `SB.CAP`), `wrap=0\|1` |
| `.match` | `val=`, `mask=` (16 bits) |
| `.pre P0` / `P1` | `ev=E0-E3\|T1P\|T2P\|ERR\|EXT`, `vec=` a state label, `always=0\|1` |
| `.ext` | `mask=` a comma list of `E0-E3 T1P T2P MB SIG RXFULL ERR`, `mb=0-3`, `sig=0-7`, `sticky=0\|1` |
| `.disp` | `src=SB\|FBNEW\|FAHEAD\|IN`, `base=0-15` (or a pin with `src=IN`), `width=2\|3` |
| `.pat Pk` | `O0=`...`O5=` with `0 1 Z ^ SA AUX IDLE` (k = 1-5) |
| `.tap` | `pins=FIRST:COUNT`, e.g. `uio0:8` (sc0 and sc2 only) |
| `.sbit SA` / `SB` | which shifter `SBIT` tests |
| `.entry LABEL` | the state the core starts in (default 0, or 8 with `.base 8`) |
| `.split 24` / `32`, `.base 8` | shared program memory (§3.5) |

Numbers are decimal or `0x` hexadecimal. A program's own text is never changed by the tool: for
example `examples/uart_tx.s` and `uart_rx.s` are kept exactly as the owner wrote them.

## 4. Checks

All checks run before anything is written. The list will grow as we find more.

### 4.1 Between cores

| Check | Detail |
|---|---|
| Two outputs on one pin | Error, within one core or between cores. |
| Too many cores | The chip has one main core and four sub-cores. Any other name, or a core defined twice, is an error. |
| Borrowed program space | `.split` only on `sc0` or `sc2`. With `.split 32` on `sc0`, `sc1` must not be defined: it has no program space left. With `.split 24` on `sc0`, `sc1` needs `.base 8`. Same for `sc2` and `sc3`. |
| `.tap` | Only on `sc0` or `sc2`. |

Two cores *reading* the same pin is fine, and so is reading a pin another core drives.

### 4.2 Size

| Core | Limit |
|---|---|
| Sub-core, normally | 16 states |
| `sc0` / `sc2` with `.split 24` | 24 states; the partner keeps 8 (states 8–15) |
| `sc0` / `sc2` with `.split 32` | 32 states; the partner has none |
| Main core | 512 words of program and data together |

Every state line counts, even if two states do the same thing. Going over is an error at the first
state that does not fit:

```
error[E0301]: too many states: `sc0` has 18, but only 16 fit
  --> i2c.s:27:1
   |
27 | STOP : T2P ? STR : STOP | O0=1
   | ^^^^ this is the 17th state
   |
   = help: remove 2 states, or add `.split 24` to borrow 8 rows from `sc1`
```

### 4.3 Pins

| Check | Result |
|---|---|
| Output on `uo0` | Error: the chip uses it for the SPI link to the host. |
| Output on `ui0`–`ui7` | Error: these pins are inputs only. |
| Sub-core reading `ui0`–`ui2` | Warning: these are the host's SPI inputs. |
| Open-drain or released output on a `uo` pin | Warning: `uo` pins cannot stop driving. |
| One `name=` on two different pins of a sub-core | Error. |

`.out` and `.evu` take an optional `name=`, e.g. `.out O0 pin=uo2 name=TX`, so that tests can
find a pin by name (requirement R-IN-3). It is written like a label and needs a `pin=`. It only goes
into the metadata (`pins`) and never changes the words loaded onto the chip. An output and an event
unit on the same pin may share a name.

### 4.4 Inside one sub-core

From the verification requirements (R-CHK-1, R-CHK-2) and the sub-core specification.

| Check | Result |
|---|---|
| Unknown directive, condition, action or name | Error |
| Undefined or duplicate label | Error |
| More than one pin action, or more than two micro-ops, in a state | Error |
| More than one of `SA.LOAD`, `SA.SKIP`, `CNT.LDF` in a state | Error |
| `DISP` state with a condition, or target not aligned to 4 (width 2) or 8 (width 3) | Error |
| `.disp` reading past bit 15 (`base` + `width` above 16) | Error |
| `MATCH`, `EXT`, `DISP` or `PATk` used without `.match`, `.ext`, `.disp` or `.pat Pk` | Error: it would do nothing, or always the same |
| `.tap` on `sc1` or `sc3`, or with more pins than follow the first one | Error |
| Value out of range; `rld` larger than `per` | Error |
| Shifter `n` not a multiple of `lanes`; SB `pin` plus `lanes` past the last input | Error |
| Both outputs of a pair (O0/O1, O2/O3, O4/O5) on `aux=NPART` | Warning |

### 4.5 Inside the main core

| Check | Result |
|---|---|
| Unknown instruction or directive | Error, with "did you mean" (E0601, E0102) |
| Not a register where one is needed (`r8`, a label) | Error (E0602) |
| Undefined or duplicate name; a label named like a register | Error (E0105, E0106, E0101) |
| An `.equ` defined through itself | Error (E0604) |
| `sc0.FERR` when `sc0` is not in the run, or has no state `FERR` | Error (E0605, E0105) |
| A value that does not fit its field (`LI r1, 300`, `LD r1, [r2+64]`, `JMP 512`) | Error that names the range (E0110) |
| A branch target more than 32 words back or 31 forward | Error, with how to rewrite it (E0603) |
| More than 512 words | Error at the first line that does not fit (E0305) |

Not checked: code that runs into data or into a host buffer, and a program that runs past its last
instruction.

### 4.6 What it cannot catch

- The main core can change pins and reload sub-cores while running. The assembler does
  not follow what main-core code does at run time.
- Timing mistakes and protocol mistakes: those are for the testbench.

### 4.7 Additions to the architecture's syntax

Architecture §6.7 leaves these open:

| Item | Decision |
|---|---|
| Counter events "SA shift" and "SB capture" (`.cnt dec=`, `inc=`) | Written `SA.SHIFT` and `SB.CAP` (the reference assembler has `SASH` and `SBCAP`) |
| The flag that enables the gated `.pre` jumps in a state | Written `[PE]`, with the brackets, as in the reference assembler. `PE` alone is an error. |
| Settings the source does not give | 0, except as in the sub-core programming guide §8.3: timer compare 0xFFFF (never), shifter `n` 8, output lane k mod lanes |
| `.tap pins=uo6:4` | Error: a tap range stays within `uo1`–`uo7` or `uio0`–`uio7` |
| `.tap` in the metadata | `"TAP": {"pad": "uio0", "count": 8}` under `pins`; SA lane i drives the i-th pin |

## 5. Error messages (in the style of Rust)

Every message says what is wrong, where, and how to fix it. Example, with `uart_tx.s`
included for both `sc0` and `sc1`:

```
error[E0201]: pin `uo2` is driven by two sub-cores
  --> uart_tx.s:1:13
   |
 1 | .out O0 pin=uo2 mode=pp idle=1 init=SA
   |             ^^^ `sc1` drives `uo2` here
   |
   = note: `sc0` already drives `uo2` (line 1 of uart_tx.s, included from chip.s:5)
   = note: for `sc1`, this file is included from chip.s:8
   = help: give each sub-core its own pin; free output pins: uo1, uo3, uo4, uo5, ...
```

And a spelling mistake:

```
error[E0103]: unknown micro-op `SA.LAOD`
  --> uart_tx.s:4:23
   |
 4 | GO  : -> RUN | T1.GO, SA.LAOD
   |                       ^^^^^^^ not a micro-op
   |
   = help: did you mean `SA.LOAD`?
```

| Rule |
|---|
| File, line and column, the source line, and a marker under the exact text. |
| A `help` line whenever the tool can suggest a fix. |
| The include path is shown when a file is used more than once. |
| Each error has a fixed code (`E0201`). Tests check the code, so wording can improve without breaking them. |
| Warnings (`W0201`) are printed and listed in the metadata, but the file is still written. |
| One run reports every independent error it finds, not only the first. Chip-wide checks run only once every core assembles cleanly, so one mistake does not cause a list of false ones. For the same reason a core with a missing include is not checked further. |

### 5.1 Codes

Every code has a broken example and its exact message in `software/proto_asm/tests/errors/` (sub-core),
`tests/main_errors/` (main core) or `tests/chip_errors/` (whole chip).

| Code | Meaning |
|---|---|
| E0101 | Syntax: something else was expected here; a bad label or name |
| E0102 | Unknown directive |
| E0103 | Unknown action or output in a state; `PE` without brackets |
| E0104 | Unknown condition |
| E0105 | Undefined label, state or name (also `sc0.X` when sc0 has no state X) |
| E0106 | A label or name defined twice |
| E0107 | Unknown parameter of a directive |
| E0108 | A parameter given twice |
| E0109 | Not a valid value: number, character, pin, choice, core name |
| E0110 | Value out of range or too large for its field |
| E0111 | A required parameter is missing |
| E0112 | Reserved for "not supported yet"; v0.5 has nothing left that uses it |
| E0113 | A directive or `.core` given twice where only one is allowed |
| E0201 | One pin driven by two outputs or two sub-cores |
| E0202 | Not usable as an output (`uo0`, an input pin) |
| E0203 | One `name=` on two pins |
| E0204 | `.tap` on sc1 or sc3 |
| E0205 | `.tap` range runs past the last pin |
| E0301 | Too many states (16, 24 or 32; 8 with `.base 8`) |
| E0302 | A core with no states / no instructions |
| E0303 | `.split` or `.base` on the wrong core |
| E0304 | The two cores of a pair use the same program rows |
| E0305 | Main-core program over 512 words |
| E0401 | More than one pin action in a state |
| E0402 | More than two micro-ops in a state |
| E0403 | Two of `SA.LOAD`, `SA.SKIP`, `CNT.LDF` in one state |
| E0404 | Timer `rld` larger than `per` |
| E0405 | Shifter `n` not a multiple of `lanes` |
| E0406 | SB `pin` plus `lanes` past the last input |
| E0407 | `MATCH`, `EXT`, `DISP` or `PATk` used but not set up |
| E0408 | A `DISP` state with a condition |
| E0409 | `DISP` target not aligned to 4 or 8 |
| E0501 | A line that belongs to no core; a chip file with no `.core` |
| E0502 | `.core` in an included file |
| E0503 | `.core` together with `--core` |
| E0504 | An included file cannot be read |
| E0505 | A file includes itself |
| E0601 | Unknown main-core instruction |
| E0602 | A register was expected |
| E0603 | Branch target out of reach |
| E0604 | An `.equ` defined through itself |
| E0605 | `sc0.X` used, but sc0 is not in the run |
| W0201 | Open-drain or released output on a `uo` pin (they cannot stop driving) |
| W0202 | A sub-core reads `ui0`–`ui2`, the host's SPI inputs |
| W0203 | Both outputs of a pair set to `aux=NPART` |

## 6. Effect on the Image format

Applied to [image_format.md](image_format.md):

| Item | Change | Why |
|---|---|---|
| `producer` | Becomes `content`: 1 = one core, 2 = whole chip | There is only one tool. |
| `split` | One field per pair (`sc0`/`sc1` and `sc2`/`sc3`), using the reserved byte | A whole chip can have two different splits. |
| `ctrl` kind and `sys` block | Removed | They only carried reset and start commands. |
| Packager rows | Removed | The packager is part of this tool. |
| JSON parser in C | No longer needed | Sub-core labels are already in memory when the main core is assembled. |

## 7. What the loader must do (later)

Recorded here because the assembler leaves it out on purpose:

1. Make sure all cores are halted, then write the program and configuration sections.
2. Soft-reset each loaded sub-core.
3. Write the pin sections. The pin-layer specification wants pins connected after the
   soft reset, so the loader must split the Image at this point.
4. Start the cores.

The loader needs a way to know which cores to start. The section table tells it which
ones were loaded. An Image does not clear cores or pins it does not mention, so the
loader should reset the chip before loading a new program.

## 8. Changes from the verification requirements

In addition to [image_format.md §12](image_format.md#12-changes-from-the-verification-requirements);
the verification owner should agree to these too.

| Requirement | Was | Now |
|---|---|---|
| R-PKG-1 to R-PKG-4 | A separate packager | Part of the assembler |
| R-IMG-6, R-PKG-1, R-PKG-2 | The chip load file contains SOFT_RESET and start writes | The loader does both (§7) |
| R-API-2, R-PAIR-1 | `--sc n`, `--partner` | `--core`, and a file with both cores of the pair |
| R-MC-3 | Main-core assembler imports Image metadata | `sc0.LABEL` in the same run |

## 9. Open points

- Where the host buffers are in SRAM, and how the host and the main core tell each other that data
  is ready. It does not affect the assembler; main-core programs need it.
- Input filters: the pin-layer specification says the assembler corrects timings for
  them, but the syntax has no filter directive.
- The loader (§7) and `--strip` (image_format.md §7).
- Architecture §7.2 still has the UART receive program with the bug fixed in `examples/uart_rx.s`
  (`T1.STOP`); the architecture document should be corrected.
- The verification owner should know: chip files need no `--core` (the Python helper always passes
  one), `pins` may have a `TAP` key, and timer compare now defaults to 0xFFFF (§4.7).

## 10. Outputs

### 10.1 Image

As in [image_format.md](image_format.md). In short: a sub-core is written as its 34 configuration
words (`cfg`), its program rows (`prog`, two words per state, low word first; rows borrowed with
`.split` are a section of the partner) and its pad words (`pad`, last). The main core is one
`sram` section from address 0. Words the source does not set get their default (§4.7); unused rows are 0.

### 10.2 Listing (`--lst`)

Plain text for people, not for tools; its layout may change.

- Main core: every word with its address and source line, then its labels and `.equ` names.
- Each sub-core: every state with its number, address, word and decoded fields (condition, targets,
  PE, pin action, micro-ops) and its source line; then every configuration word the source sets,
  with its fields (`T1_PER=433`).
- Every pad that is driven, by which core and output.

### 10.3 Metadata

JSON inside the Image (image_format.md §7): tool and version, every source file with its CRC32,
the cores and where each starts, the source line of every word, labels (`symbols`; for the main core
also its `.equ` values), pins with their names, the decoded configuration, and the warnings. The
testbench uses it to find pins by name and states by label.

## 11. Code and tests

| File (`software/proto_asm/`) | Content |
|---|---|
| `src/main.c` | command line |
| `src/source.c`, `src/reader.c` | source files; `.core` and `.include` (first pass) |
| `src/lex.c` | tokens, shared by both languages |
| `src/sc_isa.c`, `src/sc_asm.c` | sub-core names and codes; reading and checking a sub-core program |
| `src/mc_asm.c` | main-core program: two passes (addresses, then values and words) |
| `src/chip.c` | all cores of a run, checks between them (§4.1) |
| `src/emit.c` | Image sections, metadata, listing |
| `src/diag.c` | messages (§5) |
| `src/image.c`, `src/crc32.c`, `src/dump.c` | the Image file |

`make test` builds the tool with run-time checks (undefined behaviour; `ASAN=1` for memory) and runs
`tests/run.py` (Python 3, standard library only):

1. **Encodings** typed in from the documents, not from the C code: every condition, action and
   directive field of the architecture; every instruction of Appendix A.
2. **Examples** (`examples/`): the architecture's §7 programs and the main-core programs of the
   reference models, against the words of the reference assemblers (`tests/expected/`, written by
   `tests/reference.py` from `pe_arch1_model` and `mc11.py`, which are not in the repository).
   UART TX/RX against words encoded by hand.
3. **Whole chips**: each against the same programs assembled one at a time; sub-core labels in
   main-core code.
4. **Messages**: every error and warning code against its exact expected text.

Also checked by hand: no memory errors (valgrind) on all test files; the verification team's Python
Image reader loads every kind of Image unchanged; a whole-chip `.split` program gives the same 123
register writes as the reference assembler, and the reference simulation runs it correctly.
**Checked on the RTL:** UART TX, RX and TX→RX with v0.1 (iverilog, scratch bench). The later
features (`.split`, the main core and others) are checked only against the reference models.

## 12. Versions

On GitHub `Siva-21/protocol-emulator`, each merged into `main` through a pull request.

| Version | Pull request | Content |
|---|---|---|
| v0.1 | #13 | Image writer and reader, CRC32, `--dump`; sub-core: `--core scN`, `.out`, `.evu`, `.tmr`, `.shf`, `.entry`, all conditions and actions, messages, listing |
| v0.1 fix | #16 | `examples/uart_rx.s` fixed (`T1.STOP`); `name=` for pins; metadata gaps |
| v0.2 | #17 | Every other single sub-core directive |
| v0.3, v0.4 | #19 | `.core` and `.include` (whole chips, pin clashes between cores); `.split`, `.base`, `[PE]` with brackets, defaults of the programming guide; examples moved to `examples/` |
| v0.5 | not merged yet | Main core: all instructions, `.equ`, `.word`, `.byte`, `LA`, `sc0.LABEL` |
