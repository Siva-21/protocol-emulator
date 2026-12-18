"""UART from the frame definition (not from the programs): idle 1, start bit 0,
data LSB first, optional parity, 1 or 2 stop bits of 1.

    Format       frame format ("8N1", "7E1", ...): build / parse frame words
    bit_clocks   bit period in clocks, from the Image `config` (T1)
    Monitor      decodes frames on a pad (TX checks)
    Driver       drives frames, glitches and breaks onto a pad (RX stimulus)
"""

import random
from dataclasses import dataclass

from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time


PSC_DIV = {0: 1, 1: 16, 2: 256, 3: 4096}


@dataclass(frozen=True)
class Format:
    data: int                   # data bits
    parity: str                 # "N", "E", "O"
    stop: int                   # stop bits

    @property
    def bits(self):             # whole frame, start bit included
        return 1 + self.data + (self.parity != "N") + self.stop

    @property
    def name(self):
        return f"{self.data}{self.parity}{self.stop}"

    def parity_bit(self, data):
        ones = bin(data).count("1") & 1
        return ones if self.parity == "E" else ones ^ 1

    def build(self, data, stop_ok=True):
        """Frame as a word, bit 0 sent first. stop_ok=False: first stop bit 0."""
        w, n = data << 1, 1 + self.data
        if self.parity != "N":
            w |= self.parity_bit(data) << n
            n += 1
        for i in range(self.stop):
            w |= (1 if stop_ok or i else 0) << (n + i)
        return w

    def parse(self, word):
        """(data, [problems]) for a received frame word."""
        problems = []
        if word & 1:
            problems.append("start bit 1")
        data = (word >> 1) & ((1 << self.data) - 1)
        n = 1 + self.data
        if self.parity != "N":
            if (word >> n) & 1 != self.parity_bit(data):
                problems.append("parity")
            n += 1
        if ((word >> n) & ((1 << self.stop) - 1)) != (1 << self.stop) - 1:
            problems.append("stop bit 0")
        return data, problems

    @staticmethod
    def of(name):
        return Format(int(name[:-2]), name[-2], int(name[-1]))


def formats_for(nbits):
    """All usual formats (5-9 data bits, N/E/O, 1-2 stop) whose frame is nbits long."""
    return [Format(d, p, s) for d in range(5, 10) for p in "NEO" for s in (1, 2)
            if Format(d, p, s).bits == nbits]


def bit_clocks(cfg):
    """Bit period in clocks from the T1 configuration: (PER + 1 + FRAC/256) x prescaler."""
    psc = PSC_DIV[cfg.get("T1_CTL.PSC", 0)]
    return (cfg["T1_PER"] + 1 + cfg.get("T1_FRAC", 0) / 256) * psc


def now_ns():
    return get_sim_time("ns")


async def wait_ns(t):
    if t > 0:
        await Timer(round(t * 1000), "ps")


class Monitor:
    """Receiver on a pad: on each falling edge from idle, samples nbits at the
    bit centres and calls callback(word, start_ns). Bit 0 is the start bit."""

    def __init__(self, signal, nbits, bit_ns, callback):
        self.sig, self.nbits, self.bit_ns, self.callback = signal, nbits, bit_ns, callback

    async def run(self):
        while True:
            if self.sig.value == 0:
                await RisingEdge(self.sig)
            await FallingEdge(self.sig)
            t0 = now_ns()
            word = 0
            for i in range(self.nbits):
                await wait_ns(t0 + (i + 0.5) * self.bit_ns - now_ns())
                word |= int(self.sig.value) << i
            self.callback(word, t0)


class Driver:
    """Remote transmitter on a pad (through tb.pads)."""

    def __init__(self, pads, pad, bit_ns):
        self.pads, self.pad, self.bit_ns = pads, pad, bit_ns
        self.pads.drive(pad, 1)

    async def _segments(self, levels_ns):
        for level, t in levels_ns:
            self.pads.drive(self.pad, level)
            await wait_ns(t)
        self.pads.drive(self.pad, 1)

    async def frame(self, word, nbits, baud_err=0.0, jitter=0.0):
        """Send nbits of word (bit 0 first) and return to idle. The bit period is
        bit_ns * (1 + baud_err); every edge after the start edge moves by up to
        +-jitter bits."""
        bit = self.bit_ns * (1 + baud_err)
        bits = [(word >> i) & 1 for i in range(nbits)]
        edges = [0.0]                                   # start of each run of equal bits
        levels = [bits[0]]
        for i in range(1, nbits):
            if bits[i] != bits[i - 1]:
                edges.append(i * bit + random.uniform(-jitter, jitter) * bit)
                levels.append(bits[i])
        edges.append(nbits * bit)
        await self._segments([(lv, edges[k + 1] - edges[k]) for k, lv in enumerate(levels)])

    async def pulse(self, low_ns):
        """Line low for low_ns (a glitch, or a break when long), then idle."""
        await self._segments([(0, low_ns)])

    async def idle(self, t_ns):
        self.pads.drive(self.pad, 1)
        await wait_ns(t_ns)
