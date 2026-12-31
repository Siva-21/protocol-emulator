# 8080 parallel write testplan

What the 8080 write program must provide, what the testbench checks, and which tests and
coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** `software/proto_asm/examples/parallel_8080.s` (architecture 1.0 §7.10,
  8 states), an 8080-style write-only bus (display controllers), on `sc0`, checked at the
  pads. Clock 50 MHz. **`sc0` only:** the data bus comes from the SA pad taps, which only
  SC0 and SC2 have (the assembler refuses `.tap` on `sc1`).
- **References:** the Intel 8080 / MIPI DBI type B write cycle: CS_n low selects the
  device; D/C_n (RS) = 0 command, 1 data; the device latches D[7:0] and D/C_n on the
  WR_n rise; setup and hold of D/C_n and data around that edge. Reference limits used
  (a typical display-controller 8080 interface, ns): write cycle 66, WR_n low 15, WR_n
  high 15, data setup 10, data hold 10, D/C_n and CS_n setup / hold 0. The checkers are
  written from the bus definition, not from the program.
- **Not verified here:** reads (RD_n: not in the program), the display controller's
  command set, 16-bit buses.

## 2. Program requirements

| ID | The program shall |
|---|---|
| P-1 | Start with a comment header: pins, the WR_n timing it gives (100 ns phases), FIFO A words (tagged = command), which sub-cores it can run on. |
| P-2 | Take the strobe timing from configuration (T1): every WR_n low and high phase at least `T1_PER + 1` clocks. |
| P-3 | D[7:0] on 8 SA taps (`uio0..7`), driven while the program is loaded; WR_n, D/C_n, CS_n idle 1. |
| P-4 | Every FIFO A word gives exactly one write: tagged → D/C_n 0, untagged → D/C_n 1; CS_n low for a burst, high at its end. |

## 3. Testbench role

- **The main core:** pushes command (tagged) and data bytes as FIFO A has room, in bursts
  with or without gaps.
- **The display controller** (`Device`): latches (D/C_n, D[7:0]) on every WR_n rise while
  CS_n is low.
- **Measured** (50 MHz, original program): write cycle 240 ns, WR_n high ≥ 200 ns, data
  setup ≥ 40 ns, hold ≥ 160 ns, D/C_n and CS_n 20 ns before the WR_n fall, CS_n high
  160 ns after the last rise; **WR_n low 140 ns normally, but 20 or 40 ns depending on
  when the main core's word arrives** (F-1). With the fix: WR_n low always 140 ns, data
  setup ≥ 160 ns.

## 4. Checks

| ID | Check | How | Essential |
|---|---|---|---|
| PC-C1 | Data bus released after reset, driven after load; WR_n, D/C_n, CS_n 1 after load. | pads | E-2 |
| PC-C2 | The writes latched by the device equal the bytes pushed, in order, with D/C_n = 0 for tagged and 1 for untagged words; none lost or extra. | `Device` vs pushed | E-1 |
| PC-C3 | CS_n changes only while WR_n is high. | SVA **P80-2** | E-3 |
| PC-C4 | Every write meets the reference limits of §1 (cycle, WR_n low / high, data and D/C_n setup / hold, CS_n setup / hold). | `timing` on the trace | E-3, E-4 |
| PC-C5 | Bursts back to back and with gaps; 40 bytes in one burst (FIFO A refilled while writing); commands in a row; data with no command. | random + directed | E-7 |
| PC-C6 | Every WR_n low phase is at least the `T1_PER + 1` clocks the program configures, whatever the main core's timing. | `test_p8080_strobe_sweep` | E-5, E-6 |
| PC-C7 | No other pad moves; no `FA_OVR`. | `pads_sva` PAD-2; STATUS in `tb.finish` | E-8 |

Seen to fail once (E-10): PC-C6 (F-1); SVA P80-1 (data only while WR_n high) was too
strict for the 8080 rule and was removed; PC-C4 covers it.

## 5. Tests

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_p8080` | random | program | 20–40 bursts: a command, then 0–11 data bytes; back to back or 1–300 clocks apart | PC-C1 to PC-C5, PC-C7 |
| `test_p8080_directed` | directed | program | one command alone; command + data corners and walking one; 40 data bytes; two commands; data without a command | PC-C1 to PC-C5, PC-C7 |
| `test_p8080_strobe_sweep` | directed | program | 31 one-byte bursts, each pushed 40–70 clocks after the previous one | PC-C6 (fails: F-1) |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `p8080` | `kind` | command, data |
| | `burst` | 1, 2-4, 5+ |
| | `feed` | back_to_back, gap |
| | `data` | zero, ones, other |

## 7. Not covered yet

| Item | Why |
|---|---|
| `sc1` | not possible: no SA taps (E-9 exception) |
| FIFO A running empty in a burst | the program ends the burst (`NXT : TXNE ? CHK : END`, CS_n high); a slow main core splits bursts; covered as gaps |
| Read cycles, a 16-bit bus | not in the program |
