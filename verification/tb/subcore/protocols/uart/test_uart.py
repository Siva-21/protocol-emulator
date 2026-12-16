"""UART TX and RX tests (checks of protocols/uart/README.md).

Each test runs once per program x sub-core x variant below; data, lengths,
timing and errors are drawn from the seed (RANDOM_SEED, or SEED= in make).
Timing, frame length, pins and state numbers come from the Image metadata.
"""

import random

import cocotb
from cocotb.triggers import with_timeout

from env import image
from env.coverage import Coverage
from env.scoreboard import Scoreboard
from env.tb import CLK_NS, SubcoreTB, pad_index, programs
from uart import Driver, Format, Monitor, bit_clocks, formats_for

TX_PROGRAMS = programs({"uart_tx": "software/proto_asm/examples/uart_tx.s"})
RX_PROGRAMS = programs({"uart_rx": "software/proto_asm/examples/uart_rx.s"})
CORES = ["sc0", "sc1"]


def data_value(width):
    """Random data with the corners over-weighted."""
    ones = (1 << width) - 1
    v = random.choice(["zero", "ones", "alt", "rand", "rand", "rand"])
    return {"zero": 0, "ones": ones, "alt": 0x5555 & ones, "rand": random.randint(0, ones)}[v]


def data_bin(v, width):
    ones = (1 << width) - 1
    return "zero" if v == 0 else "ones" if v == ones else "other"


def tx_pad(img, core):
    """The TX output: `name=TX` if the program names it, else its one output."""
    outs = [p for p in img.pins(core).values() if "pad" in p]
    named = [p for p in outs if p.get("name") == "TX"]
    assert len(named) == 1 or len(outs) == 1, f"cannot tell the TX pad from pins {img.pins(core)}"
    return (named or outs)[0]["pad"]


async def wait_empty(tb, sb, limit_clocks, step_clocks):
    async def poll():
        while sb.exp:
            await tb.cycles(step_clocks)
    await with_timeout(poll(), limit_clocks * CLK_NS, "ns")


# ----------------------------------------------------------------------------- TX
@cocotb.test()
@cocotb.parametrize(prog=TX_PROGRAMS, core=CORES, feed=["burst", "slow", "mixed"])
async def test_uart_tx(dut, prog, core, feed):
    """The main core pushes frames into FIFO A; the TX pad must carry them,
    in order, with exact bit timing (UT-C1 to UT-C6)."""
    tb = SubcoreTB(dut)
    img = image.assemble(prog, core=core)
    cfg = img.config(core)
    assert cfg.get("SA_CFG.MSB", "lsb") == "lsb", "UART sends LSB first"
    nbits, pad = cfg["SA_CFG.N"], tx_pad(img, core)
    bit = bit_clocks(cfg)
    frame = nbits * bit
    fmt = random.choice(formats_for(nbits))
    nframes = random.randint(20, 60) if feed == "burst" else random.randint(8, 25)
    tb.log.info("TX %s on %s, pad %s, %s, %.2f clocks/bit, %d frames, feed %s",
                img.name, core, pad, fmt.name, bit, nframes, feed)

    cov = Coverage("uart_tx")
    cov.point("format", [f.name for f in formats_for(nbits)])
    cov.point("feed", ["burst", "slow", "mixed"])
    cov.point("core", CORES)
    cov.point("data", ["zero", "ones", "other"])
    cov.hit("format", fmt.name)
    cov.hit("feed", feed)
    cov.hit("core", core)
    tb.coverage.append(cov)

    sb = Scoreboard("uart_tx", fmt=lambda w: f"0x{w:04X}")
    starts = []

    def on_frame(word, t0):
        data, problems = fmt.parse(word)
        for p in problems:
            sb._error(f"frame 0x{word:04X}: {p}")
        sb.got(word)
        starts.append(t0)

    await tb.load(img, start=False)
    assert tb.pads.level(pad) == 1, "UT-C1: TX not idle (1) after load"
    sva = dut.u_uart_tx_sva
    if bit == int(bit):
        sva.sel.value, sva.per.value, sva.nbits.value, sva.en.value = pad_index(pad), int(bit), nbits, 1
    else:
        tb.log.warning("T1_FRAC != 0: bit timing SVA off, monitor only")
    cocotb.start_soon(Monitor(tb.pads.probe(pad), nbits, bit * CLK_NS, on_frame).run())
    await tb.start([core])
    win = tb.window(core)

    await tb.cycles(random.randint(1, int(3 * bit)))           # idle before the first frame
    for _ in range(nframes):
        if feed == "slow":
            await tb.cycles(random.randint(int(1.2 * frame), int(3 * frame)))
        elif feed == "mixed" and random.random() < 0.5:
            await tb.cycles(random.randint(1, int(2 * frame)))
        data = data_value(fmt.data)
        cov.hit("data", data_bin(data, fmt.data))
        sb.expect(fmt.build(data))
        await win.push_a(fmt.build(data))

    await wait_empty(tb, sb, int((nframes + 4) * frame * 4), int(bit))
    await tb.cycles(int(2 * frame))                             # nothing extra may follow
    if feed == "burst" and bit == int(bit):                     # UT-C5: no gap when FIFO A never runs empty
        gaps = [b - a - frame * CLK_NS for a, b in zip(starts, starts[1:])]
        bad = [g for g in gaps if abs(g) >= CLK_NS]
        assert not bad, f"UT-C5: {len(bad)} gaps between back-to-back frames, first {bad[0]} ns"
    sb.check()
    await tb.finish([core], allow=("fa_empty",))


