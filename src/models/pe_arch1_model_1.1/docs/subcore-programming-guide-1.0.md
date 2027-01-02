# Protocol Emulator 1.0: Sub-core Programming Guide

Status: **for the frozen Architecture 1.0** (27 Oct 2026). If anything here appears to disagree with `architecture-1.0.md`, the architecture document wins and the difference is a bug in this guide.

Audience: anyone writing protocol programs for a sub-core and checking the resulting pin waveforms. It covers only the sub-core: its ISA, its configuration, how a program is loaded, and how to predict and check its timing. The main core and host appear only where they feed or drain a sub-core's FIFOs.

Tools (in `pe_arch1_model.zip`):

- `pe.py`: assembler and cycle-accurate model of the sub-cores and the pin layer's input/output timing. This is the golden reference: the RTL must match it clock for clock.
- `wave.py`: records every pad and the main sub-core registers each clock; writes a VCD for GTKWave or Surfer, and prints run lengths and text waveforms.
- `image.py`: turns an assembled program into the exact register writes that load it (config words, program words, pad map, start).


## 1. The sub-core at a glance

A sub-core is a small state machine whose states are 32-bit instructions, plus a datapath that does the clock-exact work. The program decides **what happens next**; hardware counters decide **when**. No timing in a program comes from counting instructions.

| Resource | What it does for a program |
| --- | --- |
| Program bank | 16 states × 32 bits (24 or 32 states when a pair is split, §11) |
| Sequencer | One state per clock: tests one condition, goes to T or F; 4/8-way DISP; two preemption entries |
| Event units E0–E3 | Turn any input pin into a level, rise, fall or either-edge event, optionally qualified by a second pin, optionally sticky |
| Timers T1, T2 | 16-bit, period/compare events, wave output, restart-on-event, one-shot, burst; T1 has an 8-bit fractional period |
| Counter CNT | 16-bit up/down; loads from a preset, FIFO A or SB; counts on events; stops a burst timer at zero; captured into FIFO B by CAP |
| SA (TX shifter) | 16-bit, 1–16 bits per word, 1/2/4/8 lanes, MSB or LSB first, streams words from FIFO A |
| SB (RX shifter) | 16-bit, 1–16 bits per word, 1/2/4/8 lanes, samples pins on an event, streams words into FIFO B |
| FIFO A / FIFO B | 4 words toward the pins / 2 words from the pins; each word has a tag bit |
| Matcher | ((SB ⊕ value) & mask) == 0 as a condition |
| EXT | One condition that ORs up to 10 sources |
| Outputs O0–O5 | Six logical outputs; each follows a fixed value, an SA lane, or an AUX source; 5 pin patterns set all six in one clock |
| SA taps | Sub-cores 0 and 2 only: SA lanes 0–7 straight to 8 pads |

The main core (or the host) builds frames, computes CRC and parity, and feeds FIFO A / drains FIFO B. The sub-core only moves bits with exact timing.

## 2. Execution model

### 2.1 States

Each state is one instruction:

```text
LABEL : COND ? T : F | pin action, micro-op, micro-op
LABEL : -> T          | ...                          ; unconditional (T = F)
```

- `COND` is one of 32 conditions (§5). If it is true the next state is `T`, otherwise `F`.
- The action part holds at most **one pin action** (§6) and at most **two micro-ops** (§7), plus the `[PE]` flag (§9.12). Any of them may be omitted.

### 2.2 One state per clock

The sequencer runs one state every clock with no stalls:

```text
next = P0 hit ? vector0
     : P1 hit ? vector1
     : (C[COND] ? T : F) | (DISP fired ? field : 0)
```

P0 and P1 are the preemption entries (§9.12). DISP is the multi-way branch (§9.11).

### 2.3 Actions fire once, on entry

A state's pin action and micro-ops fire only in its **first clock**, when it is entered from a different state, by preemption, by reset or soft reset. A state that waits on itself (`W : X ? Y : W`) does not repeat its actions while it waits. This is what lets a wait state carry its own setup actions:

```
XFER : CNT0 ? NEXT : XFER | O2=0, T1.GO      ; drives CS_n low and starts T1 once, then waits
```

A jump to the same state through `T` (for example `A : X ? A : B`) also does not re-fire actions. Only preemption into the current state re-fires them.

### 2.4 What a condition sees

A condition is evaluated on register values at the start of the clock, **before** the current state's own actions take effect. If a test depends on an action, put the test in the next state:

```
LOAD : -> CHK | SA.LOAD          ; SA becomes valid at the end of this clock
CHK  : SAD ? EMPTY : GO          ; now SAD reflects the load
```

### 2.5 Modes persist

Output sources, shifter arming, timer run state, counter value and sticky flags stay as they are when the program moves on. A state only changes what its actions name.

### 2.6 Halt, step, resume, soft reset

- **Halted** (HALT micro-op, CTRL.HALT, RUN_MASK halt bits, or after rst_n): the sequencer holds its state and fires nothing. The datapath does **not** freeze: a running timer keeps counting and an armed shifter keeps shifting on its events. Stop them first (`T1.STOP`, `SA.STOP`) if that matters.
- **HALT micro-op:** the transition of the halting state still happens; the sub-core halts in the next state. When resumed, that next state runs with its entry actions.
- **CTRL.STEP:** runs exactly one sequencer clock while halted.
- **CTRL.SOFT_RESET:** state = entry state (first clock counts as entry), outputs return to their initial source, timers stop, shifters disarm and clear, counter clears, event and sticky flags clear, both FIFOs flush. Error and notify flags are not cleared (CTRL.CLR_ERR, NTF ack). Soft reset does not change halted/running; write `SOFT_RESET | RUN` to restart a halted sub-core in one write.

## 3. Timing reference

This section gives exact clock counts so a waveform can be predicted before simulating. Every number here was measured in the cycle model.

### 3.1 Conventions

- Everything runs on one clock; every register updates on the rising edge.
- A waveform column **k** shows each register's value just after edge k. This is what `wave.py` records and what an RTL simulation shows.
- "The state register shows S at column k" means the sub-core executes S in the clock after edge k.
- Input pads are sampled at each edge; "first sampled at edge k" means the first edge at which the new level is captured.

### 3.2 Latency table

| From | To | Clocks |
| --- | --- | --- |
| State register shows S | S's pin action on the pad | 1 |
| State register shows S | S's micro-op results in their registers (timer count = RLD, SA loaded, counter loaded, FIFO popped) | 1 |
| SA register changes (load or shift) | Pad following that SA lane, and SA taps | 1 |
| State register shows S, which does `SA.LOAD` | First SA bit on the pad | 2 |
| Timer count shows CMP | CLK1/CLK2 wave rises on the pad | 2 |
| Timer count shows PER | CLK wave falls on the pad; a state waiting on T1P moves | 2 |
| Timer count shows PER | Bit shifted by SA on T1P on the pad; pin action of the state entered on T1P on the pad | 3 |
| Input first sampled at edge k | Pin conditions, event units, SB samples and DISP(IN) see it from column k+2 on; state can change at k+3; a pin action reaches its pad at k+4 | 4 edges (the "5 clocks pad to pad" of the latency contract, counting the clock in which the pad changed) |

Consequences that matter when writing programs:

- **Pin action and SA data from the same event land on the same edge.** A state entered on T1P and an SA shift on T1P both reach the pads 3 clocks after the count shows PER.
- **A timer wave runs one clock ahead of SA data from the same event.** SCK from CLK1 falls one clock before the next MOSI bit appears, so data changes after the clock edge, as SPI mode 0 needs.
- **`SA.LOAD` data trails a pin action of the same state by one clock.**

### 3.3 Timers

- `T1.GO` in state G: the count shows RLD one column after G appears in the state register, then increments every timer tick.
- The P event happens in the clock the count equals PER; the count then restarts at 0. Free-running periods are **PER + 1** ticks.
- **Rule for pin actions:** the pin action of the state that fires `T1.GO` and the pin action of the state entered on the first T1P are **PER + 3 − RLD** clocks apart. Pin actions on successive T1Ps are **PER + 1** apart. So `rld=2` makes the first period equal to the rest when both ends are pin actions; `rld=1` does the same for SA data loaded in the GO state (the data starts one clock later).

Measured with PER = 9, RLD = 0 (`G: T1.GO, O0=1` → `W: wait T1P` → `X: O0=0` → `Y: wait T1P` → `Z: O0=1`):

```text
clock    01234567890123456789012345
uo1      ‾‾‾‾‾‾‾‾‾‾‾‾__________‾‾‾‾          high 12 = PER+3-RLD, low 10 = PER+1
state    WWWWWWWWWWWXYYYYYYYYYZZZZZ
t1 count 01234567890123456789012345
```

