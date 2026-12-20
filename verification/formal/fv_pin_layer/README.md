# fv_pin_layer: formal verification of pin_layer

Formal (SymbiYosys) proofs for `src/pin_layer/` (maps 43 sources onto 15 output
pads with a push-pull / open-drain / input mode per pad, and turns 16 input pads
into IN / IN_R through a loopback mux, a two-flop synchroniser and a 0-3 clock
glitch filter; bus target 0x1800-0x181F). Spec:
`docs/Implementation_spec/Pin_layer_Implementation_Specification.pdf` (v1.0, 15 Nov 2026).

**Status (2026-12-12, RTL `e811967`):** properties coded from the approved testplan
([testplan/pin_layer_fv_testplan.md](testplan/pin_layer_fv_testplan.md)): 23 asserts,
14 assumes, 32 covers. No pin_layer RTL issues found. KAN-33 (a subcore spec conflict
on tap_oe, resolved in RTL `1b2f419`, Subcore spec v1.1 D-SC-22) affected only the
assumptions 4405 / 4408, see below. RTL unchanged since `e811967`; formal closed
(2026-12-20).

- prove (abc pdr): all 23 asserts proved unbounded (24 min). 4101 and 4102 are both
  constant 1 after `prep` (`wready_o` / `rready_o` tied), so yosys merges them into one
  check, named 4102 in the log (22 outputs).
- prove_no_oc: all 23 asserts proved without 4405 / 4408 (tap_oe = qoe of O5): no
  assert depends on them. They were over-constraints with Subcore spec v1.0 (SOFT_RESET
  cleared tap_oe, SC-OUT-05 against Impl spec §4.15) and are exact since v1.1 (D-SC-22,
  KAN-33).
- Subcore spec v1.1 (RTL `1b2f419`, KAN-33 / KAN-35) changes only the sub-core side:
  the sub-core outputs are held at 0 until its first SOFT_RESET (D-SC-21) and tap_oe =
  qoe[5] on SOFT_RESET (D-SC-22). The assumptions here still hold (4401-4404 keep the
  reset part only), so the results above stand; comments and testplan updated.
- bmc (smtbmc bitwuzla, depth 40 = 20 clocks): no failure.
- cover (smtbmc bitwuzla, depth 40): all 32 covers reached (steps 4 to 18).

Scope of the proofs (as approved with the testplan):

- `req_i` (mirror of 2401 of fv_sysbus) has no code: the other targets' selects are
  not ports here.
- 4805 is coded for LOOPBACK writes only; a FILT write is not observable without the
  input moving across the change (P-4), so it has a cover only.
- 4804 (loopback path) is checked with FILT = 0; 4802 - 4804 hold once FILT and
  LOOPBACK of the input are unchanged for 6 clocks (P-4), 4801 for 2 clocks.
- 4605 (write with no effect) checks the pad outputs; the registers and IN are
  covered by the readback / input properties.
- The TT pin rows (42xx) and the read data in W+1 (4104) are coded in
  `fv_pin_layer_e2e.sv`: they need the PAD_CFG writes / register shadows of the bus.
  There is no TT-pins interface file, as `ui_in` and `uio_in` are free.
- The e2e properties use a symbolic pad `fv_p` and input `fv_k`, and compare the ports
  with shadows of the applied writes and a sample history of input k.

## Layout

```
fv_pin_layer/
  README.md                      this file
  src/                           tracked sources
    fv_pin_layer.sby             sby job: tasks prove / prove_no_oc / bmc / cover
    fv_pin_layer.sv              top: clock/reset assumptions (multiclock), instantiates
                                 the files below, bound to pin_layer (ports = RTL ports)
    fv_pin_layer_sysbus_if.sv    sysbus interface properties only
    fv_pin_layer_host_link_if.sv host_link interface properties only (MISO)
    fv_pin_layer_subcore_if.sv   sub-core interface properties only (sources, IN / IN_R)
    fv_pin_layer_sys_ctrl_if.sv  sys_ctrl interface properties only (IRQ)
    fv_pin_layer_e2e.sv          properties across the interfaces: bus window, TT pins,
                                 input chain, data integrity
  run/                           run here; only run.sh (and .gitkeep) are tracked
    run.sh                       wrapper: sby + log
  issues/                        one folder per issue found, traces tracked
    README.md                    convention
  testplan/
    pin_layer_fv_testplan.md     property list, assumptions, spec mapping
```

## Run

Inside `pe-verif`, **from `run/`**: sby resolves the `[files]` paths against the
current directory, and `--prefix` keeps its work folders in `run/` (without it
they would be created in `src/`, next to the `.sby`).

```bash
cd verification/formal/fv_pin_layer/run
sby -f --prefix fv_pin_layer ../src/fv_pin_layer.sby          # all tasks
sby -f --prefix fv_pin_layer ../src/fv_pin_layer.sby prove    # one task
```

`run/run.sh [task ...]` does the same and tees a log.

The job runs with `multiclock on` (configuration latches and clock-gated GPIO flops
modelled exactly, pads asynchronous): one solver step is half a `clk` period, so
bmc / cover depth 40 is 20 clocks.

## Results

All in `run/`, git-ignored, replaced by the next `sby -f`:

- `fv_pin_layer_<task>/status` (`PASS` / `FAIL`), `fv_pin_layer_<task>/logfile.txt`;
- failing assertion: prove (abc pdr `--keep-going`) writes one
  `fv_pin_layer_prove/engine_0/trace_<n>.vcd` per failing output, bmc writes
  `engine_0/trace.vcd` (the log names the property label, `file:line` and step);
  cover: `engine_0/trace<N>.vcd`;
- `fv_pin_layer/status.sqlite`: sby's status database;
- `fv_pin_layer[_<tasks>].log`: the wrapper's log.

A failing property is copied to `issues/<issue_name>/` (short snake_case name of
the issue) with its trace, a `.gtkw` save file and `notes.md` ([issues/README.md](issues/README.md)). Viewing
traces: [docs/WORKFLOWS.md](../../../docs/WORKFLOWS.md#formal-trace-debug).