# ----------------------------------------------------------------------------- RX
@cocotb.test()
@cocotb.parametrize(prog=RX_PROGRAMS, core=CORES, stimulus=["clean", "errors"])
async def test_uart_rx(dut, prog, core, stimulus):
    """A remote transmitter drives frames (with baud error, jitter, gaps and,
    for `errors`, framing errors, glitches, long pulses and breaks); the main
    core pops FIFO B and must get exactly the expected words (UR-C1 to UR-C7)."""
    tb = SubcoreTB(dut)
    img = image.assemble(prog, core=core)
    cfg = img.config(core)
    assert cfg.get("SB_CFG.MSB", "lsb") == "lsb", "UART receives LSB first"
    width, pad = cfg["SB_CFG.N"], cfg["SB_CFG.PIN"]
    ferr = img.symbols(core)["FERR"]
    fmt = Format(width, "N", 1)                                 # UR-6: 8N1 (data width from SB_CFG.N)
    bit = bit_clocks(cfg)
    bit_ns = bit * CLK_NS
    baud_err = random.choice([-0.025, 0.025, random.uniform(-0.025, 0.025)])
    jitter = random.choice([0.0, random.uniform(0.0, 0.08)])
    nitems = random.randint(15, 40)
    kinds = ["frame"] if stimulus == "clean" else ["frame", "frame", "ferr", "glitch", "long", "break"]
    tb.log.info("RX %s on %s, pad %s, %s, %.2f clocks/bit, baud error %+.2f %%, jitter %.3f bit, %d items",
                img.name, core, pad, fmt.name, bit, 100 * baud_err, jitter, nitems)

    cov = Coverage("uart_rx")
    cov.point("kind", ["frame", "ferr", "glitch", "long", "break"])
    cov.point("baud_err", ["-2.5%", "inside", "+2.5%"])
    cov.point("jitter", ["none", "some"])
    cov.point("gap", ["back_to_back", "short", "long"])
    cov.point("data", ["zero", "ones", "other"])
    cov.point("core", CORES)
    cov.hit("baud_err", "-2.5%" if baud_err == -0.025 else "+2.5%" if baud_err == 0.025 else "inside")
    cov.hit("jitter", "some" if jitter else "none")
    cov.hit("core", core)
    tb.coverage.append(cov)

    sb = Scoreboard("uart_rx", fmt=lambda it: f"{'MARK ' if it[1] else ''}0x{it[0]:04X}")
    await tb.load(img)
    win = tb.window(core)
    drv = Driver(tb.pads, pad, bit_ns)

    draining = True

    async def drain():                                          # the main core, popping FIFO B
        while draining:
            item = await win.pop_b()
            if item is None:
                await tb.cycles(random.randint(1, int(2 * bit)))
            else:
                sb.got(item)
    drainer = cocotb.start_soon(drain())

    await drv.idle(random.uniform(1, 3) * bit_ns)
    for _ in range(nitems):
        kind = random.choice(kinds)
        cov.hit("kind", kind)
        data = data_value(width)
        if kind == "frame":
            cov.hit("data", data_bin(data, width))
            sb.expect((data, False))
            await drv.frame(fmt.build(data), fmt.bits, baud_err, jitter)
            rest = 0
        elif kind == "ferr":                                    # UR-C2: stop bit 0
            sb.expect((data, False))
            sb.expect((ferr, True))
            await drv.frame(fmt.build(data, stop_ok=False), fmt.bits, baud_err, jitter)
            rest = bit_ns                                       # back to 1 before the next start edge
        elif kind == "glitch":                                  # UR-C4: no word
            low = random.uniform(CLK_NS, 0.4 * bit_ns)
            await drv.pulse(low)
            rest = 0.65 * bit_ns - low
        elif kind == "long":                                    # UR-C4: a start bit, then all ones
            low = random.uniform(0.65, 0.9) * bit_ns
            sb.expect(((1 << width) - 1, False))
            await drv.pulse(low)
            rest = (fmt.bits + 0.5) * bit_ns - low
        else:                                                   # UR-C6: break
            sb.expect((0, False))
            sb.expect((ferr, True))
            await drv.pulse(random.uniform(fmt.bits + 1, 3 * fmt.bits) * bit_ns)
            rest = bit_ns
        gap = random.choice(["back_to_back", "short", "long"])
        cov.hit("gap", gap)
        await drv.idle(max(rest, {"back_to_back": 0, "short": random.uniform(0.1, 1) * bit_ns,
                                  "long": random.uniform(1, 5) * bit_ns}[gap]))

    await drv.idle(2 * fmt.bits * bit_ns)
    await wait_empty(tb, sb, int(4 * fmt.bits * bit), int(bit))
    draining = False
    await drainer
    assert (await win.levels())["fb"] == 0, "FIFO B holds words nobody expected"
    sb.check()
    await tb.finish([core])
