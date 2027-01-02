from pe import Program, Chip, PIN_NAMES

SPI_SLAVE = """
.out O0 pin=uio2 mode=pp idle=1 init=Z             ; MISO, Hi-Z while not selected
.evu E0 pin=ui5 edge=fall                          ; CS_n fall
.evu E1 pin=ui5 edge=rise                          ; CS_n rise
.evu E2 pin=ui6 edge=rise                          ; SCK rise: sample MOSI
.evu E3 pin=ui6 edge=fall                          ; SCK fall: next MISO bit
.shf SA order=msb n=8 ev=E3 stream=1 udf=1         ; reply bytes from FIFO A, reloads every 8 bits
.shf SB order=msb n=8 ev=E2 pin=ui7 stream=1       ; received bytes to FIFO B
.pre P0 ev=E1 vec=ABORT always=1                   ; CS_n rising aborts from any state
.entry IDLE
ABORT: -> IDLE              | O0=Z, SA.STOP         ; release MISO, drop the partial reply
IDLE : E0 ? XFER : IDLE     | SB.ARM                ; clear partial RX bits, wait for CS_n fall
XFER : -> XFER              | O0=SA, SA.LOAD        ; drive MISO; the rest is hardware
"""

chip = Chip(Program(SPI_SLAVE))
sc = chip.sc
replies = [0xC3, 0x5A, 0x96]
q = list(replies)
host_tx = [0x11, 0x22, 0xE7]
HALF = 6                       # SCK = clk/12  (~4.2 MHz at 50 MHz)
# build master waveform: CS low, 3 bytes mode 0, CS high, then an aborted partial byte
seq = []                       # (cs, sck, mosi) per clock
seq += [(1, 0, 0)] * 40
seq += [(0, 0, 0)] * 2 * HALF
for b in host_tx:
    for i in range(8):
        bit = (b >> (7 - i)) & 1
        seq += [(0, 0, bit)] * HALF + [(0, 1, bit)] * HALF
seq += [(0, 0, 0)] * HALF + [(1, 0, 0)] * 60
seq += [(0, 0, 0)] * 2 * HALF + [(0, 0, 1)] * HALF + [(0, 1, 1)] * HALF + [(0, 0, 0)] * HALF + [(1, 0, 0)] * 60
miso_samples, got = [], []
cur, n = 0, 0
prev_sck = 0
miso_hist = []
for t, (cs, sck, mosi) in enumerate(seq):
    while q and sc.push(q[0]):
        q.pop(0)
    pads = [1] * 16
    pads[PIN_NAMES.index("ui5")] = cs
    pads[PIN_NAMES.index("ui6")] = sck
    pads[PIN_NAMES.index("ui7")] = mosi
    chip.step(pads)
    v, oe = chip.pads_out()["uio2"]
    miso_hist.append((v, oe))
    if cs == 0 and sck == 1 and prev_sck == 0 and len(miso_samples) < 24:   # master samples MISO at SCK rise
        miso_samples.append(miso_hist[-2][0] if miso_hist[-2][1] else None)
    prev_sck = sck
    w = sc.pop()
    if w:
        got.append(w[0])
rx = [sum(b << (7 - i) for i, b in enumerate(miso_samples[k * 8:(k + 1) * 8])) for k in range(3)]
print("SPI slave: master read", [hex(x) for x in rx], " slave FIFO B", [hex(x) for x in got],
      " MISO oe after CS_n high:", miso_hist[-1][1])
assert rx == replies and got == host_tx and miso_hist[-1][1] == 0
print("SPI slave checks passed (partial byte after re-select discarded)")
