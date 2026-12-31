# JTAG

Tests of the JTAG host program `software/proto_asm/examples/jtag.s` on the sub-core. What
is checked, and by which test: [jtag_testplan.md](jtag_testplan.md).

**Status (2026-12-30):** with the main core writing the count and the first pair word
back to back, every TCK carries the queued TMS / TDI, FIFO B holds the TDO bits, and a
TAP model reads IDCODE 0x4BA00477, writes and reads back its data register and passes
through BYPASS, on `sc0` and `sc1`. Two open findings in the program (F-1, F-2); the
tests that show them fail until it is fixed.

## Files

| File | What |
|---|---|
| [jtag_testplan.md](jtag_testplan.md) | program requirements, measured limits, checks, tests, coverage |
| [jtag.py](jtag.py) | JTAG from IEEE 1149.1: FIFO A / FIFO B word builders, `Path` (reset, Shift-IR, Shift-DR moves), `decode`, `Tap` (the TB as a TAP: IR, IDCODE, BYPASS, data register) |
| [jtag_sva.sv](jtag_sva.sv) | assertions on the pads: JTAG-1 TMS / TDI change only while TCK is low, JTAG-2 / JTAG-3 TCK phases |
| [test_jtag.py](test_jtag.py) | the `Jtag` bench, the tests, the program list |

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every JTAG test | `make TEST=test_jtag` |
| the tests of one finding | F-1 `make TEST=back_to_back`, F-2 `make TEST=slow_main_core` |
| repeat a run | `make SEED=1234 TEST='…'` |
| try another program | `make TEST=test_jtag PROGRAM=software/proto_asm/examples/my_jtag.s` |
| many seeds | `python3 scripts/run_seeds.py --seeds 20 --test test_jtag` |

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/jtag.s` | `test_jtag`, `test_jtag_directed`, `test_jtag_back_to_back`, `test_jtag_slow_main_core` |

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-30, `make SEED=4 TEST=test_jtag_back_to_back` | `jtag.s`: a sequence of 8 × k TCKs eats the next FIFO A word. SA is in stream mode (`.shf SA … stream=1`), so at the last TCK fall of a sequence that ends on a word boundary it reloads the next FIFO A word, the count of the next sequence if the main core already queued it. `CNTW` then takes a pair word as the count. Seen: 8 + 5 + 16 + … TCKs queued (55) gave 102 TCKs of wrong pairs and a FIFO B overflow. Sequences of other lengths are fine. | software owner. Either stop SA at the end of a sequence before the reload (e.g. no stream: reload SA from the program every 8 pairs, test `CNT0` first), or state in the header that after 8 × k TCKs the next sequence may be queued only when the previous one is done. Not tried. Open |
| F-2 | 2026-12-30, `make SEED=4 TEST=test_jtag_slow_main_core` | `jtag.s`: `CNTW : -> GO \| CNT.LDF` then `GO : -> RUN \| SA.LOAD, T1.GO` loads the first pair word 2 clocks after the count arrives, without checking that it is there. The main core writes FIFO A one word at a time; if the first pair word comes 2 or more clocks after the count (an interrupt, a slower bus), `SA.LOAD` finds FIFO A empty, TCK starts with the old TMS / TDI and every pair is one TCK late. | software owner. Suggested and checked on a copy (slow-main-core and directed tests pass): a state between `CNTW` and `GO`: `WTA : TXNE ? GO : WTA`. Open |

## Open points for the software owner

- Header (J-1): TCK rate, the FIFO A rules for the main core (see F-1, F-2) and the TDO
  valid time the program needs (2 clocks after the TCK fall).
- FIFO A running empty during a sequence: TCK goes on with the last TMS / TDI (`udf=hold`)
  and no flag is set; the main core must stay one word (8 TCKs) ahead. Stall TCK or flag it?
- TMS is 0 after load although the program says `idle=1` (it follows SA from the start).
- Pin names (`name=TCK`, `TMS`, `TDI`, `TDO`).