- **Fraction (T1 only):** each period adds FRAC/256 to an accumulator; on a carry the next period is one tick longer. Average period = PER + 1 + FRAC/256 ticks.
- **Prescaler:** `psc=1/2/3` makes the timer count on a chip-wide tick every 16/256/4096 clocks. The tick is shared and free-running, so the first tick after `GO` comes 1 to 16 (256, 4096) clocks later. Use `psc` only for long timeouts where that phase does not matter.
- **Wave output** (AUX CLK1/CLK2): high from CMP to PER, i.e. it rises 2 clocks after the count shows CMP and falls 2 clocks after it shows PER. With `per=9 cmp=4` it is 5 high, 5 low.
- **Restart event** (`rst=`): the same as GO, fired by hardware on E0–E3 or the other timer's P or C. Used for "time from the real edge" (I2C tHIGH) and "half a bit after the start edge" (UART RX).
- **One-shot:** the timer stops at its first P. **Burst** (`gate=1`): the timer stops on the clock the counter reaches zero, and its AUX clock is held low while CNT = 0. That is how a controller emits exactly N clock pulses.

### 3.4 Sampling and the round trip

- SB, event units, pin conditions and DISP(IN) all read the same synchronised register, IN_R. A pad level first sampled at edge k can change the state register or SB at edge k+3 (and a pad, through a pin action, at k+4).
- When a sub-core generates a clock and samples data that comes back from a target, the sample taken on the **same** timer event that makes the clock rise on the pad sees the input as it was **3 clocks before** that rising edge reaches the pad. That is fine when the target's data has been stable for more than 3 clocks (SPI at clk/10). At higher rates delay the sample with the second timer: restart T2 on T1C and sample on T2P (the clk/4 SPI variant in §14.3).

### 3.5 Throughput limits worth knowing

- One state per clock: a decision that waits on an event, then acts, costs at least 2 clocks after the event is registered.
- DISP decides a 4- or 8-way branch in one state.
- FIFO A holds 4 words. The main core needs about 7 clocks per word in a tight copy loop, so very fast streams run in bursts of 4 words.

## 4. Instruction format

```text
 31   27 26   22 21   17  16  15 13 12 10 9     5 4     0
+-------+-------+-------+----+-----+-----+-------+-------+
| COND  |   T   |   F   | PE | OSEL| POP |  OPA  |  OPB  |
+-------+-------+-------+----+-----+-----+-------+-------+
```

| Bits | Field | Values |
| --- | --- | --- |
| 31:27 | COND | 0–31, the condition tested (§5) |
| 26:22 | T | Next state if true, 0–31 |
| 21:17 | F | Next state if false, 0–31 (T = F is an unconditional jump; COND is then ignored and the assembler writes 0) |
| 16 | PE | 1 enables the *gated* preemption entries while in this state (§9.12) |
| 15:13 | OSEL | 0–5: output O0–O5; 6: the lane group; 7: group operation |
| 12:10 | POP | With OSEL 0–6: pin code 0–7 (§6). With OSEL 7: 1–5 apply PAT1–PAT5, 6 = all release, 7 = all idle; 0 = nothing |
| 9:5 | OPA | Micro-op 0–31 (§7) |
| 4:0 | OPB | Micro-op 0–31 |

Encoding example: `GO : -> RUN | T1.GO, SA.LOAD` with GO = 0, RUN = 1 gives COND 0, T 1, F 1, OPA 8 (T1.GO), OPB 1 (SA.LOAD): `0x0042_0101`.

States are 5-bit numbers. In a normal (16/16) sub-core only 0–15 exist; T and F must stay inside the states the program owns (§11).

## 5. Conditions

| COND | Name | True when | Kind |
| --- | --- | --- | --- |
| 0–3 | E0–E3 | Event unit k fired (pulse, one clock) or, in sticky mode, has fired since it was last consumed | pulse / sticky |
| 4 | T1P | T1 reached PER (one clock) | pulse |
| 5 | T1C | T1 reached CMP (one clock) | pulse |
| 6 | T2P | T2 reached PER | pulse |
| 7 | T2C | T2 reached CMP | pulse |
| 8 | SAD | SA is empty: finished its word, stopped, or nothing loaded | level |
| 9 | SBD | SB holds N bits. Non-stream mode: stays true until SB.ARM or SB.PUSH. Stream mode: one-clock pulse per word | level / pulse |
| 10 | CNT0 | Counter = 0 | level |
| 11 | SBIT | SA's lane-0 output bit (the underrun value when empty), or SB's last sampled bit when `.sbit SB` | level |
| 12 | MATCH | ((SB ⊕ MATCH_VAL) & MATCH_MASK) == 0, on SB's current contents | level |
| 13 | TXNE | FIFO A not empty | level |
| 14 | TXTAG | FIFO A head is a tagged word | level |
| 15 | EXT | OR of the enabled EXT sources (§9.10), level or sticky | level / sticky |
| 16–23 | ui0–ui7 | Level of input pad ui0–ui7 (via IN_R) | level |
| 24–31 | uio0–uio7 | Level of pad uio0–uio7 (via IN_R; the pad itself, also while this chip drives it, which silicon must confirm: architecture §10) | level |

Notes:

- **Pulses last one clock.** A wait state catches them reliably because it is evaluated every clock. A state that does something else for a clock while the pulse happens misses it: use sticky mode if the event can arrive while the program is elsewhere.
- **Sticky consumption.** A sticky E or EXT is cleared when a branch that tested it **true** is taken (not when a preemption wins), or by its CLR micro-op.
- Pin conditions and level events see the pad 3 clocks late (§3.4), the same as everything else that samples pins.

## 6. Pin actions

### 6.1 Pin codes

