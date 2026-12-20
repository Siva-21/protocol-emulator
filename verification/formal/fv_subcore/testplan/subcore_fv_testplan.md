# subcore formal testplan

## Part 1 – Scope and references

### Verified

- Block `subcore`: one sub-core of the Protocol Emulator. It runs one 32-bit
  state per clock from a 16-row latch program bank, with 4 event units, timers T1
  and T2, a 16-bit counter, the SA and SB shifters, FIFO A (4 × 17) and FIFO B
  (2 × 17), matcher, EXT, DISP, two preemption entries, six outputs with patterns,
  and SA taps on a pair master. Module `subcore` in `src/sc_pair/subcore.v`, RTL
  files from `src/sc_pair/sc_pair.f` (there is no `src/subcore/` folder; `subcore`
  is the sub-core inside `sc_pair`).
- Two configurations: `IS_MASTER = 1` (pair master, SC0 / SC2) and `IS_MASTER = 0`
  (pair partner, SC1 / SC3), with `FA_DEPTH = 4` and `NPAT = 5` (G-10). Each row
  that applies to one configuration only says so.
- Only at the top-level ports of `subcore`: clock/reset, the bus target port to
  sysbus, the sys_ctrl strobes, ticks and status, the pin-layer inputs and outputs,
  the SIG lines and the pair-crossing ports.
- Single clock domain `clk` (G-01), with latches transparent while `clk` is high
  through clock gates and gated-clock FIFO entries (Impl spec §7).
- Behaviour checked: reset values, the bus window (every offset, read data in W+1,
  halted-only writes, read side effects), run control (RUN, HALT, STEP, breakpoint,
  SOFT_RESET, the 32/0 partner), the sequencer (conditions, preemption, DISP,
  entry-only actions), the datapath (FIFO A and B, event units, EXT, matcher,
  timers, counter, SA, SB), flags and status outputs, the output stage (pin codes,
  patterns, SA and AUX following, NPART, taps), SIG, each side of the pair
  crossing, data integrity from the bus to the pins and from the pins to the bus
  (bit and lane order, tags), and the latency contracts of requirements §12.

### Not verified

