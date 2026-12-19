#!/usr/bin/env python3
"""Tests for proto-asm: run.py <proto-asm> [--update]

1. Encodings: names and codes typed in from architecture 1.0 §4 and §6, not
   taken from the C source.
2. The example programs, against hand-encoded words.
3. Messages: each tests/errors/NAME.s must print exactly NAME.txt.
   --update rewrites the .txt files; read the diff before committing it.
"""
import json
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = Path(__file__).parent
TOOL = str(Path(sys.argv[1]).resolve())
failures = 0


def check(what, got, want):
    global failures
    if got != want:
        failures += 1
        show = lambda v: f"0x{v:X}" if isinstance(v, int) else repr(v)
        print(f"FAIL {what}: got {show(got)}, want {show(want)}")


def run(*args, cwd=None):
    return subprocess.run([TOOL, *args], capture_output=True, cwd=cwd)


def read_image(data):
    """{address: word} and metadata, checking the layout on the way."""
    (magic, version, header_size, flags, sections, content, sc, split01, split23, words,
     meta_at, meta_len, crc) = struct.unpack("<4s4H4B4I", data[:32])
    assert (magic, version, header_size, flags, content) == (b"KMSS", 1, 32, 1, 1)
    assert zlib.crc32(data[:28] + bytes(4) + data[32:meta_at]) == crc
    assert (split01, split23) == ((16, 0) if sc < 2 else (0, 16))
    memory, at = {}, 32 + 8 * sections
    for i in range(sections):
        _, _, base, count, _ = struct.unpack("<BBHHH", data[32 + 8 * i:40 + 8 * i])
        for k in range(count):
            assert base + k not in memory
            memory[base + k] = struct.unpack("<H", data[at:at + 2])[0]
            at += 2
    assert at == meta_at and at + meta_len == len(data)
    return memory, json.loads(data[meta_at:])


def assemble_all(source, sc=0):
    with tempfile.NamedTemporaryFile("w", suffix=".s") as f:
        f.write(source)
        f.flush()
        r = run("--core", f"sc{sc}", f.name, "-o", "-")
    if r.returncode:
        print(r.stderr.decode())
        raise SystemExit(f"FAIL: did not assemble:\n{source}")
    return read_image(r.stdout)


def assemble(source, sc=0):
    return assemble_all(source, sc)[0]


def state_word(memory, number=0, sc=0):
    at = 0x1000 + 0x80 * sc + 0x40 + 2 * number
    return memory[at] | memory[at + 1] << 16


# ---- 1. Encodings

CONDITIONS = ("E0 E1 E2 E3 T1P T1C T2P T2C SAD SBD CNT0 SBIT MATCH TXNE TXTAG EXT "
              "ui0 ui1 ui2 ui3 ui4 ui5 ui6 ui7 uio0 uio1 uio2 uio3 uio4 uio5 uio6 uio7").split()
MICRO_OPS = ("NOP SA.LOAD SA.STEP SA.STOP SB.ARM SB.STEP SB.PUSH SB.STOP T1.GO T1.STOP T2.GO "
             "T2.STOP CNT.LDP CNT.LDF CNT.LDB CNT.DEC CLR.E0 CLR.E1 CLR.E2 CLR.E3 CLR.EXT SIG0 "
             "SIG1 NTF1 NTF2 NTF3 MARK SA.SKIP HALT CNT.INC CAP").split()     # 31 DISP: later
PIN_CODES = {"=0": 1, "=1": 2, "=Z": 3, "^": 4, "=SA": 5, "=AUX": 6, "=IDLE": 7}

for code, name in enumerate(CONDITIONS):
    # B is state 1, C is state 2
    word = state_word(assemble(f"A : {name} ? B : C\nB : -> A\nC : -> A\n"))
    check(f"condition {name}", word, code << 27 | 1 << 22 | 2 << 17)
for code, name in enumerate(MICRO_OPS):
    check(f"micro-op {name}", state_word(assemble(f"A : -> A | {name}\n")), code << 5)
    check(f"second micro-op {name}", state_word(assemble(f"A : -> A | T2.GO, {name}\n")), 10 << 5 | code)
