"""SWD host: SWDIO is a (value, drive-enable) lane pair, so turnarounds are data;
a 4-way DISP on the ACK bits decides OK / WAIT / FAULT / no target within one SWCLK period."""
from pe import Program, Chip, PIN_NAMES

SWD = """
.out O0 pin=uio2 mode=pp idle=0 init=AUX aux=CLK1        ; SWCLK = T1 wave
.out O1 pin=uio3 mode=pp idle=0 init=SA lane=0 oe=lane    ; SWDIO: value = lane 0, drive-enable = lane 1
.tmr T1 per=9 cmp=4 gate=1                               ; SWCLK = clk/10; stops when the count runs out
.cnt dec=T1P                                             ; SWCLK cycles per packet, from FIFO A
.shf SA order=lsb n=16 lanes=2 ev=T1P stream=1 udf=hold  ; one (value, drive) pair per cycle, after SWCLK falls
.shf SB order=lsb n=12 ev=T1C pin=uio3 stream=1          ; SWDIO at SWCLK rise; word 0 = request, trn, ACK
.disp src=FBNEW base=9 width=2                           ; {ACK1, ACK0}: 00 FAULT, 01 OK, 10 WAIT, 11 none
IDLE : TXNE  ? CW   : IDLE
CW   : TXTAG ? RAW  : PKT   | SB.ARM                     ; tagged count = raw sequence (line reset, idle)
RAW  : -> RGO              | CNT.LDF
RGO  : -> RUN              | SA.LOAD, T1.GO
AFLT : -> ERR                                             ; slot 0: FAULT
AOK  : -> RUN                                             ; slot 1: OK, the data phase streams on
AWT  : -> ERR                                             ; slot 2: WAIT
ANON : -> ERR                                             ; slot 3: no target
RUN  : CNT0  ? FIN  : RUN
FIN  : -> IDLE             | SB.PUSH                     ; partial last word, if any
PKT  : -> PGO              | CNT.LDF
PGO  : -> HDR              | SA.LOAD, T1.GO
HDR  : SBD   ? ACK  : HDR                                 ; 12 bits in: request echo, trn, ACK
ACK  : -> AFLT             | DISP                        ; 4-way branch on the ACK bits
ERR  : -> STOP             | T1.STOP, MARK               ; stop SWCLK; tagged marker follows the ACK word
STOP : -> IDLE             | HALT                        ; main core soft-resets (flushes FIFOs) and retries
"""


class SWDTarget:
    def __init__(self, regs, waits=0):
        self.regs, self.waits = dict(regs), waits
        self.st, self.k, self.ones, self.pclk = "LOCK", 0, 0, 0
        self.drive = None            # None = released, else 0/1
        self.req = 0
        self.log = []

    def step(self, clk, line):
        if clk and not self.pclk:                                   # rising: sample
            self.ones = self.ones + 1 if line else 0
            if self.st == "LOCK":
                if self.ones >= 50:
                    self.st = "RST"
            elif self.st in ("RST", "IDLE"):
                if self.st == "RST" and not line:
                    self.st = "IDLE"
                elif self.st == "IDLE" and line:
                    self.st, self.k, self.req = "REQ", 1, 1
            else:
                self.k += 1
                k = self.k
                if self.st == "REQ":
                    self.req |= line << (k - 1)
                    if k == 8:
                        b = [(self.req >> i) & 1 for i in range(8)]
                        ok = b[0] == 1 and b[6] == 0 and b[7] == 1 and (b[1] ^ b[2] ^ b[3] ^ b[4]) == b[5]
                        if not ok:
                            self.st = "LOCK"
                        else:
                            self.ap, self.rnw, self.addr = b[1], b[2], (b[3] << 2) | (b[4] << 3)
                            self.ack = 0b010 if self.waits else 0b001
                            self.waits = max(0, self.waits - 1)
                            self.st, self.data = "ACK", self.regs.get(self.addr, 0) if self.rnw else 0
                elif self.st == "WDATA":
                    if 14 <= k <= 45:
                        self.data |= line << (k - 14)
                    if k == 46:
                        par = bin(self.data).count("1") & 1
                        self.log.append(("W", self.addr, self.data, par == line))
                        self.regs[self.addr] = self.data
                        self.st = "IDLE"
                elif self.st in ("RDATA", "ACK") and k == 46 or self.st == "DONE" and k >= 13:
                    self.st = "IDLE"
        if not clk and self.pclk and self.st in ("ACK", "RDATA", "WDATA", "DONE"):   # falling: drive
            k = self.k
            if k in (9, 10, 11):
                self.drive = (self.ack >> (k - 9)) & 1
            elif k == 12:
                if self.ack == 0b001 and self.rnw:
                    self.st, self.drive = "RDATA", self.data & 1
                else:
                    self.drive = None
                    self.st = "WDATA" if self.ack == 0b001 else "DONE"
                    if self.ack != 0b001:
                        self.log.append(("WAIT", self.addr))
            elif self.st == "RDATA" and 13 <= k <= 43:
                self.drive = (self.data >> (k - 12)) & 1
            elif self.st == "RDATA" and k == 44:
                self.drive = bin(self.data).count("1") & 1
                self.log.append(("R", self.addr, self.data))
            elif k >= 45:
                self.drive = None
        self.pclk = clk
        return self.drive