- Checks that need both sub-cores of a pair together (a row written through the
  partner's window executed by the master; SIG between two different sub-cores).
  They need an `sc_pair` top and are left to a later job.
- Equality of whole programs with the reference model `sc11.py` / `pe.py`
  (VER-01, VER-03): covered by the co-simulation in `src/README.md`, not here.
- Behaviour the spec leaves undefined: SEQ_CFG.SPLIT = 3, a configuration change
  over a half-shifted SA or SB word, states out of range for the split, SB PIN +
  LANES beyond 16, N not a multiple of LANES (removed by assumptions below).
- Gate-level netlist, X after power-up (V7), latch and clock-gate timing (STA,
  §8.5 of the Impl spec), area.
- The prescaler, the pin-layer input chain and pads, the bus decode and the other
  sub-cores: outside the `subcore` ports, modelled only by the assumptions below.

### References

| Document | Version / date | Used for |
|---|---|---|
| `docs/Implementation_spec/Subcore_Implementation_Specification.pdf` ("Impl spec") | v1.1, 17 Dec 2026 (authoritative for this testplan; v1.0 of 15 Nov 2026 until KAN-33 / KAN-35) | §1 decisions O-02, O-03, O-04, O-11, D-SC-12, D-SC-16..22, D-CG-1; §2 micro-architecture text; §3 interface, port timing, bus window, requirements on neighbours; §4.0 storage and reset values; §4.1 read map and debug layout (register map only); §5 run control; §6 T1–T6; §7 clocking and reset; §8.1 P-1..P-7; §8.2 V1–V9; §8.4 D-SC-1..22. v1.1 adds srst_seen (D-SC-21: q, qoe, taps, tap_oe held at 0 until the first SOFT_RESET) and tap_oe = qoe[5] in the SOFT_RESET clock (D-SC-22) |
| `docs/Architecture_spec/PE-1.0-Microarchitecture-Requirements.pdf` ("Requirements") | derived from Architecture 1.0 (27 Oct 2026) | G-01..G-10, SC-01..SC-STS-05, SC-DBG-01..02, SC-CFG-01..02, SB-01..SB-05, §12 cross-block timing, VER-04, VER-05 |
| `docs/Architecture_spec/Protocol-Emulator-Architecture-1.0.pdf` ("Architecture") | 1.0, frozen 27 Oct 2026 (golden reference for behaviour) | §4.1–§4.11 ISA, execution rules, conditions, pin codes, micro-ops, datapath, outputs, EXT, DISP, elastic store, configuration map; §6.2 window; §6.5 bring-up |
| `docs/Implementation_spec/Sysbus_Implementation_Specification.pdf` ("Sysbus spec") | v1.0, 15 Nov 2026 | bus protocol, sub-core select and read data in W+1, D-BUS-9 |
| `docs/Implementation_spec/System_control_implementation_specification_v1.2.pdf` ("Sys_ctrl spec") | v1.2, 10 Nov 2026 | §2.2 strobes, §5.1 prescaler ticks, §5.2 run/halt strobes |
| `docs/Implementation_spec/Pin_layer_Implementation_Specification.pdf` ("Pin_layer spec") | v1.0, 15 Nov 2026 | §3 IN / IN_R, §4.3 input chain, D-PL-1 |
| `docs/Integration_spec/Top_level_Integration_Specification_v1.pdf` ("Integration spec") | v1.0, 15 Nov 2026 | §3.3 pair wiring, §4 SIG and sideband nets |
| `verification/formal/fv_sysbus/testplan/sysbus_fv_testplan.md` | `main` @ `4de4329` | sub-core interface properties mirrored here (2401, 2403) |
| `docs/WORKFLOWS.md` "Formal with sby", `verification/formal/README.md` | repo | sby flow |
| RTL | commit `e81196776fd45246e4e7feda534a935c4fe9a68a` (2026-11-17, "host_link, sys_ctrl, main_ss RTL 0.1v (#4)") | `src/sc_pair/sc_pair.f` and the port list of `subcore` only |

## Part 2 – Verification strategy

- **Black box:** every property is written on the `subcore` ports only, from the
  specs (Impl spec text and tables, requirements, architecture); no internal
  signals and no Impl spec §4 equations. Where the Impl spec and the architecture
  differ, the Impl spec is used and the architecture stays the reference for behaviour.
- **Assume–guarantee:** properties on inputs are assumptions that model sysbus,
  sys_ctrl, the pin layer, the other sub-cores and the programming rules of
  Impl spec §8.1; properties on outputs are assertions checked under them.
- **Shared interfaces:** the sysbus side mirrors the sub-core rows of
  `fv_sysbus` with the roles swapped. The pair-crossing and SIG inputs mirror the
  outputs of the other `IS_MASTER` configuration in this testplan.
- **Clocking:** sby `multiclock on`, so the latches and gated clocks are modelled
  exactly; inputs change only after a rising `clk` edge.
- **Reference logic from the ports:** shadows of the applied configuration and
  program words, and small models of run control, sequencer, FIFOs, timers,
  counter, shifters and outputs. They are compared at bus reads and at the outputs.
  Each run uses a few symbolic program rows and configuration words so the proof
  can converge.
- **Terms:** W is the clock in which a bus access is accepted (`req_i` = 1; the
  sub-core never waits). *Running* means `halted_o` = 0 or a STEP clock. An *entry
  clock* is the first running clock of a state entered from a different state, by
  preemption, by reset or by SOFT_RESET. *Applied* configuration is the last write
  of each word accepted while halted.

## Part 3 – Property table

<table border="1" cellpadding="4" style="border-collapse: collapse;">
<thead>
<tr>
<th>S.no</th><th>Signal Name</th><th>Interface</th><th>IO</th><th>Direction</th><th>Signal Description</th><th>Property ID</th><th>Property</th><th>Helper Logic</th><th>Spec Ref</th><th>Manual Review</th><th>Comments</th>
</tr>
</thead>
<tbody>
<tr>
<td rowspan="2">1</td><td rowspan="2"><code>clk</code></td><td rowspan="2">Clock/Reset</td><td rowspan="2">Input</td><td rowspan="2">System to Subcore</td>
<td rowspan="2">1 bit. The only clock (50 MHz). Flops sample on its rising edge; configuration and program latches are transparent while it is high through clock gates (pe_icg); FIFO entries are clocked through clock gates (D-CG-1).</td>
<td>3001</td><td>Assume: clk is the only clock of the block; flops change on its rising edge and latches only while it is high.</td><td>None</td><td>G-01, G-06, Impl spec §7, D-CG-1</td><td></td><td>Modelled with sby multiclock on.</td>
</tr>
<tr>
<td>3002</td><td>Assume: every input other than clk and rst_n changes only right after a rising edge of clk (all inputs come from flops or logic in the clk domain).</td><td>None</td><td>G-01, Impl spec §3 port timing, §7</td><td></td><td></td>
</tr>
<tr>
<td rowspan="2">2</td><td rowspan="2"><code>rst_n</code></td><td rowspan="2">Clock/Reset</td><td rowspan="2">Input</td><td rowspan="2">System to Subcore</td>
<td rowspan="2">1 bit, active low. Asserted asynchronously, released synchronously to clk (chip reset synchroniser). Clears every flop and latch: halted, state 0, entry 1, FIFOs empty, configuration and program 0, q = qoe = 0.</td>
<td>3003</td><td>Assume: rst_n = 0 in the first clock (initial state).</td><td>First-clock flag</td><td>G-02, Impl spec §4.15, §7</td><td></td><td></td>
</tr>
<tr>
<td>3004</td><td>Assume: after the first clock, rst_n may go to 0 at any time (also while running or in the middle of a shift) and returns to 1 only right after a rising edge of clk.</td><td>None</td><td>G-02, Impl spec §3 (rst_n synchronised at chip level), Integration spec D-TOP-5</td><td></td><td></td>
</tr>
<tr>
<td>3</td><td><code>req_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Subcore</td>
<td>1 bit, active high. Select of this sub-core's window (0x1000 + 0x80·n). An access is accepted in every clock with req_i = 1 (ready tied 1); its effects land at the edge ending that clock (W).</td>
<td>3101</td><td>None (free input).</td><td>None</td><td>Sysbus spec §3 port table, §4.2, AS-1, Impl spec §3 requirements on neighbours</td><td></td><td>Mirrors 2401 of fv_sysbus (at most one of sys_ctrl, the four sub-cores and the pin layer is selected in a clock). Not expressible at this top: req_i is one bit and the other targets' selects are not ports here.</td>
</tr>
<tr>
<td>4</td><td><code>dir_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Subcore</td>
<td>1 bit. 1 = write, 0 = read. Meaningful only while req_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §3</td><td></td><td></td>
</tr>
<tr>
<td>5</td><td><code>addr_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Subcore</td>
<td>7 bits. Window offset: 0x00 CTRL, 0x01 STATUS, 0x02 NTF ack, 0x03 MAILBOX, 0x04/0x05 FIFO A push (tag 0/1), 0x06 FIFO B pop, 0x07 LEVELS, 0x08–0x0F debug, 0x10–0x31 configuration, 0x40–0x5F program half-rows; others unused. Meaningful only while req_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §3</td><td></td><td></td>
</tr>
<tr>
<td rowspan="10">6</td><td rowspan="10"><code>wdata_i</code></td><td rowspan="10">Sysbus</td><td rowspan="10">Input</td><td rowspan="10">Sysbus to Subcore</td>
<td rowspan="10">16 bits. Write data: CTRL bits, NTF ack bits, mailbox, FIFO A data word, configuration word (Architecture §4.11 layout), program half-row (bits 15:0 at 0x40 + 2s, bits 31:16 at 0x41 + 2s). Meaningful only while req_i = 1 and dir_i = 1. The assumptions on this row constrain the whole accepted write (req_i, dir_i, addr_i, wdata_i) and apply to applied writes only; 3110 also depends on run-time timing.</td>
<td>3102</td><td>Assume: no applied write that changes the SA_CFG value while SA holds a partly shifted word (armed, 0 &lt; bits shifted &lt; N), and no applied write that changes the SB_CFG value while SB holds a partly filled word.</td><td>Config shadow + SA / SB model</td><td>Impl spec §8.1 P-1</td><td></td><td></td>
</tr>
<tr>
<td>3103</td><td>Assume: whenever timer Tk runs, its applied RLD ≤ PER (T1 and T2).</td><td>Config shadow + timer model</td><td>Impl spec §8.1 P-3, D-SC-19</td><td></td><td>Kept as the spec states (P-3, assembler rule). Applied while Tk runs: PER and RLD are separate words, so a halted-time write order is not constrained. Without it the hardware result is still defined (the count runs on and wraps at 2^17 on T1 and 2^16 on T2); candidate to drop.</td>
</tr>
<tr>
<td>3104</td><td>Assume: an applied SA_CFG has N a multiple of LANES (N = SA_CFG[3:0] + 1, LANES = 1, 2, 4 or 8).</td><td>Config shadow</td><td>Architecture §4.6 SA</td><td></td><td></td>
</tr>
<tr>
<td>3105</td><td>Assume: an applied SB_CFG has N a multiple of LANES.</td><td>Config shadow</td><td>Architecture §4.6 SB ("as for SA")</td><td></td><td></td>
</tr>
<tr>
<td>3106</td><td>Assume: an applied SB_CFG has PIN + LANES − 1 ≤ 15.</td><td>Config shadow</td><td>SC-SB-02, Impl spec §8.1 P-5</td><td></td><td></td>
</tr>
<tr>
<td>3107</td><td>Assume: every state the program can reach (ENTRY, BP_STATE, T, F, PRE0/PRE1 VECTOR, DISP results) is in range for the split in use: 0–15 in 16/16; on a master 0–23 in 24/8 and 0–31 in 32/0; on a 24/8 partner 8–15.</td><td>Config shadow + program shadow</td><td>Impl spec §8.1 P-4, SC-PRG-05, Architecture §4.10</td><td></td><td></td>
</tr>
<tr>
<td>3108</td><td>Assume: a state whose micro-ops include DISP is unconditional (T = F) and its T is aligned to 4 (WIDTH3 = 0) or 8 (WIDTH3 = 1).</td><td>Program shadow + config shadow</td><td>Impl spec §8.1 P-4, SC-DSP-02, Architecture §4.9</td><td></td><td>Kept as the spec states. The hardware result without it is defined (next = (C ? T : F) OR field, SC-DSP-02); candidate to drop.</td>
</tr>
<tr>
<td>3109</td><td>Assume: no state has more than one FIFO A consumer among SA.LOAD, SA.SKIP and CNT.LDF.</td><td>Program shadow</td><td>Impl spec §8.1 P-2, O-02</td><td></td><td>Added as the spec states (P-2), not an over-constraint. Can be removed for more robust testing: the behaviour with two consumers is defined (one pop, all read the same head word; O-02, T4), and without 3109 and 3110 the check 3803 covers it. With them, 3803 is reached only for a single consumer.</td>
</tr>
<tr>
<td>3110</td><td>Assume: no SA stream reload happens in a clock in which a CNT.LDF or SA.SKIP fires.</td><td>SA model + sequencer model</td><td>Impl spec §8.1 P-2</td><td></td><td>Added as the spec states (P-2), not an over-constraint. Can be removed for more robust testing, as 3109. Also limits in_i timing when SA.EV = E0–E3.</td>
</tr>
<tr>
<td>3111</td><td>Assume: (IS_MASTER = 1) no applied SEQ_CFG write has SPLIT = 3.</td><td>Config shadow</td><td>Architecture §4.11 (SPLIT codes 16 / 24 / 32), SC-PRG-03</td><td></td><td>SPLIT = 3 is not defined by any spec and is never used, so it is excluded in every task.</td>
</tr>
<tr>
<td>7</td><td><code>wready_o</code></td><td>Sysbus</td><td>Output</td><td>Subcore to Sysbus</td>
<td>1 bit. Write ready, tied 1: the sub-core never waits.</td>
<td>3112</td><td>Assert: wready_o = 1 in every clock.</td><td>None</td><td>Impl spec §3, BUS-06, D-SC-2</td><td></td><td>Not connected anywhere: sysbus has no ready inputs for its bus targets (D-BUS-9), and the top level leaves the sub-cores' ready outputs open (Integration spec §3.3).</td>
</tr>
<tr>
<td>8</td><td><code>rready_o</code></td><td>Sysbus</td><td>Output</td><td>Subcore to Sysbus</td>
<td>1 bit. Read ready, tied 1: the sub-core never waits.</td>
<td>3113</td><td>Assert: rready_o = 1 in every clock.</td><td>None</td><td>Impl spec §3, BUS-06, D-SC-2</td><td></td><td>Not connected anywhere: sysbus has no ready inputs for its bus targets (D-BUS-9), and the top level leaves the sub-cores' ready outputs open (Integration spec §3.3).</td>
</tr>
<tr>
<td rowspan="45">9</td><td rowspan="45"><code>rdata_o</code></td><td rowspan="45">Sysbus</td><td rowspan="45">Output</td><td rowspan="45">Subcore to Sysbus</td>
<td rowspan="45">16 bits, from a flop (xr_q). Read data of an accepted read, valid in the clock after it (W+1); any value in other clocks. Read map: STATUS [4:0] state, [5] halted, [6] breakpoint hit, [9:7] NTF1–3, [12:10] FA_EMPTY, FB_OVR, FA_OVR; MAILBOX [3:0]; FIFO B head data; LEVELS [3:0] FIFO A count, [7:4] FIFO B count, [8] FIFO B head tag; debug 0x08–0x0F; every other offset 0. Reset value 0.</td>
<td>3114</td><td>Assert: rdata_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.0 (xr_q reset), §4.15, §7</td><td></td><td></td>
</tr>
<tr>
<td>3115</td><td>Assert: in the clock after an accepted read, rdata_o is that read's data.</td><td>Read scoreboard (expected data from the models, by offset)</td><td>Impl spec §3 port timing, Sysbus spec bus protocol, BUS-02, D-BUS-9</td><td></td><td>Mirrors 2403 of fv_sysbus.</td>
</tr>
<tr>
<td>3601</td><td>Assert: a read of an unused offset (0x32–0x3F, 0x60–0x7F) or of a write-only offset (0x00, 0x02, 0x04, 0x05, 0x10–0x31, 0x40–0x5F) returns 0.</td><td>Read scoreboard</td><td>SC-WIN-06, Impl spec §3 bus window</td><td></td><td></td>
</tr>
<tr>
<td>3602</td><td>Assert: STATUS read data integrity must be checked (each field equals the modelled value, in the bit order of the read map, unused bits 0).</td><td>Read scoreboard + run-control, sequencer and flag models</td><td>Architecture §6.2, Requirements §10.2, Impl spec §3 bus window</td><td></td><td></td>
</tr>
<tr>
<td>3603</td><td>Assert: a MAILBOX read returns wdata_i[3:0] of the last accepted MAILBOX write (0 after reset) in bits 3:0, and 0 in bits 15:4.</td><td>Mailbox shadow</td><td>Architecture §6.2, SC-STS-04</td><td></td><td></td>
</tr>
<tr>
<td>3604</td><td>Assert: LEVELS read data integrity must be checked (FIFO A count in [3:0], FIFO B count in [7:4], FIFO B head tag in [8], 0 elsewhere).</td><td>FIFO A model + FIFO B model</td><td>Architecture §6.2, Impl spec §3 bus window</td><td></td><td></td>
</tr>
<tr>
<td>3605</td><td>Assert: a read of 0x06 returns the data bits of the FIFO B head word, or 0 if FIFO B is empty.</td><td>FIFO B model</td><td>SC-FB-04, Requirements §10.2, Impl spec §3 bus window</td><td></td><td></td>
</tr>
<tr>
<td>3606</td><td>Assert: debug read data integrity must be checked (0x08 {FIFO A head tag, sticky EXT, sticky[3:0], entry}, 0x09 counter, 0x0A T1 count[15:0], 0x0B T2 count, 0x0C SA shift register, 0x0D SB shift register, 0x0E FIFO A head data (0 if empty), 0x0F event register {ERR, T2C, T2P, T1C, T1P, E3..E0}).</td><td>Read scoreboard + datapath models</td><td>SC-DBG-02, O-04, Impl spec §4.1 read map</td><td></td><td>The layout is the O-04 register map of Impl spec §4.1, used as a map only.</td>
</tr>
<tr>
<td>3607</td><td>Assert: no read changes the sub-core except a read of 0x06 with FIFO B not empty, which pops exactly one word.</td><td>FIFO B model + all models</td><td>SC-DBG-02, SC-FB-04, BUS-05, HL-05</td><td></td><td></td>
</tr>
<tr>
<td>3608</td><td>Assert: a configuration or program write accepted while the sub-core runs is ignored completely (no field of it is applied).</td><td>Config shadow + program shadow</td><td>G-07, SC-WIN-01, SC-CFG-01, O-11, Impl spec §6 T6</td><td></td><td></td>
</tr>
<tr>
<td>3609</td><td>Assert: a configuration or program write accepted while halted acts from W+1 on (1 clock, bus write to latch).</td><td>Config shadow + program shadow</td><td>Requirements §12, Impl spec §3 bus window, §6 T6</td><td></td><td></td>
</tr>
<tr>
<td>3707</td><td>Assert: once set, the breakpoint-hit bit (STATUS[6]) stays 1 until an accepted CTRL write with RUN or STEP = 1 (it is 0 from W+1) or a run_i strobe (it is 0 from the clock after the strobe), unless a breakpoint hit acts in the same clock as that run source, in which case the sub-core stays halted and STATUS[6] stays 1.</td><td>Run-control model</td><td>O-03, SC-DBG-01, D-SC-9, Impl spec §6 T2</td><td></td><td>Same-clock case derived from D-SC-9 (a halt source wins over a run source, 3703) and O-03 (STATUS[6] marks a breakpoint halt); no spec states it directly.</td>
</tr>
<tr>
<td>3712</td><td>Assert: CTRL.SOFT_RESET in W leaves, from W+1: state = ENTRY with entry set, both timers stopped with count 0 and wave 0, SA and SB cleared and disarmed, counter 0, event register, sticky bits and sticky EXT 0, both FIFOs empty.</td><td>All models</td><td>SC-WIN-03, Architecture §6.2, Impl spec §4.15, §6 T6</td><td></td><td></td>
</tr>
<tr>
<td>3713</td><td>Assert: CTRL.SOFT_RESET does not change the error flags, the notify flags, the mailbox or FBNEW.</td><td>Flag models + mailbox shadow + FIFO B model</td><td>SC-WIN-03, SC-FB-03, Impl spec §4.15</td><td></td><td></td>
</tr>
<tr>
<td>3714</td><td>Assert: CTRL.SOFT_RESET, FLUSH_A and FLUSH_B override every other update of their clock W to the items they clear.</td><td>All models</td><td>D-SC-11, SC-WIN-04, Impl spec §4.15</td><td></td><td></td>
</tr>
<tr>
<td>3715</td><td>Assert: next-state integrity must be checked (in each running clock with no preemption, the next state is T if the tested condition C[COND] is true, else F).</td><td>Sequencer model + program shadow</td><td>Architecture §4.1, §4.2, SC-01, SC-SEQ-02</td><td></td><td></td>
</tr>
<tr>
<td>3716</td><td>Assert: condition integrity must be checked (C0–C31 follow the sources of the condition table, from values before the current state's entry actions take effect).</td><td>Sequencer model + datapath models</td><td>Architecture §4.2, §4.3, SC-SEQ-03</td><td></td><td></td>
</tr>
<tr>
<td>3717</td><td>Assert: preemption: when PRE0 hits it wins, else PRE1, else the branch; an entry hits only when enabled, when ALWAYS is set or the state has PE, and when its event is present; the vector state is entered with entry set.</td><td>Sequencer model</td><td>Architecture §4.2, SC-SEQ-02, SC-PRE-01</td><td></td><td></td>
</tr>
<tr>
<td>3718</td><td>Assert: a preemption does not cancel the current clock's actions and does not consume a sticky condition.</td><td>Sequencer model + event model</td><td>SC-PRE-01</td><td></td><td></td>
</tr>
<tr>
<td>3719</td><td>Assert: DISP: in a state whose DISP micro-op fires, the next state is T OR the selected field (source SB, FBNEW, FIFO A head data or IN_R; base bit; width 2 or 3; bits above 15 read 0).</td><td>Sequencer model + datapath models</td><td>Architecture §4.9, SC-DSP-01, SC-DSP-02</td><td></td><td></td>
</tr>
<tr>
<td>3721</td><td>Assert: while halted (no STEP clock), the state and the entry flag hold.</td><td>Run-control model + sequencer model</td><td>SC-02, Impl spec §5 run-control table</td><td></td><td></td>
</tr>
<tr>
<td>3722</td><td>Assert: while halted, the datapath keeps operating on its configuration (timers, armed shifters, counter events, FIFO pops by stream reload, outputs following SA or AUX).</td><td>Datapath models</td><td>SC-02, Architecture §4.2, Impl spec §5</td><td></td><td></td>
</tr>
<tr>
<td>3723</td><td>Assert: (IS_MASTER = 1) in a state 16–23 the instruction executed is p_lo_i, and in a state 24–31 it is p_hi_i; in states 0–15 it is the own row.</td><td>Sequencer model + program shadow</td><td>SC-PRG-03, SC-PRG-05, Architecture §4.10</td><td></td><td></td>
</tr>
<tr>
<td>3724</td><td>Assert: (IS_MASTER = 0) with m_split_i = 24/8, the instruction executed is the own row of states 8–15 (the upper half), whatever own state bit 3 is.</td><td>Sequencer model + program shadow</td><td>SC-PRG-03, Architecture §4.10</td><td></td><td></td>
</tr>
<tr>
<td>3725</td><td>Assert: the two micro-ops of an entry clock act together; on a shared resource the order is SA: LOAD > STOP > STEP; SB: ARM > PUSH > STOP > STEP; CNT: LDP > LDF > LDB > (INC, DEC), also against hardware events.</td><td>Datapath models</td><td>SC-ACT-03, Architecture §4.2</td><td></td><td></td>
</tr>
<tr>
<td>3801</td><td>Assert: FIFO A data integrity must be checked (words pushed at 0x04 / 0x05 reach SA, CNT.LDF, the FIFO A head (debug, DISP, TXNE, TXTAG) in push order, with tag 0 / 1).</td><td>FIFO A model</td><td>SC-FA-01..04, Architecture §4.6</td><td></td><td></td>
</tr>
<tr>
<td>3809</td><td>Assert: FIFO B data integrity must be checked (reads of 0x06 return the words in the order they were written, each with its tag shown in LEVELS[8] before its pop).</td><td>FIFO B model</td><td>SC-FB-01, SC-FB-04</td><td></td><td></td>
</tr>
<tr>
<td>3803</td><td>Assert: FIFO A pops at most one word per clock; when several consumers fire, the order is SA (load or stream reload), then SA.SKIP, then CNT.LDF, and every consumer of that clock reads the same head word.</td><td>FIFO A model + SA model</td><td>O-02, SC-FA-03, Impl spec §6 T4</td><td></td><td>With 3109 and 3110 this is reached only for a single consumer.</td>
</tr>
<tr>
<td>3807</td><td>Assert: a MARK writes a tagged FIFO B word (tag 1) with the current state number in bits 4:0 and 0 in bits 15:5.</td><td>FIFO B model + sequencer model</td><td>SC-FB-02, Architecture §4.5, §6.6</td><td></td><td></td>
</tr>
<tr>
<td>3808</td><td>Assert: a CAP writes an untagged FIFO B word with the counter value of the start of its clock.</td><td>FIFO B model + counter model</td><td>SC-CNT-02, Architecture §4.5</td><td></td><td></td>
</tr>
<tr>
<td>3812</td><td>Assert: event unit k is set for its MODE (level: IN[PIN]; rise, fall or either edge: IN[PIN] against IN_R[PIN]) and, with QEN, only while IN[QPIN] = QLVL.</td><td>Event model</td><td>SC-EVU-01, Architecture §4.6 event units</td><td></td><td></td>
</tr>
<tr>
<td>3813</td><td>Assert: the event register captures E0–E3, T1P, T1C, T2P, T2C and ERR (an error raised in that clock, whether or not its flag was already set) in every clock, running or halted.</td><td>Event model + timer model + flag model</td><td>SC-EVU-02, SC-STS-01</td><td></td><td></td>
</tr>
<tr>
<td>3814</td><td>Assert: sticky bit k is set by event k and cleared by a taken branch that tested C[k] true (in a running clock only) or by CLR.Ek; a clear wins over a set in the same clock.</td><td>Event model + sequencer model</td><td>SC-EVU-03, SC-SEQ-04, D-SC-17, Architecture §4.2</td><td></td><td></td>
</tr>
<tr>
<td>3816</td><td>Assert: sticky EXT is set by the EXT level and cleared by a taken branch that tested EXT true (in a running clock only) or by CLR.EXT; a clear wins.</td><td>Event model + sequencer model</td><td>SC-EXT-02, SC-SEQ-04, D-SC-17</td><td></td><td></td>
</tr>
<tr>
<td>3817</td><td>Assert: MATCH (C12) is true exactly when ((SB XOR MATCH_VAL) AND MATCH_MASK) = 0.</td><td>SB model + config shadow</td><td>SC-MAT-01, Architecture §4.6 matcher</td><td></td><td></td>
</tr>
<tr>
<td>3818</td><td>Assert: a running timer counts from RLD to PER, one step per tick, so a free-running period is PER + 1 ticks; P is set at the end of a period and C at count = CMP.</td><td>Timer model</td><td>SC-TMR-01, Architecture §4.6 timers</td><td></td><td></td>
</tr>
<tr>
<td>3819</td><td>Assert: a timer with PSC = 0 steps every clock, and with PSC = 1, 2, 3 only in clocks with tick_i[0], tick_i[1], tick_i[2].</td><td>Timer model</td><td>SC-TMR-01, SYS-03, Architecture §4.11 T1_CTL</td><td></td><td></td>
</tr>
<tr>
<td>3820</td><td>Assert: Tk.GO or an enabled restart event (E0–E3, the other timer's P or C) loads the count with RLD, starts the timer and sets the wave low; the T1 fraction state is kept.</td><td>Timer model</td><td>SC-TMR-01, Architecture §4.6 timers</td><td></td><td></td>
</tr>
<tr>
<td>3821</td><td>Assert: a timer stops on Tk.STOP, at P when ONESHOT, and when GATE and the counter reaches 0.</td><td>Timer model + counter model</td><td>SC-TMR-01, Architecture §4.6 timers</td><td></td><td></td>
</tr>
<tr>
<td>3823</td><td>Assert: T1 with FRAC ≠ 0 lengthens a period by one tick after each carry of its 8-bit fraction accumulator (average period PER + 1 + FRAC/256 ticks), and its count reaches 0x10000 when PER = 0xFFFF with a carry.</td><td>Timer model</td><td>SC-TMR-03, D-SC-19, Architecture §4.6 timers</td><td></td><td></td>
</tr>
<tr>
<td>3824</td><td>Assert: CNT.LDP loads the preset, CNT.LDF loads the FIFO A head (popped) or, with FIFO A empty, keeps the counter and sets FA_EMPTY, CNT.LDB loads SB.</td><td>Counter model + FIFO A model</td><td>SC-CNT-01, Architecture §4.5</td><td></td><td></td>
</tr>
<tr>
<td>3825</td><td>Assert: the counter decrements or increments by its micro-op or its enabled event (E0–E3, T1P, T2P, SA shift, SB capture), both together cancel, and it wraps or saturates at 0 / 0xFFFF by WRAP.</td><td>Counter model</td><td>SC-CNT-01, Architecture §4.6 counter</td><td></td><td></td>
</tr>
<tr>
<td>3829</td><td>Assert: SB data integrity must be checked (each capture samples IN_R[PIN .. PIN + LANES − 1]; with MSB first new bits enter at the bottom, with LSB first at the top of the N-bit word; complete and partial words are right-aligned).</td><td>SB model</td><td>SC-SB-01, Architecture §4.6 SB</td><td></td><td></td>
</tr>
<tr>
<td>3830</td><td>Assert: SB captures on its event while armed or on SB.STEP; after N bits it sets SBD and disarms, or with STREAM pushes the word to FIFO B and continues.</td><td>SB model + FIFO B model</td><td>SC-SB-01, Architecture §4.6 SB</td><td></td><td></td>
</tr>
<tr>
<td>3831</td><td>Assert: SB.PUSH writes the partial word right-aligned to FIFO B and clears SB (no write if SB is empty); after more than N captures without a push, the bit count stays at N.</td><td>SB model + FIFO B model</td><td>Architecture §4.5, D-SC-16</td><td></td><td></td>
</tr>
<tr>
<td rowspan="1">10</td><td><code>in_i</code></td><td>Pin layer</td><td>Input</td><td>Pin layer to Subcore</td>
<td>16 bits, IN: the filtered pin levels from pin-layer flops, index 0–7 = ui0–7, 8–15 = uio0–7. Used by the event units (current level) and the qualifiers.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>PL-12, Impl spec §3, Pin_layer spec §3</td><td></td><td></td>
</tr>
<tr>
<td>11</td><td><code>in_r_i</code></td><td>Pin layer</td><td>Input</td><td>Pin layer to Subcore</td>
<td>16 bits, IN_R: IN one clock later. Used by the event units (previous level), pin conditions C16–C31, SB samples, DISP source IN and AUX E0LVL / E1LVL.</td>
<td>3301</td><td>Assume: in_r_i = in_i of the previous clock (from the second clock of the trace on, also during reset).</td><td>None</td><td>PL-12, Pin_layer spec §3, §4.3</td><td></td><td></td>
</tr>
<tr>
<td rowspan="16">12</td><td rowspan="16"><code>q_o</code></td><td rowspan="16">Pin layer</td><td rowspan="16">Output</td><td rowspan="16">Subcore to Pin layer</td>
<td rowspan="16">6 bits, flops: value registers of O0–O5 (value XOR INV). Each output follows a fixed value, an SA lane or an AUX source. 0 after reset until the first SOFT_RESET (pads 'none').</td>
<td>3302</td><td>Assert: q_o = 0 from reset until the clock after the first accepted CTRL.SOFT_RESET.</td><td>None</td><td>Impl spec §4.13, §4.15, D-SC-15, D-SC-21, VER-06</td><td></td><td>Failed on RTL e811967 (KAN-35); RTL fixed in 1b2f419 (srst_seen, D-SC-21).</td>
</tr>
<tr>
<td>3720</td><td>Assert: pin actions and micro-ops fire only in entry clocks: once per entry, not while the state waits on itself, not while halted.</td><td>Sequencer model + run-control model</td><td>Architecture §4.2, SC-ACT-01, SC-02</td><td></td><td>Clocks after a change of any OUTk.INV are excluded: a bus write to INV changes q through q_n = val ^ INV without any action (Impl spec §4.13).</td>
</tr>
<tr>
<td>3822</td><td>Assert: timer wave: Tk's wave goes high at its C event and low at its P event and on a restart; AUX CLKk = wave AND NOT (GATE AND counter = 0).</td><td>Timer model + counter model</td><td>Architecture §4.6 timers, SC-TMR-01, SC-TMR-02</td><td></td><td></td>
</tr>
<tr>
<td>3901</td><td>Assert: a state's pin action is on q_o one clock after the state is entered.</td><td>Sequencer model + output model</td><td>G-04, Architecture §2 latency contract, Impl spec §6 T1</td><td></td><td></td>
</tr>
<tr>
<td>3902</td><td>Assert: pin code values: code 1 drives logical 0, 2 drives 1, 4 toggles the logical value, 5 follows the SA lane LANE, 6 follows the AUX source, 7 returns to the initial source with value IDLE; code 3 keeps the value; q = logical value XOR INV.</td><td>Output model</td><td>Architecture §4.4, §4.7, SC-OUT-01, D-SC-21</td><td></td><td>Checked after the first SOFT_RESET: before it q is held at 0 (Impl spec v1.1 §4.13, D-SC-21; covered by 3302). The output model holds q, qoe, taps and tap_oe the same way; mode, v and oe are not held. Code 7 sets v = IDLE for every INIT (Impl spec §4.13), so a later code 3 (VAL) shows IDLE also after INIT = SA or AUX.</td>
</tr>
<tr>
<td>3904</td><td>Assert: OSEL 6 applies the pin code to O0 .. O(min(LANES, 6) − 1) only.</td><td>Output model</td><td>Architecture §4.4, SC-ACT-02</td><td></td><td></td>
</tr>
<tr>
<td>3905</td><td>Assert: OSEL 7: POP 1–5 gives each output its code from pattern PAT1–PAT5 (code 0 leaves it alone), POP 6 releases all six, POP 7 returns all six to idle; all six change on the same edge.</td><td>Output model + config shadow</td><td>Architecture §4.4, SC-ACT-02, SC-OUT-04</td><td></td><td></td>
</tr>
<tr>
<td>3906</td><td>Assert: an output in SA mode changes with its SA lane in every clock (running or halted), on the same edge as the lane.</td><td>Output model + SA model</td><td>SC-OUT-01, Architecture §3 pins per clock</td><td></td><td></td>
</tr>
<tr>
<td>3907</td><td>Assert: AUX source integrity must be checked (CLK1, CLK2, SA lane 0 XOR CLK1, NPART, SB last sample, IN_R[EVU0.PIN], IN_R[EVU1.PIN], 0).</td><td>Output model + timer, SA, SB models</td><td>SC-OUT-02, Architecture §4.7</td><td></td><td></td>
</tr>
<tr>
<td>3908</td><td>Assert: an output with AUX = NPART shows the inverse of the logical value of output k XOR 1 of the same clock, changing on the same edge.</td><td>Output model</td><td>SC-OUT-03, Architecture §4.7, D-SC-20</td><td></td><td>The logical values are q_o XOR the INV of the previous clock: q is loaded with q_n = val ^ INV, so a bus write to INV shows on q one clock later (Impl spec §4.13). Checked after the first SOFT_RESET (q held at 0 before it, D-SC-21). The output model takes NPART in index order k = 0..5 (Impl spec §4.13): output k XOR 1 counts with its final value if k XOR 1 &lt; k, else with its value before NPART, so a pair with both outputs on NPART (D-SC-20) has logical values 1 (even output) and 0 (odd output). 3908 itself excludes that case.</td>
</tr>
<tr>
<td>3910</td><td>Assert: CTRL.SOFT_RESET sets every output to its initial source (IDLE, SA, AUX or Z with value IDLE) from W+1, q_o and qoe_o accordingly.</td><td>Output model</td><td>SC-OUT-06, SC-WIN-03, Impl spec §4.15, §6 T6</td><td></td><td></td>
</tr>
<tr>
<td>3914</td><td>Assert: event latency: a pin change on in_i that is an event of a state waiting on it reaches q_o through that state's successor's pin action 3 clocks later (event register, state, output register).</td><td>Event model + sequencer model + output model</td><td>G-04, Requirements §12, Pin_layer spec §6 T1</td><td></td><td></td>
</tr>
<tr>
<td>3915</td><td>Assert: timer latency: a timer count reaching PER leads to the pin action of the state waiting on its P event on q_o 3 clocks later, and an output following the timer wave changes 2 clocks after the count reaches CMP or PER.</td><td>Timer model + output model</td><td>Requirements §12</td><td></td><td></td>
</tr>
<tr>
<td>3917</td><td>Assert: micro-op latency: an output following SA changes 2 clocks after the clock in which an SA micro-op fires.</td><td>SA model + output model</td><td>Requirements §12</td><td></td><td></td>
</tr>
<tr>
<td>3827</td><td>Assert: SA.LOAD arms SA and loads the FIFO A head if there is one; armed SA shifts on its event (the first event ignored with SKIP1); after N bits it reloads from FIFO A with STREAM, else it empties and disarms; SA.STOP empties and disarms.</td><td>SA model + FIFO A model</td><td>SC-SA-01, Architecture §4.5, §4.6 SA</td><td></td><td></td>
</tr>
<tr>
<td>3828</td><td>Assert: while SA is empty its lanes show the underrun value: 0, 1, or the last lane group (hold); UDF = 3 shows 1.</td><td>SA model</td><td>SC-SA-02, Impl spec §8.1 P-5, Architecture §4.6 SA</td><td></td><td>Checked on q_o (output model) and on tap_o; tap_o after the first SOFT_RESET (taps held at 0 before it, D-SC-21).</td>
</tr>
<tr>
<td rowspan="3">13</td><td rowspan="3"><code>qoe_o</code></td><td rowspan="3">Pin layer</td><td rowspan="3">Output</td><td rowspan="3">Subcore to Pin layer</td>
<td rowspan="3">6 bits, flops: drive-enable registers of O0–O5. 0 after reset until the first SOFT_RESET.</td>
<td>3303</td><td>Assert: qoe_o = 0 from reset until the clock after the first accepted CTRL.SOFT_RESET.</td><td>None</td><td>Impl spec §4.13, §4.15, D-SC-15, D-SC-21, VER-06</td><td></td><td>Failed on RTL e811967 (KAN-35, same gap on qoe); RTL fixed in 1b2f419 (srst_seen, D-SC-21).</td>
</tr>
<tr>
<td>3903</td><td>Assert: pin code drive enables: codes 1, 2, 4, 5 and 6 drive, code 3 releases, code 7 drives unless the initial source is Z.</td><td>Output model</td><td>Architecture §4.4, SC-OUT-01, D-SC-21</td><td></td><td>The driving codes are checked after the first SOFT_RESET: before it qoe is held at 0 (Impl spec v1.1 §4.13, D-SC-21; covered by 3303). Code 5 is checked when the OUTk.OE_LANE bit is 0 in the clock of the code, code 7 unless INIT = SA with OE_LANE = 1 then (code 7 sets mode = INIT): in those cases qoe comes from SA lane LANE + 1, checked by 3909. The configuration of the code's clock counts, whatever the current mode: qoe is registered from it, and a bus write to OUTk in that clock shows one clock later.</td>
</tr>
<tr>
<td>3909</td><td>Assert: an output in SA mode with OE_LANE takes its drive enable from SA lane LANE + 1 in every clock.</td><td>Output model + SA model</td><td>SC-OUT-01, Architecture §4.7, Impl spec §4.8, §4.13</td><td></td><td>With LANE = 7 the drive enable is lane 8 (Impl spec §4.8, j = 0..8): 0 while SA is valid, UDF[0] in underrun unless UDF = hold (then 0). The SA model follows this; it read lane 8 as 0 always before.</td>
</tr>
<tr>
<td rowspan="5">14</td><td rowspan="5"><code>tap_o</code></td><td rowspan="5">Pin layer</td><td rowspan="5">Output</td><td rowspan="5">Subcore to Pin layer</td>
<td rowspan="5">8 bits, flops. On a master (IS_MASTER = 1): SA lanes 0–7 registered with the outputs (pad sources 32–39 / 40–47). On a partner: always 0.</td>
<td>3304</td><td>Assert: (IS_MASTER = 0) tap_o = 0 in every clock.</td><td>None</td><td>D-SC-14, Impl spec §3</td><td></td><td></td>
</tr>
<tr>
<td>3305</td><td>Assert: tap_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §7</td><td></td><td></td>
</tr>
<tr>
<td>3826</td><td>Assert: SA data integrity must be checked (with LSB first, lane j shows word bit j; with MSB first, lane j shows bit N − 1 − j; each shift moves LANES bits; a word shows bits N−1..0 only).</td><td>SA model + FIFO A model</td><td>SC-SA-02, Architecture §4.6 SA</td><td></td><td>Checked on tap_o (all 8 lanes) and q_o; tap_o after the first SOFT_RESET (taps held at 0 before it, D-SC-21).</td>
</tr>
<tr>
<td>3911</td><td>Assert: (IS_MASTER = 1) tap_o[j] = SA lane j (j = 0–7), changing on the same edge as the outputs.</td><td>SA model</td><td>SC-SA-03, SC-OUT-05, Impl spec §4.8</td><td></td><td>The SA model gives lanes j ≥ LANES as 0, also for the hold underrun value (Impl spec §4.8).</td>
</tr>
<tr>
<td>3913</td><td>Assert: (IS_MASTER = 1) CTRL.SOFT_RESET clears tap_o and sets tap_oe_o = (OUT5.INIT ≠ Z), the same value as qoe_o[5], at the edge ending W.</td><td>None</td><td>Impl spec v1.1 §4.15, D-SC-22</td><td></td><td>Changed for KAN-33 (option a): with v1.0 SOFT_RESET cleared tap_oe_o.</td>
</tr>
<tr>
<td rowspan="3">15</td><td rowspan="3"><code>tap_oe_o</code></td><td rowspan="3">Pin layer</td><td rowspan="3">Output</td><td rowspan="3">Subcore to Pin layer</td>
<td rowspan="3">1 bit, flop. On a master: O5's drive enable, registered with the taps. On a partner: always 0.</td>
<td>3306</td><td>Assert: (IS_MASTER = 0) tap_oe_o = 0 in every clock.</td><td>None</td><td>D-SC-14, Impl spec §3</td><td></td><td></td>
</tr>
<tr>
<td>3307</td><td>Assert: tap_oe_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §7</td><td></td><td></td>
</tr>
<tr>
<td>3912</td><td>Assert: (IS_MASTER = 1) tap_oe_o = qoe_o[5] in every clock (registered on the same edge).</td><td>None</td><td>SC-OUT-05, Impl spec §3, §4.15, D-SC-22</td><td></td><td>Failed on RTL e811967 in the clock after SOFT_RESET (spec conflict, KAN-33); resolved by option (a): tap_oe follows qoe[5] in every clock, the SOFT_RESET clock included. RTL fixed in 1b2f419.</td>
</tr>
<tr>
<td rowspan="2">16</td><td rowspan="2"><code>run_i</code></td><td rowspan="2">Sys_ctrl</td><td rowspan="2">Input</td><td rowspan="2">Sys_ctrl to Subcore</td>
<td rowspan="2">1 bit, active high, from a sys_ctrl flop. RUN_MASK run strobe: one clock per RUN_MASK write (W+1 of that write); running from the next edge.</td>
<td>3201</td><td>Assume: run_i and halt_i are not both 1 in one clock.</td><td>None</td><td>Sys_ctrl spec §2.2, §5.2 (halt wins)</td><td></td><td></td>
</tr>
<tr>
<td>3202</td><td>Assume: run_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Sys_ctrl spec §3, §5.2, §8</td><td></td><td></td>
</tr>
<tr>
<td>17</td><td><code>halt_i</code></td><td>Sys_ctrl</td><td>Input</td><td>Sys_ctrl to Subcore</td>
<td>1 bit, active high, from a sys_ctrl flop. RUN_MASK halt strobe: one clock per write; halted from the next edge.</td>
<td>3203</td><td>Assume: halt_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Sys_ctrl spec §3, §5.2, §8</td><td></td><td></td>
</tr>
<tr>
<td rowspan="4">18</td><td rowspan="4"><code>tick_i</code></td><td rowspan="4">Sys_ctrl</td><td rowspan="4">Input</td><td rowspan="4">Sys_ctrl to Subcore</td>
<td rowspan="4">3 bits, from sys_ctrl flops. One-clock prescaler pulses: [0] ÷16, [1] ÷256, [2] ÷4096 of one free-running 12-bit counter; a prescaler restart (SYS_CTRL[2]) pulses all three in one clock. Used by the timers with PSC = 1, 2, 3.</td>
<td>3204</td><td>Assume: tick_i[0] = 1 exactly in the clocks 16·k (k ≥ 1) after the last reset release or the last clock with tick_i = 3'b111 (16 clocks = the low 4 bits of the 12-bit counter, 2^4); tick_i = 3'b111 may occur in any clock (restart).</td><td>Tick period counter</td><td>SYS-03, Sys_ctrl spec §5.1, §7.2</td><td></td><td></td>
</tr>
<tr>
<td>3205</td><td>Assume: tick_i[1] = 1 exactly in the clocks 256·k (k ≥ 1) after the last reset release or the last clock with tick_i = 3'b111 (256 = 2^8, the low 8 bits).</td><td>Tick period counter</td><td>SYS-03, Sys_ctrl spec §5.1, §7.2</td><td></td><td></td>
</tr>
<tr>
<td>3206</td><td>Assume: tick_i[2] = 1 exactly in the clocks 4096·k (k ≥ 1) after the last reset release or the last clock with tick_i = 3'b111 (4096 = 2^12, all 12 bits).</td><td>Tick period counter</td><td>SYS-03, Sys_ctrl spec §5.1, §7.2</td><td></td><td></td>
</tr>
<tr>
<td>3207</td><td>Assume: tick_i = 0 while rst_n = 0.</td><td>None</td><td>Sys_ctrl spec §5.1, §8</td><td></td><td></td>
</tr>
<tr>
<td rowspan="5">19</td><td rowspan="5"><code>fa_space_o</code></td><td rowspan="5">Sys_ctrl</td><td rowspan="5">Output</td><td rowspan="5">Subcore to Sys_ctrl</td>
<td rowspan="5">1 bit, combinational from flops. FIFO A count &lt; FA_DEPTH (4). WAIT bit n.</td>
<td>3208</td><td>Assert: fa_space_o = 1 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15 (FIFOs empty), §4.14</td><td></td><td></td>
</tr>
<tr>
<td>3617</td><td>Assert: fa_space_o = 1 exactly when the FIFO A count is below 4.</td><td>FIFO A model</td><td>SYS-05, SB-02, Impl spec §3</td><td></td><td></td>
</tr>
<tr>
<td>3802</td><td>Assert: a FIFO A push accepted when the count is 4 at the start of W is dropped and sets FA_OVR, also if a pop happens in W.</td><td>FIFO A model</td><td>SC-FA-02, SC-FA-05, Architecture §4.6 errors</td><td></td><td></td>
</tr>
<tr>
<td>3804</td><td>Assert: a bus push and a pop in the same clock both take effect on the FIFO A count.</td><td>FIFO A model</td><td>SC-FA-05</td><td></td><td></td>
</tr>
<tr>
<td>3805</td><td>Assert: CTRL.FLUSH_A empties FIFO A at the edge ending W, also while running, and changes nothing else.</td><td>FIFO A model</td><td>SC-WIN-04, D-SC-11</td><td></td><td></td>
</tr>
<tr>
<td rowspan="5">20</td><td rowspan="5"><code>fb_ne_o</code></td><td rowspan="5">Sys_ctrl</td><td rowspan="5">Output</td><td rowspan="5">Subcore to Sys_ctrl</td>
<td rowspan="5">1 bit, combinational from flops. FIFO B not empty. WAIT bit 4 + n.</td>
<td>3209</td><td>Assert: fb_ne_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §4.14</td><td></td><td></td>
</tr>
<tr>
<td>3618</td><td>Assert: fb_ne_o = 1 exactly when the FIFO B count is not 0.</td><td>FIFO B model</td><td>SYS-05, SB-02, Impl spec §3</td><td></td><td></td>
</tr>
<tr>
<td>3806</td><td>Assert: FIFO B writers of one clock are taken in the order SB word, MARK, CAP, each accepted while a slot is free; each one not accepted is dropped and sets FB_OVR.</td><td>FIFO B model</td><td>SC-FB-02, Architecture §4.6, Impl spec §6 T5</td><td></td><td></td>
</tr>
<tr>
<td>3810</td><td>Assert: FBNEW holds the data of the newest word written to FIFO B by any writer, and is not changed by a pop, FLUSH_B or SOFT_RESET.</td><td>FIFO B model</td><td>SC-FB-03, D-SC-4, Impl spec §6 T5</td><td></td><td>Observed through DISP source FBNEW.</td>
</tr>
<tr>
<td>3811</td><td>Assert: CTRL.FLUSH_B empties FIFO B at the edge ending W, also while running, and changes nothing else.</td><td>FIFO B model</td><td>SC-WIN-04, D-SC-11, Impl spec §6 T5</td><td></td><td></td>
</tr>
<tr>
<td rowspan="4">21</td><td rowspan="4"><code>ntf_o</code></td><td rowspan="4">Sys_ctrl</td><td rowspan="4">Output</td><td rowspan="4">Subcore to Sys_ctrl</td>
<td rowspan="4">1 bit, combinational from flops. Any of NTF1–NTF3 set. WAIT bit 8 + n.</td>
<td>3210</td><td>Assert: ntf_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §4.14</td><td></td><td></td>
</tr>
<tr>
<td>3612</td><td>Assert: NTFk is set by the NTFk micro-op and cleared only by an accepted NTF ack write with bit k − 1 = 1 (k = 1–3).</td><td>Flag model</td><td>SC-STS-02, Architecture §6.2</td><td></td><td></td>
</tr>
<tr>
<td>3613</td><td>Assert: an NTFk set in the same clock as its ack leaves NTFk set.</td><td>Flag model</td><td>D-SC-12</td><td></td><td></td>
</tr>
<tr>
<td>3614</td><td>Assert: ntf_o = 1 exactly when any of NTF1–NTF3 is set.</td><td>Flag model</td><td>SC-STS-05, SYS-05, Impl spec §4.14</td><td></td><td></td>
</tr>
<tr>
<td rowspan="11">22</td><td rowspan="11"><code>halted_o</code></td><td rowspan="11">Sys_ctrl</td><td rowspan="11">Output</td><td rowspan="11">Subcore to Sys_ctrl</td>
<td rowspan="11">1 bit, combinational from flops. Effective halted state (halted, or a partner held by a 32/0 split). 1 after reset. Also STATUS[5].</td>
<td>3211</td><td>Assert: halted_o = 1 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>G-02, Impl spec §4.15, §7</td><td></td><td></td>
</tr>
<tr>
<td>3701</td><td>Assert: a run (run_i, or an accepted CTRL write with RUN = 1) while halted makes the sub-core run from the next clock.</td><td>Run-control model</td><td>SYS-02, Sys_ctrl spec §7.3, Impl spec §3 port timing, §6 T1</td><td></td><td></td>
</tr>
<tr>
<td>3702</td><td>Assert: a halt (halt_i, or an accepted CTRL write with HALT = 1 and RUN = 0) makes the sub-core halted from the next clock.</td><td>Run-control model</td><td>SC-SEQ-05, Impl spec §3 port timing, §6 T1</td><td></td><td></td>
</tr>
<tr>
<td>3703</td><td>Assert: when a halt source and a run source act in the same clock, the sub-core is halted from the next clock (halt sources: halt_i, CTRL.HALT alone, HALT micro-op, breakpoint).</td><td>Run-control model</td><td>D-SC-9, S-2</td><td></td><td></td>
</tr>
<tr>
<td>3704</td><td>Assert: a CTRL write with both HALT and RUN set runs the sub-core (RUN acts after HALT within one write).</td><td>Run-control model</td><td>SC-WIN-02, D-SC-9</td><td></td><td></td>
</tr>
<tr>
<td>3705</td><td>Assert: the HALT micro-op halts the sub-core from the next clock, and the state update of its clock still happens.</td><td>Run-control model + sequencer model</td><td>SC-SEQ-05, Architecture §4.5</td><td></td><td></td>
</tr>
<tr>
<td>3706</td><td>Assert: with BP_EN, entering BP_STATE halts the sub-core in BP_STATE with entry set, before its actions fire, and sets STATUS[6].</td><td>Run-control model + sequencer model</td><td>O-03, SC-SEQ-06, Impl spec §5, §6 T2</td><td></td><td></td>
</tr>
<tr>
<td>3708</td><td>Assert: a CTRL write with STEP = 1 while halted runs exactly one sequencer clock, in W+1, entry actions included, and the sub-core is halted again after it.</td><td>Run-control model + sequencer model</td><td>SC-WIN-05, D-SC-10, Impl spec §6 T2</td><td></td><td></td>
</tr>
<tr>
<td>3709</td><td>Assert: a CTRL write with STEP = 1 while running has no effect.</td><td>Run-control model</td><td>SC-WIN-05</td><td></td><td></td>
</tr>
<tr>
<td>3710</td><td>Assert: (IS_MASTER = 0) while m_split_i = 32/0, the sub-core is halted and ignores run_i, CTRL.RUN and CTRL.STEP.</td><td>Run-control model</td><td>D-SC-8, S-3, SC-PRG-03</td><td></td><td></td>
</tr>
<tr>
<td>3711</td><td>Assert: CTRL.SOFT_RESET does not change the halted state.</td><td>Run-control model</td><td>D-SC-18, SC-WIN-03, Impl spec §6 T6</td><td></td><td></td>
</tr>
<tr>
<td rowspan="3">23</td><td rowspan="3"><code>err_o</code></td><td rowspan="3">Sys_ctrl</td><td rowspan="3">Output</td><td rowspan="3">Subcore to Sys_ctrl</td>
<td rowspan="3">1 bit, combinational from flops. Any of FA_EMPTY, FB_OVR, FA_OVR set. With halted_o into WAIT bit 14.</td>
<td>3212</td><td>Assert: err_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §4.14</td><td></td><td></td>
</tr>
<tr>
<td>3615</td><td>Assert: an error flag is cleared only by an accepted CTRL write with CLR_ERR = 1, and a flag set in the same clock stays set.</td><td>Flag model</td><td>SC-STS-01, D-SC-12</td><td></td><td></td>
</tr>
<tr>
<td>3616</td><td>Assert: err_o = 1 exactly when any of FA_EMPTY, FB_OVR, FA_OVR is set.</td><td>Flag model</td><td>D-SC-13, Impl spec §4.14</td><td></td><td></td>
</tr>
<tr>
<td rowspan="2">24</td><td rowspan="2"><code>sig_i</code></td><td rowspan="2">Subcore</td><td rowspan="2">Input</td><td rowspan="2">Subcore to Subcore</td>
<td rowspan="2">8 bits, {sig_o of SC3, SC2, SC1, SC0}, wired straight from the four sub-cores' SIG flops (this sub-core's own lines included), no extra register. Read by EXT (SIG[SIG_SEL]).</td>
<td>3401</td><td>Assume: for one fixed sub-core number n (0–3, even when IS_MASTER = 1, odd when IS_MASTER = 0), sig_i[2n+1:2n] = sig_o in every clock.</td><td>Symbolic sub-core number</td><td>SB-01, SC-STS-03, Integration spec §4 SIG</td><td></td><td></td>
</tr>
<tr>
<td>3402</td><td>Assume: sig_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, Integration spec §4 SIG</td><td></td><td>Mirrors 3403 (the other sub-cores).</td>
</tr>
<tr>
<td rowspan="4">25</td><td rowspan="4"><code>sig_o</code></td><td rowspan="4">Subcore</td><td rowspan="4">Output</td><td rowspan="4">Subcore to Subcore</td>
<td rowspan="4">2 bits, flops. SIG lines 2n and 2n + 1 of this sub-core: one-clock pulses from the SIG0 / SIG1 micro-ops. Cleared by reset and SOFT_RESET.</td>
<td>3403</td><td>Assert: sig_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §7</td><td></td><td></td>
</tr>
<tr>
<td>3832</td><td>Assert: sig_o[j] = 1 exactly in the clock after a clock in which the SIGj micro-op fires (j = 0, 1), else 0.</td><td>Sequencer model</td><td>SC-STS-03, SB-01, Architecture §4.5</td><td></td><td></td>
</tr>
<tr>
<td>3815</td><td>Assert: EXT level = OR of the MASK-enabled sources {E0–E3, T1P, T2P, MAILBOX[MB_SEL], sig_i[SIG_SEL], RXFULL, any error flag}.</td><td>Event model + flag model + FIFO B model + mailbox shadow</td><td>SC-EXT-01, Architecture §4.8</td><td></td><td></td>
</tr>
<tr>
<td>3916</td><td>Assert: SIG latency: a SIG micro-op of one state changes the state of a state waiting on that SIG line through EXT 2 clocks later.</td><td>Sequencer model</td><td>Requirements §12, Integration spec §6 T3</td><td></td><td>Checked on the sub-core's own lines (3401).</td>
</tr>
<tr>
<td>26</td><td><code>p_lo_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Subcore</td>
<td>32 bits. (IS_MASTER = 1) the partner's rows 0–7, 8:1 selected for the master's states 16–23; latch read data inside the master's next-state loop. (IS_MASTER = 0) unused, tied 0.</td>
<td>3501</td><td>Assume: (IS_MASTER = 1) p_lo_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §7</td><td></td><td>Mirrors 3513 (IS_MASTER = 0). IS_MASTER = 0: unused input, no property.</td>
</tr>
<tr>
<td>27</td><td><code>p_hi_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Subcore</td>
<td>32 bits. (IS_MASTER = 1) the partner's rows 8–15, 8:1 selected for the master's states 24–31. (IS_MASTER = 0) unused, tied 0.</td>
<td>3502</td><td>Assume: (IS_MASTER = 1) p_hi_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15, §7</td><td></td><td>Mirrors 3514 (IS_MASTER = 0). IS_MASTER = 0: unused input, no property.</td>
</tr>
<tr>
<td rowspan="3">28</td><td rowspan="3"><code>split_o</code></td><td rowspan="3">Subcore</td><td rowspan="3">Output</td><td rowspan="3">Subcore to Subcore</td>
<td rowspan="3">2 bits, configuration latch. (IS_MASTER = 1) SEQ_CFG.SPLIT: 0 = 16/16, 1 = 24/8, 2 = 32/0. (IS_MASTER = 0) not connected.</td>
<td>3503</td><td>Assert: (IS_MASTER = 1) split_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>SC-CFG-01, Impl spec §4.15</td><td></td><td>IS_MASTER = 0: not connected, no property.</td>
</tr>
<tr>
<td>3504</td><td>Assert: (IS_MASTER = 1) split_o changes only in a clock that follows a clock with mheff_o = 1.</td><td>None</td><td>G-07, SC-WIN-01, O-11, Impl spec §3 port timing</td><td></td><td></td>
</tr>
<tr>
<td>3611</td><td>Assert: (IS_MASTER = 1) split_o = the SPLIT field of the last applied SEQ_CFG write.</td><td>Config shadow</td><td>Architecture §4.10, §4.11, SC-PRG-03</td><td></td><td></td>
</tr>
<tr>
<td rowspan="2">29</td><td rowspan="2"><code>mstate_o</code></td><td rowspan="2">Subcore</td><td rowspan="2">Output</td><td rowspan="2">Subcore to Subcore</td>
<td rowspan="2">3 bits, state flop. (IS_MASTER = 1) state[2:0], the partner's row select in 24/8 and 32/0. (IS_MASTER = 0) not connected.</td>
<td>3505</td><td>Assert: (IS_MASTER = 1) mstate_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15</td><td></td><td>IS_MASTER = 0: not connected, no property.</td>
</tr>
<tr>
<td>3619</td><td>Assert: (IS_MASTER = 1) mstate_o = bits 2:0 of the state (STATUS[2:0]).</td><td>Sequencer model</td><td>Impl spec §3 port table, Architecture §4.10</td><td></td><td></td>
</tr>
<tr>
<td rowspan="2">30</td><td rowspan="2"><code>mheff_o</code></td><td rowspan="2">Subcore</td><td rowspan="2">Output</td><td rowspan="2">Subcore to Subcore</td>
<td rowspan="2">1 bit. (IS_MASTER = 1) the master's effective halted state, for the lent-row write rule of the partner. (IS_MASTER = 0) not connected.</td>
<td>3506</td><td>Assert: (IS_MASTER = 1) mheff_o = 1 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15</td><td></td><td>IS_MASTER = 0: not connected, no property.</td>
</tr>
<tr>
<td>3507</td><td>Assert: (IS_MASTER = 1) mheff_o = halted_o in every clock.</td><td>None</td><td>Impl spec §3 port table (halted_eff), D-SC-13</td><td></td><td></td>
</tr>
<tr>
<td rowspan="4">31</td><td rowspan="4"><code>m_split_i</code></td><td rowspan="4">Subcore</td><td rowspan="4">Input</td><td rowspan="4">Subcore to Subcore</td>
<td rowspan="4">2 bits. (IS_MASTER = 0) the master's SEQ_CFG.SPLIT. (IS_MASTER = 1) unused, tied 0.</td>
<td>3508</td><td>Assume: (IS_MASTER = 0) m_split_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>SC-CFG-01, Impl spec §4.15</td><td></td><td>Mirrors 3503 (IS_MASTER = 1). IS_MASTER = 1: unused input, no property.</td>
</tr>
<tr>
<td>3509</td><td>Assume: (IS_MASTER = 0) m_split_i changes only in a clock that follows a clock with m_heff_i = 1.</td><td>None</td><td>G-07, SC-WIN-01, O-11</td><td></td><td>Mirrors 3504 (IS_MASTER = 1).</td>
</tr>
<tr>
<td>3510</td><td>Assume: (IS_MASTER = 0) m_split_i ≠ 3.</td><td>None</td><td>Architecture §4.11, SC-PRG-03</td><td></td><td>Mirrors 3111 (IS_MASTER = 1). SPLIT = 3 is not defined by any spec and is never used, so it is excluded in every task.</td>
</tr>
<tr>
<td>3515</td><td>Assume: (IS_MASTER = 0) m_split_i changes only in a clock that follows a clock with req_i = 0 (this partner not accessed).</td><td>None</td><td>SC-PRG-03; sc_pair: m_split_i is the master's SEQ_CFG.SPLIT register, master and partner share addr_i / wdata_i, req_i is one-hot</td><td></td><td>Added for KAN-38. A change of m_split_i needs a SEQ_CFG write to the master in the clock before, so the bus is not on this partner then. Without it, a STEP armed in the partner and the start of 32/0 met in one clock, which the chip cannot do. Uses req_i (sysbus) and m_split_i (pair): coded in fv_subcore_e2e.sv. To be proved as an assert on sc_pair.</td>
</tr>
<tr>
<td>32</td><td><code>m_state_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Subcore</td>
<td>3 bits. (IS_MASTER = 0) the master's state[2:0], the select of the lent rows. (IS_MASTER = 1) unused, tied 0.</td>
<td>3511</td><td>Assume: (IS_MASTER = 0) m_state_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15</td><td></td><td>Mirrors 3505 (IS_MASTER = 1). IS_MASTER = 1: unused input, no property.</td>
</tr>
<tr>
<td>33</td><td><code>m_heff_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Subcore</td>
<td>1 bit. (IS_MASTER = 0) the master's effective halted state. (IS_MASTER = 1) unused, tied 0.</td>
<td>3512</td><td>Assume: (IS_MASTER = 0) m_heff_i = 1 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.15</td><td></td><td>Mirrors 3506 (IS_MASTER = 1). IS_MASTER = 1: unused input, no property.</td>
</tr>
<tr>
<td rowspan="4">34</td><td rowspan="4"><code>lo_o</code></td><td rowspan="4">Subcore</td><td rowspan="4">Output</td><td rowspan="4">Subcore to Subcore</td>
<td rowspan="4">32 bits, latch-mux read data. (IS_MASTER = 0) one of the own rows 0–7, read by the master in states 16–23. (IS_MASTER = 1) not connected.</td>
<td>3513</td><td>Assert: (IS_MASTER = 0) lo_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>SC-CFG-01, Impl spec §4.15</td><td></td><td>IS_MASTER = 1: not connected, no property.</td>
</tr>
<tr>
<td>3610</td><td>Assert: (IS_MASTER = 0) a program write to a lent row (rows 0–7 with m_split_i = 24/8, any row with 32/0) is applied only if m_heff_i = 1 in W as well.</td><td>Program shadow</td><td>SC-WIN-01, Architecture §4.10 loading</td><td></td><td></td>
</tr>
<tr>
<td>3726</td><td>Assert: (IS_MASTER = 0) lo_o = own row (state[2:0]) with m_split_i = 16/16, and own row m_state_i with m_split_i = 24/8 or 32/0.</td><td>Program shadow + sequencer model</td><td>SC-PRG-03, SC-PRG-04, Architecture §4.10</td><td></td><td></td>
</tr>
<tr>
<td>3728</td><td>Assert: (IS_MASTER = 0) a program row write applied in W shows on lo_o / hi_o from W+1 when that row is selected.</td><td>Program shadow</td><td>Requirements §12, Impl spec §3 bus window</td><td></td><td></td>
</tr>
<tr>
<td rowspan="2">35</td><td rowspan="2"><code>hi_o</code></td><td rowspan="2">Subcore</td><td rowspan="2">Output</td><td rowspan="2">Subcore to Subcore</td>
<td rowspan="2">32 bits, latch-mux read data. (IS_MASTER = 0) one of the own rows 8–15, read by the master in states 24–31. (IS_MASTER = 1) not connected.</td>
<td>3514</td><td>Assert: (IS_MASTER = 0) hi_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>SC-CFG-01, Impl spec §4.15</td><td></td><td>IS_MASTER = 1: not connected, no property.</td>
</tr>
<tr>
<td>3727</td><td>Assert: (IS_MASTER = 0) hi_o = own row 8 + state[2:0] with m_split_i = 16/16 or 24/8, and own row 8 + m_state_i with m_split_i = 32/0.</td><td>Program shadow + sequencer model</td><td>SC-PRG-03, SC-PRG-04, Architecture §4.10</td><td></td><td></td>
</tr>
</tbody>
</table>
