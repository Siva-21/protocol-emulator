# Protocol Emulator 1.0: Tiny Tapeout Physical-Design Feasibility Plan

Status: **plan for the frozen Architecture 1.0** (27 Oct 2026). It lists what can stop Architecture 1.0 from going through the Tiny Tapeout CMOS5L flow as specified, what must be checked for each risk, how to check it early, and what counts as a pass. It does not change the architecture; where a check fails, the fallback levers are the ones the architecture already names, and using them needs an explicit architecture decision.

## 0. Summary

| Item | Value |
| --- | --- |
| Target | Tiny Tapeout, IHP sg13cmos5l, 6×4 tiles (1289.28 × 710.64 µm = 916.2k µm²); 8×4 (1724.16 × 710.64 µm) as the upgrade |
| Flow | Tiny Tapeout GDS flow (LibreLane), precheck; GitHub action limit 6 h, local hardening allowed |
| Standard cells | 438.4k µm² including +10 % for CTS, buffers and hold fixing; **50.3 % density** on 6×4, 37.2 % on 8×4 |
| Macro | One RM_IHPSG13_1P_512x16 SRAM (CMOS5L library cell `RM_IHPSG13_1P_512x16_c2_bm_bist`, 236.80 × 191.34 µm = 45.3k µm²) |
| Latches | ≈ 4,000 resettable latches (program + configuration), ≈ 109k µm², about 27 % of the cell area |
| Clock | One domain, 50 MHz target at the slow corner |

**The five risks that decide feasibility**, in order:

1. The **area estimate** (±15 %) is from scaling, not synthesis. At ×1.15 the 6×4 density is 57.9 %.
2. **Routing on CMOS5L**: user designs route on Metal1–Metal4 only, Metal4 also carries the power straps, and the SRAM blocks Metal1–Metal3 over its footprint. Public CMOS5L designs report heavy global-routing overflow.
3. **The SRAM macro's power hookup**: its power pins are Metal4-only and the template's default PDN step fails on it.
4. **Latch arrays in an OpenROAD/OpenSTA flow**: mapping, clock-gated enables, hold fixing, reset tree and timing through transparent latches.
5. **Timing of three loops**: the sub-core next-state loop including the pair crossing, the main core's SRAM-to-register path, and the pin-layer output path through the TT harness.

## 1. Platform facts and their sources

| Fact | Confidence | Source |
| --- | --- | --- |
| 6×4 tile is 1289.28 × 710.64 µm; 8×4 is 1724.16 × 710.64 µm | High | Architecture 1.0; an 8×4 CMOS5L design in public (Pettit) |
| CMOS5L has five metal layers: Metal1–Metal4 and TopMetal1 (no Metal5, no TopMetal2) | High | OpenROAD-flow-scripts platform discussion |
| User designs may not draw on TopMetal1 (precheck accepts only `TopMetal1.nofill`); nothing above Metal4 | High | Public CMOS5L designs' precheck runs |
| Template PDN: Metal1 follow-pin rails, Metal4 vertical straps 2.1 µm wide (pitch 50 µm in the reported template config), multilayer off | Medium: confirm in the current template | Public CMOS5L issue reports |
| SRAM macros are allowed, including more than one, if everything passes precheck | High | Competition update |
| RM_IHPSG13_1P_512x16_c2_bm_bist exists in the CMOS5L SRAM library, 236.80 × 191.34 µm | High | Public CMOS5L integration |
| SRAM power pins (VDD!, VSS!, VDDARRAY!) are Metal4 vertical stripes; Metal1 obstruction covers the whole macro, Metal2/Metal3 obstructions block straps across it | High (seen on the 256x16 macro; confirm on 512x16 LEF) | Public CMOS5L issue report |
| The default macro power grid fails (`PDN-0233`); working designs draw Metal4 stripes through the macro's power columns with a custom PDN script or step, at a pitch matching the macro's 11.24 µm power-column grid | High | Two public CMOS5L designs |
| Magic DRC flags thousands of violations inside the foundry macro GDS; the CMOS5L KLayout deck used by precheck reports 0 on the macro | Medium | Public reports |
| SRAM write enable and read enable asserted together select write-through | Medium | Public integration notes; confirm in the datasheet |
| SRAM clock-to-output 3.7–3.9 ns typical, 6.3–6.6 ns slow | High | Architecture 1.0 (macro Liberty) |
| Pads are uncharacterised; no CMOS5L silicon back yet | High | Competition update |
| Cell areas: dlhrq_1 27.2, dlhq_1 30.8, dfrbpq_1 49.0, lgcp_1 27.2, mux2 18.1 µm² | High | sg13cmos5l typical Liberty, as used by the area model |

