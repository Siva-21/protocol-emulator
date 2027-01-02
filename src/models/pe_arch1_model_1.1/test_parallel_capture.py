"""8080-style 8-bit parallel write (SA taps + pin patterns), NEC IR receive (CAP + OR-wait),
quadrature decode (up/down counter)."""
from pe import Program, Chip, PIN_NAMES

# ---------------------------------------------------------------- 8080 parallel write: data on 8 SA taps
LCD = """
.out O0 pin=uo2 mode=pp idle=1                     ; WR_n
.out O1 pin=uo3 mode=pp idle=1                     ; D/C_n  (0 = command)
.out O2 pin=uo4 mode=pp idle=1                     ; CS_n
.out O5 mode=pp idle=0                             ; no pad: its drive-enable is the data bus direction
.tap pins=uio0:8                                   ; uio0..7 <- SA lanes 0..7 (sub-core 0)
.tmr T1 per=4                                      ; 5-clock WR_n low and high phases (100 ns)
.shf SA order=lsb n=8 lanes=8 ev=T1P udf=hold      ; one byte = one 8-lane group
.pat P1 O1=0 O2=0                                  ; command phase: D/C_n and CS_n low in one clock
.pat P2 O1=1 O2=0                                  ; data phase
.pat P3 O1=1 O2=1                                  ; deselect
IDLE : TXNE  ? CHK  : IDLE
CHK  : TXTAG ? CMD  : DAT                          ; tagged word = command byte
CMD  : -> WRL              | PAT1, SA.LOAD
DAT  : -> WRL              | PAT2, SA.LOAD
WRL  : T1P   ? WRH  : WRL  | O0=0, T1.GO           ; WR_n low; data already on the bus
WRH  : T1P   ? NXT  : WRH  | O0=1, T1.GO           ; WR_n rising edge latches the byte
NXT  : TXNE  ? CHK  : END
END  : -> IDLE             | PAT3
"""
chip = Chip(Program(LCD))
sc = chip.sc
stream = [(0x2A, 1), (0x00, 0), (0x10, 0), (0x2C, 1), (0xF8, 0), (0x1F, 0)]
q = list(stream)
latched, prev, same_clk, both_changes = [], None, 0, 0
for t in range(800):
    while q and sc.push(*q[0]):
        q.pop(0)
    chip.step([1] * 16)
    po = chip.pads_out()
    wr, dc, cs = po["uo2"][0], po["uo3"][0], po["uo4"][0]
    bus = sum(po[f"uio{i}"][0] << i for i in range(8))
    oe = all(po[f"uio{i}"][1] for i in range(8))
    if prev:
        if prev[0] == 0 and wr == 1 and cs == 0:                 # WR_n rising edge: the display latches
            latched.append((bus if oe else None, "D" if prev[1] else "C"))
        if prev[1] != dc and prev[2] != cs:
            both_changes += 1
    prev = (wr, dc, cs)
exp = [(0x2A, "C"), (0x00, "D"), (0x10, "D"), (0x2C, "C"), (0xF8, "D"), (0x1F, "D")]
print(f"8080 write ({len(Program(LCD).states)} states): latched {[(hex(b), k) for b, k in latched]}; "
      f"clocks where D/C_n and CS_n switched together: {both_changes}")
assert latched == exp and both_changes >= 1

# ---------------------------------------------------------------- NEC IR receiver: widths by input capture
NEC = """
.evu E0 pin=ui4 edge=fall                          ; IR module output: low = carrier (mark)
.evu E1 pin=ui4 edge=rise
.evu E2 pin=ui4 edge=both
.tmr T1 per=49                                     ; 1 us tick at 50 MHz
.tmr T2 per=37499 psc=1 rst=E2 oneshot=1           ; 12 ms without an edge = end of frame (prescaler /16)
.cnt inc=T1P                                       ; counts microseconds, saturates
.ext mask=E0,T2P                                   ; OR-wait: next mark OR frame timeout
IDLE : E0   ? M0   : IDLE
M0   : -> WR               | CNT.LDP, T1.GO        ; leader mark starts
WR   : E1   ? SP   : WR                            ; mark ends
SP   : -> WF               | CAP, CNT.LDP          ; push mark width, restart
WF   : EXT  ? CK   : WF                            ; next mark or timeout, whichever first
CK   : ui4  ? END  : MK                            ; line high: it was the timeout
MK   : -> WR               | CAP, CNT.LDP          ; push space width, restart
END  : -> IDLE             | MARK                  ; end-of-frame marker
"""


