"""NEC IR receive tests (checks and tests: protocols/nec_ir/nec_testplan.md).

    test_nec                  random:   program x sub-core (pulse trains of random widths)
    test_nec_directed         directed: program x sub-core (NEC frame with jitter, repeat code,
                                        saturation, the shortest pulses, FIFO B overflow)
    test_nec_short_pulse      directed: marks and spaces shorter than the limit (F-1)

The TB is the IR receiver module (drives ui4: low = mark) and the main core (pops
FIFO B, classifies the widths). The program measures every mark and space in
microseconds and ends a frame with a MARK 12 ms after the last edge.
"""

import random

import cocotb

from env import image
from env.coverage import Coverage
from env.tb import CLK_NS, CLR_ERR, FB_DEPTH, SubcoreTB, programs
from env.trace import now_ns
from nec import Driver, classify, frame, repeat, widths

PROGRAMS = programs({"nec_ir_rx": "software/proto_asm/examples/nec_ir_rx.s"})
CORES = ["sc0", "sc1"]
TOL_US = 1.1            # width error: the 1 us tick + the edge-to-tick latency (5 clocks)
TIMEOUT_US = 12000      # frame end after the last edge (T2)
SAT = 0xFFFF            # the counter saturates at 65535 us
MIN_MARK, MIN_SPACE = 3, 2   # clocks: shortest mark / space measured correctly (testplan §3)


def wbin(us):
    return "short" if us < 10 else "long" if us > 1000 else "mid"


class Nec:
    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg = img.config(core)
        self.pin = cfg["EVU0.PIN"]
        self.end_state = img.symbols(core)["END"]
        tick = (cfg["T1_PER"] + 1) * CLK_NS
        assert tick == 1000, f"N-2: T1 tick {tick} ns, not 1 us"
        tb.log.info("NEC RX %s on %s, input %s, tick %d ns", img.name, core, self.pin, tick)
        self.cov = Coverage("nec_ir")
        for p, bins in (("kind", ["train", "frame", "repeat", "saturate", "min_width", "overflow"]),
                        ("width", ["short", "mid", "long"]), ("jitter", ["none", "some"]), ("core", CORES)):
            self.cov.point(p, bins)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.fb = []                      # (word, tagged, time)
        self.draining = True

    async def start(self, drain=True):
        await self.tb.load(self.img)
        self.win = self.tb.window(self.core)
        self.drv = Driver(self.tb.pads, self.pin)
        if drain:
            cocotb.start_soon(self._drain())
        await self.tb.cycles(100)

    async def _drain(self):
        while True:
            item = await self.win.pop_b()
            if item:
                self.fb.append((item[0], item[1], now_ns()))
            await self.tb.cycles(10)

    async def train(self, pulses, jitter_us=0.0, kind="train", exact=True):
        """Drive one pulse train, wait for the frame end, check the widths (NR-C1),
        the MARK and its time (NR-C2). exact=False (pulses below the limit): only
        one MARK at the right time and the total time measured (NR-C7).
        Returns the widths received."""
        self.cov.hit("kind", kind)
        self.cov.hit("jitter", "some" if jitter_us else "none")
        n0 = len(self.fb)
        driven = await self.drv.send(pulses, jitter_us)
        t_last = now_ns()
        await self.tb.cycles(int((TIMEOUT_US + 300) * 1000 / CLK_NS))
        exp = [min(w, SAT) for w in widths(driven)]
        got = self.fb[n0:]
        ws = [w for w, t, _ in got if not t]
        marks = [(w, tt) for w, t, tt in got if t]
        if not exact:
            assert len(marks) == 1 and marks[0][0] == self.end_state, \
                f"NR-C7: {len(marks)} frame ends for one train (widths {ws}), expected one MARK"
            dt = (marks[0][1] - t_last) / 1000
            assert TIMEOUT_US - TOL_US <= dt <= TIMEOUT_US + 50, f"NR-C7: MARK {dt:.0f} us after the last edge"
            assert abs(sum(ws) - sum(exp)) <= TOL_US * len(exp), \
                f"NR-C7: {sum(ws)} us measured in total, {sum(exp):.1f} us driven ({ws})"
            return ws
        assert len(ws) == len(exp), f"NR-C1: {len(ws)} widths received, {len(exp)} driven: {ws[:6]}… vs {[round(x) for x in exp[:6]]}…"
        bad = [(i, g, e) for i, (g, e) in enumerate(zip(ws, exp)) if abs(g - e) > TOL_US]
        assert not bad, f"NR-C1: width {bad[0][0]}: {bad[0][1]} us, driven {bad[0][2]:.2f} us ({len(bad)} off by more than {TOL_US} us)"
        assert len(marks) == 1 and marks[0][0] == self.end_state, f"NR-C2: frame end words {marks}, expected one MARK (state END)"
        dt = (marks[0][1] - t_last) / 1000
        assert TIMEOUT_US - TOL_US <= dt <= TIMEOUT_US + 50, f"NR-C2: MARK {dt:.0f} us after the last edge, expected {TIMEOUT_US} us"
        for w in exp:
            self.cov.hit("width", wbin(w))
        return ws

    async def end(self):
        await self.tb.finish([self.core])


