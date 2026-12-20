# pin_layer formal testplan

## Part 1 – Scope and references

### Verified

- Block `pin_layer`: maps 43 sources (none, GPIO, host IRQ, the 24 sub-core
  outputs, the 16 SA taps of SC0 and SC2) onto 15 output pads (uo1–uo7, uio0–uio7)
  with a push-pull / open-drain / input mode per pad, and turns 16 input pads
  (ui0–7, uio0–7) into IN and IN_R through a loopback mux, a two-flop synchroniser
  and a 0–3 clock glitch filter. Bus target 0x1800–0x181F with PAD_CFG, GPIO_OUT,
  GPIO_OE, IN, FILT_UI, FILT_UIO and LOOPBACK. RTL files from
  `src/pin_layer/pin_layer.f`: `src/common/icg.v`, `src/common/lword.v`,
  `pin_layer_in.v`, `pin_layer_pad.v`, `pin_layer.v` (top module `pin_layer`).
- Only at the top-level ports of `pin_layer`: clock/reset, the bus target port to
  sysbus, the TT pins (`ui_in`, `uio_in`, `uo_out[7:1]`, `uio_out`, `uio_oe`), the
  host-link MISO input, the sub-core sources and IN / IN_R, and the IRQ input from
  sys_ctrl.
- Single clock domain `clk` (G-01), with configuration latches transparent while
  `clk` is high through clock gates and gated-clock GPIO flops (Impl spec §2, §7).
  The pad inputs are asynchronous to `clk`.
- Behaviour checked: reset values (pads 'none'), the bus window (read-back, IN read
  clock, write-only and unused offsets), the pad value and drive-enable selects for
  every source code, the pad modes on uo and uio pads, register write timing, the
  input chain with filters 0–3 and loopback (bit order, field order, latency), and
  IN_R = IN one clock later.

### Not verified

- Behaviour with the clock stopped while `rst_n` is low (Impl spec §7 fallback,
  §8.5); every run here has `clk` toggling.
- Metastability of s1 and pad levels between the `clk` edges other than as sampled
  at the edges; pad electrical behaviour (P6) and the output delay of the TT
  template (P1, P2).
- Transitions added or dropped when FILT or LOOPBACK change while the input moves
  (P-4: left undefined by the spec).
- Equality with the reference models `pe.py` / `pl_eq.py` over the benches (V1,
  VER-01), gate level and STA (V7), area.
- The host link's own synchronisers on ui0–ui2 (PL-14), the bus decode, the
  sub-cores and sys_ctrl: outside the `pin_layer` ports, modelled only by the
  assumptions below.

### References

