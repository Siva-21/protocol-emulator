"""SWD host tests (checks and tests: protocols/swd/swd_testplan.md).

    test_swd                  random:   program x sub-core
    test_swd_directed         directed: program x sub-core x target delay
    test_swd_back_to_back     directed: packets queued back to back (F-1)
    test_swd_slow_main_core   directed: the first pair word late after the count (F-2)

The TB is the main core (FIFO A: a cycle count, tagged = raw sequence, then words
of 8 (value, drive) pairs; FIFO B pops; on a MARK: soft reset, flush, retry) and
an SWD debug port on the pins (Target). Every SWCLK rise is checked against the
queued pairs; FIFO B against the samples on the wire.
"""

import random

import cocotb

from env import image
from env.coverage import Coverage
from env.data import data_bin
from env.tb import CLK_NS, FA_DEPTH, FA_PUSH, FA_PUSH_TAG, FLUSH_A, FLUSH_B, RUN, SOFT_RESET, SubcoreTB, pad_index, programs
from env.trace import Trace, now_ns
from swd import DPIDR, FAULT, NONE, OK, WAIT, Target, count_word, line_reset, packet_pairs, pair_words, sample_words

PROGRAMS = programs({"swd_host": "software/proto_asm/examples/swd_host.s"})
CORES = ["sc0", "sc1"]
DELAY_MAX = 7           # clocks: target data valid after the SWCLK rise, at most (measured: 7.5 fails)
ACK_NAME = {OK: "ok", WAIT: "wait", FAULT: "fault", NONE: "none"}


