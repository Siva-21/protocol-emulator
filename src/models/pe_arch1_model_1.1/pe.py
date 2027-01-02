"""
Protocol Emulator Architecture 1.0 (final) - sub-core assembler + cycle model.
Pure Python reference model used to check the ISA and the example programs.

Timing contract modelled:
  pad -> sync1 -> sync2 (IN) -> IN_R / event register -> state or datapath -> output register -> pad
"""
import re

# ------------------------------------------------------------------ encoding tables
COND_NAMES = ["E0", "E1", "E2", "E3", "T1P", "T1C", "T2P", "T2C",
              "SAD", "SBD", "CNT0", "SBIT", "MATCH", "TXNE", "TXTAG", "EXT"]
PIN_NAMES = [f"ui{i}" for i in range(8)] + [f"uio{i}" for i in range(8)]   # IN[15:0]
OUT_PINS = [f"uo{i}" for i in range(1, 8)] + [f"uio{i}" for i in range(8)]  # 15 output-capable pads

OPS = ["NOP", "SA.LOAD", "SA.STEP", "SA.STOP", "SB.ARM", "SB.STEP", "SB.PUSH", "SB.STOP",
       "T1.GO", "T1.STOP", "T2.GO", "T2.STOP", "CNT.LDP", "CNT.LDF", "CNT.LDB", "CNT.DEC",
       "CLR.E0", "CLR.E1", "CLR.E2", "CLR.E3", "CLR.EXT", "SIG0", "SIG1",
       "NTF1", "NTF2", "NTF3", "MARK", "SA.SKIP", "HALT", "CNT.INC", "CAP", "DISP"]
POPS = {"NOP": 0, "0": 1, "1": 2, "Z": 3, "^": 4, "SA": 5, "AUX": 6, "IDLE": 7}
SHIFT_EVS = ["T1P", "T1C", "T2P", "T2C", "E0", "E1", "E2", "E3"]
RST_EVS = ["E0", "E1", "E2", "E3", "OTHERP", "OTHERC", "NONE6", "NONE7"]
CNT_EVS = ["E0", "E1", "E2", "E3", "T1P", "T2P", "SASH", "SBCAP"]
PRE_EVS = ["E0", "E1", "E2", "E3", "T1P", "T2P", "ERR", "EXT"]
AUX_SRCS = ["CLK1", "CLK2", "MANCH", "NPART", "SBBIT", "E0LVL", "E1LVL", "ZERO"]
EXT_SRCS = ["E0", "E1", "E2", "E3", "T1P", "T2P", "MB", "SIG", "RXFULL", "ERR"]     # OR-mask bits
DISP_SRCS = ["SB", "FBNEW", "FAHEAD", "IN"]
UDF = {"0": 0, "1": 1, "HOLD": 2}


def pin_index(name):
    return PIN_NAMES.index(name)


