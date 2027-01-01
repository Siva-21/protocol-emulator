"""UART TX and RX tests (checks and tests: protocols/uart/uart_testplan.md).

    test_uart_tx           random:   program x sub-core x feed
    test_uart_tx_directed  directed: program x sub-core x frame format
    test_uart_tx_split     UART TX on sc1 next to a 24-state program on sc0 (chip file)
    test_uart_rx           random:   program x sub-core x stimulus
    test_uart_rx_directed  directed: program x sub-core
    test_uart_rx_margin    characterization: baud error until reception breaks

Random tests draw data, lengths, timing and errors from the seed (RANDOM_SEED,
or SEED= in make); directed tests send a fixed list. Both go through the same
Tx / Rx bench, so every check runs in every test. Timing, frame length, pins
and state numbers come from the Image metadata.
"""

import random

import cocotb
from cocotb.triggers import with_timeout

from env import image
from env.coverage import Coverage
from env.data import data_bin, data_corners, data_value
from env.scoreboard import Scoreboard
from env.tb import CLK_NS, CLR_ERR, FA_DEPTH, FA_PUSH, FB_DEPTH, SubcoreTB, pad_index, programs
from uart import BaudMeter, Driver, Format, Monitor, bit_clocks, formats_for, stated_baud

TX_PROGRAMS = programs({"uart_tx": "software/proto_asm/examples/uart_tx.s"})
RX_PROGRAMS = programs({"uart_rx": "software/proto_asm/examples/uart_rx.s"})
CORES = ["sc0", "sc1"]
# A chip file: sc0 runs a 24-state program (rows 0-7 of sc1 borrowed, .split 24),
# sc1 runs UART TX in states 8-15 (.base 8).
SPLIT_CHIP = "software/proto_asm/examples/i2c_multi_with_uart.s"

BAUD_TOL = 0.01         # configured bit period within 1 % of the stated baud (UT-C7, UR-C8)


def tx_pad(img, core):
    """The TX output: `name=TX` if the program names it, else its one output."""
    outs = [p for p in img.pins(core).values() if "pad" in p]
    named = [p for p in outs if p.get("name") == "TX"]
    assert len(named) == 1 or len(outs) == 1, f"cannot tell the TX pad from pins {img.pins(core)}"
    return (named or outs)[0]["pad"]


def check_stated_baud(tb, img, bit):
    """UT-C7 / UR-C8: the configured bit period gives the baud the header states."""
    baud = stated_baud(img)
    assert baud, f"U-1: {img.name} states no baud in its header (e.g. '; UART TX, 8N1, 115200 baud')"
    nominal = 1e9 / baud
    err = bit * CLK_NS / nominal - 1
    tb.log.info("baud: stated %d, configured %.1f (%.2f clocks/bit, %+.3f %%)",
                baud, 1e9 / (bit * CLK_NS), bit, 100 * err)
    assert abs(err) <= BAUD_TOL, \
        f"configured bit period {bit:.2f} clocks is {100 * err:+.2f} % off the stated {baud} baud"
    return baud


async def clear_errors(win):
    """CTRL.CLR_ERR clears FA_OVR / FB_OVR (UT-C8, UR-C11)."""
    await win.ctrl(CLR_ERR)
    st = await win.status()
    assert not (st["fa_ovr"] or st["fb_ovr"]), "CTRL.CLR_ERR did not clear the error flags"


async def wait_empty(tb, sb, limit_clocks, step_clocks):
    async def poll():
        while sb.exp:
            await tb.cycles(step_clocks)
    await with_timeout(poll(), limit_clocks * CLK_NS, "ns")


