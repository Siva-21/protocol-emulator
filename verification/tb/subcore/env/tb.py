"""SubcoreTB: everything a protocol test needs around tb_subcore.

    tb = SubcoreTB(dut)                 # clock started, nothing else
    img = image.assemble("software/proto_asm/examples/uart_tx.s", core="sc0")
    await tb.load(img)                  # rst_n, Image writes in bring-up order, RUN
    await tb.sc0.push_a(0x0201)         # play the main core
    ...
    await tb.finish()                   # sticky errors, SVA failures, coverage file

Pieces (all reached from tb):
    tb.bus      bus master: write(addr, data), read(addr); absolute addresses
    tb.sc0/sc1  the main core's view of one sub-core window: ctrl, status,
                levels, push_a, pop_b, mailbox
    tb.pads     pads by name ("ui3", "uo2", "uio5"): drive, release, level, probe
    tb.sva      the bound SVA modules (u_*_sva). Each assertion prints only its first
                failure in a test. SVA=stop (default): the first failure ends the
                test (SvaFailure); SVA=continue: the test runs on and finish()
                fails with a count per assertion
"""

import contextlib
import logging
import os
import re
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Edge, Lock, RisingEdge, Timer
from cocotb.utils import get_sim_time


CLK_NS = 20                                   # 50 MHz, the clock the programs assume

# memory map (architecture §6.1, §6.2, §6.3)
WINDOW = {"sc0": 0x1000, "sc1": 0x1080}
PIN_LAYER = 0x1800
CTRL, STATUS, NTF_ACK, MAILBOX, FA_PUSH, FA_PUSH_TAG, FB_POP, LEVELS = range(8)
RUN, HALT, STEP, SOFT_RESET, FLUSH_A, FLUSH_B, CLR_ERR = (1 << b for b in range(7))
FA_DEPTH, FB_DEPTH = 4, 2


def programs(default):
    """The programs a test runs, for cocotb.parametrize: `default` ({name: path}),
    or only $PROGRAM when it is set. The test gets the path; the variant is
    named after the file (prog=uart_tx)."""
    p = os.environ.get("PROGRAM")
    progs = {Path(p).stem: p} if p else default
    return [cocotb.Param(path, name=name) for name, path in progs.items()]


def pad_index(name):
    """Index into tb_subcore.pads: ui k = k, uo k = 8 + k, uio k = 16 + k."""
    for prefix, base in (("uio", 16), ("uo", 8), ("ui", 0)):
        if name.startswith(prefix) and name[len(prefix):].isdigit():
            k = int(name[len(prefix):])
            if k < 8:
                return base + k
    raise ValueError(f"unknown pad {name!r}")


def _pad_name(i):
    """Inverse of pad_index."""
    return f"ui{i}" if i < 8 else f"uo{i - 8}" if i < 16 else f"uio{i - 16}"


def out_pad_index(name):
    """Pin-layer output pad index p: uo1-uo7 = 0-6, uio0-uio7 = 7-14."""
    i = pad_index(name)
    if i >= 9:
        return i - 9
    raise ValueError(f"{name} is not an output pad")


class Bus:
    """The one bus master. An access is accepted at the next rising edge;
    accesses from several coroutines are serialized by a lock."""

    def __init__(self, dut):
        self.dut = dut
        self.lock = Lock()
        dut.bus_req.value = 0
        dut.bus_we.value = 0
        dut.bus_addr.value = 0
        dut.bus_wdata.value = 0

    @staticmethod
    def _check(addr):
        if not (0x1000 <= addr <= 0x10FF or 0x1800 <= addr <= 0x181F):
            raise ValueError(f"address 0x{addr:04X} is not mapped in this testbench")

    async def _access(self, we, addr, data=0):
        self._check(addr)
        async with self.lock:
            d = self.dut
            d.bus_addr.value = addr
            d.bus_wdata.value = data
            d.bus_we.value = we
            d.bus_req.value = 1
            await RisingEdge(d.clk)              # accepted here
            await Timer(1, "ns")
            d.bus_req.value = 0
            return int(d.bus_rdata.value)        # xr_q, valid after the edge

    async def write(self, addr, data):
        await self._access(1, addr, data & 0xFFFF)

    async def read(self, addr):
        return await self._access(0, addr)


