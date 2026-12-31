# USB low-speed transmit

Tests of the USB low-speed transmit program `software/proto_asm/examples/usb_ls_tx.s` on the
sub-core. What is checked, and by which test: [usb_testplan.md](usb_testplan.md).

**Status (2026-12-31):** every packet the main core builds (tokens, data, handshakes) is
received correctly from the DUT's drive (SYNC, PID, CRC, stuffing, EOP), never SE1, the bus
released after each packet, on `sc0` and `sc1`. Three open findings (F-1 to F-3); the tests
that show them fail until the program is changed. Two fixes are checked.

## Files

| File | What |
|---|---|
| [usb_testplan.md](usb_testplan.md) | program requirements, measured timing, checks, tests, coverage |
| [usb.py](usb.py) | USB low speed from the USB 2.0 specification: packet builders (token, data, handshake with CRC5 / CRC16), `line` (NRZI, stuffing, EOP), `pad`, `words`, `receive` (a USB receiver) |
| [test_usb.py](test_usb.py) | the `Usb` bench (decodes the DUT's D+ / D− drive), the tests, the program list |

There is no protocol SVA: the checks run on the DUT's drive trace (`uio_out` / `uio_oe`),
because the TB wrapper cannot model the USB line biasing; `pads_sva` checks the other pads.

## Run

From `verification/tb/subcore`, inside `pe-verif` ([how](../../README.md#run)):

| To | Command |
|---|---|
| run every USB test | `make TEST=test_usb` |
| the tests of one finding | F-1 `make TEST=test_usb_rate`, F-2 `make TEST=test_usb_back_to_back`, F-3 `make TEST=test_usb_start_sweep` |
| many seeds | `python3 scripts/run_seeds.py --seeds 20 --test test_usb` |

## Programs

| Program | Tests |
|---|---|
| `software/proto_asm/examples/usb_ls_tx.s` | `test_usb`, `test_usb_directed`, `test_usb_rate`, `test_usb_back_to_back`, `test_usb_start_sweep` |

## Findings

| ID | Found | What | Owner, state |
|---|---|---|---|
| F-1 | 2026-12-31, `make SEED=4 TEST=test_usb_rate` | `usb_ls_tx.s` is written for 48 MHz (`.tmr T1 per=31 rld=1 ; 32 clk/bit at 48 MHz`). At 50 MHz (this testbench, the chip target before the PD change) a bit is 640 ns = 1.5625 Mb/s, +4.17 %; USB low speed allows ±1.5 %. At 40 MHz (`info.yaml` now) it would be −16.7 %. | software owner: a bit period for the real chip clock (at 50 MHz 33.33 clocks: T1 PER 32 with FRAC 85, but see KAN-45 on T1 FRAC), or a 48 MHz clock. Open |
| F-2 | 2026-12-31, `make SEED=4 TEST=test_usb_back_to_back` | `usb_ls_tx.s`: packets queued before the previous one has ended are sent as one: SA (stream) reloads the next packet's first word, `SAD` never comes, and D+ / D− stay driven from one packet into the next (5 J after the EOP, then the next SYNC). A device must release the bus after its EOP; the third packet was received with a broken SYNC. | software owner: state in the header that the main core must wait for the program to be back in `IDLE` before queueing the next packet (as the TB does in the other tests), or mark packet ends in FIFO A (e.g. a tagged word). Open |
| F-3 | 2026-12-31, `make SEED=4 TEST=test_usb_start_sweep` | `usb_ls_tx.s`: T1 runs free between packets. When `GO : SA.LOAD, T1.GO` falls in the clock where the old T1 period ends, SA shifts at once and the first SYNC symbol (K) lasts 1 clock (20 ns) instead of a bit time; the packet is one bit late and its SYNC can be received broken (seen: `make SEED=2034696949 TEST='test_usb/prog=usb_ls_tx/core=sc0'`, packet 10). Depends on when the main core's word arrives (about 1 start in 32): the random tests fail in about 2 runs of 3. Same kind as I2C F-3. | software owner. Suggested and checked on a copy (random, directed and start-sweep tests pass): stop T1 between packets: `IDLE : TXNE ? GO : IDLE \| ALL=Z, T1.STOP`. Open |

## Open points for the software owner

- Header (U-1): the clock and bit rate, J padding of the last word, when the next packet
  may be queued (F-2), the main core's line coding.
- FIFO A running empty in the middle of a packet ends it there (`DRV : SAD ? REL`).
- After the last word the last J is held one more bit before the release (`REL`).