for text, code in PIN_CODES.items():
    for k in range(6):
        check(f"O{k}{text}", state_word(assemble(f"A : -> A | O{k}{text}\n")), k << 13 | code << 10)
    if text != "^":
        check(f"LANES{text}", state_word(assemble(f"A : -> A | LANES{text}\n")), 6 << 13 | code << 10)
check("ALL=Z", state_word(assemble("A : -> A | ALL=Z\n")), 7 << 13 | 6 << 10)
check("ALL=IDLE", state_word(assemble("A : -> A | ALL=IDLE\n")), 7 << 13 | 7 << 10)
check("PE", state_word(assemble("A : -> A | PE\n")), 1 << 16)
check("a full state", state_word(assemble("A : -> A\nB : uio7 ? B : A | CAP, O5=1, HALT, PE\n"), 1),
      31 << 27 | 1 << 22 | 0 << 17 | 1 << 16 | 5 << 13 | 2 << 10 | 30 << 5 | 28)

# Directive -> {window offset: word}; every other configuration word must be 0
EVENTS = "T1P T1C T2P T2C E0 E1 E2 E3".split()
FIELDS = {
    ".tmr T1 per=65535 cmp=0xABC rld=15 psc=3 oneshot=1 gate=1 frac=255":
        {0x10: 65535, 0x11: 0xABC, 0x12: 15 | 3 << 4 | 1 << 10 | 1 << 11, 0x13: 255},
    ".tmr T2 per=9 cmp=4": {0x14: 9, 0x15: 4},
    ".evu E2 pin=uio1 edge=rise qual=uio0:1": {0x1F: 9 | 1 << 4 | 1 << 7 | 8 << 8 | 1 << 12},
    ".evu E3 pin=ui5 edge=both sticky=1 qual=ui6:0": {0x20: 5 | 3 << 4 | 1 << 6 | 1 << 7 | 6 << 8},
    ".evu E0 pin=ui4 edge=level": {0x1D: 4},
    ".shf SA order=msb n=16 lanes=8 stream=1 skip1=1 udf=hold":
        {0x1B: 15 | 1 << 4 | 3 << 5 | 1 << 10 | 1 << 11 | 2 << 12},
    ".shf SA n=2 lanes=2 udf=0": {0x1B: 1 | 1 << 5},
    ".shf SA n=4 lanes=4 udf=1": {0x1B: 3 | 2 << 5 | 1 << 12},
    ".shf SB order=msb n=8 lanes=1 ev=T1C pin=uio7 stream=1":
        {0x1C: 7 | 1 << 4 | 1 << 7 | 1 << 10 | 15 << 11},
    ".out O5 idle=1 inv=1 lane=3 oe=lane": {0x26: 1 | 2 | 3 << 7 | 1 << 10},
    ".shf SA n=4 lanes=2\n.out O3 idle=1": {0x1B: 3 | 1 << 5, 0x24: 1 | 1 << 7},    # default lane 3 mod 2
    ".entry A": {},
    ".entry B": {0x28: 1},
}
for i, name in enumerate(EVENTS):
    FIELDS[f".shf SA n=1 ev={name}"] = {0x1B: i << 7}
    FIELDS[f".shf SB n=1 pin=ui3 ev={name}"] = {0x1C: i << 7 | 3 << 11}
for i, name in enumerate("E0 E1 E2 E3 OTHERP OTHERC".split()):
    FIELDS[f".tmr T2 per=1 rst={name}"] = {0x14: 1, 0x16: 1 << 6 | i << 7}
for i, name in enumerate("CLK1 CLK2 MANCH NPART SBBIT E0LVL E1LVL ZERO".split()):
    FIELDS[f".out O0 aux={name}"] = {0x21: i << 2}
for i, name in enumerate("IDLE SA AUX Z".split()):
    FIELDS[f".out O1 init={name}"] = {0x22: i << 5}
for text, words in FIELDS.items():
    memory = assemble(f"{text}\nA : -> A\nB : -> A\n")
    got = {a - 0x1000: w for a, w in memory.items() if a < 0x1040 and w}
    check(text, got, {a: w for a, w in words.items() if w})

