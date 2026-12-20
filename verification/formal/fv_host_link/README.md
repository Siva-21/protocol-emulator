# fv_host_link: formal verification of host_link

Formal (SymbiYosys) proofs for `src/host_link/` (SPI target that turns one 40-bit
frame into one 16-bit bus access as master 0). Spec:
`docs/Implementation_spec/Host_link_implementation_spec.pdf` (frozen 7 Nov 2026).

**Status (2026-11-24, RTL `f71c1c8`):** properties coded from the approved testplan
([testplan/host_link_fv_testplan.md](testplan/host_link_fv_testplan.md)): 24 asserts,
11 assumes, 15 covers.

- prove (abc pdr): all 24 asserts proved unbounded. 1111 failed on RTL `e811967`
  (MISO changes at the read-window opening) and is fixed in KAN-24, see
  [issues/miso_changes_before_sck_fall/](issues/miso_changes_before_sck_fall/).
- cover (smtbmc, depth 650): all 15 covers reached (steps 7 to 585).
- The over-constraints 1221/1222 (ready only on a request) are removed; the results
  above are without them.
- The results use the KAN-27 host rule (1103: CS_n high for at least 20 clocks after a
  full frame) and ready within 10 clocks (1201/1202: CRC busy, 8 bits + 2 stuff bits).
- RTL unchanged since `f71c1c8`; formal closed (2026-12-20).

Issues (all resolved):

| Issue folder | JIRA | Fault | Resolution |
|---|---|---|---|
| [miso_changes_before_sck_fall](issues/miso_changes_before_sck_fall/notes.md) | [KAN-24](https://aries-x.atlassian.net/browse/KAN-24) | RTL | Fixed in `f71c1c8` (#7): `miso_en` updated only on SCK falls; 1111 proved |
| none (host-rule question) | [KAN-27](https://aries-x.atlassian.net/browse/KAN-27) | spec | Host keeps CS_n high ≥ 20 clocks after a full frame; assumed in 1103 |

## Layout

```
fv_host_link/
  README.md                 this file
  src/                      tracked sources
    fv_host_link.sby        sby job: tasks prove / bmc / cover
    fv_host_link.sv         top: clock/reset assumptions, instantiates the files
                            below, bound to host_link (ports = RTL ports)
    fv_host_link_host_if.sv     host (SPI) interface properties only
    fv_host_link_sysbus_if.sv   system bus interface properties only
    fv_host_link_e2e.sv         properties across both interfaces, data integrity
  run/                      run here; only run.sh (and .gitkeep) are tracked
    run.sh                  wrapper: sby + log
  issues/                   one folder per issue found, traces tracked
    README.md               convention
  testplan/
    host_link_fv_testplan.md   property list, assumptions, spec mapping
```

## Run

Inside `pe-verif`, **from `run/`**: sby resolves the `[files]` paths against the
current directory, and `--prefix` keeps its work folders in `run/` (without it
they would be created in `src/`, next to the `.sby`).

```bash
cd verification/formal/fv_host_link/run
sby -f --prefix fv_host_link ../src/fv_host_link.sby          # all tasks
sby -f --prefix fv_host_link ../src/fv_host_link.sby prove    # one task
```

`run/run.sh [task]` does the same and tees a log.

## Results

All in `run/`, git-ignored, replaced by the next `sby -f`:

- `fv_host_link_<task>/status` (`PASS` / `FAIL`), `fv_host_link_<task>/logfile.txt`;
- failing assertion: prove (abc pdr `--keep-going`) writes one
  `fv_host_link_prove/engine_0/trace_<n>.vcd` per failing output, bmc writes
  `engine_0/trace.vcd` (the log names the property label, `file:line` and step);
  cover: `engine_0/trace<N>.vcd`;
- `fv_host_link/status.sqlite`: sby's status database;
- `fv_host_link[_<task>].log`: the wrapper's log.

A failing property is copied to `issues/<issue_name>/` (short snake_case name of
the issue) with its trace, a `.gtkw` save file and `notes.md` ([issues/README.md](issues/README.md)). Viewing
traces: [docs/WORKFLOWS.md](../../../docs/WORKFLOWS.md#formal-trace-debug).
