"""JTAG from IEEE 1149.1, not from the program: TCK idles low; the TAP samples TMS
and TDI on the TCK rise and changes TDO on the TCK fall; the host samples TDO on
the rise. TMS walks the 16-state TAP controller; data is shifted LSB first.

    count_word, pair_words    FIFO A words of jtag.s (a TCK count, then 8 pairs / word)
    tdo_words                 the FIFO B words of one sequence (8 TDO bits / word, LSB first)
    Path                      builds TMS/TDI sequences (reset, Shift-IR, Shift-DR, idle)
    decode                    Trace -> per TCK burst: (TMS, TDI) at every TCK rise + edge times
    Tap                       the TB as a TAP: IR, IDCODE, BYPASS, a 32-bit data register
"""

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge

from env.trace import wait_ns

# ------------------------------------------------------------------ TAP states
(TLR, RTI, SEL_DR, CAP_DR, SH_DR, EX1_DR, PAUSE_DR, EX2_DR, UPD_DR,
 SEL_IR, CAP_IR, SH_IR, EX1_IR, PAUSE_IR, EX2_IR, UPD_IR) = range(16)
NAMES = ["Test-Logic-Reset", "Run-Test/Idle", "Select-DR", "Capture-DR", "Shift-DR", "Exit1-DR",
         "Pause-DR", "Exit2-DR", "Update-DR", "Select-IR", "Capture-IR", "Shift-IR", "Exit1-IR",
         "Pause-IR", "Exit2-IR", "Update-IR"]
NEXT = {  # state: (next if TMS = 0, next if TMS = 1), IEEE 1149.1 figure 6-1
    TLR: (RTI, TLR), RTI: (RTI, SEL_DR), SEL_DR: (CAP_DR, SEL_IR), CAP_DR: (SH_DR, EX1_DR),
    SH_DR: (SH_DR, EX1_DR), EX1_DR: (PAUSE_DR, UPD_DR), PAUSE_DR: (PAUSE_DR, EX2_DR),
    EX2_DR: (SH_DR, UPD_DR), UPD_DR: (RTI, SEL_DR), SEL_IR: (CAP_IR, TLR), CAP_IR: (SH_IR, EX1_IR),
    SH_IR: (SH_IR, EX1_IR), EX1_IR: (PAUSE_IR, UPD_IR), PAUSE_IR: (PAUSE_IR, EX2_IR),
    EX2_IR: (SH_IR, UPD_IR), UPD_IR: (RTI, SEL_DR),
}

IRLEN = 4
IR_IDCODE, IR_DATA, IR_BYPASS = 0b1110, 0b1000, 0b1111
IDCODE = 0x4BA00477                     # the architecture model's value


# ------------------------------------------------------------------ FIFO A / B words
def count_word(n):
    return n & 0xFFFF


def pair_words(pairs):
    """[(tms, tdi), ...] -> 16-bit words, 8 pairs each, first pair in bits 1:0
    (TMS = lane 0 = bit 2k, TDI = lane 1 = bit 2k + 1)."""
    out = []
    for i in range(0, len(pairs), 8):
        w = 0
        for k, (tms, tdi) in enumerate(pairs[i:i + 8]):
            w |= (tms & 1) << (2 * k) | (tdi & 1) << (2 * k + 1)
        out.append(w)
    return out


def tdo_words(bits):
    """TDO bits of one sequence -> FIFO B words: 8 per word, first bit in bit 0;
    the last, partial word right-aligned (first of its bits in bit 0)."""
    out = []
    for i in range(0, len(bits), 8):
        w = 0
        for k, b in enumerate(bits[i:i + 8]):
            w |= (b & 1) << k
        out.append(w)
    return out


