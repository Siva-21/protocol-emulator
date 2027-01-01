# SPI testplan

What the SPI programs must provide, what the testbench checks, and which tests and
coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** the SPI controller and SPI target programs of `software/proto_asm/examples/`
  running on the sub-core RTL (`sc0` or `sc1`, with the pin layer and the prescaler),
  checked at the pads and at the main-core window (FIFO A / FIFO B). Clock 50 MHz.
- **References:** architecture 1.0 §7.3 (controller, mode 0, 5 states) and §7.4 (target,
  mode 0, 3 states); the SPI bus definition: CS_n low selects the target; mode 0 (CPOL 0,
  CPHA 0): SCK idles low, both sides sample on the SCK rise and change their data line
  after the SCK fall; MSB first. The checkers are written from the bus definition, not
  from the programs.
- **Metadata** below means the `symbols`, `pins` and `config` keys of the Image
  ([image format](../../../../../software/docs/image_format.md) §7).
- **Not verified here:** what the main core does with the bytes (commands, addresses of
  an SPI device), modes 1–3 and clk/4 (no example program), the host link (an SPI target
  in the pin layer, not a sub-core program): §7.

## 2. Program requirements

What an SPI program must provide so the testbench can load and check it.

**Every program**

| ID | The program shall |
|---|---|
| S-1 | Start with a comment header: role, SPI mode, assumed clk (50 MHz unless stated), SCK rate (controller) or the timing it needs from the controller (target: minimum SCK phase, CS_n lead, CS_n high time), pins, FIFO A / FIFO B word formats, and anything the main core must do. |
| S-2 | Take all timing from configuration (T1/T2 PER, CMP), not from instruction counts. |
| S-3 | Assemble for any sub-core (no hard-coded sub-core number). |
| S-4 | Name its pins with `name=`: `CS_n`, `SCK`, `MOSI`, `MISO`. Until then the testbench finds them from the configuration (§3). |
| S-5 | Mode 0, 8 bits per word, MSB first (`SA_CFG` / `SB_CFG`: N = 8, MSB). |

**SPI controller** (the sub-core drives CS_n, SCK, MOSI; MISO is an input)

| ID | Requirement |
|---|---|
| SC-1 | SCK = T1 wave (`init=AUX aux=CLK1`), push-pull, idle 0. Period `T1_PER + 1` clocks, high `T1_PER − T1_CMP` clocks, low `T1_CMP + 1` clocks (wave high after C, low at P). |
| SC-2 | MOSI follows SA, which shifts on T1P (SCK fall); the first bit is on MOSI before CS_n falls. |
| SC-3 | CS_n is a plain output, idle 1, low for the whole of a transfer; bytes pushed while one is being sent follow in the same CS_n low window. |
| SC-4 | MISO sampled by SB on T1C (SCK rise); one FIFO B word per byte (right-aligned, untagged). |
| SC-5 | FIFO A word = one byte to send (bits 7:0), untagged. Every byte sent also receives one byte. |
| SC-6 | CS_n stays low at least `T2_PER + 1` clocks after the last SCK fall (hold). |

**SPI target** (an external controller drives CS_n, SCK, MOSI; the sub-core drives MISO)

| ID | Requirement |
|---|---|
| ST-1 | MISO on a `uio` pad, released (`init=Z`) while CS_n is high, driven from SA while CS_n is low. |
| ST-2 | MOSI sampled by SB on the SCK rise; one FIFO B word per complete byte. A byte cut short by CS_n rising gives no word. |
| ST-3 | MISO shifts on the SCK fall. Reply bytes come from FIFO A (stream); FIFO A empty gives 0xFF (`SA_CFG.UDF = 1`). |
| ST-4 | CS_n rising aborts from any state (preemption) and releases MISO. |

## 3. Testbench role

- **Pins:** taken from `name=` if the program has it (S-4). Otherwise:
  - controller: SCK = the output with `AUX = CLK1`, MOSI = the output with `INIT = SA`,
    CS_n = the third output, MISO = `SB_CFG.PIN`;
  - target: MISO = the output, CS_n = the pin of the preemption event, SCK = the pin of
    `SA_CFG.EV`, MOSI = `SB_CFG.PIN`.
- **Controller program:** the testbench is the main core (pushes bytes to FIFO A when
  LEVELS shows space, pops FIFO B) and the SPI target (`TargetModel`: puts each MISO bit
  on the pad a set delay after CS_n falls / SCK falls, random reply bytes).
- **Target program:** the testbench is the SPI controller (`Controller`: CS_n, SCK, MOSI
  with random SCK phase, CS_n lead / lag / high time and MOSI delay, all at or above the
  limits below) and the main core (pushes reply bytes to FIFO A, pops FIFO B).