class Window:
    """The main core's view of one sub-core (window offsets of architecture §6.2)."""

    def __init__(self, bus, name):
        self.bus, self.name, self.base = bus, name, WINDOW[name]

    async def ctrl(self, bits):
        await self.bus.write(self.base + CTRL, bits)

    async def status(self):
        v = await self.bus.read(self.base + STATUS)
        return dict(state=v & 0x1F, halted=(v >> 5) & 1, bp_hit=(v >> 6) & 1, ntf=(v >> 7) & 7,
                    fa_empty=(v >> 10) & 1, fb_ovr=(v >> 11) & 1, fa_ovr=(v >> 12) & 1)

    async def levels(self):
        v = await self.bus.read(self.base + LEVELS)
        return dict(fa=v & 0xF, fb=(v >> 4) & 0xF, fb_tag=(v >> 8) & 1)

    async def push_a(self, word, tag=False, limit_ns=2e6):
        """Push one word into FIFO A, waiting (polling LEVELS) until there is space;
        fails after limit_ns without space (the core stopped taking words)."""
        t0 = get_sim_time("ns")
        while (await self.levels())["fa"] >= FA_DEPTH:
            if get_sim_time("ns") - t0 > limit_ns:
                raise AssertionError(f"{self.name}: FIFO A full for {limit_ns / 1e6:.0f} ms, "
                                     f"core status {await self.status()}")
        await self.bus.write(self.base + (FA_PUSH_TAG if tag else FA_PUSH), word)

    async def pop_b(self):
        """Pop FIFO B: (word, tagged), or None when it is empty."""
        lv = await self.levels()
        if lv["fb"] == 0:
            return None
        return await self.bus.read(self.base + FB_POP), bool(lv["fb_tag"])

    async def mailbox(self, value=None):
        if value is not None:
            await self.bus.write(self.base + MAILBOX, value)
        return await self.bus.read(self.base + MAILBOX) & 0xF


class Pads:
    """Pads by name. ui pads and external uio drivers are set from here; uo/uio
    levels are read back from tb_subcore.pads (uio = resolved level)."""

    def __init__(self, dut):
        self.dut = dut
        self.ui = 0xFF                           # idle-high inputs by default
        self.oe = 0
        self.out = 0
        self.probes = {}
        dut.ui_in.value = self.ui
        dut.ext_uio_oe.value = 0
        dut.ext_uio_out.value = 0
        for n in range(4):
            getattr(dut, f"probe_sel{n}").value = 0

    def drive(self, name, value, open_drain=False):
        """Drive a ui pad, or drive a uio pad from an external device
        (open_drain: 0 pulls low, 1 releases)."""
        i = pad_index(name)
        if i < 8:
            self.ui = (self.ui & ~(1 << i)) | ((value & 1) << i)
            self.dut.ui_in.value = self.ui
        elif i >= 16:
            k, bit = i - 16, 1 << (i - 16)
            drive = not (open_drain and value)
            self.oe = (self.oe | bit) if drive else (self.oe & ~bit)
            self.out = (self.out & ~bit) | ((value & 1) << k)
            self.dut.ext_uio_oe.value = self.oe
            self.dut.ext_uio_out.value = self.out
        else:
            raise ValueError(f"{name} is a DUT output; it cannot be driven")

    def release(self, name):
        i = pad_index(name)
        if i >= 16:
            self.oe &= ~(1 << (i - 16))
            self.dut.ext_uio_oe.value = self.oe
        elif i < 8:
            self.drive(name, 1)                  # ui: back to idle high

    def level(self, name):
        return (int(self.dut.pads.value) >> pad_index(name)) & 1

    def probe(self, name):
        """A single-bit signal that follows the pad: use it with RisingEdge /
        FallingEdge. Up to 4 different pads."""
        if name not in self.probes:
            n = len(self.probes)
            if n == 4:
                raise RuntimeError("all 4 probes in use")
            getattr(self.dut, f"probe_sel{n}").value = pad_index(name)
            self.probes[name] = getattr(self.dut, f"probe{n}")
        return self.probes[name]


