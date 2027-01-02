from pe import Program, Chip, PIN_NAMES

# FIFO A words, 12 bits, msb-first. The program drives only SCL; SDA always follows SA.
#   START + byte, pushed tagged:  [11] 1  [10] 0  [9:2] byte  [1] ACK bit to send  [0] STOP_n
#   byte only, pushed untagged:   [11:4] byte  [3] ACK bit to send  [2] STOP_n  [1:0] 11
# FIFO B word, 9 bits:            [8:1] byte seen on SDA   [0] ACK bit seen
I2C_MASTER = """
.out O0 pin=uio0 mode=od idle=1                    ; SCL: the only pin the program drives
.out O1 pin=uio1 mode=od idle=1 init=SA            ; SDA: always the shifter's current bit
.evu E0 pin=uio0 edge=rise                         ; real SCL rise
.evu E1 pin=uio0 edge=fall                         ; real SCL fall
.tmr T1 per=249                                    ; tLOW, tSU;STA, tHD;STA
.tmr T2 per=243 rst=E0                             ; tHIGH, tSU;STO, from the real rise
.cnt pre=9
.shf SA order=msb n=12 ev=E1 udf=1                 ; next SDA bit after each real SCL fall
.shf SB order=msb n=9 ev=E0 pin=uio1
IDLE : TXNE  ? CHK  : IDLE
CHK  : TXTAG ? LDS  : LDN  | SB.ARM                 ; tagged word = START first
LDS  : -> STB              | SA.LOAD, CNT.LDP       ; SA shows 1: SDA released
LDN  : -> LOW              | SA.LOAD, CNT.LDP       ; SA shows b7 while SCL is low
STB  : uio0  ? STC  : STB  | O0=1                   ; release SCL, wait until high
STC  : T1P   ? STD  : STC  | T1.GO                  ; tSU;STA
STD  : T1P   ? STE  : STD  | SA.STEP, T1.GO         ; SA shows 0: SDA falls, SCL high = START
STE  : -> LOW              | O0=0, SB.ARM           ; SCL low; its fall shifts b7 onto SDA
LOW  : T1P   ? HIGH : LOW  | T1.GO                  ; tLOW
HIGH : T2P   ? FALL : HIGH | O0=1, T2.STOP, CNT.DEC ; release SCL; tHIGH from the real rise
FALL : CNT0  ? ENDB : LOW  | O0=0                   ; SCL low; real fall shifts next bit
ENDB : T1P   ? EB3  : ENDB | SB.PUSH, T1.GO         ; SA now shows STOP_n
EB3  : SBIT  ? IDLE : STP
STP  : T2P   ? STR  : STP  | O0=1, T2.STOP          ; SDA low, release SCL; tSU;STO
STR  : -> IDLE             | SA.STEP                ; SA shows 1: SDA rises, SCL high = STOP
"""


def word(byte, start=0, ack=1, stop=0):
    """returns (data, tag) for FIFO A"""
    sn = 0 if stop else 1
    if start:
        return ((1 << 11) | (byte << 2) | (ack << 1) | sn, 1)
    return ((byte << 4) | (ack << 3) | (sn << 2) | 0b11, 0)


class I2CSlave:
    """Behavioural target at 7-bit address `addr` with a register pointer; stretches SCL after each ACK."""
    def __init__(self, addr, stretch=0):
        self.addr, self.stretch = addr, stretch
        self.mem = {0x10: 0x5A, 0x11: 0xC3}
        self.ptr = 0
        self.reset_frame()
        self.psda, self.pscl = 1, 1
        self.sda_low = self.scl_low = 0
        self.hold = 0
        self.log = []
        self.events = []
        self.violations = 0

    def reset_frame(self):
        self.state, self.bits, self.n, self.rw, self.first = "ADDR", 0, 0, 0, True

    def step(self, scl, sda):
        if self.hold:
            self.hold -= 1
            self.scl_low = 1 if self.hold else 0
        if scl and self.pscl and sda != self.psda:           # SDA moved while SCL high
            if sda == 0:
                self.events.append("S")
                self.reset_frame()
                self.sda_low = 0
            else:
                self.events.append("P")
                self.state = "IDLE"
                self.sda_low = 0
        elif scl and not self.pscl and self.state not in ("IDLE",):   # rising: sample
            if self.state in ("ADDR", "WDATA"):
                self.bits = ((self.bits << 1) | sda) & 0xFF
                self.n += 1
            elif self.state == "RDATA":
                self.n += 1
            elif self.state == "RACK":
                self.events.append("mACK" if sda == 0 else "mNACK")
                self.state = "RDATA" if sda == 0 else "IDLE"
                self.n = 0
                self.cur = self.mem.get(self.ptr, 0xEE)      # next byte for the following clock
        elif not scl and self.pscl and self.state != "IDLE":            # falling: drive
            if self.state == "ADDR" and self.n == 8:
                if (self.bits >> 1) == self.addr:
                    self.rw = self.bits & 1
                    self.sda_low = 1
                    self.state = "AACK"
                    self.events.append(f"A{'R' if self.rw else 'W'}")
                else:
                    self.state = "IDLE"
            elif self.state == "AACK":
                self.sda_low = 0
                self.n = 0
                self.hold = self.stretch
                self.scl_low = 1 if self.stretch else 0
                if self.rw:
                    self.state = "RDATA"
                    self.cur = self.mem.get(self.ptr, 0xEE)
                    self.sda_low = 1 - ((self.cur >> 7) & 1)
                else:
                    self.state = "WDATA"
                self.first = True
            elif self.state == "WDATA" and self.n == 8:
                if self.first:
                    self.ptr = self.bits
                    self.first = False
                else:
                    self.mem[self.ptr] = self.bits
                    self.log.append(self.bits)
                    self.ptr += 1
                self.sda_low = 1
                self.state = "WACK"
            elif self.state == "WACK":
                self.sda_low = 0
                self.n = 0
                self.state = "WDATA"
                self.hold = self.stretch
                self.scl_low = 1 if self.stretch else 0
            elif self.state == "RDATA":
                if self.n == 8:
                    self.sda_low = 0
                    self.state = "RACK"
                    self.ptr += 1
                else:
                    self.sda_low = 1 - ((self.cur >> (7 - self.n)) & 1)
            elif self.state == "RACK":
                pass
        if self.state == "RDATA" and self.n == 0 and not scl and self.pscl is None:
            pass
        self.psda, self.pscl = sda, scl
        return self.scl_low, self.sda_low


