"""Directed tests for sc11.py (and sc_eq.py where marked) + a pe.py-vs-sc11 lockstep equivalence run.
usage: python3 test_sc11.py <pe_arch1_model dir>"""
import sys, os, random
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pe, sc11, sc_eq
from sc11 import SubCore11, Chip11, cfg_from_words
import image

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"{'pass' if cond else 'FAIL'}  {name}" + (f"  ({detail})" if detail and not cond else ""))


def chip_with(src, n=0, run=True):
    p = pe.Program(src)
    ch = Chip11({n: p})
    if run:
        ch.step([0] * 16, run_mask=1 << n)           # RUN_MASK strobe in clock 0 -> running from clock 1
    return ch, ch.scs[n]


Z = [0] * 16

# ---- T-RUN: RUN_MASK strobe in clock S -> first state executes in S+1; CTRL.RUN in W -> W+1; STEP one clock
ch, s = chip_with("A : -> B\nB : -> C\nC : -> C", run=False)
st = [s.state]
ch.step(Z, run_mask=1); st.append(s.state)
ch.step(Z); st.append(s.state)
check("RUN_MASK strobe in S: state advances at the edge ending S+1", st == [0, 0, 1], st)
ch, s = chip_with("A : -> B\nB : -> C\nC : -> A", run=False)
ch.step(Z, acc=(0, True, 0, 0x4)); a = s.state      # STEP written in W
ch.step(Z); b = s.state                             # executes in W+1
ch.step(Z); c = s.state
check("CTRL.STEP: one state in W+1, then halted", (a, b, c) == (0, 1, 1) and s.halted)

# ---- D-SC-9: halt beats run across sources; CTRL HALT|RUN -> RUN
ch, s = chip_with("A : -> A", run=False)
ch.step(Z, acc=(0, True, 0, 0x1), halt_mask=1)
check("CTRL.RUN + RUN_MASK halt in one clock: halted", s.halted)
ch.step(Z, acc=(0, True, 0, 0x3))
check("CTRL with HALT and RUN: running (SC-WIN-02)", not s.halted)

# ---- ISSUE-2: SOFT_RESET keeps halted; SOFT_RESET|RUN restarts from ENTRY
ch, s = chip_with("A : -> B\nB : -> B | HALT")
for _ in range(4):
    ch.step(Z)
h0 = s.halted
ch.step(Z, acc=(0, True, 0, 0x8)); h1, st1 = s.halted, s.state
ch.step(Z, acc=(0, True, 0, 0x9)); ch.step(Z)
check("HALT micro-op halts; SOFT_RESET alone keeps it halted at ENTRY", h0 and h1 and st1 == 0)
check("SOFT_RESET | RUN restarts from ENTRY", not s.halted and s.state == 1)

# ---- ISSUE-1: sticky edge kept while halted
src = ".evu E0 pin=ui0 edge=rise sticky=1\nS0 : -> S1 | HALT\nS1 : E0 ? S2 : S1\nS2 : -> S2"
ch, s = chip_with(src)
for _ in range(6):
    ch.step(Z)
pads = [1] + [0] * 15
for _ in range(6):
    ch.step(pads)
kept = s.sticky[0]
ch.step(pads, acc=(0, True, 0, 1))
for _ in range(3):
    ch.step(pads)
check("ISSUE-1: sticky E0 set during a halt survives; after RUN the branch is taken", kept == 1 and s.state == 2)

# ---- O-03 breakpoint: halt on entering BP_STATE before its actions; STEP runs them; bp_hit clears
p = pe.Program(".out O0 idle=0\nA : -> B\nB : -> C | O0=1\nC : -> C")
ch = Chip11({0: p}); s = ch.scs[0]
s.cw[0x28] = (s.cw[0x28] & ~(0x1F80)) | (1 << 7) | (1 << 8)
s.c = s._cfg()
ch.step(Z, run_mask=1)
for _ in range(3):
    ch.step(Z)
bp_stop = (s.halted, s.state, s.entry, s.bp_hit, s.out[0]["qv"])
ch.step(Z, acc=(0, True, 0, 0x4)); ch.step(Z); ch.step(Z)
check("Breakpoint: halted in B, entry 1, B's pin action not fired, STATUS[6] set", bp_stop == (True, 1, 1, 1, 0), bp_stop)
check("STEP after breakpoint fires B's action and clears STATUS[6]", s.out[0]["qv"] == 1 and s.state == 2 and s.bp_hit == 0)

