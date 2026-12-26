# Top-level test

A cocotb test for the Tiny Tapeout top `tt_um_protocol_emulator`
(`tb.v` wraps it; `test.py` drives it). It starts a 50 MHz clock, holds `rst_n`
low for 10 cycles, releases it, waits 5 cycles, then checks that `uo_out` and
`uio_oe` are 0 with no X/Z: after reset every pad is 'none' and MISO idles at 0.

The main subsystem's SRAM macro is simulated with the PDK's functional model
when `$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/verilog/` exists, else
with the ports-only black box `verification/stubs/` (enough while no test uses
the SRAM; the GitHub `test` job has no PDK).

## How to run

From the repo root (or `cd test` and drop `-C test`; both work):

```sh
make -C test -B                # RTL, Verilator (default; Icarus if verilator is not on PATH)
make -C test -B SIM=icarus     # RTL, Icarus
make -C test -B GATES=yes      # gate level, Icarus (needs gate_level_netlist.v, see below)
```

On the host, the same through pe-verif, from the repo root:

```sh
verification/docker/pe-shell.sh make -C test -B
```

The Makefile sets `PWD := $(CURDIR)`, so its paths (`$(PWD)/../src`, `tb.v`,
`gate_level_netlist.v`) are relative to `test/` whichever way it is called.

For gate level, harden the design and copy the netlist to
`test/gate_level_netlist.v` (for IHP: `runs/wokwi/final/nl/<top>.nl.v`). `PDK_ROOT`
must point at the PDK (`$PDK_ROOT/ihp-sg13cmos5l/...`). Tiny Tapeout's CI does
this automatically: it runs `make clean`, then `GATES=yes make`, on a runner
with only Icarus (hence the Icarus fallback for RTL runs).

Requirements: `pip install -r requirements.txt` (cocotb 2.1.0); Verilator >= 5.036.

## Waveform

Every run writes `tb.fst` in this directory (`results.xml` holds the test
results). View it with:

```sh
gtkwave tb.fst tb.gtkw
surfer tb.fst
```
