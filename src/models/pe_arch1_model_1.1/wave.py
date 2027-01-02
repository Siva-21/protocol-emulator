"""Waveforms from the cycle model: record pads and sub-core internals every clock, write a VCD
(open in GTKWave or Surfer), or print run-length summaries for quick checks.

    from pe import Program, Chip
    from wave import run
    tr = run(Chip(Program(SRC)), cycles=6000, host=lambda t, chip: ..., drive=lambda t, pads: {...})
    tr.write_vcd("uart_tx.vcd")
    print(tr.runs("uo2")[:12])        # [(value, clocks), ...]

drive(t, pads) returns {input pad name: level} for this clock (others default to 1, pulled up);
pads is {pad: (value, oe)} as driven by the chip, so a behavioural target can react to it.
host(t, chip) pushes FIFO A words / pops FIFO B like the host or main core would.
"""
from pe import PIN_NAMES, OUT_PINS


class Trace:
    def __init__(self, chip, period_ns=20):
        self.chip, self.period = chip, period_ns
        self.sig = {}            # name -> (width, [values per clock])
        self.order = []
        self.fifo_b = []         # (clock, sub-core, word, tag) popped by run()

    def _put(self, name, width, value):
        if name not in self.sig:
            self.sig[name] = (width, [])
            self.order.append(name)
        self.sig[name][1].append(value)

    def sample(self, pads_in):
        po = self.chip.pads_out()
        for p in OUT_PINS:                                   # 'z' when the pad is not driven
            v = po.get(p)
            self._put(f"pad.{p}", 1, "x" if v is None else (str(v[0]) if v[1] else "z"))
        for i, p in enumerate(PIN_NAMES):
            self._put(f"in.{p}", 1, str(pads_in[i]))
        for n, sc in sorted(self.chip.scs.items()):
            pre = f"sc{n}."
            self._put(pre + "state", 5, sc.state)
            self._put(pre + "halted", 1, str(int(sc.halted)))
            self._put(pre + "cnt", 16, sc.cnt)
            self._put(pre + "t1", 16, sc.tm["T1"]["c"])
            self._put(pre + "t2", 16, sc.tm["T2"]["c"])
            self._put(pre + "sa", 16, sc.sa["sr"])
            self._put(pre + "sa_valid", 1, str(sc.sa["valid"]))
            self._put(pre + "sb", 16, sc.sb["sr"])
            self._put(pre + "fifo_a", 3, len(sc.fa))
            self._put(pre + "fifo_b", 2, len(sc.fb))
            for k, o in enumerate(sc.out):
                self._put(pre + f"O{k}", 1, str(o["qv"]) if o["qoe"] else "z")

    # ---- views
    def values(self, name):
        if name in self.sig:
            return self.sig[name][1]
        for prefix in ("pad.", "in."):
            if prefix + name in self.sig:
                return self.sig[prefix + name][1]
        raise KeyError(name)

    def runs(self, name, start=0, end=None):
        v = self.values(name)[start:end]
        out = []
        for x in v:
            if out and out[-1][0] == x:
                out[-1][1] += 1
            else:
                out.append([x, 1])
        return [tuple(r) for r in out]

    def edges(self, name):
        v = self.values(name)
        return [t for t in range(1, len(v)) if v[t] != v[t - 1]]

    def ascii(self, names, start=0, end=None, step=1):
        """one text row per signal; each character is `step` clocks (the value at the start of that span)"""
        rows = []
        w = max(len(n) for n in names)
        for n in names:
            v = self.values(n)[start:end:step]
            ch = "".join({"0": "_", "1": "‾", "z": "-", "x": "x"}.get(str(x), "#") for x in v)
            rows.append(f"{n:>{w}} {ch}")
        return "\n".join(rows)

    def write_vcd(self, path):
        ids = {}
        for i, n in enumerate(self.order):
            s, k = "", i
            while True:
                s += chr(33 + k % 94)
                k //= 94
                if not k:
                    break
            ids[n] = s
        with open(path, "w") as f:
            f.write(f"$timescale 1ns $end\n$scope module chip $end\n$var wire 1 ! clk $end\n")
            scopes = {}
            for n in self.order:
                sc, leaf = n.split(".", 1)
                scopes.setdefault(sc, []).append((leaf, n))
            for sc, items in scopes.items():
                f.write(f"$scope module {sc} $end\n")
                for leaf, n in items:
                    f.write(f"$var wire {self.sig[n][0]} {ids[n]}_ {leaf} $end\n")
                f.write("$upscope $end\n")
            f.write("$upscope $end\n$enddefinitions $end\n")
            nclk = len(self.sig[self.order[0]][1])
            last = {}
            for t in range(nclk):
                f.write(f"#{t * self.period}\n1!\n")
                for n in self.order:
                    width, vals = self.sig[n]
                    v = vals[t]
                    if last.get(n) == v:
                        continue
                    last[n] = v
                    if width == 1:
                        f.write(f"{v}{ids[n]}_\n")
                    else:
                        f.write(f"b{int(v):b} {ids[n]}_\n")
                f.write(f"#{t * self.period + self.period // 2}\n0!\n")


def run(chip, cycles, host=None, drive=None, period_ns=20, pop=True):
    """Clock the chip `cycles` times. Each clock: host() feeds FIFOs, drive() gives input levels, the chip steps,
    the trace samples. With pop=True every FIFO B word is popped and kept in trace.fifo_b."""
    tr = Trace(chip, period_ns)
    for t in range(cycles):
        if host:
            host(t, chip)
        lv = [1] * 16
        if drive:
            for p, v in (drive(t, chip.pads_out()) or {}).items():
                lv[PIN_NAMES.index(p)] = v
        chip.step(lv)
        tr.sample(lv)
        if pop:
            for n, sc in chip.scs.items():
                w = sc.pop()
                if w:
                    tr.fifo_b.append((t, n, w[0], w[1]))
    return tr
