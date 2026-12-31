"""Quadrature encoder signals, from the quadrature definition (not from the
program): two square waves A and B a quarter cycle apart; Gray-code states
(A, B) 00 -> 10 -> 11 -> 01 -> 00 going forward (A leads), the reverse going
backward; one edge per state change, never both lines at once. One count (x1)
= one full cycle = 4 state changes.

    Encoder    drives A and B through the states; keeps the physical position (in
               state changes) and the x1 count by the definition: the number of
               times the counting edge (00 -> 10, A rising with B low) was crossed
               forward minus backward = ceil(position / 4) from state 00. `arise`
               is what a decoder that only counts A rises (+1 with B low, -1 with
               B high) shows instead.
"""

from env.trace import wait_ns

SEQ = [(0, 0), (1, 0), (1, 1), (0, 1)]          # forward order


class Encoder:
    def __init__(self, pads, a_pad, b_pad):
        self.pads, self.a_pad, self.b_pad = pads, a_pad, b_pad
        self.i = 0                               # index in SEQ
        self.pos = 0                             # state changes, forward positive
        self.arise = 0                           # A-rise count (+1 B low, -1 B high)
        self.edges = []                          # (time_ns, x1 after the edge)
        pads.drive(a_pad, 0)
        pads.drive(b_pad, 0)

    def level(self):
        return SEQ[self.i]

    async def step(self, direction, dt_ns):
        """One state change forward (+1) or backward (-1), then wait dt_ns."""
        a0, b0 = SEQ[self.i]
        self.i = (self.i + direction) % 4
        a, b = SEQ[self.i]
        if a != a0:
            self.pads.drive(self.a_pad, a)
            if a == 1:
                self.arise += 1 if b == 0 else -1
        else:
            self.pads.drive(self.b_pad, b)
        self.pos += direction
        from env.trace import now_ns
        self.edges.append((now_ns(), self.x1))
        await wait_ns(dt_ns)

    async def move(self, n, dt_ns):
        """n state changes (sign = direction), dt_ns apart."""
        d = 1 if n > 0 else -1
        for _ in range(abs(n)):
            await self.step(d, dt_ns)

    @property
    def x1(self):
        return -((-self.pos) // 4)              # ceil(pos / 4)

    def x1_at(self, t_ns):
        """The x1 count after every edge before t_ns."""
        v = 0
        for t, x in self.edges:
            if t >= t_ns:
                break
            v = x
        return v