class SvaFailure(AssertionError):
    """A bound assertion failed (env/tb.py ends the test on the first one)."""


class SubcoreTB:
    def __init__(self, dut):
        self.dut = dut
        self.log = logging.getLogger("cocotb.tb")
        cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
        dut.rst_n.value = 0
        dut.run_i.value = 0
        dut.halt_i.value = 0
        self.bus = Bus(dut)
        self.sc0 = Window(self.bus, "sc0")
        self.sc1 = Window(self.bus, "sc1")
        self.pads = Pads(dut)
        # Every bound assertion module (instance name u_*_sva). They live for the
        # whole simulation, so each test starts with all of them off and counts
        # only its own failures.
        self.sva = [h for h in dut if h._name.startswith("u_") and h._name.endswith("_sva")]
        self.sva_base = {s._name: int(s.errors.value) for s in self.sva}
        self.sva_expected = set()
        self.sva_mode = os.environ.get("SVA", "stop")
        assert self.sva_mode in ("stop", "continue"), f"SVA={self.sva_mode}: use stop or continue"
        self.sva_first = {}                      # (module, assertion) -> time of its first failure
        for s in self.sva:
            s.en.value = 0
            for c in self._counters(s):
                c.value = 0                      # so the first failure in this test prints
                cocotb.start_soon(self._watch_sva(s, c))
        self.coverage = []
        self.img = None

    def window(self, core):
        return {"sc0": self.sc0, "sc1": self.sc1}[core]

    async def cycles(self, n):
        await ClockCycles(self.dut.clk, n)

    async def reset(self, cycles=5):
        self.dut.rst_n.value = 0
        await self.cycles(cycles)
        self.dut.rst_n.value = 1
        await self.cycles(2)

    async def load(self, img, start=True, same_clock=False):
        """Bring-up of architecture §6.5 for one Image, from rst_n:
        reset -> HALT -> cfg / prog sections -> SOFT_RESET -> pad sections -> start.

        Halted and soft-reset: every sub-core the Image writes, so also sc1 when
        sc0 borrows its rows (`.split 24` / `32`). Started: the cores the Image
        targets (metadata `target.cores`). Only the pair sc0/sc1 is in this
        testbench; an Image for sc2/sc3 or the main core is refused (chip-top scope).
        same_clock: start the cores with the run_i strobe instead of CTRL.RUN."""
        self.img = img
        outside = sorted({s.block for s in img.sections if s.block not in (*WINDOW, "pin")})
        outside += [c for c in img.cores() if c not in WINDOW]
        if outside:
            raise ValueError(f"{img.name}: {', '.join(sorted(set(outside)))} not in this testbench "
                             "(sub-core pair sc0/sc1 only; the rest is chip-top scope)")
        cores = img.cores() or ["sc0"]
        touched = sorted({s.block for s in img.sections if s.block in WINDOW} | set(cores))
        await self.reset()
        self._quiet(img)
        for c in touched:
            await self.window(c).ctrl(HALT)
            assert (await self.window(c).status())["halted"], f"{c} did not halt"
        for s in (s for s in img.sections if s.kind != "pad"):
            for a, d in s.writes():
                await self.bus.write(a, d)
        for c in touched:
            await self.window(c).ctrl(SOFT_RESET)
        for s in (s for s in img.sections if s.kind == "pad"):
            for a, d in s.writes():
                await self.bus.write(a, d)
        self.log.info("loaded %s (%d writes)", img, len(img.writes()))
        if start:
            await self.start(cores, same_clock)

    async def start(self, cores=("sc0",), same_clock=False):
        if same_clock:
            mask = sum(1 << int(c[2]) for c in cores)
            self.dut.run_i.value = mask
            await RisingEdge(self.dut.clk)
            await Timer(1, "ns")
            self.dut.run_i.value = 0
        else:
            for c in cores:
                await self.window(c).ctrl(RUN)
        for c in cores:
            assert not (await self.window(c).status())["halted"], f"{c} did not start"

    def _quiet(self, img):
        """PAD-2: every output pad that no program output names must stay released.
        A pin entry names one pad, or `count` pads from it (SA taps); an output
        with no pad (`pad: None`) uses none."""
        used = set()
        for c in img.cores() or ["sc0"]:
            for p in img.pins(c).values():
                if p.get("pad"):
                    k = pad_index(p["pad"])
                    used.update(_pad_name(k + i) for i in range(p.get("count", 1)))
        mask = 0x7FFF
        for name in used:
            mask &= ~(1 << out_pad_index(name))
        self.dut.u_pads_sva.quiet.value = mask
        self.dut.u_pads_sva.en.value = 1

    @staticmethod
    def _counters(s):
        """The per-assertion failure counters n_<assertion> of a module."""
        return [h for h in s if h._name.startswith("n_")]

    @staticmethod
    def _label(c):
        """n_pad1_no_contention -> PAD-1 (pad1_no_contention)."""
        name = c._name[2:]
        m = re.match(r"([a-z0-9]*?[a-z])(\d)(?:_|$)", name)
        return f"{m.group(1).upper()}-{m.group(2)} ({name})" if m else name

    async def _watch_sva(self, s, c):
        """The first failure of one assertion in this test: record its time, and
        with SVA=stop end the test (an exception in this task fails the running
        test). The 'SVA FAIL' line printed just before says why. Failures
        inside expect_sva() are ignored."""
        while True:
            await Edge(c)
            if s._name in self.sva_expected or int(c.value) == 0:
                continue
            self.sva_first.setdefault((s._name, c._name), get_sim_time("ns"))
            if self.sva_mode == "stop":
                raise SvaFailure(f"{self._label(c)} in {s._name} failed at {get_sim_time('ns'):.0f} ns "
                                 f"(see the 'SVA FAIL' line above; SVA=continue runs on)")
            return

    def sva_report(self):
        """One line per assertion that failed in this test: count and first time."""
        out = []
        for s in self.sva:
            for c in self._counters(s):
                n = int(c.value)
                if n and (s._name, c._name) in self.sva_first:
                    out.append(f"{self._label(c)}: {n} failure(s), first at "
                               f"{self.sva_first[(s._name, c._name)]:.0f} ns")
        return out

    @contextlib.contextmanager
    def expect_sva(self, name):
        """Failures of assertion module `name` (e.g. "u_pads_sva") are expected in
        this block (a self-check of the checker); they do not end the test and
        are not counted afterwards."""
        self.sva_expected.add(name)
        try:
            yield
        finally:
            self.sva_expected.discard(name)
            s = getattr(self.dut, name)
            self.sva_base[name] = int(s.errors.value)
            for c in self._counters(s):
                c.value = 0

    def sva_errors(self):
        """SVA failures in this test, over every assertion module."""
        return sum(int(s.errors.value) - self.sva_base[s._name] for s in self.sva)

    async def finish(self, cores=("sc0",), allow=()):
        """End-of-test checks: no SVA failure, and no sticky error flag in STATUS
        except those in `allow` ("fa_empty", "fb_ovr", "fa_ovr")."""
        errors = []
        for c in cores:
            st = await self.window(c).status()
            for flag in ("fb_ovr", "fa_ovr"):
                if st[flag] and flag not in allow:
                    errors.append(f"{c} STATUS.{flag.upper()} set")
        if self.sva_errors():
            errors.append("SVA: " + "; ".join(self.sva_report() or [f"{self.sva_errors()} failure(s)"]))
        for cov in self.coverage:
            cov.write(os.environ.get("OUT_DIR", "."))
        assert not errors, "; ".join(errors)

