# UART testplan

What the UART programs must provide, what the testbench checks, and which tests and
coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** the UART TX and UART RX programs of `software/proto_asm/examples/`
  running on the sub-core RTL (`sc0` or `sc1`, with the pin layer and the prescaler),
  checked at the pads and at the main-core window (FIFO A / FIFO B).
- **References:** architecture 1.0 §7.1 (TX, 2 states) and §7.2 (RX 8N1, 8 states); the
  UART frame definition (idle 1; start bit 0; data LSB first; optional parity; stop
  bits 1). The checkers are written from the frame definition, not from the programs.
- **Metadata** below means the `symbols`, `pins` and `config` keys of the Image
  ([image format](../../../../../software/docs/image_format.md) §7).
- **Not verified here:** the main core's part of a UART (building frames, parity
  check of a received word, CRC): chip-top scope.

## 2. Program requirements

What a UART program must provide so the testbench can load and check it.

**Every program**

| ID | The program shall |
|---|---|
| U-1 | Start with a comment header: protocol and direction, frame formats supported, assumed clk (50 MHz unless stated), baud and bit period in clocks, pin(s), FIFO A / FIFO B word formats, and anything the main core must do. |
| U-2 | Take all timing from configuration (T1/T2 PER, FRAC, RLD), not from instruction counts, so the testbench reads the bit period from the metadata. |
| U-3 | Assemble for any sub-core (no hard-coded sub-core number). |
| U-4 | Name its pins with `name=`: `TX` for the transmit output, `RX` for the receive input. |

**UART TX**

| ID | Requirement |
|---|---|
| UT-1 | One output (`TX`), push-pull, on a `uo` or `uio` pad, idle value 1, following SA (`init=SA`). |
| UT-2 | FIFO A word = one complete frame, sent LSB first: bit 0 = start (0), then data bits, optional parity, stop bit(s) (1). Frame length = `SA_CFG.N` (1–16 bits); untagged words only. |
| UT-3 | Bit period = `T1_PER + 1` clocks (plus `T1_FRAC/256` on average). |
| UT-4 | Frames back to back while FIFO A has words; the line stays at 1 while FIFO A is empty (`SA_CFG.UDF = 1`), with no glitch. |

**UART RX**

| ID | Requirement |
|---|---|
| UR-1 | One input (`RX`), on a `ui` or `uio` pad; event unit on its falling edge, SB sampling the same pin. |
| UR-2 | Start bit checked at its middle (half a bit after the falling edge); a line back at 1 there is a glitch and produces no word. |
| UR-3 | Each data bit sampled at its centre; data LSB first. |
| UR-4 | FIFO B: one untagged word per frame, data right-aligned (bits N−1:0, N = `SB_CFG.N`). |
| UR-5 | Stop bit 0 (framing error): the data word, then one tagged word (MARK) whose bits 4:0 are the state number of the label `FERR` (from the symbols). |
| UR-6 | Frame formats supported stated in the header (§7.2: 8N1 only). Parity, if received, arrives as a data bit and is checked by the main core. |

## 3. Testbench role

- **TX:** the testbench is the main core. It builds frames for the format under test
  (data bits, parity even/odd/none, 1 or 2 stop bits), pushes them to FIFO A only when
  LEVELS shows space, and varies the feed rate from "always full" to "slower than the
  line" (FIFO A runs empty between frames).
- **RX:** the testbench is the remote transmitter (frames, errors, glitches, breaks on
  the RX pad, with baud error and jitter) and the main core: it pops FIFO B, reading
  the head tag from LEVELS[8] before each pop, fast enough that FIFO B (depth 2) never
  overflows except in a test that wants it to.

## 4. Checks

**UART TX**

| ID | Check | How |
|---|---|---|
| UT-C1 | TX is 1 from start until the first start bit, and between frames. | SVA **TX-2** (idle and after the stop bit the line is 1, except a start edge); pad read right after load |
| UT-C2 | Every bit lasts exactly the bit period (with FRAC: each bit `PER+1` or `PER+2`, average within one clock over a frame). | SVA **TX-1** (bit counter on the pad, off if `T1_FRAC` ≠ 0); baud meter |
| UT-C3 | No change of TX inside a bit. | SVA **TX-1** |
| UT-C4 | Decoded frames equal the pushed words, in order, none lost or duplicated; start bit 0, stop bit(s) 1, parity as built. | `Monitor` + `Scoreboard`; `Format.parse` on every frame |
| UT-C5 | With FIFO A never empty, the next start bit follows the last stop bit with no gap. | start-to-start time of back-to-back frames = frame length, to the clock |
| UT-C6 | No other pad moves; `FA_OVR` never set. | `pads_sva` PAD-2; STATUS read in `tb.finish` |
| UT-C7 | Baud: the configured bit period is within 1 % of the baud the header states (U-1), and the bit period measured on the pad equals the configured one (every edge within one clock of its bit boundary). | `stated_baud` + metadata; `BaudMeter` fits the bit period over all frames |
| UT-C8 | FIFO A overflow: pushing 6 frames into the 4-word FIFO A without waiting keeps the first 4 (sent back to back, correct), drops the rest and sets `FA_OVR`; `CTRL.CLR_ERR` clears it. | directed test (pushes while the core is halted, so the result is exact); STATUS, LEVELS, `Scoreboard` |

**UART RX**