| Code | Assembler | Effect on one output |
| --- | --- | --- |
| 0 | — | No change |
| 1 | `Ok=0` | Drive 0 |
| 2 | `Ok=1` | Drive 1 |
| 3 | `Ok=Z` | Release: drive enable 0 (the value is kept for later) |
| 4 | `Ok^` | Toggle the current value and drive it |
| 5 | `Ok=SA` | Follow SA (the output's lane) from now on, driven |
| 6 | `Ok=AUX` | Follow the output's AUX source from now on, driven |
| 7 | `Ok=IDLE` | Return to the output's initial source and idle value (its soft-reset state) |

On an open-drain pad, "drive 1" and "release" both let the line float high; "drive 0" pulls it low (§9.14).

### 6.2 Which outputs a pin action touches

| OSEL | POP | Assembler | Effect |
| --- | --- | --- | --- |
| 0–5 | code | `O3=1`, `O0^`, `O1=SA` … | One output gets the code |
| 6 | code | `LANES=SA`, `LANES=Z` … | O0 … O(min(lanes, 6) − 1) all get the same code |
| 7 | 1–5 | `PAT1` … `PAT5` | Each of O0–O5 gets its own code from the pattern (§9.9); code 0 leaves an output alone |
| 7 | 6 | `ALL=Z` | All six released |
| 7 | 7 | `ALL=IDLE` | All six back to their initial source and idle value |

All outputs touched by one pin action change on the same clock edge. "Toggle" and "idle" act on each output's own state, so a group operation can leave outputs at different values.

## 7. Micro-ops

| # | Name | Effect (applied at the end of the state's first clock) |
| --- | --- | --- |
| 0 | NOP | — |
| 1 | SA.LOAD | Arm SA and load it from FIFO A. If FIFO A is empty, SA is armed but empty; in stream mode it loads on the next shift event |
| 2 | SA.STEP | One shift now, as if a shift event happened (also ends a word when on its last group) |
| 3 | SA.STOP | Disarm SA; SA becomes empty (outputs following SA show the underrun value) |
| 4 | SB.ARM | Clear SB and arm it |
| 5 | SB.STEP | Take one sample now |
| 6 | SB.PUSH | Push SB's partial word into FIFO B (right-aligned) and clear SB; no-op if SB is empty; SB stays armed |
| 7 | SB.STOP | Disarm SB |
| 8 | T1.GO | T1 count = RLD, run (restarts a running timer; the wave output goes low) |
| 9 | T1.STOP | Stop T1 (count and wave hold) |
| 10 | T2.GO | As T1.GO for T2 |
| 11 | T2.STOP | As T1.STOP for T2 |
| 12 | CNT.LDP | CNT = preset |
| 13 | CNT.LDF | CNT = FIFO A head (popped). If FIFO A is empty: CNT unchanged, error FA_EMPTY |
| 14 | CNT.LDB | CNT = SB's current contents |
| 15 | CNT.DEC | CNT − 1 (saturates at 0 unless wrap) |
| 16–19 | CLR.E0–CLR.E3 | Clear event unit k's sticky bit |
| 20 | CLR.EXT | Clear the sticky EXT bit |
| 21 | SIG0 | One-clock pulse on this sub-core's SIG line 2n (seen by every sub-core's EXT one clock later) |
| 22 | SIG1 | One-clock pulse on SIG line 2n + 1 |
| 23–25 | NTF1–NTF3 | Set notify flag 1–3 (wakes the main core's WAIT; visible to the host in STATUS) |
| 26 | MARK | Push a **tagged** word holding the current state number into FIFO B |
| 27 | SA.SKIP | Drop the FIFO A head (ignored if the same state does SA.LOAD) |
| 28 | HALT | Halt after this state's transition (§2.6) |
| 29 | CNT.INC | CNT + 1 (saturates at 0xFFFF unless wrap) |
| 30 | CAP | Push the counter value (as it was at the start of the clock) into FIFO B |
| 31 | DISP | Multi-way branch: next = T \| field (§9.11). Only in an unconditional state whose T is aligned |

Rules:

- **Two micro-ops on the same resource:** SA: LOAD > STOP > STEP; SB: ARM > PUSH > STOP > STEP; CNT: LDP > LDF > LDB > INC/DEC (INC and DEC together cancel). The higher one wins; the lower is ignored.
- **FIFO A consumers in one state:** do not combine two of SA.LOAD, SA.SKIP and CNT.LDF in one state, and do not issue CNT.LDF or SA.SKIP while an SA stream can reload on the same clock. The model pops in the order SA, SKIP, LDF; the RTL may not support more than one pop per clock (see the micro-architecture requirements, open point on FIFO A pops).
- **FIFO B writers in one clock** are allowed and land in this order: SB word (stream push or SB.PUSH), MARK, CAP. With a depth of 2, a third word in one clock overflows (FB_OVR).
- Event-driven datapath activity (shifts, captures, counter events) happens in the same clock as micro-ops and follows the same priorities.

## 8. Configuration: how it is applied

A program is two things: **configuration** (how each block behaves) and **states** (what happens when). Configuration is static while the sub-core runs.

### 8.1 What gets written

| Item | Where | Size |
| --- | --- | --- |
| Sub-core config | Window offsets 0x10–0x31 of the sub-core (34 words, 447 bits) | Appendix A |
| Program | Window offsets 0x40–0x5F: state s at 0x40 + 2s (bits 15:0) and 0x41 + 2s (bits 31:16) | 16 states |
| Pad map | Pin layer 0x1800 + pad: source and mode for each output pad used | 1 word per pad |

Sub-core n's window is at 0x1000 + 0x80·n. Config and program words can be written **only while the sub-core is halted**. All of them are cleared by rst_n.

### 8.2 Load sequence

1. After rst_n every sub-core is halted with all config and program words cleared, and every pad is 'none' (uo pads drive 0, uio pads released). A cleared program is "state 0: wait for E0 forever, no actions", so nothing moves.
2. Write the config words and the program words of each sub-core (both banks of a pair for a split program).
3. Write `CTRL.SOFT_RESET` (0x0008) to each sub-core. This applies the configuration's initial state: outputs take their initial source and idle value, the state becomes the entry state.
4. Write the pad map (PAD_CFG words). Pads are mapped after the soft reset so they never show a stale value.
5. Prime FIFO A if the program expects words immediately (optional; it can also wait on TXNE).
6. Write RUN_MASK (0x1C02) with one bit per sub-core: the chosen sub-cores start on the same clock.

`image.py` produces exactly this list. For the 2-state UART TX of §14.1 on sub-core 0:

```
W 0x1010 0x01b1   ; T1_PER   = 433
W 0x1011 0xffff   ; T1_CMP   (assembler default: no compare)
W 0x1012 0x0001   ; T1_CTL   RLD=1
W 0x101b 0x1409   ; SA_CFG   N-1=9, LSB first, 1 lane, EV=T1P, STREAM, UDF=1
W 0x1021 0x0021   ; OUT0     IDLE=1, INIT=SA
  ... the other config words are written with their defaults ...
W 0x1040 0x0101   ; state 0 [15:0]   OPA=T1.GO, OPB=SA.LOAD
W 0x1041 0x0042   ; state 0 [31:16]  T=1, F=1
W 0x1042 0x0000   ; state 1 [15:0]
W 0x1043 0x0042   ; state 1 [31:16]  T=1, F=1
W 0x1000 0x0008   ; CTRL.SOFT_RESET
W 0x1801 0x0008   ; PAD_CFG uo2 = source 8 (sub-core 0, O0), push-pull
W 0x1c02 0x0001   ; RUN_MASK: start sub-core 0
```

### 8.3 Defaults

A config word left at 0 is a valid setting, but not always a harmless one. The assembler writes these defaults when a directive does not mention a field:

| Field | Assembler default | Why |
| --- | --- | --- |
| T1_CMP, T2_CMP | 0xFFFF | No compare event and no wave unless asked (0 would make C fire at count 0) |
| SA / SB N | 8 | |
| SA / SB EV | T1P | |
| Output lane | k mod lanes | |
| Entry state | first state (or `.base`) | |
| Everything else | 0 | |

## 9. Configuration block by block

Each block lists its directive, its fields, their values and the behaviour a program can rely on.

### 9.1 Event units E0–E3

```
.evu E0 pin=ui4 edge=fall sticky=0 qual=ui5:1
```

| Field | Values | Meaning |
| --- | --- | --- |
| PIN | any of ui0–7, uio0–7 | Input watched |
| MODE (`edge=`) | `level` (default), `rise`, `fall`, `both` | Level: E follows the pin. Edges: one-clock pulse per edge |
| QEN, QPIN, QLVL (`qual=pin:level`) | any input, 0/1 | The event fires only if the qualifier pin is at that level at the same time |
| STICKY | 0/1 | Latch the event until a taken branch on it or CLR.Ek |

Behaviour:

- Edge detection compares two successive samples of the synchronised pin; the pulse is aligned with IN_R (§3.4).
- Event pulses (not the sticky bit) also drive timer restarts, counter events, shift and capture events, EXT and preemption.
- Typical uses: start-bit edge (`edge=fall`), real clock edges of an externally clocked bus, a STOP condition (`pin=SDA edge=rise qual=SCL:1`), quadrature direction (`qual=`).

### 9.2 Timers T1, T2

```
.tmr T1 per=433 cmp=216 rld=1 psc=0 frac=0 rst=E0 oneshot=0 gate=0
```

| Field | Values | Meaning |
| --- | --- | --- |
| PER | 0–65535 | Period: P event at count = PER, then count = 0 |
| CMP | 0–65535 (default 0xFFFF) | Compare: C event at count = CMP; wave goes high |
| RLD | 0–15 | Count loaded by GO or a restart event (offsets pipeline latency, §3.3) |
| PSC | 0: ÷1, 1: ÷16, 2: ÷256, 3: ÷4096 | Count on the shared prescaler tick |
| FRAC (T1 only) | 0–255 | Fractional period, average PER + 1 + FRAC/256 |
| RST_EN, RST_SEL (`rst=`) | E0, E1, E2, E3, OTHERP, OTHERC | Hardware restart (as GO) on that event; OTHERP/OTHERC = the other timer's P/C |
| ONESHOT | 0/1 | Stop at the first P |
| GATE (burst) | 0/1 | Stop when the counter reaches 0; AUX clock held low while CNT = 0 |

Choosing PER: for a bit time of B clocks, PER = B − 1. At 50 MHz, 115200 Bd is 434.03 clocks: PER = 433, and FRAC = 8 adds 8/256 = 0.03 of a clock per bit on average. Half a bit is PER = 216.

### 9.3 Counter

```
.cnt pre=8 dec=T1P inc=E0 wrap=0
```

| Field | Values | Meaning |
| --- | --- | --- |
| PRESET (`pre=`) | 0–65535 | Loaded by CNT.LDP |
| DEC_EN, DEC_SEL (`dec=`) | E0–E3, T1P, T2P, SASH (SA shifted), SBCAP (SB captured) | Count down on that event |
| INC_EN, INC_SEL (`inc=`) | same list | Count up on that event |
| WRAP | 0: saturate at 0 and 0xFFFF; 1: wrap modulo 2^16 | |

Behaviour:

- Counting on T1P happens in the same clock SA shifts on T1P; counting on SASH/SBCAP happens in the clock of that shift or capture.
- CNT0 is a condition; reaching 0 stops a timer in burst mode (§9.2).
- CAP pushes the counter into FIFO B; use it for pulse widths (count a tick with `inc=T1P`, CAP and reload at each edge) and positions (`inc=E0 dec=E1`).
- A signed reading is the main core's interpretation of the 16-bit value (`wrap=1`).

### 9.4 SA, the transmit shifter

```
.shf SA order=lsb n=10 lanes=1 ev=T1P stream=1 skip1=0 udf=1
```

| Field | Values | Meaning |
| --- | --- | --- |
| N (`n=`) | 1–16, a multiple of `lanes` | Bits per word |
| MSB (`order=`) | `lsb`, `msb` | Bit order |
| LANES | 1, 2, 4, 8 | Bits presented per shift |
| EV (`ev=`) | T1P, T1C, T2P, T2C, E0–E3 | Shift event |
| STREAM | 0/1 | Reload from FIFO A at each word end until SA.STOP |
| SKIP1 | 0/1 | Ignore the first shift event after SA.LOAD (holds the first bit one extra event) |
| UDF | `0`, `1`, `hold` | What SA presents while empty; `hold` repeats the last lane group |

Bit and lane mapping:

- Words are right-aligned in bits N−1..0. LSB-first presents bit 0 first. MSB-first presents bit N−1 first.
- With lanes w, each shift presents w bits. LSB-first: lane j = bit j of the current group. MSB-first: lane 0 is the most significant bit of the group (bit N−1 for the first group).
- The last group stays on the pins until the next shift event, which ends the word: non-stream SA becomes empty (SAD true, underrun value shown) and disarms; stream SA loads the next FIFO A word on that same event (or becomes empty but stays armed if FIFO A is empty, and loads on a later shift event once a word arrives).
- Outputs choose a lane with `lane=` (default k mod lanes). With `oe=lane`, the output's drive enable comes from lane + 1, so a stream can carry (value, drive) pairs (SWD, MDIO, 3-wire SPI).

### 9.5 SB, the receive shifter

```
.shf SB order=msb n=8 lanes=1 ev=T1C pin=ui4 stream=1
```

| Field | Values | Meaning |
| --- | --- | --- |
| N, MSB, LANES, EV, STREAM | as SA | |
| PIN | any input | First lane's pin; lane i samples pin + i (in ui0–7, uio0–7 order) |

Behaviour:

- Each capture shifts in one group of `lanes` samples; lane i lands at bit i of the group, for both bit orders.
- A complete word is right-aligned in bits N−1..0. In LSB-first order the first sampled bit ends at bit 0; in MSB-first order at bit N−1.
- Stream mode pushes every complete word into FIFO B and continues; SBD pulses for one clock. Non-stream mode sets SBD and disarms after N bits.
- SB.PUSH pushes a partial word, right-aligned (a 3-bit remainder of an LSB-first word lands in bits 2:0).
- SB samples IN_R (§3.4).

### 9.6 Matcher

```
.match val=0xA0 mask=0xFE
```

MATCH is true while ((SB ⊕ val) & mask) == 0 on SB's current contents. Test it in the state after SBD (an address byte, a sync word).

### 9.7 Outputs O0–O5

```
.out O1 pin=uio3 mode=pp idle=0 inv=0 init=SA aux=CLK1 lane=0 oe=lane
```

| Field | Values | Meaning |
| --- | --- | --- |
| `pin=` | uo1–uo7, uio0–uio7, or none | Pad this output drives (pin layer, §9.14) |
| `mode=` | `pp`, `od` | Push-pull or open-drain pad mode (pin layer) |
| IDLE | 0/1 | Idle value |
| INV | 0/1 | Invert the value at the output (applies to every source) |
| INIT (`init=`) | `IDLE` (drive the idle value), `SA`, `AUX`, `Z` (released, value = idle) | Source after soft reset and after pin code 7 |
| AUX (`aux=`) | `CLK1`, `CLK2`, `MANCH` (SA ⊕ CLK1), `NPART` (complement of the partner output O(k xor 1), same clock), `SBBIT` (SB's last sample), `E0LVL`, `E1LVL` (event units' pin levels), `ZERO` | Source used by pin code 6 or `init=AUX` |
| LANE | 0–7 | SA lane followed (default k mod lanes) |
| OE_LANE (`oe=lane`) | 0/1 | Drive enable from SA lane + 1 while following SA |

The value and drive enable are registered, which is the 1 clock between a state and its pad (§3.2).

### 9.8 Pad mapping and modes

- Each output pad (uo1–uo7, uio0–uio7) takes one source: a sub-core output, a SA tap, GPIO, the host IRQ, or none. One output may feed several pads; a pad has one source.
- **uo pads have no output enable** (Tiny Tapeout harness): a released output on a uo pad keeps driving its value. Put open-drain and bidirectional lines on uio pads.
- Open-drain (`mode=od`) on a uio pad: the pad is pulled low only when the output is driven with value 0; drive 1 and release both float the line.
- Input pads: ui0–ui7 and uio0–uio7 are always readable, including a uio pad this chip is driving (read-back on silicon is an open risk, architecture §10; LOOPBACK is the fallback). ui0–ui2 carry the host link and uo0 its MISO; avoid them in programs.
- Each input has a 0–3 clock glitch filter (pin layer FILT registers). A filter of f clocks adds f clocks to every input latency in §3.

### 9.9 Pin patterns PAT1–PAT5

```
.pat P1 O1=0 O2=0            ; command phase: D/C_n and CS_n low together
.pat P2 O1=1 O2=0 O4=^ O5=SA
```

A pattern holds one pin code (§6.1) per output; outputs not named get code 0 (no change). `PATk` applies all six codes in one clock. Five patterns per sub-core; they are config, so they cannot change while running.

### 9.10 EXT

```
.ext mask=E0,T2P mb=0 sig=3 sticky=0
```

| Field | Values |
| --- | --- |
| MASK | any of E0, E1, E2, E3, T1P, T2P, MB, SIG, RXFULL, ERR |
| MB_SEL (`mb=`) | 0–3: which mailbox bit MB stands for |
| SIG_SEL (`sig=`) | 0–7: which SIG line SIG stands for |
| STICKY | 0/1 |

- EXT is the OR of the selected sources. E and timer sources are their one-clock pulses; MB, SIG, RXFULL (FIFO B full) and ERR (any error flag set) are levels.
- Sticky EXT latches until a taken branch on EXT or CLR.EXT.
- Typical uses: "next edge or timeout" (`mask=E0,T2P`), "main core asks" (`mask=MB mb=0`), "another sub-core signals" (`mask=SIG sig=2`).

### 9.11 DISP

```
.disp src=FBNEW base=9 width=2
...
ACK  : -> AFLT | DISP          ; AFLT is at state 4, 4-way to 4..7
```

| Field | Values |
| --- | --- |
| SRC | `SB` (SB contents), `FBNEW` (newest word pushed into FIFO B), `FAHEAD` (FIFO A head data, 0 if empty), `IN` (the 16 pins) |
| BASE | bit 0–15 (or a pin name with `src=IN`) |
| WIDTH | 2 or 3 |

- The field is bits [BASE + WIDTH − 1 : BASE] of the source. The next state is T | field.
- The DISP state must be unconditional and T must be a multiple of 4 (width 2) or 8 (width 3). The assembler checks both; place the target states at T, T+1, … in that order.
- Preemption still has priority.

### 9.12 Preemption

```
.pre P0 ev=E1 vec=ABORT always=1
.pre P1 ev=T2P vec=TIMEOUT always=0
BUSY : SBD ? NEXT : BUSY | [PE]
```

| Field | Values |
| --- | --- |
| EV | E0–E3 (pulse), T1P, T2P, ERR (a new error this clock), EXT (EXT level, not its sticky bit) |
| VECTOR | target state label |
| ALWAYS | 1: active in every state; 0: active only in states with `[PE]` |

When the event fires, the next state is the vector regardless of the condition, and the vector's actions fire. P0 wins over P1. The interrupted state's own entry actions still fire if it was in its first clock. A sticky condition is not consumed when preemption wins.

### 9.13 Sequencer settings

| Directive | Field | Values |
| --- | --- | --- |
| `.entry LABEL` | ENTRY | First state after soft reset (default: the first state) |
| `.split 24` / `.split 32` | SPLIT | Elastic store (§11), sub-cores 0 and 2 only |
| `.base 8` | — | Assembler only: number states from 8 (partner in a 24/8 split) |
| `.sbit SB` | SBIT_SRC | SBIT condition = SB's last sample instead of SA's bit |
| (host only) | BP_EN, BP_STATE | Debug breakpoint |

### 9.14 SA taps (sub-cores 0 and 2)

```
.tap pins=uio0:8          ; uio0..uio7 <- SA lanes 0..7
.out O5 mode=pp idle=0     ; O5's drive enable is the taps' drive enable
```

Each tap is SA lane j, registered like an output (same 1-clock timing), with O5's drive enable. Use them for 8-bit parallel buses with `lanes=8`. Release the bus with `O5=Z`.

## 10. FIFOs, tags and the feeding side

### 10.1 FIFO A (toward the pins)

- 4 words of 16 data bits + 1 tag. Written by the main core or host at window offset 0x04 (data word) or 0x05 (tagged word). A push to a full FIFO A is dropped and sets FA_OVR; the writer should wait for the "FIFO A has space" WAIT bit.
- Read by SA.LOAD / stream reload, CNT.LDF and SA.SKIP. TXNE and TXTAG test it; DISP can branch on the head (`src=FAHEAD`).
- Tags are the in-band command channel: a tagged word can mean "START first" (I2C), "command byte" (8080) or "raw sequence" (SWD). The tag is not shifted out; only the 16 data bits are.

### 10.2 FIFO B (from the pins)

- 2 words of 16 data bits + 1 tag. Written by SB (stream push, SB.PUSH), MARK (tagged, state number) and CAP (counter value). A write to a full FIFO B is dropped and sets FB_OVR.
- Read at window offset 0x06; offset 0x07 gives the levels and the head word's tag.
- A tagged MARK word sits in order with the data, so an error or an end-of-frame stays attached to the bytes it belongs to.

### 10.3 Words a program defines

Every program defines its own FIFO word formats; document them with the program. Examples from §14:

| Program | FIFO A words | FIFO B words |
| --- | --- | --- |
| UART TX | Whole frame, LSB first: start (0), data, parity, stop (1) | — |
| UART RX | — | 8-bit data; tagged MARK on a framing error |
| SPI controller | Byte to send | Byte received |
| I2C controller | 12-bit START+byte (tagged) or byte word | 9 bits: byte, ACK |
| JTAG | Cycle count, then 8 (TMS, TDI) pairs per word | 8 TDO bits per word |
| SWD | Cycle count (tagged = raw), then 8 (value, drive) pairs per word | 12 SWDIO samples per word; tagged MARK on WAIT/FAULT |
| NEC IR | — | Mark and space widths in µs; tagged MARK at end of frame |

### 10.4 Errors and flags

| Flag | Set by | Seen as |
| --- | --- | --- |
| FA_EMPTY | CNT.LDF on an empty FIFO A | STATUS, EXT ERR source, ERR preemption |
| FB_OVR | Write to a full FIFO B | same |
| FA_OVR | Bus push to a full FIFO A | same |
| NTF1–NTF3 | NTF micro-ops | STATUS, main-core WAIT [11:8]; cleared by NTF ack (0x02) |
| MB0–MB3 | Main core / host, offset 0x03 | EXT source MB |

Error flags stay set until CTRL.CLR_ERR.

## 11. Elastic program store (24 and 32 states)

Sub-cores 0+1 and 2+3 are pairs. The pair master (0 or 2) can borrow its partner's bank:

| Split | Master states | Partner states | Partner |
| --- | --- | --- | --- |
| 16/16 (default) | 0–15 | 0–15 | independent |
| `.split 24` | 0–23 | 8–15 (write its program with `.base 8`) | independent with 8 states |
| `.split 32` | 0–31 | none | halted; its datapath and outputs stay idle |

- The master's states 16 + k live in the partner's row k: they are written at the **partner's** window offset 0x40 + 2k. `image.py` handles this.
- Only the master's sequencer can reach rows 16–31. The partner's own program in a 24/8 split must use only states 8–15 (the assembler checks).
- Both sub-cores must be halted while either bank is written.
- Everything else (timers, shifters, outputs) stays per sub-core: a 24-state master still has one SA, one SB and six outputs.

## 12. Assembler reference

### 12.1 Syntax

- One directive or state per line; `;` starts a comment; blank lines are ignored.
- States are numbered in order of appearance, from 0 (or from `.base`). Labels are identifiers; `->` is an unconditional jump.
- Conditions: the names of §5 (case-insensitive) or a pin name (`ui4`, `uio1`).
- Numbers: decimal or `0x` hex.
- Actions are comma-separated: at most one pin action, at most two micro-ops, optionally `[PE]`.

### 12.2 Directives

| Directive | Parameters |
| --- | --- |
| `.out Ok` | `pin=` pad, `mode=pp\|od`, `idle=`, `inv=`, `init=IDLE\|SA\|AUX\|Z`, `aux=`, `lane=`, `oe=lane` |
| `.evu Ek` | `pin=`, `edge=level\|rise\|fall\|both`, `sticky=`, `qual=pin:level` |
| `.tmr T1\|T2` | `per=`, `cmp=`, `rld=`, `psc=0..3`, `frac=` (T1), `rst=E0..E3\|OTHERP\|OTHERC`, `oneshot=`, `gate=` |
| `.cnt` | `pre=`, `dec=event`, `inc=event`, `wrap=` |
| `.shf SA\|SB` | `order=lsb\|msb`, `n=`, `lanes=1\|2\|4\|8`, `ev=`, `stream=`; SA: `skip1=`, `udf=0\|1\|hold`; SB: `pin=` |
| `.match` | `val=`, `mask=` |
| `.pre P0\|P1` | `ev=`, `vec=label`, `always=` |
| `.ext` | `mask=src,src,…`, `mb=0..3`, `sig=0..7`, `sticky=` |
| `.disp` | `src=SB\|FBNEW\|FAHEAD\|IN`, `base=`, `width=2\|3` |
| `.pat Pk` | `Ox=code` for any subset of O0–O5 (`0 1 Z ^ SA AUX IDLE`) |
| `.tap` | `pins=firstpad:count` |
| `.sbit SB`, `.entry label`, `.split 24\|32`, `.base 8` | |

### 12.3 Checks the assembler makes

- More than one pin action, or more than two micro-ops, in a state.
- A DISP state that is conditional, or whose target is not aligned.
- More states than the split allows; a partner program outside states 8–15 in a 24/8 split.
- `n` not a multiple of `lanes`; a pattern index outside 1–5; a label that does not exist.
- At chip level: taps or a split on a sub-core other than 0 or 2; two programs writing the same bank row.

## 13. Writing and checking a program

### 13.1 Method

1. **Write down the protocol's timing** in clocks at the chip clock (50 MHz unless stated): bit times, setup/hold, pulse widths, gaps, timeouts.
2. **Decide the split of work:** what the main core puts in each FIFO A word (framing, parity, CRC, stuffing, lengths) and what comes back in FIFO B. The sub-core should only move bits.
3. **Map pins:** which outputs follow SA (data), AUX (clocks), or are driven by pin actions (selects, strobes); which inputs feed event units and SB.
4. **Choose timer constants** with §3.3 (PER = clocks − 1; RLD to align the first period; CMP for the clock duty and sample point).
5. **Write the states:** wait states test one condition and carry their setup actions; keep each state to one pin action and two micro-ops.
6. **Simulate and look at the waveform** (§13.2), with a behavioural model of the other end when the protocol is bidirectional.
7. **Check against the protocol spec** (§13.3) and turn the checks into assertions so the program becomes a regression test.

### 13.2 Getting waveforms

```python
from pe import Program, Chip
from wave import run

prog = Program(open("uart_tx.pe").read())
words = [0x2AA, 0x346]                                   # frames for FIFO A
def host(t, chip):                                       # feed FIFO A like the main core would
    while words and chip.sc.push(words[0]):
        words.pop(0)

tr = run(Chip(prog), cycles=12000, host=host)
tr.write_vcd("uart_tx.vcd")                              # open in GTKWave / Surfer
print(tr.runs("uo2")[:12])                               # [(level, clocks), ...]
print(tr.ascii(["uo3", "uo4", "uo5"], 0, 96))            # quick text view
```

- `drive(t, pads)` returns input levels for that clock and can implement a behavioural target that reacts to the chip's outputs (see the SPI, I2C and SWD benches).
- The VCD has every output pad (`z` when released), every input, and per sub-core: state, halted, CNT, T1/T2 counts, SA, SB, FIFO levels and O0–O5.
- `tr.fifo_b` lists every FIFO B word popped, with its clock and tag.

### 13.3 What to check

| Check | How |
| --- | --- |
| Bit / symbol durations | `tr.runs(pad)`: every run a multiple of the bit time; first and last bits too |
| Edge order between pins | `tr.edges(a)`, `tr.edges(b)`: data changes after the clock edge it must follow; no two pins change in a forbidden clock (I2C SCL and SDA) |
| Setup and hold | Distance in clocks from a data edge to the sampling clock edge, compared with the protocol minimum |
| Data | Decode the pad waveform with a reference decoder; compare with what was queued |
| Received words | `tr.fifo_b` against what the stimulus sent; tagged words where errors were injected |
| Idle and release | Pads at idle level or `z` before and after a transaction; no glitches between words (underrun value) |
| Robustness | Baud error ±2–3 %, clock stretching, glitches, aborts, back-to-back traffic, empty FIFO |

### 13.4 Common mistakes

| Symptom | Cause |
| --- | --- |
| First bit too long or too short | RLD not chosen for the first period (§3.3) |
| An event is never seen | It was a one-clock pulse that arrived while the program was in another state: use sticky, or wait for it in the state where it can occur |
| A test sees stale data | The test is in the same state as the action it depends on (§2.4) |
| A wait state repeats its action | It does not: actions fire once. Re-enter via another state to repeat |
| Glitch between words | Underrun value `0`/`1` where `hold` was needed |
| Sampled bit is from the previous period | Round-trip latency (§3.4): sample later (T2 delayed from T1C) |
| Outputs on a uo pad never release | uo pads have no drive enable: use uio pads for open-drain or shared lines |
| Partner sub-core misbehaves after a split | Partner program not at `.base 8`, or the master's states 16+ were written into the master's own window |

## 14. Example programs explained

Every listing here is the frozen program from `architecture-1.0.md` §7 and passes its bench in the model package. Clock = 50 MHz unless stated.

### 14.1 UART transmit: 2 states, any frame format

```
.out O0 pin=uo2 mode=pp idle=1 init=SA          ; TX follows SA permanently
.tmr T1 per=433 rld=1                           ; 434 clk/bit = 115200 Bd
.shf SA order=lsb n=10 ev=T1P stream=1 udf=1    ; frame = stop|data|start (n=11 for 8E1)
GO  : -> RUN | T1.GO, SA.LOAD
RUN : -> RUN                                    ; hardware streams frames back to back
```

**Idea.** The main core turns each byte into a complete frame word: start bit 0 in bit 0, data in bits 8:1, stop bit 1 in bit 9 (for 8N1). The sub-core shifts it out LSB first, one bit per T1 period, and stream mode loads the next frame at the end of each word.

**Walkthrough.**

- `O0` is `init=SA`: the TX pad follows SA's bit from the soft reset on. While SA is empty it shows the underrun value 1, which is the UART idle level.
- `GO` starts T1 and loads the first frame: SA holds it at the end of GO's clock, and the pad shows bit 0 (the start bit) one clock after that.
- Each T1P shifts the next bit; after 10 bits the stream reloads from FIFO A on the same event, so frames follow with no gap. If FIFO A is empty the line returns to 1 (idle) and the next word starts on a later bit boundary.
- `RUN` loops forever without actions: no instruction is involved per bit.

**Timing.** `rld=1` makes the start bit exactly 434 clocks: SA data loaded in the GO state appears 1 clock after a pin action would, and RLD = 1 removes one clock from the first period (§3.3). Measured: every bit is 434 clocks and frames are back to back (4340 clocks start-to-start for 8N1).

**Formats.** 8E1, 7O2 and others change only `n` and the frame the main core builds. That is why one 2-state program covers every UART format up to 16 bits per frame.

### 14.2 UART receive 8N1: 8 states

```
.evu E0 pin=ui3 edge=fall
.tmr T2 per=216 rst=E0 oneshot=1        ; half bit, restarted by every falling edge
.tmr T1 per=433 rld=4                   ; bit clock, sampling at bit centre
.shf SB order=lsb n=8 ev=T1P pin=ui3
IDLE : E0   ? CHK  : IDLE
CHK  : T2P  ? VAL  : CHK
VAL  : ui3  ? IDLE : DATA               ; high at mid start bit = glitch
DATA : SBD  ? STOP : DATA  | T1.GO, SB.ARM
STOP : T1P  ? SCHK : STOP
SCHK : ui3  ? OK   : FERR
OK   : -> IDLE             | SB.PUSH
FERR : -> IDLE             | SB.PUSH, MARK   ; byte, then a tagged framing-error word
```

**Idea.** Find the middle of the start bit, then sample every bit centre.

**Walkthrough.**

- E0 is the falling edge on RX. T2 is a one-shot restarted in hardware by every falling edge, so T2P comes half a bit after the **last** falling edge: a glitch that rises and falls again just restarts it.
- `VAL` checks the line is still low at mid start bit; if not, it was noise.
- `DATA` starts T1 and arms SB. T1P now happens at each following bit centre (RLD = 4 compensates the clocks spent in CHK/VAL/DATA), and SB samples on T1P. `SBD` after 8 samples.
- `STOP` waits one more bit time; `SCHK` tests the stop bit. A bad stop bit pushes the byte and then a tagged MARK, so the main core knows exactly which byte failed.

**Checked:** ±2.5 % baud error decodes cleanly, glitches are rejected, sample points land on the bit centre (offset 0 clocks in the model).

### 14.3 SPI controller, mode 0: 5 states

```
.out O0 pin=uo3 mode=pp idle=0 init=AUX aux=CLK1   ; SCK = T1 wave
.out O1 pin=uo4 mode=pp idle=0 init=SA             ; MOSI
.out O2 pin=uo5 mode=pp idle=1                     ; CS_n
.tmr T1 per=9 cmp=4 gate=1                         ; clk/10; burst ends when CNT = 0
.tmr T2 per=4 oneshot=1                            ; CS_n hold
.cnt pre=8 dec=T1P
.shf SA order=msb n=8 ev=T1P
.shf SB order=msb n=8 ev=T1C pin=ui4 stream=1
IDLE : TXNE ? LOAD : IDLE   | O2=1, SB.ARM
LOAD : -> XFER              | SA.LOAD, CNT.LDP
XFER : CNT0 ? NEXT : XFER   | O2=0, T1.GO
NEXT : TXNE ? LOAD : HOLD                           ; back-to-back bytes keep CS_n low
HOLD : T2P  ? IDLE : HOLD   | T2.GO
```

**Idea.** SCK is the T1 wave in burst mode; the counter counts 8 periods and stops T1. MOSI follows SA, which shifts on T1P (SCK falling); SB samples MISO on T1C (SCK rising).

**Waveform** (model, one byte 0xA5 out, target replies 0x3C; one column per clock):

```text
clock    0         1         2         3         4         5         6         7         8         9
CS_n     ‾‾___________________________________________________________________________________________‾‾‾
SCK      ________‾‾‾‾‾_____‾‾‾‾‾_____‾‾‾‾‾_____‾‾‾‾‾_____‾‾‾‾‾_____‾‾‾‾‾_____‾‾‾‾‾_____‾‾‾‾‾_____________
MOSI     __‾‾‾‾‾‾‾‾‾‾‾‾__________‾‾‾‾‾‾‾‾‾‾____________________‾‾‾‾‾‾‾‾‾‾__________‾‾‾‾‾‾‾‾‾‾____________
MISO     ‾‾‾_____________________‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾____________________‾‾‾‾‾‾‾‾‾‾‾‾
state    LXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXNHHHHHHHIIII
```

**Reading it.**

- CS_n falls one clock after XFER is entered (pin action). MOSI's first bit (1) appears from LOAD's `SA.LOAD`, before the first SCK edge.
- SCK: 5 clocks high, 5 low (`per=9 cmp=4`); exactly 8 pulses, then the burst ends because CNT reached 0.
- MOSI changes one clock after each SCK fall (wave vs SA, §3.2), giving 4 clocks of setup before the next rise.
- FIFO B receives 0x3C. HOLD keeps CS_n low for the T2 hold time, then IDLE raises it.

**clk/4 variant.** Change T1 to `per=3 cmp=1`, and sample with T2: `.tmr T2 per=2 rst=OTHERC oneshot=1` and SB `ev=T2P`. T2 restarts on T1C (SCK rising) and its P event comes 3 counts later, which absorbs the round trip of §3.4. MOSI setup is 1 clock (20 ns) at this rate.

### 14.4 SPI target, mode 0: 3 states

```
.out O0 pin=uio2 mode=pp idle=1 init=Z             ; MISO, released while not selected
.evu E0 pin=ui5 edge=fall                          ; CS_n fall
.evu E1 pin=ui5 edge=rise                          ; CS_n rise
.evu E2 pin=ui6 edge=rise                          ; SCK rise: sample MOSI
.evu E3 pin=ui6 edge=fall                          ; SCK fall: next MISO bit
.shf SA order=msb n=8 ev=E3 stream=1 udf=1
.shf SB order=msb n=8 ev=E2 pin=ui7 stream=1
.pre P0 ev=E1 vec=ABORT always=1                   ; CS_n rising aborts from any state
.entry IDLE
ABORT: -> IDLE              | O0=Z, SA.STOP
IDLE : E0 ? XFER : IDLE     | SB.ARM
XFER : -> XFER              | O0=SA, SA.LOAD
```

**Idea.** The controller's clock drives everything: event units on SCK shift SA (MISO) and SB (MOSI) directly, so the program only handles select and deselect.

**Walkthrough.** IDLE clears partial receive bits and waits for CS_n to fall. XFER drives MISO from SA and arms it; from then on every SCK fall shifts the reply and every rise samples MOSI, words streaming both ways. CS_n rising is a preemption that works from any state: it releases MISO and drops a partial reply.

**Speed.** Each SCK edge reaches the program 3 clocks late (§3.4), and the next MISO bit must be on the pin within half an SCK period. That limits mode 0 to about clk/8; the bench runs clk/12.

### 14.5 I2C controller: 15 states

```
.out O0 pin=uio0 mode=od idle=1                    ; SCL: the only pin the program drives
.out O1 pin=uio1 mode=od idle=1 init=SA            ; SDA: always the shifter's current bit
.evu E0 pin=uio0 edge=rise                         ; real SCL rise
.evu E1 pin=uio0 edge=fall                         ; real SCL fall
.tmr T1 per=249                                    ; tLOW, tSU;STA, tHD;STA (5 us)
.tmr T2 per=243 rst=E0                             ; tHIGH, tSU;STO, from the real rise
.cnt pre=9
.shf SA order=msb n=12 ev=E1 udf=1
.shf SB order=msb n=9 ev=E0 pin=uio1
IDLE : TXNE  ? CHK  : IDLE
CHK  : TXTAG ? LDS  : LDN  | SB.ARM                 ; tagged word = START first
LDS  : -> STB              | SA.LOAD, CNT.LDP       ; SA shows 1: SDA released
LDN  : -> LOW              | SA.LOAD, CNT.LDP       ; SA shows b7 while SCL is low
STB  : uio0  ? STC  : STB  | O0=1                   ; release SCL, wait until high
STC  : T1P   ? STD  : STC  | T1.GO                  ; tSU;STA
STD  : T1P   ? STE  : STD  | SA.STEP, T1.GO         ; SDA falls with SCL high = START
STE  : -> LOW              | O0=0, SB.ARM
LOW  : T1P   ? HIGH : LOW  | T1.GO                  ; tLOW
HIGH : T2P   ? FALL : HIGH | O0=1, T2.STOP, CNT.DEC ; tHIGH from the real rise
FALL : CNT0  ? ENDB : LOW  | O0=0
ENDB : T1P   ? EB3  : ENDB | SB.PUSH, T1.GO         ; SA now shows STOP_n
EB3  : SBIT  ? IDLE : STP
STP  : T2P   ? STR  : STP  | O0=1, T2.STOP          ; tSU;STO
STR  : -> IDLE             | SA.STEP                ; SDA rises with SCL high = STOP
```

**Idea.** The program drives only SCL. SDA always shows SA's current bit, and SA shifts on the **real** SCL fall seen at the pin (E1). So SDA can only change after SCL is low on the bus, and the controller never changes both lines in the same clock.

**FIFO A words** (12 bits, MSB first): a tagged START word `1, 0, byte, ACK-to-send, STOP_n` or a plain word `byte, ACK-to-send, STOP_n, 1, 1`. The leading `1, 0` of a START word is the START condition itself: SDA released, then pulled low while SCL is high. ACK-to-send is 1 for writes (release SDA so the target can ACK) and 0/1 for ACK/NACK on reads. STOP_n = 0 asks for a STOP after the byte. FIFO B gets 9 bits: the byte seen on SDA and the ACK bit seen.

**Walkthrough.**

- `CHK` branches on the tag. A START word goes through `STB` (release SCL, wait until it is really high), `STC` (tSU;STA), `STD` (`SA.STEP`: SDA falls with SCL high = START, then tHD;STA).
- The bit loop is `LOW` (tLOW on T1) → `HIGH` (release SCL; T2 is restarted by the real rise E0, so tHIGH is measured from when SCL actually went high, which is how clock stretching is handled) → `FALL` (pull SCL low; its real fall shifts the next bit onto SDA). The counter counts 9 bits (8 data + ACK). SB samples SDA on every real rise.
- `ENDB` pushes the byte + ACK; SA now shows STOP_n. `EB3` decides: STOP_n = 1 → IDLE (SDA released, SCL held low until the next word); STOP_n = 0 → SDA is low, `STP` releases SCL and times tSU;STO, then `STR` (`SA.STEP`) lets SDA rise with SCL high = STOP.

**Checked:** write and repeated-START read with ACK/NACK, a target stretching SCL by 14 µs; no clock changes both lines; SDA moves while SCL is high only for STARTs and STOPs. Timer values alone change the speed: T1 = 69, T2 = 47 runs at 382–394 kHz.

### 14.6 SWD host: 16 states, DISP and drive-enable lanes

```
.out O0 pin=uio2 mode=pp idle=0 init=AUX aux=CLK1        ; SWCLK
.out O1 pin=uio3 mode=pp idle=0 init=SA lane=0 oe=lane    ; SWDIO: value lane 0, drive lane 1
.tmr T1 per=9 cmp=4 gate=1
.cnt dec=T1P
.shf SA order=lsb n=16 lanes=2 ev=T1P stream=1 udf=hold
.shf SB order=lsb n=12 ev=T1C pin=uio3 stream=1
.disp src=FBNEW base=9 width=2                           ; {ACK1, ACK0}
IDLE : TXNE  ? CW   : IDLE
CW   : TXTAG ? RAW  : PKT   | SB.ARM
RAW  : -> RGO              | CNT.LDF
RGO  : -> RUN              | SA.LOAD, T1.GO
AFLT : -> ERR                                             ; 00 FAULT
AOK  : -> RUN                                             ; 01 OK: data phase streams on
AWT  : -> ERR                                             ; 10 WAIT
ANON : -> ERR                                             ; 11 no target
RUN  : CNT0  ? FIN  : RUN
FIN  : -> IDLE             | SB.PUSH
PKT  : -> PGO              | CNT.LDF
PGO  : -> HDR              | SA.LOAD, T1.GO
HDR  : SBD   ? ACK  : HDR
ACK  : -> AFLT             | DISP                        ; 4-way on the ACK bits
ERR  : -> STOP             | T1.STOP, MARK
STOP : -> IDLE             | HALT                        ; main core: soft reset, retry
```

**Idea.** A whole SWD transaction is a stream of (value, drive-enable) pairs prepared by the main core: SA has 2 lanes, SWDIO takes its value from lane 0 and its drive enable from lane 1 (`oe=lane`). Turnaround cycles are simply pairs with drive = 0. The program only counts cycles and checks the ACK.

**Walkthrough.**

- The first FIFO A word is the number of SWCLK cycles (`CNT.LDF`); a tagged count means a raw sequence (line reset, idle cycles) that is just streamed (`RAW → RGO → RUN`).
- For a packet, `PGO` starts SWCLK; SB collects 12 samples (8 request bits echoed, turnaround, 3 ACK bits) and pushes them as one word. `HDR` waits for that word (`SBD` pulses in stream mode).
- `ACK` uses DISP on bits 10:9 of that newest FIFO B word: OK (01) goes to `AOK`, which lets the data phase continue streaming; WAIT, FAULT or no target go to `ERR`, which stops SWCLK, pushes a tagged MARK and halts. The main core sees the halt, soft-resets (which also flushes FIFO A) and retries.
- AFLT…ANON sit at states 4–7 so `ACK : -> AFLT | DISP` is aligned.

**Checked:** line reset, DPIDR read (0x2BA01477 with good parity), a write, a WAIT answered by halt and retry; zero clocks of bus contention.

### 14.7 8080 parallel write: 8 states, taps and patterns

```
.out O0 pin=uo2 mode=pp idle=1                     ; WR_n
.out O1 pin=uo3 mode=pp idle=1                     ; D/C_n
.out O2 pin=uo4 mode=pp idle=1                     ; CS_n
.out O5 mode=pp idle=0                             ; no pad: its drive enable is the bus direction
.tap pins=uio0:8                                   ; uio0..7 <- SA lanes 0..7
.tmr T1 per=4                                      ; 100 ns WR_n phases
.shf SA order=lsb n=8 lanes=8 ev=T1P udf=hold
.pat P1 O1=0 O2=0                                  ; command: D/C_n and CS_n low, same clock
.pat P2 O1=1 O2=0                                  ; data
.pat P3 O1=1 O2=1                                  ; deselect
IDLE : TXNE  ? CHK  : IDLE
CHK  : TXTAG ? CMD  : DAT                          ; tagged word = command byte
CMD  : -> WRL              | PAT1, SA.LOAD
DAT  : -> WRL              | PAT2, SA.LOAD
WRL  : T1P   ? WRH  : WRL  | O0=0, T1.GO
WRH  : T1P   ? NXT  : WRH  | O0=1, T1.GO           ; WR_n rise latches the byte
NXT  : TXNE  ? CHK  : END
END  : -> IDLE             | PAT3
```

**Idea.** The byte goes out on 8 pads at once through SC0's SA taps (8 lanes = one byte per word). Control lines are outputs; patterns switch D/C_n and CS_n in the same clock.

**Walkthrough.** A tagged word is a command byte (`PAT1`: D/C_n = 0, CS_n = 0), an untagged word is data (`PAT2`). `SA.LOAD` puts the byte on the bus; `WRL` drops WR_n for 5 clocks; `WRH` raises it (the display latches on this rising edge) and holds 5 clocks. `NXT` continues with the next word or deselects with `PAT3`. O5 has no pad: its drive enable (driven, `idle=0`) is the bus direction for the taps.

**Checked:** 6 bytes latched with the right D/C_n; D/C_n and CS_n change on the same edge.

### 14.8 NEC IR receive: 8 states, capture and OR-wait

```
.evu E0 pin=ui4 edge=fall                          ; mark starts (receiver output low)
.evu E1 pin=ui4 edge=rise
.evu E2 pin=ui4 edge=both
.tmr T1 per=49                                     ; 1 us tick
.tmr T2 per=37499 psc=1 rst=E2 oneshot=1           ; 12 ms without an edge = end of frame
.cnt inc=T1P                                       ; counts microseconds, saturates
.ext mask=E0,T2P                                   ; next mark OR timeout
IDLE : E0   ? M0   : IDLE
M0   : -> WR               | CNT.LDP, T1.GO
WR   : E1   ? SP   : WR
SP   : -> WF               | CAP, CNT.LDP          ; mark width
WF   : EXT  ? CK   : WF
CK   : ui4  ? END  : MK                            ; line high: it was the timeout
MK   : -> WR               | CAP, CNT.LDP          ; space width
END  : -> IDLE             | MARK
```

**Idea.** Do not decode in the sub-core: measure every mark and space in microseconds and let the main core classify them (leader 9000/4500, bit 0 = 562/562, bit 1 = 562/1687).

**Walkthrough.** T1 is a 1 µs tick and the counter counts it. At each edge the program captures the counter into FIFO B (`CAP`) and restarts it (`CNT.LDP` with preset 0). `WF` waits for whichever comes first: the next mark (E0) or 12 ms of silence (T2, restarted by every edge, with the ÷16 prescaler). `CK` tells them apart by the line level. The frame ends with a tagged MARK word.

**Checked:** leader measured 8999/4500 µs, 32 bits decoded (address 0x04, command 0x45), end marker present.

### 14.9 Other verified programs

| Program | States | What to look at in it |
| --- | --- | --- |
| JTAG | 5 | TMS and TDI are two SA lanes, so the TAP walk is data; TCK count from FIFO A; TDO on T1C |
| USB low-speed TX | 4 | D+/D− as two lanes, J/K/SE0 as data; `udf=hold` avoids SE1 between words; `ALL=Z` releases the bus; 48 MHz clock |
| I2C multi-controller | 24 | `.split 24` with a UART on the partner (`.base 8`); DISP on FIFO A word type; arbitration check after each rise; `ALL=IDLE` on loss |
| Quadrature decoder | 3 | `inc=E0 dec=E1` with qualified events: position counts in hardware; CAP on a mailbox request |

## Appendix A: Configuration register map

Window offsets of sub-core n (0x1000 + 0x80·n). Written only while halted; cleared by rst_n.

| Offset | Register | Fields |
| --- | --- | --- |
| 0x10 | T1_PER | [15:0] |
| 0x11 | T1_CMP | [15:0] |
| 0x12 | T1_CTL | [3:0] RLD, [5:4] PSC (÷1/16/256/4096), [6] RST_EN, [9:7] RST_SEL (0–3 E0–E3, 4 other P, 5 other C), [10] ONESHOT, [11] GATE |
| 0x13 | T1_FRAC | [7:0] |
| 0x14 | T2_PER | [15:0] |
| 0x15 | T2_CMP | [15:0] |
| 0x16 | T2_CTL | as T1_CTL |
| 0x17 | CNT_PRE | [15:0] |
| 0x18 | CNT_CTL | [0] DEC_EN, [3:1] DEC_SEL, [4] INC_EN, [7:5] INC_SEL (0–3 E0–E3, 4 T1P, 5 T2P, 6 SA shift, 7 SB capture), [8] WRAP |
| 0x19 | MATCH_VAL | [15:0] |
| 0x1A | MATCH_MASK | [15:0] |
| 0x1B | SA_CFG | [3:0] N−1, [4] MSB, [6:5] LANES (0:1, 1:2, 2:4, 3:8), [9:7] EV (0 T1P, 1 T1C, 2 T2P, 3 T2C, 4–7 E0–E3), [10] STREAM, [11] SKIP1, [13:12] UDF (0, 1, 2 = hold) |
| 0x1C | SB_CFG | [3:0] N−1, [4] MSB, [6:5] LANES, [9:7] EV, [10] STREAM, [14:11] PIN (0–7 ui0–7, 8–15 uio0–7) |
| 0x1D–0x20 | EVU0–EVU3 | [3:0] PIN, [5:4] MODE (0 level, 1 rise, 2 fall, 3 both), [6] STICKY, [7] QEN, [11:8] QPIN, [12] QLVL |
| 0x21–0x26 | OUT0–OUT5 | [0] IDLE, [1] INV, [4:2] AUX (0 CLK1, 1 CLK2, 2 MANCH, 3 NPART, 4 SBBIT, 5 E0LVL, 6 E1LVL, 7 ZERO), [6:5] INIT (0 IDLE, 1 SA, 2 AUX, 3 Z), [9:7] LANE, [10] OE_LANE |
| 0x27 | EXT_CFG | [9:0] MASK (bit 0 E0, 1 E1, 2 E2, 3 E3, 4 T1P, 5 T2P, 6 MB, 7 SIG, 8 RXFULL, 9 ERR), [11:10] MB_SEL, [14:12] SIG_SEL, [15] STICKY |
| 0x28 | SEQ_CFG | [4:0] ENTRY, [6:5] SPLIT (0: 16, 1: 24, 2: 32; pair masters only), [7] BP_EN, [12:8] BP_STATE, [13] SBIT_SRC (0 SA, 1 SB) |
| 0x29 | DISP_CFG | [1:0] SRC (0 SB, 1 FBNEW, 2 FAHEAD, 3 IN), [5:2] BASE, [6] WIDTH3 |
| 0x2A, 0x2B | PRE0, PRE1 | [0] EN, [3:1] EV (0–3 E0–E3, 4 T1P, 5 T2P, 6 ERR, 7 EXT), [8:4] VECTOR, [9] ALWAYS |
| 0x2C–0x31 | PATO0–PATO5 | Output k's code in each pattern: [2:0] PAT1, [5:3] PAT2, [8:6] PAT3, [11:9] PAT4, [14:12] PAT5 |

Other registers a program's loader or feeder uses:

| Address | Register |
| --- | --- |
| window + 0x00 | CTRL (W): [0] RUN, [1] HALT, [2] STEP, [3] SOFT_RESET, [4] FLUSH_A, [5] FLUSH_B, [6] CLR_ERR |
| window + 0x01 | STATUS (R): [4:0] state, [5] halted, [6] breakpoint hit, [9:7] NTF1–3, [12:10] FA_EMPTY, FB_OVR, FA_OVR |
| window + 0x02 | NTF ack (W): [2:0] |
| window + 0x03 | MAILBOX (RW): [3:0] MB0–3 |
| window + 0x04 / 0x05 | FIFO A push: data word / tagged word (W) |
| window + 0x06 | FIFO B pop (R) |
| window + 0x07 | LEVELS (R): [3:0] FIFO A count, [7:4] FIFO B count, [8] FIFO B head tag |
| window + 0x40–0x5F | Program: row s at 0x40 + 2s (bits 15:0), 0x41 + 2s (bits 31:16) |
| 0x1800 + p | PAD_CFG for pad p (0–6 = uo1–uo7, 7–14 = uio0–uio7): [5:0] SRC, [7:6] MODE (0 push-pull, 1 open-drain, 2 input) |
| 0x1C02 | RUN_MASK: [3:0] start, [7:4] halt |

Pad source codes: 0 none, 1 GPIO, 2 host IRQ, 8 + 6n + k = sub-core n output Ok, 32–39 = SC0 SA taps 0–7, 40–47 = SC2 SA taps 0–7.

## Appendix B: Tool API

**pe.py**

- `Program(src)`: assemble; `.states`, `.labels`, `.words` (state → 32-bit word), `.cfg` (decoded config).
- `Chip(prog)` or `Chip({n: prog, …})`: sub-cores and pin-layer timing; `chip.sc` is the lowest-numbered sub-core, `chip.scs[n]` any of them.
- `chip.step(levels)`: one clock; `levels` = 16 input levels (ui0–7, uio0–7).
- `chip.pads_out()`: `{pad: (value, drive_enable)}` after the last clock.
- `sc.push(data, tag=0)` → False when FIFO A is full; `sc.pop()` → `(data, tag)` or None; `sc.flush(a, b)`; `sc.soft_reset()` (soft reset + run).

**wave.py**

- `run(chip, cycles, host=None, drive=None)` → `Trace`; `host(t, chip)` feeds FIFOs, `drive(t, pads)` returns `{pad: level}`.
- `Trace.write_vcd(path)`, `.runs(name)`, `.edges(name)`, `.values(name)`, `.ascii(names, start, end, step)`, `.fifo_b`.
- Signal names: pads by name (`uo2`, `uio1`), inputs as `in.ui4`, internals as `sc0.state`, `sc0.cnt`, `sc0.t1`, `sc0.sa`, `sc0.sb`, `sc0.fifo_a`, `sc0.O1`.

**image.py**

- `config_words(prog)`, `program_words(prog)`, `pad_words({n: prog})`, `load_script({n: prog})`: the register writes of §8.2.
