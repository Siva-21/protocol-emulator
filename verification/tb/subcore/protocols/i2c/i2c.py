"""I2C from the bus specification (NXP UM10204), not from the programs: two
open-drain lines with pull-ups, SCL and SDA; idle both high. START = SDA falls
while SCL is high, STOP = SDA rises while SCL is high; otherwise SDA changes only
while SCL is low. 9 clocks per byte: 8 data bits MSB first, then ACK (0) / NACK (1)
from the receiver. A device may hold SCL low (clock stretching); several
controllers arbitrate on SDA (who sends 1 and sees 0 has lost).

    STANDARD          Standard-mode timing limits (100 kHz), in ns
    start_word, byte_word, read_word     FIFO A words of the controller programs
    decode            Trace -> bus events [("S",), ("B", byte, ack), ("P",)] + timing
    timing_errors     check every timing limit on a Trace
    Line              one open-drain line shared by the TB devices (wired-AND)
    Target            the TB as an I2C target (a plan per transaction: ACK/NACK, read data; stretching)
    Competitor        the TB as a second controller (arbitration, busy bus)
"""

import random

import cocotb
from cocotb.triggers import Edge, First, RisingEdge

from env.trace import now_ns, wait_ns

# UM10204 table 10, Standard-mode, ns
STANDARD = dict(f_scl_khz=100, t_low=4700, t_high=4000, t_hd_sta=4000, t_su_sta=4700,
                t_su_sto=4000, t_buf=4700, t_su_dat=250, t_hd_dat=0, t_vd_dat=3450)


# --------------------------------------------------------------- FIFO A words
def start_word(byte, ack=1, stop=False, multi=False):
    """START + byte (12 bits: 1, START edge, byte, ACK bit to send, STOP_n).
    Single controller: a tagged word. Multi-controller: type 1 in bits 13:12."""
    w = 1 << 11 | (byte & 0xFF) << 2 | (ack & 1) << 1 | (0 if stop else 1)
    return w | (1 << 12 if multi else 0)


def byte_word(byte, ack=1, stop=False, read=False, multi=False):
    """Byte only (byte, ACK bit to send, STOP_n, 11). Multi-controller: type 0
    (write, arbitrated) or 2 (read)."""
    w = (byte & 0xFF) << 4 | (ack & 1) << 3 | (0 if stop else 1) << 2 | 3
    return w | ((2 if read else 0) << 12 if multi else 0)


def read_word(ack=0, stop=False, multi=False):
    """Read one byte: send 0xFF (SDA released); ack 0 = ACK, 1 = NACK (last byte)."""
    return byte_word(0xFF, ack, stop, read=True, multi=multi)


RELEASE_WORD = 3 << 12          # multi-controller: release the bus


# --------------------------------------------------------------- bus decoder
def decode(trace, scl="scl", sda="sda", t0=float("-inf"), t1=float("inf")):
    """Bus events between t0 and t1, from the resolved SCL / SDA levels:
    ("S", t) START or repeated START, ("B", byte, ack, t) a complete byte,
    ("X", bits, t) bits cut by a START / STOP, ("P", t) STOP."""
    ev = sorted([(t, "scl") for t in trace.changes(scl, t0, t1)] +
                [(t, "sda") for t in trace.changes(sda, t0, t1)])
    out, bits, busy = [], [], False
    for t, n in ev:
        if n == "sda" and trace.level(scl, t) == 1 and trace.level(scl, t + 1e-3) == 1:
            if len(bits) > 1:                                   # one SCL rise = the set-up of S / P
                out.append(("X", bits, t))
            bits = []
            rising = trace.level(sda, t + 1e-3) == 1
            out.append(("P", t) if rising else ("S", t))
            busy = not rising
        elif n == "scl" and trace.level(scl, t + 1e-3) == 1 and busy:
            bits.append(trace.level(sda, t + 1e-3))
            if len(bits) == 9:
                v = 0
                for b in bits[:8]:
                    v = v << 1 | b
                out.append(("B", v, bits[8], t))
                bits = []
    return out


