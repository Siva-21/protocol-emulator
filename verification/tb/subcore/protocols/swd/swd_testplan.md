# SWD testplan

What the SWD program must provide, what the testbench checks, and which tests and
coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** `software/proto_asm/examples/swd_host.s` (architecture 1.0 §7.9, 16 states),
  an Arm Serial Wire Debug host, on `sc0` and `sc1`, checked at the pads and at the
  main-core window. Clock 50 MHz.
- **References:** the Arm Debug Interface (ADIv5) SWD wire protocol: SWCLK idles low;
  the host changes SWDIO after the SWCLK fall; both sides sample on the rise; the target
  changes SWDIO after the rise. A packet: request (Start, APnDP, RnW, A[2:3], parity,
  Stop, Park), turnaround, 3-bit ACK (OK 001, WAIT 010, FAULT 100, LSB first), then 32
  data bits + parity (read: target, then a turnaround; write: a turnaround, then host).
  Line reset: 50 or more cycles with SWDIO high. Turnarounds: nobody drives. The checkers
  are written from ADIv5, not from the program.
- **Not verified here:** what the main core does with the debug port (AP / memory access,
  posted reads, sticky errors, the JTAG-to-SWD switch sequence): chip-top / software scope.

## 2. Program requirements

| ID | The program shall |
|---|---|
| S-1 | Start with a comment header: SWCLK rate, pins, FIFO A / FIFO B formats, the main core's job after a MARK (soft reset, flush, retry) and its write-timing rules. |
| S-2 | Take SWCLK timing from configuration (T1 PER, CMP). |
| S-3 | SWCLK = T1 wave (`aux=CLK1`), idle 0; SWDIO from a (value, drive) SA lane pair (`lane=0 oe=lane`); SB samples SWDIO. Pin names (`name=SWCLK`, `SWDIO`) recommended. |
| S-4 | FIFO A: a cycle count n (tagged: raw sequence; untagged: packet), then ceil(n / 8) words of 8 (value, drive) pairs. FIFO B: 12-bit SWDIO samples per sequence, first sample in bit 0; word 0 of a packet = request echo, turnaround, ACK; the last word partial. |
| S-5 | ACK OK: the data phase follows without a gap; WAIT, FAULT or no answer (111): SWCLK stops after the ACK, the host drives nothing more, a MARK (state `ERR`) goes to FIFO B and the core halts. |
| S-6 | Exactly n SWCLK cycles per sequence carrying the queued pairs, whatever the main core's write timing and however sequences are queued. |

## 3. Testbench role

- **The main core:** queues sequences; writes the count and the first pair word in
  back-to-back bus cycles (see F-2) and the rest as FIFO A has room, stopping when the
  core halts; after a sequence of 8 × k cycles waits for it to finish before queueing the
  next (see F-1), except in the tests of those findings. After a MARK it does CTRL
  SOFT_RESET, FLUSH_A + FLUSH_B, RUN, and sends the packet again.
- **The SWD target** (`Target`, an SWD-DP): detects the line reset; parses the request
  (parity checked, no answer to a bad one); answers the ACK of a plan (OK by default);
  reads: DPIDR 0x2BA01477 (the architecture model's value), CTRL/STAT, RDBUFF, AP
  registers; writes: CTRL/STAT, SELECT, AP registers (write data parity checked). It drives
  SWDIO `delay` after the SWCLK rise (0–7 clocks, or random per bit) and releases it for
  the turnarounds.
- **Measured** (50 MHz): SWCLK 5 MHz, high 5 / low 5 clocks; after WAIT / FAULT / no
  answer SWCLK stops low after exactly the 12 request + turnaround + ACK cycles. **The
  target's SWDIO must be valid within 7 clocks (140 ns) of the SWCLK rise** (= 2 clocks
  after the fall); 7.5 clocks reads the ACK wrong (sweep 0–9 clocks).

## 4. Checks

