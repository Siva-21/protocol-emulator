# I2C

Tests of the I2C controller programs of `software/proto_asm/examples/` on the sub-core.
What is checked, and by which test: [i2c_testplan.md](i2c_testplan.md).

**Status (2026-12-30):** `i2c_controller.s` (on `sc0` and `sc1`) and `i2c_multi_controller.s`
(chip file `i2c_multi_with_uart.s`, with UART TX on `sc1`) do writes, reads, repeated
START, NACKs and clock stretching within Standard-mode timing, and the multi-controller
loses and wins arbitration correctly against a slower controller. Three open findings in
the programs (F-1 to F-3); the tests that show them fail until the programs are fixed,
and F-3 also makes about 4 in 10 random runs with stretching fail.

## Files

| File | What |
|---|---|
| [i2c_testplan.md](i2c_testplan.md) | program requirements, measured timing, checks, tests, coverage |
| [i2c.py](i2c.py) | I2C from UM10204: FIFO A word builders, `decode` (bus events from the trace), `timing_errors` (Standard-mode limits), `Line` (wired-AND of the TB devices), `Target` (the TB as target, a plan per transaction), `Competitor` (the TB as a second controller) |
| [i2c_sva.sv](i2c_sva.sv) | assertions on the DUT's drive: I2C-1 open drain, I2C-2 never SCL and SDA in the same clock |
| [test_i2c.py](test_i2c.py) | the `I2c` bench, the tests, the program lists |

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every I2C test | `make TEST=test_i2c` |
| the single controller only | `make TEST=test_i2c_controller` |
| the multi-controller only | `make TEST=test_i2c_multi` |
| the tests of one finding | F-1 `make TEST=faster`, F-2 `make TEST=busy_bus`, F-3 `make TEST=stretch_sweep` |
| repeat a run | `make SEED=1234 TEST='…'` (seed and command are in the run report) |
| try another program | `make TEST=test_i2c_controller PROGRAM=software/proto_asm/examples/my_i2c.s` |
| many seeds | `python3 scripts/run_seeds.py --seeds 20 --test test_i2c` |

On a mismatch the log lists every bus event next to the expected one, and every SCL /
SDA / drive change before the first wrong event.

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/i2c_controller.s` | `test_i2c_controller`, `test_i2c_controller_directed`, `test_i2c_controller_stretch_sweep` |
| `software/proto_asm/examples/i2c_multi_with_uart.s` (includes `i2c_multi_controller.s` and `uart_tx.s`) | `test_i2c_multi`, `test_i2c_multi_stretch_sweep`, `test_i2c_multi_arbitration`, `test_i2c_multi_busy_bus` |

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-30, `make SEED=3 TEST='test_i2c_multi_arbitration/prog=i2c_multi_with_uart/case=lose_address/clock=faster'` | `i2c_multi_controller.s`: an arbitration loss is missed when the other controller's SCL high phase is shorter than this one's. The check is made after this controller's own tHIGH (`WHI : T2P ? AR1`, then `AR2 : SBIT ?`, `AR3 : uio1 ?`). By then the other controller has already pulled SCL low (UM10204 §3.1.7: SCL is high only as long as the *shortest* high phase), SA has shifted on that real fall (E1), and `SBIT` is already the next bit. Both controllers go on; the bus carries the wired-AND of the two (0xA0 and 0x60 gave 0x20). With a longer high phase on the other side, the loss is detected correctly. | software owner. Suggested: test SDA right after the real SCL rise (e.g. a state entered on E0, or compare SB's sample at the rise with the bit sent), not at the end of the own tHIGH. Not tried. Open |
| F-2 | 2026-12-30, `make SEED=3 TEST=test_i2c_multi_busy_bus` | `i2c_multi_controller.s`: no bus-busy detection. `IDLE → CHK → STB` only waits for SCL high, so a transfer pushed while another controller has the bus makes a START in the middle of it. Seen: the other controller's 0x22 became 0x08, *both* controllers then lost arbitration and released the bus without a STOP, and this one waits in `BUSY` for a STOP that never comes (bus hang). UM10204: no START while the bus is busy. | software owner. Suggested: an event unit on START (SDA fall qualified by SCL high) with a preemption gated in `IDLE` to `BUSY` (which already waits for the STOP), then tBUF before the START. Not tried. Open |
| F-3 | 2026-12-30, `make SEED=3 TEST=stretch_sweep` (also `test_i2c_multi`, seed 3) | `i2c_controller.s` and `i2c_multi_controller.s`: T1 runs free (`.tmr T1 per=249`). Every state of the form `X : T1P ? Y : X \| T1.GO` (`LOW`, `STC`, `STD`, `ENDB`; in the multi-controller also `WLOW`, `RLOW`) tests T1P in its entry clock, before `T1.GO` restarts T1 (architecture §4.2). When clock stretching moves the SCL rise so that the old T1 period ends in that clock, the state ends at once. Seen: in `LOW`, SCL low for 40–60 ns, then SA shifts while SCL is high, a false STOP, the transfer broken (9 of 10 random failures over 8 seeds); in `STC`, a START 140 ns after the STOP (tBUF ≥ 4.7 µs, 1 of 10). It happens for one stretch length in every 250 clocks: about 4 in 10 random runs with stretching fail. Same kind as UART F-1. | software owner. Suggested and checked on copies of both programs: `.tmr T1 per=249 oneshot=1` (T1 stops at its period end); all stretch-sweep tests pass. Open |

## Open points for the software owner

- Headers (I-1): speed mode and rate, what the main core must do after a MARK (flush,
  re-queue), and that the multi-controller needs `.split 24` (sc0 / sc2 only).
- Pin names (I-4): `name=SCL`, `name=SDA`.
- Bus recovery: neither program can free a bus whose SDA a target holds low (UM10204
  §3.1.16: 9 clocks), and the multi-controller waits in `BUSY` without a timeout.
- F-1 to F-3 above.
