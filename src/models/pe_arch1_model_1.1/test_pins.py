"""How many pads can one sub-core change on one clock edge, and do they really change together?"""
from pe import Program, Chip

# 1. Four SA lanes + a toggled strobe + its same-clock complement (NPART): six pads on one edge
SRC = """
.out O0 pin=uio0 init=SA                 ; data lane 0
.out O1 pin=uio1 init=SA                 ; data lane 1
.out O2 pin=uio2 init=SA                 ; data lane 2
.out O3 pin=uio3 init=SA                 ; data lane 3
.out O4 pin=uio4 idle=0                  ; strobe, toggled by the program
.out O5 pin=uio5 init=AUX aux=NPART      ; complement of O4 (differential strobe), same clock
.tmr T1 per=9
.shf SA order=lsb n=16 lanes=4 ev=T1P stream=1
GO : -> W   | T1.GO, SA.LOAD
W  : T1P ? S : W
S  : -> W   | O4^                        ; same T1P event as the 4-lane shift
"""
chip = Chip(Program(SRC))
pads = ["uio0", "uio1", "uio2", "uio3", "uio4", "uio5"]
hist = []
for t in range(160):
    if len(chip.sc.fa) < 2:
        chip.sc.push(0xF0F0 if (t // 7) % 2 else 0x0F0F)
    chip.step([1] * 16)
    po = chip.pads_out()
    hist.append(tuple(po[p][0] for p in pads))
groups = [sum(a != b for a, b in zip(hist[t], hist[t - 1])) for t in range(1, len(hist))]
assert all(h[5] == 1 - h[4] for h in hist[2:]), "NPART must track its partner on the same edge"
print(f"lanes + strobe + NPART: most pads changed on one edge = {max(groups)} of 6; NPART never lags")
assert max(groups) == 6

# 2. One instruction, six outputs, six different pin codes (pattern slot)
SRC2 = """
.out O0 pin=uio0 idle=0
.out O1 pin=uio1 idle=1
.out O2 pin=uio2 idle=0
.out O3 pin=uio3 idle=1 init=Z
.out O4 pin=uio4 idle=0
.out O5 pin=uio5 idle=1
.tmr T1 per=9
.shf SA order=lsb n=16 udf=1
.pat P1 O0=^ O1=0 O2=1 O3=1 O4=SA O5=^      ; toggle, drive 0, drive 1, drive 1, follow SA, toggle
GO : -> W   | T1.GO
W  : T1P ? X : W
X  : -> Y   | PAT1                       ; one pin slot
Y  : -> Y
"""
chip = Chip(Program(SRC2))
prev, changed_at = None, []
for t in range(40):
    chip.step([1] * 16)
    po = chip.pads_out()
    cur = tuple(po[p] for p in pads)
    if prev and cur != prev:
        changed_at.append((t, sum(a != b for a, b in zip(cur, prev))))
    prev = cur
print(f"pattern PAT1: pads changed per edge {changed_at}")
assert changed_at == [(changed_at[0][0], 6)]

# 3. Eight SA taps (sub-core 0) + six outputs following lanes 0-5: fourteen pads on one edge
SRC3 = """
.out O0 pin=uo1 init=SA
.out O1 pin=uo2 init=SA
.out O2 pin=uo3 init=SA
.out O3 pin=uo4 init=SA
.out O4 pin=uo5 init=SA
.out O5 pin=uo6 init=SA                  ; also the drive enable of the taps
.tap pins=uio0:8
.tmr T1 per=9
.shf SA order=lsb n=16 lanes=8 ev=T1P stream=1 udf=hold
GO : -> W   | T1.GO, SA.LOAD
W  : -> W
"""
chip = Chip(Program(SRC3))
pads3 = [f"uo{i}" for i in range(1, 7)] + [f"uio{i}" for i in range(8)]
hist = []
for t in range(120):
    if len(chip.sc.fa) < 2:
        chip.sc.push(0x00FF)
    chip.step([1] * 16)
    po = chip.pads_out()
    hist.append(tuple(po[p][0] for p in pads3))
most = max(sum(a != b for a, b in zip(hist[t], hist[t - 1])) for t in range(1, len(hist)))
print(f"8 taps + 6 outputs: most pads changed on one edge = {most} of 14")
assert most == 14
print("Pin checks passed")
