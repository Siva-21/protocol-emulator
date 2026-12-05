# tb/subcore: protocol-program testbench for the sub-core

cocotb + Verilator testbench that checks that the sub-core RTL (`src/sc_pair/`),
loaded with a protocol program, produces that protocol correctly at the pads.
Spec: `docs/Implementation_spec/Subcore_Implementation_Specification.pdf` (v1.0) and
`docs/Architecture_spec/Protocol-Emulator-Architecture-1.0.pdf` (§4, §6, §7).

**Status (2026-11-30):** folders and requirements only; no testbench code yet.
Waiting for the protocol programs and phase 1 of the toolchain (Image, reader, JSON
format, sub-core assembler) from the software owner (`software/`).

## Scope

| In scope | Not in scope (done elsewhere) |
|---|---|
| Program → protocol behaviour at the pads, for the programs in `software/` | Internal sub-core properties: formal, [fv_subcore](../../formal/fv_subcore/README.md) |
| Long and back-to-back transfers, randomized data and timing, many seeds | Register, reset and bus tests: formal and the whole-chip DV |
| Assertions on DUT outputs (pads, window read data) only | Main core, host link, sysbus: whole-chip DV |

It is an additional check next to formal (all blocks) and the whole-chip cocotb DV.

**Place in the toolchain.** There is one toolchain for software and verification
([requirements](../../requirements/assembler_requirements.md)): each assembler
produces an Image (ordered bus writes plus metadata), a packager merges the Images
into the chip load file, and the host sends it over the host link. This testbench
loads one sub-core Image directly; the whole-chip DV loads the full chip load file
through the host link. Both use the same assembler and reader, so no
verification-only assembler or format exists.

## Testbench

```
            cocotb (Python)
  ┌──────────────────────────────────────────────────────────────┐
  │ bus master   image loader   "main core" (frames, FIFO feed)  │
  │ protocol drivers / monitors / scoreboards, written from the   │
  │ protocol standards (no third-party protocol libraries)        │
  └───────┬───────────────────────────────────────────▲───────────┘
          │ window + pin-layer writes/reads           │ pads
  ┌───────▼───────────────────────────────────────────┴───────────┐
  │ hdl/tb_subcore.sv                                             │
  │   sc_pair (SC0 + SC1) ── q/qoe/taps ──> pin_layer ──> uo/uio  │
  │   sys_ctrl_psc ── tick ──> sc_pair     pin_layer ── IN/IN_R ─┐│
  │   uio: wired-AND of all drivers, pull-up when released      ││
  │   <protocol>_sva.sv bound to the pads                       ◄┘│
  └───────────────────────────────────────────────────────────────┘
```

- **DUT:** `sc_pair` (SC0 master + SC1 partner), the real `pin_layer` and the real
  prescaler `sys_ctrl_psc`. No sysbus, host link or main core. SC1 stays halted
  unless a test loads it (24/8 split).
- **Tie-offs:** SC2/SC3 outputs, taps and SIG lines (`sig_i[7:4]`) are 0; the pair's
  own `sig_o` loops back to `sig_i[3:0]`. `irq_i`, `miso_i` and the prescaler
  `restart_i` are 0.
- **Loading:** no backdoor. The test calls the sub-core assembler (`assemble()`) on
  the program in `software/`, or reads an Image file with the toolchain's reader, and
  writes `Image.writes()` through the sub-core window and the pin-layer bus port,
  only while halted ([toolchain requirements](../../requirements/assembler_requirements.md)).
  The order is the chip's bring-up order (§6.5), the same one the packager uses:
  program and configuration, `CTRL.SOFT_RESET`, pin map, then start (`CTRL.RUN`, or
  `run_i` for a same-clock start of both sub-cores).
- **The TB plays the main core:** pushes FIFO A words (offsets 0x04/0x05), pops FIFO B
  (0x06, head tag from LEVELS), sets mailbox bits. Feed and drain rates are test knobs.
- **Pads:** `uio` is a resolved wire: AND over every driver's `oe ? out : 1`, with
  a pull-up when no one drives; the resolved value is fed back to `uio_in`. External
  devices are drivers in the wrapper, set from cocotb. Two push-pull drivers that
  disagree are flagged as contention. `uo` pads have no output enable: a released
  `uo` output keeps driving its value.
- **Assertions:** only on DUT outputs (pads, window read data), never on internal signals.
- **Seeds:** every test takes cocotb's `RANDOM_SEED` (logged in `results.xml`);
  `scripts/` runs each test over N seeds.

## Layout

```
tb/subcore/
  README.md                 this file
  Makefile                  (to come) one Verilator build for all protocols
  hdl/                      (to come) tb_subcore.sv: DUT wrapper, pad resolution
  env/                      (to come) bus master, Image loader (bring-up order), pads, main-core helpers, seeds
  protocols/<protocol>/     one folder per protocol
    README.md               program contract: what the program must provide, what the TB checks
    <protocol>_monitor.py   (to come) written from the protocol standard
    <protocol>_driver.py    (to come)
    <protocol>_sva.sv       (to come) assertions on the pads
    test_<protocol>_*.py    (to come) cocotb tests
  scripts/                  (to come) multi-seed runner
  testplan/                 (to come) subcore_dv_testplan.md
```

| Protocol | Folder | Status |
|---|---|---|
| UART TX, UART RX | [protocols/uart/](protocols/uart/README.md) | contract written; programs not pushed yet |

Programs are not copied here: tests assemble the files in `software/` at test time,
so there is one source of truth.

**Makefile difference from [WORKFLOWS](../../../docs/WORKFLOWS.md#block-cocotb-test):**
the DUT spans three blocks, so the sources are `src/sc_pair/sc_pair.f`,
`src/pin_layer/pin_layer.f` and `src/sys_ctrl/sys_ctrl_psc.sv`, plus `hdl/`; the
top level is `tb_subcore`, not a block in `src/`.

## Adding a protocol

1. The software owner pushes the program; its contract is `protocols/<protocol>/README.md`.
2. Write the monitor and driver from the protocol standard, then the pad assertions.
3. Add tests with randomized data and timing; run them over N seeds.
4. Add a row to the table above.

## Run

To come with the Makefile. Output (`sim_build/`, `results.xml`, waveforms) is git-ignored.
