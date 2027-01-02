# tb/subcore: protocol-program testbench for the sub-core

cocotb + Verilator testbench that loads a protocol program (assembled by `proto-asm`
from `software/`) into the real sub-core RTL and checks the protocol at the pads.

**Status (2026-12-31):** environment built; all 13 example programs of proto-asm v0.5 have
a testplan and tests: UART TX / RX, SPI controller / target, I2C controller and
multi-controller (split over `sc0`/`sc1`, with UART TX on `sc1`), JTAG, SWD, NEC IR receive,
quadrature, 8080 write, USB low-speed transmit. Every random and directed test passes,
except the tests that show an open finding in a program, which fail until the program
is fixed: the dedicated finding tests, the I2C random tests with clock stretching (about
4 runs in 10, I2C F-3), the USB random tests (about 2 runs in 3, USB F-3) and the
quadrature random and directed tests (quadrature F-1).
Open findings for the software owner: [SPI](protocols/spi/README.md#findings) F-1, F-2; [I2C](protocols/i2c/README.md#findings) F-1 to F-3;
[JTAG](protocols/jtag/README.md#findings) F-1, F-2; [SWD](protocols/swd/README.md#findings) F-1, F-2;
[NEC IR](protocols/nec_ir/README.md#findings) F-1; [quadrature](protocols/quadrature/README.md#findings) F-1;
[8080](protocols/p8080/README.md#findings) F-1; [USB](protocols/usb_ls/README.md#findings) F-1 to F-3. The programs and the testbench assume
a 50 MHz clock.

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
| keep running after an SVA failure (debug) | `make SVA=continue SEED=… TEST='…'`: the test runs to the end and fails with one line per failing assertion (count, first time) |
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
| 2026-12-21 | `277f620` | 0.5.0 | 8 | 32 x 8 = 256 | all pass | 32/32 bins |

## Tests

Every test file and its tests. The testplan of each protocol has the variants,
stimulus and checks of each test.

| File | Tests | Checks |
|---|---|---|
| [env/test_env.py](env/test_env.py): the environment itself, before any protocol test is trusted | `test_image_reader` | the Image reader accepts `proto-asm` output and refuses broken files |
| | `test_bus` | bus reads/writes reach SC0, SC1 and the pin layer; unmapped addresses refused |
| | `test_load` | load, start (`CTRL.RUN` or `run_i`) and halt on either sub-core; an SVA failure fails the test |
| | `test_load_split` | an `sc0` program with `.split 24`: `sc1` is loaded (borrowed rows) but stays halted; an `sc2` Image is refused |
| [protocols/timer/test_timer.py](protocols/timer/test_timer.py): T1 itself, read over the debug window | `test_t1_fraction` | 256 periods take exactly 256 x (PER + 1) + FRAC clocks |
| | `test_t1_fraction_off` | T1_FRAC set to 0 without a SOFT_RESET: every later period is PER + 1, also after a carry (KAN-45) |
| [protocols/uart/test_uart.py](protocols/uart/test_uart.py) ([testplan](protocols/uart/uart_testplan.md)) | `test_uart_tx`, `test_uart_rx` | random: data, lengths, feed, baud error, jitter, errors from the seed |
| | `test_uart_tx_directed`, `test_uart_rx_directed` | directed: data corners, every frame format, ±2.5 % baud, each error case once, glitches inside frames, FIFO A / FIFO B overflow |
| | `test_uart_rx_margin` | characterization: the baud error at which RX breaks (measured ±5.5 %) |
| | `test_uart_tx_split` | UART TX on `sc1` (`.base 8`) next to a 24-state program on `sc0` (`.split 24`) |
| [protocols/spi/test_spi.py](protocols/spi/test_spi.py) ([testplan](protocols/spi/spi_testplan.md)) | `test_spi_controller`, `test_spi_target` | random: data, transfer lengths, feed, SCK / CS_n timing, MISO delay, reply words, aborts from the seed |
| | `test_spi_controller_directed`, `test_spi_target_directed` | directed: data corners, timing at the measured limits, setup / hold, aborts (also with SCK high), FIFO A empty and the n + 1 reply rule, FIFO B overflow |
| | `test_spi_target_shared_bus` | SCK traffic for another target while CS_n is high (fails: finding F-2) |
| [protocols/i2c/test_i2c.py](protocols/i2c/test_i2c.py) ([testplan](protocols/i2c/i2c_testplan.md)) | `test_i2c_controller`, `test_i2c_multi` | random: writes, reads, repeated START, NACKs, target timing, clock stretching; `test_i2c_multi` from the chip file with UART TX on `sc1` |
| | `test_i2c_controller_directed` | directed: corners, data at tVD;DAT max, NACKs, long stretching |
| | `test_i2c_controller_stretch_sweep`, `test_i2c_multi_stretch_sweep` | stretching over every timer phase (fail: finding F-3) |
| | `test_i2c_multi_arbitration`, `test_i2c_multi_busy_bus` | a second controller: lose / win arbitration, busy bus (fail: findings F-1, F-2) |
| [protocols/jtag/test_jtag.py](protocols/jtag/test_jtag.py) ([testplan](protocols/jtag/jtag_testplan.md)) | `test_jtag` | random: TMS / TDI sequences of 1–40 TCKs, one at a time or back to back, TDO delay |
| | `test_jtag_directed` | directed: a TAP model: IDCODE read, data register write / read back, BYPASS; sequence lengths; TDO at the limit |
| | `test_jtag_back_to_back`, `test_jtag_slow_main_core` | sequences of 8 × k TCKs queued back to back, the first pair word late (fail: findings F-1, F-2) |
| [protocols/swd/test_swd.py](protocols/swd/test_swd.py) ([testplan](protocols/swd/swd_testplan.md)) | `test_swd` | random: line reset, DP / AP reads and writes, WAIT / FAULT / no answer with recovery and retry, target delay |
| | `test_swd_directed` | directed: DPIDR read, register write / read back, each ACK case, target delay at the limit |
| | `test_swd_back_to_back`, `test_swd_slow_main_core` | packets of 48 cycles queued back to back, the first pair word late (fail: findings F-1, F-2) |
| [protocols/nec_ir/test_nec.py](protocols/nec_ir/test_nec.py) ([testplan](protocols/nec_ir/nec_testplan.md)) | `test_nec` | random: pulse trains of random mark / space widths, 2 µs – 3 ms |
| | `test_nec_directed` | directed: an NEC frame with jitter decoded, repeat code, saturation, shortest widths, FIFO B overflow |
| | `test_nec_short_pulse` | pulses shorter than the limit (`mark_1`, `space_1` fail: finding F-1) |
| [protocols/quadrature/test_quad.py](protocols/quadrature/test_quad.py) ([testplan](protocols/quadrature/quad_testplan.md)) | `test_quad`, `test_quad_directed` | random walk with snapshots; the architecture model, reversals, edge rate at the limit (fail: finding F-1) |
| | `test_quad_wrap`, `test_quad_vibration` | 16-bit wrap; vibration on an A edge (fails: finding F-1) |
| [protocols/p8080/test_p8080.py](protocols/p8080/test_p8080.py) ([testplan](protocols/p8080/p8080_testplan.md)) | `test_p8080`, `test_p8080_directed` | random and directed command / data bursts against 8080 limits (`sc0` only: SA taps) |
| | `test_p8080_strobe_sweep` | WR_n phases on every T1 phase (fails: finding F-1) |
| [protocols/usb_ls/test_usb.py](protocols/usb_ls/test_usb.py) ([testplan](protocols/usb_ls/usb_testplan.md)) | `test_usb`, `test_usb_directed` | random and directed packets (every PID, stuffing corners) through a USB receiver |
| | `test_usb_rate`, `test_usb_back_to_back`, `test_usb_start_sweep` | bit rate at 50 MHz, packets queued early, packet start on every T1 phase (fail: findings F-1 to F-3) |

Each protocol test runs on `sc0` and on `sc1` (8080 on `sc0` only: the SA pad taps are on SC0 / SC2). A random test draws its cases from the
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
   - every assertion prints only its first failure in a test (one `SVA FAIL` line), and the
     first failure of any assertion ends the test (`SvaFailure`: assertion, module, time);
     with `make SVA=continue` the test runs on and fails at the end with a count per assertion;
   - at the end, `tb.finish()` reads STATUS (FIFO overflow flags).

All checks look at DUT outputs only (pads, bus read data).

## Layout

```
tb/subcore/
  Makefile                one Verilator build for every protocol; finds tests and SVA files itself
  hdl/tb_subcore.sv       DUT + address decode + uio wired-AND with pull-up + 4 pad probes
  hdl/pads_sva.sv         pad assertions for every protocol: no uio contention, unused pads released
  env/                    shared by every protocol
    image.py              assemble(program, core), the Image reader, header_comments()
    data.py               test data: random values with corners, directed corners, coverage bins
    trace.py              Trace: every edge of a set of pad probes, read back after the run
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
- **New protocol** (one folder per protocol):
  1. create `protocols/<protocol>/` with the five files above, copying the UART
     ones as a pattern;
  2. write `<protocol>_testplan.md` first (program requirements, checks, tests,
     coverage, with the same sections as [the UART one](protocols/uart/uart_testplan.md))
     and agree it; it must cover every item of [Essential checks](#essential-checks)
     that applies, or say in "Not covered" why not. The README stays short: files,
     how to run, programs, findings;
  3. take the monitor and driver from the protocol standard;
  4. write a bench class used by both the random and the directed tests;
  5. build on `env/` (scoreboard, coverage, `SubcoreTB`);
  6. add a row to the Tests table above.

  The Makefile picks up the new test file and SVA file without changes.

## Essential checks

Every protocol testplan covers these by default (each as a check, or as a "Not
covered" line with the reason):

| # | Area | What |
|---|---|---|
| E-1 | Data integrity, every direction | every word the main core pushes appears on the pads, and every word on the pads reaches FIFO B: exact, in order, none lost or extra; data corners (0, all ones, 0101…, 1010…, walking one) and random |
| E-2 | Framing and idle | the protocol's framing (start / stop, chip select, …) and the idle level of every pin, before, between and after transfers; unused pads released |
| E-3 | Timing against the standard | bit or clock periods exact; data changes only where the standard allows; setup and hold margins as numbers around every sampling edge |
| E-4 | Rate | the rate the header states = the configured one = the one measured on the pad |
| E-5 | Measured limits | what the program needs from the other side (fastest clock, shortest phases, baud error, delays), found by a sweep in simulation; tests run at the limit; a negative run just past it must fail |
| E-6 | The other side misbehaving | glitches and noise inside a frame, aborts at any point, protocol violations (e.g. CS_n rising with SCK high), traffic meant for another device on a shared bus; the program must recover |
| E-7 | Throughput and gaps | back to back with no gap where the standard allows it; slow feeding (FIFO running empty) without glitches |
| E-8 | FIFOs and error flags | FIFO A overflow and FIFO B overflow with the right word dropped and the flag set, `CTRL.CLR_ERR`; no flag in normal runs |
| E-9 | Both sub-cores | every test on `sc0` and `sc1`; a split program when one exists |
| E-10 | Checks can fail | each new check is run once against a broken stimulus or limit and seen to fail |

## Open items with the software owner

| Item | Effect on the TB |
|---|---|
| Where the shared Python Image reader will live (image format §13) | until then the TB has its own reader in `env/image.py` |
| UART: RX formats beyond 8N1, baud override ([UART](protocols/uart/README.md#open-points-for-the-software-owner)) | the RX test covers 8N1 only |
| NEC IR, quadrature, 8080, USB: findings and header points in each README ([NEC](protocols/nec_ir/README.md#findings), [quadrature](protocols/quadrature/README.md#findings), [8080](protocols/p8080/README.md#findings), [USB](protocols/usb_ls/README.md#findings)) | USB is written for 48 MHz: at 50 MHz its bit rate is +4.2 % |
| SWD: findings F-1, F-2 (as JTAG), recovery and timing in the header ([SWD](protocols/swd/README.md#open-points-for-the-software-owner)) | the testbench writes the count and the first pair word back to back |
| JTAG: findings F-1, F-2, header rules for the main core ([JTAG](protocols/jtag/README.md#open-points-for-the-software-owner)) | the testbench writes the count and the first pair word back to back |
| I2C: findings F-1 to F-3, speed mode and pin names in the headers, bus recovery ([I2C](protocols/i2c/README.md#open-points-for-the-software-owner)) | the testbench takes Standard-mode from UM10204 and finds the pins from the configuration |
| SPI: timing and pin names in the headers, findings F-1 and F-2, the FIFO A rule of the target ([SPI](protocols/spi/README.md#open-points-for-the-software-owner)) | the testbench uses limits it measured and finds pins from the configuration |
| Clock: `info.yaml` now says 40 MHz (PD work); it goes back to 50 MHz later | the programs and the testbench (`CLK_NS = 20`) stay at 50 MHz |
