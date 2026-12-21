# proto-asm

Assembler for the Protocol Emulator. Design: [assembler_design.md](../docs/assembler_design.md);
output file: [image_format.md](../docs/image_format.md).

**v0.5** assembles the programs of the main core and the four sub-cores, alone or together in one
Image, with every instruction, directive and action of the architecture.

```
make                                                    build build/proto-asm
build/proto-asm --core sc0 examples/uart_tx.s -o uart_tx.pei --lst uart_tx.lst
build/proto-asm --core main examples/main/uart_8e1_crc.s
build/proto-asm chip.s                                  several cores, see below
build/proto-asm --dump uart_tx.pei                      print the output file as text
make test                                               needs Python 3, standard library only
```

| | v0.5 |
|---|---|
| Sub-core states | all conditions, pin actions and micro-ops |
| Sub-core directives | `.out`, `.evu`, `.tmr`, `.cnt`, `.shf`, `.match`, `.pre`, `.ext`, `.disp`, `.pat`, `.tap`, `.sbit`, `.entry`, `.split`, `.base`; `.out` and `.evu` take an optional `name=` for the pin |
| Main core | all instructions of the Main Subsystem specification, Appendix A; `.equ`, `.word`, `.byte`, `LA`; values with `+`, `-`, `*`, characters, and `sc0.LABEL` for the state numbers of a sub-core in the same file |
| Both | `.core`, `.include` |

Every error code and its meaning: [assembler_design.md §5.1](../docs/assembler_design.md#51-codes).

A chip file says which program runs on which core. Two sub-cores driving one pin is an error:

```
; chip.s
.core main
.include "examples/main/uart_8e1_crc.s"

.core sc0
.include "examples/uart_tx.s"

.core sc1
.include "examples/uart_rx.s"
```

| Folder | Content |
|---|---|
| `src/sc_isa.c` | the hardware's names and codes |
| `src/source.c`, `src/reader.c` | source files; `.core` and `.include` |
| `src/lex.c`, `src/sc_asm.c` | reading and checking a sub-core program |
| `src/mc_asm.c` | reading, checking and encoding a main-core program |
| `src/chip.c` | all cores of a run, and the checks between them |
| `src/emit.c` | encoding, metadata and listing |
| `src/diag.c` | error messages |
| `src/image.c`, `src/crc32.c`, `src/dump.c` | the output file |
| `examples/` | UART transmit and receive, the other programs of architecture §7, and a whole chip (`i2c_multi_with_uart.s`) |
| `examples/main/` | the main-core programs of the reference models: UART 8E1 with CRC, HDLC bit stuffing in software and with the bit-stream unit |
| `tests/errors/` | one broken program per error code, with the exact message expected |
| `tests/main_errors/` | the same for the main core |
| `tests/chip_errors/` | the same for whole-chip files |
| `tests/chips/` | chip files, compared with the same programs assembled one at a time |
| `tests/expected/` | the words expected for the example programs, from the reference assemblers (`tests/reference.py`; `mc11.py` for the main core) |
