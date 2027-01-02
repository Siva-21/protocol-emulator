"""Co-simulate the spec equations (sc_eq.py) against the project model (sc11.py) clock by clock.

Random legal programs and configurations on all four sub-cores, random split modes, random bus traffic (CTRL,
FIFO pushes and pops, reads of every window offset, NTF ack, MAILBOX, configuration and program writes),
RUN_MASK strobes and random pins. Every flop of every sub-core is compared after every clock, and the read data in
the clock after every read.   usage: python3 cosim_sc.py <pe_arch1_model dir> [runs] [clocks] [seed]
"""
import sys, os, random, collections
MODEL = sys.argv[1]
sys.path.insert(0, MODEL); sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sc11, sc_eq
from sc11 import cfg_from_words

RUNS = int(sys.argv[2]) if len(sys.argv) > 2 and __name__ == '__main__' else 200
CLOCKS = int(sys.argv[3]) if len(sys.argv) > 3 and __name__ == '__main__' else 3000
SEED = int(sys.argv[4]) if len(sys.argv) > 4 and __name__ == '__main__' else 1
cov = collections.Counter()


def rnd_cfg_word(R, off, rng, split, cfg_disp_w):
    lo, hi = rng
    if off in (0x10, 0x14):
        return R.choice([R.randrange(0, 12), R.randrange(0, 40), R.randrange(0, 300)])
    if off in (0x11, 0x15):
        return R.choice([0xFFFF, R.randrange(0, 16), R.randrange(0, 40)])
    if off in (0x12, 0x16):
        return R.randrange(0, 4096) & ~15            # RLD set later (RLD <= PER)
    if off == 0x13:
        return R.choice([0, 0, R.randrange(256)])
    if off == 0x18:
        return R.randrange(512)
    if off in (0x1B, 0x1C):
        lc = R.randrange(4); w = 1 << lc
        n = w * R.randrange(1, 16 // w + 1)
        v = (n - 1) | (R.randrange(2) << 4) | (lc << 5) | (R.randrange(8) << 7) | (R.randrange(2) << 10)
        if off == 0x1B:
            return v | (R.randrange(2) << 11) | (R.randrange(3) << 12)
        return v | (R.randrange(0, 17 - w) << 11)
    if 0x1D <= off <= 0x20:
        return R.randrange(1 << 13)
    if 0x21 <= off <= 0x26:
        return R.randrange(1 << 11)
    if off == 0x27:
        return R.randrange(1 << 16)
    if off == 0x28:
        sp = {16: 0, 24: 1, 32: 2}[split]
        return R.randrange(lo, hi) | (sp << 5) | ((R.random() < 0.15) << 7) | (R.randrange(lo, hi) << 8) | (R.randrange(2) << 13)
    if off == 0x29:
        return R.randrange(4) | (R.randrange(16) << 2) | (cfg_disp_w << 6)
    if off in (0x2A, 0x2B):
        return (R.random() < 0.3) | (R.randrange(8) << 1) | (R.randrange(lo, hi) << 4) | ((R.random() < 0.5) << 9)
    if 0x2C <= off <= 0x31:
        return R.randrange(1 << 15)
    return R.randrange(1 << 16)


def fix_rld(words):
    for per, ctl in ((0x10, 0x12), (0x14, 0x16)):
        words[ctl] = (words[ctl] & ~15) | random.randrange(0, min(words[per], 15) + 1)


def rnd_word(R, lo, hi, dw):
    opa, opb = R.randrange(32), R.randrange(32)
    if R.random() < 0.5:
        opb = 0
    if opa == 28 and R.random() < 0.7:
        opa = 0
    if opb == 28 and R.random() < 0.7:
        opb = 0
    t, f = R.randrange(lo, hi), R.randrange(lo, hi)
    if 31 in (opa, opb):                                    # DISP: unconditional, aligned, fits the range
        step = 1 << (3 if dw else 2)
        cands = [x for x in range(lo, hi, 1) if x % step == 0 and x + step <= hi]
        if not cands:
            opa = 0 if opa == 31 else opa; opb = 0 if opb == 31 else opb
        else:
            t = f = R.choice(cands)
    return (R.randrange(32) << 27) | (t << 22) | (f << 17) | (R.randrange(2) << 16) | (R.randrange(8) << 13) \
        | (R.randrange(8) << 10) | (opa << 5) | opb


def run(seed):
    R = random.Random(seed)
    random.seed(seed)
    splits = {0: R.choice([16, 16, 24, 32]), 2: R.choice([16, 16, 24, 32])}
    rng, words, banks = {}, {}, {}
    for m in (0, 2):
        sp = splits[m]
        rng[m] = (0, sp)
        rng[m + 1] = (8, 16) if sp == 24 else (0, 16)
    for n in range(4):
        m = n & 2
        sp = splits[m] if n == m else 16
        dw = R.randrange(2)
        w = {off: rnd_cfg_word(R, off, rng[n], sp, dw) for off in range(0x10, 0x32)}
        fix_rld(w)
        words[n] = (w, dw)
    for m in (0, 2):
        sp = splits[m]
        lo, hi = rng[m]
        dwm, dwp = words[m][1], words[m + 1][1]
        banks[m] = [rnd_word(R, lo, hi, dwm) for _ in range(16)]
        if sp == 16:
            banks[m + 1] = [rnd_word(R, 0, 16, dwp) for _ in range(16)]
        elif sp == 24:
            banks[m + 1] = [rnd_word(R, 0, 24, dwm) if r < 8 else rnd_word(R, 8, 16, dwp) for r in range(16)]
        else:
            banks[m + 1] = [rnd_word(R, 0, 32, dwm) for _ in range(16)]
    chip = sc11.Chip11(preload=False)
    eqs = []
    for n in range(4):
        s = chip.scs[n]
        s.cw = dict(words[n][0]); s.c = s._cfg(); s.bank = list(banks[n])
        s.halted = True; s.soft_reset()
        e = sc_eq.EqSubCore(cfg_from_words(dict(words[n][0])), list(banks[n]), n in (0, 2))
        e.cw = dict(words[n][0]); e.soft_reset()
        eqs.append(e)
    for m in (0, 2):
        eqs[m].partner, eqs[m + 1].master = eqs[m + 1], eqs[m]
    pads = [R.randrange(2) for _ in range(16)]
    s1 = s2 = r = None
    g = 0
    pend = []                                             # scripted bus accesses (program write pairs)
    rd_check = None
    for clk in range(CLOCKS):
        for i in range(16):
            if R.random() < 0.08:
                pads[i] ^= 1
        if s1 is None:
            s1 = s2 = r = list(pads)
        acc = None
        run_mask = halt_mask = 0
        if pend:
            acc = pend.pop(0)
        elif R.random() < 0.45:
            n = R.randrange(4)
            k = R.random()
            if k < 0.25:
                acc = (n, True, R.choice([4, 4, 5]), R.randrange(1 << 16))
            elif k < 0.35:
                acc = (n, False, 6, 0)
            elif k < 0.5:
                acc = (n, False, R.randrange(0, 0x40), 0)
            elif k < 0.68:
                v = (R.random() < 0.35) | ((R.random() < 0.12) << 1) | ((R.random() < 0.12) << 2) | ((R.random() < 0.04) << 3) \
                    | ((R.random() < 0.04) << 4) | ((R.random() < 0.04) << 5) | ((R.random() < 0.1) << 6)
                acc = (n, True, 0, v)
            elif k < 0.74:
                acc = (n, True, 2, R.randrange(8))
            elif k < 0.80:
                acc = (n, True, 3, R.randrange(16))
            elif k < 0.92:
                off = R.choice([o for o in range(0x10, 0x32) if o not in (0x1B, 0x1C, 0x28, 0x29, 0x2A, 0x2B)])
                m = n & 2
                sp = splits[m] if n == m else 16
                v = rnd_cfg_word(R, off, rng[n], sp, words[n][1])
                if off in (0x12, 0x16):
                    per = chip.scs[n].cw[off - 2]
                    v = (v & ~15) | R.randrange(0, min(per, 15) + 1)
                if off in (0x10, 0x14):                    # keep RLD <= PER
                    v = max(v, chip.scs[n].cw[off + 2] & 15)
                acc = (n, True, off, v)
            else:
                row = R.randrange(16)
                m = n & 2
                if n == m:
                    lo, hi = rng[n]; dw = words[n][1]
                else:
                    sp = splits[m]
                    if sp == 16:
                        lo, hi, dw = 0, 16, words[n][1]
                    elif sp == 24:
                        lo, hi, dw = (0, 24, words[m][1]) if row < 8 else (8, 16, words[n][1])
                    else:
                        lo, hi, dw = 0, 32, words[m][1]
                wv = rnd_word(R, lo, hi, dw)
                acc = (n, True, 0x40 + 2 * row, wv & 0xFFFF)
                pend.append((n, True, 0x41 + 2 * row, wv >> 16))
        if not pend:
            if R.random() < 0.02:
                run_mask = R.randrange(16)
            if R.random() < 0.01:
                halt_mask = R.randrange(16)
        # a program-write pair must land while the target stays halted: hold run sources off for it
        if acc is not None and acc[1] and acc[2] >= 0x40:
            run_mask = 0
        if acc is not None and acc[2] == 0 and acc[1] and pend:
            acc = (acc[0], True, 0, acc[3] & ~5)
        # reference
        rd_ref = chip.step(pads, acc, run_mask, halt_mask)
        # equations: same pipeline, master before partner
        sigs = []
        for e in eqs:
            sigs += e.sig
        ti = (int(g % 16 == 0), int(g % 256 == 0), int(g % 4096 == 0))
        for n, e in enumerate(eqs):
            e.sig_i = sigs
            a = (acc[1], acc[2], acc[3]) if (acc is not None and acc[0] == n) else None
            e.tick(s2, r, ti, a, (run_mask >> n) & 1, (halt_mask >> n) & 1)
            if e.cfg_write:
                off, wd = e.cfg_write
                e.cw[off] = wd
                e.cfg = cfg_from_words(e.cw)
        r, s2, s1 = list(s2), list(s1), list(pads)
        g += 1
        if rd_check is not None:
            n0, ref_val = rd_check
            if ref_val != rd_ref:
                return f"clk {clk}: chip read data {rd_ref} vs expected {ref_val}"
        rd_check = None
        if acc is not None and not acc[1]:
            rd_check = (acc[0], eqs[acc[0]].xr_q)
            cov[f"read {acc[2]:#04x}"] += 1
        if acc is not None and acc[1]:
            cov["write ctrl" if acc[2] == 0 else "write fifo" if acc[2] in (4, 5) else "write cfg" if 0x10 <= acc[2] < 0x40
                else "write prog" if acc[2] >= 0x40 else "write other"] += 1
        err = compare(chip, eqs, clk)
        if err:
            return err
    return None


def compare(chip, eqs, clk):
    for n, (s, e) in enumerate(zip(chip.scs, eqs)):
        mode = {"VAL": 0, "SA": 1, "AUX": 2}
        got = dict(
            state=s.state, entry=s.entry, halted=int(bool(s.halted)), step=s.step_q, bp=s.bp_hit,
            ev=(tuple(s.ev["E"]), s.ev["T1P"], s.ev["T1C"], s.ev["T2P"], s.ev["T2C"], s.ev["ERR"]),
            sticky=tuple(s.sticky), ext=s.ext_sticky, cnt=s.cnt,
            t1=(s.tm["T1"]["c"], s.tm["T1"]["run"], s.tm["T1"]["w"], s.tm["T1"]["ext"], s.tm["T1"]["acc"]),
            t2=(s.tm["T2"]["c"], s.tm["T2"]["run"], s.tm["T2"]["w"]),
            sa=tuple(s.sa[k] for k in ("sr", "bc", "valid", "armed", "skip", "hold")),
            sb=tuple(s.sb[k] for k in ("sr", "bc", "armed", "done", "last")),
            fa=tuple((d, t) for d, t in s.fa), fb=tuple((d, t) for d, t in s.fb), fbnew=s.fb_last,
            err=tuple(int(x in s.errors) for x in ("FA_EMPTY", "FB_OVR", "FA_OVR")), ntf=tuple(s.notify),
            mb=tuple(s.mailbox), sig=tuple(s.sig_out),
            out=tuple((mode[o["mode"]], o["v"], o["oe"], o["qv"], o["qoe"]) for o in s.out),
            taps=(sum(v << j for j, (v, _) in enumerate(s.taps_q)), s.taps_q[0][1]) if n in (0, 2) else None,
            bank=tuple(s.bank), cw=tuple(sorted(s.cw.items())))
        fa = tuple(((e.fa_mem[(e.fa_rp + i) & 3]) & 0xFFFF, e.fa_mem[(e.fa_rp + i) & 3] >> 16) for i in range(e.fa_cnt))
        fb = tuple(((e.fb_mem[(e.fb_rp + i) & 1]) & 0xFFFF, e.fb_mem[(e.fb_rp + i) & 1] >> 16) for i in range(e.fb_cnt))
        exp = dict(
            state=e.state, entry=e.entry, halted=e.halted_q, step=e.step_q, bp=e.bp_hit,
            ev=(tuple(e.evr_e), e.evr_t1p, e.evr_t1c, e.evr_t2p, e.evr_t2c, e.evr_err),
            sticky=tuple(e.sticky), ext=e.ext_st, cnt=e.cnt,
            t1=tuple(e.t["T1"][k] for k in ("cnt", "run", "wave", "ext", "acc")),
            t2=tuple(e.t["T2"][k] for k in ("cnt", "run", "wave")),
            sa=tuple(e.sa[k] for k in ("sr", "bc", "valid", "armed", "skip", "hold")),
            sb=tuple(e.sb[k] for k in ("sr", "bc", "armed", "done", "last")),
            fa=fa, fb=fb, fbnew=e.fbnew(), err=tuple(e.err), ntf=tuple(e.ntf), mb=tuple(e.mb), sig=tuple(e.sig),
            out=tuple((o["mode"], o["v"], o["oe"], o["q"], o["qoe"]) for o in e.o),
            taps=(e.taps, e.tap_oe) if n in (0, 2) else None,
            bank=tuple(e.bank), cw=tuple(sorted(e.cw.items())))
        for k in got:
            if got[k] != exp[k]:
                return f"clk {clk} SC{n} {k}: sc11 {got[k]} vs equations {exp[k]}"
        cov["running clocks"] += int(not s.halted or s.step_q)
        cov["halted clocks"] += int(bool(s.halted))
        last = s.last
        for op in last["ops"]:
            cov["uop " + op] += 1
        cov["bp hit"] += int(bool(last["bp_now"]))
    return None


def main():
    fails = 0
    for i in range(RUNS):
        msg = run(SEED * 100000 + i)
        if msg:
            fails += 1
            print(f"run {i}: {msg}")
            if fails >= 5:
                break
    print(f"{RUNS} runs x {CLOCKS} clocks: {RUNS - fails} pass, {fails} fail")
    uops = sorted(k for k in cov if k.startswith("uop "))
    print(f"micro-ops seen: {len(uops)}/31; reads by offset: {len([k for k in cov if k.startswith('read')])}; "
          f"bp hits {cov['bp hit']}; running {cov['running clocks']}, halted {cov['halted clocks']}; "
          + ", ".join(f"{k} {v}" for k, v in sorted(cov.items()) if k.startswith("write")))


if __name__ == '__main__':
    main()
