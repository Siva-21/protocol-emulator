"""JTAG host tests (checks and tests: protocols/jtag/jtag_testplan.md).

    test_jtag                random:   program x sub-core x feed
    test_jtag_directed       directed: program x sub-core (TAP reads and writes, lengths, TDO limit)
    test_jtag_back_to_back   directed: sequences of 8 x k TCKs queued back to back (F-1)

The TB is the main core (FIFO A: a TCK count, then words of 8 (TMS, TDI) pairs;
FIFO B pops) and an IEEE 1149.1 TAP on the pins (Tap). Every TCK rise is
decoded from the pads; TDO expectations come from the TAP model.
"""

import random

import cocotb

from env import image
from env.coverage import Coverage
from env.data import data_bin, data_corners
from env.tb import CLK_NS, FA_DEPTH, FA_PUSH, SubcoreTB, pad_index, programs
from env.trace import Trace, now_ns
from jtag import IDCODE, IR_BYPASS, IR_DATA, Path, Tap, count_word, pair_words, tdo_words

PROGRAMS = programs({"jtag": "software/proto_asm/examples/jtag.s"})
CORES = ["sc0", "sc1"]
TDO_MAX = 2             # clocks: TDO valid after the TCK fall, at most (measured: 2.5 fails)
EPS = 0.01


def len_bin(n):
    return "1-7" if n < 8 else "8k" if n % 8 == 0 else "9+"


