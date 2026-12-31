"""NEC infrared protocol, from the NEC format (not from the program), as seen at
the output of an IR receiver module (active low: low = carrier present = mark):
leader 9 ms mark + 4.5 ms space; 32 bits LSB first (address, ~address, command,
~command), each a 562.5 us mark then a space of 562.5 us (0) or 1687.5 us (1);
a final 562.5 us mark. Repeat code: 9 ms mark + 2.25 ms space + 562.5 us mark.

    frame, repeat      the pulse train as [(level, us), ...] (level 0 = mark)
    widths             the mark / space widths of a pulse train, in the order measured
    classify           widths -> ("frame", address, command) / ("repeat",) / ("bad", why), as a main core does
    Driver             drives a pulse train on a pad (with edge jitter)
"""

import random

from env.trace import wait_ns

T = 562.5                       # NEC unit, us


def frame(address, command, extended=False):
    """Standard NEC (address, ~address, command, ~command), or extended (16-bit address)."""
    if extended:
        bytes_ = [address & 0xFF, (address >> 8) & 0xFF, command & 0xFF, ~command & 0xFF]
    else:
        bytes_ = [address & 0xFF, ~address & 0xFF, command & 0xFF, ~command & 0xFF]
    p = [(0, 16 * T), (1, 8 * T)]
    for b in bytes_:
        for i in range(8):
            p += [(0, T), (1, 3 * T if (b >> i) & 1 else T)]
    return p + [(0, T)]


def repeat():
    return [(0, 16 * T), (1, 4 * T), (0, T)]


def widths(pulses):
    """Mark and space widths as the program measures them: every mark, and every
    space that is followed by another mark (the last space is the frame end)."""
    out = [us for i, (lv, us) in enumerate(pulses) if lv == 0 or i < len(pulses) - 1]
    return out


def classify(ws, tol=0.25):
    """The main core's job: widths (us) -> a decoded frame."""
    def near(x, t):
        return abs(x - t) <= tol * t
    if len(ws) == 3 and near(ws[0], 16 * T) and near(ws[1], 4 * T) and near(ws[2], T):
        return ("repeat",)
    if len(ws) != 67 or not (near(ws[0], 16 * T) and near(ws[1], 8 * T)):
        return ("bad", f"{len(ws)} widths, leader {ws[:2]}")
    bits = []
    for i in range(32):
        mark, space = ws[2 + 2 * i], ws[3 + 2 * i]
        if not near(mark, T):
            return ("bad", f"bit {i} mark {mark}")
        bits.append(1 if space > 2 * T else 0)
    by = [sum(bits[8 * k + i] << i for i in range(8)) for k in range(4)]
    if by[2] != (~by[3] & 0xFF):
        return ("bad", f"command {by[2]:02X} / {by[3]:02X}")
    addr = by[0] if by[0] == (~by[1] & 0xFF) else by[0] | by[1] << 8
    return ("frame", addr, by[2])


class Driver:
    """The IR receiver output on a pad, idle high."""

    def __init__(self, pads, pad):
        self.pads, self.pad = pads, pad
        pads.drive(pad, 1)

    async def send(self, pulses, jitter_us=0.0):
        """Drive the pulse train; every edge moves by up to +-jitter_us. Returns
        the widths actually driven (us)."""
        driven, t = [], 0.0
        edges = [0.0]
        for lv, us in pulses:
            t += us
            edges.append(t + (random.uniform(-jitter_us, jitter_us) if jitter_us else 0.0))
        edges[-1] = t
        for i, (lv, _) in enumerate(pulses):
            w = edges[i + 1] - edges[i]
            driven.append((lv, w))
            self.pads.drive(self.pad, lv)
            await wait_ns(w * 1000)
        self.pads.drive(self.pad, 1)
        return driven
