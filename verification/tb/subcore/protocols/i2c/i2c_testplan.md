# I2C testplan

What the I2C programs must provide, what the testbench checks, and which tests and
coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** the I2C controller programs of `software/proto_asm/examples/` on the
  sub-core RTL, checked at the pads and at the main-core window (FIFO A / FIFO B). Clock 50 MHz.
  - `i2c_controller.s` (architecture 1.0 §7.5, 15 states), on `sc0` and `sc1`;
  - `i2c_multi_controller.s` (§7.6, 24 states, arbitration) through the chip file
    `i2c_multi_with_uart.s`: on `sc0` with rows borrowed from `sc1` (`.split 24`), UART
    TX on `sc1` in the rows left.
- **References:** NXP UM10204 (I2C-bus specification): open-drain SCL and SDA with
  pull-ups; START / STOP / repeated START; 9 clocks per byte (8 data MSB first + ACK);
  clock stretching and clock synchronisation (§3.1.7); arbitration (§3.1.8); bus busy
  between START and STOP; Standard-mode timing (table 10). The checkers are written from
  UM10204, not from the programs.
- **Metadata** below means the `symbols`, `pins` and `config` keys of the Image
  ([image format](../../../../../software/docs/image_format.md) §7).
- **Not verified here:** what the main core does with the bytes (device registers),
  Fast-mode and above (no program), an I2C *target* program (no example), the host link: §7.

## 2. Program requirements

