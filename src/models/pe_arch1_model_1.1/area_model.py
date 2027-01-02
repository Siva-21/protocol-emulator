"""Area model for Architecture 1.0 (final), calibrated on the v0.3 deck's synthesised sub-core (102.0k um2).

Method: start from each v0.3 block's synthesised area (deck slide 52), remove what 1.0 removes, add what 1.0 adds,
pricing additions with sg13cmos5l typical-liberty cell areas. Run it to print the budget and the options considered.
"""
K = 1000.0
LATCH_OLD = 30.8448   # dlhq_1   (v0.3 used this)
LATCH = 27.216        # dlhrq_1  (resettable latch; smaller in this library, and clears program/config at rst_n)
FLOP = 48.9888        # dfrbpq_1
MUX2, MUX4, XOR2, AND2, NAND2 = 18.144, 38.1024, 14.5152, 9.072, 7.2576
LGCP = 27.216

deck = dict(prog=33.4, fifo=12.4, timers=11.1, assists=7.8, shifters=7.5, outputs=6.6,
            flags=6.1, events=5.0, cfgdec=4.9, counter=3.8, seq=3.5)
deck_cfg = dict(timers=122, assists=97, shifters=35, outputs=30, flags=72, events=52, counter=25, seq=24)
logic = {b: deck[b] - deck_cfg.get(b, 0) * LATCH_OLD / K for b in deck}       # deck logic + flops, no config

STATES, WIDTH = 16, 32
mux_per_bit_16 = (deck["prog"] - 16 * 47 * LATCH_OLD / K) / 47                 # 16:1 read mux per bit, as synthesised


def subcore(fifo_a=4, fifo_b=2, states=STATES):
    cfg = {}   # config bits per block (all latches)
    a = {}
    # program store: latch array, lgcp row gates, 16:1 read mux, elastic-pair 3:1 select (pair master, averaged)
    a["prog"] = (states * WIDTH * LATCH + states * 2 * LGCP) / K + mux_per_bit_16 * (states / 16) * WIDTH \
        + 0.5 * WIDTH * 30 / K
    # FIFOs: 17-bit entries in flops; v0.3 had 2 x 4 deep = 12.4k
    store = lambda d: d * 17 * FLOP / K
    per_fifo_ctl = (deck["fifo"] - 2 * store(4)) / 2
    a["fifo"] = store(fifo_a) + store(fifo_b) + 2 * per_fifo_ctl * 0.75 + 0.2 * (fifo_a + fifo_b - 4)
    # timers: v0.3 minus two 8-bit prescalers, plus 8-bit fraction on T1
    presc = 2 * (8 * FLOP + 8 * 30 + 8 * 25) / K
    frac = (8 * FLOP + 8 * 30 + 120) / K
    cfg["timers"] = 52 + 44
    a["timers"] = logic["timers"] - presc + frac
    # matcher (assist reduced to compare only)
    cfg["match"] = 32
    a["match"] = (16 * XOR2 + 16 * AND2 + 90) / K
    # shifters: v0.3 minus chain, plus lanes 1/2/4/8, right-aligned msb, udf hold
    cfg["shifters"] = 14 + 15
    a["shifters"] = logic["shifters"] - 0.3 + 0.8 + 0.3 + 0.1
    # output stage: 6 outputs, one pin slot, lane select + OE-from-lane, 5 patterns applied in one clock
    cfg["outputs"] = 6 * 11
    cfg["patterns"] = 5 * 6 * 3
    a["outputs"] = logic["outputs"] - 0.4 + 6 * (3 * MUX4 / 2 + MUX2) / K + 6 * 3 * (MUX4 + MUX2) / K
    # condition sources: 1 EXT flag with an OR-mask (was 8 configurable flags)
    cfg["ext"] = 16
    a["ext"] = 0.45 + 0.1
    # event units + event register (+ sticky flop each)
    cfg["events"] = 52
    a["events"] = logic["events"] + 4 * (FLOP + 40) / K
    # config/bus decode: 32 program + 34 config word strobes and 8 debug words (v0.3: 77 + 16), 128-word window
    a["cfgdec"] = deck["cfgdec"] * (32 + 34 + 8) / (77 + 16)
    # counter: up/down, wrap mode, CAP path into FIFO B
    cfg["counter"] = 25
    a["counter"] = logic["counter"] - 0.3 + (16 * 20 + 16 * MUX2 + 16 * MUX2) / K
    # sequencer: 32:1 cond mux, entry flag, 2 op decoders, preemption always/gated, DISP field OR + source mux
    # config: entry 5, split 2, breakpoint 1+5 | 2 preemption entries x (en, event 3, vector 5, always) | DISP 7 | SBIT 1
    cfg["seq"] = 13 + 20 + 7 + 1
    a["seq"] = logic["seq"] + 0.3 + 0.15 + 0.8 + (3 * MUX4 * 2 + 5 * 9) / K
    # config latches (resettable) + reset buffer tree for rst_n
    bits = sum(cfg.values())
    a["config"] = bits * LATCH / K + 0.4
    return a, bits


def chip(sub, nsub=4, pin=26.3, main=32.0, glue=14.0, sram=45.3, cts=1.10):
    cells = (nsub * sub + pin + main + glue) * cts
    d64 = 1289.28 * 710.64 / K
    d84 = 1724.16 * 710.64 / K
    return cells, 100 * cells / (d64 - sram), 100 * cells / (d84 - sram)


if __name__ == "__main__":
    a, bits = subcore()
    sub = sum(a.values())
    print("Sub-core, final 1.0 (k um2)")
    for k, v in a.items():
        print(f"  {k:9s} {v:6.1f}")
    print(f"  {'TOTAL':9s} {sub:6.1f}   config bits {bits} (34 field-aligned words, 0x10-0x31)")
    print("\nChip budget (density = cells x1.10 / (die - SRAM), the deck's definition)")
    print("  pin layer 26.3k (43:1 pad select + 16 registered SA taps of SC0/SC2), main core 32k (32-bit CRC), glue 14k")
    c, d6, d8 = chip(102.0, pin=29.0, main=50.0, glue=16.0)
    print(f"  v0.3 check                : cells {c:6.1f}k  6x4 {d6:5.1f}%  8x4 {d8:5.1f}%")
    c, d6, d8 = chip(74.2, pin=23.0, main=30.0, glue=14.0)
    print(f"  1.0 draft (25 Oct)        : cells {c:6.1f}k  6x4 {d6:5.1f}%  8x4 {d8:5.1f}%")
    print("  options for the final 1.0:")
    for fa, fb, st, name in ((2, 2, 16, "FIFO 2/2, 16 states"), (4, 2, 16, "FIFO A 4, B 2, 16 states  <- chosen"),
                             (4, 4, 16, "FIFO 4/4, 16 states"), (4, 2, 24, "FIFO A 4, B 2, 24 states"),
                             (4, 2, 32, "FIFO A 4, B 2, 32 states")):
        aa, _ = subcore(fa, fb, st)
        s = sum(aa.values())
        c, d6, d8 = chip(s)
        print(f"    {name:32s} sub-core {s:5.1f}k  cells {c:6.1f}k  6x4 {d6:5.1f}%  8x4 {d8:5.1f}%")
    s = sum(subcore()[0].values())
    for err in (0.85, 1.15, 1.30):
        c, d6, d8 = chip(s)
        print(f"  sensitivity x{err:.2f}: 6x4 {d6 * err:5.1f}%")
