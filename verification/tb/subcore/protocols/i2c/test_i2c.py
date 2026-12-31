"""I2C controller tests (checks and tests: protocols/i2c/i2c_testplan.md).

    test_i2c_controller            random:   program x sub-core x traffic
    test_i2c_controller_directed   directed: program x sub-core
    test_i2c_multi                 random:   multi-controller (chip file, sc0) x traffic,
                                             UART TX on sc1 at the same time
    test_i2c_multi_arbitration     directed: lose / win arbitration x competitor clock
    test_i2c_multi_busy_bus        directed: main core starts while another controller
                                             has the bus

The TB is the main core (FIFO A words, FIFO B pops), the I2C target (a plan per
transaction: address ACK, NACK, read data; clock stretching) and, for the
multi-controller, a second controller. Every expected bus event, FIFO B word and
written byte is known from the plan before the transfer runs.
"""

import random
import re

import cocotb
from env import image
from env.coverage import Coverage
from env.data import data_bin, data_corners, data_value
from env.tb import CLK_NS, FLUSH_A, SubcoreTB, pad_index, programs
from env.trace import Trace, now_ns
from i2c import (STANDARD, Competitor, Line, Target, byte_word, decode, read_word, start_word,
                 timing_errors)
from uart import Format, Monitor

CTL_PROGRAMS = programs({"i2c_controller": "software/proto_asm/examples/i2c_controller.s"})
# the multi-controller needs 24 states (.split 24): it runs from the chip file, on sc0,
# with UART TX on sc1 in the rows left
MULTI_PROGRAMS = programs({"i2c_multi_with_uart": "software/proto_asm/examples/i2c_multi_with_uart.s"})
CORES = ["sc0", "sc1"]
ADDR = 0x50                   # the TB target's address in the stimulus
TVD_MAX = STANDARD["t_vd_dat"]


def stated_khz(img):
    for h in image.header_comments(img):
        m = re.search(r"(\d+(?:\.\d+)?)\s*kHz", h)
        if m:
            return float(m.group(1))
    return None


def size_bin(n):
    return "0" if n == 0 else "1" if n == 1 else "2-4" if n <= 4 else "5+"