# ------------------------------------------------------------------ assembler
class Program:
    """Assembles one sub-core program. States are numbered from `.base` (default 0); a pair master may use
    up to 32 states (`.split 24` or `.split 32`), the partner's bank holding states 16 and up."""

    def __init__(self, src):
        self.cfg = default_cfg()
        self.states = []
        self.labels = {}
        self.words = {}
        self._parse(src)

    def _parse(self, src):
        lines = [raw.split(";")[0].strip() for raw in src.splitlines()]
        lines = [ln for ln in lines if ln]
        base = 0
        for ln in lines:
            if ln.startswith(".base"):
                base = int(ln.split()[1])
        self.cfg["seq"]["base"] = base
        idx = base
        for ln in lines:
            if not ln.startswith("."):
                self.labels[ln.split(":")[0].strip()] = idx
                idx += 1
        self.cfg["seq"].setdefault("entry", base)
        for ln in lines:
            if ln.startswith("."):
                self._directive(ln)
        for ln in lines:
            if not ln.startswith("."):
                self._state(ln)
        top = base + len(self.states)
        split = self.cfg["seq"]["split"]
        assert top <= split, f"{top} states but split allows {split}"
        dw = self.cfg["disp"]["width"]
        for i, st in enumerate(self.states):
            if "DISP" in (OPS[st["opa"]], OPS[st["opb"]]):
                assert st["t"] == st["f"] and st["t"] % (1 << dw) == 0, f"{st['label']}: DISP needs an aligned jump"
            self.words[base + i] = encode(st)

    @staticmethod
    def _kv(toks):
        d = {}
        for t in toks:
            if "=" in t:
                k, v = t.split("=", 1)
                d[k.lower()] = v
            else:
                d[t.lower()] = "1"
        return d

    def _directive(self, ln):
        toks = ln.split()
        kind = toks[0]
        c = self.cfg
        if kind == ".out":
            k = int(toks[1][1:])
            d = self._kv(toks[2:])
            o = c["out"][k]
            o["pin"] = d.get("pin")
            o["od"] = d.get("mode", "pp") == "od"
            o["idle"] = int(d.get("idle", "0"))
            o["inv"] = int(d.get("inv", "0"))
            o["aux"] = AUX_SRCS.index(d.get("aux", "CLK1").upper())
            o["init"] = d.get("init", "idle").upper()          # IDLE | SA | AUX | Z
            if "lane" in d:
                o["lane"] = int(d["lane"])
            o["oe_lane"] = int(d.get("oe", "") == "lane")      # OE from SA lane (lane+1)
        elif kind == ".evu":
            k = int(toks[1][1:])
            d = self._kv(toks[2:])
            e = c["evu"][k]
            e["pin"] = pin_index(d["pin"])
            e["mode"] = d.get("edge", "level")
            e["sticky"] = int(d.get("sticky", "0"))
            if "qual" in d:
                qp, ql = d["qual"].split(":")
                e["qen"], e["qpin"], e["qlvl"] = 1, pin_index(qp), int(ql)
        elif kind == ".tmr":
            t = c["tmr"][toks[1]]
            d = self._kv(toks[2:])
            for f in ("per", "cmp", "rld", "psc", "frac"):
                if f in d:
                    t[f] = int(d[f], 0)
            if "rst" in d:
                t["rst_en"], t["rst_sel"] = 1, RST_EVS.index(d["rst"].upper())
            t["oneshot"] = int(d.get("oneshot", "0"))
            t["gate"] = int(d.get("gate", "0"))
        elif kind == ".cnt":
            d = self._kv(toks[1:])
            cc = c["cnt"]
            cc["pre"] = int(d.get("pre", "0"), 0)
            if d.get("dec", "NONE").upper() != "NONE":
                cc["den"], cc["dsel"] = 1, CNT_EVS.index(d["dec"].upper())
            if d.get("inc", "NONE").upper() != "NONE":
                cc["ien"], cc["isel"] = 1, CNT_EVS.index(d["inc"].upper())
            cc["wrap"] = int(d.get("wrap", "0"))
        elif kind == ".shf":
            k = toks[1]
            d = self._kv(toks[2:])
            s = c[k.lower()]
            s["msb"] = d.get("order", "lsb") == "msb"
            s["n"] = int(d.get("n", "8"))
            s["lanes"] = int(d.get("lanes", "1"))
            assert s["lanes"] in (1, 2, 4, 8) and s["n"] % s["lanes"] == 0
            s["ev"] = SHIFT_EVS.index(d.get("ev", "T1P").upper())
            s["stream"] = int(d.get("stream", "0"))
            if k == "SA":
                s["skip1"] = int(d.get("skip1", "0"))
                s["udf"] = UDF[d.get("udf", "0").upper()]
            else:
                s["pin"] = pin_index(d.get("pin", "ui0"))
        elif kind == ".match":
            d = self._kv(toks[1:])
            c["match"]["val"] = int(d.get("val", "0"), 0)
            c["match"]["mask"] = int(d.get("mask", "0"), 0)
        elif kind == ".pre":
            k = int(toks[1][1:])
            d = self._kv(toks[2:])
            p = c["pre"][k]
            p["en"], p["sel"] = 1, PRE_EVS.index(d["ev"].upper())
            p["vec"] = self.labels[d["vec"]]
            p["always"] = int(d.get("always", "0"))
        elif kind == ".ext":
            d = self._kv(toks[1:])
            e = c["ext"]
            e["mask"] = [EXT_SRCS.index(x.upper()) for x in d.get("mask", "").split(",") if x]
            e["mb"] = int(d.get("mb", "0"))
            e["sig"] = int(d.get("sig", "0"))
            e["sticky"] = int(d.get("sticky", "0"))
        elif kind == ".disp":
            d = self._kv(toks[1:])
            c["disp"].update(src=DISP_SRCS.index(d["src"].upper()), width=int(d.get("width", "2")))
            b = d.get("base", "0")
            c["disp"]["base"] = pin_index(b) if b in PIN_NAMES else int(b)
        elif kind == ".pat":
            k = int(toks[1][1:])
            assert 1 <= k <= 5
            d = self._kv(toks[2:])
            codes = [0] * 6
            for o, v in d.items():
                codes[int(o[1:])] = POPS["^"] if v == "^" else POPS[v.upper()]
            c["pat"][k] = codes
        elif kind == ".tap":
            d = self._kv(toks[1:])
            first = OUT_PINS.index(d["pins"].split(":")[0])
            n = int(d["pins"].split(":")[1])
            c["taps"] = [(OUT_PINS[first + j], j) for j in range(n)]   # pad <- SA lane j, OE from O5
        elif kind == ".sbit":
            c["sbit_sb"] = int(toks[1].upper() == "SB")
        elif kind == ".entry":
            c["seq"]["entry"] = self.labels[toks[1]]
        elif kind == ".split":
            c["seq"]["split"] = int(toks[1])
        elif kind == ".base":
            pass
        else:
            raise ValueError("bad directive " + ln)

    def _state(self, ln):
        m = re.match(r"^(\w+)\s*:\s*(.*?)\s*(?:\|(.*))?$", ln)
        lab, ctl, acts = m.group(1), m.group(2), m.group(3) or ""
        st = dict(label=lab, pe=0, osel=0, pop=0, opa=0, opb=0)
        if ctl.startswith("->"):
            tgt = self.labels[ctl[2:].strip()]
            st.update(cond=0, t=tgt, f=tgt)
        else:
            cname, tl, fl = re.match(r"^(\w+)\s*\?\s*(\w+)\s*:\s*(\w+)$", ctl).groups()
            st.update(cond=cond_index(cname), t=self.labels[tl], f=self.labels[fl])
        ops, npin = [], 0
        for a in [x.strip() for x in acts.split(",") if x.strip()]:
            if a == "[PE]":
                st["pe"] = 1
                continue
            pm = re.match(r"^PAT([1-5])$", a)
            if pm:
                npin += 1
                st["osel"], st["pop"] = 7, int(pm.group(1))
                continue
            pm = re.match(r"^ALL=(Z|IDLE)$", a)
            if pm:
                npin += 1
                st["osel"], st["pop"] = 7, 6 if pm.group(1) == "Z" else 7
                continue
            pm = re.match(r"^(O\d|LANES)\s*(=\s*(\S+)|\^)$", a)
            if pm:
                npin += 1
                tgt = pm.group(1)
                st["osel"] = 6 if tgt == "LANES" else int(tgt[1:])
                st["pop"] = POPS["^"] if pm.group(2) == "^" else POPS[pm.group(3).upper()]
                continue
            ops.append(OPS.index(a.upper()))
        assert npin <= 1, f"{lab}: more than one pin action"
        assert len(ops) <= 2, f"{lab}: more than two ops"
        ops += [0, 0]
        st["opa"], st["opb"] = ops[0], ops[1]
        self.states.append(st)