def timing_errors(trace, lim=STANDARD, scl="scl", sda="sda", t0=float("-inf"), t1=float("inf")):
    """(errors, measured): every Standard-mode limit on the bus between t0 and t1.
    measured = smallest value seen for each limit, ns (None if not seen)."""
    m = {k: None for k in ("t_low", "t_high", "t_hd_sta", "t_su_sta", "t_su_sto", "t_buf",
                           "t_su_dat", "t_hd_dat", "period")}
    errs = []

    def see(k, v, t):
        m[k] = v if m[k] is None else min(m[k], v)
        lk = {"period": None}.get(k, k)
        need = 1e6 / lim["f_scl_khz"] if k == "period" else lim.get(lk)
        if need is not None and v < need - 1e-6:
            errs.append(f"{k} {v:.0f} ns < {need:.0f} ns at {t:.0f} ns")

    sc = [(t, v) for t, v in zip(trace.t[scl][1:], trace.v[scl][1:]) if t0 < t < t1]
    for (ta, va), (tb, vb) in zip(sc, sc[1:]):
        see("t_low" if va == 0 else "t_high", tb - ta, ta)
    rises = [t for t, v in sc if v == 1]
    for a, b in zip(rises, rises[1:]):
        if b - a < 2e5:                                   # inside a transfer
            see("period", b - a, a)
    last_stop = None
    for t in trace.changes(sda, t0, t1):
        if trace.level(scl, t) == 1 and trace.level(scl, t + 1e-3) == 1:
            r = max([x for x in rises if x < t] or [None], key=lambda x: x or 0)
            if trace.level(sda, t + 1e-3) == 0:            # START
                nf = [x for x, v in sc if v == 0 and x > t]
                if nf:
                    see("t_hd_sta", nf[0] - t, t)
                if r is not None and (last_stop is None or r > last_stop):
                    see("t_su_sta", t - r, t)              # repeated START
                if last_stop is not None:
                    see("t_buf", t - last_stop, t)
            else:                                          # STOP
                if r is not None:
                    see("t_su_sto", t - r, t)
                last_stop = t
        else:                                              # data change while SCL low
            f = [x for x, v in sc if v == 0 and x <= t]
            nr = [x for x in rises if x > t]
            if f:
                see("t_hd_dat", t - f[-1], t)
            if nr:
                see("t_su_dat", nr[0] - t, t)
    return errs, m


# --------------------------------------------------------------- TB devices
class Line:
    """One open-drain bus line shared by several TB devices: low while any of
    them pulls it low (wired-AND with the DUT and the pull-up in tb_subcore)."""

    def __init__(self, pads, pad):
        self.pads, self.pad, self.pulls = pads, pad, set()
        pads.drive(pad, 1, open_drain=True)

    def set(self, dev, v):
        (self.pulls.discard if v else self.pulls.add)(dev)
        self.pads.drive(self.pad, 0 if self.pulls else 1, open_drain=True)


