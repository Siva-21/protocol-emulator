# sys_ctrl formal testplan

## Part 1 – Scope and references

### Verified

- Block `sys_ctrl` (`pe_sys_ctrl` in the Impl spec): the system controller. It is a
  bus target at 0x1C00–0x1C0F with six registers: ID, SYS_CTRL, RUN_MASK, IRQ,
  DOORBELL and EVENTS. It also holds the shared 12-bit prescaler (÷16, ÷256 and
  ÷4096 ticks), the main core's run flop, the sub-core run and halt strobes, the
  IRQ and doorbell flops, and the combinational WAIT vector. RTL files from
  `src/sys_ctrl/sys_ctrl.f`: `sys_ctrl_psc.sv`, `sys_ctrl_ctrl.sv`,
  `sys_ctrl_rd.sv`, `sys_ctrl.sv` (top module `sys_ctrl`).
- Only at the top-level ports of `sys_ctrl`:
  - clock/reset;
  - the bus target port to sysbus (`req_i`, `dir_i`, `addr_i`, `wdata_i`,
    `wready_o`, `rready_o`, `rdata_o`);
  - the main_ss ports (`mc_run_o`, `mc_halt_i`, `mc_irq_i`, `wait_o`,
    `crc_idle_i`, `bs_valid_i`);
  - the sub-core strobes, ticks and status inputs;
  - the IRQ output to the pin layer.
- Single clock domain `clk` (G-01). No clock gates, no latches, no asynchronous
  inputs (Impl spec §3, §8).
- Behaviour checked:
  - reset values;
  - the bus window: every offset's read data in W+1, writes that are ignored,
    reads with no side effect, and the address and data bits that are tied off;
  - main-core run control, with halt winning over run;
  - the sub-core run and halt strobes, with halt winning;
  - prescaler tick periods and restart;
  - IRQ set, clear and set-wins;
  - the doorbell;
  - the WAIT vector's bit map and bit order.

### Not verified

- Gate-level netlist and X after reset (T10). Timing paths (§10) and area (§9).
- What the neighbours do with the outputs:
  - the sub-core reaction to the strobes and ticks (T4, T9 and S-3 are sub-core
    and sc_pair tests);
  - main-core instruction execution, the WAIT instruction and wake-up (MC-04,
    figure T5 after `wait_o`);
  - the pad mapping of `irq_o` (PL-03).
- The bus decode of 0x1C00–0x1C0F (AS-1, D-BUS-9). It is outside the `sys_ctrl`
  ports. `req_i` is left free with any address here, which is stronger than AS-1
  requires.
- Equality with the reference models `sc_gates.py`, `pe.py` and `mc.py`
  (model comparison, S-5).

### References