class I2c:
    """One run of an I2C controller program (single or multi-controller)."""

    def __init__(self, dut, prog, core="sc0", multi=False, name=None):
        self.tb = tb = SubcoreTB(dut)
        self.core, self.multi = core, multi
        self.img = img = image.assemble(prog, core=None if multi else core)
        cfg, pins = img.config(core), img.pins(core)
        outs = {k: v for k, v in pins.items() if "pad" in v}
        assert all(v["mode"] == "od" for v in outs.values()), f"IC-1: lines not open drain: {outs}"
        self.sda = next(v["pad"] for v in outs.values() if v.get("init") == "SA")
        self.scl = next(v["pad"] for v in outs.values() if v["pad"] != self.sda)
        t_low, t_high = (cfg["T1_PER"] + 1) * CLK_NS, (cfg["T2_PER"] + 1) * CLK_NS
        khz = stated_khz(img)
        if khz is None:
            tb.log.warning("I-1: %s states no bus rate in its header", img.name)
        tb.log.info("%s on %s: SCL %s SDA %s, T1 %.2f us (tLOW, tSU;STA, tHD;STA), T2 %.2f us (tHIGH, tSU;STO)",
                    img.name, core, self.scl, self.sda, t_low / 1000, t_high / 1000)
        self.khz = khz
        self.cov = Coverage(name or ("i2c_multi" if multi else "i2c_controller"))
        for p, bins in (("kind", ["write", "read", "write_read"]), ("bytes", ["0", "1", "2-4", "5+"]),
                        ("addr_ack", ["ack", "nack"]), ("data_nack", ["none", "nack"]),
                        ("stretch", ["none", "some"]), ("data", ["zero", "ones", "other"])):
            self.cov.point(p, bins)
        if not multi:
            self.cov.point("core", CORES)
            self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.exp_bus, self.exp_fb, self.exp_written = [], [], []
        self.words = []                     # (word, tagged) of the transaction in flight, for a re-queue
        self.fb = []                        # FIFO B pops (word, tagged)
        self.on_mark = None

    async def start(self, stretch=None, tvd_ns=1000, hold_ns=300):
        tb = self.tb
        await tb.load(self.img)
        assert tb.pads.level(self.scl) == 1 and tb.pads.level(self.sda) == 1, "IC-C1: bus not idle after load"
        sva = tb.dut.u_i2c_sva
        sva.scl_bit.value, sva.sda_bit.value = pad_index(self.scl) - 16, pad_index(self.sda) - 16
        sva.en.value = 1
        pr = {"scl": tb.pads.probe(self.scl), "sda": tb.pads.probe(self.sda)}
        self.pr = pr
        self.lines = (Line(tb.pads, self.scl), Line(tb.pads, self.sda))
        self.trace = Trace({**pr, "oe": tb.dut.uio_oe})
        self.trace.start()
        self.target = Target(*self.lines, pr["scl"], pr["sda"], stretch, hold_ns, tvd_ns)
        cocotb.start_soon(self.target.run())
        self.win = tb.window(self.core)
        self.draining = True
        cocotb.start_soon(self._drain())

    async def _drain(self):
        while self.draining:
            item = await self.win.pop_b()
            if item is None:
                await self.tb.cycles(random.randint(5, 50))
                continue
            self.fb.append(item)
            if item[1] and self.on_mark:
                await self.on_mark()

    def plan(self, writes=(), reads=0, addr=ADDR, addr_ack=True, nack_at=None, stop=True, fb=True):
        """Expected bus events, FIFO B words (fb=False: another controller's
        transfer, not in this one's FIFO B) and target log of one transaction
        (START, address, writes or reads, then STOP, or nothing = repeated START
        next). Returns the target plan and the FIFO A words."""
        rw = 1 if reads else 0
        rd = [data_value(8) for _ in range(reads)]
        plan = dict(addr_ack=addr_ack, nack_at=nack_at, read=rd)
        ev = [("S",), ("B", addr << 1 | rw, 0 if addr_ack else 1)]
        acked, written = addr_ack, []
        for i, b in enumerate(writes):
            ev.append(("B", b, 0 if acked and i != nack_at else 1))
            if acked:
                written.append(b)
                if i == nack_at:
                    acked = False
        for i in range(reads):
            ev.append(("B", rd[i] if addr_ack else 0xFF, 0 if i < reads - 1 else 1))
        if stop:
            ev.append(("P",))
        n = 1 + len(writes) + reads
        m = self.multi
        words = [(start_word(addr << 1 | rw, stop=stop and n == 1, multi=m), not m)]
        for i, b in enumerate(writes):
            words.append((byte_word(b, stop=stop and i == n - 2, multi=m), False))
        for i in range(reads):
            words.append((read_word(0 if i < reads - 1 else 1, stop=stop and i == reads - 1, multi=m), False))
        self.exp_bus += ev
        if fb:
            self.exp_fb += [(e[1] << 1 | e[2], False) for e in ev if e[0] == "B"]
        if addr_ack and not rw:
            self.exp_written.append(written)
        self.cov.hit("kind", "read" if reads else "write")
        self.cov.hit("bytes", size_bin(len(writes) or reads))
        self.cov.hit("addr_ack", "ack" if addr_ack else "nack")
        self.cov.hit("data_nack", "nack" if nack_at is not None and addr_ack and not reads else "none")
        for d in list(writes) + rd:
            self.cov.hit("data", data_bin(d, 8))
        return plan, words

    async def transaction(self, *a, **k):
        plan, words = self.plan(*a, **k)
        self.target.plans.append(plan)
        self.words = words
        for w, tag in words:
            await self.win.push_a(w, tag=tag)

    async def requeue(self):
        """The main core after a MARK (arbitration lost): flush FIFO A, push the
        transaction again (architecture §7.6)."""
        await self.win.ctrl(FLUSH_A)
        for w, tag in self.words:
            await self.win.push_a(w, tag=tag)

    async def idle(self, n_fb):
        """Until n_fb FIFO B words are in and SCL is high, or 10 ms without a new
        FIFO B word (a broken transfer: the checks then say what went wrong)."""
        last, since = len(self.fb), now_ns()
        while len(self.fb) < n_fb or self.tb.pads.level(self.scl) == 0:
            await self.tb.cycles(200)
            if len(self.fb) != last:
                last, since = len(self.fb), now_ns()
            elif now_ns() - since > 10e6:
                self.tb.log.error("no FIFO B word for 10 ms: %d of %d words", len(self.fb), n_fb)
                break
        await self.tb.cycles(1000)

    async def end(self, fb_first=()):
        """Wait for the expected FIFO B words (fb_first, then those of the plans),
        then compare bus, FIFO B, target log and timing."""
        tb = self.tb
        exp_fb = list(fb_first) + self.exp_fb
        await self.idle(len(exp_fb))
        self.draining = False
        bus = [e[:-1] for e in decode(self.trace)]
        errs = []
        if bus != self.exp_bus:
            for n, e in enumerate(decode(self.trace)):
                tb.log.info("bus %3d %-40s expected %s", n, f"{e[:-1]} at {e[-1] / 1000:.1f} us",
                            self.exp_bus[n] if n < len(self.exp_bus) else "-")
            i = next((i for i, (a, b) in enumerate(zip(bus, self.exp_bus)) if a != b), min(len(bus), len(self.exp_bus)))
            t_bad = decode(self.trace)[min(i, len(bus) - 1)][-1]
            tr = self.trace
            ch = sorted([(t, n, tr.level(n, t + 1e-3)) for n in ("scl", "sda", "oe") for t in tr.changes(n, t_bad - 25000, t_bad + 2000)])
            for t, n, v in ch:
                tb.log.info("  %.2f us %s=%s", t / 1000, n, v if n != "oe" else f"{v & 3:02b}")
            errs.append(f"IC-C2: bus event {i}: expected {self.exp_bus[i:i + 3]}, got {bus[i:i + 3]}")
        if self.fb != exp_fb:
            errs.append(f"IC-C3: FIFO B {[(hex(w), t) for w, t in self.fb]}, expected {[(hex(w), t) for w, t in exp_fb]}")
        if self.target.written != self.exp_written:
            errs.append(f"IC-C2: target received {self.target.written}, expected {self.exp_written}")
        terr, m = timing_errors(self.trace)                                  # IC-C4, IC-C5
        errs += [f"IC-C4: {e}" for e in terr[:3]]
        if m["period"]:
            khz = 1e6 / m["period"]
            if self.khz and abs(khz / self.khz - 1) > 0.05:
                errs.append(f"IC-C5: {khz:.1f} kHz measured, header states {self.khz} kHz")
        self.cov.hit("stretch", "some" if self.target.stretched else "none")
        tb.log.info("%d bus events, %d FIFO B words; %d stretches; smallest: %s", len(bus), len(self.fb),
                    self.target.stretched, {k: round(v) for k, v in m.items() if v is not None})
        assert not errs, "; ".join(errs)
        await tb.finish(self.img.cores() if self.multi else [self.core])