# ----------------------------------------------------------------------------- TX
class Tx:
    """One UART TX run: the testbench is the main core (pushes frames into FIFO A);
    monitor, scoreboard, bit-timing SVA and baud meter check the TX pad."""

    def __init__(self, dut, prog, core, fmt=None, chip=False):
        self.tb = tb = SubcoreTB(dut)
        self.core, self.chip = core, chip
        self.img = img = image.assemble(prog, core=None if chip else core)
        cfg = img.config(core)
        assert cfg.get("SA_CFG.MSB", "lsb") == "lsb", "UART sends LSB first"
        self.nbits, self.pad = cfg["SA_CFG.N"], tx_pad(img, core)
        self.bit = bit_clocks(cfg)
        self.frame = self.nbits * self.bit
        self.fmt = fmt or random.choice(formats_for(self.nbits))
        self.baud = check_stated_baud(tb, img, self.bit)

        self.cov = Coverage("uart_tx")
        self.cov.point("format", [f.name for f in formats_for(self.nbits)])
        self.cov.point("feed", ["burst", "slow", "mixed"])
        self.cov.point("core", CORES)
        self.cov.point("data", ["zero", "ones", "other"])
        self.cov.hit("format", self.fmt.name)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)

        self.sb = Scoreboard("uart_tx", fmt=lambda w: f"0x{w:04X}")
        self.starts = []                        # start time of every decoded frame
        self.b2b = []                           # frame numbers that must follow the previous one with no gap
        self.sent = 0

    def _on_frame(self, word, t0):
        data, problems = self.fmt.parse(word)
        for p in problems:
            self.sb._error(f"frame 0x{word:04X}: {p}")
        self.sb.got(word)
        self.starts.append(t0)

    async def start(self, before_run=None):
        """Load, arm the checkers, run before_run (the core still halted), start."""
        tb, img = self.tb, self.img
        tb.log.info("TX %s on %s, pad %s, %s, %.2f clocks/bit", img.name, self.core, self.pad,
                    self.fmt.name, self.bit)
        await tb.load(img, start=False)
        assert tb.pads.level(self.pad) == 1, "UT-C1: TX not idle (1) after load"
        sva = tb.dut.u_uart_tx_sva
        if self.bit == int(self.bit):
            sva.sel.value, sva.per.value, sva.nbits.value = pad_index(self.pad), int(self.bit), self.nbits
            sva.en.value = 1
        else:
            tb.log.warning("T1_FRAC != 0: bit timing SVA off, monitor and baud meter only")
        probe = tb.pads.probe(self.pad)
        self.meter = BaudMeter(probe)
        cocotb.start_soon(self.meter.run())
        cocotb.start_soon(Monitor(probe, self.nbits, self.bit * CLK_NS, self._on_frame).run())
        self.win = tb.window(self.core)
        if before_run:
            await before_run()
        await tb.start(img.cores() if self.chip else [self.core])

    async def overflow_a(self, datas):
        """UT-C8, while the core is halted: push more frames than FIFO A holds,
        without waiting for space. FIFO A keeps the first FA_DEPTH, the rest are
        dropped and STATUS.FA_OVR is set; the kept ones go out back to back."""
        for d in datas:
            await self.tb.bus.write(self.win.base + FA_PUSH, self.fmt.build(d))
        st, lv = await self.win.status(), await self.win.levels()
        assert st["fa_ovr"], "UT-C8: FA_OVR not set after pushing into a full FIFO A"
        assert lv["fa"] == FA_DEPTH, f"UT-C8: FIFO A holds {lv['fa']} words, not {FA_DEPTH}"
        for i, d in enumerate(datas[:FA_DEPTH]):
            if i:
                self.b2b.append(self.sent)
            self.sent += 1
            self.cov.hit("data", data_bin(d, self.fmt.data))
            self.sb.expect(self.fmt.build(d))

    async def send(self, data, gap=0, back_to_back=False):
        """Wait `gap` clocks, then push one frame. back_to_back: it must start
        right after the previous frame's stop bit (UT-C5)."""
        if gap:
            await self.tb.cycles(gap)
        self.cov.hit("data", data_bin(data, self.fmt.data))
        if back_to_back and self.sent:
            self.b2b.append(self.sent)
        self.sent += 1
        word = self.fmt.build(data)
        self.sb.expect(word)
        await self.win.push_a(word)

    async def end(self):
        tb, bit_ns = self.tb, self.bit * CLK_NS
        await wait_empty(tb, self.sb, int((self.sent + 4) * self.frame * 4), int(self.bit))
        await tb.cycles(int(2 * self.frame))                  # nothing extra may follow
        if self.bit == int(self.bit):                         # UT-C5
            bad = [(i, self.starts[i] - self.starts[i - 1] - self.frame * CLK_NS)
                   for i in self.b2b if i < len(self.starts)]
            bad = [(i, g) for i, g in bad if abs(g) >= CLK_NS]
            assert not bad, f"UT-C5: {len(bad)} gaps between back-to-back frames, first: frame {bad[0][0]}, {bad[0][1]} ns"
        period, worst = self.meter.measure(self.starts, self.nbits, bit_ns)   # UT-C7
        if period:
            tb.log.info("baud: measured %.1f on %s (bit %.2f ns, worst edge %.1f ns off)",
                        1e9 / period, self.pad, period, worst)
            assert abs(period / bit_ns - 1) <= CLK_NS / (self.nbits * bit_ns), \
                f"UT-C7: measured bit {period:.2f} ns, configured {bit_ns:.2f} ns"
            assert worst <= CLK_NS, f"UT-C7: an edge is {worst:.1f} ns off its bit boundary"
        self.sb.check()
        await tb.finish(self.img.cores() if self.chip else [self.core], allow=("fa_empty",))


