"""8080-style parallel write bus (Intel 8080 / MIPI DBI type B), from the bus
definition, not from the program: CS_n low selects the device; D/C_n (also called
RS / A0) tells command (0) from data (1); the device latches D[7:0] and D/C_n on
the rising edge of WR_n. D/C_n and the data must be stable a setup time before
that edge and a hold time after it.

    Device    the TB as the display controller: latches (D/C_n, byte) on every
              WR_n rise while CS_n is low; logs every write
    decode    the trace -> every WR_n rise with its timing around it
"""

import cocotb
from cocotb.triggers import RisingEdge

from env.trace import now_ns

# Reference write timing (ns) of a typical 8080 display controller interface
# (MIPI DBI type B class): write cycle, WR_n low / high, data and D/C_n setup /
# hold to the WR_n rise, CS_n setup to the WR_n fall and hold after the rise.
LIMITS = dict(t_wc=66, t_wrl=15, t_wrh=15, t_dst=10, t_dht=10, t_as=0, t_ah=0, t_css=0, t_csh=0)


class Device:
    """Latches on every WR_n rise (CS_n low): `writes` [(dc, byte, t_ns)]."""

    def __init__(self, wr, cs, dc, bus_value):
        self.wr, self.cs, self.dc, self.bus_value = wr, cs, dc, bus_value
        self.writes = []

    async def run(self):
        while True:
            await RisingEdge(self.wr)
            if int(self.cs.value) == 0:
                self.writes.append((int(self.dc.value), self.bus_value(), now_ns()))


def timing(trace, wr="wr", cs="cs", dc="dc", data="data"):
    """Per WR_n rise: the smallest setup / hold of D/C_n and the data bus, WR_n low
    and high phases, CS_n setup / hold, the write cycle; and the minimum of each."""
    rises, falls = trace.edges(wr, 1), trace.edges(wr, 0)
    m = {k: float("inf") for k in ("t_wc", "t_wrl", "t_wrh", "t_dst", "t_dht", "t_as", "t_ah", "t_css", "t_csh")}
    ch_d = trace.changes(data) + trace.changes(dc)
    for r in rises:
        f = max([x for x in falls if x < r], default=None)
        if f is None:
            continue
        m["t_wrl"] = min(m["t_wrl"], r - f)
        nf = [x for x in falls if x > r]
        if nf:
            m["t_wrh"] = min(m["t_wrh"], nf[0] - r)
        before = [x for x in ch_d if x <= r]
        after = [x for x in ch_d if x > r]
        if before:
            m["t_dst"] = min(m["t_dst"], r - before[-1])
        if after:
            m["t_dht"] = min(m["t_dht"], after[0] - r)
        dcb = [x for x in trace.changes(dc) if x <= f]
        if dcb:
            m["t_as"] = min(m["t_as"], f - dcb[-1])
        csb = [x for x in trace.edges(cs, 0) if x <= f]
        if csb:
            m["t_css"] = min(m["t_css"], f - csb[-1])
        csa = [x for x in trace.edges(cs, 1) if x > r]
        if csa:
            m["t_csh"] = min(m["t_csh"], csa[0] - r)
    for a, b in zip(rises, rises[1:]):
        m["t_wc"] = min(m["t_wc"], b - a)
    return {k: (None if v == float("inf") else v) for k, v in m.items()}
