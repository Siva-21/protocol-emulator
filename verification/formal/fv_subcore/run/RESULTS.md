# fv_subcore full run, 2026-12-20/21 (for debug)

Run on `origin/main` 41fdee5 (RTL `1b2f419` + bench for KAN-33/35/38), pe-verif:2026.10, SBY v0.70,
14 split tasks, 3 in parallel, no memory cap (≈ 12 GB free on the host). Launched from `run/` with:

    printf "%s\n" bmc_m bmc_p prove_m_a prove_m_b prove_m_c prove_p_a1 prove_p_a2 prove_p_a3 \
      prove_p_b prove_p_c cover_m_a cover_m_b cover_p_a cover_p_b | xargs -P 3 -n 1 bash run.sh

Kept here (normally git-ignored): per task `logfile.txt`, `status`, `PASS`/`FAIL`/`TIMEOUT`,
`config.sby`, `engine_0/logfile.txt`, the wrapper logs `fv_subcore_<task>.log`, and the bmc
counterexamples (`fv_subcore_bmc_{m,p}/engine_0/trace.{vcd,yw,smtc}`, `trace_tb.v`). Not kept:
`model/`, `src/` copies, cover traces (regenerate with `run.sh <task>`).

## Open: bmc failures (both IS_MASTER = 1 and 0), step 20 (≈ 10 clocks)

| Assert | File |
|---|---|
| `ast_3115_rdata_in_w_plus_1` | fv_subcore_e2e.sv:1281 |
| `ast_3606_dbg_event_register` | fv_subcore_e2e.sv:1372 |
| `ast_3813_event_register` | fv_subcore_e2e.sv:1753 |
| `ast_3818_timer_p_c_events` | fv_subcore_e2e.sv:1790 |

All four check `rdata_o` of a read, three of them the event register (0x0F): likely one root
cause, RTL or reference model not yet determined. Traces: `fv_subcore_bmc_m/engine_0/trace.vcd`,
`fv_subcore_bmc_p/engine_0/trace.vcd`.

## Open: cover_m_b FAIL

`cov_3726_lent_row_read` (fv_subcore_subcore_if.sv:220) unreached at full depth 60 (30 clocks)
for IS_MASTER = 1 (reached on the partner, cover_p_b PASS): unreachable on a master, or
over-constrained.

## Other results

| Task | Status | Detail |
|---|---|---|
| prove_m_a / m_b / m_c | TIMEOUT | proved 20 / 8 / 0, CEX 0 |
| prove_p_a1 / a2 / a3 / b / c | TIMEOUT | proved 12 / 2 / 0 / 10 / 0, CEX 0 |
| cover_m_a | TIMEOUT | 26 reached; 3205, 3206 (first tick 256 / 4096) unreached |
| cover_p_a | TIMEOUT | 26 reached; 3205, 3206, 3504_split_32 unreached |
| cover_p_b | PASS | 39 reached |