# Every pad on every sub-core: PAD_CFG index p, SRC = 8 + 6n + k, MODE in bits 7:6
PADS = [f"uo{i}" for i in range(1, 8)] + [f"uio{i}" for i in range(8)]
for p, pad in enumerate(PADS):
    for sc in range(4):
        for mode, bits in (("pp", 0), ("od", 1 << 6)):
            k = p % 6
            memory = assemble(f".out O{k} pin={pad} mode={mode}\nA : -> A\n", sc)
            pads = {a: w for a, w in memory.items() if a >= 0x1800}
            check(f"{pad} on sc{sc}", pads, {0x1800 + p: 8 + 6 * sc + k | bits})
            base = 0x1000 + 0x80 * sc
            check(f"sc{sc} is complete", sorted(a for a in memory if a < 0x1800),
                  [*range(base + 0x10, base + 0x32), *range(base + 0x40, base + 0x60)])


# ---- 2. Examples, encoded by hand from architecture §4 and §7

EXAMPLES = {
    "uart_tx.s": ([0x00420101, 0x00420000],
                  {0x10: 0x01B1, 0x12: 0x0001, 0x1B: 0x1409, 0x21: 0x0021}, {0x1801: 8}),
    "uart_rx.s": ([0x00400000, 0x30820000, 0x98060000, 0x49060104, 0x21480000, 0x998E0120,
                   0x000000C0, 0x000000DA],
                  {0x10: 0x01B1, 0x12: 0x0004, 0x14: 0x00D8, 0x16: 0x0440, 0x1C: 0x1807, 0x1D: 0x0023}, {}),
}
for name, (states, config, pads) in EXAMPLES.items():
    path = str(HERE.parent / "examples" / name)
    r = run("--core", "sc0", path, "-o", "-")
    check(f"{name} exit code", r.returncode, 0)
    check(f"{name} messages", r.stderr, b"")
    memory, meta = read_image(r.stdout)
    for i in range(16):
        check(f"{name} state {i}", state_word(memory, i), states[i] if i < len(states) else 0)
    check(f"{name} configuration", {a - 0x1000: w for a, w in memory.items() if a < 0x1040 and w}, config)
    check(f"{name} pads", {a: w for a, w in memory.items() if a >= 0x1800}, pads)
    check(f"{name} again", run("--core", "sc0", path, "-o", "-").stdout, r.stdout)
    check(f"{name} T1_PER", meta["config"]["sc0"]["T1_PER"], 433)
check("FERR", meta["symbols"]["sc0"]["FERR"], 7)
check("RX pins", meta["pins"]["sc0"], {"E0": {"pin": "ui3", "name": "RX"}, "SB": {"pin": "ui3"}})
check("RX RST_EN", meta["config"]["sc0"]["T2_CTL.RST_EN"], 1)

# Names change the metadata only; one pin may carry its name in two directives
NAMED = """.out O0 pin=uio0 mode=od idle=1{0}
.out O1 pin=uo1
.evu E1 pin=uio0 edge=fall qual=uio1:1{0}
A : -> A
"""
plain, _ = assemble_all(NAMED.format(""))
named, meta = assemble_all(NAMED.format(" name=SDA"))
check("names leave the words alone", named, plain)
check("named pins", meta["pins"]["sc0"], {
    "O0": {"pad": "uio0", "mode": "od", "idle": 1, "init": "IDLE", "name": "SDA"},
    "O1": {"pad": "uo1", "mode": "pp", "idle": 0, "init": "IDLE"},
    "E1": {"pin": "uio0", "name": "SDA"}})
check("QEN", meta["config"]["sc0"]["EVU1.QEN"], 1)


# ---- 3. Messages

with tempfile.TemporaryDirectory() as tmp:
    for source in sorted((HERE / "errors").glob("*.s")):
        out = Path(tmp) / "out.pei"
        r = run("--core", "sc0", source.name, "-o", str(out), cwd=source.parent)
        warning_only = source.name.startswith("W")
        check(f"{source.name} exit code", r.returncode, 0 if warning_only else 1)
        check(f"{source.name} writes a file", out.exists(), warning_only)
        out.unlink(missing_ok=True)
        want = source.with_suffix(".txt")
        if "--update" in sys.argv:
            want.write_bytes(r.stderr)
        check(f"{source.name} messages", r.stderr.decode(), want.read_text())

print("FAIL" if failures else "PASS")
sys.exit(failures != 0)
