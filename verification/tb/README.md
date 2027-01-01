# Unit tests (cocotb)

Per-block cocotb testbenches, one directory per block:

```
tb/<block>/
  Makefile          cocotb makefile; sources from src/<block>/<block>.f, TOPLEVEL = <block>
  test_<block>.py   cocotb tests
```

- Simulator: Verilator by default (same as `test/`), Icarus via `SIM=icarus`.
- The top-level Tiny Tapeout test stays in `test/` (template layout); this
  directory is for the blocks under `src/<block>/`.
- Output (`sim_build/`, `results.xml`, waveforms) is git-ignored.
- Makefile template and steps: [docs/WORKFLOWS.md](../../docs/WORKFLOWS.md#block-cocotb-test).

| Testbench | Purpose | Status |
|---|---|---|
| [subcore/](subcore/README.md) | sub-core + pin layer + prescaler running protocol programs; checks protocol behaviour at the pads (not the one-block layout above) | environment built; all 13 example programs tested (UART, SPI, I2C, JTAG, SWD, NEC IR, quadrature, 8080, USB LS TX); random and directed tests pass except those showing open findings in the programs (software owner, listed in subcore/README.md) |
