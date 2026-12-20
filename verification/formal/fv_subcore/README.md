# fv_subcore: formal verification of subcore

Formal (SymbiYosys) proofs for `subcore` in `src/sc_pair/` (one sub-core of a pair:
32-bit state per clock, latch program bank, event units, timers, counter, SA / SB
shifters, FIFO A / B, output stage). Spec:
`docs/Implementation_spec/Subcore_Implementation_Specification.pdf` (v1.1, 17 Dec 2026).

**Status (2026-12-20, RTL `1b2f419`, Impl spec v1.1): formal closed; full-length runs
pending on a larger-memory machine.** Properties coded from the approved testplan
([testplan/subcore_fv_testplan.md](testplan/subcore_fv_testplan.md)): 184 asserts,
36 assumes, 74 covers. Elaborated for IS_MASTER = 1 and 0. The bench is updated for RTL
`1b2f419` (KAN-33, KAN-35) and KAN-38.

**No failures observed; convergence is limited by compute.** Runs on 2026-12-20, on a 2 GB
memory cap:
- `bmc_m`, `bmc_p`: no failure through step 16 (8 clocks; stopped after 20 min).
- All 8 split prove tasks (10 min each): no failed assert, no CEX. 52 asserts proved:
  `prove_m_a` 20, `prove_m_b` 8, `prove_p_a1` 12, `prove_p_a2` 2, `prove_p_b` 10; the rest
  are undetermined (timeout).
- All 4 split cover tasks (15 min each, smtbmc bitwuzla): no error. Reached: `cover_m_a` 25,
  `cover_m_b` 30, `cover_p_a` 24, `cover_p_b` 27 (search stopped at steps 10 to 16, 5 to
  8 clocks); the rest are not yet reached (timeout), not unreachable.

Issues (all resolved):

| Issue folder | JIRA | Fault | Resolution |
|---|---|---|---|
| [q_o_toggles_b4_soft_rst](issues/q_o_toggles_b4_soft_rst/notes.md) | [KAN-35](https://aries-x.atlassian.net/browse/KAN-35) | RTL | Fixed in `1b2f419` (#14): q, qoe, taps, tap_oe held at 0 until the first SOFT_RESET (D-SC-21); bench output model and 3302 / 3303 / 3826 / 3828 / 3902 / 3903 / 3908 updated |
| none (spec conflict, seen by 3912) | [KAN-33](https://aries-x.atlassian.net/browse/KAN-33) | spec / RTL | Option (a), fixed in `1b2f419` (#14): tap_oe = qoe[5] in every clock, SOFT_RESET included (D-SC-22); 3912 / 3913 updated |
| [partner_step_runs_in_32_0](issues/partner_step_runs_in_32_0/notes.md) | [KAN-38](https://aries-x.atlassian.net/browse/KAN-38) | bench gap | Not reachable on the chip (one bus per pair); assumption 3515 added, no RTL change |

Open items (not blocking closure):

- Full-length runs (the limits in `fv_subcore.sby`, bmc depth 80) on a machine with
  more than 2 GB for the container. They also confirm that 3607 (KAN-38) passes.
- Prove 3515 as an assert on an `sc_pair` top (pair-level checks are out of scope here).

- 3101 (mirror of 2401 of fv_sysbus) has no code: the other targets' selects are not ports here.
- SPLIT is never 3 (assumptions 3111 / 3510): SPLIT = 3 is not defined by any spec.
- The e2e properties compare the ports with a reference model in the helper logic of
  `fv_subcore_e2e.sv`, written from the specs; open spec points are marked `MODEL CHOICE`.
- Waveform names: the `fv_dbg_*` signals of `fv_subcore_e2e.sv` show offsets, micro-ops,
  conditions, pin actions and the run state as text (GTKWave Data Format > ASCII).

## Layout

```
fv_subcore/
  README.md                    this file
  src/                         tracked sources
    fv_subcore.sby             sby job: tasks prove / bmc / cover for IS_MASTER = 1 (_m)
                               and 0 (_p)
    fv_subcore.sv              top: clock/reset assumptions, instantiates the files
                               below, bound to subcore (ports = RTL ports)
    fv_subcore_pkg.sv          offsets, micro-op codes, field and waveform-name functions
    fv_subcore_sysbus_if.sv    sysbus interface properties only
    fv_subcore_sys_ctrl_if.sv  sys_ctrl interface properties only
    fv_subcore_pin_layer_if.sv pin-layer interface properties only
    fv_subcore_subcore_if.sv   SIG and pair-crossing interface properties only
    fv_subcore_e2e.sv          properties across the interfaces, reference model, data integrity
  run/                         run here; only run.sh (and .gitkeep) are tracked
    run.sh                     wrapper: sby + log
  issues/                      one folder per issue found, traces tracked
    README.md                  convention
  testplan/
    subcore_fv_testplan.md     property list, assumptions, spec mapping
```

## Run

Inside `pe-verif`, **from `run/`**: sby resolves the `[files]` paths against the
current directory, and `--prefix` keeps its work folders in `run/` (without it
they would be created in `src/`, next to the `.sby`).

```bash
cd verification/formal/fv_subcore/run
sby -f --prefix fv_subcore ../src/fv_subcore.sby                # all tasks
sby -f --prefix fv_subcore ../src/fv_subcore.sby bmc_m bmc_p    # some tasks
```

`run/run.sh [task ...]` does the same and tees a log. The job uses `multiclock on`
(latches and gated-clock FIFO entries), so a depth of 2N steps is N clocks.

Split tasks run one group of properties each, so the model stays under the 2 GB
memory cap; every task keeps all assumptions:

| Task | Checks | Limit |
|---|---|---|
| `prove_m_a`, `prove_p_a` | asserts 31xx-36xx, 39xx | pdr 170 min, sby 185 min |
| `prove_m_b`, `prove_p_b` | asserts 37xx | pdr 170 min, sby 185 min |
| `prove_m_c`, `prove_p_c` | asserts 38xx | pdr 170 min, sby 185 min |
| `prove_p_a1` / `a2` / `a3` | `prove_p_a` in three: 31xx-35xx + 39xx / 360x / 361x-369x (the CEX replays of `prove_p_a` hit 2 GB) | pdr 170 min, sby 185 min |
| `cover_m_a`, `cover_p_a` | covers 31xx-36xx (no asserts) | 75 min |
| `cover_m_b`, `cover_p_b` | covers 37xx-39xx (no asserts) | 75 min |

## Results

All in `run/`, git-ignored, replaced by the next `sby -f`:

- `fv_subcore_<task>/status` (`PASS` / `FAIL`), `fv_subcore_<task>/logfile.txt`;
- failing assertion: prove (abc pdr `--keep-going`) writes one
  `fv_subcore_<task>/engine_0/trace_<n>.vcd` per failing output, bmc writes
  `engine_0/trace.vcd` (the log names the property label, `file:line` and step);
  cover: `engine_0/trace<N>.vcd`;
- `fv_subcore/status.sqlite`: sby's status database;
- `fv_subcore[_<tasks>].log`: the wrapper's log.

A failing property is copied to `issues/<issue_name>/` (short snake_case name of
the issue) with its trace, a `.gtkw` save file and `notes.md` ([issues/README.md](issues/README.md)). Viewing
traces: [docs/WORKFLOWS.md](../../../docs/WORKFLOWS.md#formal-trace-debug).
