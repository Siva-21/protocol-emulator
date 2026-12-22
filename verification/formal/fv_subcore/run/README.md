# fv_subcore full run, 2026-12-20 to 22 (for debug)

Logs of a full fv_subcore run, kept on this branch so someone else can debug the failures.
**Not meant to be merged**: `run/` is git-ignored on main, and these files were force-added.

- Code: `origin/main` 41fdee5 (RTL `1b2f419`, bench updated for KAN-33 / 35 / 38). `fv_subcore`
  files are the same on f6770b8, the base of this branch.
- Tools: `ghcr.io/siva-21/pe-verif:2026.10`, SBY v0.70, host with 8 cores and about 12 GB free
  (the README's 2 GB container cap was not applied).

## Status at a glance

| Task | Status | Meaning |
|---|---|---|
| `bmc_m`, `bmc_p` | **FAIL** | **4 asserts fail at step 20: real counterexamples, debug below** |
| `cover_m_b` | **FAIL** | `cov_3726_lent_row_read` not reached on the master in 30 clocks: **check, see below** |
| `cover_p_a` | FAIL (expected) | all reachable covers reached; the 3 not reached cannot be in this setup (see below) |
| `cover_p_b` | PASS | 39 covers reached |
| `cover_m_a` | TIMEOUT | 26 reached; only 3205 / 3206 not reached (first tick at 256 / 4096 clocks, beyond the depth) |
| 8 `prove_*` | TIMEOUT | no counterexample; 52 asserts proved in total; 8 h gave no more than 3 h |

For a **cover** task, FAIL means the solver searched the full depth (60 steps = 30 clocks) and a
cover was never reached: no assert failed and there is no counterexample.

## 1. bmc failures (open, to debug)

Both configurations fail the same 4 asserts at step 20 (about 10 clocks after reset):

| Assert | File:line | Checks |
|---|---|---|
| `ast_3115_rdata_in_w_plus_1` | `src/fv_subcore_e2e.sv:1281` | `rdata_o` in the clock after a read equals the model (`fv_rd_exp_q`) |
| `ast_3606_dbg_event_register` | `src/fv_subcore_e2e.sv:1372` | read of 0x0F (event register) |
| `ast_3813_event_register` | `src/fv_subcore_e2e.sv:1753` | event register captures E0-E3, T1P, T1C, T2P, T2C, ERR |
| `ast_3818_timer_p_c_events` | `src/fv_subcore_e2e.sv:1790` | timer P / C bits in the event register |

**What the traces show** (read from the VCDs, last clock before the failure; not yet confirmed
in GTKWave): both are a read of **0x0F, the event register**. Layout
`{7'd0, ERR, T2C, T2P, T1C, T1P, E3..E0}`. The only difference is **bit 4, T1P (timer 1 period
event)**: the model expects it set and the RTL returns 0.

| Trace | `fv_rd_addr_q` | RTL `rdata_o` | Model `fv_rd_exp_q` | Difference |
|---|---|---|---|---|
| `fv_subcore_bmc_m/engine_0/trace.vcd` (IS_MASTER = 1) | 0x0F | 0x020 (T1C) | 0x030 (T1C + T1P) | T1P |
| `fv_subcore_bmc_p/engine_0/trace.vcd` (IS_MASTER = 0) | 0x0F | 0x00F (E3..E0) | 0x01F (E3..E0 + T1P) | T1P |

So one root cause most likely explains all four asserts: timer 1's period event, either in the
RTL or in the reference model. Where to look:

- **Model:** `fv_t1_mp` (`src/fv_subcore_e2e.sv:608`):
  `fv_t1_run && fv_t1_tick && (fv_t1_cnt == fv_t1_per_eff)`, which is registered into `fv_evr_t1p`.
- **RTL:** `src/sc_pair/sc_tmr.v`, where `mp` is registered into `evr_p` (line 87), the T1P bit of
  the event register.
- **Spec:** SC-TMR-01 (a free-running period is PER + 1 ticks, P at the end of a period). Check the
  tick / prescaler and the reload count in the trace: when does T1 reach PER, and is that clock a tick?

Debug steps:

1. Open the trace in GTKWave (see `docs/WORKFLOWS.md`, section "Formal trace debug"), from `run/`:
   `gtkwave fv_subcore_bmc_m/engine_0/trace.vcd`. Add `clk`, `rst_n`, `addr_i`, `fv_rd_q`,
   `fv_rd_addr_q`, `rdata_o`, `fv_rd_exp_q`, `fv_evr_t1p`, `fv_t1_mp`, `fv_t1_cnt`, `fv_t1_tick`,
   `fv_t1_run`, and in the RTL timer 1 instance `u_t1` (`sc_tmr`, `IS_T1 = 1`): `mp`, `evr_p` and its count, plus the CTRL / T1 config writes.
   The `fv_dbg_*` signals show offsets, micro-ops and run state as text (Data Format > ASCII).
2. Decide RTL vs model, then file the issue as `../issues/<issue_name>/` (trace, `.gtkw`, `notes.md`),
   per `../issues/README.md`.
3. Quick re-check after a fix: `bmc_m` / `bmc_p` reach step 20 in about 2 h 10 min and 2 h 50 min
   (`run.sh bmc_m bmc_p`). For a faster loop, lower `bmc: depth` from 80 to about 24 locally.

`trace.yw` (Yosys witness) and `trace_tb.v` (Verilog testbench of the trace) are next to each VCD
for replay.

## 2. cover_m_b: cov_3726_lent_row_read not reached (check)

`cov_3726_lent_row_read` (`src/fv_subcore_subcore_if.sv:220`) is not reached on the **master**
(IS_MASTER = 1) at full depth 60 (30 clocks), but is reached on the partner (`cover_p_b` PASS).
Either a master can never do this, and the cover should be limited to the partner, or an assumption
rules out something it needs. There is no trace, only the log `fv_subcore_cover_m_b/logfile.txt`.

## 3. cover_p_a: the 3 covers not reached are expected

- `cov_3504_split_32` requires `IS_MASTER != 0`, so it cannot be reached in the partner setup.
- `cov_3205_first_tick256` and `cov_3206_first_tick4096` need 256 / 4096 clocks, far beyond the
  30-clock cover depth (also not reached in `cover_m_a`).

## 4. prove tasks: no counterexample, the engine stalls

`abc pdr` found no counterexample in any prove task. Proved per task (the same in both runs):

| Task | Asserts | Proved |
|---|---|---|
| `prove_m_a` | 31xx-36xx, 39xx | 20 |
| `prove_m_b` | 37xx | 8 |
| `prove_m_c` | 38xx | 0 |
| `prove_p_a1` | 31xx-35xx, 39xx | 12 |
| `prove_p_a2` | 360x | 2 |
| `prove_p_a3` | 361x-369x | 0 |
| `prove_p_b` | 37xx | 10 |
| `prove_p_c` | 38xx | 0 |

Raising the limit from 185 min to 8 h 15 min (sby) / 8 h (pdr) proved nothing more, so the method is
the limit, not time. Ideas: fix the bmc failure first (a model error can also block proofs); try
k-induction (`smtbmc` in prove mode); add helper invariants; shrink the model (e.g. FIFO depth).

## Runs and files

**Run 1** (2026-12-20/21, commit `08bddaa` of this branch): all 14 split tasks, 3 at a time,
limits as in `../src/fv_subcore.sby`. The machine slept for about 5.5 h; sby limits use a monotonic
clock, which stops during suspend, so the results are not affected.

```bash
printf "%s\n" bmc_m bmc_p prove_m_a prove_m_b prove_m_c prove_p_a1 prove_p_a2 prove_p_a3 \
  prove_p_b prove_p_c cover_m_a cover_m_b cover_p_a cover_p_b | xargs -P 3 -n 1 bash run.sh
```

**Run 2** (2026-12-21/22, rerun of the 9 that timed out; `cover_m_a` skipped): all at once, with
these limits raised in a local, uncommitted copy of `fv_subcore.sby` (the values are in each
task's `config.sby`): `ps: timeout 29700`, `ps: abc --keep-going pdr -T 28800`, `cs: timeout 29700`.

```bash
printf "%s\n" prove_m_a prove_m_b prove_m_c prove_p_a1 prove_p_a2 prove_p_a3 prove_p_b prove_p_c \
  cover_p_a | xargs -P 9 -n 1 bash run.sh
```

The `prove_*` and `cover_p_a` folders here are from **run 2**; their run-1 logs are in commit `08bddaa`.
The others (`bmc_*`, `cover_m_a`, `cover_m_b`, `cover_p_b`) are from run 1.

Kept per task: `logfile.txt`, `status`, `PASS` / `FAIL` / `TIMEOUT`, `config.sby`,
`engine_0/logfile.txt` and the wrapper log `fv_subcore_<task>.log`; for `bmc_*` also the
counterexample (`engine_0/trace.vcd`, `trace.yw`, `trace.smtc`, `trace_tb.v`). Not kept: `model/`,
`src/` copies and cover traces (regenerate with `run.sh <task>`).
