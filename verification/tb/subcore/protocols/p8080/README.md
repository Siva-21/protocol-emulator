# 8080 parallel write

Tests of the 8080-style write program `software/proto_asm/examples/parallel_8080.s` on the
sub-core. What is checked, and by which test: [p8080_testplan.md](p8080_testplan.md).

**Status (2026-12-31):** every pushed command and data byte reaches the display controller
with the right D/C_n, and every write meets typical 8080 limits, on `sc0` (the only
sub-core with SA pad taps, with SC2). One open finding (F-1): the WR_n low phase is
sometimes 20–40 ns instead of the 100 ns the program configures; the test that shows it
fails until the program is fixed. The fix is one line and checked.

## Files

| File | What |
|---|---|
| [p8080_testplan.md](p8080_testplan.md) | program requirements, reference limits, measured timing, checks, tests, coverage |
| [p8080.py](p8080.py) | the 8080 write cycle: `Device` (the TB as the display controller), `timing` (setup / hold / phases around every WR_n rise), `LIMITS` |
| [p8080_sva.sv](p8080_sva.sv) | assertion: P80-2 CS_n changes only while WR_n is high |
| [test_p8080.py](test_p8080.py) | the `P8080` bench, the tests, the program list |

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every 8080 test | `make TEST=test_p8080` |
| the test of F-1 | `make TEST=test_p8080_strobe_sweep` |
| many seeds | `python3 scripts/run_seeds.py --seeds 20 --test test_p8080` |

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/parallel_8080.s` (`sc0` only) | `test_p8080`, `test_p8080_directed`, `test_p8080_strobe_sweep` |

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-31, `make SEED=4 TEST=test_p8080_strobe_sweep` | `parallel_8080.s`: as I2C F-3. T1 runs free (`.tmr T1 per=4`), and `WRL : T1P ? WRH : WRL \| O0=0, T1.GO` tests T1P in its entry clock, before `T1.GO` restarts it. When the main core's word arrives so that the old T1 period ends in that clock, WR_n goes low for only 1–2 clocks (20–40 ns, 12 of 31 writes in the sweep) instead of 5; data setup to the WR_n rise drops to 40 ns. It still meets a 15 ns controller, but not the 100 ns the program states, and fails a slower display. | software owner. Suggested and checked on a copy (all 3 tests pass, WR_n low always 140 ns): `.tmr T1 per=4 oneshot=1`. Open |

## Open points for the software owner

- Header (P-1): pins, the strobe timing, tagged = command, `sc0` / `sc2` only.
- The WR_n phases come out at 140 ns low (5 clocks of T1 + 2 states), not 100 ns.
