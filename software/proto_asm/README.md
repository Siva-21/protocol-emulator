# proto-asm

Assembler for the Protocol Emulator. Design: [assembler_design.md](../docs/assembler_design.md);
output file: [image_format.md](../docs/image_format.md).

**v0.4** assembles the programs of one or all four sub-cores, with every directive and action of the
architecture. The main core comes next.

```
make                                                    build build/proto-asm
build/proto-asm --core sc0 examples/uart_tx.s -o uart_tx.pei --lst uart_tx.lst
build/proto-asm chip.s                                  several sub-cores, see below
build/proto-asm --dump uart_tx.pei                      print the output file as text
make test                                               needs Python 3, standard library only
```

| | v0.4 |
|---|---|
| States | all conditions, pin actions and micro-ops |
| Directives | `.out`, `.evu`, `.tmr`, `.cnt`, `.shf`, `.match`, `.pre`, `.ext`, `.disp`, `.pat`, `.tap`, `.sbit`, `.entry`, `.split`, `.base`, `.core`, `.include`; `.out` and `.evu` take an optional `name=` for the pin |
| Not yet | the main core |

Anything not supported yet is reported as error `E0112`, never skipped.

A chip file says which program runs on which sub-core. Two sub-cores driving one pin is an error:

```
; chip.s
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
| `src/chip.c` | all cores of a run, and the checks between them |
| `src/emit.c` | encoding, metadata and listing |
| `src/diag.c` | error messages |
| `src/image.c`, `src/crc32.c`, `src/dump.c` | the output file |
| `examples/` | UART transmit and receive, the other programs of architecture §7, and a whole chip (`i2c_multi_with_uart.s`) |
| `tests/errors/` | one broken program per error code, with the exact message expected |
| `tests/chip_errors/` | the same for whole-chip files |
| `tests/chips/` | chip files, compared with the same programs assembled one at a time |
| `tests/expected/` | the words expected for the example programs, from the architecture's reference assembler (`tests/reference.py`) |