@cocotb.test()
@cocotb.parametrize(prog=TX_PROGRAMS, core=CORES, feed=["burst", "slow", "mixed"])
async def test_uart_tx(dut, prog, core, feed):
    """Random: the main core pushes frames into FIFO A; the TX pad must carry them,
    in order, with exact bit timing (UT-C1 to UT-C7)."""
    tx = Tx(dut, prog, core)
    tx.cov.hit("feed", feed)
    nframes = random.randint(20, 60) if feed == "burst" else random.randint(8, 25)
    tx.tb.log.info("%d frames, feed %s", nframes, feed)
    await tx.start()
    await tx.tb.cycles(random.randint(1, int(3 * tx.bit)))      # idle before the first frame
    for _ in range(nframes):
        gap = 0
        if feed == "slow":
            gap = random.randint(int(1.2 * tx.frame), int(3 * tx.frame))
        elif feed == "mixed" and random.random() < 0.5:
            gap = random.randint(1, int(2 * tx.frame))
        await tx.send(data_value(tx.fmt.data), gap, back_to_back=feed == "burst")
    await tx.end()


@cocotb.test()
@cocotb.parametrize(prog=TX_PROGRAMS, core=CORES, fmt=[cocotb.Param(f, name=f.name) for f in formats_for(10)])
async def test_uart_tx_directed(dut, prog, core, fmt):
    """Directed, per frame format: 6 frames pushed into FIFO A while the core is
    halted (4 kept, FA_OVR, then cleared); one frame from idle; the data corners
    and a walking one back to back; one frame after FIFO A ran empty (UT-C1 to UT-C8).
    Formats are those of a 10-bit frame (the example's SA_CFG.N); a program with
    another frame length is skipped."""
    tx = Tx(dut, prog, core, fmt=fmt)
    if fmt.bits != tx.nbits:
        tx.tb.log.info("SKIP: %s is not a %d-bit frame", fmt.name, tx.nbits)
        return
    ones = (1 << fmt.data) - 1
    await tx.start(before_run=lambda: tx.overflow_a([v & ones for v in (0x11, 0x22, 0x33, 0x44, 0x55, 0x66)]))
    await wait_empty(tx.tb, tx.sb, int(8 * tx.frame), int(tx.bit))
    await clear_errors(tx.win)                                  # UT-C8
    await tx.tb.cycles(int(2 * tx.bit))
    await tx.send(0)                                            # alone, from idle
    await tx.tb.cycles(int(2 * tx.frame))
    for i, d in enumerate(data_corners(fmt.data)):              # FIFO A kept full
        await tx.send(d, back_to_back=i > 0)
    await tx.send((1 << fmt.data) - 1, gap=int(3 * tx.frame))   # after FIFO A ran empty
    await tx.end()


