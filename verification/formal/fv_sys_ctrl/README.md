# fv_sys_ctrl: formal verification of sys_ctrl

Formal (SymbiYosys) proofs for `src/sys_ctrl/` (the system controller: bus target
0x1C00–0x1C0F with ID, SYS_CTRL, RUN_MASK, IRQ, DOORBELL and EVENTS, the shared
12-bit prescaler with ÷16 / ÷256 / ÷4096 ticks, the main core's run flop, the
sub-core run and halt strobes, the IRQ and doorbell flops, and the combinational
WAIT vector). Spec:
`docs/Implementation_spec/System_control_implementation_specification_v1.2.pdf` (v1.2).

**Status (2026-12-14, RTL `e811967`):** properties coded from the approved testplan
([testplan/sys_ctrl_fv_testplan.md](testplan/sys_ctrl_fv_testplan.md)): 36 asserts,
6 assumes, 37 covers.

- prove (abc pdr): all 36 asserts proved unbounded. prove_no_sc gives the same
  result without the sub-core status assumptions 5308–5312, so no assert depends
  on them.
- bmc (smtbmc bitwuzla, depth 40): pass.
- cover (smtbmc, depth 260): all 36 covers reached (steps 2 to 258).
- cover_long (depth 4100): `cov_5306_first_tick4096` not reached; the task
  stops at its 2-hour limit near step 3845 (needs 4097). Left open: the ÷4096
  period itself (5306) is proved by prove.
- No issues, no JIRAs. RTL unchanged since `e811967`; formal closed (2026-12-20).
- 5801 first failed in the reset clock (the IRQ flop is held
  at 0 there); the assert and the testplan row now apply to clocks out of reset.
- 5508–5511 (two-copy checks in the testplan) are coded on a single trace: no
  effect in W+1 for 5508/5509, a keyed comparison with symbolic keys for
  5510/5511 (as fv_sysbus 2502).

## Layout

```
fv_sys_ctrl/
  README.md                    this file
  src/                         tracked sources
    fv_sys_ctrl.sby            sby job: tasks prove / prove_no_sc / bmc / cover /
                               cover_long
    fv_sys_ctrl.sv             top: clock/reset assumptions, instantiates the
                               files below, bound to sys_ctrl (ports = RTL ports)
    fv_sys_ctrl_sysbus_if.sv   sysbus (bus target port) properties only
    fv_sys_ctrl_main_ss_if.sv  main_ss properties only (mc_run_o)
    fv_sys_ctrl_subcore_if.sv  sub-core properties only: strobes, ticks, status
                               (mirrors fv_subcore_sys_ctrl_if.sv)
    fv_sys_ctrl_pin_layer_if.sv  pin layer properties only (irq_o, mirrors
                               fv_pin_layer_sys_ctrl_if.sv)
    fv_sys_ctrl_e2e.sv         properties across the ports: register window, run
                               control, prescaler, IRQ, doorbell, WAIT vector
  run/                         run here; only run.sh (and .gitkeep) are tracked
    run.sh                     wrapper: sby + log
  issues/                      one folder per issue found, traces tracked
    README.md                  convention
  testplan/
    sys_ctrl_fv_testplan.md    property list, assumptions, spec mapping
```

## Run

Inside `pe-verif`, **from `run/`**: sby resolves the `[files]` paths against the
current directory, and `--prefix` keeps its work folders in `run/` (without it
they would be created in `src/`, next to the `.sby`).

```bash
cd verification/formal/fv_sys_ctrl/run
sby -f --prefix fv_sys_ctrl ../src/fv_sys_ctrl.sby          # all tasks
sby -f --prefix fv_sys_ctrl ../src/fv_sys_ctrl.sby prove    # one task
```

`run/run.sh [task]` does the same and tees a log. `prove_no_sc` is `prove` without
5308–5312; `cover` leaves `cov_5306_*` to `cover_long` (the first ÷4096 tick is at
step 4097).

## Results

All in `run/`, git-ignored, replaced by the next `sby -f`:

- `fv_sys_ctrl_<task>/status` (`PASS` / `FAIL`), `fv_sys_ctrl_<task>/logfile.txt`;
- failing assertion: prove (abc pdr `--keep-going`) writes one
  `fv_sys_ctrl_prove/engine_0/trace_<n>.vcd` per failing output, bmc writes
  `engine_0/trace.vcd` (the log names the property label, `file:line` and step);
  cover: `engine_0/trace<N>.vcd`;
- `fv_sys_ctrl/status.sqlite`: sby's status database;
- `fv_sys_ctrl[_<task>].log`: the wrapper's log.

A failing property is copied to `issues/<issue_name>/` (short snake_case name of
the issue) with its trace, a `.gtkw` save file and `notes.md` ([issues/README.md](issues/README.md)). Viewing
traces: [docs/WORKFLOWS.md](../../../docs/WORKFLOWS.md#formal-trace-debug).