def run(src, words, stretch, cycles, clk_per_half):
    chip = Chip(Program(src))
    sc = chip.sc
    sl = I2CSlave(0x50, stretch)
    q = list(words)
    got = []
    scl_w, sda_w = [], []
    global drv
    drv = []
    s_scl = s_sda = 0
    for t in range(cycles):
        while q and sc.push(*q[0]):
            q.pop(0)
        po = chip.pads_out()
        m_scl_low = po["uio0"][1] == 1 and po["uio0"][0] == 0
        m_sda_low = po["uio1"][1] == 1 and po["uio1"][0] == 0
        scl = 0 if (m_scl_low or s_scl) else 1
        sda = 0 if (m_sda_low or s_sda) else 1
        s_scl, s_sda = sl.step(scl, sda)
        scl = 0 if (m_scl_low or s_scl) else 1
        sda = 0 if (m_sda_low or s_sda) else 1
        scl_w.append(scl)
        sda_w.append(sda)
        drv.append((int(m_scl_low), int(m_sda_low), scl))
        pads = [1] * 16
        pads[PIN_NAMES.index("uio0")] = scl
        pads[PIN_NAMES.index("uio1")] = sda
        chip.step(pads)
        w = sc.pop()
        if w:
            got.append(w[0])
    return sl, got, scl_w, sda_w


def phases(w, level):
    out, t = [], 0
    while t < len(w):
        if w[t] == level:
            s = t
            while t < len(w) and w[t] == level:
                t += 1
            out.append(t - s)
        t += 1
    return out


# write 0xAB, 0xCD to register 0x10; then read 2 bytes back from 0x10 with a repeated START
words = [word(0xA0, start=1), word(0x10), word(0xAB), word(0xCD, stop=1),
         word(0xA0, start=1), word(0x10), word(0xA1, start=1), word(0xFF, ack=0), word(0xFF, ack=1, stop=1)]
for stretch in (0, 700):
    sl, got, scl_w, sda_w = run(I2C_MASTER, words, stretch, 140000, 250)
    print(f"I2C master (slave stretch {stretch} clk): bus events {sl.events}")
    print("   slave wrote", [hex(x) for x in sl.log], " FIFO B (byte, ack):", [(hex(w >> 1), w & 1) for w in got])
    assert sl.events == ["S", "AW", "P", "S", "AW", "S", "AR", "mACK", "mNACK", "P"], sl.events
    assert sl.log == [0xAB, 0xCD]
    assert [w >> 1 for w in got[-2:]] == [0xAB, 0xCD]          # read back what was written
    assert [w & 1 for w in got[:4]] == [0, 0, 0, 0]              # slave ACKed every written byte
both = sum(1 for a, b in zip(drv, drv[1:]) if a[0] != b[0] and a[1] != b[1])
sda_while_high = sum(1 for a, b in zip(drv, drv[1:]) if a[1] != b[1] and b[2] == 1)
print(f"   edge audit: clocks changing SCL and SDA together = {both}; SDA moves while SCL high = {sda_while_high} (3 START + 2 STOP)")
assert both == 0 and sda_while_high == 5
hi = [p for p in phases(scl_w, 1) if p < 2000]
lo = [p for p in phases(scl_w, 0) if p < 400]
print(f"   100 kHz: SCL high {min(hi)}..{max(hi)} clk, low {min(lo)}..{max(lo)} clk  (tHIGH >= 200, tLOW >= 235 @50 MHz)")

# 400 kHz: only timer values change (tLOW 1.3 us, tHIGH 0.6 us minimum, period >= 2.5 us)
fast = I2C_MASTER.replace("per=249 ", "per=69 ").replace("per=243 rst=E0", "per=47 rst=E0")
sl, got, scl_w, sda_w = run(fast, words, 0, 40000, 70)
assert sl.events == ["S", "AW", "P", "S", "AW", "S", "AR", "mACK", "mNACK", "P"] and sl.log == [0xAB, 0xCD]
rises = [t for t in range(1, len(scl_w)) if scl_w[t] and not scl_w[t - 1]]
per = sorted(set(b - a for a, b in zip(rises, rises[1:]) if b - a < 200))
hi = [p for p in phases(scl_w, 1) if p < 200]
lo = [p for p in phases(scl_w, 0) if p < 100]
print(f"   400 kHz: SCL period {per} clk -> {50e6/max(per)/1e3:.0f}..{50e6/min(per)/1e3:.0f} kHz, high >= {min(hi)} clk, low >= {min(lo)} clk"
      f" (need tHIGH >= 30, tLOW >= 65)")
assert min(hi) >= 30 and min(lo) >= 65 and min(per) >= 125
print("I2C checks passed")
