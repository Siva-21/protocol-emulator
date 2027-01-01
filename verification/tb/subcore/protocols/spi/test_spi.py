"""SPI controller and target tests (checks and tests: protocols/spi/spi_testplan.md).

    test_spi_controller           random:   program x sub-core x feed
    test_spi_controller_directed  directed: program x sub-core
    test_spi_target               random:   program x sub-core x stimulus
    test_spi_target_directed      directed: program x sub-core
    test_spi_target_shared_bus    directed: SCK traffic for another target (F-2)

Random tests draw data, lengths and timing from the seed; directed tests run a
fixed list. Both go through the same Ctl / Tgt bench, so every check runs in
every test. Pins, timing and frame size come from the Image metadata.
"""

import random
import re
from collections import deque

import cocotb
from cocotb.triggers import with_timeout

from env import image
from env.coverage import Coverage
from env.data import data_bin, data_corners, data_value
from env.scoreboard import Scoreboard
from env.tb import CLK_NS, CLR_ERR, FB_DEPTH, SubcoreTB, pad_index, programs
from spi import Controller, TargetModel, Trace, decode, to_bytes, wait_ns

CTL_PROGRAMS = programs({"spi_controller": "software/proto_asm/examples/spi_controller.s"})
TGT_PROGRAMS = programs({"spi_target": "software/proto_asm/examples/spi_target.s"})
CORES = ["sc0", "sc1"]

# Measured limits, in clocks (spi_testplan.md §3); the tests stay at or above them.
MISO_DELAY_MAX = 2      # controller: MISO valid this long after the SCK fall
T_PHASE_MIN = 6         # target: SCK high / low phase, any phase of the clock
T_LEAD_MIN = 8          # target: CS_n fall to first SCK rise, any phase
T_CS_HIGH_MIN = 3       # target: CS_n high between transfers, any phase
T_MISO_TCO = 5          # target: MISO changes at most this long after an SCK fall
CLK_EPS = 0.01          # clocks, for comparing edge times


def check_format(cfg):
    """S-5: mode 0, 8 bits, MSB first, on both shifters."""
    for sh in ("SA", "SB"):
        assert cfg.get(f"{sh}_CFG.N") == 8, f"S-5: {sh}_CFG.N is {cfg.get(f'{sh}_CFG.N')}, not 8"
        assert cfg.get(f"{sh}_CFG.MSB") == "msb", f"S-5: {sh} is not MSB first"


def named(pins, name):
    hits = [p for p in pins.values() if p.get("name") == name]
    return (hits[0].get("pad") or hits[0].get("pin")) if hits else None


def ctl_pins(img, core):
    """CS_n, SCK, MOSI, MISO of the controller program (§3 of the testplan)."""
    pins, cfg = img.pins(core), img.config(core)
    outs = {k: v for k, v in pins.items() if "pad" in v}
    sck = named(pins, "SCK") or next(v["pad"] for k, v in outs.items() if cfg.get(f"OUT{k[1:]}.AUX") == "CLK1")
    mosi = named(pins, "MOSI") or next(v["pad"] for v in outs.values() if v.get("init") == "SA")
    cs = named(pins, "CS_n") or next(v["pad"] for v in outs.values() if v["pad"] not in (sck, mosi))
    miso = named(pins, "MISO") or cfg["SB_CFG.PIN"]
    return cs, sck, mosi, miso


def tgt_pins(img, core):
    """CS_n, SCK, MOSI, MISO of the target program (§3 of the testplan)."""
    pins, cfg = img.pins(core), img.config(core)
    outs = [v["pad"] for v in pins.values() if "pad" in v]
    assert len(outs) == 1, f"the target drives one pad (MISO), not {outs}"
    cs = named(pins, "CS_n") or cfg[f"EVU{cfg['PRE0.EV'][1]}.PIN"]
    sck = named(pins, "SCK") or cfg[f"EVU{cfg['SA_CFG.EV'][1]}.PIN"]
    mosi = named(pins, "MOSI") or cfg["SB_CFG.PIN"]
    return cs, sck, mosi, named(pins, "MISO") or outs[0]


