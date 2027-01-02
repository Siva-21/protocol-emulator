"""Sub-core reference model 1.1 (project-owned, 15 Nov 2026).

pe.py (Architecture 1.0) SubCore plus the owner decisions of claude/impl-spec-subcore.md:
  O-02  one FIFO A pop per clock; priority SA (load / reload) > SA.SKIP > CNT.LDF; every consumer sees the head
  ISSUE-1  sticky E / EXT consumed only in running clocks      ISSUE-2  SOFT_RESET does not change halted
  ISSUE-3 / D-SC-6  T1 count 17 bits, T2 16 bits (wrap)         D-SC-12  NTF / error set wins over a same-clock clear
  O-03  breakpoint: halt on entering BP_STATE, before its actions; bp_hit clears on the next RUN / STEP / RUN_MASK run
  D-SC-8  32/0 partner held halted                              D-SC-9  halt beats run across sources (CTRL: RUN beats HALT)
  D-SC-10 STEP executes in the clock after the CTRL write      D-SC-11 CTRL SOFT_RESET / FLUSH override the clock's own updates
plus the bus window (CTRL, STATUS, NTF ack, MAILBOX, FIFO A push, FIFO B pop, LEVELS, debug O-04, configuration and
program writes while halted, FA_OVR), and RUN_MASK strobes.

Bus convention (as mc11.py): an access presented in clock t takes effect at the edge ending t; read data is the
value at the start of t and is returned in t+1 (SubCore11.rdata after the tick).
"""
import pe
import image
from pe import decode, OPS, SHIFT_EVS, RST_EVS, CNT_EVS, PRE_EVS, AUX_SRCS, EXT_SRCS, DISP_SRCS

LANES = {0: 1, 1: 2, 2: 4, 3: 8}
EVU_MODES = ["level", "rise", "fall", "both"]
INITS = ["IDLE", "SA", "AUX", "Z"]


def cfg_from_words(w):
    """34 configuration words (offset 0x10-0x31) -> pe.py cfg dict (plus breakpoint fields)."""
    g = lambda o: w.get(o, 0)
    c = pe.default_cfg()
    for k, base in (("T1", 0x10), ("T2", 0x14)):
        ctl = g(base + 2)
        c["tmr"][k] = dict(per=g(base), cmp=g(base + 1), rld=ctl & 15, psc=(ctl >> 4) & 3, rst_en=(ctl >> 6) & 1,
                           rst_sel=(ctl >> 7) & 7, oneshot=(ctl >> 10) & 1, gate=(ctl >> 11) & 1,
                           frac=g(0x13) & 0xFF if k == "T1" else 0)
    cc = g(0x18)
    c["cnt"] = dict(pre=g(0x17), den=cc & 1, dsel=(cc >> 1) & 7, ien=(cc >> 4) & 1, isel=(cc >> 5) & 7, wrap=(cc >> 8) & 1)
    c["match"] = dict(val=g(0x19), mask=g(0x1A))
    for k, o in (("sa", 0x1B), ("sb", 0x1C)):
        v = g(o)
        s = dict(n=(v & 15) + 1, msb=bool((v >> 4) & 1), lanes=LANES[(v >> 5) & 3], ev=(v >> 7) & 7, stream=(v >> 10) & 1)
        if k == "sa":
            s.update(skip1=(v >> 11) & 1, udf=(v >> 12) & 3)
        else:
            s.update(pin=(v >> 11) & 15)
        c[k] = s
    for k in range(4):
        v = g(0x1D + k)
        c["evu"][k] = dict(pin=v & 15, mode=EVU_MODES[(v >> 4) & 3], sticky=(v >> 6) & 1, qen=(v >> 7) & 1,
                           qpin=(v >> 8) & 15, qlvl=(v >> 12) & 1)
    for k in range(6):
        v = g(0x21 + k)
        c["out"][k] = dict(pin=None, od=False, idle=v & 1, inv=(v >> 1) & 1, aux=(v >> 2) & 7, init=INITS[(v >> 5) & 3],
                           lane=(v >> 7) & 7, oe_lane=(v >> 10) & 1)
    v = g(0x27)
    c["ext"] = dict(mask=[b for b in range(10) if (v >> b) & 1], mb=(v >> 10) & 3, sig=(v >> 12) & 7, sticky=(v >> 15) & 1)
    v = g(0x28)
    c["seq"] = dict(entry=v & 31, split={0: 16, 1: 24, 2: 32}.get((v >> 5) & 3, 16), bp_en=(v >> 7) & 1,
                    bp_state=(v >> 8) & 31, base=0)
    c["sbit_sb"] = (v >> 13) & 1
    v = g(0x29)
    c["disp"] = dict(src=v & 3, base=(v >> 2) & 15, width=3 if (v >> 6) & 1 else 2)
    for k in range(2):
        v = g(0x2A + k)
        c["pre"][k] = dict(en=v & 1, sel=(v >> 1) & 7, vec=(v >> 4) & 31, always=(v >> 9) & 1)
    for j in range(1, 6):
        c["pat"][j] = [(g(0x2C + k) >> (3 * (j - 1))) & 7 for k in range(6)]
    c["taps"] = []
    return c