async def random_traffic(b, n, stretchy):
    """n random transactions: writes, reads, write + repeated-START read; NACKs."""
    for _ in range(n):
        kind = random.choice(["write", "read", "write_read"])
        nack = random.random() < 0.2
        addr_ack = random.random() > 0.1
        nb = random.choice([0, 1, random.randint(2, 4), random.randint(5, 8)])
        if kind in ("write", "write_read"):
            data = [data_value(8) for _ in range(nb if kind == "write" else max(nb, 1))]
            await b.transaction(data, addr_ack=addr_ack, nack_at=random.randrange(len(data)) if nack and data else None,
                                stop=kind == "write")
        if kind in ("read", "write_read"):
            if kind == "write_read":
                b.cov.hit("kind", "write_read")
            await b.transaction(reads=random.randint(1, 6), addr_ack=addr_ack)
        if random.random() < 0.3:
            await b.tb.cycles(random.randint(1, 3000))


@cocotb.test()
@cocotb.parametrize(prog=CTL_PROGRAMS, core=CORES, stretch=["none", "some"])
async def test_i2c_controller(dut, prog, core, stretch):
    """Random: writes, reads, write + repeated-START read, address and data
    NACKs, target data delay and (for `some`) clock stretching (IC-C1 to IC-C7)."""
    b = I2c(dut, prog, core)
    st = (lambda: random.choice([0] * 6 + [random.randint(1000, 60000)])) if stretch == "some" else None
    await b.start(stretch=st, tvd_ns=random.uniform(300, TVD_MAX), hold_ns=random.uniform(0, 1000))
    await random_traffic(b, random.randint(6, 14), stretch == "some")
    await b.end()


