"""Main core: 16-bit RISC reference model + assembler (Architecture 1.0 final)."""
import re

R_FN = {"ADD": 0, "SUB": 1, "AND": 2, "OR": 3, "XOR": 4, "SLL": 5, "SRL": 6, "SRA": 7}
OPC = {"ADDI": 1, "SHI": 2, "ANDI": 3, "LD": 4, "ST": 5, "BEQ": 6, "BNE": 7, "LI": 8, "LIH": 9,
       "JMP": 10, "JAL": 11, "SYS": 12, "BLTU": 13}
SYS_FN = {"JR": 0, "WAIT": 1, "HALT": 2, "IRQ": 3, "NOP": 4}
SH_T = {"SLL": 0, "SRL": 1, "SRA": 2}


def assemble(src, consts=None):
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
        elif op in ("LD", "ST"):
            rd = reg(args[0])
            mm = re.match(r"\[\s*(r\d)\s*(?:\+\s*(\w+))?\s*\]", args[1])
            rs, off = reg(mm.group(1)), val(mm.group(2) or "0")
            assert 0 <= off < 64
            w = (OPC[op] << 12) | (rd << 9) | (rs << 6) | off
        elif op in ("BEQ", "BNE", "BLTU"):
            rd, rs, tgt = reg(args[0]), reg(args[1]), val(args[2])
            off = tgt - (pc + 1)
            assert -32 <= off < 32, (ln, off)
            w = (OPC[op] << 12) | (rd << 9) | (rs << 6) | (off & 63)
        elif op == "LI":
            rd, im = reg(args[0]), val(args[1])
            assert -256 <= im < 256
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


class CRCUnit:
    """Bit-serial CRC/LFSR: polynomial up to 32 bits, 1 bit per clock, 8 bits per DATA write."""
    def __init__(self):
        self.poly, self.width, self.reflect, self.val = 0, 8, 0, 0
        self.busy, self.sr = 0, 0

    def write_data(self, d):
        self.sr, self.busy = d & 0xFF, 8

    def tick(self):
        if not self.busy:
            return
        W, mask = self.width, (1 << self.width) - 1
        if self.reflect:
            b = self.sr & 1
            self.sr >>= 1
            fb = (self.val & 1) ^ b
            self.val = (self.val >> 1) ^ (self.poly if fb else 0)
        else:
            b = (self.sr >> 7) & 1
            self.sr = (self.sr << 1) & 0xFF
            fb = ((self.val >> (W - 1)) & 1) ^ b
            self.val = ((self.val << 1) & mask) ^ (self.poly if fb else 0)
        self.busy -= 1