def stated_sck(img):
    """SCK rate in Hz stated in the header (S-1, e.g. '; SCK 5 MHz'), or None."""
    for h in image.header_comments(img):
        m = re.search(r"SCK[^\n]*?(\d+(?:\.\d+)?)\s*(MHz|kHz)", h)
        if m:
            return float(m.group(1)) * (1e6 if m.group(2) == "MHz" else 1e3)
    return None


async def clear_errors(win):
    """CTRL.CLR_ERR clears FB_OVR (SC-C10 / ST-C9)."""
    await win.ctrl(CLR_ERR)
    st = await win.status()
    assert not (st["fa_ovr"] or st["fb_ovr"]), "CTRL.CLR_ERR did not clear the error flags"


def last_before(times, t):
    """The last time in `times` before t, or None."""
    prev = [x for x in times if x < t]
    return prev[-1] if prev else None


def size_bin(n):
    return "0" if n == 0 else "1" if n == 1 else "2-4" if n <= 4 else "5+"


class Drain:
    """The main core popping FIFO B into a list, every 1-8 clocks."""

    def __init__(self, tb, win, run=True):
        self.tb, self.win, self.words, self.on, self.task = tb, win, [], True, None
        if run:
            self.start()

    def start(self):
        self.task = cocotb.start_soon(self._run())

    async def _run(self):
        while self.on:
            item = await self.win.pop_b()
            if item is None:
                await self.tb.cycles(random.randint(1, 8))
            else:
                assert not item[1], f"tagged word 0x{item[0]:04X} in FIFO B"
                self.words.append(item[0])

    async def stop(self):
        await self.tb.cycles(20)
        self.on = False
        await self.task


def compare(name, expected, got):
    sb = Scoreboard(name, fmt=lambda b: f"0x{b:02X}")
    for e in expected:
        sb.expect(e)
    for g in got:
        sb.got(g)
    sb.check()