# ---- O-02: SA and CNT.LDF in one state: one pop, both get the head
ch, s = chip_with(".shf SA n=8\nA : TXNE ? B : A\nB : -> C | SA.LOAD, CNT.LDF\nC : -> C", run=False)
s.push(0x11); s.push(0x22)
ch.step(Z, run_mask=1)
for _ in range(4):
    ch.step(Z)
check("O-02: SA.LOAD + CNT.LDF pop once; both take the head word", s.sa["sr"] == 0x11 and s.cnt == 0x11 and len(s.fa) == 1)

# ---- FA_OVR from a bus push to a full FIFO A; ERR event next clock; CLR_ERR vs same-clock set (D-SC-12)
ch, s = chip_with("A : -> A", run=False)
for i in range(4):
    ch.step(Z, acc=(0, True, 4, i))
ch.step(Z, acc=(0, True, 4, 9))
check("FA_OVR: 5th push dropped, flag set, ERR event", len(s.fa) == 4 and "FA_OVR" in s.errors and s.ev["ERR"] == 1)
ch, s = chip_with(".cnt pre=0\nA : -> B | CNT.LDF\nB : -> A", run=True)
ch.step(Z); ch.step(Z)
clr_in_a = s.state == 0                               # A (CNT.LDF on an empty FIFO A) executes in this clock
ch.step(Z, acc=(0, True, 0, 0x40))
check("D-SC-12: FA_EMPTY raised in the CLR_ERR clock stays set", clr_in_a and "FA_EMPTY" in s.errors)
ch.step(Z, acc=(0, True, 0, 0x40))
check("CLR_ERR in a clock with no new error clears the flag", "FA_EMPTY" not in s.errors)

# ---- FIFO B: SB.PUSH + MARK in one clock (UART RX) and FBNEW = last written
ch, s = chip_with(".shf SB n=8 pin=ui0\nA : -> B | SB.STEP\nB : -> C | SB.PUSH, MARK\nC : -> C")
for _ in range(4):
    ch.step(Z)
check("FIFO B: two writes in one clock, FBNEW = the MARK word", [t for _, t in s.fb] == [0, 1] and s.fb_last == 1)
ch.step(Z, acc=(0, False, 6, 0)); ch.step(Z, acc=(0, True, 0, 0x20))
check("FBNEW survives a pop and FLUSH_B", s.fb_last == 1 and not s.fb)

# ---- D-SC-8: 32/0 partner held halted, ignores RUN
ch = Chip11({0: pe.Program(".split 32\nA : -> A")})
ch.step(Z, run_mask=0b0011); ch.step(Z, acc=(1, True, 0, 1)); ch.step(Z)
check("32/0 partner stays halted after RUN_MASK and CTRL.RUN", ch.scs[1].halted_eff() and not ch.scs[0].halted)

# ---- G-07 / SC-WIN-01: configuration and program writes only while halted; lent rows need the master halted
ch = Chip11({0: pe.Program(".split 24\nA : -> A")}); m, q = ch.scs[0], ch.scs[1]
ch.step(Z, run_mask=1)
ch.step(Z, acc=(1, True, 0x40, 0x1234))
check("Write to a lent partner row ignored while the master runs", q.bank[0] & 0xFFFF == 0)
ch.step(Z, acc=(0, True, 0x17, 0x55))
check("Configuration write ignored while running", m.cw.get(0x17, 0) == 0)
ch.step(Z, acc=(0, True, 0, 2)); ch.step(Z, acc=(1, True, 0x40, 0x1234)); ch.step(Z, acc=(0, True, 0x17, 0x55))
check("Both writes applied once halted", q.bank[0] & 0xFFFF == 0x1234 and m.cw[0x17] == 0x55)

# ---- D-SC-6: T1 PER = 0xFFFF with FRAC reaches 0x10000 (pe.py and sc11 and the equations agree)
src = ".tmr T1 per=65535 frac=128\nA : -> B | T1.GO\nB : -> B"
pp = pe.Program(src)
ref = pe.SubCore(pp); new = SubCore11(pp); new.halted = False
ref.bank = [pp.words.get(i, 0) for i in range(16)]
eq = sc_eq.EqSubCore(cfg_from_words(image.config_words(pp)), [pp.words.get(i, 0) for i in range(16)], True)
eq.soft_reset(); eq.halted_q = 0
gt = {1: 0, 2: 0, 3: 0}
per_events, mx, same = [], 0, True
for k in range(200000):
    ref.tick(Z, Z, gt); new.tick(Z, Z, gt); eq.tick(Z, Z, (0, 0, 0))
    mx = max(mx, new.tm["T1"]["c"])
    if new.ev["T1P"]:
        per_events.append(k)
    same &= ref.tm["T1"]["c"] == new.tm["T1"]["c"] == eq.t["T1"]["cnt"] and ref.ev["T1P"] == new.ev["T1P"] == eq.evr_t1p
