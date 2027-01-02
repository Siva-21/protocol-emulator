"""Sub-core implementation-spec equations (claude/impl-spec-subcore.md §4) as a register-level Python model.

Every name is a flop or a combinational signal of the spec. One EqSubCore.tick() = one clock: right-hand sides are
start-of-clock values, the *_n values are what each flop takes at the edge. Co-simulated against sc11.py by
cosim_sc.py (clock by clock, every flop compared).
"""
M16 = 0xFFFF


def bit(x, i):
    return (x >> i) & 1


def rev16(x):
    return int(f"{x & M16:016b}"[::-1], 2)


def shl16(x, s):                       # the one SB shifter (D-SC-7): 16-bit left shift by 0..15
    return (x << s) & M16


class EqSubCore:
    def __init__(self, cfg, bank, is_master):
        self.cfg, self.bank, self.is_master = cfg, bank, is_master
        self.partner = self.master = None
        z = 0
        self.state, self.entry, self.halted_q, self.step_q, self.bp_hit = 0, 1, 1, 0, 0
        self.evr_e, self.evr_t1p, self.evr_t1c, self.evr_t2p, self.evr_t2c, self.evr_err = [0] * 4, z, z, z, z, z
        self.sticky, self.ext_st = [0] * 4, 0
        self.t = {k: dict(cnt=0, run=0, wave=0, ext=0, acc=0) for k in ("T1", "T2")}
        self.cnt = 0
        self.sa = dict(sr=0, bc=0, valid=0, armed=0, skip=0, hold=0)
        self.sb = dict(sr=0, bc=0, armed=0, done=0, last=0)
        self.fa_mem, self.fa_rp, self.fa_cnt = [0] * 4, 0, 0          # entries 17 bits: {tag, data}
        self.fb_mem, self.fb_rp, self.fb_cnt, self.fb_lw = [0] * 2, 0, 0, 0
        self.err, self.ntf, self.mb, self.sig = [0] * 3, [0] * 3, [0] * 4, [0, 0]    # err: FA_EMPTY, FB_OVR, FA_OVR
        self.o = [dict(mode=0, v=0, oe=0, q=0, qoe=0) for _ in range(6)]           # mode 0 VAL, 1 SA, 2 AUX
        self.taps, self.tap_oe = 0, 0
        self.xr_q = 0
        self.sig_i = [0] * 8

    # ---------------- program bank (§4.2)
    def lo(self, sel):
        return self.bank[sel & 7]

    def hi(self, sel):
        return self.bank[8 + (sel & 7)]

    def split(self):
        return self.cfg["seq"]["split"]

    def instr(self):
        s = self.state
        if self.master is not None:                                     # partner
            msp = self.master.split()
            if msp == 24:
                return self.hi(s)                                       # final 2:1 forced to the upper half
            return self.hi(s) if bit(s, 3) else self.lo(s)
        own = self.hi(s) if bit(s, 3) else self.lo(s)
        if self.partner is None or not bit(s, 4):
            return own
        p, sp = self.partner, self.split()
        lo_sel = p.state if sp == 16 else s
        hi_sel = s if sp == 32 else p.state
        return p.hi(hi_sel) if bit(s, 3) else p.lo(lo_sel)

    # ---------------- combinational helpers
    def fa_head(self):
        return self.fa_mem[self.fa_rp] if self.fa_cnt else 0

    def fbnew(self):
        return self.fb_mem[self.fb_lw] & M16

    def sa_lane(self, j):
        c, s = self.cfg["sa"], self.sa
        w, n = c["lanes"], c["n"]
        if s["valid"]:
            if j >= w:
                return 0
            return bit(s["sr"], n - 1 - j) if c["msb"] else bit(s["sr"], j)
        if c["udf"] == 2:
            return bit(s["hold"], j) if j < w else 0
        return c["udf"] & 1

    def clk(self, k):
        return self.t[k]["wave"] & (0 if (self.cfg["tmr"][k]["gate"] and self.cnt == 0) else 1)

    def ext_lvl(self):
        e = self.cfg["ext"]
        src = [self.evr_e[0], self.evr_e[1], self.evr_e[2], self.evr_e[3], self.evr_t1p, self.evr_t2p,
               self.mb[e["mb"]], self.sig_i[e["sig"]], int(self.fb_cnt == 2), int(any(self.err))]
        return int(any(src[b] for b in e["mask"]))

    def cond(self, k, IN_R):
        c = self.cfg
        if k < 4:
            return self.evr_e[k] | (self.sticky[k] if c["evu"][k]["sticky"] else 0)
        if k >= 16:
            return IN_R[k - 16]
        m = c["match"]
        return [None, None, None, None, self.evr_t1p, self.evr_t1c, self.evr_t2p, self.evr_t2c,
                int(not self.sa["valid"]), self.sb["done"], int(self.cnt == 0),
                self.sb["last"] if c["sbit_sb"] else self.sa_lane(0),
                int(((self.sb["sr"] ^ m["val"]) & m["mask"]) == 0), int(self.fa_cnt != 0),
                int(self.fa_cnt != 0 and bit(self.fa_head(), 16)),
                self.ext_lvl() | (self.ext_st if c["ext"]["sticky"] else 0)][k]

    def pre_ev(self, sel):
        return [self.evr_e[0], self.evr_e[1], self.evr_e[2], self.evr_e[3], self.evr_t1p, self.evr_t2p,
                self.evr_err, self.ext_lvl()][sel]

    def rd_mux(self, off):
        f = self.fb_mem[self.fb_rp] if self.fb_cnt else 0
        h = self.fa_head()
        return {0x01: self.state | (self.halted_eff() << 5) | (self.bp_hit << 6) | (self.ntf[0] << 7)
                | (self.ntf[1] << 8) | (self.ntf[2] << 9) | (self.err[0] << 10) | (self.err[1] << 11) | (self.err[2] << 12),
                0x03: sum(b << i for i, b in enumerate(self.mb)),
                0x06: f & M16,
                0x07: self.fa_cnt | (self.fb_cnt << 4) | (bit(f, 16) << 8),
                0x08: self.entry | sum(b << (1 + i) for i, b in enumerate(self.sticky)) | (self.ext_st << 5) | (bit(h, 16) << 6),
                0x09: self.cnt, 0x0A: self.t["T1"]["cnt"] & M16, 0x0B: self.t["T2"]["cnt"],
                0x0C: self.sa["sr"], 0x0D: self.sb["sr"], 0x0E: h & M16,
                0x0F: sum(b << i for i, b in enumerate(self.evr_e)) | (self.evr_t1p << 4) | (self.evr_t1c << 5)
                | (self.evr_t2p << 6) | (self.evr_t2c << 7) | (self.evr_err << 8)}.get(off, 0)

    def force32(self):
        return self.master is not None and self.master.split0 == 32

    def halted_eff(self):
        return int(bool(self.halted_q or self.force32()))

    # ---------------- one clock
    def tick(self, IN, IN_R, tick_i, acc=None, run_i=0, halt_i=0):
        c = self.cfg
        I = self.instr()
        COND, T, F, PE = I >> 27, (I >> 22) & 31, (I >> 17) & 31, bit(I, 16)
        OSEL, POP, OPA, OPB = (I >> 13) & 7, (I >> 10) & 7, (I >> 5) & 31, I & 31
        force = self.force32()
        heff = self.halted_q | force
        running = int((not heff) or self.step_q)
        self.split0, self.heff0 = self.split(), heff
        act = running & self.entry
        u = [0] * 32                                        # micro-op strobes (two 5-to-32 decoders, ORed)
        if act:
            u[OPA] = 1
            u[OPB] = 1
        (_, SA_LOAD, SA_STEP, SA_STOP, SB_ARM, SB_STEP, SB_PUSH, SB_STOP, T1_GO, T1_STOP, T2_GO, T2_STOP,
         CNT_LDP, CNT_LDF, CNT_LDB, CNT_DEC, CLR0, CLR1, CLR2, CLR3, CLR_EXT, SIG0, SIG1, NTF1, NTF2, NTF3,
         MARK, SA_SKIP, HALT, CNT_INC, CAP, DISP) = u

        # bus decode (clock W)
        wr = acc is not None and acc[0]
        off = acc[1] if acc is not None else 0
        wd = (acc[2] & M16) if acc is not None else 0
        ctrl = wd if (wr and off == 0) else 0
        c_run, c_halt, c_step, c_srst, c_fla, c_flb, c_clr = [bit(ctrl, i) for i in range(7)]

        # ---- sequencer (SC-SEQ-02)
        pre = [c["pre"][k]["en"] and (c["pre"][k]["always"] or PE) and self.pre_ev(c["pre"][k]["sel"]) for k in (0, 1)]
        Cv = self.cond(COND, IN_R)
        if DISP:
            src = [self.sb["sr"], self.fbnew(), self.fa_head() & M16, sum(b << i for i, b in enumerate(IN_R))][c["disp"]["src"]]
            field = (src >> c["disp"]["base"]) & ((1 << c["disp"]["width"]) - 1)
        else:
            field = 0
        nb = (T if Cv else F) | field
        nxt = c["pre"][0]["vec"] if pre[0] else c["pre"][1]["vec"] if pre[1] else nb
        entry_n = 1 if (pre[0] or pre[1]) else int(nxt != self.state)
        take = running and not (pre[0] or pre[1]) and Cv
        consume = [take and COND == k and c["evu"][k]["sticky"] for k in range(4)]
        consume_ext = take and COND == 15 and c["ext"]["sticky"]
        bp_now = running and c["seq"]["bp_en"] and entry_n and nxt == c["seq"]["bp_state"]

        # ---- event units (SC-EVU-01)
        E_n = []
        for e in c["evu"]:
            cur, prev = IN[e["pin"]], IN_R[e["pin"]]
            v = [cur, cur & (1 - prev), (1 - cur) & prev, cur ^ prev][["level", "rise", "fall", "both"].index(e["mode"])]
            if e["qen"]:
                v &= int(IN[e["qpin"]] == e["qlvl"])
            E_n.append(v)
        evsel = lambda i: [self.evr_t1p, self.evr_t1c, self.evr_t2p, self.evr_t2c] [i] if i < 4 else self.evr_e[i - 4]

        # ---- FIFO A consumers (O-02): one pop, priority SA > SKIP > LDF, all see the head
        fa_ne = self.fa_cnt != 0
        head = self.fa_head()

        # ---- SA (SC-SA-01)
        cs, sa = c["sa"], self.sa
        w, n = cs["lanes"], cs["n"]
        sh = evsel(cs["ev"])
        at_last = sa["valid"] and sa["bc"] + w >= n
        grp = sum(self.sa_lane(j) << j for j in range(w)) if sa["valid"] else sa["hold"]
        san = dict(sa)
        sa_pop = 0
        sa_shifted = 0
        if SA_LOAD:
            san["armed"] = 1
            san["valid"] = int(fa_ne)
            if fa_ne:
                san.update(sr=head & M16, bc=0, skip=cs["skip1"])
                sa_pop = 1
        elif SA_STOP:
            san.update(valid=0, armed=0)
        elif SA_STEP or (sh and sa["armed"]):
            if sh and sa["skip"] and not SA_STEP:
                san["skip"] = 0
            elif (not sa["valid"] or at_last) and cs["stream"] and sa["armed"]:
                san["valid"] = int(fa_ne)
                if fa_ne:
                    san.update(sr=head & M16, bc=0, skip=0)
                    sa_pop = 1
                sa_shifted = int(bool(at_last))
            elif at_last:
                san.update(valid=0, armed=0)
                sa_shifted = 1
            elif sa["valid"]:
                san["sr"] = shl16(sa["sr"], w) if cs["msb"] else sa["sr"] >> w
                san["bc"] = sa["bc"] + w
                sa_shifted = 1
        if not san["valid"]:
            san["hold"] = grp
        skip_pop = int(SA_SKIP and not SA_LOAD and fa_ne and not sa_pop)
        ldf_pop = int(CNT_LDF and not CNT_LDP and fa_ne and not sa_pop and not skip_pop)   # LDP beats LDF (SC-ACT-03)
        fa_pop = sa_pop | skip_pop | ldf_pop

        # ---- SB (SC-SB-01, D-SC-7)
        cb, sb = c["sb"], self.sb
        wb, nb_ = cb["lanes"], cb["n"]
        cap = evsel(cb["ev"])
        sbn = dict(sb)
        if cb["stream"]:
            sbn["done"] = 0
        rot = sum(IN_R[(cb["pin"] + i) & 15] << i for i in range(8))          # IN_R rotated by PIN
        smp = rot & ((1 << wb) - 1)
        fbw = []                                                                 # FIFO B write requests in order
        sb_cap = 0
        if SB_ARM:
            sbn.update(bc=0, sr=0, armed=1, done=0)
        elif SB_PUSH:
            if sb["bc"]:
                al = sb["sr"] if cb["msb"] else rev16(shl16(rev16(sb["sr"]), nb_ - sb["bc"]))   # sr >> (N - bc)
                fbw.append(al)
            sbn.update(bc=0, sr=0, done=0)
        elif SB_STOP:
            sbn["armed"] = 0
        elif SB_STEP or (cap and sb["armed"]):
            if cb["msb"]:
                sr = (shl16(sb["sr"], wb) | smp) & ((1 << nb_) - 1)
            else:
                sr = (sb["sr"] >> wb) | shl16(smp, nb_ - wb)                     # same shifter, other input
            sbn["sr"], sbn["last"], sbn["bc"] = sr, smp & 1, min(sb["bc"] + wb, nb_)     # D-SC-16
            sb_cap = 1
            if sbn["bc"] >= nb_:
                sbn["done"] = 1
                if cb["stream"]:
                    fbw.append(sr)
                    sbn["bc"], sbn["sr"] = 0, 0
                else:
                    sbn["armed"] = 0
        if MARK:
            fbw.append((1 << 16) | self.state)
        if CAP:
            fbw.append(self.cnt)

        # ---- FIFO B (§4.12): accepted in order while count + accepted < 2; slot = rp + count + j
        fb_mem, acc_n, fb_lw = list(self.fb_mem), 0, self.fb_lw
        fb_ovr = 0
        for word in fbw:
            if self.fb_cnt + acc_n < 2:
                slot = (self.fb_rp + self.fb_cnt + acc_n) & 1
                fb_mem[slot] = word
                fb_lw = slot
                acc_n += 1
            else:
                fb_ovr = 1
        fb_pop = int(acc is not None and not wr and off == 0x06 and self.fb_cnt != 0)

        # ---- counter (SC-CNT-01)
        cc = c["cnt"]
        fa_empty = 0
        if CNT_LDP:
            cnt_n = cc["pre"]
        elif CNT_LDF:
            cnt_n = head & M16 if fa_ne else self.cnt
            fa_empty = int(not fa_ne)
        elif CNT_LDB:
            cnt_n = self.sb["sr"]
        else:
            hw = [self.evr_e[0], self.evr_e[1], self.evr_e[2], self.evr_e[3], self.evr_t1p, self.evr_t2p, sa_shifted, sb_cap]
            dec = CNT_DEC or (cc["den"] and hw[cc["dsel"]])
            inc = CNT_INC or (cc["ien"] and hw[cc["isel"]])
            cnt_n = self.cnt
            if dec and not inc:
                cnt_n = (self.cnt - 1) & M16 if cc["wrap"] else max(self.cnt - 1, 0)
            elif inc and not dec:
                cnt_n = (self.cnt + 1) & M16 if cc["wrap"] else min(self.cnt + 1, M16)

        # ---- timers (SC-TMR-01, D-SC-6)
        tn, mpv, mcv = {}, {}, {}
        for k, mask, other in (("T1", 0x1FFFF, "T2"), ("T2", M16, "T1")):
            ct, t = c["tmr"][k], self.t[k]
            tk = 1 if ct["psc"] == 0 else tick_i[ct["psc"] - 1]
            mp = int(t["run"] and tk and t["cnt"] == ct["per"] + t["ext"])
            mc = int(t["run"] and tk and t["cnt"] == ct["cmp"])
            mpv[k], mcv[k] = mp, mc
            rsel = [self.evr_e[0], self.evr_e[1], self.evr_e[2], self.evr_e[3],
                    self.evr_t2p if k == "T1" else self.evr_t1p, self.evr_t2c if k == "T1" else self.evr_t1c, 0, 0]
            go = T1_GO if k == "T1" else T2_GO
            stp = T1_STOP if k == "T1" else T2_STOP
            restart = go or (ct["rst_en"] and rsel[ct["rst_sel"]])
            burst_end = ct["gate"] and cnt_n == 0 and self.cnt != 0
            stop = stp or (ct["oneshot"] and mp) or burst_end
            x = dict(t)
            if restart:
                x.update(cnt=ct["rld"], run=1, wave=0)
            else:
                x["run"] = int(t["run"] and not stop)
                if mp:
                    x["cnt"] = 0
                    if ct["frac"]:
                        a = t["acc"] + ct["frac"]
                        x["ext"], x["acc"] = a >> 8, a & 0xFF
                elif x["run"] and tk:
                    x["cnt"] = (t["cnt"] + 1) & mask
                if mc:
                    x["wave"] = 1
                if mp:
                    x["wave"] = 0
            tn[k] = x

        # ---- outputs (SC-OUT-01..05)
        codes = [0] * 6
        if act and POP:
            if OSEL < 6:
                codes[OSEL] = POP
            elif OSEL == 6:
                for k in range(min(cs["lanes"], 6)):
                    codes[k] = POP
            else:
                codes = list(c["pat"][POP]) if POP <= 5 else [3 if POP == 6 else 7] * 6
        on = []
        for k in range(6):
            oc, o = c["out"][k], self.o[k]
            x = dict(o)
            cd = codes[k]
            init_mode = {"IDLE": 0, "Z": 0, "SA": 1, "AUX": 2}[oc["init"]]
            if cd == 1:
                x.update(mode=0, v=0, oe=1)
            elif cd == 2:
                x.update(mode=0, v=1, oe=1)
            elif cd == 3:
                x.update(mode=0, oe=0)
            elif cd == 4:
                x.update(mode=0, v=1 - (o["q"] ^ oc["inv"]), oe=1)
            elif cd == 5:
                x.update(mode=1, oe=1)
            elif cd == 6:
                x.update(mode=2, oe=1)
            elif cd == 7:
                x.update(mode=init_mode, v=oc["idle"], oe=int(oc["init"] != "Z"))
            qoe = x["oe"]
            if x["mode"] == 0:
                val = x["v"]
            elif x["mode"] == 1:
                val = self.sa_lane(oc["lane"])
                if oc["oe_lane"]:
                    qoe = self.sa_lane(oc["lane"] + 1)
            else:
                a = oc["aux"]
                val = [self.clk("T1"), self.clk("T2"), self.sa_lane(0) ^ self.clk("T1"), 0, self.sb["last"],
                       IN_R[c["evu"][0]["pin"]], IN_R[c["evu"][1]["pin"]], 0][a]
            x["q"], x["qoe"] = val ^ oc["inv"], qoe
            on.append(x)
        for k in range(6):                                  # NPART in index order
            oc = c["out"][k]
            if on[k]["mode"] == 2 and oc["aux"] == 3:
                p = k ^ 1
                on[k]["q"] = (1 - (on[p]["q"] ^ c["out"][p]["inv"])) ^ oc["inv"]
        taps_n = sum(self.sa_lane(j) << j for j in range(8))
        tap_oe_n = on[5]["qoe"]

        # ---- FIFO A update
        fa_mem, fa_rp, fa_cnt = list(self.fa_mem), self.fa_rp, self.fa_cnt
        fa_ovr = 0
        push = wr and off in (4, 5)
        if push:
            if self.fa_cnt == 4:
                fa_ovr = 1
            else:
                fa_mem[(self.fa_rp + self.fa_cnt) & 3] = ((off - 4) << 16) | wd
        fa_rp = (self.fa_rp + fa_pop) & 3
        fa_cnt = self.fa_cnt - fa_pop + int(push and not fa_ovr)

        # ---- flags, run control
        new_err = [fa_empty, fb_ovr, fa_ovr]
        err_n = [int(bool((e and not c_clr) or s)) for e, s in zip(self.err, new_err)]
        ack = [bit(wd, i) if (wr and off == 2) else 0 for i in range(3)]
        ntf_n = [int(bool((f and not a) or s)) for f, a, s in zip(self.ntf, ack, (NTF1, NTF2, NTF3))]
        mb_n = [bit(wd, i) for i in range(4)] if (wr and off == 3) else list(self.mb)
        run_src = (c_run or run_i) and not force
        halt_src = halt_i or HALT or bp_now or (c_halt and not c_run) or force
        halted_n = int(bool(halt_src or (self.halted_q and not run_src)))
        step_n = int(bool(c_step and heff and not run_src and not force))
        bp_n = int(bool(bp_now or (self.bp_hit and not (run_src or step_n))))
        sticky_n = [int(bool((self.sticky[k] or self.evr_e[k]) and not (consume[k] or u[16 + k]))) for k in range(4)]
        ext_n = int(bool((self.ext_st or self.ext_lvl()) and not (consume_ext or CLR_EXT)))
        xr_n = wd if wr else self.rd_mux(off)
        cfg_w = wr and 0x10 <= off <= 0x31 and heff
        prog_w = wr and 0x40 <= off <= 0x5F and heff
        if prog_w:
            row = (off - 0x40) >> 1
            ms = self.master
            lent = ms is not None and (ms.split0 == 32 or (ms.split0 == 24 and row < 8))
            if not lent or ms.heff0:
                wv = self.bank[row]
                self.bank[row] = ((wv & M16) | (wd << 16)) if (off & 1) else ((wv & ~M16) | wd)

        # ---- commit (edge)
        if running:
            self.state, self.entry = nxt, entry_n
        self.halted_q, self.step_q, self.bp_hit = halted_n, step_n, bp_n
        self.evr_e, self.evr_t1p, self.evr_t1c = E_n, mpv["T1"], mcv["T1"]
        self.evr_t2p, self.evr_t2c, self.evr_err = mpv["T2"], mcv["T2"], int(any(new_err))
        self.sticky, self.ext_st = sticky_n, ext_n
        self.t, self.cnt, self.sa, self.sb = tn, cnt_n, san, sbn
        self.fa_mem, self.fa_rp, self.fa_cnt = fa_mem, fa_rp, fa_cnt
        self.fb_mem, self.fb_lw = fb_mem, fb_lw
        self.fb_rp = (self.fb_rp + fb_pop) & 1
        self.fb_cnt = self.fb_cnt + acc_n - fb_pop
        self.err, self.ntf, self.mb = err_n, ntf_n, mb_n
        self.sig = [SIG0, SIG1]
        self.o, self.taps, self.tap_oe = on, taps_n, tap_oe_n
        self.xr_q = xr_n
        self.cfg_write = (off, wd) if cfg_w else None
        if c_fla:
            self.fa_cnt = 0
        if c_flb:
            self.fb_cnt = 0
        if c_srst:
            self.soft_reset()

    def soft_reset(self):                                   # SC-WIN-03, §4.16
        c = self.cfg
        self.state, self.entry = c["seq"]["entry"], 1
        self.evr_e, self.evr_t1p, self.evr_t1c, self.evr_t2p, self.evr_t2c, self.evr_err = [0] * 4, 0, 0, 0, 0, 0
        self.sticky, self.ext_st = [0] * 4, 0
        self.t = {k: dict(cnt=0, run=0, wave=0, ext=0, acc=0) for k in ("T1", "T2")}
        self.cnt = 0
        self.sa = dict(sr=0, bc=0, valid=0, armed=0, skip=0, hold=0)
        self.sb = dict(sr=0, bc=0, armed=0, done=0, last=0)
        self.fa_cnt, self.fb_cnt = 0, 0
        for k, oc in enumerate(c["out"]):
            mode = {"IDLE": 0, "Z": 0, "SA": 1, "AUX": 2}[oc["init"]]
            oe = int(oc["init"] != "Z")
            self.o[k] = dict(mode=mode, v=oc["idle"], oe=oe, q=oc["idle"] ^ oc["inv"], qoe=oe)
        self.taps, self.tap_oe = 0, 0
        self.sig = [0, 0]