| ID | Check | How | Essential |
|---|---|---|---|
| SW-C1 | SWCLK low after load, between sequences and after an ERR halt. | pads | E-2 |
| SW-C2 | Every SWCLK high phase `T1_PER − T1_CMP` clocks. | SVA **SWD-3** | E-3, E-4 |
| SW-C3 | The host changes its SWDIO drive (value or enable) only while SWCLK is low. | SVA **SWD-2** | E-3 |
| SW-C4 | Never the host and the target driving SWDIO in the same clock (turnarounds included); no value contention. | SVA **SWD-1**, PAD-1 | E-3, E-6 |
| SW-C5 | At every SWCLK rise where the host drives, SWDIO equals the queued value; the number of cycles equals the sum of the counts (12 for a packet ended by a not-OK ACK). | trace vs queued pairs | E-1, E-2 |
| SW-C6 | FIFO B = the SWDIO samples on the wire, 12 per word (S-4), plus one MARK (state `ERR`) after a not-OK ACK. | FIFO B vs trace | E-1 |
| SW-C7 | WAIT, FAULT, no answer: the core halts with SWCLK low and a MARK; after soft reset + flush + run it runs again with FIFO A empty; the retry completes. | `send`, `recover` | E-6 |
| SW-C8 | Debug-port level: DPIDR read through the DUT is 0x2BA01477 with correct parity; CTRL/STAT written with 0, all ones, 0x55…, 0xAA…, 0xDEADBEEF and an AP register written, each read back with correct parity; the target saw the WAIT and stored the retried write. | FIFO B decode; target log | E-1 |
| SW-C9 | Target delay 0 to 7 clocks after the SWCLK rise (fixed or random per bit) works; 7.5 must fail (sweep). | directed + random tests | E-5 |
| SW-C10 | Sequences queued back to back, including packets of 48 cycles (6 × 8). | `test_swd_back_to_back` | E-7 |
| SW-C11 | The first pair word written some clocks after the count. | `test_swd_slow_main_core` (1–20 clocks) | E-6 |
| SW-C12 | No other pad moves; no `FA_OVR` / `FB_OVR`. | `pads_sva` PAD-2; STATUS in `tb.finish` | E-8 |

Every check was seen to fail once (E-10): SWD-1 / PAD-1 with a second driver on SWDIO,
the target delay past the limit (SW-C9), and F-1 / F-2 (SW-C10, SW-C11).

## 5. Tests

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_swd` | random | program × `sc0`/`sc1` | line reset of 50–60 cycles; 10–25 packets: DP / AP reads and writes, random data, 1–3 idle cycles; 30 % answered WAIT, FAULT or no target, then retried; target delay random per bit | SW-C1 to SW-C7, SW-C9, SW-C12 |
| `test_swd_directed` | directed | program × `sc0`/`sc1` × target delay 0 / 7 | line reset; DPIDR read; CTRL/STAT corners written and read back; AP write and read; WAIT, FAULT, no target, each with its retry | SW-C1 to SW-C9, SW-C12 |
| `test_swd_back_to_back` | directed | program × `sc0`/`sc1` | line reset, then 4 writes of 48 cycles queued without waiting | SW-C10 (fails: F-1) |
| `test_swd_slow_main_core` | directed | program × `sc0`/`sc1` | DPIDR reads with the first pair word 1, 2, 3, 4, 6, 10, 20 clocks after the count | SW-C11 (fails: F-2) |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `swd` | `op` | dp_read, dp_write, ap_read, ap_write, line_reset |
| | `ack` | ok, wait, fault, none |
| | `delay` | 0, inside (or random per bit), max |
| | `data` | zero, ones, other (write data) |
| | `core` | sc0, sc1 |

## 7. Not covered yet

| Item | Why |
|---|---|
| FIFO A running empty in the middle of a packet | SA holds the last pair (`udf=hold`): the host goes on clocking with a stale SWDIO; open point (as JTAG) |
| A bad request / write parity sent by the host, a protocol error answer | the host only sends what the main core queued (parity is the main core's job); the target ignores bad requests |
| JTAG-to-SWD switch sequence, dormant state | raw sequences, data only; the target model starts in SWD |
| FIFO B overflow | same SB stream push as SPI (ST-C9) |
