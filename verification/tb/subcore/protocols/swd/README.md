# SWD

Tests of the SWD host program `software/proto_asm/examples/swd_host.s` on the sub-core.
What is checked, and by which test: [swd_testplan.md](swd_testplan.md).

**Status (2026-12-30):** with the main core writing the count and the first pair word
back to back, the program reads DPIDR 0x2BA01477, writes and reads back DP and AP
registers, and handles WAIT, FAULT and no answer (MARK, halt, retry after soft reset)
with no contention on SWDIO, on `sc0` and `sc1`. Two open findings in the program
(F-1, F-2), the same two as in JTAG; the tests that show them fail until it is fixed.

## Files

| File | What |
|---|---|
| [swd_testplan.md](swd_testplan.md) | program requirements, measured limits, checks, tests, coverage |
| [swd.py](swd.py) | SWD from ADIv5: request / packet / line-reset builders as (value, drive) pairs, FIFO A / FIFO B words, `Target` (the TB as an SWD-DP: line reset, DPIDR, registers, an ACK plan) |
| [swd_sva.sv](swd_sva.sv) | assertions: SWD-1 never two drivers on SWDIO, SWD-2 host changes SWDIO only while SWCLK is low, SWD-3 SWCLK high phase |
| [test_swd.py](test_swd.py) | the `Swd` bench (main core with MARK recovery), the tests, the program list |

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every SWD test | `make TEST=test_swd` |
| the tests of one finding | F-1 `make TEST=test_swd_back_to_back`, F-2 `make TEST=test_swd_slow_main_core` |
| repeat a run | `make SEED=1234 TEST='…'` |
| try another program | `make TEST=test_swd PROGRAM=software/proto_asm/examples/my_swd.s` |
| many seeds | `python3 scripts/run_seeds.py --seeds 20 --test test_swd` |

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/swd_host.s` | `test_swd`, `test_swd_directed`, `test_swd_back_to_back`, `test_swd_slow_main_core` |

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-30, `make SEED=4 TEST=test_swd_back_to_back` | `swd_host.s`: as JTAG F-1. SA is in stream mode, so a sequence of 8 × k cycles takes the next FIFO A word (the next sequence's count) at its last SWCLK fall. A packet with 2 idle cycles is 48 = 6 × 8 cycles, so packets queued back to back break: the program reads a pair word as the count, a wrong ACK, MARK and halt. | software owner. Stop SA at the end of a sequence before the reload, or state in the header that after 8 × k cycles the next sequence may be queued only when the previous one is done. Not tried. Open |
| F-2 | 2026-12-30, `make SEED=4 TEST=test_swd_slow_main_core` | `swd_host.s`: as JTAG F-2. `RAW` / `PKT` pop the count (`CNT.LDF`) and one clock later `RGO` / `PGO` do `SA.LOAD`; if the first pair word is written 2 or more clocks after the count, SA starts empty, the request goes out one cycle late and the ACK is read wrong (MARK, halt). | software owner. Suggested and checked on a copy, still 16 states (slow-main-core, directed and random tests pass): pop the count in `CW` (`CW : TXTAG ? RAW : PKT \| SB.ARM, CNT.LDF`) and wait for the first word in `RAW` / `PKT` (`RAW : TXNE ? RGO : RAW`, `PKT : TXNE ? PGO : PKT`). Open |

## Open points for the software owner

- Header (S-1): SWCLK rate, FIFO A rules for the main core (F-1, F-2), the recovery after
  a MARK (soft reset, flush A and B, run, retry), the target timing the program needs
  (SWDIO valid within 7 clocks of the SWCLK rise).
- FIFO A running empty in the middle of a packet: SWCLK goes on with a stale SWDIO
  (`udf=hold`), no flag (as JTAG).
- Pin names (`name=SWCLK`, `SWDIO`).