def nec_wave(addr, cmd, us=50):
    seg = [(0, 9000), (1, 4500)]
    data = addr | ((addr ^ 0xFF) << 8) | (cmd << 16) | ((cmd ^ 0xFF) << 24)
    for i in range(32):
        seg += [(0, 562), (1, 1687 if (data >> i) & 1 else 562)]
    seg += [(0, 562), (1, 20000)]
    w = [1] * 2000
    for lvl, d in seg:
        w += [lvl] * (d * us)
    return w


chip = Chip(Program(NEC))
sc = chip.sc
got = []
for lvl in nec_wave(0x04, 0x45):
    pads = [1] * 16
    pads[PIN_NAMES.index("ui4")] = lvl
    chip.step(pads)
    w = sc.pop()
    if w:
        got.append(w)
widths = [v for v, tag in got if not tag]
bits = [1 if s > 1100 else 0 for s in widths[3:-1:2]]
val = sum(b << i for i, b in enumerate(bits))
print(f"NEC IR receive ({len(Program(NEC).states)} states): leader {widths[0]}/{widths[1]} us, {len(bits)} bits, "
      f"addr {val & 0xFF:#04x} cmd {(val >> 16) & 0xFF:#04x}, end marker {got[-1]}")
assert abs(widths[0] - 9000) <= 2 and abs(widths[1] - 4500) <= 2 and len(bits) == 32
assert val & 0xFF == 0x04 and (val >> 16) & 0xFF == 0x45 and got[-1][1] == 1

# ---------------------------------------------------------------- quadrature decoder (x1): up/down counter
QEI = """
.evu E0 pin=ui4 edge=rise qual=ui5:0               ; A rises while B low  -> forward
.evu E1 pin=ui4 edge=rise qual=ui5:1               ; A rises while B high -> backward
.cnt inc=E0 dec=E1 wrap=1                          ; signed position, wraps
.ext mask=MB mb=0                                  ; main core requests a snapshot via mailbox bit 0
RUN  : EXT  ? SNAP : RUN
SNAP : -> HOLD             | CAP                   ; position -> FIFO B
HOLD : EXT  ? HOLD : RUN                           ; wait for the request to clear
"""
chip = Chip(Program(QEI))
sc = chip.sc


def quad(steps, period=40):
    out = []
    a = b = 0
    seqf = [(1, 0), (1, 1), (0, 1), (0, 0)]                       # forward: A leads B
    for s in range(abs(steps)):
        for ph in (seqf if steps > 0 else seqf[::-1][1:] + seqf[::-1][:1]):
            out += [ph] * (period // 4)
    return out


snaps = []
for _ in range(20):                                               # encoder at rest (A = B = 0)
    chip.step([1] * 4 + [0, 0] + [1] * 10)
for burst in (37, -12, -30):
    for a, b in quad(burst):
        pads = [1] * 16
        pads[PIN_NAMES.index("ui4")], pads[PIN_NAMES.index("ui5")] = a, b
        chip.step(pads)
    sc.mailbox[0] = 1
    for _ in range(10):
        chip.step(pads)
    sc.mailbox[0] = 0
    for _ in range(10):
        chip.step(pads)
    w = sc.pop()
    snaps.append(w[0] - 0x10000 if w[0] & 0x8000 else w[0])
print(f"Quadrature ({len(Program(QEI).states)} states): positions after +37, -12, -30 steps: {snaps}")
assert snaps == [37, 25, -5]
print("Parallel bus and capture checks passed")