def cond_index(name):
    n = name.upper()
    if n in COND_NAMES:
        return COND_NAMES.index(n)
    return 16 + PIN_NAMES.index(name.lower())


def encode(st):
    """[31:27] COND [26:22] T [21:17] F [16] PE [15:13] OSEL [12:10] POP [9:5] OPA [4:0] OPB"""
    w = (st["cond"] << 27) | (st["t"] << 22) | (st["f"] << 17) | (st["pe"] << 16)
    w |= (st["osel"] << 13) | (st["pop"] << 10) | (st["opa"] << 5) | st["opb"]
    assert w < (1 << 32)
    return w


def decode(w):
    return dict(cond=(w >> 27) & 31, t=(w >> 22) & 31, f=(w >> 17) & 31, pe=(w >> 16) & 1,
                osel=(w >> 13) & 7, pop=(w >> 10) & 7, opa=(w >> 5) & 31, opb=w & 31)


def default_cfg():
    return dict(
        seq=dict(split=16),
        pre=[dict(en=0, sel=0, vec=0, always=0) for _ in range(2)],
        evu=[dict(pin=0, mode="level", sticky=0, qen=0, qpin=0, qlvl=0) for _ in range(4)],
        tmr={k: dict(per=0, cmp=0xFFFF, rld=0, psc=0, frac=0, rst_en=0, rst_sel=0, oneshot=0, gate=0)
             for k in ("T1", "T2")},
        cnt=dict(pre=0, den=0, dsel=0, ien=0, isel=0, wrap=0),
        sa=dict(msb=False, n=8, lanes=1, ev=0, stream=0, skip1=0, udf=0),
        sb=dict(msb=False, n=8, lanes=1, ev=0, stream=0, pin=0),
        match=dict(val=0, mask=0),
        ext=dict(mask=[], mb=0, sig=0, sticky=0),
        disp=dict(src=0, base=0, width=2),
        pat={k: [0] * 6 for k in range(1, 6)},
        taps=[], sbit_sb=0,
        out=[dict(pin=None, od=False, idle=0, inv=0, aux=0, init="IDLE", oe_lane=0) for _ in range(6)],
    )


