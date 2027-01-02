from pe import Program, Chip, PIN_NAMES

SPI_MASTER = """
.out O0 pin=uo3 mode=pp idle=0 init=AUX aux=CLK1   ; SCK = T1 wave, gated off when CNT = 0
.out O1 pin=uo4 mode=pp idle=0 init=SA             ; MOSI follows SA
.out O2 pin=uo5 mode=pp idle=1                     ; CS_n
.tmr T1 per=9 cmp=4 gate=1                         ; SCK = clk/10, 50 % duty; burst: stops when CNT hits 0
.tmr T2 per=4 oneshot=1                            ; CS_n hold time
.cnt pre=8 dec=T1P                                 ; 8 SCK periods per byte
.shf SA order=msb n=8 ev=T1P                       ; MOSI changes after SCK falls
.shf SB order=msb n=8 ev=T1C pin=ui4 stream=1      ; MISO sampled at SCK rise, auto-push
IDLE : TXNE ? LOAD : IDLE   | O2=1, SB.ARM
LOAD : -> XFER              | SA.LOAD, CNT.LDP
XFER : CNT0 ? NEXT : XFER   | O2=0, T1.GO            ; 8 SCK periods, then T1 stops itself
NEXT : TXNE ? LOAD : HOLD                           ; back-to-back bytes keep CS_n low
HOLD : T2P  ? IDLE : HOLD   | T2.GO                 ; CS_n hold
"""


class SpiSlaveMode0:
    """Mode 0 target: samples MOSI on SCK rise, changes MISO on SCK fall (and at CS fall)."""
    def __init__(self, replies):
        self.replies = list(replies)
        self.rx, self.cur, self.n, self.tx = [], 0, 0, 0
        self.miso = 1
        self.pscl, self.pcs = 0, 1
        self.violations = 0

    def step(self, sck, mosi, cs):
        if self.pcs == 1 and cs == 0:
            self.tx = self.replies.pop(0) if self.replies else 0xFF
            self.n = 0
            self.miso = (self.tx >> 7) & 1
        if cs == 0 and self.pscl == 0 and sck == 1:          # rising: sample
            self.cur = ((self.cur << 1) | mosi) & 0xFF
            self.n += 1
            if self.n == 8:
                self.rx.append(self.cur)
        if cs == 0 and self.pscl == 1 and sck == 0:          # falling: shift out
            if self.n == 8:
                self.tx = self.replies.pop(0) if self.replies else 0xFF
                self.n = 0
                self.miso = (self.tx >> 7) & 1
            else:
                self.miso = (self.tx >> (7 - self.n)) & 1
        self.pscl, self.pcs = sck, cs
        return self.miso


chip = Chip(Program(SPI_MASTER))
sc = chip.sc
tx_bytes = [0xA5, 0x3C, 0x81, 0x7E]
slave = SpiSlaveMode0([0x12, 0x34, 0x56, 0x78])
q = list(tx_bytes)
miso = 1
got, sck_w, mosi_w = [], [], []
last_mosi_change, last_rise = None, None
setup_viol = 0
for t in range(1200):
    while q and sc.push(q[0]):
        q.pop(0)
    pads = [1] * 16
    pads[PIN_NAMES.index("ui4")] = miso
    chip.step(pads)
    po = chip.pads_out()
    sck, mosi, cs = po["uo3"][0], po["uo4"][0], po["uo5"][0]
    if sck_w and sck == 1 and sck_w[-1] == 0 and cs == 0:
        if mosi_w[-1] != mosi or (last_mosi_change is not None and t - last_mosi_change < 2):
            setup_viol += 1
    if mosi_w and mosi != mosi_w[-1]:
        last_mosi_change = t
    sck_w.append(sck)
    mosi_w.append(mosi)
    miso = slave.step(sck, mosi, cs)
    w = sc.pop()
    if w:
        got.append(w[0])

rises = [t for t in range(1, len(sck_w)) if sck_w[t] and not sck_w[t - 1]]
groups = [rises[i:i + 8] for i in range(0, len(rises), 8)]
periods = sorted(set(b - a for g in groups for a, b in zip(g, g[1:])))
print("  inter-byte gap (last rise -> next first rise):", [g2[0] - g1[-1] for g1, g2 in zip(groups, groups[1:])])
print("SPI master: slave received", [hex(x) for x in slave.rx], " master FIFO B", [hex(x) for x in got])
print("  SCK periods within a byte:", periods, "clocks; SCK edges:", len(rises), "; MOSI setup violations:", setup_viol)
assert slave.rx == tx_bytes and got == [0x12, 0x34, 0x56, 0x78] and periods == [10] and setup_viol == 0
print("SPI checks passed")