class Target:
    """The TB as an I2C target. It follows one plan per transaction (taken from
    `plans` at each START): addr_ack (ACK its address byte), nack_at (NACK this
    written byte and ignore the rest), read (the bytes it sends). It may stretch
    SCL after any SCL fall while addressed (stretch() -> ns, 0 = none). Its SDA
    changes hold_ns after an SCL fall; read data is valid tvd_ns after it.
    Logs: `written` (bytes received, per addressed write), `stretched`."""

    def __init__(self, scl_line, sda_line, scl, sda, stretch=None, hold_ns=300, tvd_ns=1000):
        self.scl_line, self.sda_line, self.scl, self.sda = scl_line, sda_line, scl, sda
        self.plans = []
        self.stretch = stretch or (lambda: 0)
        self.hold_ns, self.tvd_ns = hold_ns, tvd_ns
        self.written, self.stretched = [], 0
        self.mode, self.k, self.cur, self.nbyte = "idle", 0, 0, 0
        self._last = (1, 1)

    def _sda(self, v, delay):
        async def go():
            await wait_ns(delay() if callable(delay) else delay)
            self.sda_line.set(self, v)
        cocotb.start_soon(go())

    def _hold_scl(self, ns):
        async def go():
            self.scl_line.set(self, 0)
            self.stretched += 1
            await wait_ns(ns)
            self.scl_line.set(self, 1)
        cocotb.start_soon(go())

    async def run(self):
        while True:
            await First(Edge(self.scl), Edge(self.sda))
            scl, sda = int(self.scl.value), int(self.sda.value)
            lscl, lsda = self._last
            if scl == 1 and lscl == 1 and sda != lsda:                # START / STOP
                self.sda_line.set(self, 1)
                if sda == 0:
                    self.plan = self.plans.pop(0) if self.plans else dict(addr_ack=True)
                    self.mode, self.k, self.cur = "addr", -1, 0     # the next SCL fall ends the START
                else:
                    self.mode = "idle"
            elif scl == 1 and lscl == 0:
                if self.mode in ("addr", "write") and 0 <= self.k < 8:
                    self.cur = self.cur << 1 | sda
                elif self.mode == "read" and self.k == 8:
                    self.master_ack = sda
            elif scl == 0 and lscl == 1:
                s = self.stretch() if self.mode != "idle" else 0
                if s:
                    self._hold_scl(s)
                self._fall()
            self._last = (scl, sda)

    def _fall(self):
        """After the SCL fall that ends bit k of the current byte."""
        k, h = self.k, self.hold_ns
        if k == -1:
            self.k = 0
            return
        if self.mode in ("addr", "write"):
            if k == 7:                                              # drive ACK / NACK
                byte = self.cur & 0xFF
                if self.mode == "addr":
                    ok = self.plan.get("addr_ack", True)
                    self.rw = byte & 1
                    if ok and not self.rw:
                        self.written.append([])
                else:
                    ok = self.nbyte != self.plan.get("nack_at")
                    self.written[-1].append(byte)
                    self.nbyte += 1
                self.acked = ok
                if ok:
                    self._sda(0, h)
            elif k == 8:
                if self.mode == "addr" and self.acked and self.rw:
                    self.mode, self.nbyte = "read", 0
                    self._next_read()                               # the first read bit replaces the ACK
                else:
                    self._sda(1, h)                                 # release after the ACK
                if self.mode == "addr":
                    self.mode = "write" if self.acked else "idle"
                    self.nbyte = 0
                elif not self.acked:
                    self.mode = "idle"
                self.cur = 0
        elif self.mode == "read":
            if k < 7:
                self._sda((self.byte >> (6 - k)) & 1, self.tvd_ns)
            elif k == 7:
                self._sda(1, h)                                     # release for the controller's ACK
            elif getattr(self, "master_ack", 1) == 0:
                self._next_read()
            else:
                self.mode = "idle"
        self.k = (k + 1) % 9

    def _next_read(self):
        rd = self.plan.get("read", [])
        self.byte = rd[self.nbyte] if self.nbyte < len(rd) else 0xFF
        self.nbyte += 1
        self._sda((self.byte >> 7) & 1, self.tvd_ns)


class Competitor:
    """The TB as a second controller on the same bus, with its own SCL timing
    (wired-AND clock synchronisation, as UM10204 §3.1.7). transfer() sends
    START, bytes (MSB first, releasing SDA for the target's ACK), STOP; it checks
    arbitration on every bit it releases and returns the bit index it lost at,
    or None if it won."""

    def __init__(self, scl_line, sda_line, scl, sda, t_low=5000, t_high=4900):
        self.lines = {"scl": scl_line, "sda": sda_line}
        self.scl, self.sda = scl, sda
        self.t_low, self.t_high = t_low, t_high

    def _drive(self, line, v):
        self.lines[line].set(self, v)

    async def _scl_high(self):
        self._drive("scl", 1)
        if int(self.scl.value) == 0:
            await RisingEdge(self.scl)                      # someone holds SCL low

    async def transfer(self, data, start_now=False, stop=True):
        """start_now: the START is made at once (the bus must look idle); else
        the competitor waits for another controller's START and makes its START
        in the same window (simultaneous start, arbitration follows)."""
        if not start_now:
            while True:
                await Edge(self.sda)
                if int(self.sda.value) == 0 and int(self.scl.value) == 1:
                    break
        self._drive("sda", 0)                         # START (or join it)
        await wait_ns(4500 if start_now else 4000)
        lost = None
        bits = [(b >> (7 - i)) & 1 for b in data for i in range(8)]
        n = 0
        for byte_i in range(len(data)):
            for i in range(9):
                self._drive("scl", 0)
                await wait_ns(300)
                v = bits[n] if i < 8 else 1
                self._drive("sda", v if lost is None else 1)
                await wait_ns(self.t_low - 300)
                await self._scl_high()
                if i < 8:
                    if lost is None and v == 1 and int(self.sda.value) == 0:
                        lost = n                             # lost arbitration: let go
                        self._drive("sda", 1)
                        self._drive("scl", 1)
                        return lost
                    n += 1
                await wait_ns(self.t_high)
        self._drive("scl", 0)
        await wait_ns(300)
        self._drive("sda", 0 if stop else 1)
        await wait_ns(self.t_low - 300)
        await self._scl_high()
        await wait_ns(self.t_high)
        if stop:
            self._drive("sda", 1)                     # STOP
        return None