# ------------------------------------------------------------------ sub-core cycle model
class SubCore:
    FIFO_A_DEPTH = 4
    FIFO_B_DEPTH = 2

    def __init__(self, prog, index=0):
        self.p = prog
        self.c = prog.cfg
        self.index = index
        self.bank = [0] * 16
        self.partner = None          # set by the chip for a pair master that borrows states 16..31
        self.fa, self.fb = [], []
        self.fb_last = 0
        self.errors = set()
        self.notify = [0, 0, 0]
        self.mailbox = [0, 0, 0, 0]
        self.sig_in = [0] * 8
        self.halted = False
        self.soft_reset()

    def fetch(self, s):
        return self.bank[s] if s < 16 else self.partner.bank[s - 16]

    def soft_reset(self):
        c = self.c
        self.state = c["seq"]["entry"]
        self.entry = 1
        self.halted = False
        self.fa, self.fb = [], []                      # soft reset flushes both FIFOs
        self.ev = dict(E=[0] * 4, T1P=0, T1C=0, T2P=0, T2C=0, ERR=0)
        self.sticky = [0] * 4
        self.ext_sticky = 0
        self.tm = {k: dict(run=0, c=0, w=0, acc=0, ext=0) for k in ("T1", "T2")}
        self.cnt = 0
        self.sa = dict(sr=0, bc=0, valid=0, skip=0, armed=0, hold=0)
        self.sb = dict(sr=0, bc=0, armed=0, done=0, last=0)
        self.out = []
        for o in c["out"]:
            mode, v, oe = self.init_source(o)
            self.out.append(dict(mode=mode, v=v, oe=oe, qv=v ^ o["inv"], qoe=oe))
        self.taps_q = [(0, 0)] * 8
        self.sig_out = [0, 0]

    @staticmethod
    def init_source(o):
        src = o["init"]
        return {"IDLE": "VAL", "Z": "VAL", "SA": "SA", "AUX": "AUX"}[src], o["idle"], 0 if src == "Z" else 1

    # ---- helpers
    def sa_group(self, sa=None):
        s, cs = sa or self.sa, self.c["sa"]
        n, w = cs["n"], cs["lanes"]
        if cs["msb"]:
            g = (s["sr"] >> (n - w)) & ((1 << w) - 1)
            return int(f"{g:0{w}b}"[::-1], 2) if w > 1 else g        # lane 0 = most significant bit
        return s["sr"] & ((1 << w) - 1)

    def sa_out(self, lane=0):
        s, cs = self.sa, self.c["sa"]
        if s["valid"]:
            return (self.sa_group() >> lane) & 1
        if cs["udf"] == 2:
            return (s["hold"] >> lane) & 1
        return cs["udf"]

    def out_lane(self, k):
        o = self.c["out"][k]
        return o.get("lane", k % self.c["sa"]["lanes"])

    def timer_comb(self, k, gtick):
        t, ct = self.tm[k], self.c["tmr"][k]
        tick = 1 if ct["psc"] == 0 else gtick[ct["psc"]]
        per = ct["per"] + t["ext"]
        mp = t["run"] and tick and t["c"] == per
        mc = t["run"] and tick and t["c"] == ct["cmp"]
        return tick, int(bool(mp)), int(bool(mc))

    def ext_level(self):
        e = self.c["ext"]
        v = 0
        for b in e["mask"]:
            s = EXT_SRCS[b]
            if s[0] == "E" and s[1].isdigit():
                v |= self.ev["E"][int(s[1])]
            elif s in ("T1P", "T2P"):
                v |= self.ev[s]
            elif s == "MB":
                v |= self.mailbox[e["mb"]]
            elif s == "SIG":
                v |= self.sig_in[e["sig"]]
            elif s == "RXFULL":
                v |= int(len(self.fb) >= self.FIFO_B_DEPTH)
            elif s == "ERR":
                v |= int(bool(self.errors))
        return v

    def conditions(self, IN_R):
        c, ev = self.c, self.ev
        C = [0] * 32
        for k in range(4):
            C[k] = ev["E"][k] | (self.sticky[k] if c["evu"][k]["sticky"] else 0)
        C[4], C[5], C[6], C[7] = ev["T1P"], ev["T1C"], ev["T2P"], ev["T2C"]
        C[8] = int(not self.sa["valid"])
        C[9] = self.sb["done"]
        C[10] = int(self.cnt == 0)
        C[11] = self.sb["last"] if c["sbit_sb"] else self.sa_out()
        m = c["match"]
        C[12] = int(((self.sb["sr"] ^ m["val"]) & m["mask"]) == 0)
        C[13] = int(len(self.fa) > 0)
        C[14] = int(len(self.fa) > 0 and self.fa[0][1] == 1)
        C[15] = self.ext_level() | (self.ext_sticky if c["ext"]["sticky"] else 0)
        for k in range(16):
            C[16 + k] = IN_R[k]
        return C

    def aux_val(self, k, IN_R):
        o = self.c["out"][k]
        a = AUX_SRCS[o["aux"]]
        clk = lambda t: self.tm[t]["w"] & (0 if (self.c["tmr"][t]["gate"] and self.cnt == 0) else 1)
        if a == "CLK1":
            return clk("T1")
        if a == "CLK2":
            return clk("T2")
        if a == "MANCH":
            return self.sa_out() ^ clk("T1")
        if a == "SBBIT":
            return self.sb["last"]
        if a == "E0LVL":
            return IN_R[self.c["evu"][0]["pin"]]
        if a == "E1LVL":
            return IN_R[self.c["evu"][1]["pin"]]
        return 0     # NPART is resolved after all outputs (same-cycle complement)

    def disp_field(self, IN_R):
        d = self.c["disp"]
        src = DISP_SRCS[d["src"]]
        if src == "SB":
            v = self.sb["sr"]
        elif src == "FBNEW":
            v = self.fb_last
        elif src == "FAHEAD":
            v = self.fa[0][0] if self.fa else 0
        else:
            v = sum(IN_R[i] << i for i in range(16))
        return (v >> d["base"]) & ((1 << d["width"]) - 1)

    def pre_event(self, sel):
        s = PRE_EVS[sel]
        if s.startswith("E"):
            return self.ev["E"][int(s[1])]
        if s == "ERR":
            return self.ev["ERR"]
        if s == "EXT":
            return self.ext_level()
        return self.ev[s]

    # ---- one clock
    def tick(self, IN, IN_R, gtick):
        """IN: sync2 outputs (newest), IN_R: IN registered one more stage (aligned with event reg)."""
        c = self.c
        st = decode(self.fetch(self.state))
        C = self.conditions(IN_R)
        running = not self.halted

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
                nxt |= self.disp_field(IN_R)                       # 2- or 3-bit multi-way branch
            entry_n = 1 if nxt != self.state else 0
        consume = None
        if pre_hit is None and cond and st["cond"] < 4 and c["evu"][st["cond"]]["sticky"]:
            consume = st["cond"]
        consume_ext = pre_hit is None and cond and st["cond"] == 15 and c["ext"]["sticky"]

        tcomb = {k: self.timer_comb(k, gtick) for k in ("T1", "T2")}

        # ---- event units (comb, for next event register)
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

        # ---- SA (armed by SA.LOAD; stream mode keeps reloading at word boundaries until SA.STOP)
        sa, cs = dict(self.sa), c["sa"]
        sh_ev = evsel(SHIFT_EVS[cs["ev"]])
        at_last = sa["valid"] and (sa["bc"] + cs["lanes"] >= cs["n"])
        cur_group = self.sa_group() if sa["valid"] else sa["hold"]
        sa_shifted = 0
        if "SA.LOAD" in ops:
            sa["armed"] = 1
            if fa:
                sa.update(sr=fa.pop(0)[0], bc=0, valid=1, skip=cs["skip1"])
            else:
                sa["valid"] = 0
        elif "SA.STOP" in ops:
            sa.update(valid=0, armed=0)
        elif ("SA.STEP" in ops) or (sh_ev and sa["armed"]):
            if sh_ev and sa["skip"] and "SA.STEP" not in ops:
                sa["skip"] = 0
            elif (not sa["valid"] or at_last) and cs["stream"] and sa["armed"]:
                if fa:
                    sa.update(sr=fa.pop(0)[0], bc=0, valid=1, skip=0)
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
            sa["hold"] = cur_group                         # udf=hold keeps the last presented lanes
        if "SA.SKIP" in ops and fa and "SA.LOAD" not in ops:
            fa.pop(0)

        # ---- SB
        sb, cb = dict(self.sb), c["sb"]
        cap_ev = evsel(SHIFT_EVS[cb["ev"]])
        sb["done"] = sb["done"] if not cb["stream"] else 0
        fb = list(self.fb)
        fb_last = self.fb_last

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
            if sb["bc"]:                                   # pushing an empty shifter is a no-op
                push_b(sb["sr"] >> (cb["n"] - sb["bc"]) if not cb["msb"] else sb["sr"])
            sb.update(bc=0, sr=0, done=0)
        elif "SB.STOP" in ops:
            sb["armed"] = 0
        elif ("SB.STEP" in ops) or (cap_ev and sb["armed"]):
            w, n = cb["lanes"], cb["n"]
            smp = 0
            for i in range(w):
                smp |= IN_R[cb["pin"] + i] << i
            if cb["msb"]:
                sb["sr"] = ((sb["sr"] << w) | smp) & ((1 << n) - 1)
            else:
                sb["sr"] = (sb["sr"] >> w) | (smp << (n - w))
            sb["last"] = smp & 1
            sb["bc"] += w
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
            push_b(self.cnt)                               # input capture: counter value into FIFO B

        # ---- counter (up/down; wrap or saturate)
        cn, cc = self.cnt, c["cnt"]
        if "CNT.LDP" in ops:
            cn = cc["pre"]
        elif "CNT.LDF" in ops:
            if fa:
                cn = fa.pop(0)[0]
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
            burst_end = ct["gate"] and cn == 0 and self.cnt != 0      # burst: counter reaching 0 stops it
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
                        t["c"] += 1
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

        for i in (1, 2, 3):
            if f"NTF{i}" in ops:
                self.notify[i - 1] = 1
        sig_out = [int("SIG0" in ops), int("SIG1" in ops)]
        if "HALT" in ops:
            self.halted = True

        # ---- outputs: per-output pin codes (one output, the lane group, or a pattern of six), then registers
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
                codes = [3 if pop == 6 else 7] * 6         # all release / all idle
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
                    oe_q = self.sa_out(lane + 1)                # value/OE pair from two lanes
            else:
                val = self.aux_val(k, IN_R)
            s["qv"], s["qoe"] = val ^ oc["inv"], oe_q
            out_n.append(s)
        for k, s in enumerate(out_n):                           # NOT-partner, same clock as the partner
            oc = c["out"][k]
            if s["mode"] == "AUX" and AUX_SRCS[oc["aux"]] == "NPART":
                s["qv"] = (1 - (out_n[k ^ 1]["qv"] ^ c["out"][k ^ 1]["inv"])) ^ oc["inv"]
        taps_q = [(self.sa_out(j), out_n[5]["qoe"]) for j in range(8)]   # registered SA taps, OE from O5

        self.errors |= new_err
        err_ev = int(bool(new_err))

        # ---- commit
        if running:
            self.state, self.entry = nxt, entry_n
        self.sa, self.sb, self.cnt, self.tm = sa, sb, cn, tm_next
        self.fa, self.fb, self.fb_last = fa, fb, fb_last
        self.sticky, self.ext_sticky = sticky, ext_sticky
        self.out, self.sig_out, self.taps_q = out_n, sig_out, taps_q
        self.ev = dict(E=E_next, T1P=tcomb["T1"][1], T1C=tcomb["T1"][2],
                       T2P=tcomb["T2"][1], T2C=tcomb["T2"][2], ERR=err_ev)

    # host / main-core side
    def push(self, data, tag=0):
        if len(self.fa) >= self.FIFO_A_DEPTH:
            return False
        self.fa.append((data, tag))
        return True

    def pop(self):
        return self.fb.pop(0) if self.fb else None

    def flush(self, a=True, b=False):
        """CTRL.FLUSH_A / FLUSH_B: empty a FIFO while the sub-core keeps running"""
        if a:
            self.fa = []
        if b:
            self.fb = []


