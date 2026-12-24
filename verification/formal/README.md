# Formal (SymbiYosys)

Per-block formal proofs, one directory per block, `fv_<block>/`:

```
formal/fv_<block>/
  README.md                    purpose, how to run, results, issues
  src/                         tracked sources
    fv_<block>.sby             SymbiYosys job: RTL from src/<block>/<block>.f + the property files
    fv_<block>.sv              top: clock/reset assumptions, instantiates the files below,
                               bound to <block> (ports = RTL ports)
    fv_<block>_<if>_if.sv      one file per interface: properties on that interface's signals only
    fv_<block>_e2e.sv          properties across interfaces, reference model, data integrity
  run/                         run sby here; only run.sh (and .gitkeep) are tracked
    run.sh                     wrapper: sby + log
  issues/                      one folder per issue: <issue_name>/ (short snake_case name)
                               with trace.vcd, a .gtkw save file and notes.md
  testplan/
    <block>_fv_testplan.md     properties, assumptions, mapping to the spec
```

- Run **from `run/`** with `--prefix`:
  `cd verification/formal/fv_<block>/run && sby -f --prefix fv_<block> ../src/fv_<block>.sby [task]`.
  sby resolves `[files]` against the current directory (so `[files]` lists
  `../../../../src/<block>/<file>` and `../src/fv_<block>_*.sv`), and
  `--prefix` puts the work folders in `run/` (`fv_<block>_<task>/`, plus
  `fv_<block>/status.sqlite`); without it they land in `src/`.
  Template and steps: [docs/WORKFLOWS.md](../../docs/WORKFLOWS.md#formal-with-sby).
- Engines available in `pe-verif`: yices (default), bitwuzla, z3 for
  `smtbmc`; `abc pdr` for unbounded proofs. Read RTL and properties with
  `read_slang` and attach the properties with `bind`.
- Properties stay out of `src/`: the RTL that gets hardened has no formal-only code.
- Git: everything in `run/` except `run.sh` is ignored (work folders, logs,
  traces). `issues/` is tracked, its `*.vcd` / `*.fst` / `*.log` included.
- The older layout `formal/<block>/<block>.sby` (work folders `<block>_<task>/`
  next to it, still git-ignored) is superseded for new blocks.

## Status: formal closed (2026-12-20)

Formal work on RTL 1.0 is closed; further verification is DV (simulation). The RTL of
every block below is unchanged since the commit its results were obtained on.

| Block | Folder | RTL | Status |
|---|---|---|---|
| host_link | [fv_host_link/](fv_host_link/README.md) | `f71c1c8` | all 24 asserts proved, all 15 covers reached |
| sysbus | [fv_sysbus/](fv_sysbus/README.md) | `e811967` | all 29 asserts proved, all 42 covers reached |
| pin_layer | [fv_pin_layer/](fv_pin_layer/README.md) | `e811967` | all 23 asserts proved, all 32 covers reached |
| sys_ctrl | [fv_sys_ctrl/](fv_sys_ctrl/README.md) | `e811967` | all 36 asserts proved; ÷4096 cover open (cover_long timeout, the period itself is proved) |
| subcore | [fv_subcore/](fv_subcore/README.md) | `1b2f419` | short runs only: no failures observed, convergence limited by compute; full runs pending on a larger-memory machine |

### Issues and JIRAs

Every issue found by formal is resolved. sysbus and sys_ctrl had none.

| Block | Issue folder | JIRA | Fault | Resolution |
|---|---|---|---|---|
| host_link | [miso_changes_before_sck_fall](fv_host_link/issues/miso_changes_before_sck_fall/notes.md) | [KAN-24](https://aries-x.atlassian.net/browse/KAN-24) | RTL | Fixed in `f71c1c8` (#7); 1111 proved |
| host_link | none (host-rule question) | [KAN-27](https://aries-x.atlassian.net/browse/KAN-27) | spec | Host rule (CS_n high ≥ 20 clocks after a full frame) assumed in 1103 |
| subcore | [q_o_toggles_b4_soft_rst](fv_subcore/issues/q_o_toggles_b4_soft_rst/notes.md) | [KAN-35](https://aries-x.atlassian.net/browse/KAN-35) | RTL | Fixed in `1b2f419` (#14), Impl spec v1.1 D-SC-21; bench updated |
| subcore, pin_layer | none (spec conflict, seen by 3912) | [KAN-33](https://aries-x.atlassian.net/browse/KAN-33) | spec / RTL | Option (a), fixed in `1b2f419` (#14), Impl spec v1.1 D-SC-22; fv_subcore 3912 / 3913 and fv_pin_layer 4405 / 4408 updated |
| subcore | [partner_step_runs_in_32_0](fv_subcore/issues/partner_step_runs_in_32_0/notes.md) | [KAN-38](https://aries-x.atlassian.net/browse/KAN-38) | bench gap | Not reachable on the chip; assumption 3515 added, no RTL change |

### Open items (not blocking closure)

- fv_subcore: full-length prove / bmc / cover runs (limits in `fv_subcore.sby`) on a
  machine with more than 2 GB for the container; they also confirm that 3607 (KAN-38)
  passes.
- fv_subcore: prove 3515 as an assert on an `sc_pair` top (pair-level checks are out
  of scope of the `subcore` bench).
- fv_sys_ctrl: `cov_5306_first_tick4096` (needs step 4097, cover_long stops near 3845).