| ID | The program shall |
|---|---|
| I-1 | Start with a comment header: speed mode and rate (e.g. "Standard-mode, 100 kHz"), assumed clk, pins, FIFO A / FIFO B word formats, what the main core must do (multi-controller: flush and re-queue after a MARK). |
| I-2 | Take all timing from configuration (T1/T2 PER), not from instruction counts. |
| I-3 | Assemble for any sub-core (single controller); the multi-controller needs `.split 24`, so `sc0` (or `sc2`) only. |
| I-4 | Name its pins with `name=`: `SCL`, `SDA`. Until then the testbench takes SDA = the output with `init=SA`, SCL = the other one. |
| IC-1 | SCL and SDA open drain (`mode=od`), idle 1; the program drives only SCL, SDA follows SA, which shifts on the real SCL fall (E1). |
| IC-2 | FIFO A words as architecture §7.5 (12 bits: START + byte tagged, or byte only; ACK bit to send; STOP_n); multi-controller: word type in bits 13:12 (§7.6). FIFO B: one 9-bit word per byte, the byte seen on SDA then the ACK bit seen. |
| IC-3 | Standard-mode timing (UM10204 table 10) with clock stretching of any length at any bit. |
| IC-4 | Multi-controller: arbitration as UM10204 §3.1.8 (a controller that sends 1 and sees 0 stops at once and releases the bus), and no START while the bus is busy (after another controller's START, until its STOP). |

## 3. Testbench role

- **The main core:** pushes the words of each transaction into FIFO A (waiting for
  space), pops FIFO B; for the multi-controller, on a MARK word it flushes FIFO A and
  pushes the transaction again (§7.6).
- **The I2C target** (`Target`): ACKs or NACKs its address and each written byte, sends
  read data, may stretch SCL after any SCL fall; SDA changes `hold_ns` after the fall
  (0–1000 ns), read data valid `tvd_ns` after it (up to tVD;DAT = 3.45 µs). It follows a
  **plan per transaction** set by the test, so every expected bus event, FIFO B word and
  received byte is known before the transfer runs.
- **A second controller** (`Competitor`, multi-controller only): its own SCL timing,
  with wired-AND clock synchronisation; starts together with the DUT (arbitration) or
  first (busy bus).
- **Lines:** the TB devices share each line through a wired-AND (`Line`), as on a real bus.
- **Measured** (this program, 50 MHz): tLOW 5.06 µs, tHIGH 5.0 µs, SCL 99.4 kHz, tHD;STA
  and tSU;STO 5.02 µs, tSU;STA 5.16 µs, tBUF 5.14 µs, data changes 100 ns (5 clocks)
  after the SCL fall. All inside Standard-mode.

## 4. Checks

| ID | Check | How | Essential |
|---|---|---|---|
| IC-C1 | Bus idle (both lines 1) after load and between transactions; START, repeated START and STOP only where the words ask for them; SDA changes while SCL is high only as a START or STOP. | `decode` (any other SDA change while SCL is high shows as an extra S / P); pads after load | E-2 |
| IC-C2 | Bus events equal the plan: START, address + R/W, every byte MSB first with its ACK bit (the target's on writes and on the address, the controller's on reads: ACK, NACK on the last), STOP or repeated START; the target received exactly the written bytes. | `decode` vs plan; `Target.written` | E-1 |
| IC-C3 | FIFO B: one word per byte (address included), byte on SDA << 1 \| ACK bit seen, in order, untagged. | FIFO B pops vs plan | E-1 |
| IC-C4 | Standard-mode timing on the bus, every occurrence: tLOW ≥ 4.7 µs, tHIGH ≥ 4.0, tHD;STA ≥ 4.0, tSU;STA ≥ 4.7, tSU;STO ≥ 4.0, tBUF ≥ 4.7, tSU;DAT ≥ 250 ns, tHD;DAT ≥ 0. | `timing_errors` on the trace | E-3 |
| IC-C5 | Rate: SCL period ≥ 10 µs (≤ 100 kHz); equal to the header's rate when it states one (I-1). | `timing_errors`; header | E-4 |
| IC-C6 | The DUT only pulls the lines low (open drain) and never changes its SCL and SDA drive in the same clock (architecture §7.5 edge-ordering rule). | SVA **I2C-1**, **I2C-2** | E-3 |
| IC-C7 | Clock stretching: 1–200 µs at any bit (data, ACK, read); swept in 1-clock steps over every phase of the controller's timers. | random + directed + stretch-sweep tests | E-6 |
| IC-C8 | Multi: arbitration lost in the address or in a data byte → the DUT stops at once, releases both lines until the other controller's STOP, puts a MARK (state `LOST`) in FIFO B (after the bytes it finished), and the re-queued transfer completes after tBUF. Arbitration won → its transfer is unchanged. Both with the other controller's SCL high longer and shorter than its own. | `test_i2c_multi_arbitration`: bus, FIFO B, uio_oe in the trace | E-6 |
| IC-C9 | Multi: busy bus: a transfer pushed while another controller has the bus does not touch the bus before that controller's STOP; the other transfer is intact; then it runs. | `test_i2c_multi_busy_bus` | E-6 |
| IC-C10 | Multi, chip file: UART TX on `sc1` sends correct frames while the I2C controller runs on `sc0` in rows borrowed from `sc1`. | `uart.Monitor` on the TX pad | E-9 |
| IC-C11 | Limits: the target's read data valid 3.45 µs after the SCL fall (tVD;DAT max) and SDA hold 0 work; data valid after the low phase (5.4 µs) must fail (negative run). | directed test; negative run | E-5 |
| IC-C12 | No other pad moves; no `FA_OVR` / `FB_OVR`. | `pads_sva` PAD-2; STATUS in `tb.finish` | E-8 |

Every check was seen to fail once (E-10): late target data (IC-C11), a tHIGH limit just
above the measured value (IC-C4), and the findings F-1 to F-3 (IC-C7 to IC-C9).

## 5. Tests

All tests go through the same `I2c` bench in `test_i2c.py`.

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_i2c_controller` | random | program × `sc0`/`sc1` × stretch `none` / `some` | 6–14 transactions: writes of 0–8 bytes, reads of 1–6, write + repeated-START read; 10 % address NACK, 20 % data NACK; target hold 0–1000 ns, data valid 0.3–3.45 µs; stretching 1–60 µs on some bits | IC-C1 to IC-C7, IC-C12 |
| `test_i2c_controller_directed` | directed | program × `sc0`/`sc1` | corners written; reads with data at tVD;DAT max and hold 0; write + repeated-START read; address NACK on a write and on a read; data NACK on the 2nd byte; address only; stretching on 10 bits in a row and one of 200 µs | IC-C1 to IC-C7, IC-C11, IC-C12 |
| `test_i2c_controller_stretch_sweep` | directed | program × `sc0`/`sc1` | every SCL low held 5.1–10.3 µs, in 1-clock steps; 30 bytes written, 12 read | IC-C7 (fails: F-3) |
| `test_i2c_multi` | random | chip file | the random traffic above, stretching 1–30 µs; 3 UART frames on `sc1` | IC-C1 to IC-C7, IC-C10, IC-C12 |
| `test_i2c_multi_stretch_sweep` | directed | chip file | as the single-controller sweep | IC-C7 (fails: F-3) |
| `test_i2c_multi_arbitration` | directed | case `lose_address` (bit 0), `lose_data` (bit 1 of the data byte), `win` × the other controller's clock `slower` / `faster` | a second controller starts with the DUT | IC-C8 (`faster` + `lose_*` fail: F-1) |
| `test_i2c_multi_busy_bus` | directed | chip file | a second controller sends 3 bytes; the DUT's transfer is pushed during its address | IC-C9 (fails: F-2) |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `i2c_controller`, `i2c_multi` (all multi-controller tests) | `kind` | write, read, write_read |
| | `bytes` | 0, 1, 2-4, 5+ |
| | `addr_ack` | ack, nack |
| | `data_nack` | none, nack |
| | `stretch` | none, some |
| | `data` | zero, ones, other |
| `i2c_controller` | `core` | sc0, sc1 |
| `i2c_multi_arb` | `case` | lose_address, lose_data, win |
| | `clock` | slower, faster |

## 7. Not covered yet

| Item | Why |
|---|---|
| Fast-mode / Fast-mode Plus (architecture: T1 = 69, T2 = 47 gives 382–394 kHz) | no program; config only |
| An I2C target program, 10-bit addresses, general call | no example program |
| SDA held low by a target (bus recovery with 9 clocks), bus timeout | the programs have no recovery; open point |
| Spike suppression (50 ns) | Fast-mode requirement only |
| FIFO A running empty in the middle of a transaction | the controller holds SCL low until the next word (legal stretching by the controller); not tested yet |
| FIFO A / FIFO B overflow | same window flags and SB.PUSH path as UART (UT-C8, UR-C11) |
| Multi-controller on `sc1` | not possible (`.split 24` borrows from the partner) |