class Swd:
    def __init__(self, dut, prog, core):
        self.tb = tb = SubcoreTB(dut)
        self.core = core
        self.img = img = image.assemble(prog, core=core)
        cfg, pins = img.config(core), img.pins(core)
        outs = sorted((k, v) for k, v in pins.items() if "pad" in v)
        self.clk = next(v["pad"] for k, v in outs if cfg.get(f"OUT{k[1:]}.AUX") == "CLK1")
        self.dio = next(v["pad"] for k, v in outs if v.get("init") == "SA")
        assert cfg["SB_CFG.PIN"] == self.dio, "S-3: SB must sample SWDIO"
        self.period = cfg["T1_PER"] + 1
        self.hi = cfg["T1_PER"] - cfg.get("T1_CMP", 0)
        self.err_state = img.symbols(core)["ERR"]
        tb.log.info("SWD %s on %s: SWCLK %s SWDIO %s, %.2f MHz", img.name, core, self.clk, self.dio,
                    1e3 / (self.period * CLK_NS))
        self.cov = Coverage("swd")
        for p, bins in (("op", ["dp_read", "dp_write", "ap_read", "ap_write", "line_reset"]),
                        ("ack", ["ok", "wait", "fault", "none"]), ("delay", ["0", "inside", "max"]),
                        ("data", ["zero", "ones", "other"]), ("core", CORES)):
            self.cov.point(p, bins)
        self.cov.hit("core", core)
        tb.coverage.append(self.cov)
        self.seqs = []              # (pairs, raw) sent, in order, retries included
        self.fb = []
        self.marks = 0

    async def start(self, delay=0):
        tb = self.tb
        await tb.load(self.img)
        assert tb.pads.level(self.clk) == 0, "SW-C1: SWCLK not low after load"
        sva = tb.dut.u_swd_sva
        sva.clk_sel.value, sva.dio_bit.value, sva.hi.value = pad_index(self.clk), pad_index(self.dio) - 16, self.hi
        sva.en.value = 1
        pr = {"clk": tb.pads.probe(self.clk), "dio": tb.pads.probe(self.dio)}
        self.trace = Trace({**pr, "oe": tb.dut.uio_oe})
        self.trace.start()
        self.delay = delay
        self.cov.hit("delay", "0" if delay == 0 else "max" if delay == DELAY_MAX else "inside")
        self.target = Target(tb.pads, self.dio, pr["clk"], pr["dio"],
                             lambda: (random.uniform(0, DELAY_MAX) if self.delay is None else self.delay) * CLK_NS)
        cocotb.start_soon(self.target.run())
        self.win = tb.window(self.core)
        cocotb.start_soon(self._drain())

    async def _drain(self):
        while True:
            item = await self.win.pop_b()
            if item is None:
                await self.tb.cycles(random.randint(1, 8))
            else:
                self.fb.append(item)

    def rises(self):
        return len(self.trace.edges("clk", 1))

    async def wait_done(self, n_rises):
        t0 = now_ns()
        while self.rises() < n_rises and now_ns() - t0 < 2e5:
            if (await self.win.status())["halted"]:
                return False
            await self.tb.cycles(20)
        await self.tb.cycles(30)
        return not (await self.win.status())["halted"]

    async def push(self, pairs, raw=False, gap=0):
        """Count and first pair word in back-to-back bus cycles (gap: clocks
        between them, F-2), then the rest as FIFO A has room."""
        words = pair_words(pairs)
        t0 = now_ns()
        while (await self.win.levels())["fa"] > FA_DEPTH - 2:
            assert now_ns() - t0 < 2e5, f"FIFO A not drained: core status {await self.win.status()}"
        await self.tb.bus.write(self.win.base + (FA_PUSH_TAG if raw else FA_PUSH), count_word(len(pairs)))
        if gap:
            await self.tb.cycles(gap)
        await self.tb.bus.write(self.win.base + FA_PUSH, words[0])
        for w in words[1:]:                             # as FIFO A has room; stop once the core halted
            while (await self.win.levels())["fa"] >= FA_DEPTH:
                if (await self.win.status())["halted"]:
                    return
            await self.tb.bus.write(self.win.base + FA_PUSH, w)

    async def send(self, pairs, raw=False, ack=OK, gap=0, wait=True):
        """One sequence; for a packet the target answers `ack`. A not-OK ACK:
        the program MARKs and halts; the main core soft-resets, flushes FIFO A
        and B and runs again (architecture §7.9). Returns True if it completed."""
        before = sum(len(p) if r or a == OK else 12 for p, r, a in self.seqs)
        if not raw:
            self.target.acks.append(ack)
            self.cov.hit("ack", ACK_NAME[ack])
        self.seqs.append((pairs, raw, ack))
        await self.push(pairs, raw, gap)
        if not wait:
            return True
        n = before + (len(pairs) if raw or ack == OK else 12)
        done = await self.wait_done(n)
        if ack != OK:
            assert not done and (await self.win.status())["halted"], f"SW-C7: ACK {ACK_NAME[ack]}: the program did not halt"
            await self.recover()
        return done

    async def recover(self):
        t0 = now_ns()
        while not any(t for _, t in self.fb[-2:]) and now_ns() - t0 < 1e5:
            await self.tb.cycles(10)
        assert self.fb and self.fb[-1] == (self.err_state, True), \
            f"SW-C7: FIFO B ends {self.fb[-2:]}, expected a MARK of state ERR ({self.err_state})"
        self.marks += 1
        assert self.tb.pads.level(self.clk) == 0, "SW-C7: SWCLK not low after the ERR halt"
        await self.win.ctrl(SOFT_RESET)
        await self.win.ctrl(FLUSH_A | FLUSH_B)
        await self.win.ctrl(RUN)
        st, lv = await self.win.status(), await self.win.levels()
        assert not st["halted"] and lv["fa"] == 0, f"SW-C7: after soft reset, flush and run: {st}, {lv}"

    async def end(self):
        tb, tr = self.tb, self.trace
        await tb.cycles(200)
        rises = tr.edges("clk", 1)
        errs, k, exp_fb, n_exp = [], 0, [], 0
        for pairs, raw, ack in self.seqs:
            n = len(pairs) if raw or ack == OK else 12
            r = rises[k:k + n]
            for i, (rt, (v, d)) in enumerate(zip(r, pairs[:n])):
                if d and tr.level("dio", rt) != v:
                    errs.append(f"SW-C5: SWCLK {k + i}: SWDIO {tr.level('dio', rt)}, the host queued {v}")
                    break
            words = sample_words([tr.level("dio", rt) for rt in r])
            exp_fb += [(w, False) for w in words] + ([(self.err_state, True)] if not raw and ack != OK else [])
            k += n
            n_exp += n
        if len(rises) != n_exp:
            errs.append(f"SW-C5: {len(rises)} SWCLK cycles, {n_exp} expected")
        if self.fb != exp_fb:
            i = next((i for i, (a, b) in enumerate(zip(self.fb, exp_fb)) if a != b), min(len(self.fb), len(exp_fb)))
            errs.append(f"SW-C6: FIFO B word {i}: {[(hex(w), t) for w, t in self.fb[i:i + 3]]}, "
                        f"expected {[(hex(w), t) for w, t in exp_fb[i:i + 3]]}")
        tb.log.info("%d sequences, %d SWCLK cycles, %d FIFO B words, %d MARKs; target saw %d packets",
                    len(self.seqs), len(rises), len(self.fb), self.marks, len(self.target.packets))
        assert not errs, "; ".join(errs[:3])
        await tb.finish([self.core])

    def read_value(self, seq_index):
        """The 32-bit read data of one packet, from FIFO B (samples 12-43)."""
        k = sum(len(sample_words([0] * (len(p) if r or a == OK else 12))) + (0 if r or a == OK else 1)
                for p, r, a in self.seqs[:seq_index])
        n = len(self.seqs[seq_index][0])
        words = [w for w, _ in self.fb[k:k + len(sample_words([0] * n))]]
        bits = [(w >> b) & 1 for w in words for b in range(12)][:n]
        return sum(b << i for i, b in enumerate(bits[12:44])), bits[44]


