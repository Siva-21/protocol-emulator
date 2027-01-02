"""Main-core subsystem reference model 1.1 (project-owned, 14 Nov 2026).

Main core + SRAM (RM_IHPSG13_1P_512x16) + CRC / bit-stream unit, clock by clock, as the RTL of
impl-spec-mcu-subsys.md builds it. Extends mc.py (Architecture 1.0) with the owner decisions in
claude/mcu-subsys-decisions.md:
  A-CHG-5  CRC DATA bit count          A-CHG-6  LDB / STB (ops E / F)
  A-CHG-7  bit-stream unit             A-CHG-8  local accesses run concurrently with host traffic elsewhere
  A-CHG-9  host SRAM read vs core LD/ST costs +2                A-CHG-10 POLY / CFG readable
  D-MC-1 SHI type 3 = SRA  D-MC-2 SYS fn 5-63 = NOP  D-MC-3 9-bit PC  D-MC-4 SRAM output is the IR
  D-MC-7 a pending load completes while halted                 D-MC-11 prefetch while halted
  D-MC-13 a redirect still reads pc + 1 (discarded)            §8.4 shift-register bit selection
Subsystem.sig holds the signal-level record of the last clock (impl-spec §12.2) for RTL comparison.
Bus convention: an access issued in clock t takes effect at the edge ending t; read data is used in t+1.
Harness order per clock: core.tick(...) then the sub-cores' step (as in test_system.py).
"""
import re

R_FN = {"ADD": 0, "SUB": 1, "AND": 2, "OR": 3, "XOR": 4, "SLL": 5, "SRL": 6, "SRA": 7}
OPC = {"ADDI": 1, "SHI": 2, "ANDI": 3, "LD": 4, "ST": 5, "BEQ": 6, "BNE": 7, "LI": 8, "LIH": 9,
       "JMP": 10, "JAL": 11, "SYS": 12, "BLTU": 13, "LDB": 14, "STB": 15}
SYS_FN = {"JR": 0, "WAIT": 1, "HALT": 2, "IRQ": 3, "NOP": 4}
SH_T = {"SLL": 0, "SRL": 1, "SRA": 2}
MEM_OPS = ("LD", "ST", "LDB", "STB")


def assemble(src, consts=None):
    """mc.py assembler plus LDB / STB. SHI type 3 is rejected (D-MC-1)."""
    consts = dict(consts or {})
    lines = []
    for raw in src.splitlines():
        ln = raw.split(";")[0].strip()
        if not ln:
            continue
        if ln.endswith(":"):
            consts[ln[:-1]] = len(lines)
            continue
        if ":" in ln:
            lab, ln = ln.split(":", 1)
            consts[lab.strip()] = len(lines)
            ln = ln.strip()
        lines.append(ln)

    def val(x):
        x = x.strip()
        return consts[x] if x in consts else int(x, 0)

    def reg(x):
        return int(x.strip().lower().lstrip("r"))

    words = []
    for pc, ln in enumerate(lines):
        m = ln.split(None, 1)
        op = m[0].upper()
        args = [a.strip() for a in re.split(r",(?![^\[]*\])", m[1])] if len(m) > 1 else []
        if op in R_FN:
            rd, rs, rt = map(reg, args)
            w = (rd << 9) | (rs << 6) | (rt << 3) | R_FN[op]
        elif op in ("ADDI", "ANDI"):
            rd, rs, im = reg(args[0]), reg(args[1]), val(args[2])
            w = (OPC[op] << 12) | (rd << 9) | (rs << 6) | (im & 63)
        elif op == "SHI":
            rd, rs = reg(args[0]), reg(args[1])
            t, amt = args[2].split()
            w = (OPC[op] << 12) | (rd << 9) | (rs << 6) | (SH_T[t.upper()] << 4) | (val(amt) & 15)
        elif op in MEM_OPS:
            rd = reg(args[0])
            mm = re.match(r"\[\s*(r\d)\s*(?:\+\s*(\w+))?\s*\]", args[1])
            rs, off = reg(mm.group(1)), val(mm.group(2) or "0")
            assert 0 <= off < 64, ln
            w = (OPC[op] << 12) | (rd << 9) | (rs << 6) | off
        elif op in ("BEQ", "BNE", "BLTU"):
            rd, rs, tgt = reg(args[0]), reg(args[1]), val(args[2])
            off = tgt - (pc + 1)
            assert -32 <= off < 32, (ln, off)
            w = (OPC[op] << 12) | (rd << 9) | (rs << 6) | (off & 63)
        elif op == "LI":
            rd, im = reg(args[0]), val(args[1])
            assert -256 <= im < 256, ln
            w = (OPC[op] << 12) | (rd << 9) | (im & 511)
        elif op == "LIH":
            rd, im = reg(args[0]), val(args[1])
            w = (OPC[op] << 12) | (rd << 9) | (im & 255)
        elif op in ("JMP", "JAL"):
            off = val(args[0]) - (pc + 1)
            w = (OPC[op] << 12) | (off & 4095)
        elif op in SYS_FN:
            rd = reg(args[0]) if op == "WAIT" else 0
            rs = reg(args[1]) if op == "WAIT" else (reg(args[0]) if op == "JR" else 0)
            w = (OPC["SYS"] << 12) | (rd << 9) | (rs << 6) | SYS_FN[op]
        else:
            raise ValueError(ln)
        words.append(w)
    return words, consts


