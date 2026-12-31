# NEC IR receive testplan

What the NEC IR receive program must provide, what the testbench checks, and which tests
and coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** `software/proto_asm/examples/nec_ir_rx.s` (architecture 1.0 §7.11, 8 states)
  on `sc0` and `sc1`: it measures every mark and space of the IR receiver output in
  microseconds and ends a frame after 12 ms without an edge; checked at the main-core
  window (FIFO B). Clock 50 MHz.
- **References:** the NEC IR format as seen at an IR receiver module output (active low:
  low = mark): leader 9 ms mark + 4.5 ms space, 32 bits LSB first (address, ~address,
  command, ~command; extended: 16-bit address), each a 562.5 µs mark then a 562.5 µs (0)
  or 1687.5 µs (1) space, a final 562.5 µs mark; repeat code 9 ms + 2.25 ms + 562.5 µs.
  The checkers are written from the format, not from the program.
- **Not verified here:** the main core's classification (done by the TB as a reference
  only), the carrier (38 kHz is removed by the receiver module), other IR formats.

## 2. Program requirements

| ID | The program shall |
|---|---|
| N-1 | Start with a comment header: input pin and its polarity, width unit (1 µs), frame-end timeout, FIFO B words (widths, MARK) and what the main core does. |
| N-2 | Take the tick and the timeout from configuration (T1 = 1 µs, T2 = 12 ms). |
| N-3 | Push into FIFO B, in order, every mark width and every space width followed by a mark, in µs (16 bits, saturating), then one MARK (tagged, state `END`) per frame. |
| N-4 | Measure any width from the limit of §3 up to 65535 µs within ±1 µs, with any timing between frames longer than the timeout. |
| N-5 | Never hang and never end a frame early because of a pulse shorter than the limit (it may be dropped). |

## 3. Testbench role

- **The IR receiver** (`Driver`): drives the input (idle high, mark low) with NEC frames,
  repeat codes or pulse trains of any widths, with optional edge jitter.
- **The main core:** pops FIFO B; classifies the widths into a frame (`classify`, ±25 %
  windows) as a reference for the end-to-end check.
- **Measured** (50 MHz): widths within ±1 µs (tick quantization; the first mark of a train
  up to 1.1 µs short: the tick restarts about 4 clocks after its edge; 100 µs reads 99 or 100,
  562.5 µs reads 563, 1687.5 µs 1687); the frame-end MARK 12.000 ms (−0.3 µs, prescaler
  tick) after the last edge; **shortest mark measured 3 clocks (60 ns), shortest space
  2 clocks (40 ns)**; a 2-clock mark is dropped cleanly; 1-clock pulses break the frame
  (F-1). An NEC frame + timeout is about 80 ms of simulated time (about 100 s to run).

## 4. Checks

| ID | Check | How | Essential |
|---|---|---|---|
| NR-C1 | Every mark and space width (N-3) in FIFO B, in order, within 1.1 µs (1 tick + 5 clocks of edge latency) of the width driven; no word lost or extra. | FIFO B vs driven pulses | E-1, E-3 |
| NR-C2 | Exactly one MARK (state `END`) per pulse train, 12 ms (−1 / +50 µs) after the last edge. | FIFO B pop times | E-2, E-4 |
| NR-C3 | End to end: an NEC frame (address 0x04, command 0x45) with ±60 µs edge jitter decodes to that address and command; a repeat code decodes as a repeat. | `classify` on the widths | E-1, E-6 |
| NR-C4 | A 70 ms mark reads 65535 µs (saturation) and reception goes on. | directed test | E-5 |
| NR-C5 | A mark of 3 clocks and a space of 2 clocks inside a train are measured (±1 µs). | directed test | E-5 |
| NR-C6 | FIFO B overflow (the CAP path): with nobody popping, the first 2 words stay, `FB_OVR` is set, `CTRL.CLR_ERR` clears it and reception goes on. | directed test | E-8 |
| NR-C7 | Pulses shorter than the limit (noise) may be dropped, but one MARK still ends the train 12 ms after the last edge and the total time measured equals the time driven. | `test_nec_short_pulse` | E-6 |
| NR-C8 | The program drives no pad. | `pads_sva` PAD-2 | E-8 |

Seen to fail once (E-10): the short-pulse cases (F-1), and a width tolerance too tight
for the prescaler (NR-C2, before the −1 µs).

## 5. Tests

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_nec` | random | program × `sc0`/`sc1` | 3 pulse trains of 5–40 marks, widths 2 µs – 3 ms (short, mid, long) | NR-C1, NR-C2, NR-C8 |
| `test_nec_directed` | directed | program × `sc0`/`sc1` | FIFO B overflow; NEC frame 0x04 / 0x45 with ±60 µs jitter; repeat code; 70 ms mark; marks and spaces at the limit | NR-C1 to NR-C6, NR-C8 |
| `test_nec_short_pulse` | directed | program × `sc0`/`sc1` × case | inside a 100 µs train: a 1- and a 2-clock mark, a 1-clock space, a 3-clock space followed by a 2-clock mark | NR-C7 (`mark_1`, `space_1` fail: F-1) |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `nec_ir` | `kind` | train, frame, repeat, saturate, min_width, overflow |
| | `width` | short (< 10 µs), mid, long (> 1 ms) |
| | `jitter` | none, some |
| | `core` | sc0, sc1 |

## 7. Not covered yet

| Item | Why |
|---|---|
| Frames closer together than the 12 ms timeout | the widths merge into one train (no MARK between); the main core must find the leaders; the NEC frame period (108 ms) leaves 40 ms |
| Extended NEC (16-bit address), other address / command values | same widths; `frame(extended=True)` exists; random trains cover the widths |
| Input stuck low | the program waits in `WR` without a timeout (the mark saturates); open point |
