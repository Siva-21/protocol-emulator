"""JTAG (TMS/TDI as two shifter lanes) and USB low-speed transmit (D+/D- as two lanes, J/K/SE0 as data)."""
from pe import Program, Chip, PIN_NAMES

# ---------------------------------------------------------------- JTAG: TAP navigation and shifting are data
JTAG = """
.out O0 pin=uo2 mode=pp idle=1 init=SA            ; TMS = SA lane 0
.out O1 pin=uo3 mode=pp idle=0 init=SA            ; TDI = SA lane 1
.out O2 pin=uo4 mode=pp idle=0 init=AUX aux=CLK1  ; TCK = T1 wave
.tmr T1 per=9 cmp=4 gate=1                        ; TCK = clk/10, stops when the TCK count runs out
.cnt dec=T1P                                      ; TCK count comes from FIFO A
.shf SA order=lsb n=16 lanes=2 ev=T1P stream=1 udf=hold  ; 8 (TMS, TDI) pairs per word, change after TCK falls
.shf SB order=lsb n=8 ev=T1C pin=ui5 stream=1     ; TDO sampled at TCK rise
IDLE : TXNE ? CNTW : IDLE
CNTW : -> GO               | CNT.LDF, SB.ARM      ; first word: number of TCK cycles
GO   : -> RUN              | SA.LOAD, T1.GO
RUN  : CNT0 ? FIN  : RUN
FIN  : -> IDLE             | SB.PUSH              ; flush the partial TDO word
"""
NXT = {"TLR": ("RTI", "TLR"), "RTI": ("RTI", "SDS"), "SDS": ("CDR", "SIS"), "CDR": ("SDR", "E1D"),
       "SDR": ("SDR", "E1D"), "E1D": ("PDR", "UDR"), "PDR": ("PDR", "E2D"), "E2D": ("SDR", "UDR"),
       "UDR": ("RTI", "SDS"), "SIS": ("CIR", "TLR"), "CIR": ("SIR", "E1I"), "SIR": ("SIR", "E1I"),
       "E1I": ("PIR", "UIR"), "PIR": ("PIR", "E2I"), "E2I": ("SIR", "UIR"), "UIR": ("RTI", "SDS")}


class TAP:
    def __init__(s):
        s.st, s.dr, s.tdo, s.pt, s.trace = "TLR", 0, 0, 0, []

    def step(s, tck, tms, tdi):
        if tck and not s.pt:
            if s.st == "CDR":
                s.dr = 0x4BA00477                               # IDCODE captured
            if s.st == "SDR":
                s.dr = (s.dr >> 1) | (tdi << 31)
            s.st = NXT[s.st][tms]
            s.trace.append(s.st)
        if not tck and s.pt:
            s.tdo = s.dr & 1 if s.st == "SDR" else 0
        s.pt = tck
        return s.tdo


seq = [(1, 0)] * 5 + [(0, 0), (1, 0), (0, 0), (0, 0)] \
    + [(0, (0xDEADBEEF >> i) & 1) for i in range(31)] + [(1, (0xDEADBEEF >> 31) & 1)] + [(1, 0), (0, 0)]
words = [len(seq)]
for k in range(0, len(seq), 8):
    w = 0
    for j, (tms, tdi) in enumerate(seq[k:k + 8]):
        w |= (tms | (tdi << 1)) << (2 * j)
    words.append(w)
chip = Chip(Program(JTAG))
sc, tap, q, tdo, got = chip.sc, TAP(), list(words), 1, []
for t in range(len(seq) * 10 + 300):
    while q and sc.push(q[0]):
        q.pop(0)
    pads = [1] * 16
    pads[PIN_NAMES.index("ui5")] = tdo
    chip.step(pads)
    po = chip.pads_out()
    tdo = tap.step(po["uo4"][0], po["uo2"][0], po["uo3"][0])
    w = sc.pop()
    if w:
        got.append(w[0])
bits = [(w >> i) & 1 for w in got for i in range(8)]
cap = sum(b << i for i, b in enumerate(bits[9:41]))
print(f"JTAG ({len(Program(JTAG).states)} states): path {' > '.join(tap.trace[4:9])} ... {' > '.join(tap.trace[-3:])}; "
      f"IDCODE {cap:#010x}; DR written {tap.dr:#010x}")
assert cap == 0x4BA00477 and tap.dr == 0xDEADBEEF and tap.trace[-1] == "RTI"

# ---------------------------------------------------------------- USB low-speed transmit
USB = """
.out O0 pin=uio0 mode=pp idle=0 init=Z            ; D+
.out O1 pin=uio1 mode=pp idle=1 init=Z            ; D-
.tmr T1 per=31 rld=1                              ; 32 clk/bit (1.5 Mb/s at a 48 MHz clock)
.shf SA order=lsb n=16 lanes=2 ev=T1P stream=1 udf=hold   ; symbols run out -> last symbol (J) holds
IDLE : TXNE ? GO   : IDLE  | ALL=Z                ; bus released
GO   : -> DRV              | SA.LOAD, T1.GO        ; first symbol valid before the pins look at it
DRV  : SAD  ? REL  : DRV   | LANES=SA             ; D+, D- follow the two lanes from the same clock
REL  : T1P  ? IDLE : REL                          ; J held for the rest of its bit, then release
"""
J, K, SE0 = (0, 1), (1, 0), (0, 0)
sym = [K, J, K, J, K, J, K, K] + [K, K, J, J, K, J, J, J] + [SE0, SE0, J]
while len(sym) % 8:
    sym.append(J)
words = []
for k in range(0, len(sym), 8):
    w = 0
    for j, (dp, dm) in enumerate(sym[k:k + 8]):
        w |= (dp | (dm << 1)) << (2 * j)
    words.append(w)
chip = Chip(Program(USB))
sc, q, wave = chip.sc, list(words), []
for t in range(32 * 30):
    while q and sc.push(q[0]):
        q.pop(0)
    chip.step([1] * 16)
    po = chip.pads_out()
    wave.append((po["uio0"][0], po["uio1"][0]) if po["uio0"][1] else None)
d = [w for w in wave if w is not None]
runs, cur, n = [], None, 0
for w in d:
    if w == cur:
        n += 1
    else:
        if cur is not None:
            runs.append((cur, n))
        cur, n = w, 1
runs.append((cur, n))
name = {J: "J", K: "K", SE0: "SE0", (1, 1): "SE1"}
print("USB-LS TX:", " ".join(f"{name[s]}:{n}" for s, n in runs), "(clocks; 32 = 1 bit)")
assert all(w != (1, 1) for w in d), "SE1 seen"
assert runs[0] == (K, 32) and (SE0, 64) in runs and runs[-1][0] == J and runs[-1][1] >= 32
print("JTAG and USB checks passed")