def random_train(n, lo=2, hi=3000):
    """Marks and spaces of random widths (us), starting and ending with a mark."""
    return [(0 if i % 2 == 0 else 1, random.choice([random.uniform(lo, 20), random.uniform(20, 1000),
                                                    random.uniform(1000, hi)])) for i in range(2 * n - 1)]


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_nec(dut, prog, core):
    """Random: 3 pulse trains of 5-40 marks, widths 2 us to 3 ms (NR-C1, NR-C2)."""
    n = Nec(dut, prog, core)
    await n.start()
    for _ in range(3):
        await n.train(random_train(random.randint(5, 40)))
    await n.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_nec_directed(dut, prog, core):
    """Directed: an NEC frame (address 0x04, command 0x45) with +-60 us edge jitter,
    decoded by the main core; a repeat code; a 70 ms mark (saturates at 65535 us);
    marks and spaces at the shortest measured width; FIFO B overflow while nobody
    pops, then cleared (NR-C1 to NR-C6)."""
    n = Nec(dut, prog, core)
    await n.start(drain=False)
    # NR-C6: FIFO B overflow (4 widths + MARK, nobody popping)
    n.cov.hit("kind", "overflow")
    await n.drv.send([(0, 100), (1, 200), (0, 300), (1, 400), (0, 500)])
    await n.tb.cycles(int((TIMEOUT_US + 300) * 1000 / CLK_NS))
    st, lv = await n.win.status(), await n.win.levels()
    assert st["fb_ovr"] and lv["fb"] == FB_DEPTH, f"NR-C6: after 6 words into FIFO B: {st}, {lv}"
    first = [await n.win.pop_b() for _ in range(FB_DEPTH)]
    assert [w for w, _ in first] == [100, 200] or all(abs(w - e) <= TOL_US for (w, _), e in zip(first, (100, 200))), \
        f"NR-C6: FIFO B kept {first}, expected the first two widths"
    await n.win.ctrl(CLR_ERR)
    assert not (await n.win.status())["fb_ovr"], "NR-C6: CLR_ERR did not clear FB_OVR"
    cocotb.start_soon(n._drain())
    ws = await n.train(frame(0x04, 0x45), jitter_us=60, kind="frame")           # NR-C3
    assert classify(ws) == ("frame", 0x04, 0x45), f"NR-C3: decoded {classify(ws)}"
    ws = await n.train(repeat(), kind="repeat")
    assert classify(ws) == ("repeat",), f"NR-C3: decoded {classify(ws)}"
    await n.train([(0, 70000), (1, 100), (0, 100)], kind="saturate")           # NR-C4
    m, sp = MIN_MARK * CLK_NS / 1000, MIN_SPACE * CLK_NS / 1000                 # NR-C5
    await n.train([(0, 50), (1, 50), (0, m), (1, 50), (0, 50), (1, sp), (0, 50)], kind="min_width")
    await n.end()


SHORT = {                                  # noise below the limit, inside a train (clocks)
    "mark_1": [(0, 100), (1, 100), (0, 1), (1, 100), (0, 100)],
    "mark_2": [(0, 100), (1, 100), (0, 2), (1, 100), (0, 100)],
    "space_1": [(0, 100), (1, 100), (0, 100), (1, 1), (0, 100)],
    "space_3_mark_2": [(0, 100), (1, 3), (0, 2), (1, 50), (0, 100)],
}


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES, case=[cocotb.Param(k, name=k) for k in SHORT])
async def test_nec_short_pulse(dut, prog, core, case):
    """Directed (NR-C7): a mark or space shorter than the limit inside a train
    (noise on the receiver output; widths >= 50 us in us, the short ones in
    clocks). It may be dropped, but the program must not hang or end the frame
    early: one MARK, 12 ms after the last edge, and the total time measured (F-1)."""
    n = Nec(dut, prog, core)
    await n.start()
    p = [(lv, w if w >= 50 else w * CLK_NS / 1000) for lv, w in SHORT[case]]
    await n.train(p, kind="min_width", exact=False)
    await n.end()
