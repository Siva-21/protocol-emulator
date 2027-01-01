"""SWD from the Arm Debug Interface (ADIv5) wire protocol, not from the program:
one clock (SWCLK, idle low) and one bidirectional data line (SWDIO). The host
changes SWDIO after the SWCLK fall; both sides sample on the rise; the target
changes SWDIO after the rise. A packet: 8-bit request (Start 1, APnDP, RnW,
A[2:3], parity, Stop 0, Park 1), turnaround, 3-bit ACK from the target (OK 001,
WAIT 010, FAULT 100, LSB first), then for OK 32 data bits + parity (read: target,
then a turnaround; write: a turnaround, then host). Line reset: 50+ cycles of 1.

    request, packet_pairs, line_reset     host cycles as (value, drive) pairs
    count_word, pair_words, sample_words  FIFO A / FIFO B words of swd_host.s
    Target                                the TB as an SWD-DP: line reset, DPIDR, registers, ACK plan
"""

import cocotb
from cocotb.triggers import RisingEdge

from env.trace import wait_ns

OK, WAIT, FAULT, NONE = 0b001, 0b010, 0b100, 0b111
DPIDR = 0x2BA01477                      # the architecture model's value
PACKET_CYCLES = 46                      # 8 request + 1 trn + 3 ack + 33 data/parity + 1 trn


def parity(v):
    return bin(v).count("1") & 1


def request(apndp, rnw, a):
    """The 8 request bits, first sent first. a = register address (0, 4, 8, 0xC)."""
    a2, a3 = (a >> 2) & 1, (a >> 3) & 1
    return [1, apndp, rnw, a2, a3, parity(apndp << 3 | rnw << 2 | a2 << 1 | a3), 0, 1]


def packet_pairs(apndp, rnw, a, data=0, idle=2):
    """One packet as the host drives it, one (value, drive) pair per SWCLK cycle,
    then `idle` cycles of 0 (host driving). Read: the host releases SWDIO from
    the first turnaround to the end; write: it drives the data after the second
    turnaround."""
    p = [(b, 1) for b in request(apndp, rnw, a)]
    p += [(0, 0)] * 4                                   # turnaround + ACK (target)
    if rnw:
        p += [(0, 0)] * 33 + [(0, 0)]                   # data + parity (target), turnaround
    else:
        p += [(0, 0)]                                   # turnaround
        p += [((data >> i) & 1, 1) for i in range(32)] + [(parity(data), 1)]
    return p + [(0, 1)] * idle


def line_reset(n=56, idle=2):
    return [(1, 1)] * n + [(0, 1)] * idle


def count_word(n):
    return n & 0xFFFF


def pair_words(pairs):
    """(value, drive) pairs -> words of 8, pair k in bits 2k (value, lane 0) and 2k+1 (drive)."""
    out = []
    for i in range(0, len(pairs), 8):
        w = 0
        for k, (v, d) in enumerate(pairs[i:i + 8]):
            w |= (v & 1) << (2 * k) | (d & 1) << (2 * k + 1)
        out.append(w)
    return out


def sample_words(bits, n=12):
    """SWDIO samples of one sequence -> FIFO B words of n, first sample in bit 0,
    the last partial word right-aligned."""
    return [sum((b & 1) << k for k, b in enumerate(bits[i:i + n])) for i in range(0, len(bits), n)]


class Target:
    """The TB as an SWD debug port (ADIv5). It samples SWDIO on each SWCLK rise
    and drives it (ACK, read data, parity) `delay_ns` after the rise, releasing
    it for the turnarounds. Line reset (50+ ones) then any packet. Each packet
    takes the next ACK from `acks` (OK if empty). Registers: DP DPIDR (read 0),
    DP CTRL/STAT (4), SELECT (8), RDBUFF (0xC), AP registers 0-0xC.
    Logs: `packets` [(apndp, rnw, a, ack, data, parity_ok)], `drive_cycles`."""

    def __init__(self, pads, pad, swclk, swdio, delay_ns=0):
        self.pads, self.pad, self.swclk, self.swdio = pads, pad, swclk, swdio
        self.delay_ns = delay_ns
        self.acks, self.packets = [], []
        self.dp = {0: DPIDR, 4: 0, 8: 0, 0xC: 0}
        self.ap = {0: 0, 4: 0, 8: 0, 0xC: 0}
        self.ones, self.reset_seen = 0, False
        self.drive_cycles = 0
        pads.release(pad)

    def _drive(self, v):
        async def go():
            await wait_ns(self.delay_ns() if callable(self.delay_ns) else self.delay_ns)
            if v is None:
                self.pads.release(self.pad)
            else:
                self.pads.drive(self.pad, v)
        cocotb.start_soon(go())

    async def _bit(self):
        await RisingEdge(self.swclk)
        b = int(self.swdio.value)
        self.ones = self.ones + 1 if b else 0
        if self.ones >= 50:
            self.reset_seen = True
        return b

    async def run(self):
        while True:
            b = await self._bit()
            if not (b == 1 and self.reset_seen and self.ones < 50):
                continue                                         # wait for a Start bit after a line reset
            req = [1] + [await self._bit() for _ in range(7)]
            if self.ones >= 50 or req[6] != 0 or req[7] != 1:    # still in the reset, or no Stop / Park
                continue
            apndp, rnw, a2, a3, par = req[1], req[2], req[3], req[4], req[5]
            a = a2 << 2 | a3 << 3
            if par != parity(apndp << 3 | rnw << 2 | a2 << 1 | a3):
                continue                                         # bad request parity: no answer
            await self._bit()                                    # turnaround (rise 8)
            ack = self.acks.pop(0) if self.acks else OK
            regs = self.ap if apndp else self.dp
            for i in range(3):                                   # ACK, LSB first, on rises 9-11
                self._drive((ack >> i) & 1)
                self.drive_cycles += 1
                await self._bit()
            if ack != OK:
                self._drive(None)                                # release after the ACK
                self.packets.append((apndp, rnw, a, ack, None, None))
                continue
            if rnw:
                v = regs.get(a, 0)
                for i in range(32):
                    self._drive((v >> i) & 1)
                    await self._bit()
                self._drive(parity(v))
                await self._bit()
                self._drive(None)                                # turnaround back to the host
                await self._bit()                                # (rise 45): not a Start bit
                self.drive_cycles += 33
                self.packets.append((apndp, rnw, a, ack, v, True))
            else:
                self._drive(None)
                await self._bit()                                # turnaround (rise 12)
                bits = [await self._bit() for _ in range(33)]
                v = sum(x << i for i, x in enumerate(bits[:32]))
                ok = bits[32] == parity(v)
                if ok and not (apndp == 0 and a == 0):           # DP 0 write = ABORT
                    regs[a] = v
                self.packets.append((apndp, rnw, a, ack, v, ok))