@cocotb.test()
@cocotb.parametrize(prog=CTL_PROGRAMS, core=CORES)
async def test_i2c_controller_directed(dut, prog, core):
    """Directed: write of the data corners; reads with the target's data valid at
    the Standard-mode limit (3.45 us); write + repeated-START read; address NACK
    on a write and on a read; data NACK in the middle; clock stretching on every
    bit of a byte, on the ACK bit and long (200 us) (IC-C1 to IC-C7)."""
    b = I2c(dut, prog, core)
    n = [0]

    def st():                        # stretch from the 50th SCL fall: every fall for 10, then one long
        n[0] += 1
        return 3000 if 50 <= n[0] < 60 else 200000 if n[0] == 70 else 0
    await b.start(stretch=st, tvd_ns=TVD_MAX, hold_ns=0)
    await b.transaction(data_corners(8))
    await b.transaction(reads=4)
    await b.transaction([0x00, 0x10], stop=False)               # repeated START
    b.cov.hit("kind", "write_read")
    await b.transaction(reads=3)
    await b.transaction([0xAA], addr_ack=False)                 # nobody at the address
    await b.transaction(reads=2, addr_ack=False)
    await b.transaction([0x11, 0x22, 0x33, 0x44], nack_at=1)    # target NACKs the 2nd byte
    await b.transaction([])                                     # address only
    await b.end()


@cocotb.test()
@cocotb.parametrize(prog=MULTI_PROGRAMS)
async def test_i2c_multi(dut, prog):
    """Random, multi-controller alone on the bus (chip file: sc0 runs it in 24
    states, sc1 runs UART TX in the rows left): the same traffic and checks as
    the single controller (IC-C1 to IC-C7, IC-C9); UART frames on sc1 at the
    same time must be correct (IC-C10)."""
    b = I2c(dut, prog, "sc0", multi=True)
    await b.start(stretch=lambda: random.choice([0] * 8 + [random.randint(1000, 30000)]),
                  tvd_ns=random.uniform(300, TVD_MAX))
    tx = next(p["pad"] for p in b.img.pins("sc1").values() if p.get("name") == "TX")
    fmt, got = Format.of("8N1"), []
    cocotb.start_soon(Monitor(b.tb.pads.probe(tx), 10, 434 * CLK_NS, lambda w, t: got.append(w)).run())
    sent = [data_value(8) for _ in range(3)]
    for d in sent:
        await b.tb.sc1.push_a(fmt.build(d))
    await random_traffic(b, random.randint(4, 8), True)
    await b.end()
    assert [fmt.parse(w)[0] for w in got] == sent, f"IC-C10: UART on sc1 sent {got}, expected {sent}"


LOST = "LOST"


@cocotb.test()
@cocotb.parametrize(prog=MULTI_PROGRAMS, case=[cocotb.Param(c, name=c) for c in ("lose_address", "lose_data", "win")],
                    clock=["slower", "faster"])