class Path:
    """TMS / TDI pairs for the usual moves (from the state given in each method)."""

    def __init__(self):
        self.pairs = []

    def reset(self):                                  # any state -> Test-Logic-Reset -> RTI
        self.pairs += [(1, 0)] * 5 + [(0, 0)]
        return self

    def idle(self, n):                                # stay in RTI
        self.pairs += [(0, 0)] * n
        return self

    def _shift(self, value, n):                       # in Shift-x: n bits, the last with TMS 1
        for i in range(n):
            self.pairs.append((1 if i == n - 1 else 0, (value >> i) & 1))
        self.pairs += [(1, 0), (0, 0)]                # Exit1 -> Update -> RTI

    def ir(self, value, n=IRLEN):                     # RTI -> Shift-IR -> ... -> RTI
        self.pairs += [(1, 0), (1, 0), (0, 0), (0, 0)]
        self._shift(value, n)
        return self

    def dr(self, value, n):                           # RTI -> Shift-DR -> ... -> RTI
        self.pairs += [(1, 0), (0, 0), (0, 0)]
        self._shift(value, n)
        return self


# ------------------------------------------------------------------ bus decoder
def decode(trace, tck="tck", tms="tms", tdi="tdi", tdo="tdo"):
    """TCK bursts (a gap of more than 4 TCK periods ends one): per burst the
    rise and fall times and (TMS, TDI, TDO) at every rise."""
    rises = trace.edges(tck, 1)
    falls = trace.edges(tck, 0)
    bursts, cur = [], []
    for r in rises:
        if cur and r - cur[-1] > 4 * (cur[-1] - cur[-2] if len(cur) > 1 else 200):
            bursts.append(cur)
            cur = []
        cur.append(r)
    if cur:
        bursts.append(cur)
    out = []
    for b in bursts:
        fl = [f for f in falls if b[0] < f <= b[-1] + 1000]
        out.append(dict(rises=b, falls=fl,
                        pairs=[(trace.level(tms, r), trace.level(tdi, r)) for r in b],
                        tdo=[trace.level(tdo, r) for r in b]))
    return out


# ------------------------------------------------------------------ TB TAP
class Tap:
    """The TB as a JTAG TAP (IEEE 1149.1): on each TCK rise it samples TMS / TDI,
    captures / shifts / updates and moves state; TDO = shift register bit 0 in
    Shift-IR / Shift-DR (else 1, as a pulled-up released TDO), changed `delay_ns`
    after the TCK fall. Logs: `states` (state at each rise), `tdo_at_rise`,
    `ir_updates`, `dr_updates`."""

    def __init__(self, pads, tdo_pad, tck, tms, tdi, delay_ns=0):
        self.pads, self.tdo_pad, self.tck, self.tms, self.tdi = pads, tdo_pad, tck, tms, tdi
        self.delay_ns = delay_ns
        self.state, self.ir, self.sr, self.n = TLR, IR_IDCODE, 0, 0
        self.data = 0x12345678
        self.states, self.tdo_at_rise, self.ir_updates, self.dr_updates = [], [], [], []
        self.tdo = 1
        pads.drive(tdo_pad, 1)

    def _dr_len(self):
        return {IR_IDCODE: 32, IR_DATA: 32}.get(self.ir, 1)

    async def run(self):
        while True:
            await RisingEdge(self.tck)
            tms, tdi = int(self.tms.value), int(self.tdi.value)
            self.states.append(self.state)
            self.tdo_at_rise.append(self.tdo)
            s = self.state
            if s == CAP_IR:
                self.sr, self.n = 0b0001, IRLEN
            elif s == CAP_DR:
                self.sr = {IR_IDCODE: IDCODE, IR_DATA: self.data}.get(self.ir, 0)
                self.n = self._dr_len()
            elif s in (SH_IR, SH_DR):
                self.sr = (self.sr >> 1) | (tdi << (self.n - 1))
            elif s == UPD_IR:
                self.ir = self.sr & ((1 << IRLEN) - 1)
                self.ir_updates.append(self.ir)
            elif s == UPD_DR and self.ir == IR_DATA:
                self.data = self.sr
                self.dr_updates.append(self.sr)
            self.state = NEXT[s][tms]
            if self.state == TLR:
                self.ir = IR_IDCODE
            await FallingEdge(self.tck)
            v = self.sr & 1 if self.state in (SH_IR, SH_DR) else 1
            if v != self.tdo:
                await wait_ns(self.delay_ns() if callable(self.delay_ns) else self.delay_ns)
                self.tdo = v
                self.pads.drive(self.tdo_pad, v)
