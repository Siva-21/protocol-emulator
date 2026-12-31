"""USB low-speed transmit tests (checks and tests: protocols/usb_ls/usb_testplan.md).

    test_usb                 random:   program x sub-core (tokens, data, handshakes)
    test_usb_directed        directed: program x sub-core (every PID, stuffing corners,
                                       8-byte data, zero-length data, 1-symbol tail word)
    test_usb_rate            the bit rate against USB low speed (F-1, 48 MHz program at 50 MHz)
    test_usb_back_to_back    directed: the next packet queued before the previous one ended (F-2)
    test_usb_start_sweep     directed: packet starts on every T1 phase (F-3)

The TB is the main core (does the line coding: NRZI, stuffing, EOP; pushes 8
symbols per FIFO A word) and a USB receiver on the DUT's own D+ / D- drive
(uio_out / uio_oe; the TB wrapper cannot model the USB line biasing).
"""

import random

import cocotb

from env import image
from env.coverage import Coverage
from env.tb import CLK_NS, FA_PUSH, SubcoreTB, pad_index, programs
from env.trace import Trace, now_ns
from usb import J, K, SE0, data, handshake, line, pad, receive, token, words

PROGRAMS = programs({"usb_ls_tx": "software/proto_asm/examples/usb_ls_tx.s"})
CORES = ["sc0", "sc1"]
BIT_RATE = 1.5e6
TOL = 0.015                     # USB 2.0 low speed: +-1.5 %