async def test_i2c_multi_arbitration(dut, prog, case, clock):
    """Directed (IC-C8): a second controller starts at the same time. lose_*: it
    sends a 0 where this one sends a 1, in the address (bit 0) or in the data
    byte (bit 1): this controller must stop at once, release both lines, MARK
    (state LOST) and wait for the STOP; the main core flushes FIFO A and
    re-queues; the retry completes. win: the other one loses; this transfer is
    unchanged. clock: the other controller's SCL high phase is longer or shorter
    than this one's (UM10204 clock synchronisation; `faster` fails: F-1)."""
    b = I2c(dut, prog, "sc0", multi=True)
    arb = Coverage("i2c_multi_arb")
    arb.point("case", ["lose_address", "lose_data", "win"])
    arb.point("clock", ["slower", "faster"])
    arb.hit("case", case)
    arb.hit("clock", clock)
    b.tb.coverage.append(arb)
    await b.start()
    comp = Competitor(*b.lines, b.pr["scl"], b.pr["sda"], t_low=5000 if clock == "slower" else 5200,
                      t_high=5200 if clock == "slower" else 4800)
    mine = [0x5A, 0x99]
    other = {"lose_address": (0x30, [0x11]), "lose_data": (ADDR, [0x1A]), "win": (0x70, [0x22])}[case]
    lost_state = b.img.symbols("sc0")[LOST]
    if case == "win":
        plan, words = b.plan(mine)
        b.target.plans.append(plan)
        task = cocotb.start_soon(comp.transfer([other[0] << 1] + other[1]))
        b.words = words
        for w, t in words:
            await b.win.push_a(w, tag=t)
        lost_at = await task
        assert lost_at is not None, "the other controller did not lose"
        await b.end()
        return
    # the other controller's transfer, as the bus and the target see it
    b.plan(other[1], addr=other[0], fb=False)
    b.target.plans.append(dict(addr_ack=True))
    done_before = 1 if case == "lose_data" else 0                # bytes this one finished before losing
    plan, words = b.plan(mine)                                   # the retry
    b.target.plans.append(plan)
    b.words = words
    b.on_mark = b.requeue
    task = cocotb.start_soon(comp.transfer([other[0] << 1] + other[1]))
    for w, t in words:
        await b.win.push_a(w, tag=t)
    assert await task is None, "IC-C8: this controller kept driving after the other one won the bit (arbitration loss missed, F-1)"
    t_stop = now_ns()
    await b.end(fb_first=[(ADDR << 1 << 1, False)] * done_before + [(lost_state, True)])
    # IC-C8: from the lost bit until the other controller's STOP, both lines released
    tr = b.trace
    s = decode(tr)[0][-1]
    rises = tr.edges("scl", 1, s)
    k = 0 if case == "lose_address" else 10
    bits = (1 << (pad_index(b.scl) - 16)) | (1 << (pad_index(b.sda) - 16))
    t_free = rises[k] + 6000
    held = [t for t, v in zip(tr.t["oe"], tr.v["oe"]) if t_free <= t < t_stop and v & bits]
    assert tr.level("oe", t_free) & bits == 0 and not held, \
        f"IC-C8: this controller drove the bus after losing (at {held[:1] or t_free} ns)"


@cocotb.test()
@cocotb.parametrize(prog=MULTI_PROGRAMS)
async def test_i2c_multi_busy_bus(dut, prog):
    """Directed (IC-C9): another controller has the bus (START, 3 bytes, STOP);
    the main core pushes a transfer in the middle of it. This controller must
    not touch the bus until the STOP (plus tBUF), then make its transfer; the
    other transfer must be intact (F-2)."""
    b = I2c(dut, prog, "sc0", multi=True)
    await b.start()
    comp = Competitor(*b.lines, b.pr["scl"], b.pr["sda"], t_high=5200)
    b.plan([0x22, 0x33], addr=0x30, fb=False)
    b.target.plans.append(dict(addr_ack=True))
    task = cocotb.start_soon(comp.transfer([0x60, 0x22, 0x33], start_now=True))
    await b.tb.cycles(1500)                                       # about bit 3 of the address
    t_push = now_ns()
    await b.transaction([0x5A])
    await task
    t_stop = now_ns()
    tr = b.trace
    bits = (1 << (pad_index(b.scl) - 16)) | (1 << (pad_index(b.sda) - 16))
    held = [t for t, v in zip(tr.t["oe"], tr.v["oe"]) if t_push <= t < t_stop and v & bits]
    assert not held, f"IC-C9: this controller drove the bus at {held[0]:.0f} ns while it was busy (push at {t_push:.0f} ns)"
    await b.end()


async def stretch_sweep(b):
    """IC-C7: the target holds every SCL low phase for 5.1 us + (n x 7 mod 261)
    clocks after the fall, i.e. 5.1 to 10.3 us: longer than the controller's own
    tLOW, so the SCL rise lands on every phase of its 250-clock T1 period, in
    1-clock steps; 30 bytes written, 12 read."""
    n = [0]

    def st():
        n[0] += 1
        return 5100 + (n[0] * 7 % 261) * CLK_NS
    await b.start(stretch=st)
    for _ in range(3):
        await b.transaction([data_value(8) for _ in range(10)])
    await b.transaction(reads=12)
    await b.end()


@cocotb.test()
@cocotb.parametrize(prog=CTL_PROGRAMS, core=CORES)
async def test_i2c_controller_stretch_sweep(dut, prog, core):
    """Directed: clock stretching swept over every timer phase (IC-C7, F-3)."""
    await stretch_sweep(I2c(dut, prog, core))


@cocotb.test()
@cocotb.parametrize(prog=MULTI_PROGRAMS)
async def test_i2c_multi_stretch_sweep(dut, prog):
    """Directed: clock stretching swept over every timer phase (IC-C7, F-3)."""
    await stretch_sweep(I2c(dut, prog, "sc0", multi=True))
