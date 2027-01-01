"""8080 parallel write tests (checks and tests: protocols/p8080/p8080_testplan.md).

    test_p8080                random:   bursts of commands and data, random feed
    test_p8080_directed       directed: corners, long bursts, one command alone
    test_p8080_strobe_sweep   directed: the main core's timing swept over every T1 phase;
                              WR_n phases as the program states them (F-1)

The program uses the SA pad taps, which only SC0 (and SC2) have: sc0 only (the
assembler refuses `.tap` on sc1). The TB is the main core (FIFO A: tagged =
command byte, untagged = data byte) and the display controller (Device).
"""

import random

import cocotb

from env import image
from env.coverage import Coverage
from env.data import data_bin, data_corners, data_value
from env.tb import CLK_NS, SubcoreTB, pad_index, programs
from env.trace import Trace
from p8080 import LIMITS, Device, timing

PROGRAMS = programs({"parallel_8080": "software/proto_asm/examples/parallel_8080.s"})
CORES = ["sc0"]                     # SA taps: SC0 / SC2 only


class P8080:
    def __init__(self, dut, prog, core="sc0"):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg, pins = img.config(core), img.pins(core)
        assert pins["TAP"]["count"] == 8, "P-3: 8 data taps"
        self.d0 = pins["TAP"]["pad"]
        # O0 = WR_n (pin action), O1 = D/C_n, O2 = CS_n (patterns)
        self.wr, self.dc, self.cs = pins["O0"]["pad"], pins["O1"]["pad"], pins["O2"]["pad"]
        self.phase = cfg["T1_PER"] + 1             # clocks per WR_n phase, as configured
        tb.log.info("8080 %s on %s: WR_n %s D/C_n %s CS_n %s D %s..+7, WR_n phases %d clocks",
                    img.name, core, self.wr, self.dc, self.cs, self.d0, self.phase)
        self.cov = Coverage("p8080")
        for p, bins in (("kind", ["command", "data"]), ("burst", ["1", "2-4", "5+"]),
                        ("feed", ["back_to_back", "gap"]), ("data", ["zero", "ones", "other"])):
            self.cov.point(p, bins)
        tb.coverage.append(self.cov)
        self.sent = []

    async def start(self):
        tb = self.tb
        await tb.reset()
        assert int(tb.dut.uio_oe.value) == 0, "PC-C1: data bus driven after reset, before the program"
        await tb.load(self.img)
        for name, pad in (("WR_n", self.wr), ("D/C_n", self.dc), ("CS_n", self.cs)):
            assert tb.pads.level(pad) == 1, f"PC-C1: {name} not 1 after load"
        sva = tb.dut.u_p8080_sva
        sva.wr_sel.value, sva.dc_sel.value, sva.cs_sel.value, sva.d0_sel.value = \
            (pad_index(p) for p in (self.wr, self.dc, self.cs, self.d0))
        sva.en.value = 1
        pr = {"wr": tb.pads.probe(self.wr), "dc": tb.pads.probe(self.dc), "cs": tb.pads.probe(self.cs)}
        k = pad_index(self.d0) - 16
        self.trace = Trace({**pr, "data": tb.dut.uio})
        self.trace.start()
        self.dev = Device(pr["wr"], pr["cs"], pr["dc"], lambda: (int(tb.dut.uio.value) >> k) & 0xFF)
        cocotb.start_soon(self.dev.run())
        self.win = tb.window(self.core)

    async def burst(self, items, gap=0):
        """items: [(is_command, byte)]; pushed as FIFO A has room, `gap` clocks after."""
        n = len(items)
        self.cov.hit("burst", "1" if n == 1 else "2-4" if n <= 4 else "5+")
        for cmd, b in items:
            self.cov.hit("kind", "command" if cmd else "data")
            self.cov.hit("data", data_bin(b, 8))
            self.sent.append((0 if cmd else 1, b))
            await self.win.push_a(b, tag=cmd)
        self.cov.hit("feed", "gap" if gap else "back_to_back")
        if gap:
            await self.tb.cycles(gap)

    async def end(self, strobe=False):
        tb = self.tb
        await tb.cycles(100)
        while (await self.win.levels())["fa"] or tb.pads.level(self.cs) == 0:
            await tb.cycles(20)
        await tb.cycles(20)
        got = [(d, b) for d, b, _ in self.dev.writes]
        errs = []
        if got != self.sent:                                                       # PC-C2
            i = next((i for i, (a, b) in enumerate(zip(got, self.sent)) if a != b), min(len(got), len(self.sent)))
            errs.append(f"PC-C2: write {i}: (D/C_n, byte) {got[i:i + 3]}, expected {self.sent[i:i + 3]} "
                        f"({len(got)} writes, {len(self.sent)} sent)")
        m = timing(self.trace)                                                     # PC-C4
        for k, lim in LIMITS.items():
            if m[k] is not None and m[k] < lim:
                errs.append(f"PC-C4: {k} {m[k]:.0f} ns < {lim} ns")
        tr = self.trace
        lows = [r - f for f, r in zip(tr.edges("wr", 0), [x for x in tr.edges("wr", 1) if x > tr.edges("wr", 0)[0]])] \
            if tr.edges("wr", 0) else []
        short = [round(x / CLK_NS) for x in lows if x < self.phase * CLK_NS - 1]
        tb.log.info("%d writes; smallest: %s; WR_n low phases %s clocks", len(got),
                    {k: (round(v) if v is not None else None) for k, v in m.items()},
                    sorted({round(x / CLK_NS) for x in lows}))
        if strobe and short:                                                       # PC-C6
            errs.append(f"PC-C6: {len(short)} WR_n low phases of {sorted(set(short))} clocks, "
                        f"the program configures {self.phase} (T1_PER + 1)")
        assert not errs, "; ".join(errs[:3])
        await tb.finish([self.core])


def random_burst():
    n = random.choice([1, random.randint(2, 4), random.randint(5, 12)])
    return [(True, data_value(8))] + [(False, data_value(8)) for _ in range(n - 1)]


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS)
async def test_p8080(dut, prog):
    """Random: 20-40 bursts (a command byte, then 0-11 data bytes), pushed back to
    back or with 1-300 clocks between them (PC-C1 to PC-C5)."""
    p = P8080(dut, prog)
    await p.start()
    for _ in range(random.randint(20, 40)):
        await p.burst(random_burst(), gap=random.choice([0, random.randint(1, 300)]))
    await p.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS)
async def test_p8080_directed(dut, prog):
    """Directed: one command alone; a command with the data corners and a walking
    one; 40 data bytes in one burst (FIFO A refilled while writing); two commands
    in a row; data with no command first (PC-C1 to PC-C5)."""
    p = P8080(dut, prog)
    await p.start()
    await p.burst([(True, 0x2C)], gap=100)
    await p.burst([(True, 0x2A)] + [(False, d) for d in data_corners(8)], gap=100)
    await p.burst([(True, 0x2C)] + [(False, random.randint(0, 255)) for _ in range(40)], gap=50)
    await p.burst([(True, 0x11), (True, 0x29)], gap=50)
    await p.burst([(False, 0x55), (False, 0xAA)], gap=50)
    await p.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS)
async def test_p8080_strobe_sweep(dut, prog):
    """Directed (PC-C6): single-byte bursts with the main core's write landing 0 to
    30 clocks after the previous burst, so the program starts on every phase of
    its free-running T1. Every WR_n low phase must be the T1_PER + 1 clocks the
    program configures (F-1)."""
    p = P8080(dut, prog)
    await p.start()
    for g in range(31):
        await p.burst([(True, g)], gap=40 + g)
    await p.end(strobe=True)
