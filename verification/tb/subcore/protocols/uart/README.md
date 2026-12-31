# UART

Tests of the UART TX and UART RX programs of `software/proto_asm/examples/` on the
sub-core. What is checked, and by which test: [uart_testplan.md](uart_testplan.md).

**Status (2026-12-21):** random and directed tests pass on `uart_tx.s` and `uart_rx.s`
(proto-asm v0.5), on `sc0` and `sc1`, and with UART TX on `sc1` next to a 24-state
program on `sc0` (`.split 24` / `.base 8`). No open findings.

## Files

| File | What |
|---|---|
| [uart_testplan.md](uart_testplan.md) | program requirements, checks, tests, coverage |
| [uart.py](uart.py) | UART from the frame definition: `Format` (build / check a frame), `Monitor` (decodes the TX pad), `Driver` (remote transmitter on the RX pad: frames with baud error, jitter or a glitch inside, pulses, breaks), `BaudMeter`, `stated_baud` |
| [uart_sva.sv](uart_sva.sv) | assertions on the TX pad: TX-1 bit timing, TX-2 idle high |
| [test_uart.py](test_uart.py) | the `Tx` / `Rx` benches, the tests, the program lists |

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every UART test | `make TEST=test_uart` |
| run the TX or the RX tests | `make TEST=test_uart_tx` / `make TEST=test_uart_rx` |
| run only the directed ones | `make TEST='test_uart_.*_directed'` |
| measure the RX baud margin | `make TEST=test_uart_rx_margin` (log: `baud margin: decodes up to …`) |
| run one variant | `make TEST='test_uart_tx_directed/prog=uart_tx/core=sc1/fmt=7E1'` |
| repeat a run | `make SEED=1234 TEST='…'` (seed and command are in the run report) |
| try another TX program | `make TEST=test_uart_tx PROGRAM=software/proto_asm/examples/my_tx.s` |
| many seeds | `python3 scripts/run_seeds.py --seeds 50 --test test_uart` |

The log shows, per test, the program, sub-core, pad, frame format and bit period, the
baud (`baud: stated …, configured …, measured …`) and the scoreboard count.

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/uart_tx.s` | `test_uart_tx`, `test_uart_tx_directed` |
| `software/proto_asm/examples/uart_rx.s` | `test_uart_rx`, `test_uart_rx_directed`, `test_uart_rx_margin` |
| `software/proto_asm/examples/i2c_multi_with_uart.s` (UART TX on `sc1`) | `test_uart_tx_split` |

A new UART program must meet the [program requirements](uart_testplan.md#2-program-requirements)
(header with the baud, timing from configuration, `name=TX` / `name=RX`). Add it to
`TX_PROGRAMS` or `RX_PROGRAMS` at the top of `test_uart.py`; every TX or RX test then
runs on it.

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-16, `make SEED=1441143875 TEST='test_uart_rx/prog=uart_rx/core=sc1/stimulus=clean'` | RX frame decoded one bit late: `0x8C` sent, `0x18` received (= start bit, d0–d6). T1 keeps running after a frame. When the next frame's `VAL → DATA` (`T1.GO`, `SB.ARM`) falls in the clock where the old T1 count reaches `T1_PER`, the registered T1P event reaches SB one clock later, after SB is armed, and SB counts it as a sample. About 1 frame in 434; 151/160 RX runs passed over 40 seeds. | software owner. **Fixed** in #16 (`T1.STOP` in `SCHK`); 0 failures since |

## Open points for the software owner

- RX formats beyond 8N1 (other data widths, parity, 2 stop bits): one program with
  configuration changes, or separate programs?
- Can a test override the baud (T1_PER, FRAC) in the image, or is each baud a separate program?
- RX noise immunity: `uart_rx.s` takes one sample per bit, so a glitch on the sample
  point flips that bit (UR-C10). Is that the intended level, or should the program
  sample three times and take the majority (as most UARTs do)? Measured baud margin
  ±5.5 % (UR-C9); the header could state it.
