#!/usr/bin/env python3
"""Logic equivalence check, RTL vs synthesis netlist, run INSIDE the pe-verif container.

  scripts/lec.py <run dir | netlist.nl.v> [--out DIR]

  e.g.  verification/docker/pe-shell.sh scripts/lec.py runs/synth_70MHz

Golden:  the RTL in src/ as it is now (info.yaml, defines and macros of src/config.json).
Revised: the yosys-synthesis netlist of the LibreLane run, cells from the typ Liberty.
Output:  runs/lec/<name>/ (Yosys and ABC logs, AIGER files, report.txt).
Exit:    0 equivalent, 1 not equivalent, 2 could not run / undecided.

Method: both designs are cut at every flop, latch, clock gate (lgcp) and macro, and
ABC `cec` proves for each pair that data, clock/gate and reset are the same function
of the state and the inputs, as are all outputs, clock-gate pins and macro pins.
Reset values are compared too. That is an induction over the clock, so no depth limit.

State is paired by net name. Names, and the FSM encodings read from the synthesis log,
are only hints: each pairing is itself proved, so a bad hint gives FAIL, never PASS.
State that synthesis removed (merged or constant flops) is found by simulation and
proved the same way; if it is not found it stays free, which can only give FAIL.

Not covered: timing, the inside of lgcp and the SRAM (same cell on both sides), and
the behavioural branch of icg.v / lword.v (the RTL is read with PE_USE_CELLS, as in
synthesis). Out-of-range selects (x in the RTL) take the value Yosys gives them.
"""
import argparse, collections, glob, itertools, json, os, random, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDK = "ihp-sg13cmos5l"
ICG = "sg13cmos5l_lgcp_1"
HASH = os.environ.get("CI_IHP_PDK_HASH", "89d42ee6d2fd9b50b86a1aada6fee6673c3e6008")
PDK_DIR = f"{os.environ.get('PDK_ROOT_CI', '/foss/pdks-ci')}/ciel/ihp-sg13/versions/{HASH}/{PDK}"
SIM_BITS = 2048


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(2)


# --- and-inverter graph shared by both designs; literal = 2*node + inverted -------
class Aig:
    def __init__(self):
        self.fan, self.hash, self.pis = [None], {}, []    # node 0 is constant 0

    def pi(self):
        self.fan.append(None)
        self.pis.append(len(self.fan) - 1)
        return 2 * self.pis[-1]

    def land(self, a, b):
        if a > b:
            a, b = b, a
        if a == 0 or a == b ^ 1:
            return 0
        if a == 1 or a == b:
            return b
        if (a, b) not in self.hash:
            self.fan.append((a, b))
            self.hash[a, b] = 2 * (len(self.fan) - 1)
        return self.hash[a, b]

    def lor(self, a, b):
        return self.land(a ^ 1, b ^ 1) ^ 1

    def cone(self, lits):
        seen, todo = set(), [x >> 1 for x in lits]
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.add(n)
                if self.fan[n]:
                    todo += [x >> 1 for x in self.fan[n]]
        return sorted(seen)             # fan-ins always have lower numbers

    def support(self, lit):
        return [n for n in self.cone([lit]) if n and not self.fan[n]]

    def compose(self, lit, sub):
        """lit with PI node n replaced by literal sub[n]."""
        val = {}
        for n in self.cone([lit]):
            if self.fan[n]:
                a, b = self.fan[n]
                val[n] = self.land(val[a >> 1] ^ a & 1, val[b >> 1] ^ b & 1)
            else:
                val[n] = sub.get(n, 2 * n)
        return val[lit >> 1] ^ lit & 1

    def simulate(self, seed=1):
        """Random value of every node; each pattern has its own density of ones."""
        rnd, full = random.Random(seed), (1 << SIM_BITS) - 1
        masks = [rnd.getrandbits(SIM_BITS) for _ in range(2)]
        val = [0] * len(self.fan)
        for n in range(1, len(self.fan)):
            if self.fan[n]:
                a, b = self.fan[n]
                val[n] = (val[a >> 1] ^ -(a & 1)) & (val[b >> 1] ^ -(b & 1)) & full
            else:
                r, s, t = (rnd.getrandbits(SIM_BITS) for _ in range(3))
                # a quarter of the patterns each: 1/2, 1/8, 7/8, 1/2 ones
                lo, hi = r & s & t, r | s | t
                val[n] = (r & ~(masks[0] ^ masks[1])) | (lo & masks[0] & ~masks[1]) | (hi & masks[1] & ~masks[0])
        return lambda lit: val[lit >> 1] ^ (full if lit & 1 else 0)

    def write(self, path, outs):
        nodes = [n for n in self.cone(outs) if self.fan[n]]
        idx = {0: 0}
        for n in self.pis + nodes:
            idx[n] = len(idx)
        m = lambda x: 2 * idx[x >> 1] + (x & 1)

        def leb(v):
            out = bytearray()
            while v > 127:
                out.append(v & 127 | 128)
                v >>= 7
            out.append(v)
            return out
        with open(path, "wb") as f:
            f.write(f"aig {len(idx) - 1} {len(self.pis)} 0 {len(outs)} {len(nodes)}\n".encode())
            f.write("".join(f"{m(o)}\n" for o in outs).encode())
            for n in nodes:
                lhs, (r1, r0) = 2 * idx[n], sorted(map(m, self.fan[n]))
                f.write(leb(lhs - r0) + leb(r0 - r1))