class Usb:
    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg, pins = img.config(core), img.pins(core)
        self.dp, self.dm = pins["O0"]["pad"], pins["O1"]["pad"]
        self.kp, self.km = pad_index(self.dp) - 16, pad_index(self.dm) - 16
        self.bit = (cfg["T1_PER"] + 1) * (1 + cfg.get("T1_FRAC", 0) / 256)
        tb.log.info("USB LS TX %s on %s: D+ %s D- %s, %.2f clocks/bit = %.4f Mb/s at %d MHz", img.name, core,
                    self.dp, self.dm, self.bit, 1e3 / (self.bit * CLK_NS), 1000 // CLK_NS)
        self.cov = Coverage("usb_ls")
        for p, bins in (("pid", ["OUT", "IN", "SETUP", "DATA0", "DATA1", "ACK", "NAK", "STALL"]),
                        ("length", ["0", "1-3", "4-8"]), ("stuffing", ["none", "some"]),
                        ("tail", ["full", "partial"]), ("core", CORES)):
            self.cov.point(p, bins)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.sent = []                       # (packet, symbols)

    def sym(self, oe, out):
        """The DUT's drive -> a symbol, or None (released)."""
        if not ((oe >> self.kp) & 1 or (oe >> self.km) & 1):
            return None
        dp, dm = (out >> self.kp) & 1, (out >> self.km) & 1
        return {(0, 1): J, (1, 0): K, (0, 0): SE0, (1, 1): "SE1"}[(dp, dm)]

    async def start(self):
        tb = self.tb
        await tb.load(self.img)
        self.trace = Trace({"oe": tb.dut.uio_oe, "out": tb.dut.uio_out})
        self.trace.start()
        self.win = tb.window(self.core)
        assert self.sym(int(tb.dut.uio_oe.value), int(tb.dut.uio_out.value)) is None, "US-C1: D+ / D- driven after load"

    async def send(self, bits, wait=True):
        """Line-code one packet and push it (8 symbols per word, FIFO A kept ahead)."""
        sy = line(bits)
        self.sent.append((receive(sy), sy))
        self.cov.hit("stuffing", "some" if len(sy) - 3 > len(bits) else "none")
        self.cov.hit("tail", "full" if len(sy) % 8 == 0 else "partial")
        ws = words(sy)
        await self.tb.bus.write(self.win.base + FA_PUSH, ws[0])     # first two words back to back
        if len(ws) > 1:
            await self.tb.bus.write(self.win.base + FA_PUSH, ws[1])
        for w in ws[2:]:
            await self.win.push_a(w)
        if wait:
            await self.wait_idle()

    async def wait_idle(self):
        while (await self.win.levels())["fa"] or (await self.win.status())["state"] != 0:
            await self.tb.cycles(10)
        await self.tb.cycles(int(3 * self.bit))

    def packets(self):
        """The drive trace -> per packet: the symbols at the bit centres, the start
        and end times, every symbol's duration (clocks)."""
        tr = self.trace
        t = sorted(set(tr.t["oe"] + tr.t["out"]))
        segs = []                                          # (start, symbol) runs
        for x in t:
            s = self.sym(tr.level("oe", x + 1e-3), tr.level("out", x + 1e-3))
            if not segs or segs[-1][1] != s:
                segs.append((x, s))
        out, cur = [], None
        for i, (x, s) in enumerate(segs):
            end = segs[i + 1][0] if i + 1 < len(segs) else now_ns()
            if s is None:
                if cur:
                    cur["end"] = x
                    out.append(cur)
                    cur = None
                continue
            if cur is None:
                cur = dict(start=x, runs=[])
            cur["runs"].append((s, (end - x) / CLK_NS))
        return out

    async def end(self):
        """US-C2 to US-C6 over everything sent: split the drive trace at each
        release; inside a driven stretch, split at each EOP (SE0 SE0 J)."""
        tb = self.tb
        await self.wait_idle()
        errs, stream = [], []                  # stream: (symbols of one packet, J bits after its EOP, released after)
        for seg in self.packets():
            syms = []
            for s, n in seg["runs"]:
                if s == "SE1":
                    errs.append("US-C3: SE1 on the line")
                k = n / self.bit
                if abs(k - round(k)) > 0.01 or round(k) < 1:
                    errs.append(f"US-C4: a {s} of {n:.2f} clocks, not a whole number of {self.bit:.0f}-clock bits")
                syms += [s] * max(1, round(k))
            while syms:                        # one packet per EOP
                if SE0 not in syms:
                    errs.append(f"US-C5: driven symbols without an EOP: {syms[:12]}")
                    break
                e = syms.index(SE0) + 3
                pkt, rest = syms[:e], syms[e:]
                idle = len(rest) - len(rest.lstrip(J)) if False else next((i for i, x in enumerate(rest) if x != J), len(rest))
                stream.append((pkt, idle, idle == len(rest)))
                syms = rest[idle:]
        if len(stream) != len(self.sent):
            errs.append(f"US-C2: {len(stream)} packets on the wire, {len(self.sent)} sent")
        for i, ((pkt, idle, released), (want, sy)) in enumerate(zip(stream, self.sent)):
            if pkt != sy or receive(pkt) != want:
                errs.append(f"US-C2: packet {i}: received {receive(pkt)}, sent {want}")
            if pkt[-3:] != [SE0, SE0, J]:
                errs.append(f"US-C5: packet {i}: ends {pkt[-3:]}, expected SE0 SE0 J")
            if i + 1 < len(stream) and not released:
                errs.append(f"US-C6: packet {i}: the line is not released before packet {i + 1} "
                            f"({idle} J after the EOP)")
            if idle > len(pad(sy)) - len(sy) + 1:                   # + 1: REL holds the last J one bit
                errs.append(f"US-C5: packet {i}: {idle} J after the EOP, the padding is {len(pad(sy)) - len(sy)}")
        tb.log.info("%d packets on the wire, %d sent", len(stream), len(self.sent))
        assert not errs, "; ".join(errs[:3])
        await tb.finish([self.core])


def random_packet(u):
    kind = random.choice(["token", "data", "handshake"])
    if kind == "token":
        name = random.choice(["OUT", "IN", "SETUP"])
        u.cov.hit("pid", name)
        return token(name, random.randint(0, 127), random.randint(0, 15))
    if kind == "data":
        name = random.choice(["DATA0", "DATA1"])
        n = random.randint(0, 8)
        u.cov.hit("pid", name)
        u.cov.hit("length", "0" if n == 0 else "1-3" if n <= 3 else "4-8")
        return data(name, [random.choice([0x00, 0xFF, random.randint(0, 255)]) for _ in range(n)])
    name = random.choice(["ACK", "NAK", "STALL"])
    u.cov.hit("pid", name)
    return handshake(name)


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_usb(dut, prog, core):
    """Random: 10-25 packets (tokens, DATA0/1 of 0-8 bytes with corners, handshakes),
    each pushed when the previous one is done (US-C1 to US-C6)."""
    u = Usb(dut, prog, core)
    await u.start()
    for _ in range(random.randint(10, 25)):
        await u.send(random_packet(u))
        await u.tb.cycles(random.randint(0, 200))
    await u.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_usb_directed(dut, prog, core):
    """Directed: every PID; DATA0 with 8 x 0xFF (most stuffing), 8 x 0x00, 0x7E;
    zero-length DATA1; a SETUP token to address 0; packets whose last word holds
    1 and 8 symbols (US-C1 to US-C6)."""
    u = Usb(dut, prog, core)
    await u.start()
    for name in ("OUT", "IN", "SETUP"):
        u.cov.hit("pid", name)
        await u.send(token(name, 0 if name == "SETUP" else 0x15, 0))
    for payload in ([0xFF] * 8, [0x00] * 8, [0x7E], []):
        u.cov.hit("pid", "DATA0")
        u.cov.hit("length", "0" if not payload else "1-3" if len(payload) <= 3 else "4-8")
        await u.send(data("DATA0", payload))
    u.cov.hit("pid", "DATA1")
    await u.send(data("DATA1", [0x12, 0x34]))
    for name in ("ACK", "NAK", "STALL"):
        u.cov.hit("pid", name)
        await u.send(handshake(name))
    await u.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_usb_rate(dut, prog, core):
    """US-C7: the bit time on the wire against USB low speed (1.5 Mb/s +-1.5 %) at
    the clock this testbench runs (50 MHz). The program is written for 48 MHz (F-1)."""
    u = Usb(dut, prog, core)
    await u.start()
    await u.send(data("DATA0", [0x55, 0xAA]))
    p = u.packets()[0]
    bit_ns = min(n for _, n in p["runs"]) * CLK_NS
    rate = 1e9 / bit_ns
    u.tb.log.info("bit %.1f ns = %.4f Mb/s (%+.2f %%)", bit_ns, rate / 1e6, 100 * (rate / BIT_RATE - 1))
    assert abs(rate / BIT_RATE - 1) <= TOL, \
        f"US-C7: {rate / 1e6:.4f} Mb/s is {100 * (rate / BIT_RATE - 1):+.2f} % off 1.5 Mb/s (USB low speed: +-1.5 %)"
    await u.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_usb_back_to_back(dut, prog, core):
    """Directed (US-C6): a handshake, a token and a data packet queued without
    waiting (a main core keeping FIFO A full). Each must end with its EOP, the line
    released, and at least 2 bit times before the next SYNC (F-2)."""
    u = Usb(dut, prog, core)
    await u.start()
    for bits in (handshake("ACK"), token("IN", 3, 1), data("DATA1", [1, 2, 3])):
        await u.send(bits, wait=False)
    await u.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_usb_start_sweep(dut, prog, core):
    """Directed (US-C4): ACK handshakes pushed 0 to 40 clocks after the previous one
    ended, so a packet starts on every phase of the free-running T1. Every symbol
    must last exactly one bit time, the first SYNC symbol too (F-3)."""
    u = Usb(dut, prog, core)
    await u.start()
    for g in range(0, 41):
        await u.send(handshake("ACK"))
        await u.tb.cycles(g)
    await u.end()
