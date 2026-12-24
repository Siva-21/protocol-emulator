# q_o_toggles_b4_soft_rst

`q_o[k]` follows OUTk.INV one clock after a configuration write, before the
first SOFT_RESET. The spec keeps q (and qoe) at 0 from `rst_n` until the first
SOFT_RESET.

| File | Content |
|---|---|
| `trace.vcd` | counterexample (`engine_0/trace_1.vcd` of `prove_m`), 1 step = 10 time units, clk rises at even steps |
| `trace.yw` | Yosys witness of the same trace, for replay |
| `sby_prove_m.log` | sby log of the run: setup, the CEX for output 1 and its replay, the summary lines for trace_1 and trace_10 (abc progress lines, other CEXs and the 16k `$memory` warnings removed) |
| `ast_3302.gtkw` | GTKWave view: `gtkwave trace.vcd ast_3302.gtkw` (from this folder) |

| Field | Content |
|---|---|
| Property | 3302, `ast_3302_q_zero_until_soft_reset` in `src/fv_subcore_e2e.sv`: `(!rst_n \|\| !fv_srst_seen) -> (q_o == 6'd0)`. `fv_srst_seen` is set by the first accepted CTRL write with SOFT_RESET |
| sby task / step | `prove_m` (IS_MASTER = 1), abc `pdr --keep-going`, output 1, CEX in frame 6, replay fails at step 8 (VCD time 60 is the change of `q_o`). Run of 2026-12-03. Same issue in `trace_10.vcd` of the same run (OUT2 write `0x1a96`, INV = 1, `q_o = 0x04` from time 120), not copied. RTL at commit `e811967`; props untracked (not yet committed) |
| Root cause | see below |
| Fault | RTL (`sc_out.v`) against Impl spec §4.15 / Manual §7.5 |
| Resolution | Fixed in RTL commit `1b2f419` (#14): new flop `srst_seen` in `sc_out.v` holds `q`, `qoe`, taps and `tap_oe` at 0 until the first SOFT_RESET (Impl spec v1.1 §4.13, §4.15, D-SC-21). The `qoe` gap below was real too (3303). Bench: the output model holds the same outputs, and 3826, 3828, 3902, 3903, 3908 are checked after the first SOFT_RESET. JIRA [KAN-35](https://aries-x.atlassian.net/browse/KAN-35); re-run pending |

## Spec

- Impl spec §4.15: "rst_n: every flop 0, read as state 0, entry 1, halted;
  q = qoe = 0 until the first SOFT_RESET (pads are 'none')".
- Sub-core Micro-architecture Manual §7.5: after `rst_n` all q and qoe are 0,
  every pad is released until the first SOFT_RESET, which loads each output
  with its INIT level (D-SC-15).
- Architecture §6.5 bring-up: (2) the host writes program and config, (3)
  CTRL.SOFT_RESET, (4) pin map. Config writes before the first SOFT_RESET are
  the normal order (G-07, SC-WIN-01: written only while halted, and the core
  is halted after `rst_n`), so this stimulus is reachable in every bring-up.

## Root cause

OUTk layout: [0] IDLE, [1] INV, [4:2] AUX, [6:5] INIT, [9:7] LANE, [10] OE_LANE.
Bus writes are applied at the end of the clock they arrive in. No CTRL write in
the trace, so SOFT_RESET never happens; the core stays halted.

| Time (step) | Bus write (in this clock) | OUT4.INV / OUT3.INV | u_out.mode, v | qpre | q_o | qoe_o | Note |
|---|---|---|---|---|---|---|---|
| 0 (0) | 0x74 = 0x1009, `rst_n` = 0 | 0 / 0 | VAL, 0 | 0x00 | 0x00 | 0x00 | in reset, ignored |
| 20 (2) | OUT4 (0x25) = 0x006 | 0 / 0 | VAL, 0 | 0x00 | 0x00 | 0x00 | INV = 1, AUX = 1 written |
| 40 (4) | OUT3 (0x24) = 0x002 | 1 / 0 | VAL, 0 | **0x10** | 0x00 | 0x00 | OUT4.INV applied: `qpre[4] = val ^ INV = 0 ^ 1` |
| 60 (6) | OUT3 (0x24) = 0x10a | 1 / 1 | VAL, 0 | 0x18 | **0x10** | 0x00 | `q` loads `qfin`: q_o[4] = 1, no SOFT_RESET yet |
| 80 (8) | | | | | | | check fails (3302) |

RTL (`src/sc_pair/sc_out.v`):

```verilog
// line 88: next value, INV included
qpre[k]  = val ^ c[1];          // c[1] = OUTk.INV, val = v = 0 after rst_n
...
// lines 113-133: q is loaded every clock out of reset
if (!rst_n) begin
  ... q <= 6'd0;  qoe <= 6'd0;
end else if (srst) begin
  ... q <= q_r;   qoe <= oe_r;
end else begin
  ... q <= qfin;  qoe <= qoe_n;  // lines 130, 131: no "first SOFT_RESET seen" gate
end
```

The NPART path (line 96) reaches `qfin` through INV in the same way.

## Impact

- `q_o` leaks INV before the first SOFT_RESET in every normal bring-up.
- No pad moves in the documented sequence: `qoe_o` stays 0 (only actions and
  SOFT_RESET set `oe`), and the pin map is 'none' until bring-up step 4, after
  SOFT_RESET. VER-06 holds at the pins.
- Same gap on `qoe` (line 131), not hit by this trace: a program action before
  the first SOFT_RESET (codes 1, 2, 4, 5, 6 set `oe` = 1) would drive `qoe_o` = 1
  and move a mapped pad (3303, VER-06).
- Possible fix: a flop cleared by `rst_n` and set by `srst`, and `q` / `qoe`
  held at 0 until it is set.

## Related bench change

The same trace also failed 3720 (no output change outside an entry clock). That
was a bench gap: a bus write to OUTk.INV changes q through `q_n = val ^ INV`
with no action (Impl spec §4.13). 3720 now excludes clocks after an INV change
(`fv_out_inv_q`); 3302 is unchanged.
