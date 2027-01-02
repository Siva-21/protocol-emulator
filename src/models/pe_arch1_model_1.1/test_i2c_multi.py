"""Elastic program store: a 24-state multi-controller I2C program (arbitration + bus-busy wait) on sub-core 0
borrows 8 states from sub-core 1, which keeps states 8-15 and runs UART TX at the same time."""
from pe import Program, Chip, PIN_NAMES
import test_uart as tu

src = open("test_i2c.py").read()
exec(src[src.index("class I2CSlave"):src.index("def run(")])     # reuse the behavioural target

I2C_MC = """
.split 24                                          ; borrow states 16-23 from sub-core 1
.out O0 pin=uio0 mode=od idle=1                    ; SCL
.out O1 pin=uio1 mode=od idle=1 init=SA            ; SDA: always the shifter's current bit
.evu E0 pin=uio0 edge=rise                         ; real SCL rise
.evu E1 pin=uio0 edge=fall                         ; real SCL fall
.evu E2 pin=uio1 edge=rise qual=uio0:1             ; a STOP on the bus (SDA rises while SCL is high)
.tmr T1 per=249                                    ; tLOW, tSU;STA, tHD;STA
.tmr T2 per=243 rst=E0                             ; tHIGH, tSU;STO, from the real rise
.cnt pre=9
.shf SA order=msb n=12 ev=E1 udf=1
.shf SB order=msb n=9 ev=E0 pin=uio1
.disp src=FAHEAD base=12 width=2                   ; word type in bits 13:12
IDLE : TXNE ? CHK  : IDLE
CHK  : -> LDW              | DISP, SB.ARM           ; 4-way on the word type
STB  : uio0 ? STC  : STB   | O0=1                   ; release SCL, wait until high
STC  : T1P  ? STD  : STC   | T1.GO                  ; tSU;STA
LDW  : -> WLOW             | SA.LOAD, CNT.LDP       ; type 0: write byte (arbitrated)
LDS  : -> STB              | SA.LOAD, CNT.LDP       ; type 1: START + write byte
LDR  : -> RLOW             | SA.LOAD, CNT.LDP       ; type 2: read byte
LOST : -> BUSY             | ALL=IDLE, MARK         ; type 3, or arbitration lost: let go of both lines
STD  : T1P  ? STE  : STD   | SA.STEP, T1.GO         ; START
STE  : -> WLOW             | O0=0, SB.ARM
WLOW : T1P  ? WHI  : WLOW  | T1.GO                  ; transmit bit: tLOW
WHI  : T2P  ? AR1  : WHI   | O0=1, T2.STOP, CNT.DEC ; tHIGH from the real (synchronised) rise
AR1  : CNT0 ? WFAL : AR2                            ; ACK slot: not arbitrated
AR2  : SBIT ? AR3  : WFAL                           ; we drive 0: nothing to check
AR3  : uio1 ? WFAL : LOST                           ; we released SDA and it is low: arbitration lost
WFAL : CNT0 ? ENDB : WLOW  | O0=0
RLOW : T1P  ? RHI  : RLOW  | T1.GO                  ; receive bit
RHI  : T2P  ? RFAL : RHI   | O0=1, T2.STOP, CNT.DEC
RFAL : CNT0 ? ENDB : RLOW  | O0=0
ENDB : T1P  ? EB3  : ENDB  | SB.PUSH, T1.GO         ; byte + ACK to FIFO B; SA shows STOP_n
EB3  : SBIT ? IDLE : STP
STP  : T2P  ? STR  : STP   | O0=1, T2.STOP          ; tSU;STO
STR  : -> IDLE             | SA.STEP                ; STOP
BUSY : E2   ? IDLE : BUSY  | SA.STOP                ; wait for the winner's STOP before touching the bus
"""
UART_ON_SC1 = """
.base 8                                            ; sub-core 1 keeps states 8-15 in a 24/8 split
.out O0 pin=uo2 mode=pp idle=1 init=SA
.tmr T1 per=433 rld=1
.shf SA order=lsb n=10 ev=T1P stream=1 udf=1
GO  : -> RUN | T1.GO, SA.LOAD
RUN : -> RUN
"""


def w3(typ, byte, ack=1, stop=0):
    sn = 0 if stop else 1
    if typ == 1:
        body = (1 << 11) | (byte << 2) | (ack << 1) | sn
    else:
        body = (byte << 4) | (ack << 3) | (sn << 2) | 0b11
    return (typ << 12) | body


