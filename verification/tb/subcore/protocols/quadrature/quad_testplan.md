# Quadrature decoder testplan

What the quadrature decoder program must provide, what the testbench checks, and which
tests and coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** `software/proto_asm/examples/quadrature.s` (architecture 1.0 §7.12, 3 states),
  a ×1 quadrature decoder, on `sc0` and `sc1`: the position counts in hardware; the main
  core reads it with a snapshot (mailbox bit 0 → one FIFO B word). Clock 50 MHz.
- **References:** the quadrature encoder signals: A and B square waves a quarter cycle
  apart, Gray-code states (A, B) 00 → 10 → 11 → 01 → 00 forward (A leads), the reverse
  backward, one edge per state change. A ×1 count changes by one per cycle, at one chosen
  edge; crossing that edge backward must undo it, so the count always equals the position
  (here: ceil(state changes / 4) from state 00). The checker is written from this, not from
  the program.
- **Not verified here:** what the main core does with the position (speed, limits), the
  index pulse (no pin in the program), ×2 / ×4 decoding.

## 2. Program requirements

| ID | The program shall |
|---|---|
| Q-1 | Start with a comment header: pins, counting rule (×1, which edge), count width and wrap, the snapshot handshake. |
| Q-2 | Count in hardware with no program steps (no edge lost while the program handles a snapshot). |
| Q-3 | Both event units on A, qualified by B; the count equals the position by the definition (§1) for any motion: forward, backward, reversal at any point, vibration on an edge. |
| Q-4 | 16-bit count, two's complement, wrapping (`wrap=1`). |
| Q-5 | Snapshot: mailbox bit 0 set → exactly one FIFO B word (the count); the next one only after the bit was cleared and set again. |

## 3. Testbench role

- **The encoder** (`Encoder`): drives A (`ui4`) and B (`ui5`) through the Gray states,
  any direction and speed; keeps the position and the count by the definition (`x1`),
  and what an A-rise-only decoder would show (`arise`). A and B are set to 00 before the
  program runs.
- **The main core:** snapshot = mailbox bit 0 = 1, pop the word, mailbox bit 0 = 0.
- **Measured** (50 MHz): **edges 2 clocks (40 ns) apart are counted; 1 clock loses
  counts** (+37 read as 35). The TB uses 3 clocks at the fastest. That is up to 6.25 M
  counts/s.

## 4. Checks

| ID | Check | How | Essential |
|---|---|---|---|
| QD-C1 | Stationary: the snapshot equals the count by the definition, exactly. | `check_still` after every move | E-1 |
| QD-C2 | While moving: the snapshot lies between the counts at the request and at the word (±1). | `check_moving` | E-1, E-7 |
| QD-C3 | 16-bit wrap both ways: −5 reads 0xFFFB (the architecture model: +37, −12, −30 → 37, 25, −5); 65536 + 5 counts forward read 5. | directed tests | E-5 |
| QD-C4 | Edge spacing at the limit (3 clocks in the TB) counts exactly; 1 clock must fail (measured). | directed + random | E-5 |
| QD-C5 | Reversals at each of the 4 states, and vibration on an A edge (A toggling, B still), leave the count equal to the position. | `test_quad_directed`, `test_quad_vibration` | E-6 |
| QD-C6 | One FIFO B word per snapshot request, none in between. | `snapshot` | E-2 |
| QD-C7 | The program drives no pad; no `FB_OVR`. | `pads_sva` PAD-2; STATUS in `tb.finish` | E-8 |

Seen to fail once (E-10): edges 1 clock apart (QD-C4) and F-1 (QD-C1, QD-C5).

## 5. Tests

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_quad` | random | program × `sc0`/`sc1` | 15–30 moves of 1–400 state changes, either direction, edge spacing 3 clocks – 40 µs; a snapshot after each, 30 % also while moving | QD-C1, QD-C2, QD-C6, QD-C7 |
| `test_quad_directed` | directed | program × `sc0`/`sc1` | +37, −12, −30 counts; a reversal after 8, 9, 10, 11 state changes; back to 0 and below; all at the edge-rate limit | QD-C1, QD-C3 to QD-C5 |
| `test_quad_wrap` | directed | program × `sc0`/`sc1` | 65536 + 5 counts forward at the limit | QD-C3 |
| `test_quad_vibration` | directed | program × `sc0`/`sc1` | 20 times one state forward and back across an A edge | QD-C5 |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `quadrature` | `move` | forward, backward, reversal |
| | `speed` | max, fast, slow |
| | `snap` | still, moving |
| | `value` | zero, positive, negative |
| | `core` | sc0, sc1 |

## 7. Not covered yet

| Item | Why |
|---|---|
| A and B changing in the same clock (an illegal encoder state jump) | not a valid encoder signal; nothing defined |
| FIFO B overflow (snapshots not popped) | same CAP path as NEC IR (NR-C6) |
| Index pulse, ×2 / ×4 | not in the program |