def request(ap, rnw, addr):
    a2, a3 = (addr >> 2) & 1, (addr >> 3) & 1
    return [1, ap, rnw, a2, a3, ap ^ rnw ^ a2 ^ a3, 0, 1]


def packet(ap, rnw, addr, wdata=None, idle=2):
    cyc = [(b, 1) for b in request(ap, rnw, addr)]            # (value, drive)
    if rnw:
        cyc += [(0, 0)] * 38                                   # trn, ACK, 32 data, parity, trn: target's
    else:
        par = bin(wdata).count("1") & 1
        cyc += [(0, 0)] * 5 + [((wdata >> i) & 1, 1) for i in range(32)] + [(par, 1)]
    return cyc + [(0, 1)] * idle


def raw(cycles):
    return cycles


def words_for(cyc, tagged):
    out = [(len(cyc), int(tagged))]
    for k in range(0, len(cyc), 8):
        w = 0
        for j, (v, oe) in enumerate(cyc[k:k + 8]):
            w |= (v | (oe << 1)) << (2 * j)
        out.append((w, 0))
    return out


DPIDR = 0x2BA01477
chip = Chip(Program(SWD))
sc = chip.sc
tgt = SWDTarget({0x0: DPIDR, 0x4: 0xF0000040}, waits=0)
plan = [("raw", [(1, 1)] * 52 + [(0, 1)] * 4), ("pkt", packet(0, 1, 0x0)), ("pkt", packet(0, 0, 0x8, 0x000000F0)),
        ("arm_wait", None), ("pkt", packet(0, 1, 0x4)), ("pkt", packet(0, 1, 0x4))]
queue = []
results, words_b, contention, halts = [], [], 0, 0
line = 1
for kind, cyc in plan:
    if kind == "arm_wait":
        queue.append(("arm_wait", None))
    else:
        queue += [("w", w) for w in words_for(cyc, kind == "raw")]
        queue.append(("end", kind))
pending = list(queue)
t = 0
cur_bits = []
while t < 40000 and (pending or not sc.halted):
    # host side: feed FIFO A, react to HALT like the main core would
    while pending and pending[0][0] == "w" and sc.push(*pending[0][1]):
        pending.pop(0)
    while pending and pending[0][0] in ("end", "arm_wait") and not sc.fa and sc.state == 0 and not sc.halted:
        if pending[0][0] == "arm_wait":
            tgt.waits = 1
        pending.pop(0)
    if sc.halted:                                   # WAIT: soft reset, then a turnaround + idle, then retry
        halts += 1
        sc.soft_reset()
        retry = words_for([(0, 0)] + [(0, 1)] * 2, True) + words_for(packet(0, 1, 0x4), False)
        pending = [("w", w) for w in retry] + [("end", "pkt")] + [p for p in pending if p[0] != "w" or True][0:0] + pending
        pending = [p for p in pending]
    po = chip.pads_out()
    clk = po["uio2"][0]
    hv, hoe = po["uio3"]
    td = tgt.step(clk, line)
    if hoe and td is not None:
        contention += 1
    line = hv if hoe else (td if td is not None else 1)       # pull-up
    pads = [1] * 16
    pads[PIN_NAMES.index("uio3")] = line
    pads[PIN_NAMES.index("uio2")] = clk
    chip.step(pads)
    w = sc.pop()
    if w:
        words_b.append(w)
    t += 1
print("SWD target log:", [(e[0], hex(e[1])) + tuple(hex(x) if isinstance(x, int) else x for x in e[2:]) for e in tgt.log])
print(f"   host halts on WAIT: {halts}; bus contention cycles: {contention}; tagged markers: "
      f"{[w for w in words_b if w[1]]}; program states: {len(Program(SWD).states)}")
# decode the read data seen by the host (FIFO B words, 12 bits each, LSB first) for the 2 OK reads
reads = [e for e in tgt.log if e[0] == "R"]
assert ("R", 0x0, DPIDR) in reads and ("W", 0x8, 0xF0, True) in tgt.log and ("WAIT", 0x4) in tgt.log
assert halts == 1 and contention == 0 and reads[-1] == ("R", 0x4, 0xF0000040)
# host-side decode: raw sequence = 56 bits (4 words + 8-bit partial), each packet = 48 bits (4 words)
data_words = [w for w, tag in words_b if not tag]
def bits_of(ws, widths):
    out = []
    for w, n in zip(ws, widths):
        out += [(w >> i) & 1 for i in range(n)]
    return out
pk = bits_of(data_words[5:9], [12] * 4)
rd = sum(b << i for i, b in enumerate(pk[12:44]))
ack = pk[9] | (pk[10] << 1) | (pk[11] << 2)
print(f"   host decoded DPIDR read: ACK {ack:03b}, data {rd:#010x}, parity ok {pk[44] == (bin(rd).count('1') & 1)}")
assert ack == 0b001 and rd == DPIDR and pk[44] == (bin(rd).count("1") & 1)
print("SWD checks passed")