@cocotb.test()
async def test_uart_tx_split(dut):
    """UART TX on sc1 in states 8-15 (.base 8) while sc0 runs a 24-state program
    in its own rows and rows 0-7 of sc1 (.split 24). Both cores loaded from one
    chip file and started; the UART checks must still hold on sc1."""
    tx = Tx(dut, SPLIT_CHIP, "sc1", chip=True)
    assert tx.img.header["split01"] == 24, "the chip file no longer uses .split 24"
    assert min(tx.img.symbols("sc1").values()) == 8, "sc1 does not start at state 8"
    await tx.start()
    for _ in range(random.randint(10, 20)):
        await tx.send(data_value(tx.fmt.data), back_to_back=True)
    await tx.end()


# ----------------------------------------------------------------------------- RX
class Rx:
    """One UART RX run: a remote transmitter (Driver) drives the RX pad; the
    testbench as main core pops FIFO B; the scoreboard compares (word, tagged)."""

    KINDS = ["frame", "ferr", "glitch", "long", "break", "noisy"]

    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg = img.config(core)
        assert cfg.get("SB_CFG.MSB", "lsb") == "lsb", "UART receives LSB first"
        self.width, self.pad = cfg["SB_CFG.N"], cfg["SB_CFG.PIN"]
        self.ferr = img.symbols(core)["FERR"]
        self.fmt = Format(self.width, "N", 1)                   # UR-6: 8N1 (data width from SB_CFG.N)
        self.bit = bit_clocks(cfg)
        self.bit_ns = self.bit * CLK_NS
        check_stated_baud(tb, img, self.bit)

        self.cov = Coverage("uart_rx")
        self.cov.point("kind", self.KINDS)
        self.cov.point("baud_err", ["-2.5%", "inside", "+2.5%"])
        self.cov.point("jitter", ["none", "some"])
        self.cov.point("gap", ["back_to_back", "short", "long"])
        self.cov.point("data", ["zero", "ones", "other"])
        self.cov.point("core", CORES)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.sb = Scoreboard("uart_rx", fmt=lambda it: f"{'MARK ' if it[1] else ''}0x{it[0]:04X}")

    async def start(self, drain=True):
        """Load and start; drain=False: nobody pops FIFO B until start_drain()."""
        tb = self.tb
        tb.log.info("RX %s on %s, pad %s, %s, %.2f clocks/bit", self.img.name, self.core, self.pad,
                    self.fmt.name, self.bit)
        await tb.load(self.img)
        self.win = tb.window(self.core)
        self.drv = Driver(tb.pads, self.pad, self.bit_ns)
        if drain:
            self.start_drain()
        await self.drv.idle(2 * self.bit_ns)

    def start_drain(self):
        self.draining = True

        async def drain():                                      # the main core, popping FIFO B
            while self.draining:
                item = await self.win.pop_b()
                if item is None:
                    await self.tb.cycles(random.randint(1, int(2 * self.bit)))
                else:
                    self.sb.got(item)
        self.drainer = cocotb.start_soon(drain())

    async def send(self, kind, data=0, baud_err=0.0, jitter=0.0, gap="back_to_back", low=None):
        """One item on the line, then an idle gap. low: pulse length in bits for
        glitch / long / break (random in its range if None)."""
        bit_ns, drv, sb, fmt = self.bit_ns, self.drv, self.sb, self.fmt
        self.cov.hit("kind", kind)
        self.cov.hit("baud_err", "-2.5%" if baud_err == -0.025 else "+2.5%" if baud_err == 0.025 else "inside")
        self.cov.hit("jitter", "some" if jitter else "none")
        if kind == "frame":
            self.cov.hit("data", data_bin(data, self.width))
            sb.expect((data, False))
            await drv.frame(fmt.build(data), fmt.bits, baud_err, jitter)
            rest = 0
        elif kind == "ferr":                                    # UR-C2: stop bit 0
            sb.expect((data, False))
            sb.expect((self.ferr, True))
            await drv.frame(fmt.build(data, stop_ok=False), fmt.bits, baud_err, jitter)
            rest = bit_ns                                       # back to 1 before the next start edge
        elif kind == "glitch":                                  # UR-C4: no word
            t = (low if low is not None else random.uniform(CLK_NS / bit_ns, 0.4)) * bit_ns
            await drv.pulse(t)
            rest = 0.65 * bit_ns - t
        elif kind == "long":                                    # UR-C4: a start bit, then all ones
            t = (low if low is not None else random.uniform(0.65, 0.9)) * bit_ns
            sb.expect(((1 << self.width) - 1, False))
            await drv.pulse(t)
            rest = (fmt.bits + 0.5) * bit_ns - t
        elif kind == "noisy":                                   # UR-C10: a glitch away from the sample point
            self.cov.hit("data", data_bin(data, self.width))
            sb.expect((data, False))
            k = random.randint(1, fmt.bits - 1)                 # a data bit or the stop bit
            at = random.uniform(0.05, 0.3) if k == fmt.bits - 1 or random.random() < 0.5 else random.uniform(0.6, 0.85)
            g = low or (k, at, random.uniform(CLK_NS / bit_ns, 0.1))
            await drv.frame(fmt.build(data), fmt.bits, glitch=g)
            rest = 0
        else:                                                   # UR-C6: break
            sb.expect((0, False))
            sb.expect((self.ferr, True))
            await drv.pulse((low if low is not None else random.uniform(fmt.bits + 1, 3 * fmt.bits)) * bit_ns)
            rest = bit_ns
        self.cov.hit("gap", gap)
        await drv.idle(max(rest, {"back_to_back": 0, "short": random.uniform(0.1, 1) * bit_ns,
                                  "long": random.uniform(1, 5) * bit_ns}[gap]))

    async def end(self):
        tb = self.tb
        await self.drv.idle(2 * self.fmt.bits * self.bit_ns)
        await wait_empty(tb, self.sb, int(4 * self.fmt.bits * self.bit), int(self.bit))
        self.draining = False
        await self.drainer
        assert (await self.win.levels())["fb"] == 0, "FIFO B holds words nobody expected"
        self.sb.check()
        await tb.finish([self.core])