| ID | Check | How |
|---|---|---|
| UR-C1 | Every frame with a good stop bit gives exactly one untagged word equal to its data. | `Scoreboard` on FIFO B pops `(word, tag)` |
| UR-C2 | Every frame with stop bit 0 gives its data word followed by one tagged word with state `FERR`. | `Scoreboard` |
| UR-C3 | Baud error −2.5 % to +2.5 % (architecture claim) decodes without error; frames back to back and with random idle gaps. | `Scoreboard` |
| UR-C4 | Low pulses on an idle line clearly shorter than half a bit produce no word; clearly longer ones start a frame. The test stays a few clocks away from the boundary (sync + event latency). | `Scoreboard` |
| UR-C5 | Edge jitter on data bits (up to a fraction of a bit, below the sampling margin) does not change the data. | `Scoreboard` |
| UR-C6 | Break (line low for several frame times): data 0x00 + `FERR` word, then normal reception after the line returns to 1. | `Scoreboard` |
| UR-C7 | The RX program drives no pad. `FB_OVR` is never set unless the test wants it. | `pads_sva` PAD-2; STATUS read in `tb.finish` |
| UR-C8 | Baud: the configured bit period is within 1 % of the baud the header states (U-1). The receiver's actual sampling rate is checked through UR-C3. | `stated_baud` + metadata |
| UR-C9 | Baud margin (characterization): the error at which reception breaks, each side, in 0.5 % steps from 3 %; must be beyond UR-C3's ±2.5 %, fail in a defined way (wrong data or FERR, no hang) and recover. Measured: **±5.5 %** decodes, ±6 % fails. | `test_uart_rx_margin` |
| UR-C10 | Noise inside a frame: a glitch (up to 0.1 bit) away from the sample point of a data bit or of the stop bit does not change the word. A glitch on the sample point flips that bit: one sample per bit, no majority vote ([open point](README.md#open-points-for-the-software-owner)). | `Scoreboard` (`noisy` items) |
| UR-C11 | FIFO B overflow: with nobody popping, 4 frames leave the first 2 words in FIFO B, drop the rest and set `FB_OVR`; `CTRL.CLR_ERR` clears it and reception goes on. | directed test; STATUS, LEVELS, `Scoreboard` |

## 5. Tests

Random and directed tests go through the same `Tx` / `Rx` bench in `test_uart.py`, so
every check runs in every test. Random tests find what nobody thought of (more seeds,
more cases); directed tests make sure the corners are there on every seed.

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_uart_tx` | random | program × `sc0`/`sc1` × feed `burst` (FIFO A kept full), `slow` (FIFO A runs empty before every frame), `mixed` | frame format from those that fit `SA_CFG.N` (for N = 10: 8N1, 7E1, 7O1, 7N2 …), 8–60 frames, data with corners, idle before the first frame | UT-C1 to UT-C7 |
| `test_uart_tx_directed` | directed | program × `sc0`/`sc1` × every format of a 10-bit frame (8N1, 7E1, 7O1, 7N2, 6E2, 6O2) | FIFO A overflow first; one frame from idle; 0, all ones, 0101…, 1010…, walking one, back to back; one frame after FIFO A ran empty | UT-C1 to UT-C8 |
| `test_uart_tx_split` | random data | — | chip file `i2c_multi_with_uart.s`: UART TX on `sc1` in states 8–15 while `sc0` runs the 24-state I2C controller in rows borrowed from `sc1`; 10–20 frames back to back | UT-C1 to UT-C7 |
| `test_uart_rx` | random | program × `sc0`/`sc1` × stimulus `clean` (good frames only), `errors` (mixed in: stop bit 0, glitches, long low pulses, breaks, glitches inside frames) | baud error −2.5 %, +2.5 % or in between; jitter 0–0.08 bit; gaps back-to-back / short / long; 15–40 items | UR-C1 to UR-C8, UR-C10 |
| `test_uart_rx_directed` | directed | program × `sc0`/`sc1` | FIFO B overflow first; data corners and walking one at the exact baud; 0, all ones, 0x01, 0x80 at −2.5 % and +2.5 %; framing error with 0 and all ones; glitch 0.3 bit; long pulse 0.8 bit; break of 2 frames; a good frame after each error; glitches early in d0, late in d7, early in the stop bit | UR-C1 to UR-C8, UR-C10, UR-C11 |
| `test_uart_rx_margin` | characterization | program × `sc0`/`sc1` | 0x00, all ones, 0x55 at +3 % … +7 % and −3 % … −7 % until one fails; then frames at the exact baud | UR-C9 |

## 6. Coverage

Merged over seeds by `scripts/run_seeds.py` and listed in every run report.

| Group | Point | Bins |
|---|---|---|
| `uart_tx` | `format` | every format that fits `SA_CFG.N` |
| | `feed` | burst, slow, mixed |
| | `core` | sc0, sc1 |
| | `data` | zero, ones, other |
| `uart_rx` | `kind` | frame, ferr, glitch, long, break, noisy |
| | `baud_err` | −2.5 %, inside, +2.5 % |
| | `jitter` | none, some |
| | `gap` | back_to_back, short, long |
| | `data` | zero, ones, other |
| | `core` | sc0, sc1 |

## 7. Not covered yet

| Item | Why |
|---|---|
| TX with `T1_FRAC` ≠ 0 | no program uses it; the baud meter handles it, the TX-1 SVA is off then |
| RX formats other than 8N1 | open point with the software owner ([README](README.md#open-points-for-the-software-owner)) |
| Other bauds | no program; each would run through every test once added to the program list |
| RX in a split or chip file | no example (split loading is tested with UART TX) |
| HALT / soft reset in the middle of a frame | control path, not protocol; low value |
| Start-glitch boundary to the clock (UR-C4) | the tests stay a few clocks away from half a bit on purpose |
