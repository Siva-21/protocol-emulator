# SPI

Tests of the SPI controller and SPI target programs of `software/proto_asm/examples/` on
the sub-core. What is checked, and by which test: [spi_testplan.md](spi_testplan.md).

**Status (2026-12-29):** random and directed tests pass on `spi_controller.s` and
`spi_target.s` (proto-asm v0.5, 50 MHz), on `sc0` and `sc1`, except
`test_spi_target_shared_bus`, which fails on finding F-2 until `spi_target.s` is fixed.
Two open findings, both in the programs, for the software owner.

## Files

| File | What |
|---|---|
| [spi_testplan.md](spi_testplan.md) | program requirements, measured limits, checks, tests, coverage |
| [spi.py](spi.py) | SPI from the bus definition (mode 0): `Trace` (pad edges), `decode` (bits and edge times per CS_n window), `TargetModel` (the TB as target, for the controller program), `Controller` (the TB as controller, for the target program) |
| [spi_sva.sv](spi_sva.sv) | assertions on the pads: SPI-1 data changes only while SCK is low, SPI-2 SCK / CS_n idle, SPI-3 SCK phase lengths, SPI-4 MISO driven / released with CS_n |
| [test_spi.py](test_spi.py) | the `Ctl` / `Tgt` benches, the tests, the program lists, the timing limits |

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every SPI test | `make TEST=test_spi` |
| run the controller or the target tests | `make TEST=test_spi_controller` / `make TEST=test_spi_target` |
| run the shared-bus test (F-2) | `make TEST=test_spi_target_shared_bus` |
| run only the directed ones | `make TEST='test_spi_.*_directed'` |
| run one variant | `make TEST='test_spi_target/prog=spi_target/core=sc1/stimulus=aborts'` |
| repeat a run | `make SEED=1234 TEST='…'` (seed and command are in the run report) |
| try another program | `make TEST=test_spi_target PROGRAM=software/proto_asm/examples/my_target.s` |
| many seeds | `python3 scripts/run_seeds.py --seeds 50 --test test_spi` |

The log shows, per test, the program, sub-core and pins; for the controller the SCK
rate, CS_n lead / lag and the shortest CS_n high time; the scoreboard counts.

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/spi_controller.s` | `test_spi_controller`, `test_spi_controller_directed` |
| `software/proto_asm/examples/spi_target.s` | `test_spi_target`, `test_spi_target_directed`, `test_spi_target_shared_bus` |

A new SPI program must meet the [program requirements](spi_testplan.md#2-program-requirements)
(mode 0, 8 bits MSB first, timing from configuration). Add it to `CTL_PROGRAMS` or
`TGT_PROGRAMS` at the top of `test_spi.py`; every controller or target test then runs on it.

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-29, `make SEED=5 TEST='test_spi_controller_directed/prog=spi_controller/core=sc0'` | `spi_controller.s`: CS_n is high for only 2 clocks (40 ns) between two transfers when the main core pushes the next byte just after the last byte ended: `NEXT` found FIFO A empty, `HOLD` ignores FIFO A, `IDLE` raises CS_n and leaves at once, `XFER` lowers it. Nothing in the program sets a minimum CS_n high time; many SPI devices need 50–100 ns or more (deselect time). The RTL does what the program says. The test checks ≥ 1 clock and reports the shortest. | software owner. Suggested: one more state after `HOLD`, e.g. `DESEL : T2P ? IDLE : DESEL \| O2=1, T2.GO` (6 states, deselect time set by T2). Open |
| F-2 | 2026-12-29, `make SEED=5 TEST=test_spi_target_shared_bus` | `spi_target.s`: SCK and MOSI moving while CS_n is **high** (the controller talking to another target on the same bus) put words into this target's FIFO B: `IDLE` arms SB (`SB.ARM`) and SB samples MOSI on every SCK rise, selected or not. Leftover bits also shift the next own transfer (seen in a random run: 0x00 received as 0x20). A target must ignore the bus while not selected. | software owner. Suggested, checked with a copy of the program (all 8 target tests pass): `SB.ARM` in `XFER` instead of `IDLE`, and `SB.STOP` in `ABORT`. Open |

## Open points for the software owner

- Program headers (S-1): SCK rate (controller); the timing the target needs from the
  controller and the MISO timing it gives (the measured limits in
  [testplan §3](spi_testplan.md#3-testbench-role)); the MISO valid time the controller
  needs (2 clocks after the SCK fall).
- Pin names (S-4): `name=CS_n`, `SCK`, `MOSI`, `MISO`. Until then the testbench finds the
  pins from the configuration.
- F-1 and F-2 above.
- `spi_target.s` header: state the FIFO A rule for the main core. A transfer of n
  complete bytes takes n + 1 words: SA (stream) must show the next byte's first bit at
  the 8th SCK fall, before the target can know whether the controller goes on, and
  `ABORT` drops that word at CS_n rise. Every streaming SPI target works this way; the
  main core must push only the replies of the current transfer. The testbench models
  it (testplan §3).
- Programs for modes 1–3 and the clk/4 controller (architecture §7.3), if wanted.
