"""SPI from the bus definition (not from the programs): CS_n low selects the
target; mode 0 (CPOL 0, CPHA 0): SCK idles low, both sides sample on the rising
edge and change their data line after the falling edge; MSB first.

    Trace         (env/trace.py) every edge of CS_n, SCK, MOSI and MISO with its time
    decode        Trace -> one Transfer per CS_n low window: bits on MOSI and
                  MISO sampled at each SCK rise, and every edge time (timing checks)
    to_bytes      bits -> whole bytes (MSB first) + the bits left over
    TargetModel   the TB as an SPI target on MISO (stimulus for the controller program)
    Controller    the TB as an SPI controller on CS_n / SCK / MOSI (stimulus for
                  the target program)
"""

from dataclasses import dataclass, field

from cocotb.triggers import FallingEdge, First, RisingEdge

from env.trace import Trace, now_ns, wait_ns  # noqa: F401  (Trace, now_ns re-exported)


def to_bytes(bits):
    """MSB-first bits -> (bytes, leftover bits)."""
    out = []
    for i in range(0, len(bits) - len(bits) % 8, 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
    return out, bits[len(bits) - len(bits) % 8:]


@dataclass
class Transfer:
    start: float                # CS_n fall
    end: float                  # CS_n rise
    rises: list = field(default_factory=list)
    falls: list = field(default_factory=list)
    mosi: list = field(default_factory=list)     # bits sampled at each rise
    miso: list = field(default_factory=list)


def decode(trace, cs="cs", sck="sck", mosi="mosi", miso="miso"):
    """Every complete CS_n low window of the trace."""
    out = []
    for t0 in trace.edges(cs, 0):
        ends = trace.edges(cs, 1, t0)
        if not ends:
            break
        x = Transfer(t0, ends[0])
        x.rises = trace.edges(sck, 1, t0, x.end)
        x.falls = trace.edges(sck, 0, t0, x.end)
        x.mosi = [trace.level(mosi, t) for t in x.rises]
        x.miso = [trace.level(miso, t) for t in x.rises]
        out.append(x)
    return out


class TargetModel:
    """The TB as an SPI target, mode 0, on the controller's MISO input: the first
    bit of a byte is on MISO `delay_ns` after CS_n falls, every next bit
    `delay_ns` after an SCK fall; bytes come from `replies` (a callable giving the
    next byte). `sent` lists every byte completed (8 SCK rises), in order."""

    def __init__(self, pads, pad, cs, sck, replies, delay_ns):
        self.pads, self.pad, self.cs, self.sck = pads, pad, cs, sck
        self.replies, self.delay_ns = replies, delay_ns
        self.sent = []
        pads.drive(pad, 1)

    async def run(self):
        while True:
            if self.cs.value == 1:
                await FallingEdge(self.cs)
            byte, bit = self.replies(), 7
            await self._put((byte >> bit) & 1)
            while True:
                r = await First(RisingEdge(self.sck), RisingEdge(self.cs))
                if self.cs.value == 1:
                    self.pads.drive(self.pad, 1)
                    break
                await FallingEdge(self.sck)
                if bit == 0:
                    self.sent.append(byte)
                    byte, bit = self.replies(), 7
                else:
                    bit -= 1
                if self.cs.value == 0:
                    await self._put((byte >> bit) & 1)

    async def _put(self, v):
        await wait_ns(self.delay_ns() if callable(self.delay_ns) else self.delay_ns)
        if self.cs.value == 0:
            self.pads.drive(self.pad, v)


class Controller:
    """The TB as an SPI controller, mode 0, driving CS_n, SCK and MOSI pads.
    MISO is read from the trace afterwards (decode)."""

    def __init__(self, pads, cs, sck, mosi):
        self.pads, self.cs, self.sck, self.mosi = pads, cs, sck, mosi
        pads.drive(cs, 1)
        pads.drive(sck, 0)
        pads.drive(mosi, 0)

    async def transfer(self, data, nbits=None, half_ns=200, lead_ns=200, lag_ns=200,
                       mosi_delay_ns=0, idle_ns=200, select=True, end_high=False):
        """CS_n low, nbits (default all of `data`, MSB first) clocked out, CS_n
        high, then idle. MOSI changes mosi_delay_ns after each SCK fall (the first
        bit right at CS_n fall); half_ns is each SCK phase.
        select=False: CS_n stays high (traffic for another target on the bus).
        end_high: CS_n rises in the middle of the last SCK high phase (a
        controller breaking mode 0), SCK falls after it."""
        bits = [(b >> (7 - i)) & 1 for b in data for i in range(8)]
        bits = bits[:nbits] if nbits is not None else bits
        p = self.pads
        p.drive(self.mosi, bits[0] if bits else 0)
        if select:
            p.drive(self.cs, 0)
        await wait_ns(lead_ns)
        for i in range(len(bits)):
            p.drive(self.sck, 1)
            if end_high and i == len(bits) - 1:
                await wait_ns(half_ns / 2)
                p.drive(self.cs, 1)
                await wait_ns(half_ns / 2)
                p.drive(self.sck, 0)
                await wait_ns(idle_ns)
                return
            await wait_ns(half_ns)
            p.drive(self.sck, 0)
            if i + 1 < len(bits):
                await wait_ns(mosi_delay_ns)
                p.drive(self.mosi, bits[i + 1])
                await wait_ns(half_ns - mosi_delay_ns)
        await wait_ns(lag_ns)
        p.drive(self.cs, 1)
        await wait_ns(idle_ns)