Confirm every Medium item against the current TT CMOS5L template and PDK before relying on it.

## 2. Area: what must be proven

### 2.1 Budget to prove

| Block | Budget (k µm²) | Main content | How it gets measured |
| --- | --- | --- | --- |
| Sub-core × 4 | 81.6 each | 959 latches, ≈ 320 flops, muxes | E2/E3 hardening |
| Pin layer | 26.3 | 15 × 43:1 selects, 16 input chains, 168 latches | E5 |
| Main core + CRC | 32.0 | Register file, ALU, CRC LFSR | E4 |
| Host link, bus, system | 14.0 | | E5/E6 |
| CTS, buffers, hold | +10 % | | E6 |
| **Total cells** | **438.4** | **50.3 % on 6×4** | E6 |
| SRAM macro | 45.3 | 236.80 × 191.34 µm | E4 |

### 2.2 Storage inventory (estimates for planning)

| Storage | Count | Area (k µm²) |
| --- | --- | --- |
| Program latches | 4 × 16 × 32 = 2,048 | 55.7 |
| Sub-core configuration latches | 4 × 447 = 1,788 | 48.6 |
| Pin-layer configuration latches | 15 × 8 + 32 + 16 = 168 | 4.6 |
| **Latches total** | **≈ 4,000** | **≈ 109** |
| Latch write clock gates (lgcp) | 4 × (32 + 34) + ≈ 18 ≈ 282 | 7.7 |
| Flops (estimate: sub-cores ≈ 4 × 320, main core ≈ 250, pin layer ≈ 130, host/system ≈ 100) | ≈ 1,750 | ≈ 86 |

Latches and flops together are about half the cell area, so the area estimate depends mostly on how well the storage and its muxes pack.

## 3. Concern areas

Each concern lists why it matters, what to check, and the pass criterion.

### 3.1 SRAM macro integration

**Why.** The macro is 18 % of the die width and 27 % of its height, blocks routing on Metal1–Metal3 (and partly Metal4) over 45.3k µm², and needs a non-default power hookup on CMOS5L.

| # | Check | Pass criterion |
| --- | --- | --- |
| S1 | The exact cell `RM_IHPSG13_1P_512x16_c2_bm_bist` (LEF, GDS, Liberty, Verilog model) is in the PDK version the TT action installs | Files present; Liberty has all three corners |
| S2 | Power hookup: Metal4 stripes drawn through the macro's power columns (VDD!, VDDARRAY!, VSS!) at the macro's column pitch, as a custom PDN script (`FP_PDN_CFG`) or a stripe-extension step; template grid unchanged elsewhere; no TopMetal1 drawing | GeneratePDN passes; PSM reports all VPWR/VGND shapes connected; precheck layer check passes |
| S3 | Placement: fixed at a die corner or edge, oriented so its signal pins face the main core; on the stripe grid; halo per the macro guidelines | No pin-access DRC; main core within a short distance of the macro pins |
| S4 | Routing around it: the macro is a wall for Metal1–Metal3 | Nothing that needs to cross the macro region is placed on the far side |
| S5 | Control pins: never write enable and read enable together (write-through); BIST pins tied inactive; chip select/clock per datasheet | Verified in RTL review and gate-level simulation |
| S6 | Timing: clock-to-output (6.3–6.6 ns slow) into the main core's decode; input setup and hold (address, data, enables) at three corners | Setup and hold met at all corners at 20 ns |
| S7 | Sign-off: KLayout DRC clean as run by precheck; how Magic DRC is treated (public designs turn its error off because violations are inside the foundry GDS); LVS with the macro as a black box | TT precheck passes with the macro |
| S8 | Gate-level simulation uses the macro's Verilog model with X at power-up | Main-core program loaded by the host behaves identically to RTL |

### 3.2 Latch arrays (program and configuration)

**Why.** About 4,000 latches are the largest single area item. Latches are less routine than flops in an open-source flow: synthesis mapping, STA of transparent paths, clock-gated enables and the reset of every latch all need checking. The architecture chose latches over per-sub-core SRAM macros because each sub-core needs one fetch per clock and configuration must be read in parallel.

