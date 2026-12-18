# partner_step_runs_in_32_0

A partner sub-core (IS_MASTER = 0) that has a STEP armed when `m_split_i`
changes to 32/0 still executes that step in the first 32/0 clock: the state
machine advances and the entry micro-ops fire. The Requirements, the
Architecture and the Impl spec prose hold a 32/0 partner halted with its datapath
and outputs idle; the Impl spec §4.3 equations (which the RTL follows) let an
armed step run. Spec conflict: a decision is needed before the RTL or the bench
changes.

| File | Content |
|---|---|
| `trace.vcd` | counterexample (`engine_0/trace_14.vcd` of `prove_p_a2`), 1 step = 10 time units, clk rises at even steps |
| `trace.yw` | Yosys witness of the same trace, for replay |
| `sby_prove_p_a2.log` | sby log of the run: setup, the CEX for output 14 and its simulation, the summary (abc progress lines and the `$memory` warnings removed) |
| `ast_3607.gtkw` | GTKWave view: `gtkwave trace.vcd ast_3607.gtkw` (from this folder); markers at 60 / 80 / 100 |

| Field | Content |
|---|---|
| Property | 3607, `ast_3607_read_no_side_effect` in `src/fv_subcore_e2e.sv`: `fv_rd_q -> (... ntf_o == (fv_ntf != 3'd0) ...)`. The failure comes from the model's run control (`fv_running`, `fv_subcore_e2e.sv:293`), which blocks every step while `m_split_i` = 32/0 |
| sby task / step | `prove_p_a2` (IS_MASTER = 0, asserts 360x), abc `pdr --keep-going`, output 14, CEX in frame 5, fails at step 12. Run of 2026-12-09. RTL at commit `e811967`; props untracked (not yet committed) |
| Other properties failing on the same cause | partner only: 3115, 3602, 3606 (`dbg_counter`, `dbg_sb_sr`, `dbg_t1_count`, `dbg_t2_count`), 3609, 3610, 3612, 3614, 3616, 3617, 3618, 3713, 3720, 3721, 3722, 3726: every partner trace of `prove_p_a`, `prove_p_a1-3` and `prove_p_b` has a STEP armed before the change to 32/0 (except the 3302 / 3908 traces) |
| Root cause | see below |
| Fault | Spec: Impl spec §4.3 equations against Impl spec §5 (F2 note, D-SC-8), Requirements SC-PRG-03 and Architecture §4.10 |
| Resolution | open: spec owner to decide. JIRA: TBD |

## Spec

- Impl spec §4.3 (run control equations), followed by the RTL:
  `force = !IS_MASTER & m_split == 32`, `halted_eff = halted_q | force`,
  `running = !halted_eff | step_q`, `act = running & entry`,
  `step_q_n = ctrl.STEP & halted_eff & !run_src & !force`.
  `force` blocks a new STEP, not a `step_q` already set.
- Impl spec §5 (F2 run control): "A 32/0 partner is forced to HALTED and ignores
  run and STEP (D-SC-8)". Decision table: D-SC-8 "32/0 partner held halted, run
  and STEP ignored".
- Requirements SC-PRG-03 (pair modes): in 2 (32/0) the partner fetches nothing and
  its sequencer is "held halted; its datapath and outputs idle".
- Architecture §4.10 (split table): 32/0 partner "halted; its datapath stays idle".

## Root cause

Bus writes are applied at the end of the clock they arrive in. `m_heff_i` = 1
throughout (the master is halted), so `m_split_i` may change (assumption 3509).

| Time | Bus (this clock) | `m_split_i` | force_h | halted_q | step_q | running / act | `u` (micro-ops) | ntf / ntf_o | Model (`fv_dbg_run`, `fv_ntf`) |
|---|---|---|---|---|---|---|---|---|---|
| 20, 40 | EVU0, PROG_R01_LO writes | 16/16 | 0 | 1 | 0 | 0 / 0 | 0 | 0 / 0 | HALTED, 0 |
| 60 | CTRL = `0x6404` (STEP only) | 16/16 | 0 | 1 | 0 | 0 / 0 | 0 | 0 / 0 | HALTED, 0: STEP accepted, step armed |
| 80 | read EVU1 (`0x1E`) | **32/0** | **1** | 1 | **1** | **1 / 1** | **`0x1000001`** (NOP, NTF2) | 0 / 0 | HELD32, 0: no step |
| 100 | read EVU1 | 32/0 | 1 | 1 | 0 | 0 / 0 | 0 | **2 / 1** | HELD32, 0: read data clock |
| 120 | | | | | | | | | 3607 fails: `ntf_o` = 1, model NTF = 0 |

The partner is in 32/0 from time 80 and `halted_o` stays 1 throughout (3710
`held_halted` holds), but in the clock at 80 it executes state 0 as a STEP: `act`
fires NTF2, and `entry` drops to 0 at 100 (state 0 waits on itself). From then on
every model value derived from the run state differs from the RTL.

RTL (`src/sc_pair/sc_seq.v`):

```verilog
assign force_h = (m_split_i == 2'd2);                    // line 92: 32/0 partner (D-SC-8)
assign halted_eff = halted_q | force_h;                  // line 96
wire running = ~halted_eff | step_q;                     // line 97: step_q not gated by force_h
wire act     = running & entry;                          // line 98
assign u = act ? ((32'd1 << f_opa) | (32'd1 << f_opb)) : 32'd0;  // line 139
wire step_n    = ctrl[2] & halted_eff & ~run_src & ~force_h;     // line 174: only a new STEP is blocked
```

Bench (`src/fv_subcore_e2e.sv:293`):

```systemverilog
fv_running = !fv_partner_m32 && (!fv_halted || fv_step_q);   // no step in 32/0
```

## Impact

- In the first 32/0 clock the partner executes one state and fires its entry
  micro-ops (NTF, SA / SB, timers, counter, FIFO pushes and pops, pin actions,
  HALT) while the master already owns all 32 rows. The traces show NTF, SB
  shifts, T1 / T2 starts, counter loads, FIFO B writes and output changes.
- The state and entry flag move, so the partner leaves 32/0 in a different state
  from the one it was halted in.
- Reachable: a STEP to the partner followed one clock later by the master's
  SEQ_CFG.SPLIT write to 32/0 (two host writes on consecutive clocks).

## Options

1. "Held halted" wins (Requirements, Architecture, D-SC-8): RTL change,
   `running = ~halted_eff | (step_q & ~force_h)` (and `step_q` cleared when
   `force_h` is set); Impl spec §4.3 `running` equation updated the same way.
   Bench unchanged.
2. The §4.3 equations win: the bench's `fv_running` becomes
   `!fv_halted_eff || fv_step_q`; Impl spec §5 / D-SC-8 reworded to "a STEP
   written while in 32/0 is ignored; a step armed in the clock before still runs".

After the decision, 3710 `partner_32_state_holds` is the direct check of the rule.
