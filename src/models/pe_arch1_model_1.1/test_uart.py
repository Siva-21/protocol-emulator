from pe import Program, Chip, PIN_NAMES

CLK = 50_000_000

# ---------------------------------------------------------------- UART TX, framed by the main core
UART_TX = """
.out O0 pin=uo2 mode=pp idle=1 init=SA          ; TX follows SA permanently
.tmr T1 per=433 rld=1                           ; 434 clk/bit = 115200 baud @ 50 MHz
.shf SA order=lsb n=10 ev=T1P stream=1 udf=1    ; frame = stop|data|start, loads at a bit boundary
GO  : -> RUN | T1.GO, SA.LOAD                    ; arm the stream
RUN : -> RUN
"""

def frame_8n1(b):
    return (1 << 9) | (b << 1)                    # stop=1, 8 data, start=0

def frame_8e1(b):
    par = bin(b).count("1") & 1                   # even parity, computed by the main core
    return (1 << 10) | (par << 9) | (b << 1)


def run_tx(src, frames, nbits, ncycles):
    chip = Chip(Program(src))
    sc = chip.sc
    q = list(frames)
    tx = []
    for _ in range(ncycles):
        while q and sc.push(q[0]):
            q.pop(0)
        chip.step([1] * 16)
        tx.append(chip.pads_out()["uo2"][0])
    return tx


def decode_uart(wave, bit, nbits, nstop=1):
    """Decode an idle-high UART waveform; returns (bytes, list of start-bit edge times)."""
    out, starts = [], []
    t = 1
    while t < len(wave):
        if wave[t - 1] == 1 and wave[t] == 0:
            starts.append(t)
            centre = t + bit // 2
            bits = [wave[centre + (i + 1) * bit] for i in range(nbits)]
            stop = wave[centre + (nbits + 1) * bit]
            val = sum(b << i for i, b in enumerate(bits))
            out.append((val, stop))
            t = centre + (nbits + 1) * bit
        t += 1
    return out, starts


def edges(wave):
    return [t for t in range(1, len(wave)) if wave[t] != wave[t - 1]]


data = [0x55, 0xA3, 0x0F, 0xFF, 0x00]
tx = run_tx(UART_TX, [frame_8n1(b) for b in data], 10, 434 * 10 * 6 + 3000)
dec, starts = decode_uart(tx, 434, 8)
print("UART TX 8N1 decoded:", [hex(v) for v, s in dec], "stop bits:", [s for v, s in dec])
assert [v for v, s in dec] == data and all(s == 1 for v, s in dec)
e = edges(tx)
d = [b - a for a, b in zip(e, e[1:])]
assert all(x % 434 == 0 for x in d), d
print("  every edge-to-edge interval is a multiple of 434 clocks:", sorted(set(d))[:6], "...")
gaps = [b - a for a, b in zip(starts, starts[1:])]
print("  start-to-start:", gaps, "(10 bits x 434 = 4340: back-to-back, no gap)")
assert all(g == 4340 for g in gaps)

# 8E1 with parity from the main core: only N and the framing change
UART_TX_8E1 = UART_TX.replace("n=10", "n=11")
tx = run_tx(UART_TX_8E1, [frame_8e1(b) for b in data], 11, 434 * 11 * 6 + 3000)
dec, starts = decode_uart(tx, 434, 9)
vals = [v & 0xFF for v, s in dec]
pars = [(v >> 8) & 1 for v, s in dec]
print("UART TX 8E1 decoded:", [hex(v) for v in vals], "parity bits:", pars)
assert vals == data and all((bin(v).count("1") + p) % 2 == 0 for v, p in zip(vals, pars))

# ---------------------------------------------------------------- UART RX 8N1 with framing-error marker
UART_RX = """
.evu E0 pin=ui3 edge=fall                       ; start edge
.tmr T2 per=216 rst=E0 oneshot=1                ; half bit, restarted in hardware by every falling edge
.tmr T1 per=433 rld=4                           ; bit clock; rld cancels the GO pipeline offset
.shf SB order=lsb n=8 ev=T1P pin=ui3            ; 8 samples, mid-bit
IDLE : E0   ? CHK  : IDLE
CHK  : T2P  ? VAL  : CHK
VAL  : ui3  ? IDLE : DATA                        ; still low at mid start bit? else glitch
DATA : SBD  ? STOP : DATA  | T1.GO, SB.ARM
STOP : T1P  ? SCHK : STOP
SCHK : ui3  ? OK   : FERR                        ; stop bit must be 1
OK   : -> IDLE             | SB.PUSH
FERR : -> IDLE             | SB.PUSH, MARK       ; data word, then tagged marker = framing error
"""


def uart_wave(bytes_and_stop, baud_clk, idle=2000, glitch_at=None):
    w = [1] * idle
    for b, stop in bytes_and_stop:
        bits = [0] + [(b >> i) & 1 for i in range(8)] + [stop]
        t0 = len(w)
        for i, bit in enumerate(bits):
            end = int(round(t0 + (i + 1) * baud_clk))
            w += [bit] * (end - len(w))
        if stop == 0:                       # hold low a little, then idle
            w += [0] * int(baud_clk * 0.5)
        w += [1] * int(baud_clk * 1.0)
    if glitch_at is not None:
        for t in range(glitch_at, glitch_at + 60):
            w[t] = 0
    return w + [1] * 3000


for err in (-0.025, 0.0, +0.025):
    chip = Chip(Program(UART_RX))
    pat = [(0x00, 1), (0x55, 1), (0xFF, 1), (0xA5, 0), (0x3C, 1)]
    wave = uart_wave(pat, 434 * (1 + err), glitch_at=500)
    got = []
    for t, lvl in enumerate(wave):
        pads = [1] * 16
        pads[PIN_NAMES.index("ui3")] = lvl
        chip.step(pads)
        w = chip.sc.pop()
        if w:
            got.append(w)
    print(f"UART RX baud error {err:+.1%}:", [("MARK" if tag else hex(d)) for d, tag in got])
    exp = [(0x00, 0), (0x55, 0), (0xFF, 0), (0xA5, 0), (5 + 2, 1), (0x3C, 0)]
    assert [(d if not tag else 7, tag) for d, tag in got] == exp, got
print("UART checks passed")