class SubCore11(pe.SubCore):
    """One sub-core. tick(IN, IN_R, gtick, acc=None, run=0, halt=0); acc = (is_write, offset, data) or None."""
    T_MASK = {"T1": 0x1FFFF, "T2": 0xFFFF}

    def __init__(self, prog=None, index=0, preload=True):
        prog = prog or pe.Program("")
        self.halted, self.step_q, self.bp_hit = True, 0, 0
        super().__init__(prog, index)
        self.cw = image.config_words(prog) if preload else {}
        self.pinmap = ([(o["pin"], o["od"]) for o in prog.cfg["out"]], prog.cfg["taps"])   # pin layer (harness only)
        self.c = self._cfg()
        if preload:
            for st_, w_ in prog.words.items():
                if st_ < 16:
                    self.bank[st_] = w_
        else:
            self.bank = [0] * 16
        self.master = None                          # set on a partner: its pair master
        self.halted, self.step_q, self.bp_hit = True, 0, 0
        self.rdata = 0
        self.ntf_strobe = [0, 0, 0]
        self.soft_reset()

    # ---- SOFT_RESET: pe.py's soft_reset() without its 'halted = False' (ISSUE-2)
    def soft_reset(self):
        keep = (self.halted, getattr(self, "step_q", 0), getattr(self, "bp_hit", 0))
        super().soft_reset()
        self.halted, self.step_q, self.bp_hit = keep

    def _cfg(self):
        c = cfg_from_words(self.cw)
        for o, (pin, od) in zip(c["out"], self.pinmap[0]):
            o["pin"], o["od"] = pin, od
        c["taps"] = self.pinmap[1]
        return c

    def pre_event(self, sel):
        """SC-SEQ-02 preemption events. pe.py tests startswith('E') first, so ERR and EXT raise (model bug)."""
        s = PRE_EVS[sel]
        if s == "ERR":
            return self.ev["ERR"]
        if s == "EXT":
            return self.ext_level()
        if s[0] == "E":
            return self.ev["E"][int(s[1])]
        return self.ev[s]

    @property
    def split(self):
        return self.c["seq"]["split"]

    def force32(self):
        m = self.master                                  # master values at the start of the clock (it ticks first)
        return m is not None and getattr(m, "split0", m.split) == 32

    def halted_eff(self):
        return self.halted or self.force32()

    def lent(self, row):
        m = self.master
        sp = getattr(m, "split0", m.split) if m is not None else 16
        return m is not None and (sp == 32 or (sp == 24 and row < 8))

    # ---- bus read data (values at the start of the clock)
    def read_word(self, off):
        fa_head = self.fa[0] if self.fa else (0, 0)
        if off == 0x01:
            e = self.errors
            return (self.state | (int(self.halted_eff()) << 5) | (self.bp_hit << 6) | (self.notify[0] << 7)
                    | (self.notify[1] << 8) | (self.notify[2] << 9) | (int("FA_EMPTY" in e) << 10)
                    | (int("FB_OVR" in e) << 11) | (int("FA_OVR" in e) << 12))
        if off == 0x03:
            return sum(b << i for i, b in enumerate(self.mailbox))
        if off == 0x06:
            return self.fb[0][0] if self.fb else 0
        if off == 0x07:
            return len(self.fa) | (len(self.fb) << 4) | ((self.fb[0][1] if self.fb else 0) << 8)
        if off == 0x08:
            return (self.entry | sum(b << (1 + i) for i, b in enumerate(self.sticky)) | (self.ext_sticky << 5)
                    | (fa_head[1] << 6))
        if off == 0x09:
            return self.cnt
        if off == 0x0A:
            return self.tm["T1"]["c"] & 0xFFFF
        if off == 0x0B:
            return self.tm["T2"]["c"] & 0xFFFF
        if off == 0x0C:
            return self.sa["sr"] & 0xFFFF
        if off == 0x0D:
            return self.sb["sr"] & 0xFFFF
        if off == 0x0E:
            return fa_head[0]
        if off == 0x0F:
            ev = self.ev
            return (sum(b << i for i, b in enumerate(ev["E"])) | (ev["T1P"] << 4) | (ev["T1C"] << 5)
                    | (ev["T2P"] << 6) | (ev["T2C"] << 7) | (ev["ERR"] << 8))
        return 0

    # ---- one clock
    def tick(self, IN, IN_R, gtick, acc=None, run=0, halt=0):
        c = self.c
        st = decode(self.fetch(self.state))
        C = self.conditions(IN_R)
        force = self.force32()
        heff = self.halted or force
        running = (not heff) or bool(self.step_q)
        self.split0, self.heff0 = self.split, heff

        # ---- bus access of this clock (decoded now, applied at the edge)
        wr = acc is not None and acc[0]
        off = acc[1] if acc is not None else None
        data = acc[2] if acc is not None else 0
        ctrl = data if (wr and off == 0x00) else 0
        c_run, c_halt, c_step, c_srst = ctrl & 1, (ctrl >> 1) & 1, (ctrl >> 2) & 1, (ctrl >> 3) & 1
        c_fla, c_flb, c_clr = (ctrl >> 4) & 1, (ctrl >> 5) & 1, (ctrl >> 6) & 1
        rd = None if (acc is None or wr) else self.read_word(off)

        # ---- action strobes (entry actions only)
        ops, pin_op = set(), None
        if running and self.entry:
            ops = {OPS[st["opa"]], OPS[st["opb"]]} - {"NOP"}
            if st["pop"]:
                pin_op = (st["osel"], st["pop"])

        # ---- sequencer
        pre_hit = None
        for k in (0, 1):
            p = c["pre"][k]
            if p["en"] and (p["always"] or st["pe"]) and self.pre_event(p["sel"]):
                pre_hit = p["vec"]
                break
        cond = C[st["cond"]]
        if pre_hit is not None:
            nxt, entry_n = pre_hit, 1
        else:
            nxt = st["t"] if cond else st["f"]
            if "DISP" in ops:
                nxt |= self.disp_field(IN_R)
            entry_n = 1 if nxt != self.state else 0
        consume = None
        if running and pre_hit is None and cond and st["cond"] < 4 and c["evu"][st["cond"]]["sticky"]:
            consume = st["cond"]                                                 # ISSUE-1: running clocks only
        consume_ext = running and pre_hit is None and cond and st["cond"] == 15 and c["ext"]["sticky"]
        bp_now = running and c["seq"]["bp_en"] and entry_n and nxt == c["seq"]["bp_state"]

        tcomb = {k: self.timer_comb(k, gtick) for k in ("T1", "T2")}

        E_next = []
        for e in c["evu"]:
            cur, prev = IN[e["pin"]], IN_R[e["pin"]]
            v = {"level": cur, "rise": cur & (1 - prev), "fall": (1 - cur) & prev}.get(e["mode"], cur ^ prev)
            if e["qen"]:
                v &= int(IN[e["qpin"]] == e["qlvl"])
            E_next.append(v)

        ev = self.ev
        evsel = lambda name: ev[name] if name in ev else ev["E"][int(name[1])]
        new_err = set()
        fa = list(self.fa)
        head = self.fa[0] if self.fa else None                                   # O-02: every consumer sees the head
        popped = False

        # ---- SA
        sa, cs = dict(self.sa), c["sa"]
        sh_ev = evsel(SHIFT_EVS[cs["ev"]])
        at_last = sa["valid"] and (sa["bc"] + cs["lanes"] >= cs["n"])
        cur_group = self.sa_group() if sa["valid"] else sa["hold"]
        sa_shifted = 0
        if "SA.LOAD" in ops:
            sa["armed"] = 1
            if head:
                sa.update(sr=head[0], bc=0, valid=1, skip=cs["skip1"])
                popped = True
            else:
                sa["valid"] = 0
        elif "SA.STOP" in ops:
            sa.update(valid=0, armed=0)
        elif ("SA.STEP" in ops) or (sh_ev and sa["armed"]):
            if sh_ev and sa["skip"] and "SA.STEP" not in ops:
                sa["skip"] = 0
            elif (not sa["valid"] or at_last) and cs["stream"] and sa["armed"]:
                if head:
                    sa.update(sr=head[0], bc=0, valid=1, skip=0)
                    popped = True
                else:
                    sa["valid"] = 0
                sa_shifted = int(at_last)
            elif at_last:
                sa.update(valid=0, armed=0)
                sa_shifted = 1
            elif sa["valid"]:
                w = cs["lanes"]
                sa["sr"] = ((sa["sr"] << w) & 0xFFFF) if cs["msb"] else (sa["sr"] >> w)
                sa["bc"] += w
                sa_shifted = 1
        if not sa["valid"]:
            sa["hold"] = cur_group
        fa_req = int(popped) + int("SA.SKIP" in ops and "SA.LOAD" not in ops) + int("CNT.LDF" in ops)
        if "SA.SKIP" in ops and head and "SA.LOAD" not in ops and not popped:
            popped = True

        # ---- SB, FIFO B writes
        sb, cb = dict(self.sb), c["sb"]
        cap_ev = evsel(SHIFT_EVS[cb["ev"]])
        sb["done"] = sb["done"] if not cb["stream"] else 0
        fb = list(self.fb)
        fb_last = self.fb_last
        nstart = len(self.fb)

        def push_b(word, tag=0):
            nonlocal fb_last
            if len(fb) < self.FIFO_B_DEPTH:
                fb.append((word, tag))
                fb_last = word
            else:
                new_err.add("FB_OVR")

        sb_cap = 0
        if "SB.ARM" in ops:
            sb.update(bc=0, sr=0, armed=1, done=0)
        elif "SB.PUSH" in ops:
            if sb["bc"]:
                push_b(sb["sr"] >> (cb["n"] - sb["bc"]) if not cb["msb"] else sb["sr"])
            sb.update(bc=0, sr=0, done=0)
        elif "SB.STOP" in ops:
            sb["armed"] = 0
        elif ("SB.STEP" in ops) or (cap_ev and sb["armed"]):
            w, n = cb["lanes"], cb["n"]
            smp = 0
            for i in range(w):
                smp |= IN_R[(cb["pin"] + i) & 15] << i
            if cb["msb"]:
                sb["sr"] = ((sb["sr"] << w) | smp) & ((1 << n) - 1)
            else:
                sb["sr"] = (sb["sr"] >> w) | (smp << (n - w))
            sb["last"] = smp & 1
            sb["bc"] = min(sb["bc"] + w, n)                                      # D-SC-16 (pe.py: unbounded)
            sb_cap = 1
            if sb["bc"] >= n:
                sb["done"] = 1
                if cb["stream"]:
                    push_b(sb["sr"])
                    sb["bc"], sb["sr"] = 0, 0
                else:
                    sb["armed"] = 0
        if "MARK" in ops:
            push_b(self.state, 1)
        if "CAP" in ops:
            push_b(self.cnt)

        # ---- counter
        cn, cc = self.cnt, c["cnt"]
        if "CNT.LDP" in ops:
            cn = cc["pre"]
        elif "CNT.LDF" in ops:
            if head:
                cn = head[0]
                popped = True
            else:
                new_err.add("FA_EMPTY")
        elif "CNT.LDB" in ops:
            cn = self.sb["sr"]
        else:
            hw = {"SASH": sa_shifted, "SBCAP": sb_cap}
            pick = lambda s: bool(hw[s] if s in hw else evsel(s))
            dec = "CNT.DEC" in ops or (cc["den"] and pick(CNT_EVS[cc["dsel"]]))
            inc = "CNT.INC" in ops or (cc["ien"] and pick(CNT_EVS[cc["isel"]]))
            if dec and not inc:
                cn = (cn - 1) & 0xFFFF if cc["wrap"] else max(cn - 1, 0)
            elif inc and not dec:
                cn = (cn + 1) & 0xFFFF if cc["wrap"] else min(cn + 1, 0xFFFF)
        if popped:
            fa.pop(0)

        # ---- timers
        tm_next = {}
        for k in ("T1", "T2"):
            t, ct = dict(self.tm[k]), c["tmr"][k]
            tick, mp, mc = tcomb[k]
            other = "T2" if k == "T1" else "T1"
            restart = f"{k}.GO" in ops
            if ct["rst_en"]:
                s = RST_EVS[ct["rst_sel"]]
                if s.startswith("E"):
                    restart |= bool(ev["E"][int(s[1])])
                elif s == "OTHERP":
                    restart |= bool(ev[other + "P"])
                elif s == "OTHERC":
                    restart |= bool(ev[other + "C"])
            burst_end = ct["gate"] and cn == 0 and self.cnt != 0
            stop = f"{k}.STOP" in ops or (ct["oneshot"] and mp) or burst_end
            if restart:
                t.update(c=ct["rld"], run=1, w=0)
            else:
                if stop:
                    t["run"] = 0
                if t["run"] or mp:
                    if mp:
                        t["c"] = 0
                        if ct["frac"]:
                            a = t["acc"] + ct["frac"]
                            t["ext"], t["acc"] = a >> 8, a & 0xFF
                    elif tick:
                        t["c"] = (t["c"] + 1) & self.T_MASK[k]                   # D-SC-6
                if mc:
                    t["w"] = 1
                if mp:
                    t["w"] = 0
            tm_next[k] = t

        # ---- sticky flags
        sticky = list(self.sticky)
        for k in range(4):
            if ev["E"][k]:
                sticky[k] = 1
            if consume == k or f"CLR.E{k}" in ops:
                sticky[k] = 0
        ext_sticky = self.ext_sticky | self.ext_level()
        if consume_ext or "CLR.EXT" in ops:
            ext_sticky = 0

        ntf_set = [int(f"NTF{i}" in ops) for i in (1, 2, 3)]
        sig_out = [int("SIG0" in ops), int("SIG1" in ops)]
        uop_halt = "HALT" in ops

        # ---- outputs
        codes = [0] * 6
        if pin_op:
            osel, pop = pin_op
            if osel < 6:
                codes[osel] = pop
            elif osel == 6:
                for k in range(min(c["sa"]["lanes"], 6)):
                    codes[k] = pop
            elif pop <= 5:
                codes = list(c["pat"][pop])
            else:
                codes = [3 if pop == 6 else 7] * 6
        out_n = []
        for k, o in enumerate(self.out):
            oc = c["out"][k]
            s = dict(o)
            code = codes[k]
            if code == 1:
                s.update(mode="VAL", v=0, oe=1)
            elif code == 2:
                s.update(mode="VAL", v=1, oe=1)
            elif code == 3:
                s.update(mode="VAL", oe=0)
            elif code == 4:
                s.update(mode="VAL", v=1 - (o["qv"] ^ oc["inv"]), oe=1)
            elif code == 5:
                s.update(mode="SA", oe=1)
            elif code == 6:
                s.update(mode="AUX", oe=1)
            elif code == 7:
                m, v, oe = self.init_source(oc)
                s.update(mode=m, v=v, oe=oe)
            oe_q = s["oe"]
            if s["mode"] == "VAL":
                val = s["v"]
            elif s["mode"] == "SA":
                lane = self.out_lane(k)
                val = self.sa_out(lane)
                if oc["oe_lane"]:
                    oe_q = self.sa_out(lane + 1)
            else:
                val = self.aux_val(k, IN_R)
            s["qv"], s["qoe"] = val ^ oc["inv"], oe_q
            out_n.append(s)
        for k, s in enumerate(out_n):
            oc = c["out"][k]
            if s["mode"] == "AUX" and AUX_SRCS[oc["aux"]] == "NPART":
                s["qv"] = (1 - (out_n[k ^ 1]["qv"] ^ c["out"][k ^ 1]["inv"])) ^ oc["inv"]
        taps_q = [(self.sa_out(j), out_n[5]["qoe"]) for j in range(8)]

        # ---- bus writes at the edge
        mailbox = list(self.mailbox)
        ntf_ack = [0, 0, 0]
        fb_pop = acc is not None and not wr and off == 0x06 and nstart > 0
        if wr:
            if off in (0x04, 0x05):
                if len(self.fa) >= self.FIFO_A_DEPTH:
                    new_err.add("FA_OVR")
                else:
                    fa.append((data & 0xFFFF, off - 0x04))
            elif off == 0x02:
                ntf_ack = [(data >> i) & 1 for i in range(3)]
            elif off == 0x03:
                mailbox = [(data >> i) & 1 for i in range(4)]
            elif 0x10 <= off <= 0x31 and heff:
                self.cw[off] = data & 0xFFFF
            elif 0x40 <= off <= 0x5F and heff:
                row, hi = (off - 0x40) >> 1, off & 1
                if not self.lent(row) or self.master.heff0:
                    w = self.bank[row]
                    self.bank[row] = ((w & 0xFFFF) | ((data & 0xFFFF) << 16)) if hi else ((w & 0xFFFF0000) | (data & 0xFFFF))
        if fb_pop:
            fb.pop(0)

        # ---- run control (D-SC-8, D-SC-9, D-SC-10, O-03)
        run_src = (c_run or run) and not force
        halt_src = halt or uop_halt or bp_now or (c_halt and not c_run) or force
        halted_n = bool(halt_src or (self.halted and not run_src))
        step_n = int(bool(c_step and heff and not run_src and not force))
        bp_n = int(bool(bp_now or (self.bp_hit and not (run_src or step_n))))

        # ---- commit
        errors = (set() if c_clr else set(self.errors)) | new_err                  # D-SC-12: set wins
        self.notify = [int((n and not a) or s) for n, a, s in zip(self.notify, ntf_ack, ntf_set)]
        if running:
            self.state, self.entry = nxt, entry_n
        self.sa, self.sb, self.cnt, self.tm = sa, sb, cn, tm_next
        self.fa, self.fb, self.fb_last = fa, fb, fb_last
        self.sticky, self.ext_sticky = sticky, ext_sticky
        self.out, self.sig_out, self.taps_q = out_n, sig_out, taps_q
        self.ev = dict(E=E_next, T1P=tcomb["T1"][1], T1C=tcomb["T1"][2],
                       T2P=tcomb["T2"][1], T2C=tcomb["T2"][2], ERR=int(bool(new_err)))
        self.errors, self.mailbox = errors, mailbox
        self.halted, self.step_q, self.bp_hit = halted_n, step_n, bp_n
        if wr and 0x10 <= off <= 0x31 and heff:
            self.c = self._cfg()
        if c_fla:
            self.fa = []
        if c_flb:
            self.fb = []
        if c_srst:
            self.soft_reset()                                                     # D-SC-11
        if rd is not None:
            self.rdata = rd
        self.last = dict(running=running, ops=ops, nxt=nxt, bp_now=bp_now, popped=popped, fa_req=fa_req if head else 0)


