"""UART from the frame definition (not from the programs): idle 1, start bit 0,
data LSB first, optional parity, 1 or 2 stop bits of 1.

    Format       frame format ("8N1", "7E1", ...): build / parse frame words
    bit_clocks   bit period in clocks, from the Image `config` (T1)
    stated_baud  the baud a program states in its header (U-1)
    Monitor      decodes frames on a pad (TX checks)
    BaudMeter    measures the bit period on a pad from its edges (TX checks)
    Driver       drives frames, glitches and breaks onto a pad (RX stimulus)
"""

import random
import re
from dataclasses import dataclass

from cocotb.triggers import Edge, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

from env.image import header_comments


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


def stated_baud(img):
    """The baud stated in the header comment of the program (U-1: "...115200 baud"),
    from the first source file of the Image that states one (a chip file includes
    the UART program). None if no source states it."""
    for header in header_comments(img):
        m = re.search(r"(\d+)\s*baud", header)
        if m:
            return int(m.group(1))
    return None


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

    async def frame(self, word, nbits, baud_err=0.0, jitter=0.0, glitch=None):
        """Send nbits of word (bit 0 first) and return to idle. The bit period is
        bit_ns * (1 + baud_err); every edge after the start edge moves by up to
        +-jitter bits. glitch = (bit, at, width): the line is inverted for `width`
        bits from `at` bits into bit number `bit` (noise inside a frame)."""
        bit = self.bit_ns * (1 + baud_err)
        bits = [(word >> i) & 1 for i in range(nbits)]
        edges = [0.0]                                   # start of each run of equal bits
        levels = [bits[0]]
        for i in range(1, nbits):
            if bits[i] != bits[i - 1]:
                edges.append(i * bit + random.uniform(-jitter, jitter) * bit)
                levels.append(bits[i])
        edges.append(nbits * bit)
        segs = [(lv, edges[k], edges[k + 1]) for k, lv in enumerate(levels)]
        if glitch:
            k, at, width = glitch
            g0, g1 = (k + at) * bit, (k + at + width) * bit
            cut = []
            for lv, t0, t1 in segs:                     # split the run(s) the glitch falls in
                for a, b in ((t0, min(t1, g0)), (max(t0, g0), min(t1, g1)), (max(t0, g1), t1)):
                    if b > a:
                        cut.append((lv ^ (g0 <= a < g1), a, b))
            segs = cut
        await self._segments([(lv, t1 - t0) for lv, t0, t1 in segs])

    async def pulse(self, low_ns):
        """Line low for low_ns (a glitch, or a break when long), then idle."""
        await self._segments([(0, low_ns)])

    async def idle(self, t_ns):
        self.pads.drive(self.pad, 1)
        await wait_ns(t_ns)


class BaudMeter:
    """Every edge of a pad, for measuring the bit period actually sent. Frames
    are given by their start time (from the Monitor)."""

    def __init__(self, signal):
        self.sig, self.edges = signal, []

    async def run(self):
        while True:
            await Edge(self.sig)
            self.edges.append(now_ns())

    def measure(self, starts, nbits, bit_ns):
        """(measured bit period in ns, worst edge offset in ns): each edge inside a
        frame belongs to bit boundary k = round((t - start) / bit_ns); the period
        is the least-squares fit of t - start = k * period over all frames."""
        sxy = sxx = 0.0
        pairs = []
        for t0 in starts:
            for t in self.edges:
                if t0 < t < t0 + (nbits + 0.5) * bit_ns:
                    k = round((t - t0) / bit_ns)
                    if k:
                        pairs.append((t - t0, k))
                        sxy += (t - t0) * k
                        sxx += k * k
        if not sxx:
            return None, None
        period = sxy / sxx
        return period, max(abs(dt - k * period) for dt, k in pairs)