# --- one design, from the Yosys JSON ----------------------------------------------
Reg = collections.namedtuple("Reg", "kind q d clk rst rval label")   # rst: bit, active level
COMB = {"$_AND_", "$_NOT_"}


class Design:
    def __init__(self, path, top, who):
        mod = json.load(open(path))["modules"][top]
        self.who, self.gates, self.regs, self.boxes = who, {}, {}, {}
        self.ports = {n: (p["direction"], p["bits"]) for n, p in mod["ports"].items()}
        self.names, self.label = {}, {}
        for name, net in mod["netnames"].items():
            if net["hide_name"]:
                continue
            bits = net["bits"]
            for i, b in enumerate(bits):
                # [0] of a one-bit vector and a scalar are the same thing here
                n = name if len(bits) == 1 else f"{name}[{i + net.get('offset', 0)}]"
                self.names[n] = b
                if b not in self.label or len(n) < len(self.label[b]):
                    self.label[b] = n
        for name, c in mod["cells"].items():
            t, p = c["type"], c["connections"]
            if t in COMB:
                self.gates[p["Y"][0]] = (p["A"][0], p["B"][0] if t == "$_AND_" else None)
            elif m := re.fullmatch(r"\$_(DFF|DLATCH)_([PN])(?:([PN])([01]))?_", t):
                kind, cp, rp, rv = m.groups()
                q = p["Q"][0]
                self.regs[q] = Reg(kind, q, p["D"][0], (p["C" if kind == "DFF" else "E"][0], cp == "N"),
                                   (p["R"][0], rp == "N") if rp else None, int(rv) if rp else None,
                                   self.label.get(q, name))
            elif t == "$scopeinfo":
                pass
            elif t.startswith("$"):
                die(f"{who}: unsupported cell {t} ({name})")
            else:
                self.boxes[name] = (t, {k: (c["port_directions"][k], v) for k, v in p.items()})

    def sources(self):
        """(key, bit) of every primary input and black-box output."""
        for n, (d, bits) in self.ports.items():
            if d == "input":
                yield from (((n, i), b) for i, b in enumerate(bits))
            elif d != "output":
                die(f"{self.who}: inout port {n} is not supported")
        for n, (_, pins) in self.boxes.items():
            for p, (d, bits) in pins.items():
                if d == "output":
                    yield from (((n, p, i), b) for i, b in enumerate(bits))

    def sinks(self):
        for n, (d, bits) in self.ports.items():
            if d == "output":
                yield from (((n, i), b) for i, b in enumerate(bits))
        for n, (_, pins) in self.boxes.items():
            for p, (d, bits) in pins.items():
                if d != "output":
                    yield from (((n, p, i), b) for i, b in enumerate(bits))

    def build(self, aig, given):
        """Literal of every net bit; given: bit -> literal for inputs and state."""
        val = {"0": 0, "1": 1, **given}
        self.floating, busy = [], set()
        for root in itertools.chain(self.gates, self.names.values(), (b for _, b in self.sinks()),
                                    (b for r in self.regs.values() for b in (r.d, r.clk[0], (r.rst or "0")[0]))):
            todo = [root]
            while todo:
                b = todo[-1]
                if b in val:
                    todo.pop()
                elif b not in self.gates:       # x or undriven: unknown, equal to nothing
                    val[b] = aig.pi()
                    self.floating.append(self.label.get(b, str(b)))
                else:
                    need = [x for x in self.gates[b] if x is not None and x not in val]
                    if need:
                        if b in busy:
                            die(f"{self.who}: combinational loop through {self.label.get(b, b)}")
                        busy.add(b)
                        todo += need
                    else:
                        x, y = self.gates[b]
                        val[b] = val[x] ^ 1 if y is None else aig.land(val[x], val[y])
                        todo.pop()
        self.val = val

    def pins(self, r):
        """(data, clock, reset) literals of a register, clock and reset active high."""
        return (self.val[r.d], self.val[r.clk[0]] ^ r.clk[1],
                self.val[r.rst[0]] ^ r.rst[1] if r.rst else 0)


