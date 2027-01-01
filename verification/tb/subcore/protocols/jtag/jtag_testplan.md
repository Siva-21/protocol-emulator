# JTAG testplan

What the JTAG program must provide, what the testbench checks, and which tests and
coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** `software/proto_asm/examples/jtag.s` (architecture 1.0 §7.7, 5 states), a
  JTAG host, on `sc0` and `sc1`, checked at the pads and at the main-core window. Clock 50 MHz.
- **References:** IEEE 1149.1: TCK idles low; the TAP samples TMS and TDI on the TCK rise
  and changes TDO on the TCK fall; the host samples TDO on the rise; the 16-state TAP
  controller; IR / DR shifted LSB first. The checkers are written from IEEE 1149.1, not
  from the program.
- **Not verified here:** what the main core does with the TAP (which instructions, a
  debug protocol on top), TRST (no pin in the program), other devices in a JTAG chain.

## 2. Program requirements

| ID | The program shall |
|---|---|
| J-1 | Start with a comment header: TCK rate, pins, FIFO A / FIFO B word formats and the rules for the main core (ordering, timing). |
| J-2 | Take TCK timing from configuration (T1 PER, CMP); 2-lane SA, LSB first. |
| J-3 | Two outputs follow SA: TMS (lane 0) and TDI (lane 1); TCK = T1 wave (`aux=CLK1`), idle 0; TDO sampled by SB. Pin names (`name=TCK` …) recommended. |
| J-4 | FIFO A: a TCK count n, then ceil(n / 8) words of 8 (TMS, TDI) pairs, pair k in bits 2k (TMS) and 2k+1 (TDI). FIFO B: 8-bit TDO words, first bit in bit 0, the last word of a sequence partial and right-aligned. |
| J-5 | Exactly n TCK pulses per sequence, carrying exactly the pairs queued, whatever the main core's write timing and however sequences are queued. |

## 3. Testbench role

- **The main core:** queues sequences (count, then pair words) and pops FIFO B. It writes
  the count and the first pair word in back-to-back bus cycles (see F-2), then the other
  words as FIFO A has room; after a sequence of 8 × k TCKs it waits for that sequence to
  finish before queueing the next (see F-1), except in the tests of those findings.
- **The TAP** (`Tap`): an IEEE 1149.1 TAP controller with a 4-bit IR (IDCODE 0b1110 at
  reset, DATA 0b1000, BYPASS 0b1111), IDCODE 0x4BA00477 (the architecture model's value),
  a 32-bit data register and the 1-bit bypass register. TDO changes `delay` after the TCK
  fall (0 to 2 clocks, or random per bit), and is 1 (released, pulled up) outside Shift.
- **Measured** (50 MHz): TCK 5 MHz, high 5 / low 5 clocks; TMS / TDI change 1 clock after
  the TCK fall (setup 4, hold 6 clocks around the rise). **TDO must be valid within
  2 clocks (40 ns) of the TCK fall**; 2.5 clocks reads wrong data (sweep 0–4 clocks).

## 4. Checks

| ID | Check | How | Essential |
|---|---|---|---|
| JT-C1 | TCK low after load and between sequences. | pads after load; SVA **JTAG-2/3** | E-2 |
| JT-C2 | Every TCK high phase `T1_PER − T1_CMP` clocks; every low phase inside a sequence `T1_CMP + 1` clocks, between sequences at least that. | SVA **JTAG-2**, **JTAG-3**; edge times | E-3, E-4 |
| JT-C3 | TMS and TDI change only while TCK is low; setup ≥ low phase − 1, hold ≥ high phase around every rise. | SVA **JTAG-1**; edge times | E-3 |
| JT-C4 | (TMS, TDI) at every TCK rise equal the queued pairs, in order; the number of TCKs equals the sum of the counts. | trace vs queued pairs | E-1, E-2 |
| JT-C5 | FIFO B words equal the TDO bits at the TCK rises, packed per sequence (J-4). | FIFO B vs TAP model | E-1 |
| JT-C6 | Sequences queued back to back (FIFO A kept full), including lengths of 8 × k. | `test_jtag_back_to_back` | E-7 |
| JT-C7 | The main core may write the first pair word some clocks after the count (an interrupt between two stores). | `test_jtag_slow_main_core` (1–20 clocks) | E-6 |
| JT-C8 | TAP level: IDCODE read through the DUT is 0x4BA00477; every value written to the data register is read back; BYPASS returns TDI one TCK late. | bits from FIFO B in Shift-DR | E-1 |
| JT-C9 | TDO valid 0 to 2 clocks after the TCK fall (fixed, or random per bit) is read correctly; 2.5 clocks must fail (measured sweep). | directed + random tests; sweep | E-5 |
| JT-C10 | No other pad moves; no `FA_OVR` / `FB_OVR`. | `pads_sva` PAD-2; STATUS in `tb.finish` | E-8 |

Every check was seen to fail once (E-10): JTAG-2 with a wrong TCK high time, the TDO
delay past the limit (JT-C9), and F-1 / F-2 (JT-C4, JT-C5).

## 5. Tests

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_jtag` | random | program × `sc0`/`sc1` × feed `idle` (one sequence at a time) / `back_to_back` | 10–30 sequences of random TMS / TDI, 1–40 TCKs (1–7, 8 × k, 9–40); TDO delay 0, 2 or random per bit | JT-C1 to JT-C5, JT-C9, JT-C10 |
| `test_jtag_directed` | directed | program × `sc0`/`sc1` × TDO delay 0 / 2 | TAP reset; IDCODE read; IR = DATA; write 0, all ones, 0x55…, 0xAA…, 0xDEADBEEF, 1, 0x80000000 and read each back; BYPASS; lengths 1, 7, 8, 9, 15, 16, 17, 64 (FIFO A refilled while TCK runs) | JT-C1 to JT-C5, JT-C8 to JT-C10 |
| `test_jtag_back_to_back` | directed | program × `sc0`/`sc1` | sequences of 8, 5, 16, 3, 8, 8, 7 TCKs queued without waiting | JT-C6 (fails: F-1) |
| `test_jtag_slow_main_core` | directed | program × `sc0`/`sc1` | the first pair word 1, 2, 3, 4, 6, 10, 20 clocks after the count | JT-C7 (fails: F-2) |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `jtag` | `length` | 1-7, 8k, 9+ |
| | `feed` | idle, back_to_back |
| | `tdo_delay` | 0, inside (or random per bit), max |
| | `tap` | ir, dr, idcode, bypass |
| | `data` | zero, ones, other (TDI of the first 8 TCKs) |
| | `core` | sc0, sc1 |

## 7. Not covered yet

| Item | Why |
|---|---|
| FIFO A running empty in the middle of a sequence | SA holds the last pair (`udf=hold`) while TCK goes on: the TAP gets wrong TMS / TDI and no flag is set. The main core must keep FIFO A ahead (one word per 8 TCKs = 80 clocks); open point |
| FIFO B overflow | same SB stream push as SPI (ST-C9) |
| TMS / TDI level between sequences | not defined by IEEE 1149.1 (sampled only at TCK rises); TMS shows 0 after load although `idle=1` is declared (it follows SA); open point |
| JTAG chains, TRST, other TCK rates | not in the program |