| Document | Version / date | Used for |
|---|---|---|
| `docs/Implementation_spec/System_control_implementation_specification_v1.2.pdf` ("Impl spec") | v1.2; cover page 10 Nov 2026, change log 14 Nov 2026 (authoritative for this testplan) | §1.1 A-CHG-3, A-CHG-4, A-CHG-7; §1.2 S-1..S-4c, M-2; §1.3 register behaviour; §2 interface; §2.1 bus target port, accept rule, AS-1; §2.2 requirements on the other blocks; §3 storage; §4 and §5 text (no equations used); §6 state table; §7 cycle timing, T1–T6; §8 clocking and reset; §11 R-1..R-6; §12 T0–T10; §13 D-1..D-6, D-SYS-7..10 |
| `docs/Architecture_spec/PE-1.0-Microarchitecture-Requirements.pdf` ("Requirements") | derived from Architecture 1.0 (27 Oct 2026) | G-01, G-02, §6 system controller registers, SYS-01..SYS-05, MC-04, MC-05, BUS-01, BUS-02, BUS-06, SB-02..SB-04, SC-STS-05 |
| `docs/Architecture_spec/Protocol-Emulator-Architecture-1.0.pdf` ("Architecture") | 1.0, frozen 27 Oct 2026 | §3 system controller, §5.1 WAIT vector, §6.4 system registers, §6.5 bring-up |
| `docs/Integration_spec/Top_level_Integration_Specification_v1.pdf` ("Integration spec") | v1.0, 15 Nov 2026 | §4.1 reset synchroniser (D-TOP-5); `u_sys` connections; D-TOP-3 (D-SYS-7..10 approved); D-TOP-8 (ready outputs left open) |
| `docs/Implementation_spec/Sysbus_Implementation_Specification.pdf` ("Sysbus spec") | v1.0, 15 Nov 2026 | bus protocol, sys_ctrl select 0x1C00–0x1C0F, read data in W+1, D-BUS-9 (closes AS-1) |
| `docs/Implementation_spec/Main_Subsystem_implementation_specification.pdf` ("Main_ss spec") | v1.1, 15 Nov 2026 | §3.4 sys_ctrl signals, D-MC-7, D-MC-8, bs_valid |
| `docs/Implementation_spec/Subcore_Implementation_Specification.pdf` ("Subcore spec") | v1.0, 15 Nov 2026 | §3 run/halt strobes, ticks and status outputs; §4.15 reset values; D-SC-13 |
| `docs/Implementation_spec/Pin_layer_Implementation_Specification.pdf` ("Pin_layer spec") | v1.0, 15 Nov 2026 | §3 irq_i (pad source 2) |
| `verification/formal/fv_sysbus/testplan/sysbus_fv_testplan.md`, `src/fv_sysbus_targets_if.sv` | `main` @ `4de4329` | sys_ctrl interface properties mirrored here (2401, 2402) |
| `verification/formal/fv_subcore/testplan/subcore_fv_testplan.md`, `src/fv_subcore_sys_ctrl_if.sv` | branch `verif/subcore`: uncommitted working copy on `8564e65` when read; committed since in `c7ee18c` (work in progress) | sys_ctrl interface properties mirrored here (3201..3212) |
| `verification/formal/fv_pin_layer/testplan/pin_layer_fv_testplan.md`, `src/fv_pin_layer_sys_ctrl_if.sv` | branch `verif/pin-layer`: uncommitted working copy on `4de4329` when read; now on `main` @ `e3efb84` (#10) | sys_ctrl interface property mirrored here (4501) |
| `docs/WORKFLOWS.md` "Formal with sby", `verification/formal/README.md` | repo | sby flow |
| RTL | commit `e81196776fd45246e4e7feda534a935c4fe9a68a` (2026-11-17, "host_link, sys_ctrl, main_ss RTL 0.1v (#4)") | `src/sys_ctrl/sys_ctrl.f` and the port list of `sys_ctrl` only |

## Part 2 – Verification strategy

- **Black box:** every property is written on the `sys_ctrl` ports only, from the
  specs: Impl spec text, tables and timing figures, requirements and architecture.
  No internal signals, no Impl spec §4 or §5 equations.
- **Impl spec wins:** where the Impl spec v1.2 (with D-TOP-3 and D-BUS-9)
  differs from the requirements or the architecture, the Impl spec is used. Each
  such row says so in Comments.
- **Assume–guarantee:** properties on inputs are assumptions that model sysbus,
  main_ss and the sub-cores; properties on outputs are assertions checked under
  them. The bus inputs, `mc_halt_i`, `mc_irq_i`, `crc_idle_i` and `bs_valid_i` are
  left free (no AS-1, no main-core run rule), which is stronger than the spec needs.
- **Shared interfaces:** the sysbus, sub-core and pin-layer sides mirror the
  sys_ctrl rows of `fv_sysbus`, `fv_subcore` and `fv_pin_layer` with the roles
  swapped. main_ss has no fv testplan yet.
- **Clocking:** one clock, no gating and no latches, so it is a plain sby job as in
  `fv_sysbus` (no multiclock).
- **Prescaler depth:** the first ticks after reset come 16, 256 and 4096 clocks
  after the first clock following reset release. After a restart in W, they come
  in W+17, W+257 and W+4097.
  - The prove task (abc pdr) has no depth limit.
  - Reaching a natural ÷256 tick needs a cover or bmc depth of at least 258
    (1 reset clock + 1 + 256).
  - Reaching a natural ÷4096 tick needs at least 4098 (1 + 1 + 4096), so it goes in
    a separate long cover task.
- **Terms:**
  - W is the clock in which a bus access is accepted: `req_i` = 1 with `rst_n` = 1
    (sys_ctrl never waits). Read data is checked in W+1.
  - The offset is `addr_i[3:0]`.
  - A *restart write* is an accepted SYS_CTRL write (offset 0x1) with
    `wdata_i[2]` = 1.

## Part 3 – Property table

<table border="1" cellpadding="4" style="border-collapse: collapse;">
<thead>
<tr>
<th>S.no</th><th>Signal Name</th><th>Interface</th><th>IO</th><th>Direction</th><th>Signal Description</th><th>Property ID</th><th>Property</th><th>Helper Logic</th><th>Spec Ref</th><th>Manual Review</th><th>Comments</th>
</tr>
</thead>
<tbody>
<tr>
<td>1</td><td><code>clk</code></td><td>Clock/Reset</td><td>Input</td><td>System to Sys_ctrl</td>
<td>1 bit. The only clock (50 MHz); all 30 flops sample on its rising edge. No generated or gated clocks, no latches.</td>
<td>5001</td><td>Assume: clk is the only clock of the block; all state changes on its rising edge.</td><td>None</td><td>G-01, Impl spec §3, §8</td><td></td><td></td>
</tr>
<tr>
<td rowspan="2">2</td><td rowspan="2"><code>rst_n</code></td><td rowspan="2">Clock/Reset</td><td rowspan="2">Input</td><td rowspan="2">System to Sys_ctrl</td>
<td rowspan="2">1 bit, active low. Asserted asynchronously, released synchronously to clk (chip reset synchroniser). Every flop resets to 0: prescaler at 0 and running, no strobes, main core halted, IRQ 0, doorbell 0.</td>
<td>5002</td><td>Assume: rst_n = 0 in the first clock (initial state).</td><td>First-clock flag</td><td>G-02, Impl spec §3, §8</td><td></td><td></td>
</tr>
<tr>
<td>5003</td><td>Assume: after the first clock, rst_n may go to 0 at any clock (also while the prescaler counts or a strobe is out) and returns to 1 only on a clk edge.</td><td>None</td><td>G-02, Impl spec §2, §8, Integration spec §4.1, D-TOP-5</td><td></td><td></td>
</tr>
<tr>
<td>3</td><td><code>req_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Sys_ctrl</td>
<td>1 bit, active high. Select of the sys_ctrl window 0x1C00–0x1C0F. An access is accepted in every clock with req_i = 1 (ready tied 1); a write takes effect at the edge ending that clock (W).</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §2.1 accept rule, AS-1, Sysbus spec §3 port table, D-BUS-9</td><td></td><td>Mirrors 2401 of fv_sysbus (at most one of sys_ctrl, the four sub-cores and the pin layer is selected in a clock). This cannot be expressed at this top, because req_i is one bit and the other targets' selects are not ports here.</td>
</tr>
<tr>
<td>4</td><td><code>dir_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Sys_ctrl</td>
<td>1 bit. 1 = write, 0 = read. Meaningful only while req_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §2.1</td><td></td><td></td>
</tr>
<tr>
<td>5</td><td><code>addr_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Sys_ctrl</td>
<td>16 bits, full bus address (c_addr). Only bits [3:0] are used: 0x0 ID, 0x1 SYS_CTRL, 0x2 RUN_MASK, 0x3 IRQ, 0x4 DOORBELL, 0x5 EVENTS, 0x6–0xF unused. Bits [15:4] are tied off. Meaningful only while req_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §1.3, §2.1, AS-1</td><td></td><td>AS-1 (req_i only with addr_i[15:4] = 0x1C0) is not assumed, so req_i may come with any addr_i[15:4]. 5510 checks that those bits have no effect.</td>
</tr>
<tr>
<td>6</td><td><code>wdata_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Sys_ctrl</td>
<td>16 bits. Write data: SYS_CTRL [0] run main core, [1] halt main core, [2] restart prescaler; RUN_MASK [3:0] run SCn, [7:4] halt SCn; IRQ [0] 1 = clear; DOORBELL [0] stored. Bits [15:8] are tied off; other unused bits are ignored. Meaningful only while req_i = 1 and dir_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §1.3, §2.1</td><td></td><td>R-1 (never set run and halt of one target in one write) is a software rule and is not assumed. Writes with both bits set are checked by 5602 and 5606.</td>
</tr>
<tr>
<td>7</td><td><code>wready_o</code></td><td>Sysbus</td><td>Output</td><td>Sys_ctrl to Sysbus</td>
<td>1 bit. Write ready, tied 1: sys_ctrl never holds the bus.</td>
<td>5101</td><td>Assert: wready_o = 1 in every clock.</td><td>None</td><td>Impl spec §2.1, D-6, BUS-06, T0</td><td></td><td>Not connected anywhere: sysbus has no ready inputs for its bus targets (D-BUS-9), and the top level leaves sys_ctrl's ready outputs open (D-TOP-8).</td>
</tr>
<tr>
<td>8</td><td><code>rready_o</code></td><td>Sysbus</td><td>Output</td><td>Sys_ctrl to Sysbus</td>
<td>1 bit. Read ready, tied 1: sys_ctrl never holds the bus.</td>
<td>5102</td><td>Assert: rready_o = 1 in every clock.</td><td>None</td><td>Impl spec §2.1, D-6, BUS-06, T0</td><td></td><td>Not connected anywhere: sysbus has no ready inputs for its bus targets (D-BUS-9), and the top level leaves sys_ctrl's ready outputs open (D-TOP-8).</td>
</tr>
<tr>
<td rowspan="12">9</td><td rowspan="12"><code>rdata_o</code></td><td rowspan="12">Sysbus</td><td rowspan="12">Output</td><td rowspan="12">Sys_ctrl to Sysbus</td>
<td rowspan="12">16 bits. Read data of an accepted read, valid in the clock after it (W+1): the state at the start of W+1, so it includes every write accepted before the read and none accepted after it. Any value in other clocks (also during reset). Read map: ID 0x5010; SYS_CTRL [0] main core running, [1] main core halted; RUN_MASK [3:0] SCn running, [7:4] SCn halted; IRQ [0]; DOORBELL [0]; EVENTS = WAIT vector; unused bits and offsets 0x6–0xF read 0.</td>
<td>5103</td><td>Assert: in the clock after an accepted read, rdata_o is that read's data.</td><td>Read scoreboard (offset and W+1 flag; expected data by offset from the read map, from the ports in W+1)</td><td>Impl spec §2.1, §5.6 text, §7.1, T6, BUS-02, D-SYS-10, Sysbus spec bus protocol</td><td></td><td>Mirrors 2402 of fv_sysbus. Repetitive: implied by 5501–5507 together. Kept as the mirror row, as in fv_pin_layer (4104) and fv_subcore (3115). D-SYS-10 is "Awaiting owner" in the Impl spec, approved by D-TOP-3 (Integration spec). No reset row: rdata_o is don't-care outside W+1 and is not 0 during reset.</td>
</tr>
<tr>
<td>5501</td><td>Assert: an ID read (offset 0x0) returns 0x5010.</td><td>Read scoreboard</td><td>Impl spec §1.3, M-2, T1</td><td></td><td>Impl spec wins: the Requirements leave the ID value open (O-05); M-2 sets 0x5010.</td>
</tr>
<tr>
<td>5502</td><td>Assert: a SYS_CTRL read (offset 0x1) returns mc_run_o of W+1 in bit 0, its inverse in bit 1, and 0 in bits 15:2.</td><td>Read scoreboard</td><td>Impl spec §1.3, A-CHG-4, §7.4, T3, T5</td><td></td><td>Impl spec wins: Requirements §6 marks SYS_CTRL write-only; A-CHG-4 makes it readable. The reset read 0x0002 follows from 5201.</td>
</tr>
<tr>
<td>5503</td><td>Assert: a RUN_MASK read (offset 0x2) returns, for n = 0–3, NOT sc_halted_i[n] of W+1 in bit n and sc_halted_i[n] of W+1 in bit 4 + n, and 0 in bits 15:8.</td><td>Read scoreboard</td><td>Impl spec §1.3, A-CHG-4, §7.3, R-5, T3</td><td></td><td>Impl spec wins: Requirements §6 marks RUN_MASK write-only; A-CHG-4 makes it readable. Bit order: bit n = SCn (Integration spec u_sys: status inputs {p1, p0}). The reset read 0x00F0 depends on 5311.</td>
</tr>
<tr>
<td>5504</td><td>Assert: an IRQ read (offset 0x3) returns irq_o of W+1 in bit 0 and 0 in bits 15:1.</td><td>Read scoreboard</td><td>Impl spec §1.3, §5.4 text, T6</td><td></td><td></td>
</tr>
<tr>
<td>5505</td><td>Assert: a DOORBELL read (offset 0x4) returns wait_o[12] of W+1 (the doorbell) in bit 0 and 0 in bits 15:1.</td><td>Read scoreboard</td><td>Impl spec §1.3, S-4a, T7</td><td></td><td></td>
</tr>
<tr>
<td>5506</td><td>Assert: an EVENTS read (offset 0x5) returns wait_o of W+1, all 16 bits in the same order (bit 15 = bs_valid_i included).</td><td>Read scoreboard</td><td>Impl spec §1.3, §5.5 text, A-CHG-7, T6, T8</td><td></td><td>Impl spec wins: SYS-05 has bit 15 = 0; A-CHG-7 makes it bs_valid_i.</td>
</tr>
<tr>
<td>5507</td><td>Assert: a read of an unused offset (0x6–0xF) returns 0.</td><td>Read scoreboard</td><td>Impl spec §1.3, T1</td><td></td><td></td>
</tr>
<tr>
<td>5508</td><td>Assert: a write to ID (0x0), EVENTS (0x5) or an unused offset (0x6–0xF) changes nothing: every output, in every later clock, is the same as with no access in W.</td><td>Two-copy check (self-composition: one copy with the write, one with req_i = 0 in W)</td><td>Impl spec §1.3 ("ignored"), T1</td><td></td><td></td>
</tr>
<tr>
<td>5509</td><td>Assert: a read changes nothing: every output except rdata_o, in every later clock, is the same as with no access in W.</td><td>Two-copy check (self-composition: one copy with the read, one with req_i = 0 in W)</td><td>Impl spec §1.3 ("No read has a side effect"), §2.1 accept rule, T0</td><td></td><td></td>
</tr>
<tr>
<td>5510</td><td>Assert: addr_i[15:4] has no effect: two copies that differ only in addr_i[15:4] have the same outputs in every clock.</td><td>Two-copy check (self-composition)</td><td>Impl spec §2.1, T0</td><td></td><td>Stronger than the spec needs, because AS-1 is not assumed (req_i may come with any addr_i[15:4]).</td>
</tr>
<tr>
<td>5511</td><td>Assert: write data bits outside a register's defined field have no effect: SYS_CTRL [15:3], RUN_MASK [15:8], IRQ [15:1], DOORBELL [15:1]. Two copies that differ only in those bits of an accepted write have the same outputs in every clock.</td><td>Two-copy check (self-composition)</td><td>Impl spec §1.3 ("Unused write bits are ignored"), §2.1 (wdata_i[15:8] tied off), T0</td><td></td><td></td>
</tr>
<tr>
<td rowspan="5">10</td><td rowspan="5"><code>mc_run_o</code></td><td rowspan="5">Main_ss</td><td rowspan="5">Output</td><td rowspan="5">Sys_ctrl to main_ss</td>
<td rowspan="5">1 bit, from a flop (mc_run, run polarity). 1 = the main core executes this clock. Set by SYS_CTRL[0]; cleared by SYS_CTRL[1], the HALT instruction (mc_halt_i) and reset; halt wins. 0 after reset.</td>
<td>5201</td><td>Assert: mc_run_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>SYS-01, MC-05, Impl spec §3, §8, D-SYS-9</td><td></td><td>No fv testplan exists for main_ss yet; taken from the Impl spec. D-SYS-9 is "Awaiting owner" in the Impl spec, approved by D-TOP-3.</td>
</tr>
<tr>
<td>5601</td><td>Assert: an accepted SYS_CTRL write with wdata_i[0] = 1 and wdata_i[1] = 0 in W, with mc_halt_i = 0 in W, gives mc_run_o = 1 in W+1.</td><td>None</td><td>MC-05, Impl spec §1.3, §6, §7.4, T3, T5, D-SYS-7</td><td></td><td>D-SYS-7 (no strobe flops, start in W+1) is "Awaiting owner" in the Impl spec, approved by D-TOP-3.</td>
</tr>
<tr>
<td>5602</td><td>Assert: an accepted SYS_CTRL write with wdata_i[1] = 1 in W gives mc_run_o = 0 in W+1, also when wdata_i[0] = 1 (halt wins).</td><td>None</td><td>MC-05, Impl spec §1.3, §6, §7.4, S-2, R-1, T5</td><td></td><td></td>
</tr>
<tr>
<td>5603</td><td>Assert: mc_halt_i = 1 in clock H gives mc_run_o = 0 in H+1, also when a SYS_CTRL write with wdata_i[0] = 1 is accepted in H.</td><td>None</td><td>MC-05, Impl spec §6, §7.4, T3, T5, D-SYS-8</td><td></td><td>D-SYS-8 is "Awaiting owner" in the Impl spec, approved by D-TOP-3. Also checked with mc_halt_i = 1 while mc_run_o = 0, because mc_halt_i is free (see row 11).</td>
</tr>
<tr>
<td>5604</td><td>Assert: mc_run_o changes only in the clock after an accepted SYS_CTRL write with wdata_i[0] or wdata_i[1] = 1, or after mc_halt_i = 1; RUN_MASK, IRQ, DOORBELL and restart-only SYS_CTRL writes do not change it.</td><td>None</td><td>Impl spec §6 state table, §1.3 ("0 bits do nothing"), T3</td><td></td><td></td>
</tr>
<tr>
<td>11</td><td><code>mc_halt_i</code></td><td>Main_ss</td><td>Input</td><td>main_ss to Sys_ctrl</td>
<td>1 bit, active high. A HALT instruction executes in this clock (not in stall clocks, not while mc_run_o = 0). Combinational from the main core, late in the clock.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §2, §2.2, §10, Main_ss spec §3.4</td><td></td><td>The Impl spec §2.2 rule (only in a clock where a HALT executes, never while mc_run_o = 0) is not assumed. This is stronger, and every assert must hold without it.</td>
</tr>
<tr>
<td>12</td><td><code>mc_irq_i</code></td><td>Main_ss</td><td>Input</td><td>main_ss to Sys_ctrl</td>
<td>1 bit, active high. An IRQ instruction executes in this clock (not in stall clocks, not while mc_run_o = 0). Combinational from the main core, late in the clock.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §2, §2.2, §10, Main_ss spec §3.4</td><td></td><td>The Impl spec §2.2 rule (only in a clock where an IRQ executes, never while mc_run_o = 0) is not assumed. This is stronger, but see 5801.</td>
</tr>
<tr>
<td rowspan="2">13</td><td rowspan="2"><code>wait_o</code></td><td rowspan="2">Main_ss</td><td rowspan="2">Output</td><td rowspan="2">Sys_ctrl to main_ss</td>
<td rowspan="2">16 bits, combinational (no flop of its own except the doorbell). WAIT vector: [3:0] FIFO A of SCn has space, [7:4] FIFO B of SCn not empty, [11:8] SCn has a notify flag, [12] doorbell, [13] CRC unit idle, [14] any sub-core halted or with an error flag, [15] bit-stream OUT valid. Bit n of each group = SCn.</td>
<td>5804</td><td>Assert: wait_o[12] (the doorbell) is wdata_i[0] of the last accepted DOORBELL write (offset 0x4), from W+1 of that write; it is 0 from reset until the clock after the first such write.</td><td>Doorbell shadow</td><td>Impl spec §1.3, S-4a, §7.6, T5, T6, T7, R-3</td><td></td><td>Impl spec wins: Requirements §6 and Architecture §6.4 have "set by a host write, cleared by a main-core write"; S-4a makes the doorbell a plain read/write bit from any master.</td>
</tr>
<tr>
<td>5805</td><td>Assert: WAIT vector integrity must be checked (in the same clock: wait_o[3:0] = sc_fa_space_i, wait_o[7:4] = sc_fb_ne_i, wait_o[11:8] = sc_ntf_i, wait_o[13] = crc_idle_i, wait_o[15] = bs_valid_i, bit n of each group = SCn; wait_o[14] = 1 exactly when any bit of sc_halted_i or sc_err_i is 1).</td><td>None</td><td>SYS-05, SB-02, A-CHG-7, S-1, R-2, D-4, Impl spec §5.5 text, T8, Architecture §5.1</td><td></td><td>Impl spec wins: SYS-05 has bit 15 = 0 (A-CHG-7 makes it bs_valid_i), and SC-STS-05 has one combined halted-or-error wire per sub-core (two wires, Impl spec §2.2, D-SC-13).</td>
</tr>
<tr>
<td>14</td><td><code>crc_idle_i</code></td><td>Main_ss</td><td>Input</td><td>main_ss to Sys_ctrl</td>
<td>1 bit. CRC unit idle (busy logic in main_ss). WAIT bit 13.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §2, §5.5, Main_ss spec §3.4</td><td></td><td></td>
</tr>
<tr>
<td>15</td><td><code>bs_valid_i</code></td><td>Main_ss</td><td>Input</td><td>main_ss to Sys_ctrl</td>
<td>1 bit, from the main_ss bit-stream OUT-valid flop. WAIT bit 15.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §2, §5.5, A-CHG-7, Main_ss spec §3.4</td><td></td><td></td>
</tr>
<tr>
<td rowspan="3">16</td><td rowspan="3"><code>sc_run_o</code></td><td rowspan="3">Subcore</td><td rowspan="3">Output</td><td rowspan="3">Sys_ctrl to Subcore</td>
<td rowspan="3">4 bits, from flops, bit n to SCn. RUN_MASK run strobes: one clock (W+1) per RUN_MASK write with run bit n set and halt bit n clear; the sub-core runs from the next edge (W+2). All selected bits pulse in the same clock.</td>
<td>5301</td><td>Assert: sc_run_o[n] and sc_halt_o[n] are not both 1 in one clock (n = 0–3).</td><td>None</td><td>Impl spec §2.2, §5.2 text, S-2</td><td></td><td>Mirrors 3201 of fv_subcore. Repetitive: implied by 5605 and 5606 together. Kept as the mirror row.</td>
</tr>
<tr>
<td>5302</td><td>Assert: sc_run_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §3, §8, T1</td><td></td><td>Mirrors 3202 of fv_subcore. Repetitive: the first-clock part is implied by 5605 (no accepted write while rst_n = 0). Kept as the mirror row.</td>
</tr>
<tr>
<td>5605</td><td>Assert: sc_run_o[n] = 1 exactly in the clock after an accepted RUN_MASK write (offset 0x2) with wdata_i[n] = 1 and wdata_i[4 + n] = 0 (n = 0–3): a one-clock strobe in W+1; SYS_CTRL and other writes raise none.</td><td>None</td><td>SYS-02, SB-03, Impl spec §1.3, §5.2 text, §6, §7.3, T2, T3, D-3</td><td></td><td></td>
</tr>
<tr>
<td rowspan="2">17</td><td rowspan="2"><code>sc_halt_o</code></td><td rowspan="2">Subcore</td><td rowspan="2">Output</td><td rowspan="2">Sys_ctrl to Subcore</td>
<td rowspan="2">4 bits, from flops, bit n to SCn. RUN_MASK halt strobes: one clock (W+1) per RUN_MASK write with halt bit n set; halt wins over run in one write. The sub-core is halted from the next edge.</td>
<td>5303</td><td>Assert: sc_halt_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §3, §8, T1</td><td></td><td>Mirrors 3203 of fv_subcore. Repetitive: the first-clock part is implied by 5606. Kept as the mirror row.</td>
</tr>
<tr>
<td>5606</td><td>Assert: sc_halt_o[n] = 1 exactly in the clock after an accepted RUN_MASK write (offset 0x2) with wdata_i[4 + n] = 1 (n = 0–3), whatever wdata_i[n] is (halt wins).</td><td>None</td><td>SYS-02, SB-03, Impl spec §1.3, §5.2 text, §6, §7.3, S-2, R-1, T3, D-3</td><td></td><td>The opposite priority to the sub-core's CTRL register (RUN wins, SC-WIN-02) is deliberate (Impl spec §6).</td>
</tr>
<tr>
<td rowspan="6">18</td><td rowspan="6"><code>tick_o</code></td><td rowspan="6">Subcore</td><td rowspan="6">Output</td><td rowspan="6">Sys_ctrl to Subcore</td>
<td rowspan="6">3 bits, from flops. One-clock prescaler pulses of one free-running 12-bit counter: [0] ÷16, [1] ÷256, [2] ÷4096 (low 4, 8 or 12 bits all zero). 0 in the first clock after reset (counter 0). A restart write (SYS_CTRL[2]) pulses all three in W+1; the next ticks are in W+17, W+257, W+4097. Never stopped.</td>
<td>5304</td><td>Assert: tick_o[0] = 1 exactly in the clocks 16·k (k ≥ 1) after the first clock after the last reset release or after the last clock with tick_o = 3'b111 (16 clocks = the low 4 bits of the 12-bit counter, 2^4); tick_o = 3'b111 may occur in any clock.</td><td>Tick period counter</td><td>SYS-03, SB-04, Impl spec §5.1 text, §7.2, §8, T1, T2</td><td></td><td>Mirrors 3204 of fv_subcore. The "3'b111 in any clock" part is a gap for an assert; 5702 closes it. Cover depth: the first natural ÷16 tick is 16 clocks after the first clock after reset release (depth 18 with the reset clock).</td>
</tr>
<tr>
<td>5305</td><td>Assert: tick_o[1] = 1 exactly in the clocks 256·k (k ≥ 1) after the first clock after the last reset release or after the last clock with tick_o = 3'b111 (256 = 2^8, the low 8 bits).</td><td>Tick period counter</td><td>SYS-03, SB-04, Impl spec §5.1 text, §7.2, T2</td><td></td><td>Mirrors 3205 of fv_subcore. Cover depth: 258 (1 reset clock + 1 + 256).</td>
</tr>
<tr>
<td>5306</td><td>Assert: tick_o[2] = 1 exactly in the clocks 4096·k (k ≥ 1) after the first clock after the last reset release or after the last clock with tick_o = 3'b111 (4096 = 2^12, all 12 bits).</td><td>Tick period counter</td><td>SYS-03, SB-04, Impl spec §5.1 text, §7.2, T2</td><td></td><td>Mirrors 3206 of fv_subcore. Cover depth: 4098 (1 reset clock + 1 + 4096), in a separate long cover task; the prove task covers it without depth.</td>
</tr>
<tr>
<td>5307</td><td>Assert: tick_o = 0 while rst_n = 0.</td><td>None</td><td>Impl spec §3, §8</td><td></td><td>Mirrors 3207 of fv_subcore.</td>
</tr>
<tr>
<td>5701</td><td>Assert: a restart write accepted in W gives tick_o = 3'b111 in W+1, whatever wdata_i[1:0] is.</td><td>None</td><td>SYS-03, Impl spec §1.3, §7.2, D-2, T1, T2</td><td></td><td></td>
</tr>
<tr>
<td>5702</td><td>Assert: tick_o = 3'b111 only in the clock after a restart write, or in a clock where the ÷4096 tick is due (4096·k clocks as in 5306).</td><td>Tick period counter</td><td>SYS-03, Impl spec §5.1 text, §8 ("Only SYS_CTRL[2] changes its phase"), T2</td><td></td><td>Needed because 5304–5306 allow 3'b111 in any clock (the subcore side treats it as a restart).</td>
</tr>
<tr>
<td>19</td><td><code>sc_fa_space_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Sys_ctrl</td>
<td>4 bits, bit n from SCn, combinational from flops: FIFO A count &lt; depth (4). WAIT bits 3:0.</td>
<td>5308</td><td>Assume: sc_fa_space_i = 4'b1111 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15 (FIFOs empty), §4.14</td><td></td><td>Mirrors 3208 of fv_subcore. Guaranteed by the Subcore spec, so not an over-constraint. No assert here depends on it (5805 and 5506 hold for any value); candidate to drop.</td>
</tr>
<tr>
<td>20</td><td><code>sc_fb_ne_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Sys_ctrl</td>
<td>4 bits, bit n from SCn, combinational from flops: FIFO B not empty. WAIT bits 7:4.</td>
<td>5309</td><td>Assume: sc_fb_ne_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, §4.14</td><td></td><td>Mirrors 3209 of fv_subcore. No assert here depends on it; candidate to drop.</td>
</tr>
<tr>
<td>21</td><td><code>sc_ntf_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Sys_ctrl</td>
<td>4 bits, bit n from SCn, combinational from flops: any of NTF1–NTF3 set. WAIT bits 11:8.</td>
<td>5310</td><td>Assume: sc_ntf_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, §4.14</td><td></td><td>Mirrors 3210 of fv_subcore. No assert here depends on it; candidate to drop.</td>
</tr>
<tr>
<td>22</td><td><code>sc_halted_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Sys_ctrl</td>
<td>4 bits, bit n from SCn, combinational from flops: effective halted state (halted, or a partner held by a 32/0 split). Read back by RUN_MASK; with sc_err_i into WAIT bit 14.</td>
<td>5311</td><td>Assume: sc_halted_i = 4'b1111 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>SYS-01, Subcore spec §4.15, §7</td><td></td><td>Mirrors 3211 of fv_subcore. No assert here depends on it (5503 reads the live value); candidate to drop. The Impl spec §2 calls this input the sub-core's "halted flop"; the Subcore spec drives the effective halted state. R-2 matches the Subcore spec.</td>
</tr>
<tr>
<td>23</td><td><code>sc_err_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Sys_ctrl</td>
<td>4 bits, bit n from SCn, combinational from flops: any of FA_EMPTY, FB_OVR, FA_OVR set. With sc_halted_i into WAIT bit 14.</td>
<td>5312</td><td>Assume: sc_err_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, §4.14, D-SC-13</td><td></td><td>Mirrors 3212 of fv_subcore. No assert here depends on it; candidate to drop.</td>
</tr>
<tr>
<td rowspan="4">24</td><td rowspan="4"><code>irq_o</code></td><td rowspan="4">Pin layer</td><td rowspan="4">Output</td><td rowspan="4">Sys_ctrl to Pin layer</td>
<td rowspan="4">1 bit, from a flop. Host IRQ level, pad source 2 (drive enable 1). Set by the IRQ instruction (mc_irq_i), cleared by a write of 1 to IRQ bit 0 from any master; set wins. 0 after reset.</td>
<td>5401</td><td>Assert: irq_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>SYS-04, Impl spec §3, §8, T1</td><td></td><td>Mirrors 4501 of fv_pin_layer.</td>
</tr>
<tr>
<td>5801</td><td>Assert: mc_irq_i = 1 in clock X, X out of reset (rst_n = 1), gives irq_o = 1 in X+1, also when an IRQ write with wdata_i[0] = 1 is accepted in X (set wins).</td><td>None</td><td>SYS-04, Impl spec §3, §5.4 text, §7.5, §8, S-4c, R-4, T4, T6</td><td></td><td>X restricted to clocks out of reset after the first bmc run: in a reset clock the IRQ flop is held at 0 (Impl spec §3, §8; 5401), so irq_o = 0 in X+1 is correct. Testplan wording gap, not an RTL issue. The earlier concern (set also while mc_run_o = 0, excluded by Impl spec §2.2) did not apply: it proves without a §2.2 assumption on mc_irq_i.</td>
</tr>
<tr>
<td>5802</td><td>Assert: an accepted IRQ write (offset 0x3) with wdata_i[0] = 1 in W, with mc_irq_i = 0 in W, gives irq_o = 0 in W+1.</td><td>None</td><td>Impl spec §1.3, A-CHG-3, §7.5, T4, T6</td><td></td><td>Impl spec wins: Requirements §6 and Architecture §6.4 have "host writes 1 to clear"; A-CHG-3 lets any master clear (no master ID here, so both masters are the same write).</td>
</tr>
<tr>
<td>5803</td><td>Assert: irq_o changes only in the clock after mc_irq_i = 1 or after an accepted IRQ write with wdata_i[0] = 1 (a write of 0 does nothing).</td><td>None</td><td>Impl spec §1.3, §5.4 text, R-4, T6</td><td></td><td></td>
</tr>
</tbody>
</table>
