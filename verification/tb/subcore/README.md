# tb/subcore: protocol-program testbench for the sub-core

cocotb + Verilator testbench that checks that the sub-core RTL (`src/sc_pair/`),
loaded with a protocol program, produces that protocol correctly at the pads.
Spec: `docs/Implementation_spec/Subcore_Implementation_Specification.pdf` (v1.0) and
`docs/Architecture_spec/Protocol-Emulator-Architecture-1.0.pdf` (§4, §6, §7).

**Status (2026-12-16):** folders and program contracts only; no testbench code yet.
The assembler `proto-asm` v0.1 and the Image format are in `software/` (sub-core
programs only), so the environment can now be built.

## Scope

| In scope | Not in scope (done elsewhere) |
|---|---|
| Program → protocol behaviour at the pads, for the programs in `software/` | Internal sub-core properties: formal, [fv_subcore](../../formal/fv_subcore/README.md) |
| Long and back-to-back transfers, randomized data and timing, many seeds | Register, reset and bus tests: formal and the whole-chip DV |
| Assertions on DUT outputs (pads, window read data) only | Main core, host link, sysbus: whole-chip DV |

It is an additional check next to formal (all blocks) and the whole-chip cocotb DV.

**Place in the toolchain.** There is one assembler for software and verification,
`proto-asm` ([design](../../../software/docs/assembler_design.md)). It assembles the
main core and the sub-cores and writes one binary Image
([format](../../../software/docs/image_format.md)): an ordered list of bus writes
plus metadata. On the chip, a loader sends the Image over the host link. This
testbench loads a one-sub-core Image (`--core sc0`) directly into the window; the
whole-chip DV will load a whole-chip Image through the host link. Both use the same
tool and the same file, so there is no verification-only assembler or format.

## Testbench

```
            cocotb (Python)
  ┌──────────────────────────────────────────────────────────────┐
  │ bus master   Image loader   "main core" (frames, FIFO feed)  │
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
- **Loading:** no backdoor. The test runs
  `proto-asm --core sc0 <program>.s -o -` (Image on standard output, non-zero exit
  on any error), reads it with the Python reader in `env/` (written from
  [image_format.md](../../../software/docs/image_format.md) §9, CRC checked), and
  writes the sections through the sub-core window and the pin-layer bus port, only
  while halted. Order (architecture §6.5, assembler design §7): configuration and
  program sections, `CTRL.SOFT_RESET`, pad sections (always last in the Image), then
  start (`CTRL.RUN`, or `run_i` for a same-clock start of both sub-cores). Every test
  starts from `rst_n`, because an Image does not clear what it does not mention.
- **Metadata:** the tests take state numbers (`symbols`, e.g. `FERR` for MARK words),
  pins (`pins`) and timing and formats (`config`, e.g. `T1_PER`, `SB_CFG.N`) from the
  Image metadata, never hard-coded.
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
  env/                      (to come) Image reader, bus master, loader (bring-up order), pads, main-core helpers, seeds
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
| UART TX, UART RX | [protocols/uart/](protocols/uart/README.md) | contract written; example programs in `software/proto_asm/examples/`; tests not yet |

Programs are not copied here: tests assemble the files in `software/` at test time,
so there is one source of truth. The TB only runs `proto-asm` and reads its output;
it never edits files in `software/`.

## Open items with the software owner

| Item | Effect on the TB |
|---|---|
| Where the shared Python Image reader will live (image format §13) | until then the TB has its own reader in `env/`, written from the format |
| `name=` on `.out` / `.evu` (assembler design §9) | until then tests find pins by pad, from `pins` |
| `config` metadata omits `T2_CTL.RST_EN` for `.tmr … rst=E0` (the word itself is correct, 0x0440) | none; reported so the metadata is complete |
| UART programs: comment header of the [UART contract](protocols/uart/README.md) (U-1), RX formats beyond 8N1, baud override | needed for the real UART tests |

**Makefile difference from [WORKFLOWS](../../../docs/WORKFLOWS.md#block-cocotb-test):**
the DUT spans three blocks, so the sources are `src/sc_pair/sc_pair.f`,
`src/pin_layer/pin_layer.f` and `src/sys_ctrl/sys_ctrl_psc.sv`, plus `hdl/`; the
top level is `tb_subcore`, not a block in `src/`. It also builds `proto-asm`
(`make -C software/proto_asm`, C11) before the tests run.

## Adding a protocol

1. The software owner pushes the program; its contract is `protocols/<protocol>/README.md`.
2. Write the monitor and driver from the protocol standard, then the pad assertions.
3. Add tests with randomized data and timing; run them over N seeds.
4. Add a row to the table above.

## Run

To come with the Makefile. Output (`sim_build/`, `results.xml`, waveforms) is git-ignored.
