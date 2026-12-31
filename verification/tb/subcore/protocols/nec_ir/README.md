# NEC IR receive

Tests of the NEC infrared receive program `software/proto_asm/examples/nec_ir_rx.s` on the
sub-core. What is checked, and by which test: [nec_testplan.md](nec_testplan.md).

**Status (2026-12-30):** the program measures marks and spaces within ±1 µs from 60 ns up
to 65535 µs, ends each frame 12 ms after the last edge, and an NEC frame with ±60 µs
jitter decodes to its address and command, on `sc0` and `sc1`. One open finding (F-1,
low severity: 20 ns pulses); the short-pulse tests that show it fail until it is fixed.

## Files

| File | What |
|---|---|
| [nec_testplan.md](nec_testplan.md) | program requirements, measured limits, checks, tests, coverage |
| [nec.py](nec.py) | NEC from the format: `frame`, `repeat`, `widths` (what the program measures), `classify` (the main core's decoding), `Driver` (the IR receiver output) |
| [test_nec.py](test_nec.py) | the `Nec` bench, the tests, the program list |

The program drives no pad, so there is no protocol SVA; `pads_sva` checks that every pad
stays released.

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)). An NEC frame
is about 80 ms of simulated time: `test_nec_directed` takes about 2 minutes per sub-core.

| To | Command |
|---|---|
| run every NEC test | `make TEST=test_nec` |
| the fast ones only | `make TEST='test_nec/'` (random) or `make TEST=test_nec_short` |
| the tests of F-1 | `make TEST=test_nec_short_pulse` |
| many seeds | `python3 scripts/run_seeds.py --seeds 8 --test 'test_nec/'` |

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/nec_ir_rx.s` | `test_nec`, `test_nec_directed`, `test_nec_short_pulse` |

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-30, `make SEED=4 TEST=test_nec_short_pulse` | `nec_ir_rx.s`: a 1-clock (20 ns) pulse on the input breaks the frame. `WF : EXT ? CK : WF` waits for the next mark (E0) or the timeout (T2P), and `CK : ui4 ? END : MK` decides which by the line level one clock later. A 1-clock mark is over by then: the program ends the frame (a false MARK in the middle of the train). A 1-clock space: its fall (E0) comes while the program is still in `SP`, the event pulse is missed, and the next mark is lost (299 µs measured of 400). Making E0 / E1 sticky does not help (tried). Low severity: an IR receiver output rarely has 20 ns glitches. | software owner. Decide by the event, not by the level (e.g. a state per event instead of `CK`), or filter the input (pin layer glitch filter). Not tried. Open |

## Open points for the software owner

- Header (N-1): pin and polarity, µs unit, the 12 ms frame end, FIFO B words, the
  shortest pulse measured (3 clocks mark, 2 clocks space).
- An input stuck low: the program waits in `WR` without a timeout (the width saturates at
  65535 µs, no MARK).
- Frames closer than 12 ms merge into one train.
