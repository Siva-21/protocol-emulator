# USB low-speed transmit testplan

What the USB low-speed transmit program must provide, what the testbench checks, and which
tests and coverage do it. How to run: [README.md](README.md).

## 1. Scope and references

- **Verified:** `software/proto_asm/examples/usb_ls_tx.s` (architecture 1.0 §7.8, 4 states):
  D+ / D− driven from two SA lanes, the symbols (J, K, SE0) as data from the main core,
  the bus released after each packet; on `sc0` and `sc1`, checked at the DUT's own drive
  of D+ / D− (`uio_out` / `uio_oe`). Clock 50 MHz (the program is written for 48 MHz).
- **References:** USB 2.0 specification, chapters 7 and 8, low speed: 1.5 Mb/s ±1.5 %;
  J = (D+ 0, D− 1), K = (1, 0), SE0 = (0, 0), never SE1; NRZI with a 0 stuffed after six
  1s; SYNC, PID + complement, CRC5 (tokens) / CRC16 (data), LSB first; EOP = 2 bit times
  SE0 then 1 J; a device releases the bus after its EOP; at least 2 bit times between
  packets. The packet builder and the receiver are written from the specification (CRC5
  checked against the specification's example, CRC16 against the CRC-16/USB check value).
- **Not verified here:** USB receive, the host side, the handshake turnaround time of a
  device (architecture: "tight with a software CRC"), full speed, the analogue levels and
  the line biasing (the TB wrapper pulls every `uio` pad up; the checks use the DUT's
  drive, not the pad level).

## 2. Program requirements

| ID | The program shall |
|---|---|
| U-1 | Start with a comment header: the clock it is written for and the bit rate, pins, FIFO A words (8 symbols per word, how the main core pads the last one), the main core's job (NRZI, stuffing, CRC, EOP) and when it may queue the next packet. |
| U-2 | Bit time from configuration (T1): 1.5 Mb/s ±1.5 % at the chip clock. |
| U-3 | D+ / D− released (`init=Z`) when no packet is being sent; both from the same SA shift (no SE1, no skew between the lines). |
| U-4 | Every symbol exactly one bit time, the first one of a packet too; after the last word the last symbol for one more bit, then the bus released. |
| U-5 | One packet per queued sequence: released between packets, at least 2 bit times. |

## 3. Testbench role

- **The main core:** builds each packet (SYNC, PID, payload, CRC, NRZI, stuffing, EOP),
  pads the last FIFO A word with J (the program sends every symbol of a word), pushes the
  first two words back to back and the rest as FIFO A has room; waits for the program to
  be back in IDLE before the next packet, except in `test_usb_back_to_back`.
- **The receiver** (`receive`): samples the DUT's drive at bit centres, splits at each
  release and each EOP, NRZI-decodes, unstuffs, checks SYNC, PID and CRC.
- **Measured** (50 MHz): 32 clocks per bit = 640 ns = **1.5625 Mb/s, +4.17 %** (F-1);
  after the last word the last J is held one more bit; the first SYNC symbol is 1 clock
  long on some starts (F-3); packets queued back to back are not released between (F-2).

## 4. Checks

| ID | Check | How | Essential |
|---|---|---|---|
| US-C1 | D+ / D− released after load and between packets. | DUT drive | E-2 |
| US-C2 | Every packet received equals the packet sent (PID, address / endpoint, payload, CRC); the symbols on the wire equal the symbols pushed; as many packets as sent. | `receive` | E-1 |
| US-C3 | Never SE1. | drive trace | E-3 |
| US-C4 | Every symbol a whole number of bit times (32 clocks), the first SYNC symbol too. | drive trace; `test_usb_start_sweep` | E-3, E-6 |
| US-C5 | Every packet ends SE0 SE0 J; then at most the J padding + 1 bit of J, then release. | drive trace | E-2 |
| US-C6 | Released between packets (and at least 2 bit times before the next SYNC). | `test_usb_back_to_back` | E-7 |
| US-C7 | Bit rate within 1.5 Mb/s ±1.5 % at the chip clock. | `test_usb_rate` | E-4 |
| US-C8 | No other pad moves; no `FA_OVR`. | `pads_sva` PAD-2; STATUS in `tb.finish` | E-8 |

Seen to fail once (E-10): US-C4 (F-3), US-C6 (F-2), US-C7 (F-1), and US-C2 / US-C5
while the TB padded the last word with SE0 (a TB error, fixed).

## 5. Tests

| Test | Kind | Variants | Stimulus | Checks |
|---|---|---|---|---|
| `test_usb` | random | program × `sc0`/`sc1` | 10–25 packets: OUT / IN / SETUP tokens, DATA0/1 of 0–8 bytes with corners, ACK / NAK / STALL; 0–200 clocks apart | US-C1 to US-C5, US-C8 |
| `test_usb_directed` | directed | program × `sc0`/`sc1` | every PID; DATA0 of 8 × 0xFF (most stuffing), 8 × 0x00, 0x7E, zero length; DATA1 | US-C1 to US-C5, US-C8 |
| `test_usb_rate` | directed | program × `sc0`/`sc1` | one DATA0 packet; the bit time | US-C7 (fails at 50 MHz: F-1) |
| `test_usb_back_to_back` | directed | program × `sc0`/`sc1` | ACK, IN token, DATA1 queued without waiting | US-C6 (fails: F-2) |
| `test_usb_start_sweep` | directed | program × `sc0`/`sc1` | 41 ACKs, each 0–40 clocks after the previous one ended | US-C4 (fails: F-3) |

## 6. Coverage

| Group | Point | Bins |
|---|---|---|
| `usb_ls` | `pid` | OUT, IN, SETUP, DATA0, DATA1, ACK, NAK, STALL |
| | `length` | 0, 1-3, 4-8 (data bytes) |
| | `stuffing` | none, some |
| | `tail` | full, partial (last word) |
| | `core` | sc0, sc1 |

## 7. Not covered yet

| Item | Why |
|---|---|
| FIFO A running empty in the middle of a packet | `DRV : SAD ? REL` ends the packet early (released mid-packet); the main core must stay ahead; open point |
| Inter-packet delay when the program releases | guaranteed by the main core waiting for IDLE; measured ≥ 3 bit times |
| The line biasing, the analogue levels, receive | not in the program / the TB wrapper |
