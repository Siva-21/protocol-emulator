# Protocol Emulator Architecture 1.0 (final): reference model

Pure Python 3, no dependencies. This is the executable form of the final 1.0 ISA (26 Oct 2026), used to check the example programs in `architecture-1.0.md`.

Run everything: `python3 run_all.py` (about a minute). Each bench asserts its results and prints what it saw.

| File | What it is |
| --- | --- |
| `architecture-1.0.md` | The specification (same as the project doc) |
| `docs/subcore-programming-guide-1.0.md` | Sub-core ISA, configuration, timing rules and explained examples, for program writers |
| `docs/uarch-requirements-1.0.md` | Block-by-block requirements for the micro-architecture and RTL |
| `docs/tt-physical-design-plan-1.0.md` | Tiny Tapeout CMOS5L physical-design risks, checks and experiment plan |
| `pe.py` | Sub-core assembler and cycle model: sync and event register, sequencer with entry actions, preemption, DISP, elastic 16/16 · 24/8 · 32/0 pairs, timers (fraction, burst, one-shot, restart events), up/down counter with CAP, SA/SB with 1/2/4/8 lanes and underrun hold, FIFO A 4 / FIFO B 2, matcher, EXT OR-mask, 6 outputs with lane select, OE from lane, same-clock NPART, 5 pin patterns, SA pad taps on SC0/SC2 |
| `mc.py` | Main-core 16-bit RISC assembler and model, CRC unit up to 32 bits, sub-core windows at 0x1000 + 0x80·n |
| `wave.py` | Waveforms from the model: records every pad and the main sub-core registers per clock; writes VCD (GTKWave, Surfer), run lengths, edges and text waveforms |
| `image.py` | Load image: the exact config, program and pad-map register writes for an assembled program (bring-up sequence of the spec, §6.5) |
| `area_model.py` | Area budget scaled from the v0.3 deck's synthesis (reproduces its 63.5 % first), with the options that were weighed |
| `slot_usage.py` | Counts simultaneous actions per state in the v0.3 programs (needs the deck exported to markdown) |
| `test_uart.py`, `test_uart_detail.py` | UART TX (main-core framed, 8N1 and 8E1), UART RX 8N1 at ±2.5 % baud, glitch reject, framing-error marker, sample position |
| `test_spi.py`, `test_spi_fast.py` | SPI controller mode 0 at clk/10, and at clk/4 with delayed MISO sampling |
| `test_spi_slave.py` | SPI target mode 0, CS_n abort by preemption |
| `test_i2c.py` | I2C controller: write, repeated-START read, ACK/NACK, clock stretching, 100 kHz and ~390 kHz, edge audit |
| `test_i2c_multi.py` | 24-state multi-controller I2C (split 24/8, DISP on the word type, arbitration loss, flush and retry) with UART TX on the partner sub-core |
| `test_jtag_usb.py` | JTAG (TAP walk as data, IDCODE, DR write) and USB-LS TX (2 lanes, underrun hold, no SE1) |
| `test_swd.py` | SWD host: DISP on ACK, (value, drive) lane pair, WAIT → HALT → soft reset → retry, no contention |
| `test_parallel_capture.py` | 8080 write (8 taps, patterns), NEC IR receive (CAP, EXT mask), quadrature decoder (up/down counter) |
| `test_pins.py` | Pads per edge: lanes + toggle + NPART (6), one pattern (6 outputs, 6 codes), 8 taps + 6 outputs (14) |
| `test_tools.py` | Checks `wave.py` and `image.py` on UART TX |
| `test_system.py` | Main core + sub-core: 8E1 framing, parity and CRC-8 trailer in software; CRC-8/16/32 check values |

This is a functional reference model: the RTL, the cocotb tests and the formal properties should all agree with it. It is not a timing model, and the area model is an estimate (±15 %) until the first hardening.