# ------------------------------------------------------------------ chip harness: sub-cores + pin layer
class Chip:
    """Chip(prog) runs one program on sub-core 0; Chip({0: progA, 1: progB, ...}) runs several.
    A pair master (sub-core 0 or 2) with `.split 24|32` borrows its partner's bank for states 16 and up."""

    def __init__(self, progs):
        if isinstance(progs, Program):
            progs = {0: progs}
        self.scs = {n: SubCore(p, n) for n, p in progs.items()}
        for n, sc in self.scs.items():
            for s, w in sc.p.words.items():
                if s < 16:
                    assert sc.bank[s] == 0, "bank collision"
                    sc.bank[s] = w
        for n, sc in self.scs.items():
            split = sc.c["seq"]["split"]
            if split > 16:
                assert n in (0, 2), "only sub-cores 0 and 2 can borrow states"
                partner = self.scs.get(n + 1) or SubCore(Program(""), n + 1)
                self.scs.setdefault(n + 1, partner)
                sc.partner = partner
                if split == 32 or not partner.p.words:
                    partner.halted = True                  # partner gave its whole bank away
                for s, w in sc.p.words.items():
                    if s >= 16:
                        assert partner.bank[s - 16] == 0, "partner state collision"
                        partner.bank[s - 16] = w
                if split == 24:
                    assert all(s >= 8 for s in partner.p.words), "partner keeps states 8-15 in a 24/8 split"
            if sc.c["taps"]:
                assert n in (0, 2), "parallel taps exist on sub-cores 0 and 2"
        self.sc = self.scs[min(self.scs)]
        self.s1 = self.s2 = self.r = [1] * 16
        self.g = 0
        self.cycle = 0
        self.primed = False

    def pads_out(self):
        """{pad: (value, oe)} driven through the pin layer"""
        res = {}
        for sc in self.scs.values():
            for k, oc in enumerate(sc.c["out"]):
                if oc["pin"] is None:
                    continue
                o = sc.out[k]
                v, oe = o["qv"], o["qoe"]
                res[oc["pin"]] = ((0, 1) if (oe and v == 0) else (1, 0)) if oc["od"] else (v, oe)
            for pad, j in sc.c["taps"]:
                res[pad] = sc.taps_q[j]
        return res

    def step(self, pad_in):
        """pad_in: list of 16 resolved input pad levels (ui0-7, uio0-7). One clock edge."""
        if not self.primed:                       # edge detectors primed at reset: no spurious edges
            self.s1 = self.s2 = self.r = list(pad_in)
            self.primed = True
        gt = {1: int(self.g % 16 == 0), 2: int(self.g % 256 == 0), 3: int(self.g % 4096 == 0)}
        sigs = []
        for sc in self.scs.values():
            sigs += sc.sig_out
        sigs = (sigs + [0] * 8)[:8]
        for sc in self.scs.values():
            sc.sig_in = sigs
            sc.tick(self.s2, self.r, gt)
        self.r, self.s2, self.s1 = list(self.s2), list(self.s1), list(pad_in)
        self.g += 1
        self.cycle += 1