@cocotb.test()
@cocotb.parametrize(prog=RX_PROGRAMS, core=CORES, stimulus=["clean", "errors"])
async def test_uart_rx(dut, prog, core, stimulus):
    """Random: frames with baud error, jitter and gaps and, for `errors`, framing
    errors, glitches, long pulses, breaks and glitches inside frames; FIFO B must
    hold exactly the expected words (UR-C1 to UR-C10)."""
    rx = Rx(dut, prog, core)
    baud_err = random.choice([-0.025, 0.025, random.uniform(-0.025, 0.025)])
    jitter = random.choice([0.0, random.uniform(0.0, 0.08)])
    nitems = random.randint(15, 40)
    kinds = ["frame"] if stimulus == "clean" else ["frame", "frame", "ferr", "glitch", "long", "break", "noisy"]
    rx.tb.log.info("baud error %+.2f %%, jitter %.3f bit, %d items", 100 * baud_err, jitter, nitems)
    await rx.start()
    for _ in range(nitems):
        await rx.send(random.choice(kinds), data_value(rx.width), baud_err, jitter,
                      random.choice(["back_to_back", "short", "long"]))
    await rx.end()


@cocotb.test()
@cocotb.parametrize(prog=RX_PROGRAMS, core=CORES)
async def test_uart_rx_directed(dut, prog, core):
    """Directed: the data corners and a walking one back to back at the exact
    baud; the worst data at -2.5 % and +2.5 %; each error case once with fixed
    lengths, each followed by a good frame; glitches inside a data bit and the
    stop bit; FIFO B overflow while nobody pops, then cleared (UR-C1 to UR-C11)."""
    rx = Rx(dut, prog, core)
    ones = (1 << rx.width) - 1
    await rx.start(drain=False)
    for d in (0x12, 0x34, 0x56, 0x78):                          # UR-C11: FIFO B overflow
        await rx.send("frame", d & ones)
    for _ in range(4 - FB_DEPTH):
        rx.sb.exp.pop()                                         # the newest words are dropped
    st, lv = await rx.win.status(), await rx.win.levels()
    assert st["fb_ovr"], "UR-C11: FB_OVR not set after 4 frames into a 2-word FIFO B"
    assert lv["fb"] == FB_DEPTH, f"UR-C11: FIFO B holds {lv['fb']} words"
    rx.start_drain()
    await wait_empty(rx.tb, rx.sb, int(4 * rx.fmt.bits * rx.bit), int(rx.bit))
    await clear_errors(rx.win)
    for d in data_corners(rx.width):                            # UR-C1, exact baud
        await rx.send("frame", d)
    for err in (-0.025, 0.025):                                 # UR-C3, at the claimed limits
        for d in (0, ones, 1, 1 << (rx.width - 1)):
            await rx.send("frame", d, baud_err=err)
    for d in (0, ones):                                         # UR-C2
        await rx.send("ferr", d, gap="long")
        await rx.send("frame", 0x5A & ones)
    await rx.send("glitch", low=0.3, gap="short")               # UR-C4: too short
    await rx.send("frame", 0xA5 & ones)
    await rx.send("long", low=0.8, gap="short")                 # UR-C4: a start bit
    await rx.send("frame", 0x3C & ones)
    await rx.send("break", low=2 * rx.fmt.bits, gap="long")     # UR-C6, then back to normal
    await rx.send("frame", 0xC3 & ones)
    for g in ((1, 0.1, 0.1), (rx.fmt.bits - 2, 0.8, 0.1), (rx.fmt.bits - 1, 0.2, 0.1)):
        await rx.send("noisy", 0x00, low=g)                     # UR-C10: early in d0, late in d7, the stop bit
        await rx.send("noisy", ones, low=g)
    await rx.end()