OPS = [("dp_read", 0, 1, 0), ("dp_read", 0, 1, 4), ("dp_write", 0, 0, 4), ("dp_write", 0, 0, 8),
       ("ap_read", 1, 1, 0), ("ap_read", 1, 1, 4), ("ap_write", 1, 0, 0), ("ap_write", 1, 0, 0xC)]


async def random_op(s):
    name, ap, rnw, a = random.choice(OPS)
    v = random.choice([0, 0xFFFFFFFF, random.getrandbits(32)])
    ack = random.choice([OK] * 7 + [WAIT, FAULT, NONE])
    s.cov.hit("op", name)
    if not rnw:
        s.cov.hit("data", data_bin(v, 32))
    done = await s.send(packet_pairs(ap, rnw, a, v, idle=random.choice([1, 2, 3])), ack=ack)
    if ack != OK:
        assert not done
        await s.send(packet_pairs(ap, rnw, a, v, idle=random.choice([1, 2, 3])))


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_swd(dut, prog, core):
    """Random: line reset, then 10-25 packets (DP / AP reads and writes, random
    data, 1-3 idle cycles); 30 % answered WAIT, FAULT or no target, then retried;
    target delay 0-7 clocks, random per bit (SW-C1 to SW-C7, SW-C9)."""
    s = Swd(dut, prog, core)
    await s.start(None)
    s.cov.hit("op", "line_reset")
    await s.send(line_reset(random.randint(50, 60), 2 + random.randint(0, 1)), raw=True)
    for _ in range(random.randint(10, 25)):
        await random_op(s)
    await s.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES, delay=[cocotb.Param(0, name="0"), cocotb.Param(DELAY_MAX, name="max")])
async def test_swd_directed(dut, prog, core, delay):
    """Directed: line reset; DPIDR read = 0x2BA01477 with good parity through the
    DUT; CTRL/STAT written with the data corners and read back; AP write and read;
    WAIT, FAULT and no target, each followed by the retry; target delay 0 or at
    the limit (SW-C1 to SW-C9)."""
    s = Swd(dut, prog, core)
    await s.start(delay)
    s.cov.hit("op", "line_reset")
    await s.send(line_reset(), raw=True)
    await s.send(packet_pairs(0, 1, 0))
    i_id = len(s.seqs) - 1
    s.cov.hit("op", "dp_read")
    checks = []
    for v in (0, 0xFFFFFFFF, 0x55555555, 0xAAAAAAAA, 0xDEADBEEF):
        await s.send(packet_pairs(0, 0, 4, v))
        await s.send(packet_pairs(0, 1, 4))
        checks.append((len(s.seqs) - 1, v))
        s.cov.hit("data", data_bin(v, 32))
    s.cov.hit("op", "dp_write")
    await s.send(packet_pairs(1, 0, 4, 0x12345678))
    await s.send(packet_pairs(1, 1, 4))
    checks.append((len(s.seqs) - 1, 0x12345678))
    s.cov.hit("op", "ap_write")
    s.cov.hit("op", "ap_read")
    for ack in (WAIT, FAULT, NONE):
        await s.send(packet_pairs(0, 0, 8, 0xA5A5A5A5), ack=ack)
        await s.send(packet_pairs(0, 0, 8, 0xA5A5A5A5))
    await s.end()
    v, par = s.read_value(i_id)                                     # SW-C8
    assert v == DPIDR and par == bin(v).count("1") & 1, f"SW-C8: DPIDR read through the DUT 0x{v:08X}, parity {par}"
    for i, want in checks:
        v, par = s.read_value(i)
        assert v == want and par == bin(v).count("1") & 1, f"SW-C8: read back 0x{v:08X}, expected 0x{want:08X}"
    assert [p[3] for p in s.target.packets].count(WAIT) == 1 and s.target.dp[8] == 0xA5A5A5A5, "SW-C8: target log"


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_swd_back_to_back(dut, prog, core):
    """Directed (SW-C10): packets of 48 cycles (46 + 2 idle = 6 x 8) queued back to
    back after a line reset; every SWCLK must carry the queued pairs (F-1)."""
    s = Swd(dut, prog, core)
    await s.start(0)
    await s.send(line_reset(), raw=True)
    for v in (1, 2, 3, 4):
        await s.send(packet_pairs(0, 0, 4, v), wait=False)
    await s.wait_done(sum(len(p) for p, _, _ in s.seqs))
    await s.end()


@cocotb.test()
@cocotb.parametrize(prog=PROGRAMS, core=CORES)
async def test_swd_slow_main_core(dut, prog, core):
    """Directed (SW-C11): after a line reset, DPIDR reads whose first pair word
    comes 1-20 clocks after the count (F-2)."""
    s = Swd(dut, prog, core)
    await s.start(0)
    await s.send(line_reset(), raw=True)
    for gap in (1, 2, 3, 4, 6, 10, 20):
        await s.send(packet_pairs(0, 1, 0, idle=3), gap=gap)
    await s.end()