# ----------------------------------------------------------------------- controller
class Ctl:
    """One SPI controller run: the TB is the main core (FIFO A pushes, FIFO B pops)
    and the SPI target on MISO; the pads are traced and checked at the end."""

    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg = img.config(core)
        check_format(cfg)
        self.cs, self.sck, self.mosi, self.miso = ctl_pins(img, core)
        self.period = cfg["T1_PER"] + 1
        self.hi, self.lo = cfg["T1_PER"] - cfg.get("T1_CMP", 0), cfg.get("T1_CMP", 0) + 1
        self.hold = cfg.get("T2_PER", 0) + 1
        sck_hz = 1e9 / (self.period * CLK_NS)
        stated = stated_sck(img)
        if stated:
            assert abs(sck_hz / stated - 1) <= 0.01, f"SC-C8: SCK {sck_hz / 1e6:.3f} MHz, header states {stated / 1e6:.3f} MHz"
        else:
            tb.log.warning("S-1: %s states no SCK rate in its header", img.name)
        tb.log.info("controller %s on %s: CS_n %s SCK %s MOSI %s MISO %s, SCK %.3f MHz (%d/%d clocks high/low)",
                    img.name, core, self.cs, self.sck, self.mosi, self.miso, sck_hz / 1e6, self.hi, self.lo)

        self.cov = Coverage("spi_controller")
        self.cov.point("feed", ["burst", "slow", "mixed"])
        self.cov.point("bytes_per_cs", ["1", "2-4", "5+"])
        self.cov.point("miso_delay", ["0", "inside", "max", "random"])
        self.cov.point("cs_high", ["short", "normal"])
        self.cov.point("data", ["zero", "ones", "other"])
        self.cov.point("core", CORES)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.pushed = []
        self.delay = 0                      # MISO delay after an SCK fall, in clocks

    def set_delay(self, clocks):
        """MISO delay after each SCK fall, in clocks; None: a new random delay
        (0 to the limit) for every bit."""
        self.delay = clocks
        self.cov.hit("miso_delay", "random" if clocks is None else "0" if clocks == 0
                     else "max" if clocks == MISO_DELAY_MAX else "inside")

    def miso_delay_ns(self):
        d = random.uniform(0, MISO_DELAY_MAX) if self.delay is None else self.delay
        return d * CLK_NS

    async def start(self):
        tb = self.tb
        await tb.load(self.img, start=False)
        assert tb.pads.level(self.cs) == 1 and tb.pads.level(self.sck) == 0, "SC-C1: CS_n not 1 / SCK not 0 after load"
        sva = tb.dut.u_spi_sva
        sva.role.value = 0
        sva.cs_sel.value, sva.sck_sel.value, sva.dout_sel.value = (pad_index(p) for p in (self.cs, self.sck, self.mosi))
        sva.hi.value, sva.lo.value = self.hi, self.lo
        sva.en.value = 1
        pr = {n: tb.pads.probe(p) for n, p in (("cs", self.cs), ("sck", self.sck), ("mosi", self.mosi), ("miso", self.miso))}
        self.trace = Trace(pr)
        self.trace.start()
        self.target = TargetModel(tb.pads, self.miso, pr["cs"], pr["sck"], lambda: data_value(8),
                                  self.miso_delay_ns)
        cocotb.start_soon(self.target.run())
        await tb.start([self.core])
        self.win = tb.window(self.core)
        self.drain = Drain(tb, self.win)

    async def send(self, byte, gap=0):
        if gap:
            await self.tb.cycles(gap)
        self.cov.hit("data", data_bin(byte, 8))
        self.pushed.append(byte)
        await self.win.push_a(byte)

    async def idle(self):
        """Until every pushed byte has been sent and CS_n is back high."""
        async def poll():
            while sum(len(x.rises) for x in decode(self.trace)) < 8 * len(self.pushed) or \
                    self.tb.pads.level(self.cs) == 0:
                await self.tb.cycles(20)
        await with_timeout(poll(), (len(self.pushed) + 4) * 4 * 8 * self.period * CLK_NS, "ns")

    def mosi_timing(self, xs):
        """SC-C3: MOSI is stable at least lo - 1 clocks before and hi clocks after
        every SCK rise (it moves 1 clock after an SCK fall, or when the next byte
        is loaded). Returns the smallest (setup, hold) seen."""
        setup = hold = float("inf")
        for x in xs:
            for r in x.rises:
                c = last_before(self.trace.changes("mosi"), r)
                n = [t for t in self.trace.changes("mosi", r, x.end)]
                if c is not None:
                    setup = min(setup, (r - max(c, x.start)) / CLK_NS)
                if n:
                    hold = min(hold, (n[0] - r) / CLK_NS)
        assert setup >= self.lo - 1 - CLK_EPS, f"SC-C3: MOSI setup {setup:.1f} clocks"
        assert hold >= self.hi - CLK_EPS, f"SC-C3: MOSI hold {hold:.1f} clocks"
        return setup, hold

    async def end(self):
        tb = self.tb
        await self.idle()
        await tb.cycles(4 * self.period)
        await self.drain.stop()
        xs = decode(self.trace)
        mosi = []
        for i, x in enumerate(xs):
            data, rest = to_bytes(x.mosi)
            assert data and not rest, f"SC-C4: transfer {i} has {len(x.mosi)} bits, not a whole number of bytes"
            mosi += data
            self.cov.hit("bytes_per_cs", size_bin(len(data)))
        setup, hold = self.mosi_timing(xs)                                    # SC-C3
        compare("spi_controller MOSI", self.pushed, mosi)                     # SC-C4
        compare("spi_controller FIFO B", self.target.sent, self.drain.words)  # SC-C5
        lead = {round((x.rises[0] - x.start) / CLK_NS, 2) for x in xs}        # SC-C6
        lag = {round((x.end - x.falls[-1]) / CLK_NS, 2) for x in xs}
        assert len(lead) == 1 and min(lead) >= self.lo, f"SC-C6: CS_n fall to first SCK rise {sorted(lead)} clocks"
        assert len(lag) == 1 and min(lag) >= self.hold, f"SC-C6: last SCK fall to CS_n rise {sorted(lag)} clocks, hold {self.hold}"
        gaps = [(b.start - a.end) / CLK_NS for a, b in zip(xs, xs[1:])]
        assert all(g >= 1 for g in gaps), f"SC-C6: CS_n high for {min(gaps)} clocks"
        for g in gaps:
            self.cov.hit("cs_high", "short" if g < self.period else "normal")
        periods = [(b - a) / CLK_NS for x in xs for i, (a, b) in enumerate(zip(x.rises, x.rises[1:])) if (i + 1) % 8]
        assert periods and all(abs(p - self.period) < 0.01 for p in periods), f"SC-C8: SCK period {set(periods)} clocks"
        tb.log.info("%d transfers, %d bytes; lead %s, lag %s clocks; CS_n high min %s clocks; SCK %.3f MHz measured; "
                    "MOSI setup %.1f / hold %.1f clocks around the SCK rise",
                    len(xs), len(mosi), min(lead), min(lag), round(min(gaps), 1) if gaps else "-",
                    1e3 / (self.period * CLK_NS), setup, hold)
        await tb.finish([self.core])
        return xs