| Document | Version / date | Used for |
|---|---|---|
| `docs/Implementation_spec/Pin_layer_Implementation_Specification.pdf` ("Impl spec") | v1.0, 15 Nov 2026 (authoritative for this testplan) | §1 D-PL-5..8; §2 micro-architecture text; §3 interface, port timing, bus window, requirements on neighbours; §4.0 storage and reset values; §5 filter states (table); §6 T1–T5; §7 clocking and reset; §8.1 P-1..P-6; §8.2 V1–V8; §8.4 D-PL-1..10, O-08 |
| `docs/Architecture_spec/PE-1.0-Microarchitecture-Requirements.pdf` ("Requirements") | derived from Architecture 1.0 (27 Oct 2026) | G-01, G-02, G-04, G-06, G-08, G-09, PL-01..PL-16, BUS-02, BUS-04, BUS-06, §12 cross-block timing, VER-04, VER-06, O-08, O-10 |
| `docs/Architecture_spec/Protocol-Emulator-Architecture-1.0.pdf` ("Architecture") | 1.0, frozen 27 Oct 2026 (golden reference for behaviour) | §3 pin layer outputs and inputs; §6.3 register map and pad source codes; §6.5 bring-up |
| `docs/Integration_spec/Top_level_Integration_Specification_v1.pdf` ("Integration spec") | v1.0, 15 Nov 2026 | §3.1 TT pins, §3.4 requirements on the blocks, §4.1 reset synchroniser (D-TOP-5), §4.2 `u_pl` connections, D-TOP-7, D-TOP-8 |
| `docs/Implementation_spec/Sysbus_Implementation_Specification.pdf` ("Sysbus spec") | v1.0, 15 Nov 2026 | bus protocol, pin-layer select and read data in W+1, D-BUS-9 |
| `docs/Implementation_spec/Subcore_Implementation_Specification.pdf` ("Subcore spec") | v1.1, 17 Dec 2026 (v1.0 of 15 Nov 2026 until KAN-33 / KAN-35) | §3 q / qoe / taps port timing, §4.13 output hold, §4.15 reset values, D-SC-14, D-SC-15, D-SC-21, D-SC-22 |
| `docs/Implementation_spec/System_control_implementation_specification_v1.2.pdf` ("Sys_ctrl spec") | v1.2, 10 Nov 2026 | §2 `irq_o` from a flop, §3 and §8 reset 0, §5.4 |
| `docs/Implementation_spec/Host_link_implementation_spec.pdf` ("Host_link spec") | frozen 7 Nov 2026 | §3 `miso_o` port timing, D-HL-8 |
| `verification/formal/fv_sysbus/testplan/sysbus_fv_testplan.md` | `main` @ `4de4329` | pin-layer interface properties mirrored here (2401, 2404) |
| `verification/formal/fv_host_link/testplan/host_link_fv_testplan.md` | `main` @ `4de4329` | MISO properties mirrored here (1108) |
| `verification/formal/fv_subcore/testplan/subcore_fv_testplan.md`, `src/fv_subcore_pin_layer_if.sv` | branch `verif/subcore`: uncommitted working copy on `8564e65` when read; committed since in `c7ee18c` (work in progress) | pin-layer interface properties mirrored here (3301, 3302, 3303, 3305, 3307, 3912); multiclock handling (3001, 3002, 3004) |
| `docs/WORKFLOWS.md` "Formal with sby", `verification/formal/README.md` | repo | sby flow |
| RTL | commit `e81196776fd45246e4e7feda534a935c4fe9a68a` (2026-11-17, "host_link, sys_ctrl, main_ss RTL 0.1v (#4)") | `src/pin_layer/pin_layer.f` and the port list of `pin_layer` only |

## Part 2 – Verification strategy

- **Black box:** every property is written on the `pin_layer` ports only, from the
  specs (Impl spec text, tables and timing figures, requirements, architecture); no
  internal signals and no Impl spec §4 equations.
- **Assume–guarantee:** properties on inputs are assumptions that model sysbus, the
  sub-cores, sys_ctrl, the host link and the TT pins; properties on outputs are
  assertions checked under them.
- **Shared interfaces:** the sysbus, sub-core and host-link sides mirror the
  pin-layer rows of `fv_sysbus`, `fv_subcore` and `fv_host_link` with the roles
  swapped.
- **Clocking:** sby `multiclock on`, as in `fv_subcore`, so the configuration
  latches and the gated GPIO flops are modelled exactly; inputs from the clk domain
  change only after a rising `clk` edge, the pad inputs at any time.
- **Reference logic from the ports:** shadows of the applied PAD_CFG, GPIO_OUT,
  GPIO_OE, FILT and LOOPBACK words and a sample history of each pad; symbolic pad
  index p and input index k keep the properties small.
- **Terms:** W is the clock in which a bus access is accepted (`req_i` = 1; the pin
  layer never waits). Pad index p: 0–6 = uo1–uo7 (`uo_out[p + 1]`), 7–14 =
  uio0–uio7 (`uio_out[p − 7]`, `uio_oe[p − 7]`). Input index k: 0–7 = `ui_in[k]`,
  8–15 = `uio_in[k − 8]`. A level *sampled at edge E* is the pad value at rising
  edge E of `clk`; f is the 2-bit FILT field of the input.

## Part 3 – Property table

