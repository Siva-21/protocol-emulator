# proto-asm

Assembler for the Protocol Emulator. Design: [assembler_design.md](../docs/assembler_design.md);
output file: [image_format.md](../docs/image_format.md).

**v0.2** assembles one sub-core program with its own 16 states. It has every sub-core directive and
action of the architecture except sharing program space with the partner (`.split`, `.base`).

```
make                                                    build build/proto-asm
build/proto-asm --core sc0 examples/uart_tx.s -o uart_tx.pei --lst uart_tx.lst
build/proto-asm --dump uart_tx.pei                      print the output file as text
make test                                               needs Python 3, standard library only
```

| | v0.2 |
|---|---|
| States | all conditions, pin actions and micro-ops |
| Directives | `.out`, `.evu`, `.tmr`, `.cnt`, `.shf`, `.match`, `.pre`, `.ext`, `.disp`, `.pat`, `.tap`, `.sbit`, `.entry`; `.out` and `.evu` take an optional `name=` for the pin |
| Not yet | `.split`, `.base`, `.core`, `.include`, the main core |

Anything not supported yet is reported as error `E0112`, never skipped.

| Folder | Content |
|---|---|
| `src/sc_isa.c` | the hardware's names and codes |
| `src/lex.c`, `src/sc_asm.c` | reading and checking a sub-core program |
| `src/sc_emit.c` | encoding, metadata and listing |
| `src/diag.c` | error messages |
| `src/image.c`, `src/crc32.c`, `src/dump.c` | the output file |
| `tests/errors/` | one broken program per error code, with the exact message expected |
| `tests/programs/` | the single-core programs of architecture §7, with the words expected for each |