@cocotb.test()
@cocotb.parametrize(prog=CTL_PROGRAMS, core=CORES, feed=["burst", "slow", "mixed"])
async def test_spi_controller(dut, prog, core, feed):
    """Random: bytes pushed at the feed rate; MOSI, FIFO B and the pad timing are
    checked (SC-C1 to SC-C9)."""
    c = Ctl(dut, prog, core)
    c.cov.hit("feed", feed)
    c.set_delay(random.choice([0, MISO_DELAY_MAX, random.randint(0, MISO_DELAY_MAX), None, None]))
    n = random.randint(10, 40)
    c.tb.log.info("%d bytes, feed %s, MISO delay %s clocks", n, feed, "random per bit" if c.delay is None else c.delay)
    await c.start()
    byte_clocks = 8 * c.period
    for _ in range(n):
        gap = 0
        if feed == "slow":
            gap = random.randint(2 * byte_clocks, 3 * byte_clocks)
        elif feed == "mixed" and random.random() < 0.4:
            gap = random.randint(1, 2 * byte_clocks)
        await c.send(data_value(8), gap)
    await c.end()


@cocotb.test()
@cocotb.parametrize(prog=CTL_PROGRAMS, core=CORES)
async def test_spi_controller_directed(dut, prog, core):
    """Directed: one byte from idle; 3 bytes in one CS_n window; the corners and
    a walking one in one CS_n window (SC-C7); MISO at delay 0, 1 and at the limit;
    a byte pushed right after the last byte of a transfer (short CS_n high, F-1)."""
    c = Ctl(dut, prog, core)
    c.cov.hit("feed", "burst")
    await c.start()
    c.set_delay(0)
    await c.send(0xA5, gap=20)
    await c.idle()
    c.set_delay(1)
    for d in (0x01, 0x80, 0x7E):                                 # 3 bytes in one window
        await c.send(d)
    await c.idle()
    c.set_delay(None)                                            # random delay per bit
    for d in (0x33, 0xCC, 0x5A, 0xA5):
        await c.send(d)
    await c.idle()
    first = len(decode(c.trace))
    c.set_delay(MISO_DELAY_MAX)
    for d in data_corners(8):
        await c.send(d)
    await c.idle()
    xs = decode(c.trace)
    assert len(xs) == first + 1, f"SC-C7: {len(data_corners(8))} bytes with FIFO A never empty went out in {len(xs) - first} transfers"
    for wait in range(8 * c.period + 4, 8 * c.period + 14, 2):     # push while the program is in HOLD
        await c.send(0x3C, gap=8 * c.period)
        await c.send(0xC3, gap=wait)
        await c.idle()
    await c.end()


