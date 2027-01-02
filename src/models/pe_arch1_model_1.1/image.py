"""Load image for Architecture 1.0: turns an assembled sub-core Program into the exact register writes the host
(or main core) performs: config words (window offsets 0x10-0x31, layout of spec section 4.11), program words
(0x40 + 2s / 0x41 + 2s) and pin-layer PAD_CFG words (0x1800 + pad).

    from pe import Program
    from image import load_script
    print(load_script({0: Program(SRC)}))
"""
from pe import (Program, SHIFT_EVS, RST_EVS, CNT_EVS, PRE_EVS, AUX_SRCS, EXT_SRCS, DISP_SRCS, OUT_PINS)

WINDOW = lambda n: 0x1000 + 0x80 * n
PIN_LAYER = 0x1800
LANES_CODE = {1: 0, 2: 1, 4: 2, 8: 3}
INIT_CODE = {"IDLE": 0, "SA": 1, "AUX": 2, "Z": 3}
EVU_MODE = {"level": 0, "rise": 1, "fall": 2, "both": 3}


def _tctl(t):
    return (t["rld"] & 15) | ((t["psc"] & 3) << 4) | (t["rst_en"] << 6) | ((t["rst_sel"] & 7) << 7) \
        | (t["oneshot"] << 10) | (t["gate"] << 11)


def _shf(s, is_sa):
    w = ((s["n"] - 1) & 15) | (int(s["msb"]) << 4) | (LANES_CODE[s["lanes"]] << 5) | ((s["ev"] & 7) << 7) \
        | (s["stream"] << 10)
    if is_sa:
        w |= (s["skip1"] << 11) | (s["udf"] << 12)
    else:
        w |= (s["pin"] & 15) << 11
    return w


def config_words(prog):
    """dict: window offset -> 16-bit config word (all 34 words, defaults included)"""
    c = prog.cfg
    w = {}
    t1, t2 = c["tmr"]["T1"], c["tmr"]["T2"]
    w[0x10], w[0x11], w[0x12], w[0x13] = t1["per"], t1["cmp"], _tctl(t1), t1["frac"] & 0xFF
    w[0x14], w[0x15], w[0x16] = t2["per"], t2["cmp"], _tctl(t2)
    cc = c["cnt"]
    w[0x17] = cc["pre"] & 0xFFFF
    w[0x18] = cc["den"] | (cc["dsel"] << 1) | (cc["ien"] << 4) | (cc["isel"] << 5) | (cc["wrap"] << 8)
    w[0x19], w[0x1A] = c["match"]["val"] & 0xFFFF, c["match"]["mask"] & 0xFFFF
    w[0x1B], w[0x1C] = _shf(c["sa"], True), _shf(c["sb"], False)
    for k, e in enumerate(c["evu"]):
        w[0x1D + k] = (e["pin"] & 15) | (EVU_MODE[e["mode"]] << 4) | (e["sticky"] << 6) | (e["qen"] << 7) \
            | ((e["qpin"] & 15) << 8) | (e["qlvl"] << 12)
    lanes = c["sa"]["lanes"]
    for k, o in enumerate(c["out"]):
        lane = o.get("lane", k % lanes)
        w[0x21 + k] = o["idle"] | (o["inv"] << 1) | (o["aux"] << 2) | (INIT_CODE[o["init"]] << 5) \
            | ((lane & 7) << 7) | (o["oe_lane"] << 10)
    e = c["ext"]
    w[0x27] = sum(1 << b for b in e["mask"]) | ((e["mb"] & 3) << 10) | ((e["sig"] & 7) << 12) | (e["sticky"] << 15)
    s = c["seq"]
    split = {16: 0, 24: 1, 32: 2}[s["split"]]
    w[0x28] = (s["entry"] & 31) | (split << 5) | (c["sbit_sb"] << 13)          # breakpoint off
    d = c["disp"]
    w[0x29] = d["src"] | ((d["base"] & 15) << 2) | (int(d["width"] == 3) << 6)
    for k, p in enumerate(c["pre"]):
        w[0x2A + k] = p["en"] | ((p["sel"] & 7) << 1) | ((p["vec"] & 31) << 4) | (p["always"] << 9)
    for k in range(6):
        w[0x2C + k] = sum((c["pat"][j][k] & 7) << (3 * (j - 1)) for j in range(1, 6))
    return w


def program_words(prog):
    """dict: (bank owner sub-core offset, window offset) -> 16-bit word. States >= 16 belong to the partner bank."""
    out = {}
    for s, word in sorted(prog.words.items()):
        bank, row = (0, s) if s < 16 else (1, s - 16)
        out[(bank, 0x40 + 2 * row)] = word & 0xFFFF
        out[(bank, 0x41 + 2 * row)] = word >> 16
    return out


def pad_words(progs):
    """dict: pin-layer offset -> PAD_CFG word for every pad a program maps"""
    out = {}
    for n, prog in progs.items():
        for k, o in enumerate(prog.cfg["out"]):
            if o["pin"]:
                out[OUT_PINS.index(o["pin"])] = (8 + 6 * n + k) | ((1 if o["od"] else 0) << 6)
        for pad, j in prog.cfg["taps"]:
            out[OUT_PINS.index(pad)] = (32 if n == 0 else 40) + j
    return out


def load_script(progs, comment=True):
    """Bring-up writes (spec 6.5) for {sub-core index: Program}; returns text, one write per line."""
    lines = []
    put = lambda a, v, why="": lines.append(f"W {a:#06x} {v:#06x}" + (f"   ; {why}" if comment and why else ""))
    for n, prog in sorted(progs.items()):
        base = WINDOW(n)
        lines.append(f"; ---- sub-core {n} (window {base:#06x}), halted after rst_n")
        names = {0x10: "T1_PER", 0x11: "T1_CMP", 0x12: "T1_CTL", 0x13: "T1_FRAC", 0x14: "T2_PER", 0x15: "T2_CMP",
                 0x16: "T2_CTL", 0x17: "CNT_PRE", 0x18: "CNT_CTL", 0x19: "MATCH_VAL", 0x1A: "MATCH_MASK",
                 0x1B: "SA_CFG", 0x1C: "SB_CFG", 0x27: "EXT_CFG", 0x28: "SEQ_CFG", 0x29: "DISP_CFG"}
        names.update({0x1D + k: f"EVU{k}" for k in range(4)})
        names.update({0x21 + k: f"OUT{k}" for k in range(6)})
        names.update({0x2A + k: f"PRE{k}" for k in range(2)})
        names.update({0x2C + k: f"PATO{k}" for k in range(6)})
        for off, v in sorted(config_words(prog).items()):
            put(base + off, v, names[off])
        for (bank, off), v in sorted(program_words(prog).items()):
            row = (off - 0x40) // 2
            st = row + 16 * bank
            half = "15:0" if off % 2 == 0 else "31:16"
            put(WINDOW(n + bank) + off, v, f"state {st} [{half}]" + (" (partner bank)" if bank else ""))
    lines.append("; ---- soft reset each sub-core, then the pin map, then start")
    for n in sorted(progs):
        put(WINDOW(n), 0x0008, "CTRL.SOFT_RESET")
    for pad, v in sorted(pad_words(progs).items()):
        put(PIN_LAYER + pad, v, f"PAD_CFG {OUT_PINS[pad]}")
    mask = sum(1 << n for n in progs)
    put(0x1C02, mask, "RUN_MASK: start together")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    src = open(sys.argv[1]).read()
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    print(load_script({n: Program(src)}))