class Jtag:
    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg, pins = img.config(core), img.pins(core)
        assert cfg.get("SA_CFG.LANES") in (2, "2") and cfg.get("SA_CFG.MSB", "lsb") == "lsb", \
            "J-2: SA must be 2 lanes, LSB first"
        outs = sorted((k, v) for k, v in pins.items() if "pad" in v)
        self.tck = next(v["pad"] for k, v in outs if cfg.get(f"OUT{k[1:]}.AUX") == "CLK1")
        sa = [v["pad"] for k, v in outs if v.get("init") == "SA"]
        assert len(sa) == 2, f"J-3: two outputs follow SA (TMS lane 0, TDI lane 1): {pins}"
        self.tms, self.tdi = sa
        self.tdo = cfg["SB_CFG.PIN"]
        self.period = cfg["T1_PER"] + 1
        self.hi, self.lo = cfg["T1_PER"] - cfg.get("T1_CMP", 0), cfg.get("T1_CMP", 0) + 1
        tb.log.info("JTAG %s on %s: TCK %s TMS %s TDI %s TDO %s, TCK %.2f MHz (%d/%d clocks)",
                    img.name, core, self.tck, self.tms, self.tdi, self.tdo, 1e3 / (self.period * CLK_NS),
                    self.hi, self.lo)
        self.cov = Coverage("jtag")
        for p, bins in (("length", ["1-7", "8k", "9+"]), ("feed", ["idle", "back_to_back"]),
                        ("tdo_delay", ["0", "inside", "max"]), ("tap", ["ir", "dr", "idcode", "bypass"]),
                        ("data", ["zero", "ones", "other"]), ("core", CORES)):
            self.cov.point(p, bins)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.seqs = []                       # pairs of every sequence, in order
        self.fb = []

    async def start(self, delay=0):
        tb = self.tb
        await tb.load(self.img)
        # JT-C1: TCK low (TMS / TDI follow SA and matter only at a TCK rise)
        assert tb.pads.level(self.tck) == 0, "JT-C1: TCK not low after load"
        self.tms_after_load = tb.pads.level(self.tms)
        sva = tb.dut.u_jtag_sva
        sva.tck_sel.value, sva.tms_sel.value, sva.tdi_sel.value = (pad_index(p) for p in (self.tck, self.tms, self.tdi))
        sva.hi.value, sva.lo.value = self.hi, self.lo
        sva.en.value = 1
        pr = {n: tb.pads.probe(p) for n, p in (("tck", self.tck), ("tms", self.tms), ("tdi", self.tdi), ("tdo", self.tdo))}
        self.trace = Trace(pr)
        self.trace.start()
        self.delay = delay
        self.tap = Tap(tb.pads, self.tdo, pr["tck"], pr["tms"], pr["tdi"], lambda: self._delay_ns())
        cocotb.start_soon(self.tap.run())
        self.win = tb.window(self.core)
        cocotb.start_soon(self._drain())

    def _delay_ns(self):
        d = random.uniform(0, TDO_MAX) if self.delay is None else self.delay
        return d * CLK_NS

    def set_delay(self, clocks):
        self.delay = clocks
        self.cov.hit("tdo_delay", "inside" if clocks is None else "0" if clocks == 0
                     else "max" if clocks == TDO_MAX else "inside")

    async def _drain(self):
        while True:
            item = await self.win.pop_b()
            if item is None:
                await self.tb.cycles(random.randint(1, 8))
            else:
                self.fb.append(item[0])

    def rises(self):
        return len(self.trace.edges("tck", 1))

    async def wait_sent(self):
        """Until every TCK of the queued sequences has been seen and FIFO A is empty."""
        total = sum(len(p) for p in self.seqs)
        while self.rises() < total or (await self.win.levels())["fa"]:
            await self.tb.cycles(20)
        await self.tb.cycles(20)

    async def send(self, pairs, back_to_back=True):
        """Queue one sequence. After a sequence of 8 x k TCKs the next one is
        queued only when it is done (F-1), unless back_to_back is forced by a test."""
        if self.seqs and (len(self.seqs[-1]) % 8 == 0 or not back_to_back):
            await self.wait_sent()
        self.cov.hit("feed", "back_to_back" if back_to_back and self.seqs and len(self.seqs[-1]) % 8 else "idle")
        self.cov.hit("length", len_bin(len(pairs)))
        tdi = [d for _, d in pairs[:8]]
        self.cov.hit("data", data_bin(sum(b << i for i, b in enumerate(tdi)), len(tdi)))
        self.seqs.append(list(pairs))
        await self.push_seq(pairs)

    async def push_seq(self, pairs, gap=0):
        """The count word and the first pair word in back-to-back bus cycles (a
        main core with both stores in a row; gap > 0: that many clocks between
        them, F-2), then the other pair words as FIFO A has room."""
        words = pair_words(pairs)
        while (await self.win.levels())["fa"] > FA_DEPTH - 2:
            pass
        await self.tb.bus.write(self.win.base + FA_PUSH, count_word(len(pairs)))
        if gap:
            await self.tb.cycles(gap)
        await self.tb.bus.write(self.win.base + FA_PUSH, words[0])
        for w in words[1:]:
            await self.win.push_a(w)

    async def path(self, p, back_to_back=True):
        await self.send(p.pairs, back_to_back)

    async def end(self):
        tb = self.tb
        await self.wait_sent()
        n_words = sum(len(tdo_words([0] * len(p))) for p in self.seqs)
        t0 = now_ns()
        while len(self.fb) < n_words and now_ns() - t0 < 1e6:
            await tb.cycles(50)
        await tb.cycles(100)
        tr, errs = self.trace, []
        rises = tr.edges("tck", 1)
        pins = [(tr.level("tms", r), tr.level("tdi", r)) for r in rises]
        exp = [p for s in self.seqs for p in s]
        if pins != exp:                                                       # JT-C4
            i = next((i for i, (a, b) in enumerate(zip(pins, exp)) if a != b), min(len(pins), len(exp)))
            errs.append(f"JT-C4: TCK {i}: (TMS, TDI) {pins[i:i + 4]}, expected {exp[i:i + 4]} "
                        f"({len(pins)} TCKs, {len(exp)} expected)")
        exp_fb, k = [], 0                                                     # JT-C5
        for s in self.seqs:
            exp_fb += tdo_words(self.tap.tdo_at_rise[k:k + len(s)])
            k += len(s)
        if self.fb != exp_fb:
            i = next((i for i, (a, b) in enumerate(zip(self.fb, exp_fb)) if a != b), min(len(self.fb), len(exp_fb)))
            errs.append(f"JT-C5: FIFO B word {i}: {[hex(w) for w in self.fb[i:i + 3]]}, "
                        f"expected {[hex(w) for w in exp_fb[i:i + 3]]} ({len(self.fb)} words, {len(exp_fb)} expected)")
        # JT-C2: TCK low phases inside a sequence exact; JT-C3: setup / hold of TMS, TDI
        falls = tr.edges("tck", 0)
        k, bad_lo, setup, hold = 0, [], float("inf"), float("inf")
        for s in self.seqs:
            r = rises[k:k + len(s)]
            for a, b in zip(r, r[1:]):
                f = [x for x in falls if a < x < b]
                if f and abs((b - f[0]) / CLK_NS - self.lo) > EPS:
                    bad_lo.append((b - f[0]) / CLK_NS)
            k += len(s)
        for t in tr.changes("tms") + tr.changes("tdi"):
            nr = [x for x in rises if x > t]
            pr_ = [x for x in rises if x < t]
            if nr and pr_ and nr[0] - pr_[-1] < 2 * self.period * CLK_NS:
                setup = min(setup, (nr[0] - t) / CLK_NS)
                hold = min(hold, (t - pr_[-1]) / CLK_NS)
        if bad_lo:
            errs.append(f"JT-C2: TCK low {bad_lo[:3]} clocks inside a sequence, expected {self.lo}")
        if setup < self.lo - 1 - EPS or hold < self.hi - EPS:
            errs.append(f"JT-C3: TMS/TDI setup {setup:.1f} / hold {hold:.1f} clocks around the TCK rise")
        tb.log.info("%d sequences, %d TCKs, %d FIFO B words; TMS/TDI setup %.1f, hold %.1f clocks; "
                    "TAP ended in %s", len(self.seqs), len(rises), len(self.fb), setup, hold, self.tap.state)
        assert not errs, "; ".join(errs)
        await tb.finish([self.core])

    def tdo_of(self, seq_index):
        """TDO bits seen by the DUT (from FIFO B) during one sequence."""
        k = sum(len(tdo_words([0] * len(s))) for s in self.seqs[:seq_index])
        s = self.seqs[seq_index]
        words = self.fb[k:k + len(tdo_words([0] * len(s)))]
        return [(w >> b) & 1 for w in words for b in range(8)][:len(s)]


