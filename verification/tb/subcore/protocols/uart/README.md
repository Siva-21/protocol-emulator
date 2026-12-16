# UART: program contract and checks

What the UART TX and UART RX programs in `software/` must provide so the testbench
can load and check them, and what the testbench checks. Reference programs:
architecture 1.0 §7.1 (TX, 2 states) and §7.2 (RX 8N1, 8 states). The checkers are
written from the UART frame definition (idle high; start bit 0; data LSB first;
optional parity; stop bits 1), not from the programs.

**Status (2026-12-16):** contract written; example programs
`software/proto_asm/examples/uart_tx.s` and `uart_rx.s` (the §7 programs, without the
U-1 header yet); monitor, driver and tests not yet.

Programs are assembled with `proto-asm --core scN`
([design](../../../../../software/docs/assembler_design.md)); "metadata" below means
the `symbols`, `pins` and `config` keys of the Image metadata
([image format](../../../../../software/docs/image_format.md) §7).

## 1. Every program

| ID | The program shall |
|---|---|
| U-1 | Start with a comment header: protocol and direction, frame formats supported, assumed clk (50 MHz unless stated), baud and bit period in clocks, pin(s), FIFO A / FIFO B word formats, and anything the main core must do. |
| U-2 | Take all timing from configuration (T1/T2 PER, FRAC, RLD), not from instruction counts, so the testbench reads the bit period from the metadata. |
| U-3 | Assemble for any sub-core (no hard-coded sub-core number). |
| U-4 | Name its pins with `name=` where the assembler supports it: `TX` for the transmit output, `RX` for the receive input. |

## 2. UART TX

**Program provides**

| ID | Requirement |
|---|---|
| UT-1 | One output (`TX`), push-pull, on a `uo` or `uio` pad, idle value 1, following SA (`init=SA`). |
| UT-2 | FIFO A word = one complete frame, sent LSB first: bit 0 = start (0), then data bits, optional parity, stop bit(s) (1). Frame length = `SA_CFG.N` (1–16 bits); untagged words only. |
| UT-3 | Bit period = `T1_PER + 1` clocks (plus `T1_FRAC/256` on average). |
| UT-4 | Frames back to back while FIFO A has words; the line stays at 1 while FIFO A is empty (`SA_CFG.UDF = 1`), with no glitch. |

**The testbench (as main core)** builds frames for the format under test (data bits,
parity even/odd/none, 1 or 2 stop bits), pushes them to FIFO A only when LEVELS shows
space, and varies the feed rate from "always full" to "slower than the line" (FIFO A
runs empty between frames).

**Checks**

| ID | Check | Where |
|---|---|---|
| UT-C1 | TX is 1 from start until the first start bit, and between frames. | SVA + monitor |
| UT-C2 | Every bit lasts exactly the bit period (with FRAC: each bit `PER+1` or `PER+2`, average within one clock over a frame). | SVA (bit counter on the pad) |
| UT-C3 | No change of TX inside a bit. | SVA |
| UT-C4 | Decoded frames equal the pushed words, in order, none lost or duplicated; start bit 0, stop bit(s) 1, parity as built. | monitor + scoreboard |
| UT-C5 | With FIFO A never empty, the next start bit follows the last stop bit with no gap. | monitor |
| UT-C6 | No other pad moves; `FA_OVR` never set (STATUS). | SVA + window read at end |

**Randomized per seed:** data, frame format, number of frames (long bursts),
feed-rate pattern, idle time before the first frame, baud (T1_PER, FRAC) if the
program allows it to be overridden.

## 3. UART RX

**Program provides**

| ID | Requirement |
|---|---|
| UR-1 | One input (`RX`), on a `ui` or `uio` pad; event unit on its falling edge, SB sampling the same pin. |
| UR-2 | Start bit checked at its middle (half a bit after the falling edge); a line back at 1 there is a glitch and produces no word. |
| UR-3 | Each data bit sampled at its centre; data LSB first. |
| UR-4 | FIFO B: one untagged word per frame, data right-aligned (bits N−1:0, N = `SB_CFG.N`). |
| UR-5 | Stop bit 0 (framing error): the data word, then one tagged word (MARK) whose bits 4:0 are the state number of the label `FERR` (from the symbols). |
| UR-6 | Frame formats supported stated in the header (§7.2: 8N1 only). Parity, if received, arrives as a data bit and is checked by the main core. |

**The testbench (as remote transmitter)** drives RX with frames, and as main core pops
FIFO B (offset 0x06), reading the head tag from LEVELS[8] before each pop, fast enough
that FIFO B (depth 2) never overflows except in a test that wants it to.

**Checks**

| ID | Check | Where |
|---|---|---|
| UR-C1 | Every frame with a good stop bit gives exactly one untagged word equal to its data. | scoreboard |
| UR-C2 | Every frame with stop bit 0 gives its data word followed by one tagged word with state `FERR`. | scoreboard |
| UR-C3 | Baud error −2.5 % to +2.5 % (architecture claim) decodes without error; frames back to back and with random idle gaps. | scoreboard |
| UR-C4 | Low pulses on an idle line clearly shorter than half a bit produce no word; clearly longer ones start a frame. The test stays a few clocks away from the boundary (sync + event latency). | scoreboard |
| UR-C5 | Edge jitter on data bits (up to a fraction of a bit, below the sampling margin) does not change the data. | scoreboard |
| UR-C6 | Break (line low for several frame times): data 0x00 + `FERR` word, then normal reception after the line returns to 1. | scoreboard |
| UR-C7 | The RX program drives no pad. `FB_OVR` is never set unless the test wants it. | SVA + window read at end |

**Randomized per seed:** data, number of frames, baud error, idle gaps, glitch
lengths and positions, jitter, framing errors and breaks.

## 4. Open points for the software owner

- RX formats beyond 8N1 (other data widths, parity, 2 stop bits): one program with
  configuration changes, or separate programs?
- Can a test override the baud (T1_PER, FRAC) in the image, or is each baud a separate program?
- Sub-core and pins to use in the first push (the §7 examples use `uo2` for TX and `ui3` for RX).