class MainCore:
    def __init__(self, words, subcores, sram_init=None):
        self.mem = [0] * 512
        for i, w in enumerate(words):
            self.mem[i] = w
        for a, v in (sram_init or {}).items():
            self.mem[a] = v
        self.r = [0] * 8
        self.pc = 0
        self.sc = subcores
        self.crc = CRCUnit()
        self.stall = 0
        self.halted = False
        self.instr = 0

    # sub-core window: 0x1000 + 0x80*n; runtime registers at offsets 0x00-0x07
    #   0 CTRL  1 STATUS  2 NTF ack  3 MAILBOX  4 FIFO A push  5 FIFO A push (tagged)  6 FIFO B pop  7 levels
    # CRC unit: 0x1C10 POLY_L  0x1C11 POLY_H  0x1C12 CFG (width-1 [4:0], reflect [5])  0x1C13 DATA
    #           0x1C14 VAL_L   0x1C15 VAL_H
    def events(self):
        ev = 0
        for n, s in enumerate(self.sc):
            ev |= int(len(s.fa) < s.FIFO_A_DEPTH) << n
            ev |= int(len(s.fb) > 0) << (4 + n)
            ev |= int(any(s.notify)) << (8 + n)
        ev |= int(self.crc.busy == 0) << 13
        return ev

    def io_read(self, a):
        if a < 0x200:
            return self.mem[a]
        if 0x1000 <= a < 0x1200:
            s, off = self.sc[(a - 0x1000) >> 7], a & 0x7F
            if off == 0x06:
                w = s.pop()
                return w[0] if w else 0
            if off == 0x07:
                return len(s.fa) | (len(s.fb) << 4)
            return 0
        if a == 0x1C14:
            return self.crc.val & 0xFFFF
        if a == 0x1C15:
            return self.crc.val >> 16
        return 0

    def io_write(self, a, v):
        if a < 0x200:
            self.mem[a] = v
        elif 0x1000 <= a < 0x1200:
            s, off = self.sc[(a - 0x1000) >> 7], a & 0x7F
            if off in (0x04, 0x05):
                assert s.push(v, off - 0x04), "FIFO A overflow"
            elif off == 0x00:                      # CTRL: 1 RUN, 2 HALT, 4 STEP, 8 SOFT_RESET, 16 FLUSH_A, 32 FLUSH_B
                if v & 8:
                    s.soft_reset()
                if v & 48:
                    s.flush(bool(v & 16), bool(v & 32))
        elif a == 0x1C10:
            self.crc.poly = (self.crc.poly & 0xFFFF0000) | v
        elif a == 0x1C11:
            self.crc.poly = (self.crc.poly & 0xFFFF) | (v << 16)
        elif a == 0x1C12:
            self.crc.width, self.crc.reflect = (v & 31) + 1, (v >> 5) & 1
        elif a == 0x1C13:
            self.crc.write_data(v)
        elif a == 0x1C14:
            self.crc.val = (self.crc.val & 0xFFFF0000) | v
        elif a == 0x1C15:
            self.crc.val = (self.crc.val & 0xFFFF) | (v << 16)

    def tick(self):
        self.crc.tick()
        if self.halted:
            return
        if self.stall:
            self.stall -= 1
            return
        w = self.mem[self.pc]
        op, rd, rs, rt = w >> 12, (w >> 9) & 7, (w >> 6) & 7, (w >> 3) & 7
        R = self.r
        nxt = self.pc + 1
        res = None
        if op == 0:
            a, b, fn = R[rs], R[rt], w & 7
            res = [a + b, a - b, a & b, a | b, a ^ b, a << (b & 15), a >> (b & 15), sx(a, 16) >> (b & 15)][fn]
        elif op == 1:
            res = R[rs] + sx(w, 6)
        elif op == 2:
            t, amt = (w >> 4) & 3, w & 15
            res = [R[rs] << amt, R[rs] >> amt, sx(R[rs], 16) >> amt][t]
        elif op == 3:
            res = R[rs] & (w & 63)
        elif op == 4:
            a = (R[rs] + (w & 63)) & 0xFFFF
            if a in (0x1C14, 0x1C15) and self.crc.busy:   # CRC read waits for the unit
                return
            res = self.io_read(a)
            self.stall = 1
        elif op == 5:
            a = (R[rs] + (w & 63)) & 0xFFFF
            if a == 0x1C13 and self.crc.busy:
                return
            self.io_write(a, R[rd])
            self.stall = 1 if a < 0x200 else 0
        elif op in (6, 7, 13):
            c = {6: R[rd] == R[rs], 7: R[rd] != R[rs], 13: R[rd] < R[rs]}[op]
            if c:
                nxt = self.pc + 1 + sx(w, 6)
                self.stall = 1
        elif op == 8:
            res = sx(w, 9)
        elif op == 9:
            res = ((w & 255) << 8) | (R[rd] & 255)
        elif op in (10, 11):
            if op == 11:
                R[7] = self.pc + 1
            nxt = self.pc + 1 + sx(w, 12)
            self.stall = 1
        elif op == 12:
            fn = w & 63
            if fn == 0:
                nxt = R[rs]
                self.stall = 1
            elif fn == 1:
                hit = self.events() & R[rs]
                if not hit:
                    return                                    # sleep: PC holds
                res = hit
            elif fn == 2:
                self.halted = True
        if res is not None and rd != 0:
            R[rd] = res & 0xFFFF
        self.pc = nxt & 0xFFFF
        self.instr += 1