def random_pairs(n):
    return [(random.randint(0, 1), random.randint(0, 1)) for _ in range(n)]


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES, feed=[cocotb.Param(f, name=f) for f in ("idle", "back_to_back")])
async def test_jtag(dut, prog, core, feed):
    """Random: 10-30 sequences of random TMS / TDI, 1-40 TCKs each (the TAP
    model follows wherever TMS goes), queued back to back or one at a time;
    TDO delay 0-2 clocks (JT-C1 to JT-C7)."""
    j = Jtag(dut, prog, core)
    j.set_delay(random.choice([0, TDO_MAX, None]))
    await j.start(j.delay)
    for _ in range(random.randint(10, 30)):
        await j.send(random_pairs(random.choice([random.randint(1, 7), 8 * random.randint(1, 3),
                                                 random.randint(9, 40)])), back_to_back=feed == "back_to_back")
    await j.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES, tdo=[cocotb.Param(0, name="0"), cocotb.Param(TDO_MAX, name="max")])
async def test_jtag_directed(dut, prog, core, tdo):
    """Directed: TAP reset; IDCODE read (must be 0x4BA00477 through the DUT);
    IR = DATA, write the data corners and read each back; BYPASS (1-bit DR);
    sequence lengths 1, 7, 8, 9, 15, 16, 17 and 64 (FIFO A refilled while TCK
    runs); TDO delay 0 or at the limit (JT-C1 to JT-C8)."""
    j = Jtag(dut, prog, core)
    j.set_delay(tdo)
    await j.start(tdo)
    await j.path(Path().reset())
    await j.path(Path().dr(0, 32))                                   # IDCODE after reset
    j.cov.hit("tap", "idcode")
    idx_id = len(j.seqs) - 1
    await j.path(Path().ir(IR_DATA))
    j.cov.hit("tap", "ir")
    reads = []
    for v in [0x00000000, 0xFFFFFFFF, 0x55555555, 0xAAAAAAAA, 0xDEADBEEF, 0x00000001, 0x80000000]:
        await j.path(Path().dr(v, 32))                               # write v (and read the old value)
        reads.append((len(j.seqs), v))
    await j.path(Path().dr(0, 32))                                   # read the last value
    j.cov.hit("tap", "dr")
    await j.path(Path().ir(IR_BYPASS))
    await j.path(Path().dr(0b1011, 4))                               # through the 1-bit bypass register
    idx_bp = len(j.seqs) - 1
    j.cov.hit("tap", "bypass")
    for n in (1, 7, 8, 9, 15, 16, 17, 64):
        await j.send([(0, random.randint(0, 1)) for _ in range(n)])       # TMS 0: stays in RTI
    await j.end()
    # JT-C8: what the DUT received means what the TAP holds
    pre = 3                                                           # RTI -> Select -> Capture -> Shift
    bits = j.tdo_of(idx_id)[pre:pre + 32]
    got = sum(b << i for i, b in enumerate(bits))
    assert got == IDCODE, f"JT-C8: IDCODE read through the DUT 0x{got:08X}, expected 0x{IDCODE:08X}"
    for k, v in reads:                                                # each read returns the value written before
        bits = j.tdo_of(k)[pre:pre + 32]
        assert sum(b << i for i, b in enumerate(bits)) == v, f"JT-C8: data register read back wrong after writing 0x{v:08X}"
    bp = j.tdo_of(idx_bp)[pre:pre + 4]
    assert bp[1:] == [1, 1, 0], f"JT-C8: BYPASS gave {bp}, expected TDI one TCK late"
    assert IR_DATA in j.tap.ir_updates and j.tap.dr_updates[-1] == 0, "JT-C8: TAP log"


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_jtag_back_to_back(dut, prog, core):
    """Directed (JT-C6): sequences of 8 and 16 TCKs, each queued right after the
    previous one (as a main core keeping FIFO A full does). The TCKs must be
    exactly the sequences queued (F-1)."""
    j = Jtag(dut, prog, core)
    j.set_delay(0)
    await j.start(0)
    for n in (8, 5, 16, 3, 8, 8, 7):
        j.seqs.append(random_pairs(n))
        j.cov.hit("length", len_bin(n))
        await j.push_seq(j.seqs[-1])
    j.cov.hit("feed", "back_to_back")
    await j.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_jtag_slow_main_core(dut, prog, core):
    """Directed (JT-C7): the main core writes the first pair word 1 to 20 clocks
    after the count word (an interrupt between two stores). The TCKs must still
    carry exactly the pairs queued (F-2)."""
    j = Jtag(dut, prog, core)
    j.set_delay(0)
    await j.start(0)
    for gap in (1, 2, 3, 4, 6, 10, 20):
        pairs = random_pairs(5)
        j.seqs.append(pairs)
        j.cov.hit("length", len_bin(5))
        await j.push_seq(pairs, gap)
        await j.wait_sent()
    await j.end()
