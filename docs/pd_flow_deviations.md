# Physical design: flow deviations (PD plan F2)

Settings that differ from the Tiny Tapeout CMOS5L template, and why. Source of the
SRAM power method: project document *power-delivery.md*, proven end to end on the
SRAM FIFO test design (`CodeKboi/tt_um_sram`, branch `magic-sram-check`, commit
7535911, `tt-gds-action@ttihp27a`).

## SRAM macro power (PD plan S2, S7, W1)

| Setting / file | Value | Reason |
|---|---|---|
| `PDN_CFG` → `src/pdn_cfg.tcl` | LibreLane's PDN script without the per-macro grid | Macro supply pins are Metal4-only; with `FP_PDN_MULTILAYER 0` the macro grid has nothing to draw (PDN-0232/0233) |
| `Project.ExtendPowerStripes` after `OpenROAD.GeneratePDN` (`librelane_plugin_sram_pdn.py`, `odb_stripes.py`) | jogs + stubs at the signal-pin edge, one VPWR bar under the array edge | Connects VDD!, VDDARRAY! and VSS! without drawing inside the macro (a stripe through it shorts across the VDD!/VDDARRAY! obstruction, PSM-0043) |
| `SRAM_PDN_GAP` / `_WIDTH` / `_SPACING` | 2.0 / 2.1 / 1.0 µm | Values proven on the test design |
| `ERROR_ON_PDN_VIOLATIONS` | false | GeneratePDN checks before the macro is connected; `check_pg.tcl` on the final ODB (gds.yaml) replaces it |
| Macro placement | (3.36, 11.34), FS, bottom-left | Signal pins face the logic (S3); raised two rows (+7.56 µm) for the VPWR bar channel |
| Power ports on stripes over the macro | removed (metal kept) | Precheck needs every VPWR/VGND port shape within 10 µm of the bottom edge |
| `MACROS.spice` | PDK CDL | LVS with the macro as an abstract cell |

## Magic DRC (PD plan S7)

| Setting | Value | Reason |
|---|---|---|
| `MAGIC_GDS_FLATGLOB` | IHP patterns | IHP's documented way to read the SRAM GDS in Magic (`read_sram_gds.tcl`) |
| `ERROR_ON_MAGIC_DRC`, `ERROR_ON_ILLEGAL_OVERLAPS` | false | Remaining Magic errors (Cnt.c) are in the foundry macro; IHP KLayout deck reports 0. Guarded by `scripts/magic_drc_split.py` in gds.yaml: fails if any marker lies outside the macro outline |
| `MAGIC_MACRO_STD_CELL_SOURCE`, `MAGIC_EXT_ABSTRACT_CELLS` | PDK, `RM_IHPSG13_.*` | Extract the macro as an abstract cell for LVS |

## Timing (PD plan L1–L3, S6)

| Setting | Value | Reason |
|---|---|---|
| `VERILOG_DEFINES` | `PE_USE_CELLS` | Clock gates and latch words map to `sg13cmos5l_lgcp_1` / `sg13cmos5l_dlhrq_1` as `icg.v` / `lword.v` intend; the generic latch + and2 gates gave 4–5 ns clock insertion delay and hold failures at all corners (run 49988739203) |
| `EXTRA_EXCLUDED_CELLS` | `sg13cmos5l_IOPad*` | LibreLane offers ABC the pad library next to the standard cells; in run 53152127926 synthesis buffered an internal net with `sg13cmos5l_IOPadOut16mA` and global placement stopped (RSZ-2001) |
| `RUN_POST_GRT_RESIZER_TIMING` | true | Setup repair after global routing; run 49988739203 had setup WS −1.23 ns at nom_slow on SRAM `A_DOUT` → main core |
| `RUN_POST_GRT_DESIGN_REPAIR` | true | Max-slew / max-cap repair after global routing; run 50015187231 ended with slew and cap violations at all corners and setup at nom_slow 43.2 MHz after detailed routing, though post-GRT repair saw no setup violation |
| `DESIGN_REPAIR_MAX_WIRE_LENGTH`, `GRT_DESIGN_REPAIR_MAX_WIRE_LENGTH` | 400 µm | Buffers long nets regardless of the parasitic estimate; worst path in run 50863167163 ended in an o21ai_1 driving 0.372 pF |
| `DESIGN_REPAIR_MAX_SLEW_PCT` / `_CAP_PCT`, `GRT_` versions | 30 / 30 %, 20 / 20 % (were 20, 10) | Routed layout had 75 max-cap / 183 max-slew violations at nom_slow vs 13 / 9 found after global routing |
| `CLOCK_PERIOD`, `info.yaml clock_hz`, `test/test.py` clock | 20 ns / 50 MHz (was 25 ns / 40 MHz, accepted 23 Dec 2026) | The architecture 1.0 target again. At 25 ns (PD plan C2 fallback) run 51241207635 met 40 MHz with Fmax 41.9 MHz at nom_slow; runs at 20 ns missed setup there by 1.2–3.7 ns from SRAM `A_DOUT`. `mc_core` now registers its chip-bus request, which removes the SRAM → sub-core paths; post-layout 50 MHz is not confirmed yet |
| `PL_` / `GRT_RESIZER_HOLD_SLACK_MARGIN` | 0.1 / 0.1 ns (template 0.1 / 0.05; 0.15 / 0.15 tried) | 0.05 left 45 hold violations at nom_fast (run 50863167163); 0.15 put 1.93 ns of hold-delay cells on the last failing setup path (run 51145821577) |
| `PL_TIMING_DRIVEN` | true | The SRAM-output critical path crossed the die through 17 long-wire repeaters (6.85 ns); timing-driven placement pulls its logic towards the SRAM (PD plan R3, S6) |

## Sign-off checklist (per run)

- `Project.ExtendPowerStripes` log (gds.yaml summary): stripes landed per net, bar drawn, port shapes kept/removed, no warnings left unexplained.
- `check_power_grid`: OK for VPWR and VGND on the final ODB.
- LVS, KLayout DRC (precheck), routing DRC clean.
- Magic: no marker outside the macro outline; only Cnt.c inside.
- Tiny Tapeout precheck passes (pin check included).

## Open points

- Static IR drop with the macro on the full design (W1) not yet checked.
- Routing congestion around the jogs/stubs and bar (S3/S4, R1–R2) not yet checked.
- Magic guard could also fail on any rule other than Cnt.c, or on a count above the known value, once the first full-design count is known.