# --- Yosys and ABC ------------------------------------------------------------------
def extract(netlist, out, cfg, proj):
    """gold.json and gate.json: $_AND_/$_NOT_, simple flops and latches, black boxes."""
    top, lib = proj["top_module"], f"{PDK_DIR}/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
    if not os.path.isfile(lib):
        die(f"{lib} not found (run inside pe-verif)")
    stubs = [os.path.normpath(v.replace("dir::", f"{REPO}/src/")) for m in cfg.get("MACROS", {}).values() for v in m["vh"]]
    with open(f"{out}/icg.v", "w") as f:
        f.write(f"module {ICG}(input CLK, input GATE, output GCLK); endmodule\n")
    # lgcp has no function Yosys can read: black box, like the macro
    common = f"read_liberty -ignore_miss_func {lib}\nread_verilog -sv -lib {out}/icg.v {' '.join(stubs)}\n"
    defines = " ".join(f"-D{d}" for d in cfg.get("VERILOG_DEFINES", []) + ["__librelane__", "__pnr__"])
    rtl = " ".join(f"{REPO}/src/{f}" for f in proj["source_files"])
    tail = "opt_clean\naigmap\nopt_clean\n"
    scripts = {
        # -mux_undef resolves x as LibreLane's synthesis does (x branch = other branch)
        "gold": f"{common}read_verilog -sv {defines} {rtl}\nhierarchy -check -top {top}\nproc\nflatten\n"
                "opt_clean\nmemory\ntechmap\nsimplemap\ndffunmap\nopt_expr -mux_undef\n"
                f"setundef -undriven -zero\n{tail}write_json {out}/gold.json\n",
        "gate": f"{common}read_verilog {netlist}\nhierarchy -check -top {top}\nflatten\n{tail}write_json {out}/gate.json\n"}

    def run(side):
        with open(f"{out}/{side}.ys", "w") as f:
            f.write(scripts[side])
        r = subprocess.run(["yosys", "-q", "-l", f"{out}/{side}.log", f"{out}/{side}.ys"], capture_output=True, text=True)
        return r.returncode and f"yosys failed, see {out}/{side}.log\n{(r.stdout + r.stderr)[-1500:]}"
    with ThreadPoolExecutor() as ex:
        for err in ex.map(run, scripts):
            if err:
                die(err)