check("D-SC-6: T1 count reaches 0x10000; pe.py, sc11 and equations agree for 200k clocks",
      same and mx == 0x10000 and len(per_events) >= 3, f"max {mx:#x}, periods {per_events[:4]}")

# ---- lockstep: pe.py vs sc11 on random programs, stopping at the intended differences
def lockstep(seed, clocks=3000):
    R = random.Random(seed)
    import cosim_sc as cs
    w = {off: cs.rnd_cfg_word(R, off, (0, 16), 16, 0) for off in range(0x10, 0x32)}
    for per, ctl in ((0x10, 0x12), (0x14, 0x16)):
        w[ctl] = (w[ctl] & ~15) | R.randrange(0, min(w[per], 15) + 1)
    w[0x28] &= ~(1 << 7)                               # pe.py has no breakpoint
    w[0x2A] &= ~(0xE); w[0x2B] &= ~(0xE)               # pe.py cannot preempt on ERR / EXT (crashes)
    w[0x2A] |= R.randrange(6) << 1; w[0x2B] |= R.randrange(6) << 1
    bank = [cs.rnd_word(R, 0, 16, 0) for _ in range(16)]
    bank = [b if ((b & 31) != 28 and ((b >> 5) & 31) != 28) else b & ~0x3FF for b in bank]   # no HALT micro-op
    cfg = cfg_from_words(w)
    a = pe.SubCore(pe.Program("")); a.c = cfg_from_words(w); a.bank = list(bank); a.soft_reset()
    b = SubCore11(preload=False); b.cw = dict(w); b.c = b._cfg(); b.bank = list(bank); b.halted = False; b.soft_reset()
    pads = [R.randrange(2) for _ in range(16)]
    s1 = s2 = r = list(pads); g = 0
    for clk in range(clocks):
        for i in range(16):
            if R.random() < 0.08:
                pads[i] ^= 1
        if R.random() < 0.2 and len(a.fa) < 4:
            d = R.randrange(1 << 16); tg = R.randrange(2); a.push(d, tg); b.push(d, tg)
        if R.random() < 0.1 and a.fb:
            a.pop(); b.pop()
        gt = {1: int(g % 16 == 0), 2: int(g % 256 == 0), 3: int(g % 4096 == 0)}
        n0, e0 = len(a.fa), set(a.errors)
        a.tick(s2, r, gt); b.tick(s2, r, gt)
        if n0 - len(a.fa) > 1 or b.last["fa_req"] > 1:
            return "stop: two FIFO A pops (O-02)", clk
        if a.sb["bc"] > a.c["sb"]["n"]:
            return "stop: SB bit count above N (D-SC-16)", clk
        if a.tm["T1"]["c"] > 0xFFFF or a.tm["T2"]["c"] > 0xFFFF:
            return "stop: timer above 16 bits", clk
        r, s2, s1 = list(s2), list(s1), list(pads); g += 1
        ka = (a.state, a.entry, a.cnt, a.fa, a.fb, a.fb_last, a.sa, a.sb, a.sticky, a.ext_sticky, a.errors,
              a.notify, [(o["qv"], o["qoe"]) for o in a.out], a.taps_q, {k: (t["c"], t["run"], t["w"]) for k, t in a.tm.items()})
        kb = (b.state, b.entry, b.cnt, b.fa, b.fb, b.fb_last, b.sa, b.sb, b.sticky, b.ext_sticky, b.errors,
              b.notify, [(o["qv"], o["qoe"]) for o in b.out], b.taps_q, {k: (t["c"], t["run"], t["w"]) for k, t in b.tm.items()})
        if ka != kb:
            return f"MISMATCH", clk
    return "equal", clocks


stats = {}
total = 0
for sd in range(300):
    res, n = lockstep(sd)
    stats[res] = stats.get(res, 0) + 1
    total += n
check("pe.py vs sc11 lockstep, 300 random programs: no mismatch outside the intended differences",
      "MISMATCH" not in stats, str(stats))
print("   lockstep outcomes:", stats, f"({total} clocks compared)")

ok = sum(r for _, r in results)
print(f"{ok}/{len(results)} directed checks pass")
