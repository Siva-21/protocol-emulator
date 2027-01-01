# Quadrature decoder

Tests of the quadrature decoder program `software/proto_asm/examples/quadrature.s` on the
sub-core. What is checked, and by which test: [quad_testplan.md](quad_testplan.md).

**Status (2026-12-31):** the count follows forward motion exactly at up to 6.25 M counts/s,
wraps at 16 bits, and the snapshot handshake gives one word per request, on `sc0` and
`sc1`. One open finding (F-1): the count goes wrong when the encoder moves backward
across its counting edge; every test with backward motion fails until it is fixed. A
fix with the same two event units is checked (all 8 tests pass).

## Files

| File | What |
|---|---|
| [quad_testplan.md](quad_testplan.md) | program requirements, measured limits, checks, tests, coverage |
| [quad.py](quad.py) | quadrature from the encoder definition: `Encoder` (drives A / B through the Gray states; position, count by the definition, and what an A-rise-only decoder shows) |
| [test_quad.py](test_quad.py) | the `Quad` bench (snapshot handshake), the tests, the program list |

The program drives no pad, so there is no protocol SVA; `pads_sva` checks that every pad
stays released.

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every quadrature test | `make TEST=test_quad` |
| the test of F-1 in its simplest form | `make TEST=test_quad_vibration` |
| many seeds | `python3 scripts/run_seeds.py --seeds 20 --test test_quad` |

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/quadrature.s` | `test_quad`, `test_quad_directed`, `test_quad_wrap`, `test_quad_vibration` |

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-31, `make SEED=4 TEST=test_quad` | `quadrature.s`: `E0` counts up on an A rise with B low, `E1` counts down on an A rise with B high. Going backward, the A rise with B high is a different edge from the one counted going forward, so crossing the counting edge backward (A falling with B low) is never undone. Every direction reversal that crosses that edge, and every vibration on it, leaves the count one off; it drifts. Seen: 20 vibrations on one A edge moved the count from 10 to 30 with the shaft still; a random walk read 7 at a position whose count is 8. The architecture model (+37, −12, −30 → 37, 25, −5) passes only because its reversals are on whole cycles. | software owner. Suggested and checked on a copy (all 8 tests pass): `.evu E1 pin=ui4 edge=fall qual=ui5:0` (down on an A fall with B low: the same edge, crossed backward). Same event units, same states. Open |

## Open points for the software owner

- Header (Q-1): pins, the counting edge, 16-bit wrap, the snapshot handshake (mailbox
  bit 0 set, pop, clear), the fastest edge rate (2 clocks between edges).