| # | Check | Pass criterion |
| --- | --- | --- |
| L1 | Cell availability: dlhrq_1 (resettable latch) and lgcp_1 (clock gate) exist in sg13cmos5l and are not on the flow's don't-use list | Cells instantiated and kept through the flow |
| L2 | Mapping: latches are instantiated explicitly (not inferred) so the array stays a regular structure; the flow's lint and synthesis checks do not reject them | Synthesis netlist has exactly the planned latch count per sub-core |
| L3 | Write enables: one lgcp per 16-bit half-row (program) or word (configuration), enabled by address decode AND bus write AND `halted` (requirements O-11); CTS treats lgcp outputs as gated clocks | Clock-gating checks met; no glitches on latch enables in gate-level simulation |
| L4 | Write timing: bus write data → latch D meets setup to the enable's closing edge and hold after it, at all corners | No setup or hold violations on latch D pins |
| L5 | Transparent paths: STA sees paths from the bus write data through open latches into the sequencer and datapath. They are only exercised while halted (writes are blocked while running) | Either they meet 20 ns, or a documented exception constrains them, reviewed against the halted-only rule |
| L6 | Read path: latch Q → 16:1 read mux → next-state logic, with Q quasi-static | Covered by the next-state loop check (§3.3) |
| L7 | Reset: rst_n reaches every latch's reset pin; deassertion is synchronous (recovery/removal) | Reset tree built; recovery/removal met; gate-level reset test clears every latch |
| L8 | Area: a 16 × 32 bank with its row gates and read mux hardens within 22.2k µm² (E1) | ≤ 22.2k, or the excess is recorded against the margin |
| L9 | Placement: banks placed as compact arrays near their sequencer (placement region or guide if the placer scatters them) | Read-mux wire length and congestion acceptable in E2 |
| L10 | Hold fixing caused by gated-clock skew stays inside the +10 % allowance | Hold buffer area reported per block |

### 3.3 Sub-core next-state loop and the pair crossing

**Why.** One state per clock with no stall is the architecture's core promise. The loop is state register → 16:1 latch read (two 8:1 halves + 2:1) → own/partner 2:1 (pair masters) → COND decode → 32:1 condition mux → T/F 2:1 → DISP OR → two preemption 2:1 → state register. In a 24/8 or 32/0 split, the master's next-state loop runs through the partner's bank.

| # | Check | Pass criterion |
| --- | --- | --- |
| T1 | Loop delay at the slow corner, one sub-core | Architecture estimate under 3 ns slow; must close at 20 ns with margin for the pair |
| T2 | Pair crossing: the partner bank's read data (32 bits) and select lines between SC0/SC1 and SC2/SC3 | Pairs placed side by side (floorplan constraint); crossing nets short; loop closes at 20 ns |
| T3 | Condition sources: all 32 come from registers (event register, IN_R, FIFO and shifter state), no combinational input from another block | Confirmed by RTL review and STA path list |
| T4 | Output stage: same-clock NPART, pattern decode and lane select into the output registers | Met at 20 ns |

### 3.4 Main core and SRAM path

**Why.** This is the expected critical path: SRAM clock-to-output (6.3–6.6 ns slow), then decode, register read, the 16-bit ALU and write-back, estimated at 12–14 ns slow.

| # | Check | Pass criterion |
| --- | --- | --- |
| M1 | SRAM data → instruction decode → register write, and SRAM data → load write-back | Slack ≥ 0 at 20 ns, slow corner |
| M2 | Bus read mux from every register block to the main core and host link (registered read data) | Met at 20 ns |
| M3 | CRC unit: 32-bit LFSR step per clock | Met |

### 3.5 Pin layer and I/O

**Why.** The output path from sub-core output registers through a 43:1 select and mode logic to the TT output ports is combinational by requirement (latency contract), so it adds to whatever the TT harness and pads take. Pads are uncharacterised.

| # | Check | Pass criterion |
| --- | --- | --- |
| P1 | Template SDC: the input and output delays it applies to the user ports | Known and recorded |
| P2 | Output path: output register → 43:1 select → `uo_out`/`uio_out`/`uio_oe`, under the template's output delay | Met at 20 ns |
| P3 | Input path: TT input port → first synchroniser flop with no logic other than the loopback mux; synchroniser flops placed together | No logic before the first flop; the two flops adjacent |
| P4 | Port positions are fixed by the template; the pin layer is placed next to them | Short port-to-pin-layer wires |
| P5 | Fan-out: IN and IN_R (32 nets) reach all four sub-cores and many 16:1 selects (event units, SB pin, DISP) | Buffered; met at 20 ns |
| P6 | Board-level speed (outside the flow): pad delay and edge rates at 3.3 V I/O decide SPI faster than clk/10, 100 ns 8080 strobes and 10BASE-T | Tracked as a silicon risk; designs and documentation state rates as "model-verified, pad-limited" |