- **Measured limits** (50 MHz, with these programs, measured in simulation by sweeping
  each value). The programs do not state them yet (S-1,
  [open point](README.md#open-points-for-the-software-owner)). "Aligned" is with edges
  on the clock edge; the testbench uses the "any phase" values, with its edges at a
  random point of the clock period (constants at the top of `test_spi.py`).

| Program | Limit | Aligned | Any phase (TB) |
|---|---|---|---|
| controller | MISO valid at the pad after the SCK fall, at most | 2 clocks (40 ns); 2.5 fails | 2 clocks |
| controller | CS_n fall to first SCK rise / last SCK fall to CS_n rise / SCK low between bytes of one window | 6 / 10 / 10 clocks (measured, constant) | |
| target | SCK high and low phase, each at least (MISO changes 4 clocks after the SCK fall) | 5 clocks; 4 fails | 6 clocks (120 ns) |
| target | CS_n fall to first SCK rise, at least (first MISO bit driven) | 7 clocks; 6 fails | 8 clocks (160 ns) |
| target | CS_n high between transfers, at least / last SCK fall to CS_n rise, at least | 1 / 0 clocks | 3 / 0 clocks |
| target | MISO driven after CS_n fall / released after CS_n rise | 4–5 / 4 clocks | |

- **Target: FIFO A use.** A transfer takes one reply word when CS_n falls and one more
  at the end of every complete byte (stream reload). So a transfer of n complete bytes
  takes n + 1 words; the last one is lost at CS_n rise (inherent to a streaming target;
  [open point](README.md#open-points-for-the-software-owner): the header should say so). The
  testbench models this and pushes reply words only while CS_n is high, or while FIFO A
  still holds 2 or more words.

## 4. Checks

**SPI controller**

| ID | Check | How |
|---|---|---|
| SC-C1 | CS_n is 1 and SCK is 0 between transfers; SCK moves only while CS_n is low; CS_n changes only while SCK is low. | SVA **SPI-2**; pads read right after load |
| SC-C2 | Every SCK high phase is `T1_PER − T1_CMP` clocks; every low phase between two bits of a byte is `T1_CMP + 1` clocks. | SVA **SPI-3** |
| SC-C3 | MOSI changes only while SCK is low (mode 0), and is stable at least `T1_CMP` clocks (low phase − 1) before and `T1_PER − T1_CMP` clocks (the high phase) after every SCK rise. Measured: setup 4, hold 6 clocks. | SVA **SPI-1**; `mosi_timing` on the trace |
| SC-C4 | MOSI bytes (sampled at the SCK rises, MSB first) equal the pushed bytes, in order; every CS_n low window holds a whole number of bytes (at least one). | `decode` + `Scoreboard` |
| SC-C5 | FIFO B words equal the bytes the target model put on MISO, in order, with MISO changing anywhere from 0 to 2 clocks after the SCK fall: fixed per test, or a new random delay for every bit. | `Scoreboard` on FIFO B pops |
| SC-C6 | CS_n fall to first SCK rise at least one SCK low phase; last SCK fall to CS_n rise at least `T2_PER + 1` clocks; both the same in every transfer; CS_n high at least 1 clock between transfers. | `decode` edge times |
| SC-C7 | Bytes pushed while FIFO A is never empty go out in one CS_n window. | directed test, number of windows |
| SC-C8 | SCK rate: measured period = `T1_PER + 1` clocks; equal to the rate the header states (when it states one, S-1). | `decode` edge times; header |
| SC-C9 | No other pad moves; `FA_OVR`, `FB_OVR` never set. | `pads_sva` PAD-2; STATUS in `tb.finish` |

**SPI target**

| ID | Check | How |
|---|---|---|
| ST-C1 | MISO released while CS_n is high (from 5 clocks after the rise), driven while CS_n is low (from 6 clocks after the fall); released after load. | SVA **SPI-4**; `uio_oe` read after load |
| ST-C2 | FIFO B words equal the complete MOSI bytes of every transfer, in order; the bits of a byte cut short give no word. | `Scoreboard` on FIFO B pops |
| ST-C3 | While selected, MISO changes only while SCK is low, and at most 5 clocks after the SCK fall (clock-to-output; measured 4–5). The controller sees at least SCK low phase − 5 clocks of setup. | SVA **SPI-1**; MISO edge times on the trace |
| ST-C4 | MISO bytes (sampled at the SCK rises) equal the FIFO A words in push order, with n + 1 words taken per transfer of n complete bytes, and 0xFF once FIFO A is empty. | `decode` + model of FIFO A + `Scoreboard` |
| ST-C5 | After an abort (CS_n rise mid-byte, with SCK low or with SCK still high, or a CS_n pulse with no SCK), the next transfer is received and answered normally. | `Scoreboard` |
| ST-C6 | Works at the "any phase" limits of §3 and with random slower timing and MOSI delay. | directed + random tests |
| ST-C7 | No other pad moves; `FB_OVR` never set (except in ST-C9). | `pads_sva` PAD-2; STATUS in `tb.finish` |
| ST-C8 | Shared bus: SCK and MOSI moving while this target's CS_n is high (the controller talks to another target) give no FIFO B word, take no FIFO A word, leave MISO released, and do not disturb the next own transfer. | `test_spi_target_shared_bus`: FIFO B / FIFO A levels, SVA **SPI-4**, `Scoreboard` |
| ST-C9 | FIFO B overflow: with nobody popping, a 4-byte transfer leaves the first 2 bytes in FIFO B, drops the rest and sets `FB_OVR`; `CTRL.CLR_ERR` clears it and reception goes on. | directed test; STATUS, LEVELS, `Scoreboard` |

## 5. Tests

Random and directed tests go through the same `Ctl` / `Tgt` bench in `test_spi.py`, so
every check runs in every test.

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_spi_controller` | random | program × `sc0`/`sc1` × feed `burst` (FIFO A kept full), `slow` (one byte per transfer), `mixed` | 10–40 bytes with corners; MISO delay 0, 2, fixed in between, or random per bit; random replies | SC-C1 to SC-C9 |
| `test_spi_controller_directed` | directed | program × `sc0`/`sc1` | one byte from idle; 3 bytes in one window; 0x00, 0xFF, 0x55, 0xAA, walking one in one CS_n window; MISO at 0, 1, 2 clocks and random per bit; a byte pushed while CS_n is still low after the last byte (short CS_n high) | SC-C1 to SC-C9 |
| `test_spi_target` | random | program × `sc0`/`sc1` × stimulus `clean`, `aborts` | 10–25 transfers of 1–8 bytes; SCK phase 6–20 clocks, lead 8–20, lag 0–10, CS_n high 3–40, MOSI delay; 0–6 reply words per transfer; `aborts`: some transfers end mid-byte (half of them with CS_n rising while SCK is high) or are a CS_n pulse | ST-C1 to ST-C7 |
| `test_spi_target_directed` | directed | program × `sc0`/`sc1` | FIFO B overflow first; data corners at the "any phase" limits of §3 (SCK phase 6, lead 8, CS_n high 3, lag 0 clocks); FIFO A empty (0xFF); aborts after 1 and 7 bits, a CS_n pulse, CS_n rising with SCK high; exactly one byte with 3 words in FIFO A (n + 1 rule); 12 bytes with FIFO A topped up | ST-C1 to ST-C7, ST-C9 |
| `test_spi_target_shared_bus` | directed | program × `sc0`/`sc1` | 8 and 13 SCK cycles for another target (CS_n high) before and between own transfers | ST-C8 (fails: [F-2](README.md#findings)) |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `spi_controller` | `feed` | burst, slow, mixed |
| | `bytes_per_cs` | 1, 2-4, 5+ |
| | `miso_delay` | 0, inside, max, random (per bit) |
| | `cs_high` | short (< 1 SCK period), normal |
| | `data` | zero, ones, other |
| | `core` | sc0, sc1 |
| `spi_target` | `bytes_per_cs` | 0, 1, 2-4, 5+ |
| | `cut` | none, mid_byte |
| | `replies` | all, some, none (0xFF) |
| | `sck_phase` | min, inside |
| | `lead` | min, inside |
| | `cs_rise` | sck_low, sck_high |
| | `bus` | own, shared |
| | `data` | zero, ones, other |
| | `core` | sc0, sc1 |

## 7. Not covered yet

| Item | Why |
|---|---|
| Modes 1–3, clk/4 controller (12.5 MHz, architecture §7.3) | no program; config changes only |
| An SPI program in a split or chip file | no example; split loading is tested with UART |
| Target: words pushed to FIFO A while it is empty during a transfer | stream reload in the middle of a byte is not defined by the program; the testbench avoids it (§3) |
| Controller: FIFO B overflow | same FIFO B and SB stream push as the target, covered by ST-C9 |
| Glitches on SCK or CS_n | an SCK glitch is a real edge for any SPI device; nothing defined to check |
| HALT / soft reset in the middle of a transfer | control path, not protocol; low value |