class Chip11:
    """Four sub-cores in two pairs, the input pipeline of pe.Chip, the prescaler, SIG lines and the bus.
    step(pads, acc=None, run_mask=0, halt_mask=0): acc = (n, is_write, offset, data); returns read data of the
    previous clock's read (None if none)."""

    def __init__(self, progs=None, preload=True):
        progs = progs or {}
        self.scs = [SubCore11(progs.get(n), n, preload) for n in range(4)]
        for m in (0, 2):
            self.scs[m].partner = self.scs[m + 1]
            self.scs[m + 1].master = self.scs[m]
        if preload:
            for n, p in progs.items():
                for s, w in p.words.items():
                    if s >= 16:
                        self.scs[n + 1].bank[s - 16] = w
                    else:
                        self.scs[n].bank[s] = w
        self.s1 = self.s2 = self.r = None
        self.g = 0
        self.rd_pending = None

    def step(self, pads, acc=None, run_mask=0, halt_mask=0):
        if self.s1 is None:
            self.s1 = self.s2 = self.r = list(pads)
        gt = {1: int(self.g % 16 == 0), 2: int(self.g % 256 == 0), 3: int(self.g % 4096 == 0)}
        sigs = []
        for sc in self.scs:
            sigs += sc.sig_out
        out = self.rd_pending
        self.rd_pending = None
        for n, sc in enumerate(self.scs):
            sc.sig_in = sigs
            a = (acc[1], acc[2], acc[3]) if (acc is not None and acc[0] == n) else None
            sc.tick(self.s2, self.r, gt, a, (run_mask >> n) & 1, (halt_mask >> n) & 1)
            if a is not None and not a[0]:
                self.rd_pending = sc.rdata
        self.r, self.s2, self.s1 = list(self.s2), list(self.s1), list(pads)
        self.g += 1
        return out


class BenchSubCore(SubCore11):
    """Drop-in for pe.SubCore so the 13 pe.py benches run on sc11: starts running (the harness's RUN_MASK) and a
    bench's soft_reset() call stands for the harness write CTRL = SOFT_RESET | RUN (ISSUE-2)."""

    def __init__(self, prog, index=0):
        super().__init__(prog, index)
        self.bank = [0] * 16                       # pe.Chip loads the program words itself
        self.halted = False

    def soft_reset(self):
        super().soft_reset()
        if hasattr(self, "step_q"):
            self.halted = False