# --------------------------------------------------------------------------- target
class Tgt:
    """One SPI target run: the TB is the SPI controller on the pads and the main
    core (reply words into FIFO A, FIFO B pops)."""

    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg = img.config(core)
        check_format(cfg)
        self.cs, self.sck, self.mosi, self.miso = tgt_pins(img, core)
        assert self.miso.startswith("uio"), f"ST-1: MISO on {self.miso}, not a uio pad"
        tb.log.info("target %s on %s: CS_n %s SCK %s MOSI %s MISO %s", img.name, core,
                    self.cs, self.sck, self.mosi, self.miso)
        self.cov = Coverage("spi_target")
        self.cov.point("bytes_per_cs", ["0", "1", "2-4", "5+"])
        self.cov.point("cut", ["none", "mid_byte"])
        self.cov.point("replies", ["all", "some", "none"])
        self.cov.point("sck_phase", ["min", "inside"])
        self.cov.point("lead", ["min", "inside"])
        self.cov.point("cs_rise", ["sck_low", "sck_high"])
        self.cov.point("bus", ["own", "shared"])
        self.cov.point("data", ["zero", "ones", "other"])
        self.cov.point("core", CORES)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.tco = 0.0                      # longest MISO delay after an SCK fall, clocks
        self.fifo = deque()                 # reply words in FIFO A, as the model sees it
        self.mosi_full = []                 # complete MOSI bytes sent, in order
        self.miso_exp, self.miso_got = [], []
        self.n = 0                          # transfers done

    async def start(self, drain=True):
        tb = self.tb
        await tb.load(self.img)
        k = pad_index(self.miso) - 16
        assert not (int(tb.dut.uio_oe.value) >> k) & 1, "ST-C1: MISO driven after load"
        sva = tb.dut.u_spi_sva
        sva.role.value = 1
        sva.cs_sel.value, sva.sck_sel.value, sva.dout_sel.value = (pad_index(p) for p in (self.cs, self.sck, self.miso))
        sva.oe_bit.value = k
        sva.en.value = 1
        pr = {n: tb.pads.probe(p) for n, p in (("cs", self.cs), ("sck", self.sck), ("mosi", self.mosi), ("miso", self.miso))}
        self.trace = Trace(pr)
        self.trace.start()
        self.ctl = Controller(tb.pads, self.cs, self.sck, self.mosi)
        self.win = tb.window(self.core)
        self.drain = Drain(tb, self.win, run=drain)
        await tb.cycles(10)

    async def overflow_b(self, nbytes=4):
        """ST-C9, nobody popping: one transfer of nbytes > FIFO B depth. FIFO B
        keeps the first FB_DEPTH bytes, the rest are dropped, FB_OVR is set; then
        the main core pops, clears the flag and reception goes on."""
        data = [0x10 + i for i in range(nbytes)]
        await self.transfer(data)
        self.mosi_full = self.mosi_full[:len(self.mosi_full) - nbytes + FB_DEPTH]
        st, lv = await self.win.status(), await self.win.levels()
        assert st["fb_ovr"], "ST-C9: FB_OVR not set after 4 bytes into a 2-word FIFO B"
        assert lv["fb"] == FB_DEPTH, f"ST-C9: FIFO B holds {lv['fb']} words"
        self.drain.start()
        await self.tb.cycles(100)
        await clear_errors(self.win)

    async def shared(self, nbits):
        """ST-C8: SCK and MOSI move while CS_n is high (the controller talks to
        another target): no FIFO B word, no FIFO A word taken, MISO stays released."""
        self.cov.hit("bus", "shared")
        before = len(self.drain.words)
        await self.ctl.transfer([random.randint(0, 255) for _ in range((nbits + 7) // 8)], nbits,
                                random.uniform(T_PHASE_MIN, 20) * CLK_NS, T_LEAD_MIN * CLK_NS, 0,
                                CLK_NS, T_CS_HIGH_MIN * CLK_NS, select=False)
        await self.tb.cycles(20)
        lv = await self.win.levels()
        assert len(self.drain.words) == before and lv["fb"] == 0, \
            f"ST-C8: {len(self.drain.words) - before + lv['fb']} FIFO B word(s) from SCK while CS_n high"
        assert lv["fa"] == len(self.fifo), f"ST-C8: FIFO A {lv['fa']} words, {len(self.fifo)} expected (a word was taken)"

    async def reply(self, words):
        """Push reply words while CS_n is high (FIFO A has room for 4), after the
        reload at the end of the last byte has taken its word."""
        if words:
            await self.tb.cycles(10)
        for w in words:
            assert len(self.fifo) < 4, "the test pushed more replies than FIFO A holds"
            self.cov.hit("data", data_bin(w, 8))
            self.fifo.append(w)
            await self.win.push_a(w)

    async def transfer(self, data, nbits=None, topup=(), half=None, lead=None, lag=None,
                       cs_high=None, mosi_delay=None, end_high=False):
        """One CS_n window. Timing in clocks (random at or above the limits if None);
        topup: more reply words, pushed during the transfer while FIFO A holds 2 or more;
        end_high: CS_n rises while SCK is high (only for a cut byte)."""
        assert not end_high or (nbits or 0) % 8, "end_high only for a transfer cut mid-byte"
        rnd = random.uniform
        half = half if half is not None else rnd(T_PHASE_MIN, 20)
        lead = lead if lead is not None else rnd(T_LEAD_MIN, 20)
        lag = lag if lag is not None else rnd(0, 10)
        cs_high = cs_high if cs_high is not None else rnd(T_CS_HIGH_MIN, 40)
        mosi_delay = mosi_delay if mosi_delay is not None else rnd(0, half - 2)
        nbits = 8 * len(data) if nbits is None else nbits
        full = nbits // 8
        self.cov.hit("bytes_per_cs", size_bin(full))
        self.cov.hit("cut", "mid_byte" if nbits % 8 else "none")
        self.cov.hit("sck_phase", "min" if half <= T_PHASE_MIN else "inside")
        self.cov.hit("lead", "min" if lead <= T_LEAD_MIN else "inside")
        self.cov.hit("cs_rise", "sck_high" if end_high else "sck_low")
        self.cov.hit("bus", "own")
        for d in data:
            self.cov.hit("data", data_bin(d, 8))
        pending = list(topup)

        async def feed():
            while pending:
                if 2 <= (await self.win.levels())["fa"] < 4:
                    w = pending.pop(0)
                    self.fifo.append(w)
                    await self.win.push_a(w)
                await self.tb.cycles(4)
        feeder = cocotb.start_soon(feed()) if pending else None
        await wait_ns(random.uniform(0, CLK_NS))                       # any phase of the clock
        await self.ctl.transfer(data, nbits, half * CLK_NS, lead * CLK_NS, lag * CLK_NS,
                                mosi_delay * CLK_NS, cs_high * CLK_NS, end_high=end_high)
        if feeder:
            assert not pending, "top-up words not pushed: FIFO A ran below 2 during the transfer"
            await feeder
        # model of FIFO A (testplan §3): n complete bytes take n + 1 words
        real = min(len(self.fifo), full)            # bytes answered from FIFO A
        taken = [self.fifo.popleft() if self.fifo else 0xFF for _ in range(full + 1)]
        if full:
            self.cov.hit("replies", "all" if real == full else "none" if real == 0 else "some")
        x = decode(self.trace)[self.n]
        self.n += 1
        got, rest = to_bytes(x.miso)
        assert len(x.miso) == nbits, f"{len(x.miso)} SCK rises seen, {nbits} sent"
        for t in self.trace.changes("miso", x.falls[0] if x.falls else x.end, x.end):   # ST-C3
            d = (t - last_before(x.falls, t)) / CLK_NS
            assert d <= T_MISO_TCO + CLK_EPS, f"ST-C3: MISO changed {d:.1f} clocks after the SCK fall"
            self.tco = max(self.tco, d)
        self.miso_exp += taken[:full]
        self.miso_got += got
        want_rest = [(taken[full] >> (7 - i)) & 1 for i in range(len(rest))]
        assert rest == want_rest, f"ST-C4: bits {rest} of a cut byte, expected {want_rest} (word 0x{taken[full]:02X})"
        self.mosi_full += data[:full]

    async def end(self):
        tb = self.tb
        await tb.cycles(50)
        await self.drain.stop()
        compare("spi_target FIFO B", self.mosi_full, self.drain.words)       # ST-C2, ST-C5
        compare("spi_target MISO", self.miso_exp, self.miso_got)             # ST-C4
        tb.log.info("%d transfers, %d bytes in, %d out; MISO at most %.1f clocks after an SCK fall",
                    self.n, len(self.mosi_full), len(self.miso_got), self.tco)
        await tb.finish([self.core])


@cocotb.test()
@cocotb.parametrize(prog=TGT_PROGRAMS, core=CORES, stimulus=["clean", "aborts"])
async def test_spi_target(dut, prog, core, stimulus):
    """Random: transfers of 1-8 bytes with random timing at or above the limits,
    0-6 reply words each; `aborts` mixes in transfers cut mid-byte and CS_n
    pulses and CS_n rising while SCK is high (ST-C1 to ST-C7)."""
    t = Tgt(dut, prog, core)
    n = random.randint(10, 25)
    t.tb.log.info("%d transfers, stimulus %s", n, stimulus)
    await t.start()
    for _ in range(n):
        nbytes = random.randint(1, 8)
        data = [data_value(8) for _ in range(nbytes)]
        nbits, end_high = None, False
        if stimulus == "aborts" and random.random() < 0.4:
            nbits = random.choice([0, random.randint(1, 8 * nbytes - 1)])
            end_high = nbits % 8 != 0 and random.random() < 0.5
        await t.reply([data_value(8) for _ in range(random.randint(0, 4 - len(t.fifo)))])
        topup = [data_value(8) for _ in range(random.randint(0, 2))] \
            if nbits is None and len(t.fifo) >= 3 and nbytes >= 4 else []
        await t.transfer(data, nbits, topup, end_high=end_high)
    await t.end()


@cocotb.test()
@cocotb.parametrize(prog=TGT_PROGRAMS, core=CORES)
async def test_spi_target_directed(dut, prog, core):
    """Directed: FIFO B overflow while nobody pops; the corners at the timing
    limits; FIFO A empty; aborts after 1 and 7 bits, a CS_n pulse, CS_n rising
    while SCK is high; one byte with 3 words in FIFO A (n + 1 rule); 12 bytes
    with FIFO A topped up (ST-C1 to ST-C7, ST-C9)."""
    t = Tgt(dut, prog, core)
    lim = dict(half=T_PHASE_MIN, lead=T_LEAD_MIN, lag=0, cs_high=T_CS_HIGH_MIN, mosi_delay=1)
    await t.start(drain=False)
    await t.overflow_b()
    corners = data_corners(8)
    for i in range(0, len(corners), 4):                     # at the limits, replies inverted
        await t.reply([~d & 0xFF for d in corners[i:i + 3]])
        await t.transfer(corners[i:i + 4], **lim)
    await t.transfer([0x5A, 0xA5])                          # FIFO A empty: 0xFF
    await t.reply([0x81, 0x7E])
    await t.transfer([0xF0], nbits=1)                       # cut after 1 bit
    await t.transfer([0x0F], nbits=7)                       # cut after 7 bits
    await t.transfer([0x00], nbits=0)                       # CS_n pulse, no SCK
    await t.transfer([0x99])
    await t.transfer([0xE1], nbits=5, end_high=True)        # CS_n rises with SCK high
    await t.transfer([0x1E])
    await t.reply([0x11, 0x22, 0x33])                       # n + 1: 0x22 is lost
    await t.transfer([0x44])
    await t.transfer([0x55, 0x66])
    await t.reply([0xC0 + i for i in range(4)])             # 12 bytes, topped up
    await t.transfer([random.randint(0, 255) for _ in range(12)], topup=[0xD0 + i for i in range(6)])
    await t.end()


@cocotb.test()
@cocotb.parametrize(prog=TGT_PROGRAMS, core=CORES)
async def test_spi_target_shared_bus(dut, prog, core):
    """Directed (ST-C8): the controller talks to another target (SCK and MOSI move,
    this target's CS_n stays high) before, between and after this target's own
    transfers. Nothing may reach FIFO B or leave FIFO A, MISO stays released, and
    the own transfers are received and answered normally (F-2)."""
    t = Tgt(dut, prog, core)
    await t.start()
    await t.shared(8)                                       # one byte to another target
    await t.reply([0x3C])
    await t.transfer([0xA5])
    await t.shared(13)                                      # a byte and 5 bits
    await t.reply([0xC3, 0x5A])
    await t.transfer([0x96, 0x69])
    await t.end()