### 3.6 Routing congestion

**Why.** CMOS5L gives user designs four metal layers, and Metal1 is mostly used inside cells and for the follow-pin rails, so signal routing is mainly Metal2–Metal4, with Metal4 shared with the power straps. A public 8×4 CMOS5L design reported global-routing overflow of 8k–12k where the same design on SG13G2 (more layers) had 1.3k. The architecture has several wide structures:

| Structure | Width |
| --- | --- |
| Program read mux | 16:1 × 32 bits per sub-core, from a 512-latch array |
| Condition mux | 32:1 per sub-core, sources across the datapath |
| Pin layer | 15 × 43:1 selects; 66 nets from the sub-cores (24 value/drive-enable pairs, 16 taps, 2 tap enables) |
| IN/IN_R | 32 nets to all four sub-cores |
| Pair crossing | 32 bits of read data plus selects |
| Bus | ≈ 40 nets to every register block |

| # | Check | Pass criterion |
| --- | --- | --- |
| R1 | Global routing overflow, one sub-core at the target local density (E2) | Overflow 0 after global routing, or resolved by detailed routing with 0 DRC |
| R2 | Same for the pair (E3) and the full chip (E6) | 0 routing DRC after detailed routing |
| R3 | Floorplan: SRAM at a corner, main core next to it, sub-core pairs side by side, pin layer at the ports, host link and system controller between | Agreed floorplan before E6 |
| R4 | Antenna: long Metal2–Metal4 routes across a 1.3 mm die | 0 antenna violations after diode insertion |

### 3.7 Clock tree and clock gating

| # | Check | Pass criterion |
| --- | --- | --- |
| C1 | About 1,750 flops plus about 282 latch-enable clock gates on one tree | CTS skew within the template's limits; gated clocks balanced |
| C2 | Clock from the TT harness: the maximum frequency the harness supports for CMOS5L | ≥ 50 MHz, or the target is lowered to 48 or 40 MHz (functionally the same, see the latency contract) |
| C3 | Hold fixing area | Within the +10 % CTS/hold allowance |

### 3.8 Reset

| # | Check | Pass criterion |
| --- | --- | --- |
| X1 | rst_n synchroniser at the port; asynchronous assert, synchronous release | Present; recovery/removal met at all corners |
| X2 | Reset fan-out: about 4,000 latches and most flops (≈ 5,700 sinks) | Buffered tree; no timing violations; gate-level reset test passes |
| X3 | Every sequential element that must be known after reset has a reset (TT: flops do not start at 0) | Gate-level simulation after reset shows no X on any pad or bus-visible register |

### 3.9 Power and IR drop

| # | Check | Pass criterion |
| --- | --- | --- |
| W1 | Static IR drop with Metal4-only straps, SRAM included | Within the flow's limits; no unconnected power shapes |
| W2 | Activity: worst case is four sub-cores streaming plus the main core | IR drop acceptable at the 50 MHz switching estimate |

### 3.10 Sign-off, precheck and runtime

| # | Check | Pass criterion |
| --- | --- | --- |
| F1 | TT precheck: layers (nothing above Metal4 except allowed fill blockage), DRC (KLayout CMOS5L deck), LVS, antenna, pin and power-port checks | Passes in the TT GDS action |
| F2 | Flow settings that differ from the template (custom PDN, Magic DRC handling, density) are documented and accepted by precheck | Precheck passes with them |
| F3 | Runtime of the full design in the GitHub action (6 h limit) | Under 6 h; otherwise harden locally with the same flow |
| F4 | Gate-level simulation of a subset of the 12 benches with SDF | Same pad waveforms as RTL |

## 4. Experiment plan

Each experiment hardens a slice of the design in the TT CMOS5L flow and reports area, timing at three corners, routing overflow and DRC. Experiments can start before the RTL is complete by hardening the blocks as they become available.

