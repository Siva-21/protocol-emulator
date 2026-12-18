# tb/subcore: protocol-program testbench for the sub-core

cocotb + Verilator testbench that loads a protocol program (assembled by `proto-asm`
from `software/`) into the real sub-core RTL and checks the protocol at the pads.

**Status (2026-12-16):** environment built; UART TX and RX tests running. One RTL/program
finding open: [UART RX F-1](protocols/uart/README.md#5-findings).

## Run

Everything runs in the `pe-verif` image ([docker/](../../docker/README.md)):

```bash
verification/docker/pe-shell.sh          # from the repo root
cd verification/tb/subcore
make                                     # every test once, random seed
```

The first `make` builds the Verilator model and `proto-asm`. At the end, cocotb
prints a PASS/FAIL table; details are in `results.xml`.

| To | Command |
|---|---|
| run every test | `make` |
| run one test (name filter, regex) | `make TEST=test_uart_rx` |
| run one variant | `make TEST='test_uart_tx/prog=uart_tx/core=sc0/feed=burst'` |
| repeat a run exactly | `make SEED=1234 TEST='…'` (the seed is printed at the top of every run) |
| test another program (path from the repo root) | `make TEST=test_uart_tx PROGRAM=software/proto_asm/examples/my_tx.s` |
| get waveforms | `make -B WAVES=1 TEST='…'`, then `gtkwave dump.fst` |
| run many seeds, in parallel | `python3 scripts/run_seeds.py --seeds 50` |
| … only some tests | `python3 scripts/run_seeds.py --seeds 50 --test test_uart_rx --jobs 8` |

`run_seeds.py` prints pass/fail per test, the `make SEED=… TEST=…` line that repeats
each failure, and the merged coverage with its holes. Its logs are in
`runs/seed_<n>/sim.log`. Generated files (`sim_build/`, `runs/`, `results.xml`,
`dump.fst`) are git-ignored.

## Tests

| Test | Variants (one run each) | Checks |
|---|---|---|
| `test_image_reader` | — | the Image reader accepts `proto-asm` output and refuses broken files |
| `test_bus` | — | bus reads/writes reach SC0, SC1 and the pin layer; unmapped addresses refused |
| `test_load` | core × start (`CTRL.RUN` / `run_i`) | load, start and halt on either sub-core; an SVA failure fails the test |
| `test_uart_tx` | program × core × feed (`burst`, `slow`, `mixed`) | [UART TX checks](protocols/uart/README.md#2-uart-tx) |
| `test_uart_rx` | program × core × stimulus (`clean`, `errors`) | [UART RX checks](protocols/uart/README.md#3-uart-rx) |

Each run draws data, lengths, timing and error cases from its seed, so more seeds
mean more cases.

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

1. **Assemble:** the test runs `proto-asm --core scN <program> -o -` and reads the
   Image with `env/image.py` (written from `software/docs/image_format.md`, CRC checked).
2. **Load:** `tb.load()` does reset, then HALT, the configuration and program sections,
   `CTRL.SOFT_RESET`, the pad sections, and RUN (architecture §6.5). This is done
   through the bus only, with no backdoor.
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
    README.md             program contract, checks, tests, findings
    <protocol>.py         frame build/decode, monitor, driver (from the protocol standard)
    <protocol>_sva.sv     pad timing assertions, bound into tb_subcore
    test_<protocol>.py    tests and the list of programs they run
  scripts/run_seeds.py    many seeds in parallel, summary and coverage
```

## Adding a program or a protocol

- **New program for an existing protocol:** the program stays in `software/`. Add one
  line to the program list at the top of `test_<protocol>.py`, for example
  `"uart_tx_9600": "software/…/uart_tx_9600.s"`. Every test then runs on it. To try a
  program without editing anything, use `make PROGRAM=… TEST=…`.
- **New protocol:**
  1. create `protocols/<protocol>/` with the four files above, copying the UART
     ones as a pattern;
  2. write the contract in its README first;
  3. take the monitor and driver from the protocol standard;
  4. build on `env/` (scoreboard, coverage, `SubcoreTB`).

  The Makefile picks up the new test file and SVA file without changes.

## Open items with the software owner

| Item | Effect on the TB |
|---|---|
| Where the shared Python Image reader will live (image format §13) | until then the TB has its own reader in `env/image.py` |
| `name=` on `.out` / `.evu` (assembler design §9) | until then tests find pins by pad, from `pins` |
| `config` metadata omits `T2_CTL.RST_EN` for `.tmr … rst=E0` (the word itself is correct, 0x0440) | none; reported so the metadata is complete |
| UART programs: comment header (U-1), RX formats beyond 8N1, baud override | the RX test covers 8N1 only |
| [UART RX F-1](protocols/uart/README.md#5-findings): a frame decoded one bit late | `test_uart_rx` fails on some seeds until fixed |
