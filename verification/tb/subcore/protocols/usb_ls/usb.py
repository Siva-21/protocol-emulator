"""USB 2.0 low-speed signalling, from the USB 2.0 specification (chapters 7 and 8),
not from the program: 1.5 Mb/s +-1.5 %; differential D+ / D-; low-speed J = (D+ 0,
D- 1), K = (1, 0), SE0 = (0, 0), SE1 = (1, 1) never sent; NRZI (a 0 bit = a change
of state, a 1 = no change) with a 0 stuffed after six 1s; a packet = SYNC
(KJKJKJKK), PID (4 bits + their complement), payload, CRC5 (tokens) or CRC16
(data), all LSB first; EOP = SE0 for 2 bit times then J for 1; then the line is
released (idle J by the pull-up).

    token, data, handshake       packets as bit lists (SYNC ... CRC), before line coding
    line                         bits -> symbols ("J" / "K" / "0"): NRZI, stuffing, EOP
    pad, words                   symbols -> FIFO A words of usb_ls_tx.s (8 per word, J padding)
    receive                      symbols seen on the wire -> packets, as a USB receiver
"""

J, K, SE0 = "J", "K", "0"
LEVEL = {J: (0, 1), K: (1, 0), SE0: (0, 0)}       # (D+, D-), low speed
PID = dict(OUT=0x1, IN=0x9, SETUP=0xD, DATA0=0x3, DATA1=0xB, ACK=0x2, NAK=0xA, STALL=0xE)


def bits_of(v, n):
    return [(v >> i) & 1 for i in range(n)]


def crc5(bits):
    c = 0x1F
    for b in bits:
        x = (c ^ b) & 1
        c >>= 1
        if x:
            c ^= 0x14                               # x^5 + x^2 + 1, reflected
    return bits_of(~c & 0x1F, 5)


def crc16(bits):
    c = 0xFFFF
    for b in bits:
        x = (c ^ b) & 1
        c >>= 1
        if x:
            c ^= 0xA001                             # x^16 + x^15 + x^2 + 1, reflected
    return bits_of(~c & 0xFFFF, 16)


def _pid(name):
    p = PID[name]
    return bits_of(p | (~p & 0xF) << 4, 8)


SYNC = [0, 0, 0, 0, 0, 0, 0, 1]


def token(name, addr, endp):
    f = bits_of(addr, 7) + bits_of(endp, 4)
    return SYNC + _pid(name) + f + crc5(f)


def data(name, payload):
    f = [b for byte in payload for b in bits_of(byte, 8)]
    return SYNC + _pid(name) + f + crc16(f)


def handshake(name):
    return SYNC + _pid(name)


def line(bits):
    """Bits (SYNC first) -> symbols: stuffing, NRZI from idle J, then EOP."""
    out, state, ones = [], J, 0
    for b in bits:
        for x in ([b, 0] if b and ones == 5 else [b]):
            if x == 0:
                state = K if state == J else J
            out.append(state)
        ones = ones + 1 if b else 0
        if ones == 6:
            ones = 0
    return out + [SE0, SE0, J]


def pad(symbols):
    """The packet padded with J (idle) to a whole FIFO A word: the program sends
    every symbol of a word, so the main core fills the last one with J."""
    return symbols + [J] * (-len(symbols) % 8)


def words(symbols):
    """Symbols (padded) -> 16-bit FIFO A words, symbol k in bits 2k (D+, lane 0)
    and 2k+1 (D-)."""
    out = []
    symbols = pad(symbols)
    for i in range(0, len(symbols), 8):
        w = 0
        for k, s in enumerate(symbols[i:i + 8]):
            dp, dm = LEVEL[s]
            w |= dp << (2 * k) | dm << (2 * k + 1)
        out.append(w)
    return out


def receive(symbols):
    """One packet's symbols as received (SYNC to EOP) -> (pid name, fields) or
    ("bad", why): NRZI decode from idle J, unstuff, check SYNC, PID, CRC."""
    if SE0 not in symbols:
        return ("bad", "no EOP")
    body = symbols[:symbols.index(SE0)]
    if symbols[symbols.index(SE0):] != [SE0, SE0, J]:
        return ("bad", f"EOP {symbols[symbols.index(SE0):]}")
    bits, prev, ones, skip = [], J, 0, False
    for s in body:
        b = 1 if s == prev else 0
        prev = s
        if skip:
            skip = False
            if b != 0:
                return ("bad", "stuff bit not 0")
            continue
        bits.append(b)
        ones = ones + 1 if b else 0
        if ones == 6:
            skip, ones = True, 0
    if bits[:8] != SYNC:
        return ("bad", f"SYNC {bits[:8]}")
    pid_bits = bits[8:16]
    p = sum(b << i for i, b in enumerate(pid_bits))
    if (p & 0xF) != (~p >> 4) & 0xF:
        return ("bad", f"PID check {p:02X}")
    name = next((k for k, v in PID.items() if v == p & 0xF), f"0x{p & 0xF:X}")
    rest = bits[16:]
    if name in ("OUT", "IN", "SETUP"):
        f = rest[:11]
        if rest[11:] != crc5(f):
            return ("bad", "CRC5")
        return (name, sum(b << i for i, b in enumerate(f[:7])), sum(b << i for i, b in enumerate(f[7:11])))
    if name in ("DATA0", "DATA1"):
        f = rest[:-16]
        if rest[-16:] != crc16(f) or len(f) % 8:
            return ("bad", "CRC16")
        return (name, bytes(sum(f[8 * k + i] << i for i in range(8)) for k in range(len(f) // 8)))
    return (name,)
