# tb/subcore: protocol-program testbench for the sub-core

cocotb + Verilator testbench that loads a protocol program (assembled by `proto-asm`
from `software/`) into the real sub-core RTL and checks the protocol at the pads.

**Status (2026-12-21):** environment built; UART TX and RX tests (random and directed)
pass on proto-asm v0.5, including a program split over `sc0`/`sc1`. No open findings.

**Scope:** one sub-core pair, `sc0` + `sc1`, with the pin layer and the prescaler. The
other pair (`sc2`/`sc3`) is the same RTL, so it is not repeated here; everything outside
the pair (main core, host link, the second pair, the whole chip) is chip-top scope. An
Image that writes `sc2`, `sc3` or the main core is refused by the loader.

## Run

Everything runs in the `pe-verif` image ([docker/](../../docker/README.md)):

```bash
verification/docker/pe-shell.sh          # from the repo root
cd verification/tb/subcore
make                                     # every test once, random seed
```

The first `make` builds the Verilator model and `proto-asm`. At the end, cocotb
prints a PASS/FAIL table, and a summary report is written (see below), also when
tests fail.

| To | Command |
|---|---|
| run every test | `make` |
| run one test (name filter, regex) | `make TEST=test_uart_rx` |
| run one variant | `make TEST='test_uart_tx/prog=uart_tx/core=sc0/feed=burst'` |
| run only directed tests | `make TEST=directed` |
| repeat a run exactly | `make SEED=1234 TEST='…'` (the seed is printed at the top of every run) |
| test another program (path from the repo root) | `make TEST=test_uart_tx PROGRAM=software/proto_asm/examples/my_tx.s` |
| get waveforms | `make clean`, then `make WAVES=1 TEST='…'`, then `gtkwave dump.fst` (`make clean` again to go back to a faster build without tracing) |
| run many seeds, in parallel | `python3 scripts/run_seeds.py --seeds 50` |
| … only some tests | `python3 scripts/run_seeds.py --seeds 50 --test test_uart_rx --jobs 8` |
| … and record it in [Results](#results) | `python3 scripts/run_seeds.py --seeds 8 --update-readme` |

**What a run leaves** (all git-ignored):

| Where | What |
|---|---|
| `verification/reports/tb_subcore/<date>_<time>_<commit>.md` | **summary report** of every `make` and `run_seeds.py`: command, branch and commit (`-dirty` if the TB, programs or RTL have uncommitted changes), proto-asm version, seeds, pass/fail per test, the command that repeats each failure, coverage and its holes. Kept, one file per run; `latest.md` is a copy of the last one |
| `results.xml` | pass/fail per test |
| `sim_build/out/images/<program>_<core>.pei` and `.lst` | the Image each test loaded and its listing (every state and setting with its encoding); `_chip` for a chip file. Overwritten by the next run |
| `sim_build/out/cov_*.json` | coverage of the run |
| `runs/seed_<n>/` | the same, per seed, from `run_seeds.py`, plus `sim.log` |
| `dump.fst` | waveforms, with `WAVES=1` |

`run_seeds.py` prints pass/fail per test, the `make SEED=… TEST=…` line that repeats
each failure, and the merged coverage with its holes.

## Results

The latest recorded regression, written by `run_seeds.py --update-readme` (run it at
milestones: before a PR, after a program or RTL change). Earlier results are in the git
history of this file; the full report of every run stays in `verification/reports/tb_subcore/`.
A failure is also entered in the findings table of its protocol README.

<!-- results -->
| Date | Commit | proto-asm | Seeds | Test runs | Result | Coverage |
|---|---|---|---|---|---|---|
| 2026-12-21 | `f6770b8-dirty` | 0.5.0 | 4 | 32 x 4 = 128 | all pass | 32/32 bins |

## Tests

Every test file and its tests. The testplan of each protocol has the variants,
stimulus and checks of each test.

| File | Tests | Checks |
|---|---|---|
| [env/test_env.py](env/test_env.py): the environment itself, before any protocol test is trusted | `test_image_reader` | the Image reader accepts `proto-asm` output and refuses broken files |
| | `test_bus` | bus reads/writes reach SC0, SC1 and the pin layer; unmapped addresses refused |
| | `test_load` | load, start (`CTRL.RUN` or `run_i`) and halt on either sub-core; an SVA failure fails the test |
| | `test_load_split` | an `sc0` program with `.split 24`: `sc1` is loaded (borrowed rows) but stays halted; an `sc2` Image is refused |
| [protocols/uart/test_uart.py](protocols/uart/test_uart.py) ([testplan](protocols/uart/uart_testplan.md)) | `test_uart_tx`, `test_uart_rx` | random: data, lengths, feed, baud error, jitter, errors from the seed |
| | `test_uart_tx_directed`, `test_uart_rx_directed` | directed: data corners, every frame format, ±2.5 % baud, each error case once |
| | `test_uart_tx_split` | UART TX on `sc1` (`.base 8`) next to a 24-state program on `sc0` (`.split 24`) |

Each protocol test runs on `sc0` and on `sc1`. A random test draws its cases from the
seed, so more seeds mean more cases; a directed test sends the same list on every seed.

## How it works

```
  test (cocotb)                                   hdl/tb_subcore.sv
  ┌───────────────────────────────┐  bus writes   ┌──────────────────────────────────┐
  │ image.assemble(program)       │  and reads    │ sc_pair (SC0+SC1)  sys_ctrl_psc  │
  │ tb.load(img)   ───────────────┼──────────────>│        │ q / qoe                 │
  │ tb.sc0.push_a / pop_b  (main  │               │        v                         │
  │                         core) │               │ pin_layer ──> pads (uo, uio, ui) │
  │ driver ───────────────────────┼── ui / uio ──>│                                  │
  │ monitor <─────────────────────┼─── probes ────│ pads_sva, <protocol>_sva (bound) │
  │ scoreboard, coverage          │               └──────────────────────────────────┘
  └───────────────────────────────┘
```

1. **Assemble:** every test runs `proto-asm --core scN <program>` (or, for a chip file,
   without `--core`) at its start, so it always uses the program and assembler in
   `software/` as they are now. The Image and listing go to `sim_build/out/images/`;
   `env/image.py` reads the Image (written from `software/docs/image_format.md`, CRC checked).
2. **Load:** `tb.load()` does reset, then HALT, the configuration and program sections,
   `CTRL.SOFT_RESET`, the pad sections, and RUN (architecture §6.5). This is done
   through the bus only, with no backdoor. A core whose rows are borrowed (`.split`) is
   halted and reset too, but only the cores the Image targets are started.
3. **Run:** the test plays the main core (FIFO A pushes, FIFO B pops) and the external
   device (driver on the input pad). Timing, frame length, pins and state numbers come
   from the Image metadata, never hard-coded.
4. **Check:**
   - a monitor decodes the pad, written from the protocol standard;
   - a scoreboard compares it with the stimulus;
   - SVA on the pads checks timing, contention and unused pads;
   - at the end, `tb.finish()` reads STATUS (FIFO overflow flags) and fails on any SVA failure.

All checks look at DUT outputs only (pads, bus read data).

## Layout

```
tb/subcore/
  Makefile                one Verilator build for every protocol; finds tests and SVA files itself
  hdl/tb_subcore.sv       DUT + address decode + uio wired-AND with pull-up + 4 pad probes
  hdl/pads_sva.sv         pad assertions for every protocol: no uio contention, unused pads released
  env/                    shared by every protocol
    image.py              assemble(program, core) and the Image reader
    tb.py                 SubcoreTB: clock, reset, bus, loader, main-core window, pads, finish()
    scoreboard.py         in-order scoreboard
    coverage.py           coverage points and bins, merged over seeds
    test_env.py           tests of the environment itself
  protocols/<protocol>/
    README.md             what and how: files, how to run, programs, findings, open points
    <protocol>_testplan.md  what is checked: program requirements, checks, tests, coverage
    <protocol>.py         frame build/decode, monitor, driver (from the protocol standard)
    <protocol>_sva.sv     pad timing assertions, bound into tb_subcore
    test_<protocol>.py    benches, random and directed tests, the list of programs they run
  scripts/run_seeds.py    many seeds in parallel, summary and coverage
  scripts/report.py       summary report of a run (called by make and run_seeds.py)
```

## Adding a program or a protocol

- **New program for an existing protocol:** the program stays in
  `software/proto_asm/examples/`. Add one line to the program list at the top of
  `test_<protocol>.py`, for example `"uart_tx_9600": "software/proto_asm/examples/uart_tx_9600.s"`.
  Every test then runs on it. To try a program without editing anything, use
  `make PROGRAM=… TEST=…`.
- **New protocol** (one folder per protocol of `examples/`: `spi`, `i2c`, `jtag`, …):
  1. create `protocols/<protocol>/` with the five files above, copying the UART
     ones as a pattern;
  2. write `<protocol>_testplan.md` first (program requirements, checks, tests,
     coverage, with the same sections as [the UART one](protocols/uart/uart_testplan.md))
     and agree it; the README stays short: files, how to run, programs, findings;
  3. take the monitor and driver from the protocol standard;
  4. write a bench class used by both the random and the directed tests;
  5. build on `env/` (scoreboard, coverage, `SubcoreTB`);
  6. add a row to the Tests table above.

  The Makefile picks up the new test file and SVA file without changes.

## Open items with the software owner

| Item | Effect on the TB |
|---|---|
| Where the shared Python Image reader will live (image format §13) | until then the TB has its own reader in `env/image.py` |
| UART: RX formats beyond 8N1, baud override ([UART](protocols/uart/README.md#open-points-for-the-software-owner)) | the RX test covers 8N1 only |
