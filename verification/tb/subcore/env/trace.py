"""Edge trace of pad probes, shared by every protocol: every change of a set of
signals with its time, read back after (or during) the run.

    tr = Trace({"scl": probe_scl, "sda": probe_sda}); tr.start()
    tr.level("sda", t)        level just before time t
    tr.edges("scl", 1, t0)    times SCL went to 1 after t0
    tr.changes("sda")         times SDA changed
"""

import bisect

import cocotb
from cocotb.triggers import Edge, Timer
from cocotb.utils import get_sim_time


def now_ns():
    return get_sim_time("ns")


async def wait_ns(t):
    if t > 0:
        await Timer(round(t * 1000), "ps")


class Trace:
    """Edges of named single-bit signals (tb.pads probes), with times in ns."""

    def __init__(self, signals):
        self.sigs = signals
        self.t = {n: [now_ns()] for n in signals}
        self.v = {n: [int(s.value)] for n, s in signals.items()}

    def start(self):
        for n in self.sigs:
            cocotb.start_soon(self._watch(n))

    async def _watch(self, n):
        s = self.sigs[n]
        while True:
            await Edge(s)
            self.t[n].append(now_ns())
            self.v[n].append(int(s.value))

    def level(self, n, t):
        """Level of n just before time t (a change exactly at t is not seen)."""
        i = bisect.bisect_left(self.t[n], t) - 1
        return self.v[n][max(i, 0)]

    def edges(self, n, value, t0=float("-inf"), t1=float("inf")):
        """Times in (t0, t1) where n changed to value."""
        return [t for t, v in zip(self.t[n][1:], self.v[n][1:]) if v == value and t0 < t < t1]

    def changes(self, n, t0=float("-inf"), t1=float("inf")):
        return [t for t in self.t[n][1:] if t0 < t < t1]