| # | Experiment | Answers | Pass |
| --- | --- | --- | --- |
| E0 | Template bring-up: empty design, then one latch row with its clock gate | L1, L2, F1 basics, P1 (SDC), C2 | Flow and precheck pass; latches and lgcp kept |
| E1 | One 16 × 32 latch bank with row gates and read mux | L3–L6, L8, L10 | ≤ 22.2k µm²; write and read timing met |
| E2 | One sub-core, standalone, at about 50 % local density | Sub-core area, T1, T3, T4, R1 | ≤ 81.6k µm² (≤ 93.8k is the ±15 % edge); loop met at 20 ns; routable |
| E3 | Sub-core pair with the elastic bank sharing | T2, R2 | Loop met at 20 ns through the partner bank |
| E4 | SRAM macro + main core + CRC in the template, with the custom PDN | S1–S8, M1–M3, W1 | Precheck passes; main core met at 20 ns |
| E5 | Pin layer + host link + system controller | P2–P5, budgets of 26.3k and 14.0k | Met; within budget |
| E6 | Full chip on 6×4 | Total density, R2–R4, C1, C3, X1–X3, W1–W2, F1–F3 | All checks pass; density ≤ the planned 50.3 % within the estimate margin |
| E7 | Gate-level simulation | F4, L3, X3, S8 | Matches RTL waveforms |

Order: E0 → E1 → E2 can run as soon as the latch-bank and sub-core RTL exist; E4 can run in parallel with them; E3, E5, E6, E7 follow.

## 5. Decision gates and fallbacks

| Gate | Condition | Action |
| --- | --- | --- |
| After E1 | Bank area > 22.2k by more than 15 % | Revisit the bank structure in the micro-architecture (array placement, mux structure) before E2 |
| After E2/E3 | Sub-core > 93.8k µm², or the loop misses 20 ns | Micro-architecture fixes first. If they are not enough, the architecture's own levers apply, **each needing an explicit architecture decision**: FIFO A 4 → 2 (about −1.0 point of density), patterns 5 → 3 (about −0.5 point), the 8×4 tile (37.2 %) |
| After E4 | Macro cannot be powered or routed within precheck rules | Escalate as an architecture issue (the main core's program store depends on it) |
| After E6 | Density, routing or runtime fails on 6×4 | 8×4 tile, if the official 8×4 CMOS5L template is available (architecture decision) |

## 6. Checklist

| Area | Checks |
| --- | --- |
| SRAM | S1 cell present · S2 power via Metal4 stripes · S3 placement · S4 routing wall · S5 control pins · S6 timing · S7 DRC/LVS · S8 GL model |
| Latches | L1 cells · L2 mapping · L3 gated enables · L4 write timing · L5 transparent paths · L6 read path · L7 reset · L8 area · L9 placement · L10 hold area |
| Timing loops | T1 next-state loop · T2 pair crossing · T3 registered conditions · T4 output stage · M1–M3 main core |
| I/O | P1 SDC · P2 output path · P3 synchronisers · P4 port positions · P5 IN fan-out · P6 pads (silicon) |
| Routing | R1–R2 overflow · R3 floorplan · R4 antenna |
| Clock, reset, power | C1–C3 · X1–X3 · W1–W2 |
| Sign-off | F1 precheck · F2 flow deviations · F3 runtime · F4 GL simulation |

## 7. Sources

- Competition update (project document *Competition Details Update*): pins, SRAM macros allowed, pads uncharacterised, 6 h action limit, local hardening.
- [IHP SG13CMOS5L platform discussion, OpenROAD-flow-scripts PR 3988](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts/pull/3988): five metal layers, no Metal5/TopMetal2.
- [CMOS5L SRAM power-pin issue, 2AMLogic sg13cmos5l-protocol-emulator #60](https://github.com/2AMLogic/sg13cmos5l-protocol-emulator/issues/60) and [its fix, PR 64](https://github.com/2AMLogic/sg13cmos5l-protocol-emulator/pull/64): Metal4-only macro power pins, template PDN settings, PDN-0233 failure, stripe-pitch alignment, Magic DRC inside the macro, precheck layer rule.
- [UW-ASIC TinyTracer PR 10](https://github.com/UW-ASIC/TinyTracer/pull/10): RM_IHPSG13_1P_512x16_c2_bm_bist on CMOS5L, 236.80 × 191.34 µm, placement, write-through note, sign-off settings.
- [kdp1965 ihp26b-um-pettit-prism-lite](https://github.com/kdp1965/ihp26b-um-pettit-prism-lite): 8×4 CMOS5L tile size, stripe extension through macros, 11.24 µm macro power-column grid, routing overflow on CMOS5L.
- [Tiny Tapeout tt-support-tools issue 190](https://github.com/TinyTapeout/tt-support-tools/issues/190): KLayout DRC behaviour on SRAM macros (SG13G2 vs CMOS5L decks).
- Ken Pettit's IHP SRAM macro walkthrough linked from the competition update (RTL, LibreLane config, Metal4 power, sign-off): read it before E4.