class Winner:
    """Competing controller: on the same START it sends address 0x20 (first bit 0), wins at bit 1,
    finishes its address byte with its own clock, then issues a STOP."""
    def __init__(self):
        self.st, self.pscl, self.psda, self.i, self.t = "WAIT", 1, 1, 0, 0
        self.addr = (0x20 << 1)
        self.sda_low = self.scl_low = 0

    def step(self, scl, sda):
        self.t += 1
        if self.st == "WAIT" and scl and self.pscl and self.psda and not sda:
            self.st, self.i = "ARB", 0                         # START seen: put bit 7 on SDA
            self.sda_low = 1 - ((self.addr >> 7) & 1)
        elif self.st == "ARB":
            if not scl and self.pscl:                            # SCL fell: next address bit
                self.i += 1
                self.sda_low = 1 - ((self.addr >> (7 - self.i)) & 1) if self.i < 8 else 0
            if scl and self.pscl and self.psda == sda:
                self.hi = getattr(self, "hi", 0) + 1
                if self.hi > 400:                                # the loser stopped clocking: take over
                    self.st, self.t = "OWN", 0
            else:
                self.hi = 0
        elif self.st == "OWN":
            ph = self.t // 250                                   # own clock, 250-cycle phases
            bit = self.i + ph // 2
            self.scl_low = 1 if ph % 2 == 0 and bit <= 8 else 0
            if ph % 2 == 0 and bit < 8:
                self.sda_low = 1 - ((self.addr >> (7 - bit)) & 1)
            elif bit == 8 and ph % 2 == 0:
                self.sda_low = 0                                 # release for (absent) ACK
            if bit >= 9:
                self.st, self.t = "STOP", 0
        elif self.st == "STOP":
            self.scl_low = 1 if self.t < 250 else 0
            self.sda_low = 1 if self.t < 500 else 0              # SDA low, SCL high, then SDA high = STOP
            if self.t > 600:
                self.st = "DONE"
        self.pscl, self.psda = scl, sda
        return self.scl_low, self.sda_low


chip = Chip({0: Program(I2C_MC), 1: Program(UART_ON_SC1)})
i2c, uart = chip.scs[0], chip.scs[1]
txn = [w3(1, 0xA0), w3(0, 0x10), w3(0, 0x5A), w3(0, 0xC3, stop=1)]
q = list(txn)
uq = [tu.frame_8n1(b) for b in (0x41, 0x52, 0x43)]
sl, win = I2CSlave(0x50, 300), Winner()
s_scl = s_sda = w_scl = w_sda = 0
markers, tx, lost_handled = [], [], False
for t in range(160000):
    while q and i2c.push(q[0]):
        q.pop(0)
    while uq and uart.push(uq[0]):
        uq.pop(0)
    po = chip.pads_out()
    m_scl = po["uio0"] == (0, 1)
    m_sda = po["uio1"] == (0, 1)
    scl = 0 if (m_scl or s_scl or w_scl) else 1
    sda = 0 if (m_sda or s_sda or w_sda) else 1
    s_scl, s_sda = sl.step(scl, sda)
    w_scl, w_sda = win.step(scl, sda)
    scl = 0 if (m_scl or s_scl or w_scl) else 1
    sda = 0 if (m_sda or s_sda or w_sda) else 1
    pads = [1] * 16
    pads[PIN_NAMES.index("uio0")], pads[PIN_NAMES.index("uio1")] = scl, sda
    chip.step(pads)
    tx.append(chip.pads_out()["uo2"][0])
    w = i2c.pop()
    if w and w[1]:
        markers.append(w)
        if not lost_handled:                                     # main core: flush the rest, re-queue
            i2c.flush(a=True)
            q = list(txn)
            lost_handled = True
dec, _ = tu.decode_uart(tx, 434, 8)
print(f"I2C multi-controller ({len(Program(I2C_MC).states)} states, split 24/8): bus events {sl.events}")
print(f"   arbitration-lost markers {markers}; target wrote {[hex(b) for b in sl.log]}")
print(f"   UART TX on sub-core 1 (states 8-9) meanwhile: {[hex(v) for v, s in dec]}")
assert markers == [(7, 1)] and sl.log == [0x5A, 0xC3] and [v for v, s in dec] == [0x41, 0x52, 0x43]
assert sl.events[-4:] == ["S", "AW", "P"][-3:] or sl.events[-3:] == ["S", "AW", "P"]
print("Elastic store checks passed")