def fsm_tables(netlist):
    """{state register: [(old code, new code), ...]} from the synthesis log; None without a log."""
    log, d = None, os.path.dirname(netlist)
    for _ in range(4):
        log = next(iter(glob.glob(f"{d}/yosys-synthesis.log") + glob.glob(f"{d}/*-yosys-synthesis/yosys-synthesis.log")), None)
        if log:
            break
        d = os.path.dirname(d)
    if not log:
        return None
    tables, cur = {}, None
    for line in open(log):
        if m := re.match(r"Recoding FSM `\$fsm\$\\(.+)\$\d+' from", line):
            cur = tables.setdefault(m[1], [])
        elif cur is not None and (m := re.match(r"\s+([01]+) -> ([01-]+)\s*$", line)):
            cur.append(m.groups())
        elif not line.startswith("  mapping"):
            cur = None
    return tables


# --- the check ------------------------------------------------------------------------
def check(gold, gate, tables, out, say):
    def sources(d):
        return dict(d.sources())

    def start():
        """Fresh AIG: shared inputs, one free variable per register of each design."""
        aig, gs, hs = Aig(), sources(gold), sources(gate)
        shared = {k: aig.pi() for k in gs}
        return aig, {b: shared[k] for k, b in gs.items()}, {b: shared[k] for k, b in hs.items()}

    for what, a, b in (("ports", gold.ports, gate.ports), ("clock gates / macros", gold.boxes, gate.boxes)):
        if diff := sorted(set(a) ^ set(b)):
            say(f"FAIL: {len(diff)} {what} on one side only: {', '.join(diff[:10])}")
            return 1
    if {k for k, _ in gold.sources()} != {k for k, _ in gate.sources()} or \
       {k for k, _ in gold.sinks()} != {k for k, _ in gate.sinks()} or \
       any(gold.boxes[n][0] != gate.boxes[n][0] for n in gold.boxes):
        say("FAIL: port or black-box pins differ")
        return 1

    # 1. Free registers everywhere: read the pairing off the net names.
    aig, gin, hin = start()
    gvar = {q: aig.pi() for q in gold.regs}
    hvar = {q: aig.pi() for q in gate.regs}
    gold.build(aig, {**gin, **gvar})
    gate.build(aig, {**hin, **hvar})
    gof, hof = ({v >> 1: q for q, v in x.items()} for x in (gvar, hvar))
    pair, func = {}, {}         # gate q -> {gold q: inverted}; gate q -> gold net name, inverted
    for n in gold.names.keys() & gate.names.keys():
        lg, lh = gold.val[gold.names[n]], gate.val[gate.names[n]]
        if lh >> 1 in hof:
            h = hof[lh >> 1]
            if lg >> 1 in gof:
                pair.setdefault(h, {})[gof[lg >> 1]] = (lg ^ lh) & 1
            elif lg > 1:
                func.setdefault(h, (n, lh & 1))

    # sub: gold register -> (representative or None for a constant, inverted/value)
    sub, reps = {}, set()
    for h, gs in pair.items():
        rep = next((g for g in gs if g in reps), None) or next((g for g in gs if g not in sub), None)
        for g, inv in gs.items():
            if rep is not None and g not in sub and g not in reps and g != rep:
                sub[g] = (rep, inv ^ gs[rep])
                reps.add(rep)
    # Unpaired gold registers: same next state as a paired one, or constant?
    used = {g for gs in pair.values() for g in gs}
    fsm_bits = {}
    for s, t in tables.items():
        qs = [gold.names.get(f"{s}[{i}]") for i in range(len(t[0][0]))]
        if all(q in gold.regs for q in qs):
            fsm_bits[s] = qs
    in_fsm = {q for qs in fsm_bits.values() for q in qs}
    sim = aig.simulate()
    sig = {}
    for g in gold.regs:
        if g in used and g not in sub:
            d, c, r = gold.pins(gold.regs[g])
            for inv in (0, 1):
                rv = gold.regs[g].rval
                sig.setdefault((sim(d ^ inv), c, r, None if rv is None else rv ^ inv), (g, inv))
    removed = [g for g in gold.regs if g not in used and g not in in_fsm]
    for g in removed:
        d, c, r = gold.pins(gold.regs[g])
        rv = gold.regs[g].rval
        if rv is not None and sim(d ^ rv) == 0:
            sub[g] = (None, rv)
        elif (sim(d), c, r, rv) in sig:
            sub[g] = sig[sim(d), c, r, rv]

    def attempt(choice):
        """Build both designs on shared state; return the list of (what, gold, gate) to prove."""
        aig, gin, hin = start()
        var = {g: aig.pi() for g in gold.regs if g not in sub}
        state = {g: var[g] if g in var else (sub[g][1] if sub[g][0] is None else var[sub[g][0]] ^ sub[g][1])
                 for g in gold.regs}
        gold.build(aig, {**gin, **state})
        proof, bad, legal = [], [], 1
        nxt = {var[g] >> 1: gold.val[gold.regs[g].d] for g in var}
        rst = {var[g] >> 1: gold.regs[g].rval for g in var if gold.regs[g].rval is not None}
        by_var = {var[g] >> 1: g for g in var}

        def code(s, old):
            lit = 1
            for i, q in enumerate(fsm_bits[s]):
                lit = aig.land(lit, state[q] ^ (old[-1 - i] == "0"))
            return lit

        rel = {}                # gate q -> literal over the gold state
        for h in gate.regs:
            if h in pair:
                g, inv = next(iter(pair[h].items()))
                rel[h] = state[g] ^ inv
            elif h in choice:
                s, bit = choice[h]
                lit = 0
                for old, new in tables[s]:
                    if new[-1 - bit] == "1":
                        lit = aig.lor(lit, code(s, old))
                # all gate flops reset to 0/1 by cell: pick the phase from the reset value
                v = aig.compose(lit, rst)
                rel[h] = lit ^ (v if v < 2 and gate.regs[h].rval is not None else 0) ^ (gate.regs[h].rval or 0)
            elif h in func:
                rel[h] = gold.val[gold.names[func[h][0]]] ^ func[h][1]
            else:
                rel[h] = aig.pi()
                bad.append(f"netlist register {gate.regs[h].label}: no counterpart in the RTL")
        gate.build(aig, {**hin, **rel})

        def same(label, kind, rval, pins, r, design):
            """Register r of design against the expected kind, reset value and pins."""
            d, c, k = design.pins(r)
            if kind != r.kind:
                bad.append(f"{label}: {kind} vs {r.kind}")
            if k != 0 and rval != r.rval:
                bad.append(f"{label}: reset value {rval} vs {r.rval}")
            proof.extend((f"{label} {w}", x, y) for w, x, y in
                         zip(("data", "clock" if kind == "DFF" else "gate", "reset"), pins, (d, c, k)))

        def leaders(label, lit):
            """Gold registers a relation is made of: all must share kind, clock and reset."""
            sup = aig.support(lit)
            if any(n not in by_var for n in sup) or not sup:
                bad.append(f"{label}: paired with a function that is not registers only")
                return None
            regs = [gold.regs[by_var[n]] for n in sup]
            d, c, k = gold.pins(regs[0])
            if any(r.kind != regs[0].kind or r.rval is None for r in regs):
                bad.append(f"{label}: paired with registers of different kinds")
            for r in regs[1:]:
                proof.extend((f"{label} {w} of {r.label}", x, y) for w, x, y in
                             zip(("clock", "reset"), (c, k), gold.pins(r)[1:]))
            return regs[0].kind, c, k

        # gate registers against the gold state they are paired with
        for h, lit in rel.items():
            r = gate.regs[h]
            if h in pair:
                g, inv = next(iter(pair[h].items()))
                x = gold.regs[g]
                d, c, k = gold.pins(x)
                same(x.label, x.kind, None if x.rval is None else x.rval ^ inv, (d ^ inv, c, k), r, gate)
            elif h in choice or h in func:
                label = f"{choice[h][0]} (recoded, bit {choice[h][1]})" if h in choice else func[h][0]
                if lead := leaders(label, lit):
                    same(label, lead[0], aig.compose(lit, rst), (aig.compose(lit, nxt), *lead[1:]), r, gate)
        # merged and constant gold registers against what they were replaced with
        for g, (rep, inv) in sub.items():
            r = gold.regs[g]
            if rep is None:
                proof.append((f"{r.label} (constant) data", inv, gold.val[r.d]))
            else:
                x = gold.regs[rep]
                d, c, k = gold.pins(x)
                same(f"{r.label} (= {x.label})", x.kind, None if x.rval is None else x.rval ^ inv, (d ^ inv, c, k), r, gold)
                if x.rval is None:
                    bad.append(f"{r.label}: merged with {x.label} but neither has a reset")
        # recoded FSMs: only the listed states are reachable (assumed below, proved here)
        for s in {c[0] for c in choice.values()}:
            inv = 0
            for old, _ in tables[s]:
                inv = aig.lor(inv, code(s, old))
            if inv == 1:
                continue
            if leaders(f"{s} states", inv) and aig.compose(inv, rst) != 1:
                bad.append(f"{s}: reset state is not in the FSM table")
            proof.append((f"{s} next state is a listed state", 1, aig.compose(inv, nxt)))
            legal = aig.land(legal, inv)
        hs = dict(gate.sinks())
        proof.extend((".".join(map(str, k[:-1])) + f"[{k[-1]}]", gold.val[b], gate.val[hs[k]]) for k, b in gold.sinks())
        proof = [(w, aig.land(legal, x), aig.land(legal, y)) for w, x, y in proof]
        sim = aig.simulate()
        # unnamed in the netlist, but the content of a register paired with a function of it
        kept = {by_var[n]: func[h][0] for h in rel if h not in pair and h not in choice and h in func
                for n in aig.support(rel[h]) if n in by_var}
        return aig, proof, bad, kept, [w for w, x, y in proof if x != y and sim(x) != sim(y)]

    # 2. Registers of recoded FSMs that kept no name: try the few possible assignments.
    left = [h for h in gate.regs if h not in pair]
    fixed, slots = {}, []
    for s in fsm_bits:
        for bit in range(len(tables[s][0][1])):
            b = gate.names.get(f"{s}[{bit}]")
            h = hof.get(gate.val[b] >> 1) if b is not None else None
            if h in left:
                fixed[h] = (s, bit)
            else:
                slots.append((s, bit))
    loose = [h for h in left if h not in fixed and h not in func]
    best, tries = None, 0
    for perm in itertools.permutations(slots, len(loose)) if len(loose) <= len(slots) else [()]:
        res = attempt({**fixed, **dict(zip(loose, perm))})
        tries += 1
        if best is None or len(res[2]) + len(res[4]) < len(best[2]) + len(best[4]):
            best = res
        if not best[2] and not best[4] or tries == 24:
            break
    aig, proof, bad, kept, differ = best

    n = collections.Counter(r.kind for r in gold.regs.values())
    m = collections.Counter(r.kind for r in gate.regs.values())
    say(f"flops:      RTL {n['DFF']}, netlist {m['DFF']}")
    say(f"latches:    RTL {n['DLATCH']}, netlist {m['DLATCH']}")
    say(f"black boxes: {dict(collections.Counter(t for t, _ in gold.boxes.values()))}")
    for g, (rep, inv) in sub.items():
        say(f"  {gold.regs[g].label}: " + (f"constant {inv}" if rep is None else
            f"merged with {'~' * inv}{gold.regs[rep].label}"))
    for g in removed:
        if g not in sub:
            say(f"  {gold.regs[g].label}: " + (f"kept as {kept[g]}" if g in kept else "not in the netlist (left free)"))
    for s in fsm_bits:
        say(f"  {s}: recoded FSM, {len(tables[s])} states")
    for d in (gold, gate):
        if d.floating:
            say(f"  {d.who}: {len(d.floating)} undriven or x nets: {', '.join(d.floating[:5])}")
    todo = [(w, x, y) for w, x, y in proof if x != y]
    say(f"compare points: {len(proof)}, {len(proof) - len(todo)} identical by structure, {len(todo)} for ABC")

    def fail(points):
        for x in bad[:20]:
            say(f"  {x}")
        say(f"FAIL: NOT equivalent, {len(points)} compare points differ" + (f", {len(bad)} pairing errors" if bad else ""))
        for w in points[:40]:
            say(f"  {w}")
        if len(points) > 40:
            say(f"  ... {len(points) - 40} more in {out}/differ.txt")
        with open(f"{out}/differ.txt", "w") as f:
            f.write("\n".join(bad + points) + "\n")
        return 1
    if bad or differ:
        return fail(differ)
    # 3. ABC: &cec is several times faster; cec decides what it cannot and prints the
    # counterexample, which is replayed on every point to name the ones that differ.
    if todo:
        files = [f"{out}/gold.aig", f"{out}/gate.aig"]
        for k, f in enumerate(files, 1):
            aig.write(f, [point[k] for point in todo])
        for cmd in (f"&r {files[0]}; &cec {files[1]}", f"cec -T 3000 {' '.join(files)}"):
            r = subprocess.run(["yosys-abc", "-c", cmd], capture_output=True, text=True)
            with open(f"{out}/abc.log", "a") as f:
                f.write(r.stdout + r.stderr)
            if proved := "Networks are equivalent" in r.stdout and not r.returncode:
                break
        if "Networks are NOT EQUIVALENT" in r.stdout:
            at = dict.fromkeys(aig.pis, 0)
            at.update((aig.pis[int(n)], int(v)) for n, v in re.findall(r"\bpi(\d+)=([01])", r.stdout))
            return fail([w for w, x, y in todo if aig.compose(x, at) != aig.compose(y, at)] or ["(see abc.log)"])
        if not proved:
            say(f"UNDECIDED: ABC gave no result, see {out}/abc.log")
            return 2
    say("PASS: netlist and RTL are equivalent")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("netlist", help="LibreLane run dir (or a folder holding one), or a netlist file")
    ap.add_argument("--out", help="output folder (default: runs/lec/<name>)")
    a = ap.parse_args()
    import yaml
    t0 = time.time()
    proj = yaml.safe_load(open(f"{REPO}/info.yaml"))["project"]
    cfg = json.load(open(f"{REPO}/src/config.json"))
    path = os.path.abspath(a.netlist)
    if os.path.isdir(path):
        found = [f for sub in ("", "runs/wokwi/") for f in
                 sorted(glob.glob(f"{path}/{sub}*-yosys-synthesis/{proj['top_module']}.nl.v"))]
        if not found:
            die(f"no *-yosys-synthesis/{proj['top_module']}.nl.v in {path}")
        path, name = found[-1], os.path.basename(path)
    else:
        name = os.path.basename(path).split(".")[0]
    if not os.path.isfile(path):
        die(f"{path} not found")
    out = os.path.abspath(a.out or f"{REPO}/runs/lec/{name}")
    os.makedirs(out, exist_ok=True)
    for f in ("abc.log", "differ.txt"):     # of an earlier run
        if os.path.exists(f"{out}/{f}"):
            os.remove(f"{out}/{f}")
    with open(f"{out}/report.txt", "w") as rep:
        def say(s):
            print(s, flush=True)
            rep.write(s + "\n")
        say(f"netlist:    {os.path.relpath(path, REPO)}")
        extract(path, out, cfg, proj)
        with ThreadPoolExecutor() as ex:
            gold, gate = ex.map(lambda s: Design(f"{out}/{s}.json", proj["top_module"], s), ("gold", "gate"))
        tables = fsm_tables(path)
        if tables is None:
            say("note: no yosys-synthesis.log next to the netlist, a recoded FSM will show as a mismatch")
        rc = check(gold, gate, tables or {}, out, say)
        say(f"{time.time() - t0:.0f} s, output in {os.path.relpath(out, REPO)}/")
    for s in ("gold", "gate"):
        os.remove(f"{out}/{s}.json")        # ~100 MB each
    sys.exit(rc)


if __name__ == "__main__":
    main()