<table border="1" cellpadding="4" style="border-collapse: collapse;">
<thead>
<tr>
<th>S.no</th><th>Signal Name</th><th>Interface</th><th>IO</th><th>Direction</th><th>Signal Description</th><th>Property ID</th><th>Property</th><th>Helper Logic</th><th>Spec Ref</th><th>Manual Review</th><th>Comments</th>
</tr>
</thead>
<tbody>
<tr>
<td rowspan="2">1</td><td rowspan="2"><code>clk</code></td><td rowspan="2">Clock/Reset</td><td rowspan="2">Input</td><td rowspan="2">System to Pin layer</td>
<td rowspan="2">1 bit. The only clock (50 MHz). Flops sample on its rising edge; PAD_CFG, FILT and LOOPBACK latches are transparent while it is high through 18 clock gates (lgcp); GPIO_OUT and GPIO_OE are clocked through one clock gate per word (pe_icg, D-PL-3).</td>
<td>4001</td><td>Assume: clk is the only clock of the block; flops change on its rising edge and latches only while it is high.</td><td>None</td><td>G-01, G-06, Impl spec §2, §7, D-PL-3</td><td></td><td>Modelled with sby multiclock on, as fv_subcore 3001.</td>
</tr>
<tr>
<td>4002</td><td>Assume: every input other than clk, rst_n, ui_in and uio_in changes only right after a rising edge of clk (they come from flops or logic in the clk domain); ui_in and uio_in may change at any time.</td><td>None</td><td>G-01, Impl spec §3 port timing, §7, Integration spec §3.1 port timing</td><td></td><td>As fv_subcore 3002, with the asynchronous pads (P3) left free.</td>
</tr>
<tr>
<td rowspan="2">2</td><td rowspan="2"><code>rst_n</code></td><td rowspan="2">Clock/Reset</td><td rowspan="2">Input</td><td rowspan="2">System to Pin layer</td>
<td rowspan="2">1 bit, active low. Asserted asynchronously, released synchronously to clk (chip reset synchroniser). Clears xr_q, GPIO_OUT, GPIO_OE and every configuration latch (all pads 'none', FILT and LOOPBACK 0). The input chains (s1, filter, IN_R) have no reset.</td>
<td>4003</td><td>Assume: rst_n = 0 in the first clock (initial state).</td><td>First-clock flag</td><td>G-02, Impl spec §4.0, §7</td><td></td><td></td>
</tr>
<tr>
<td>4004</td><td>Assume: after the first clock, rst_n may go to 0 at any time and returns to 1 only right after a rising edge of clk.</td><td>None</td><td>G-02, Impl spec §3 (rst_n synchronised at chip level), Integration spec §4.1, D-TOP-5</td><td></td><td></td>
</tr>
<tr>
<td>3</td><td><code>req_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Pin layer</td>
<td>1 bit, active high. Select of the pin-layer window 0x1800–0x181F. An access is accepted in every clock with req_i = 1 (ready tied 1); its effects land at the edge ending that clock (W).</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Sysbus spec §3 port table, §4.2, Impl spec §3 requirements on neighbours</td><td></td><td>Mirrors 2401 of fv_sysbus (at most one of sys_ctrl, the four sub-cores and the pin layer is selected in a clock). Not expressible at this top: req_i is one bit and the other targets' selects are not ports here.</td>
</tr>
<tr>
<td>4</td><td><code>dir_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Pin layer</td>
<td>1 bit. 1 = write, 0 = read. Meaningful only while req_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §3</td><td></td><td></td>
</tr>
<tr>
<td>5</td><td><code>addr_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Pin layer</td>
<td>5 bits, c_addr[4:0]. Window offset: 0x00–0x0E PAD_CFG[p], 0x10 GPIO_OUT, 0x11 GPIO_OE, 0x12 IN, 0x13 FILT_UI, 0x14 FILT_UIO, 0x15 LOOPBACK; 0x0F and 0x16–0x1F unused. Meaningful only while req_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §3 bus window, Architecture §6.3, Integration spec §4.2</td><td></td><td></td>
</tr>
<tr>
<td>6</td><td><code>wdata_i</code></td><td>Sysbus</td><td>Input</td><td>Sysbus to Pin layer</td>
<td>16 bits. Write data: PAD_CFG [5:0] SRC, [7:6] MODE (0 push-pull, 1 open-drain, 2 input, 3 reserved = input); GPIO_OUT / GPIO_OE [14:0], bit p = pad p; FILT_UI input k at [2k+1:2k], FILT_UIO input 8 + k at [2k+1:2k]; LOOPBACK bit k = input k. Meaningful only while req_i = 1 and dir_i = 1.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>Impl spec §3 bus window, PL-02, PL-10, PL-11, D-PL-7</td><td></td><td></td>
</tr>
<tr>
<td>7</td><td><code>wready_o</code></td><td>Sysbus</td><td>Output</td><td>Pin layer to Sysbus</td>
<td>1 bit. Write ready, tied 1: the pin layer never waits.</td>
<td>4101</td><td>Assert: wready_o = 1 in every clock.</td><td>None</td><td>Impl spec §3, BUS-06, D-PL-10</td><td></td><td>Not connected anywhere: sysbus has no ready inputs for its bus targets (D-BUS-9), and the top level leaves the pin layer's ready outputs open (D-TOP-8).</td>
</tr>
<tr>
<td>8</td><td><code>rready_o</code></td><td>Sysbus</td><td>Output</td><td>Pin layer to Sysbus</td>
<td>1 bit. Read ready, tied 1: the pin layer never waits.</td>
<td>4102</td><td>Assert: rready_o = 1 in every clock.</td><td>None</td><td>Impl spec §3, BUS-06, D-PL-10</td><td></td><td>Not connected anywhere: sysbus has no ready inputs for its bus targets (D-BUS-9), and the top level leaves the pin layer's ready outputs open (D-TOP-8).</td>
</tr>
<tr>
<td rowspan="7">9</td><td rowspan="7"><code>rdata_o</code></td><td rowspan="7">Sysbus</td><td rowspan="7">Output</td><td rowspan="7">Pin layer to Sysbus</td>
<td rowspan="7">16 bits, from a flop (xr_q). Read data of an accepted read, valid in the clock after it (W+1); any value in other clocks. Readable: GPIO_OUT [14:0], GPIO_OE [14:0], IN [15:0]; PAD_CFG, FILT, LOOPBACK and unused offsets read 0. Reset value 0.</td>
<td>4103</td><td>Assert: rdata_o = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Impl spec §4.0 (xr_q reset 0), §7</td><td></td><td></td>
</tr>
<tr>
<td>4104</td><td>Assert: in the clock after an accepted read, rdata_o is that read's data.</td><td>Read scoreboard (expected data from the register shadows and in_o, by offset)</td><td>Impl spec §3 port timing, Sysbus spec bus protocol, BUS-02, D-BUS-9</td><td></td><td>Mirrors 2404 of fv_sysbus.</td>
</tr>
<tr>
<td>4601</td><td>Assert: a GPIO_OUT read (0x10) returns wdata_i[14:0] of the last accepted GPIO_OUT write (0 after reset) in bits 14:0, and 0 in bit 15.</td><td>GPIO_OUT shadow</td><td>Impl spec §3 bus window, D-PL-6, P-6, PL-15, Impl spec §6 T4</td><td></td><td></td>
</tr>
<tr>
<td>4602</td><td>Assert: a GPIO_OE read (0x11) returns wdata_i[14:0] of the last accepted GPIO_OE write (0 after reset) in bits 14:0, and 0 in bit 15.</td><td>GPIO_OE shadow</td><td>Impl spec §3 bus window, D-PL-6, P-6, PL-15</td><td></td><td></td>
</tr>
<tr>
<td>4603</td><td>Assert: an IN read (0x12) returns in_o as it was in the accept clock W.</td><td>Read scoreboard</td><td>Impl spec §3 bus window, D-PL-2, P-6, Impl spec §6 T4</td><td></td><td></td>
</tr>
<tr>
<td>4604</td><td>Assert: a read of a write-only offset (0x00–0x0E, 0x13–0x15) or an unused offset (0x0F, 0x16–0x1F) returns 0.</td><td>Read scoreboard</td><td>PL-15, D-PL-6, Impl spec §3 bus window</td><td></td><td></td>
</tr>
<tr>
<td>4605</td><td>Assert: a write to an unused offset (0x0F, 0x16–0x1F) or to IN (0x12) changes no register: later reads, the pad outputs and in_o are the same as without it.</td><td>Register shadows</td><td>PL-15, Impl spec §3 bus window (IN access R)</td><td></td><td></td>
</tr>
<tr>
<td>10</td><td><code>ui_in</code></td><td>TT pins</td><td>Input</td><td>TT pins to Pin layer</td>
<td>8 bits, asynchronous to clk. Inputs 0–7 (ui0–ui7); ui0–ui2 also go to the host link's own synchronisers. Each bit enters s1 through the loopback mux only.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>PL-08, PL-09, PL-14, Impl spec §3 port timing, Integration spec §3.1</td><td></td><td>May change at any time (4002).</td>
</tr>
<tr>
<td>11</td><td><code>uio_in</code></td><td>TT pins</td><td>Input</td><td>TT pins to Pin layer</td>
<td>8 bits, asynchronous to clk. Inputs 8–15 (uio0–uio7), read regardless of uio_oe, so a pad being driven is still read back.</td>
<td>None</td><td>None (free input).</td><td>None</td><td>PL-08, PL-09, Impl spec §3 port timing, Integration spec §3.1</td><td></td><td>May change at any time (4002).</td>
</tr>
<tr>
<td>12</td><td><code>miso_i</code></td><td>Host_link</td><td>Input</td><td>Host_link to Pin layer</td>
<td>1 bit. The host link's MISO, also driven on uo_out[0] at the top level; 0 when idle. Used only as the loopback source of input 0 (ui0).</td>
<td>4301</td><td>Assume: miso_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Host_link spec §3, D-HL-8, HL-07, HL-08, Integration spec §3.1</td><td></td><td>Mirrors 1108 of fv_host_link. 1109–1111 (MISO in and outside the read-data window, change timing) need the SPI pins and are not expressible here.</td>
</tr>
<tr>
<td rowspan="4">13</td><td rowspan="4"><code>uo_out</code></td><td rowspan="4">TT pins</td><td rowspan="4">Output</td><td rowspan="4">Pin layer to TT pins</td>
<td rowspan="4">7 bits, uo_out[7:1] = pads p = 0–6 (uo1–uo7); uo_out[0] is MISO, driven by the host link at the top level. Combinational from the source flops, GPIO and the configuration latches (no register). uo pads have no output enable. 0 after reset (pads 'none').</td>
<td>4201</td><td>Assert: uo_out[p + 1] = 0 (p = 0–6) from reset until the clock after the first accepted PAD_CFG[p] write.</td><td>PAD_CFG write tracker</td><td>G-02, VER-06, Impl spec §4.0, §7, Architecture §6.5</td><td></td><td></td>
</tr>
<tr>
<td>4701</td><td>Assert: pad value integrity must be checked (with MODE = 0, pad p shows: SRC 0 → 0; 1 → GPIO_OUT[p]; 2 → irq_i; 3–7 → 0; 8 + 6n + k → sc_q_i[6n + k] (n = 0–3, k = 0–5: codes 8–31); 32 + j → tap0_i[j]; 40 + j → tap2_i[j] (j = 0–7); 48–63 → 0; in the same clock as its source).</td><td>PAD_CFG shadow + GPIO_OUT shadow (symbolic pad p)</td><td>PL-01, PL-03, PL-05, PL-06, Architecture §6.3, Impl spec §3, §6 T1</td><td></td><td>Checked on uo_out and uio_out.</td>
</tr>
<tr>
<td>4704</td><td>Assert: uo pad modes: with MODE = 1 (open-drain) a uo pad shows the selected value as with MODE = 0; with MODE = 2 or 3 (input) it shows 0.</td><td>PAD_CFG shadow + GPIO_OUT shadow</td><td>PL-04, D-PL-8, P-2, Architecture §3</td><td></td><td></td>
</tr>
<tr>
<td>4705</td><td>Assert: a PAD_CFG[p], GPIO_OUT or GPIO_OE write accepted in W acts on the pad outputs from W+1, and not in W.</td><td>PAD_CFG shadow + GPIO shadows</td><td>PL-07, D-PL-6, Impl spec §2, §3 bus window, §6 T3, T4, Requirements §12 (bus write to latch: 1 clock)</td><td></td><td>Checked on uo_out, uio_out and uio_oe.</td>
</tr>
<tr>
<td rowspan="2">14</td><td rowspan="2"><code>uio_out</code></td><td rowspan="2">TT pins</td><td rowspan="2">Output</td><td rowspan="2">Pin layer to TT pins</td>
<td rowspan="2">8 bits, pads p = 7–14 (uio0–uio7), value side. Combinational, no register. 0 unless the pad is push-pull. 0 after reset.</td>
<td>4202</td><td>Assert: uio_out[p − 7] = 0 (p = 7–14) from reset until the clock after the first accepted PAD_CFG[p] write.</td><td>PAD_CFG write tracker</td><td>G-02, VER-06, Impl spec §4.0, §7</td><td></td><td></td>
</tr>
<tr>
<td>4703</td><td>Assert: uio pad modes: with MODE = 1 (open-drain) uio_out = 0 and uio_oe = e AND NOT v; with MODE = 2 or 3 (input) uio_out = 0 and uio_oe = 0 (v, e as in 4701, 4702).</td><td>PAD_CFG shadow + GPIO shadows</td><td>PL-04, Impl spec §6 T5, Architecture §3</td><td></td><td>Checked on uio_out and uio_oe.</td>
</tr>
<tr>
<td rowspan="2">15</td><td rowspan="2"><code>uio_oe</code></td><td rowspan="2">TT pins</td><td rowspan="2">Output</td><td rowspan="2">Pin layer to TT pins</td>
<td rowspan="2">8 bits, drive enables of pads p = 7–14. Combinational, no register. 0 after reset (pads released).</td>
<td>4203</td><td>Assert: uio_oe[p − 7] = 0 (p = 7–14) from reset until the clock after the first accepted PAD_CFG[p] write.</td><td>PAD_CFG write tracker</td><td>G-02, VER-06, Impl spec §4.0, §7</td><td></td><td></td>
</tr>
<tr>
<td>4702</td><td>Assert: drive-enable integrity must be checked (with MODE = 0, uio pad p has drive enable: SRC 0 → 0; 1 → GPIO_OE[p]; 2 → 1; 3–7 → 0; 8 + 6n + k → sc_qoe_i[6n + k]; 32–39 → tap0_oe_i; 40–47 → tap2_oe_i; 48–63 → 0; in the same clock as its source).</td><td>PAD_CFG shadow + GPIO_OE shadow (symbolic pad p)</td><td>PL-03, PL-04, PL-05, Architecture §6.3, Impl spec §6 T5</td><td></td><td></td>
</tr>
<tr>
<td>16</td><td><code>sc_q_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Pin layer</td>
<td>24 bits, from sub-core flops: bit 6n + k = value register of sub-core n output Ok (n = 0–3, k = 0–5), pad source 8 + 6n + k. 0 after reset until the sub-core's first SOFT_RESET.</td>
<td>4401</td><td>Assume: sc_q_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, D-SC-15, D-SC-21, Integration spec §4.3</td><td></td><td>Mirrors 3302 of fv_subcore, reduced: its end point (the first SOFT_RESET, srst_seen since Subcore spec v1.1) is a sub-core bus write and is not visible here, so only the reset part is kept.</td>
</tr>
<tr>
<td>17</td><td><code>sc_qoe_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Pin layer</td>
<td>24 bits, from sub-core flops: bit 6n + k = drive-enable register of sub-core n output Ok. 0 after reset until the sub-core's first SOFT_RESET.</td>
<td>4402</td><td>Assume: sc_qoe_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, D-SC-15, D-SC-21, Integration spec §4.3</td><td></td><td>Mirrors 3303 of fv_subcore, reduced as 4401.</td>
</tr>
<tr>
<td>18</td><td><code>tap0_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Pin layer</td>
<td>8 bits, from SC0 (pair 0 master) flops: SA lanes 0–7, pad sources 32–39.</td>
<td>4403</td><td>Assume: tap0_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, §7, D-SC-21</td><td></td><td>Mirrors 3305 of fv_subcore. 3304 (partner taps 0) is not mirrored: only master taps reach the pin layer (D-TOP-7). Reduced as 4401: since Subcore spec v1.1 the taps stay 0 until the first SOFT_RESET.</td>
</tr>
<tr>
<td rowspan="2">19</td><td rowspan="2"><code>tap0_oe_i</code></td><td rowspan="2">Subcore</td><td rowspan="2">Input</td><td rowspan="2">Subcore to Pin layer</td>
<td rowspan="2">1 bit, from an SC0 flop: SC0 O5's drive enable, registered with the taps; drive enable of pad sources 32–39.</td>
<td>4404</td><td>Assume: tap0_oe_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, §7, D-SC-21</td><td></td><td>Mirrors 3307 of fv_subcore. 3306 (partner) is not mirrored (D-TOP-7). Reduced as 4403.</td>
</tr>
<tr>
<td>4405</td><td>Assume: tap0_oe_i = sc_qoe_i[5] (SC0 O5, bit 6·0 + 5) in every clock.</td><td>None</td><td>SC-OUT-05, Subcore spec §3, §4.15, D-SC-22</td><td></td><td>Mirrors 3912 of fv_subcore. Exact since Subcore spec v1.1 (KAN-33): SOFT_RESET sets tap_oe = qoe[5]. With v1.0 it was an over-constraint in the clock after a SOFT_RESET (§4.15 cleared tap_oe); the task prove_no_oc proved every assert without it (4702 uses tap0_oe_i itself).</td>
</tr>
<tr>
<td>20</td><td><code>tap2_i</code></td><td>Subcore</td><td>Input</td><td>Subcore to Pin layer</td>
<td>8 bits, from SC2 (pair 1 master) flops: SA lanes 0–7, pad sources 40–47.</td>
<td>4406</td><td>Assume: tap2_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, §7</td><td></td><td>Mirrors 3305 of fv_subcore.</td>
</tr>
<tr>
<td rowspan="2">21</td><td rowspan="2"><code>tap2_oe_i</code></td><td rowspan="2">Subcore</td><td rowspan="2">Input</td><td rowspan="2">Subcore to Pin layer</td>
<td rowspan="2">1 bit, from an SC2 flop: SC2 O5's drive enable, registered with the taps; drive enable of pad sources 40–47.</td>
<td>4407</td><td>Assume: tap2_oe_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Subcore spec §4.15, §7</td><td></td><td>Mirrors 3307 of fv_subcore.</td>
</tr>
<tr>
<td>4408</td><td>Assume: tap2_oe_i = sc_qoe_i[17] (SC2 O5, bit 6·2 + 5) in every clock.</td><td>None</td><td>SC-OUT-05, Subcore spec §3, §4.15, D-SC-22</td><td></td><td>Mirrors 3912 of fv_subcore. Exact since Subcore spec v1.1 (KAN-33), as 4405; with v1.0 an over-constraint in the clock after a SOFT_RESET of SC2 (prove_no_oc: no assert depends on it).</td>
</tr>
<tr>
<td>22</td><td><code>irq_i</code></td><td>Sys_ctrl</td><td>Input</td><td>Sys_ctrl to Pin layer</td>
<td>1 bit, from the sys_ctrl IRQ flop: host IRQ level, pad source 2 with drive enable 1.</td>
<td>4501</td><td>Assume: irq_i = 0 while rst_n = 0 and in the first clock after reset release.</td><td>None</td><td>Sys_ctrl spec §2, §3, §8 (irq flop, reset 0), SYS-04</td><td></td><td>No fv testplan exists for sys_ctrl yet; taken from the Sys_ctrl spec.</td>
</tr>
<tr>
<td rowspan="5">23</td><td rowspan="5"><code>in_o</code></td><td rowspan="5">Subcore</td><td rowspan="5">Output</td><td rowspan="5">Pin layer to Subcore</td>
<td rowspan="5">16 bits, IN: the filter-stage flops, index 0–7 = ui0–ui7, 8–15 = uio0–uio7, to every sub-core. No reset: the chain loads the pad levels every clock, also while rst_n is low.</td>
<td>4801</td><td>Assert: pad path integrity must be checked (with FILT and LOOPBACK of input k at 0, the level of pad k (ui_in[k] for k = 0–7, uio_in[k − 8] for k = 8–15, whatever uio_oe is) sampled at edge E is on in_o[k] from the clock after edge E + 1: two flops, s1 and the filter flop).</td><td>Pad sample history (symbolic input k) + FILT / LOOPBACK shadows</td><td>PL-08, PL-09, PL-12, D-PL-1, Impl spec §3, §6 T1, Requirements §12, G-04</td><td></td><td></td>
</tr>
<tr>
<td>4802</td><td>Assert: with FILT of input k = f (1–3; FILT_UI input k at [2k+1:2k], FILT_UIO input 8 + k at [2k+1:2k]), a new pad level sampled at f + 1 consecutive edges (2 to 4) E .. E + f is on in_o[k] from the clock after edge E + 1 + f, exactly f clocks later than with f = 0 (4801).</td><td>Pad sample history + FILT / LOOPBACK shadows</td><td>PL-10, D-PL-5, D-PL-7, P-3, Impl spec §5 filter states, §6 T2</td><td></td><td>Checked only while FILT and LOOPBACK of input k are unchanged (P-4: a change while the input moves can add or drop one transition).</td>
</tr>
<tr>
<td>4803</td><td>Assert: with FILT of input k = f (1–3), a pad level sampled at f or fewer consecutive edges (1 to 3) never reaches in_o[k].</td><td>Pad sample history + FILT / LOOPBACK shadows</td><td>PL-10, D-PL-5, P-3, Impl spec §5 filter states, §6 T2</td><td></td><td>Checked only while FILT and LOOPBACK of input k are unchanged (P-4).</td>
</tr>
<tr>
<td>4804</td><td>Assert: loopback integrity must be checked (with LOOPBACK bit k = 1, input k takes the output side of its pad instead of the pad, with the latency of 4801: k = 0 ← miso_i; k = 1–7 ← uo_out[k]; k = 8–15 ← uio_out[k − 8] when uio_oe[k − 8] = 1, else 1).</td><td>Loopback value history + FILT / LOOPBACK shadows</td><td>PL-11, O-08, P-5, Impl spec §6 T3</td><td></td><td>Checked only while FILT and LOOPBACK of input k are unchanged (P-4).</td>
</tr>
<tr>
<td>4805</td><td>Assert: a FILT_UI, FILT_UIO or LOOPBACK write accepted in W applies from W+1: the first sample taken with the new setting is at the edge ending W+1.</td><td>FILT / LOOPBACK shadows + pad sample history</td><td>Impl spec §2 (configuration latches: a write takes effect in W+1), §3 bus window, PL-07, Requirements §12</td><td></td><td></td>
</tr>
<tr>
<td>24</td><td><code>in_r_o</code></td><td>Subcore</td><td>Output</td><td>Pin layer to Subcore</td>
<td>16 bits, IN_R: IN delayed by one flop, to every sub-core. No reset.</td>
<td>4409</td><td>Assert: in_r_o = in_o of the previous clock (from the second clock of the trace on, also during reset).</td><td>First-clock flag</td><td>PL-12, D-PL-1, Impl spec §3, §6 T1</td><td></td><td>Mirrors 3301 of fv_subcore.</td>
</tr>
</tbody>
</table>