MARGIN_STEPS = [0.03, 0.035, 0.04, 0.045, 0.05, 0.055, 0.06, 0.065, 0.07]


@cocotb.test()
@cocotb.parametrize(prog=RX_PROGRAMS, core=CORES)
async def test_uart_rx_margin(dut, prog, core):
    """Characterization (UR-C9): the baud error at which reception breaks, on each
    side, from 3 % up in 0.5 % steps; must be beyond the +-2.5 % of UR-C3. After
    the failing frames, reception must work normally again."""
    rx = Rx(dut, prog, core)
    ones = (1 << rx.width) - 1
    await rx.start(drain=False)

    async def decodes(err):
        for d in (0, ones, 0x55 & ones):
            await rx.drv.frame(rx.fmt.build(d), rx.fmt.bits, err)
            await rx.drv.idle(2 * rx.bit_ns)
            words = []
            while (w := await rx.win.pop_b()) is not None:
                words.append(w)
            if words != [(d, False)]:
                rx.tb.log.info("baud error %+.1f %%: 0x%02X received as %s", 100 * err, d, words)
                return False
        return True

    async def flush():                                          # words of a broken frame
        await rx.drv.idle(2 * rx.fmt.bits * rx.bit_ns)
        while await rx.win.pop_b() is not None:
            pass

    limits = {}
    for sign in (1, -1):
        await flush()
        limits[sign] = 0.025
        for e in MARGIN_STEPS:
            if not await decodes(sign * e):
                break
            limits[sign] = e
    rx.tb.log.info("baud margin: decodes up to %+.1f %% and %+.1f %%", 100 * limits[1], -100 * limits[-1])
    await flush()
    await clear_errors(rx.win)
    assert await decodes(0), "UR-C9: no normal reception after the failing frames"
    assert min(limits.values()) >= 0.03, "UR-C9: the margin is not beyond 2.5 %"
    await rx.tb.finish([rx.core])
