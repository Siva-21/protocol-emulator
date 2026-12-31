"""Quadrature decoder tests (checks and tests: protocols/quadrature/quad_testplan.md).

    test_quad              random:   program x sub-core (random walk, snapshots)
    test_quad_directed     directed: program x sub-core (the architecture model, reversals,
                                     edge rate at the limit, wrap below 0)
    test_quad_wrap         directed: program x sub-core (65536 + 5 counts forward)
    test_quad_vibration    directed: program x sub-core (A toggles on its edge, B still) (F-1)

The TB is the encoder (A on ui4, B on ui5) and the main core: a snapshot is
mailbox bit 0 set, one FIFO B word (the 16-bit count), bit cleared.
"""

import random

import cocotb

from env import image
from env.coverage import Coverage
from env.tb import CLK_NS, SubcoreTB, programs
from env.trace import now_ns
from quad import Encoder

PROGRAMS = programs({"quadrature": "software/proto_asm/examples/quadrature.s"})
CORES = ["sc0", "sc1"]
MIN_EDGE = 3            # clocks between two edges, at least (measured: 2; 1 loses counts)


def s16(v):
    return v - 0x10000 if v & 0x8000 else v


class Quad:
    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg = img.config(core)
        self.a, self.b = cfg["EVU0.PIN"], cfg["EVU0.QPIN"].split(":")[0]
        assert cfg["EVU1.PIN"] == self.a, "Q-3: both events on A"
        tb.log.info("quadrature %s on %s: A %s B %s", img.name, core, self.a, self.b)
        self.cov = Coverage("quadrature")
        for p, bins in (("move", ["forward", "backward", "reversal"]), ("speed", ["max", "fast", "slow"]),
                        ("snap", ["still", "moving"]), ("value", ["zero", "positive", "negative"]), ("core", CORES)):
            self.cov.point(p, bins)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)

    async def start(self):
        self.enc = Encoder(self.tb.pads, self.a, self.b)          # A = B = 0 before the program runs
        await self.tb.load(self.img)
        self.win = self.tb.window(self.core)
        await self.tb.cycles(20)

    async def snapshot(self):
        """Mailbox bit 0 -> one FIFO B word -> bit cleared. Returns (count, t_request,
        t_word) and checks that no other word comes (QD-C6)."""
        t0 = now_ns()
        await self.win.mailbox(1)
        item = None
        for _ in range(200):
            item = await self.win.pop_b()
            if item:
                break
        assert item and not item[1], f"QD-C6: no snapshot word after the request ({item})"
        t1 = now_ns()
        await self.tb.cycles(10)
        assert (await self.win.levels())["fb"] == 0, "QD-C6: more than one word for one request"
        await self.win.mailbox(0)
        await self.tb.cycles(5)
        return s16(item[0]), t0, t1

    async def check_still(self):
        """QD-C1: stationary: the snapshot equals the x1 count exactly."""
        await self.tb.cycles(10)
        v, _, _ = await self.snapshot()
        want = s16(self.enc.x1 & 0xFFFF)
        self.cov.hit("snap", "still")
        self.cov.hit("value", "zero" if want == 0 else "positive" if want > 0 else "negative")
        assert v == want, f"QD-C1: snapshot {v}, encoder x1 count {want} (position {self.enc.pos})"
        return v

    async def check_moving(self, dt_ns, n):
        """QD-C2: a snapshot taken while the encoder moves lies between the counts
        at the request and at the word."""
        task = cocotb.start_soon(self.enc.move(n, dt_ns))
        await self.tb.cycles(random.randint(5, 200))
        v, t0, t1 = await self.snapshot()
        lo, hi = sorted((self.enc.x1_at(t0), self.enc.x1_at(t1 + 10 * CLK_NS)))
        self.cov.hit("snap", "moving")
        assert lo - 1 <= v <= hi + 1, f"QD-C2: snapshot {v} while moving, counts {lo}..{hi} around it"
        await task

    async def end(self):
        await self.tb.finish([self.core])


def speed_ns(kind):
    return {"max": MIN_EDGE * CLK_NS, "fast": random.randint(MIN_EDGE, 40) * CLK_NS,
            "slow": random.randint(200, 2000) * CLK_NS}[kind]


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_quad(dut, prog, core):
    """Random walk: 15-30 moves of 1-400 state changes, either direction, edge
    spacing from the limit to 40 us, snapshots after each move and some while
    moving (QD-C1, QD-C2, QD-C6, QD-C7)."""
    q = Quad(dut, prog, core)
    await q.start()
    last = 0
    for _ in range(random.randint(15, 30)):
        n = random.choice([1, -1]) * random.randint(1, 400)
        sp = random.choice(["max", "fast", "fast", "slow"])
        q.cov.hit("move", "reversal" if (n > 0) != (last > 0) and last else "forward" if n > 0 else "backward")
        q.cov.hit("speed", sp)
        last = n
        if random.random() < 0.3:
            await q.check_moving(speed_ns(sp), n)
        else:
            await q.enc.move(n, speed_ns(sp))
        await q.check_still()
    await q.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_quad_directed(dut, prog, core):
    """Directed: +37, -12, -30 counts (the architecture model: 37, 25, -5); a
    reversal at each of the 4 states; every move at the edge-rate limit; one
    state change back and forth across each edge (QD-C1, QD-C3, QD-C4)."""
    q = Quad(dut, prog, core)
    await q.start()
    dt = MIN_EDGE * CLK_NS
    q.cov.hit("speed", "max")
    for counts, want in ((37, 37), (-12, 25), (-30, -5)):
        q.cov.hit("move", "forward" if counts > 0 else "backward")
        await q.enc.move(4 * counts, dt)
        assert await q.check_still() == want, f"QD-C1: the architecture model expects {want}"
    for k in range(4):                                   # reversal after k extra state changes
        q.cov.hit("move", "reversal")
        await q.enc.move(8 + k, dt)
        await q.enc.move(-(8 + k), dt)
        await q.check_still()
    await q.enc.move(-q.enc.pos, dt)                     # back to 0, then below 0
    await q.check_still()
    await q.enc.move(-4 * 3, dt)
    await q.check_still()
    await q.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_quad_wrap(dut, prog, core):
    """Directed (QD-C3): 65536 + 5 counts forward at the edge-rate limit: the 16-bit
    count wraps and reads 5."""
    q = Quad(dut, prog, core)
    await q.start()
    await q.enc.move(4 * (65536 + 5), MIN_EDGE * CLK_NS)
    v = await q.check_still()
    assert v == 5, f"QD-C3: after 65541 counts the snapshot is {v}, expected 5 (16-bit wrap)"
    await q.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_quad_vibration(dut, prog, core):
    """Directed (QD-C5): the encoder rests on an A edge and vibrates: 20 times one
    state change forward and back (A toggles, B still). The shaft does not move,
    so the count must not change by more than 1 (F-1)."""
    q = Quad(dut, prog, core)
    await q.start()
    await q.enc.move(4 * 10, 2000)
    before = (await q.snapshot())[0]
    for _ in range(20):
        await q.enc.step(1, 2000)
        await q.enc.step(-1, 2000)
    after = (await q.snapshot())[0]
    assert q.enc.pos == 40, "TB: the encoder moved"
    assert abs(after - before) <= 1, \
        f"QD-C5: the count went from {before} to {after} while the encoder vibrated on one A edge (position unchanged)"
    await q.end()