def sx(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def is_local(a):
    """Subsystem target range: SRAM 0x0000-0x01FF, CRC / bit-stream 0x1C10-0x1C1F."""
    return a < 0x200 or 0x1C10 <= a <= 0x1C1F


class BitStreamCRC:
    """CRC unit (A-CHG-5) with the bit-stream unit (A-CHG-7). One bit per clock."""
    def __init__(self):
        self.poly, self.wm1, self.reflect, self.val = 0, 7, 0, 0
        self.sr, self.n = 0, 0                         # data shift register, bits left
        self.en, self.rx, self.k6, self.nrzi, self.pmsb = 0, 0, 0, 0, 0
        self.out = 0
        self.clear()

    def clear(self):
        """BS_CTL[0]: packer, run counter, stuff flag, NRZI level and flags. OUT data is kept (only outv clears)."""
        self.run, self.ins, self.lvl = 0, 0, 1
        self.pk, self.pkn, self.outv, self.ovr, self.serr = 0, 0, 0, 0, 0

    @property
    def busy(self):
        return self.n > 0 or self.ins

    def _crc(self, b):
        W = self.wm1 + 1
        if self.reflect:
            fb = (self.val & 1) ^ b
            self.val = (self.val >> 1) ^ (self.poly if fb else 0)
        else:
            fb = ((self.val >> (W - 1)) & 1) ^ b
            self.val = ((self.val << 1) & ((1 << W) - 1)) ^ (self.poly if fb else 0)
        self.val &= 0xFFFFFFFF

    def _emit(self, b, popped):
        if self.pmsb:
            self.pk = ((self.pk << 1) | b) & 0xFFFF
        else:
            self.pk |= b << self.pkn
        self.pkn += 1
        if self.pkn == 16:
            if self.outv and not popped:
                self.ovr = 1
            self.out, self.outv, self.pk, self.pkn = self.pk, 1, 0, 0
            return True
        return False

    def step(self, popped):
        """Advance one clock (state at the start of the clock); returns True if OUT was loaded."""
        K = 6 if self.k6 else 5
        loaded = False
        if self.ins:                                           # TX: inserted stuff bit
            self.ins, self.run = 0, 0
            b = 0
            if self.nrzi:
                self.lvl ^= 1
                b = self.lvl
            loaded = self._emit(b, popped)
        elif self.n:
            if self.reflect:                                   # spec §8.4: shift-register form
                b, self.sr = self.sr & 1, self.sr >> 1
            else:
                b, self.sr = (self.sr >> 7) & 1, (self.sr << 1) & 0xFF
            self.n -= 1
            if not self.en:
                self._crc(b)
            elif not self.rx:                                  # TX
                self._crc(b)
                self.run = self.run + 1 if b else 0
                if self.run == K:
                    self.ins = 1
                if self.nrzi:
                    if b == 0:
                        self.lvl ^= 1
                    b = self.lvl
                loaded = self._emit(b, popped)
            else:                                              # RX
                if self.nrzi:
                    b, self.lvl = int(b == self.lvl), b
                if self.run == K:                              # stuff bit: drop
                    self.serr |= b
                    self.run = 0
                else:
                    self._crc(b)
                    self.run = self.run + 1 if b else 0
                    loaded = self._emit(b, popped)
        if popped and not loaded:
            self.outv = 0

    def read(self, off):
        """Read data (no side effects here; the BS_OUT pop is applied in step())."""
        return {0x10: self.poly & 0xFFFF, 0x11: self.poly >> 16, 0x12: self.wm1 | (self.reflect << 5),
                0x14: self.val & 0xFFFF, 0x15: self.val >> 16,
                0x16: self.en | (self.rx << 1) | (self.k6 << 2) | (self.nrzi << 3) | (self.pmsb << 4),
                0x17: self.pkn | (self.outv << 5) | (self.ovr << 6) | (self.serr << 7),
                0x18: self.out, 0x19: self.pk}.get(off, 0)

    def write(self, off, v):
        if off == 0x10:
            self.poly = (self.poly & 0xFFFF0000) | v
        elif off == 0x11:
            self.poly = (self.poly & 0xFFFF) | (v << 16)
        elif off == 0x12:
            self.wm1, self.reflect = v & 31, (v >> 5) & 1
        elif off == 0x13:
            n = (v >> 8) & 7 or 8
            self.sr, self.n = (v & 0xFF) if self.reflect else ((v & 0xFF) << (8 - n)) & 0xFF, n
        elif off == 0x14:
            self.val = (self.val & 0xFFFF0000) | v
        elif off == 0x15:
            self.val = (self.val & 0xFFFF) | (v << 16)
        elif off == 0x16:
            self.en, self.rx, self.k6, self.nrzi, self.pmsb = [(v >> i) & 1 for i in range(5)]
        elif off == 0x17 and v & 1:
            self.clear()

    def waits(self, off, is_write):
        """CRC-04: DATA write or VAL read while busy holds the access."""
        return self.busy and ((is_write and off == 0x13) or (not is_write and off in (0x14, 0x15)))


class Subsystem:
    """pe_mcu_subsys: one call to tick() = one clock."""
    def __init__(self, words, subcores, sram_init=None):
        self.mem = [0] * 512
        for i, w in enumerate(words):
            self.mem[i] = w
        for a, v in (sram_init or {}).items():
            self.mem[a] = v
        self.sc = subcores
        self.bs = BitStreamCRC()
        self.r = [0] * 8
        self.pc, self.irv, self.dout = 0, 0, 0
        self.ldp = None                 # pending load: (rd, kind, byte_select)
        self.rdata = 0                  # registered read data (bus / local)
        self.ext_pending = None         # external side effect, applied at the next tick (edge of the issuing clock)
        self.run = True                 # mc_run from sys_ctrl
        self.own_run = True             # standalone: HALT clears run as sys_ctrl would
        self.halted = False
        self.halt_pulse = self.irq_pulse = 0
        self.doorbell = 0
        self.host_rdata = None          # host read data, valid in the clock after acceptance
        self.clk = 0
        self.instr = 0
        self.t_rdata_next = None        # host read data presented on t_rdata_o in the next clock
        self.sig = {}                   # signal-level record of the last clock (trace())
        self.log = []                   # (clock, pc) of executed instructions

    # ---- external bus (sub-core windows; everything else unmapped / sys_ctrl not modelled) ----
    def _ext_read(self, a):
        if 0x1000 <= a < 0x1200:
            s, off = self.sc[(a - 0x1000) >> 7], a & 0x7F
            if off == 0x06:
                return (s.fb[0][0] if s.fb else 0), ("pop", s)
            if off == 0x07:
                head_tag = s.fb[0][1] if s.fb else 0
                return len(s.fa) | (len(s.fb) << 4) | (head_tag << 8), None
        if a == 0x1C05:
            return self.events(), None
        return 0, None

    def _ext_write(self, a, v):
        if 0x1000 <= a < 0x1200:
            s, off = self.sc[(a - 0x1000) >> 7], a & 0x7F
            if off in (0x04, 0x05):
                return ("push", s, v, off - 0x04)
            if off == 0x00 and v & 56:
                return ("ctrl", s, v)
        if a == 0x1C04:
            return ("db", v & 1)
        return None

    def _apply_ext(self, e):
        if e is None:
            return
        if e[0] == "push":
            assert e[1].push(e[2], e[3]), "FIFO A overflow"
        elif e[0] == "pop":
            e[1].pop()
        elif e[0] == "ctrl":
            s, v = e[1], e[2]
            if v & 48:
                s.flush(bool(v & 16), bool(v & 32))
            if v & 8:
                s.soft_reset()
        elif e[0] == "db":
            self.doorbell = e[1]

    def events(self):
        ev = 0
        for n, s in enumerate(self.sc):
            ev |= int(len(s.fa) < s.FIFO_A_DEPTH) << n
            ev |= int(len(s.fb) > 0) << (4 + n)
            ev |= int(any(s.notify)) << (8 + n)
            ev |= int(bool(getattr(s, "halted", False) or getattr(s, "errors", None))) << 14
        ev |= self.doorbell << 12
        ev |= int(not self.bs.busy) << 13
        ev |= self.bs.outv << 15
        return ev

    # ---- one clock ----
    def tick(self, host=None):
        """host: None or (is_write, addr, wdata) presented this clock by the host link.
        Returns True if the host access was accepted (False = wait, BUS-06 / CRC-04)."""
        self._apply_ext(self.ext_pending)            # side effects of the previous clock's bus access
        self.ext_pending = None
        self.halt_pulse = self.irq_pulse = 0
        R = self.r
        self.dout_start = self.dout
        hw, ha, hd = host if host else (None, None, None)
        t_rdata_out, self.t_rdata_next = self.t_rdata_next, None
        state = "WB" if self.ldp else "HALTED" if not self.run else "FETCH" if not self.irv else "EXEC"
        rfw = []                                      # register-file writes this clock
        mport = None                                  # (dir, addr, wdata, accepted)
        stall = None
        h_sram = host is not None and ha < 0x200
        h_crc = host is not None and 0x1C10 <= ha <= 0x1C1F
        h_ext = host is not None and not (h_sram or h_crc)
        host_ok = True
        if h_crc and self.bs.waits(ha & 0x3F, hw):
            host_ok, h_crc = False, False
        t_wready = not (host is not None and hw and 0x1C10 <= ha <= 0x1C1F and self.bs.waits(ha & 0x3F, True))
        t_rready = not (host is not None and not hw and 0x1C10 <= ha <= 0x1C1F and self.bs.waits(ha & 0x3F, False))
        port = None                                  # SRAM operation this clock
        local_w = None                               # local CRC write (applied at the edge)
        pop = False
        rdata_next = None
        if h_sram:
            port = ("W", ha, hd, 0xFFFF) if hw else ("R", ha)
            if not hw:
                self.host_rdata = ("pending",)
        elif h_crc:
            off = ha & 0x3F
            if hw:
                local_w = (off, hd)
            else:
                self.host_rdata = ("crc", self.bs.read(off))
                self.t_rdata_next = self.host_rdata[1]
                pop = off == 0x18
        elif h_ext:
            pass                                      # host owns the chip bus this clock
        port_free = port is None
        pc_n, irv_n, ldp_n = self.pc, self.irv, None
        fetch = False
        discard = False                               # D-MC-13: redirect still fetches pc + 1, word discarded

        if self.ldp:                                  # writeback clock of a load (also while halted, D-MC-7)
            rd, kind, bsel = self.ldp
            v = self.dout if kind == "sram" else self.rdata
            if bsel is not None:
                v = (v >> (8 * bsel)) & 0xFF
            if rd:
                R[rd] = v & 0xFFFF
                rfw.append((rd, R[rd]))
            if self.run and port_free:
                fetch = True
            irv_n = 0
        elif not self.run:
            if not self.irv and port_free:            # D-MC-11: prefetch while halted
                fetch = True
        elif not self.irv:
            if port_free:
                fetch = True
        else:
            w = self.dout
            op, rd, rs, rt = w >> 12, (w >> 9) & 7, (w >> 6) & 7, (w >> 3) & 7
            nxt = None                                # None = stall (instruction not executed)
            res = None
            if op in (4, 5, 14, 15):
                a = (R[rs] + (w & 63)) & 0xFFFF
                byte = op >= 14
                if byte or a < 0x200:                 # SRAM
                    if not port_free:
                        stall = "host SRAM"
                    if port_free:
                        wa = (a >> 1) & 0x1FF if byte else a
                        if op in (4, 14):
                            port = ("R", wa)
                            ldp_n = (rd, "sram", (a & 1) if byte else None)
                        else:
                            if byte:
                                bm = 0xFF00 if a & 1 else 0x00FF
                                port = ("W", wa, ((R[rd] & 0xFF) * 0x101), bm)
                            else:
                                port = ("W", wa, R[rd], 0xFFFF)
                        nxt, irv_n = (self.pc + 1) & 0x1FF, 0
                elif 0x1C10 <= a <= 0x1C1F:           # local CRC / bit-stream
                    off = a & 0x3F
                    if h_crc:
                        stall = "host CRC"
                    elif self.bs.waits(off, op == 5):
                        stall = "CRC busy"
                    if not h_crc and not self.bs.waits(off, op == 5):
                        if op == 5:
                            local_w = (off, R[rd])
                            nxt, fetch = (self.pc + 1) & 0x1FF, True
                        else:
                            rdata_next = self.bs.read(off)
                            pop = pop or off == 0x18
                            ldp_n = (rd, "reg", None)
                            nxt, irv_n = (self.pc + 1) & 0x1FF, 0
                else:                                 # chip bus
                    mport = (int(op == 5), a, R[rd] if op == 5 else 0, int(not h_ext))
                    if h_ext:
                        stall = "bus not ready"
                    if not h_ext:
                        if op == 5:
                            self.ext_pending = self._ext_write(a, R[rd])
                            nxt, fetch = (self.pc + 1) & 0x1FF, True
                        else:
                            rdata_next, self.ext_pending = self._ext_read(a)
                            ldp_n = (rd, "reg", None)
                            nxt, irv_n = (self.pc + 1) & 0x1FF, 0
            elif op in (6, 7, 13):
                c = {6: R[rd] == R[rs], 7: R[rd] != R[rs], 13: R[rd] < R[rs]}[op]
                if c:
                    nxt, fetch, discard = (self.pc + 1 + sx(w, 6)) & 0x1FF, True, True
                else:
                    nxt, fetch = (self.pc + 1) & 0x1FF, True
            elif op in (10, 11):
                if op == 11:
                    R[7] = (self.pc + 1) & 0x1FF
                    rfw.append((7, R[7]))
                nxt, fetch, discard = (self.pc + 1 + sx(w, 12)) & 0x1FF, True, True
            elif op == 12:
                fn = w & 63
                if fn == 0:
                    nxt, fetch, discard = R[rs] & 0x1FF, True, True
                elif fn == 1:
                    hit = self.events() & R[rs]
                    if not hit:
                        stall = "WAIT"
                    if hit:
                        res = hit
                        nxt, fetch = (self.pc + 1) & 0x1FF, True
                else:
                    if fn == 2:
                        self.halt_pulse = 1
                    elif fn == 3:
                        self.irq_pulse = 1
                    nxt, fetch = (self.pc + 1) & 0x1FF, True
            else:
                if op == 0:
                    a, b, fn = R[rs], R[rt], w & 7
                    res = [a + b, a - b, a & b, a | b, a ^ b, a << (b & 15), a >> (b & 15), sx(a, 16) >> (b & 15)][fn]
                elif op == 1:
                    res = R[rs] + sx(w, 6)
                elif op == 2:
                    t, amt = (w >> 4) & 3, w & 15
                    res = (R[rs] << amt) if t == 0 else (R[rs] >> amt) if t == 1 else (sx(R[rs], 16) >> amt)
                elif op == 3:
                    res = R[rs] & (w & 63)
                elif op == 8:
                    res = sx(w, 9)
                elif op == 9:
                    res = ((w & 255) << 8) | (R[rd] & 255)
                nxt, fetch = (self.pc + 1) & 0x1FF, True
            if nxt is not None:
                if res is not None and rd:
                    R[rd] = res & 0xFFFF
                    rfw.append((rd, R[rd]))
                self.log.append((self.clk, self.pc))
                self.instr += 1
                pc_n = nxt
                if not fetch:
                    irv_n = 0
            else:
                fetch = False                         # stalled: DOUT keeps the instruction

        if fetch:
            if port_free and port is None:
                port = ("R", (self.pc + 1) & 0x1FF if discard else pc_n)
                irv_n = 0 if discard else 1
            else:
                irv_n = 0
        # ---- SRAM port at the edge ----
        if port:
            if port[0] == "R":
                self.dout = self.mem[port[1]]
                if h_sram and not hw:
                    self.host_rdata = ("sram", self.dout)
                    self.t_rdata_next = self.dout
                    irv_n = 0                         # host data replaced the instruction
            else:
                _, a, d, bm = port
                self.mem[a] = (self.mem[a] & ~bm & 0xFFFF) | (d & bm)
                if h_sram and a == self.pc:
                    irv_n = 0                         # host overwrote the held instruction
        # ---- CRC / bit-stream unit at the edge ----
        self.bs.step(pop)
        if local_w:
            self.bs.write(*local_w)
        if rdata_next is not None:
            self.rdata = rdata_next
        go = bool(self.log and self.log[-1][0] == self.clk)
        self.last = dict(port=port, ex=(self.log[-1][1] if go else None))
        self.sig = dict(
            clk=self.clk, state=state, pc=self.pc, irv=self.irv, run=int(self.run), dout=self.dout_start,
            go=int(go), stall=stall,
            a_men=int(port is not None), a_ren=int(port is not None and port[0] == "R"),
            a_wen=int(port is not None and port[0] == "W"), a_addr=(port[1] if port else None),
            a_din=(port[2] if port and port[0] == "W" else None), a_bm=(port[3] if port and port[0] == "W" else None),
            rf_w=rfw, m_req=int(mport is not None), m_dir=(mport[0] if mport else None),
            m_addr=(mport[1] if mport else None), m_wdata=(mport[2] if mport else None),
            m_acc=(mport[3] if mport else 0),
            t_req=int(host is not None), t_dir=(int(hw) if host else None), t_addr=ha, t_wready=int(t_wready),
            t_rready=int(t_rready), t_rdata=t_rdata_out,
            mc_halt=self.halt_pulse, mc_irq=self.irq_pulse,
            crc_busy_next=int(self.bs.busy), bs_outv_next=self.bs.outv)
        self.pc, self.irv, self.ldp = pc_n, irv_n, ldp_n
        if self.halt_pulse and self.own_run:
            self.run = False
        self.halted = not self.run
        self.clk += 1
        return host_ok
