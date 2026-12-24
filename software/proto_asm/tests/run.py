#!/usr/bin/env python3
"""Tests for proto-asm: run.py <proto-asm> [--update]

1. Encodings: names and codes typed in from architecture 1.0 §4 and §6 and, for the
   main core, from Appendix A of the Main Subsystem specification; not taken from the C source.
2. The programs in examples: the UART ones against words encoded by hand, the others
   (architecture §7) against tests/expected/NAME.words (address, word; words not listed
   are 0), written by reference.py with the architecture's reference assembler. The main-core
   ones (examples/main) against tests/expected/main/NAME.words, written with mc11.py.
3. Whole chips: tests/chips and the examples with `.core`, against the same programs assembled one at a time.
4. Messages: each tests/errors/NAME.s (for sc0), tests/main_errors/NAME.s (for the main
   core) and tests/chip_errors/NAME.s (whole chip) must print exactly NAME.txt.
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
    """{address: word} and metadata, checking the layout on the way. meta["at"] is {address: [file, line]}."""
    (magic, version, header_size, flags, sections, content, sc, split01, split23, words,
     meta_at, meta_len, crc) = struct.unpack("<4s4H4B4I", data[:32])
    assert (magic, version, header_size, flags) == (b"KMSS", 1, 32, 1)
    assert content == 1 and sc < 4 or content == 1 and sc == 255 or content == 2 and sc == 255
    assert zlib.crc32(data[:28] + bytes(4) + data[32:meta_at]) == crc
    memory, at, blocks, addresses = {}, 32 + 8 * sections, [], []
    for i in range(sections):
        block, _, base, count, _ = struct.unpack("<BBHHH", data[32 + 8 * i:40 + 8 * i])
        blocks.append(block)
        addresses.append(range(base, base + count))
        for k in range(count):
            assert base + k not in memory
            memory[base + k] = struct.unpack("<H", data[at:at + 2])[0]
            at += 2
    assert blocks == sorted(blocks)         # sub-cores in order, pads last
    for split, first in (split01, 1), (split23, 3):
        assert split in ((16, 24, 32) if {first, first + 1} & set(blocks) else (0,))
        if content == 2 or first == 1 + sc // 2 * 2:        # SEQ_CFG of the pair master agrees
            seq = memory.get(0x1028 + 0x80 * (first - 1))
            assert seq is None or split == {0: 16, 1: 24, 2: 32}[seq >> 5 & 3]
    if content == 1 and sc == 255:                          # the main core: its SRAM from address 0
        assert blocks == [0] and addresses[0].start == 0
    elif content == 1:
        assert set(blocks) - {5} == {sc + 1} | ({sc + 2} if max(split01, split23) > 16 and sc % 2 == 0 else set())
    assert at == meta_at and at + meta_len == len(data)
    meta = json.loads(data[meta_at:])
    assert [len(lines) for lines in meta["lines"]] == [len(a) for a in addresses]
    meta["at"] = {a: at for section, lines in zip(addresses, meta["lines"]) for a, at in zip(section, lines)}
    return memory, meta


def assemble_all(source, sc=0):
    """`sc` is a sub-core number or "main"."""
    with tempfile.NamedTemporaryFile("w", suffix=".s") as f:
        f.write(source)
        f.flush()
        r = run("--core", sc if sc == "main" else f"sc{sc}", f.name, "-o", "-")
    if r.returncode:
        print(r.stderr.decode())
        raise SystemExit(f"FAIL: did not assemble:\n{source}")
    return read_image(r.stdout)


def assemble(source, sc=0):
    return assemble_all(source, sc)[0]


def state_address(number, sc=0):
    return 0x1040 + 0x80 * (sc + number // 16) + 2 * (number % 16)      # past 15: the partner's rows


def state_word(memory, number=0, sc=0):
    at = state_address(number, sc)
    return memory[at] | memory[at + 1] << 16


# ---- 1. Encodings

CONDITIONS = ("E0 E1 E2 E3 T1P T1C T2P T2C SAD SBD CNT0 SBIT MATCH TXNE TXTAG EXT "
              "ui0 ui1 ui2 ui3 ui4 ui5 ui6 ui7 uio0 uio1 uio2 uio3 uio4 uio5 uio6 uio7").split()
MICRO_OPS = ("NOP SA.LOAD SA.STEP SA.STOP SB.ARM SB.STEP SB.PUSH SB.STOP T1.GO T1.STOP T2.GO "
             "T2.STOP CNT.LDP CNT.LDF CNT.LDB CNT.DEC CLR.E0 CLR.E1 CLR.E2 CLR.E3 CLR.EXT SIG0 "
             "SIG1 NTF1 NTF2 NTF3 MARK SA.SKIP HALT CNT.INC CAP DISP").split()
PIN_CODES = {"=0": 1, "=1": 2, "=Z": 3, "^": 4, "=SA": 5, "=AUX": 6, "=IDLE": 7}

for code, name in enumerate(CONDITIONS):
    # B is state 1, C is state 2
    setup = {"MATCH": ".match val=1 mask=1\n", "EXT": ".ext mask=E0\n"}.get(name, "")
    word = state_word(assemble(f"{setup}A : {name} ? B : C\nB : -> A\nC : -> A\n"))
    check(f"condition {name}", word, code << 27 | 1 << 22 | 2 << 17)
for code, name in enumerate(MICRO_OPS):
    setup = ".disp src=SB width=2\n" if name == "DISP" else ""
    check(f"micro-op {name}", state_word(assemble(f"{setup}A : -> A | {name}\n")), code << 5)
    check(f"second micro-op {name}", state_word(assemble(f"{setup}A : -> A | T2.GO, {name}\n")), 10 << 5 | code)
for text, code in PIN_CODES.items():
    for k in range(6):
        check(f"O{k}{text}", state_word(assemble(f"A : -> A | O{k}{text}\n")), k << 13 | code << 10)
    if text != "^":
        check(f"LANES{text}", state_word(assemble(f"A : -> A | LANES{text}\n")), 6 << 13 | code << 10)
for k in range(1, 6):
    check(f"PAT{k}", state_word(assemble(f".pat P{k} O0=1\nA : -> A | PAT{k}\n")), 7 << 13 | k << 10)
check("ALL=Z", state_word(assemble("A : -> A | ALL=Z\n")), 7 << 13 | 6 << 10)
check("ALL=IDLE", state_word(assemble("A : -> A | ALL=IDLE\n")), 7 << 13 | 7 << 10)
check("PE", state_word(assemble("A : -> A | [PE]\n")), 1 << 16)
check("a full state", state_word(assemble("A : -> A\nB : uio7 ? B : A | CAP, O5=1, HALT, [PE]\n"), 1),
      31 << 27 | 1 << 22 | 0 << 17 | 1 << 16 | 5 << 13 | 2 << 10 | 30 << 5 | 28)

# Main core: the examples of Appendix A, at address 1 (branches and jumps go to themselves)
APPENDIX_A = {
    "ADD r1, r2, r3": 0x0298, "ADDI r1, r2, -1": 0x12BF, "SHI r1, r2, SRA 4": 0x22A4,
    "ANDI r1, r2, 63": 0x32BF, "LD r1, [r2+5]": 0x4285, "ST r1, [r2+5]": 0x5285,
    "BEQ r1, r2, here": 0x62BF, "BNE r1, r2, here": 0x72BF, "LI r1, -256": 0x8300,
    "LIH r1, 0x1C": 0x921C, "JMP here": 0xAFFF, "JAL here": 0xBFFF, "NOP": 0xC004, "HALT": 0xC002,
    "IRQ": 0xC003, "WAIT r2, r1": 0xC441, "JR r3": 0xC0C0, "BLTU r1, r2, here": 0xD2BF,
    "LDB r1, [r2+5]": 0xE285, "STB r1, [r2+5]": 0xF285,
}


def main_words(source):
    memory = assemble(source, "main")
    return [memory[a] for a in range(len(memory))]


for text, word in APPENDIX_A.items():
    check(f"main {text}", main_words(f"NOP\nhere: {text}\n")[1], word)
for fn, name in enumerate("ADD SUB AND OR XOR SLL SRL SRA".split()):
    check(f"main {name}", main_words(f"{name} r7, r6, r5\n")[0], 7 << 9 | 6 << 6 | 5 << 3 | fn)
for t, name in enumerate("SLL SRL SRA".split()):
    check(f"main SHI {name}", main_words(f"SHI r1, r2, {name} 15\n")[0], 0x2000 | 1 << 9 | 2 << 6 | t << 4 | 15)
check("main LA", main_words("LA r3, 0x1C10\nLA r4, -2\n"), [0x8610, 0x961C, 0x88FE, 0x98FF])
check("main [rs] is [rs+0], any case", main_words("ld R1, [r2]\nLd r1, [r2 + 0]\n"), [0x4280] * 2)
check("main branch 31 forward", main_words("BEQ r0, r0, b\n" + "NOP\n" * 31 + "b: HALT\n")[0], 0x601F)
check("main branch 32 back", main_words("a: NOP\n" + "NOP\n" * 30 + "BNE r0, r0, a\n")[31], 0x7020)
check("main JMP back over the start", main_words("NOP\nNOP\nJMP 0\n")[2], 0xAFFD)
check("main .word and .byte", main_words(".word 1, -1, 0xFFFF, 'A'\n.byte 1, 2, 3\n.byte -1\n"),
      [1, 0xFFFF, 0xFFFF, 0x41, 0x0201, 0x0003, 0x00FF])
check("main characters", main_words(".word '\\n', '\\0', '\\'', '\\\\', ' '\n"), [10, 0, 39, 92, 32])
check("main values", main_words(".equ B, A * 2 + 1\n.equ A, end - start\nstart: .word B, -A, 2 - 3 * 4\nend:\n"),
      [7, 0xFFFD, 0xFFF6])
memory, meta = assemble_all(".equ BUF, 0xF0\nloop: LD r1, [r0+BUF - 0xC0]\nJMP loop\nmsg: .byte 1\n", "main")
check("main symbols", meta["symbols"]["main"], {"BUF": 0xF0, "loop": 0, "msg": 2})
check("main target", meta["target"], {"cores": ["main"], "entry": {"main": 0}})
check("main lines", meta["lines"], [[[0, 2], [0, 3], [0, 4]]])


# Words a program does not set: programming guide §8.3
def defaults(lanes=1):
    return {0x11: 0xFFFF, 0x15: 0xFFFF, 0x1B: 7, 0x1C: 7} | {0x21 + k: k % lanes << 7 for k in range(6)}


# Directive -> {window offset: word}; every other configuration word must have its default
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
    ".cnt pre=0x1234 wrap=1": {0x17: 0x1234, 0x18: 1 << 8},
    ".cnt dec=E1 inc=T2P": {0x18: 1 | 1 << 1 | 1 << 4 | 5 << 5},
    ".match val=0x7E mask=0xFF": {0x19: 0x7E, 0x1A: 0xFF},
    ".pre P0 ev=E0 vec=A": {0x2A: 1},
    ".pre P1 ev=EXT vec=B always=1\n.ext mask=ERR": {0x2B: 1 | 7 << 1 | 1 << 4 | 1 << 9, 0x27: 1 << 9},
    ".ext mask=MB,SIG mb=3 sig=5 sticky=1": {0x27: 1 << 6 | 1 << 7 | 3 << 10 | 5 << 12 | 1 << 15},
    ".disp src=FAHEAD base=13 width=3": {0x29: 2 | 13 << 2 | 1 << 6},
    ".disp src=IN base=14 width=2": {0x29: 3 | 14 << 2},
    ".disp src=IN base=uio1 width=2": {0x29: 3 | 9 << 2},
    ".split 24": {0x28: 1 << 5},
    ".split 32\n.entry B": {0x28: 2 << 5 | 1},
    ".pat P1 O0=0 O1=1 O2=Z O3=^ O4=SA O5=AUX": {0x2C + k: k + 1 for k in range(6)},
    ".pat P5 O4=IDLE": {0x30: 7 << 12},
    ".pat P2 O0=1\n.pat P3 O0=^": {0x2C: 2 << 3 | 4 << 6},
    ".sbit SB": {0x28: 1 << 13},
    ".sbit SA": {},
    ".sbit SB\n.entry B": {0x28: 1 << 13 | 1},
    ".entry A": {},
    ".entry B": {0x28: 1},
}
for i, name in enumerate(EVENTS):
    FIELDS[f".shf SA n=1 ev={name}"] = {0x1B: i << 7}
    FIELDS[f".shf SB n=1 pin=ui3 ev={name}"] = {0x1C: i << 7 | 3 << 11}
for i, name in enumerate("E0 E1 E2 E3 T1P T2P SA.SHIFT SB.CAP".split()):
    FIELDS[f".cnt dec={name}"] = {0x18: 1 | i << 1}
    FIELDS[f".cnt inc={name}"] = {0x18: 1 << 4 | i << 5}
for i, name in enumerate("E0 E1 E2 E3 T1P T2P ERR EXT".split()):
    FIELDS[f".ext mask=E0\n.pre P0 ev={name} vec=B"] = {0x27: 1, 0x2A: 1 | i << 1 | 1 << 4}
for i, name in enumerate("E0 E1 E2 E3 T1P T2P MB SIG RXFULL ERR".split()):
    FIELDS[f".ext mask={name}"] = {0x27: 1 << i}
for i, name in enumerate("SB FBNEW FAHEAD IN".split()):
    FIELDS[f".disp src={name} width=2"] = {0x29: i}
for i, name in enumerate("E0 E1 E2 E3 OTHERP OTHERC".split()):
    FIELDS[f".tmr T2 per=1 rst={name}"] = {0x14: 1, 0x16: 1 << 6 | i << 7}
for i, name in enumerate("CLK1 CLK2 MANCH NPART SBBIT E0LVL E1LVL ZERO".split()):
    FIELDS[f".out O0 aux={name}"] = {0x21: i << 2}
for i, name in enumerate("IDLE SA AUX Z".split()):
    FIELDS[f".out O1 init={name}"] = {0x22: i << 5}
for text, words in FIELDS.items():
    memory = assemble(f"{text}\nA : -> A\nB : -> A\n")
    got = {a - 0x1000: w for a, w in memory.items() if a < 0x1040 and w}
    lanes = int(text.split("lanes=")[1].split()[0]) if ".shf SA" in text and "lanes=" in text else 1
    check(text, got, {a: w for a, w in (defaults(lanes) | words).items() if w})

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


# SA lanes straight to pads: SRC 32 + lane on sc0, 40 + lane on sc2
for sc, first in ((0, 32), (2, 40)):
    memory, meta = assemble_all(".tap pins=uio1:4\nA : -> A\n", sc)
    check(f".tap on sc{sc}", {a: w for a, w in memory.items() if a >= 0x1800},
          {0x1808 + lane: first + lane for lane in range(4)})
    check(f".tap pins on sc{sc}", meta["pins"][f"sc{sc}"], {"TAP": {"pad": "uio1", "count": 4}})

_, meta = assemble_all(""".cnt dec=SA.SHIFT
.ext mask=E0,T2P
.disp src=FBNEW base=9 width=2
.pre P1 ev=E1 vec=B
.pat P2 O3=^
A : -> A
B : -> A
""")
check("configuration by name", meta["config"]["sc0"], {
    "CNT_CTL.DEC_EN": 1, "CNT_CTL.DEC_SEL": "SA.SHIFT", "EXT_CFG.MASK": "E0,T2P",
    "DISP_CFG.SRC": "FBNEW", "DISP_CFG.BASE": 9, "DISP_CFG.WIDTH3": 0,
    "PRE1.EN": 1, "PRE1.EV": "E1", "PRE1.VECTOR": 1, "PATO3.PAT2": "^"})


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
    check(f"{name} configuration", {a - 0x1000: w for a, w in memory.items() if a < 0x1040 and w}, {a: w for a, w in (defaults() | config).items() if w})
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

# `.split`: states past 15 go to the partner's rows. `.base 8`: only rows 8 to 15, and the entry is state 8.
# Any sub-core of a kind; the states are told apart by their jump targets.
def jumps(count):
    return "".join(f"S{i} : -> S{i}\n" for i in range(count))


for sc in (0, 2):
    for split in (24, 32):
        memory, meta = assemble_all(f".split {split}\n{jumps(split)}", sc)
        check(f"states with .split {split} on sc{sc}", [state_word(memory, i, sc) for i in range(split)],
              [i << 22 | i << 17 for i in range(split)])
        own, partner = 0x1000 + 0x80 * sc, 0x1080 + 0x80 * sc
        check(f"words with .split {split} on sc{sc}", sorted(memory), [
            *range(own + 0x10, own + 0x32), *range(own + 0x40, own + 0x60),
            *range(partner + 0x40, partner + 0x40 + 2 * (split - 16))])
        check(f"number of the last state, .split {split}", meta["symbols"][f"sc{sc}"][f"S{split - 1}"], split - 1)
    memory, meta = assemble_all(f".base 8\n{jumps(8)}", sc + 1)
    check(f"states with .base 8 on sc{sc + 1}", [state_word(memory, i, sc + 1) for i in range(8, 16)],
          [i << 22 | i << 17 for i in range(8, 16)])
    own = 0x1080 + 0x80 * sc
    check(f"words with .base 8 on sc{sc + 1}", sorted(memory), [*range(own + 0x10, own + 0x32), *range(own + 0x50, own + 0x60)])
    check("entry with .base 8", (memory[own + 0x28], meta["target"]["entry"][f"sc{sc + 1}"]), (8, 8))
memory, _ = assemble_all(".base 8\n.entry S2\n" + jumps(3), 1)
check(".entry with .base 8", memory[0x10A8], 10)

CHIPS = [f for f in sorted((HERE.parent / "examples").glob("*.s")) if "\n.core" in f.read_text()]
for expected in sorted((HERE / "expected").glob("*.words")):
    source = HERE.parent / "examples" / f"{expected.stem}.s"
    r = run("--core", "sc0", str(source), "-o", "-")
    check(f"{source.name} messages", r.stderr, b"")
    memory, _ = read_image(r.stdout)
    words = [line.split() for line in expected.read_text().splitlines()]
    check(source.name, {a: w for a, w in memory.items() if w}, {int(a, 16): int(w, 16) for a, w in words})

check("every example is tested", {f.stem for f in (HERE.parent / "examples").glob("*.s")},
      {f.stem for f in (HERE / "expected").glob("*.words")} | {f.stem for f in CHIPS})

for source in sorted((HERE.parent / "examples" / "main").glob("*.s")):
    r = run("--core", "main", str(source), "-o", "-")
    check(f"main/{source.name} messages", r.stderr, b"")
    memory, _ = read_image(r.stdout)
    words = [line.split() for line in (HERE / "expected" / "main" / f"{source.stem}.words").read_text().splitlines()]
    check(f"main/{source.name}", memory, {int(a, 16): int(w, 16) for a, w in words})


# ---- 3. Whole chips

def flatten(core, text, folder):
    """The lines of one core, includes pasted in: what --core should see."""
    lines, current = [], None
    for line in text.splitlines():
        words = line.split(";")[0].split()
        if words[:1] == [".core"]:
            current = words[1]
        elif words[:1] == [".include"]:
            path = folder / words[1].strip('"')
            lines += flatten(None, path.read_text(), path.parent) if current == core else []
        elif current == core:
            lines.append(line)
    return lines


for source in [*sorted((HERE / "chips").glob("*.s")), *CHIPS]:
    r = run(str(source), "-o", "-")
    check(f"{source.name} messages", r.stderr, b"")
    memory, meta = read_image(r.stdout)
    expected, cores = {}, meta["target"]["cores"]
    for core in cores:
        one, one_meta = assemble_all("\n".join(flatten(core, source.read_text(), source.parent)),
                                     "main" if core == "main" else int(core[2]))
        check(f"{source.name}: {core} pads are free", set(one) & set(expected), set())
        expected |= one
        for key in ("symbols", "pins", "config"):
            if core in one_meta[key]:
                check(f"{source.name}: {core} {key}", meta[key][core], one_meta[key][core])
        check(f"{source.name}: {core} entry", meta["target"]["entry"][core], one_meta["target"]["entry"][core])
    check(source.name, memory, expected)

    # Every word of a state must point at the line its label is on
    files = [Path(f["file"]).read_text().splitlines() for f in meta["sources"]]
    for core in set(cores) - {"main"}:
        for label, number in meta["symbols"][core].items():
            at = state_address(number, int(core[2]))
            for file, line in meta["at"][at], meta["at"][at + 1]:
                check(f"{source.name}: {core} {label}", files[file][line - 1].split()[0], label)

# Sub-core labels in main-core code: state numbers, also past 15 and from 8 with `.base 8`
with tempfile.NamedTemporaryFile("w", suffix=".s") as f:
    f.write(".core main\nLI r1, sc0.S17\nLI r2, sc1.S2 * 2 + sc0.S0\n.word sc0.S23, sc1.S0\n"
            f".core sc0\n.split 24\n{jumps(24)}.core sc1\n.base 8\n{jumps(3)}")
    f.flush()
    r = run(f.name, "-o", "-")
check("sub-core labels messages", r.stderr, b"")
memory, meta = read_image(r.stdout)
check("sub-core labels", [memory[a] for a in range(4)], [0x8200 | 17, 0x8400 | 10 * 2, 23, 8])

r = run("mixed.s", "-o", "-", cwd=HERE / "chips")
meta = read_image(r.stdout)[1]
check("cores", meta["target"]["cores"], ["sc0", "sc1", "sc3"])
check("files, each one once", [f["file"] for f in meta["sources"]],
      ["mixed.s", "parts/uart_tx_body.s", "parts/wait.s", "../../examples/spi_controller.s"])
check("pads of sc3 and sc1 and their lines", meta["lines"][-1][-2:], [[0, 3], [0, 7]])


# ---- 4. Messages

with tempfile.TemporaryDirectory() as tmp:
    for source in [*sorted((HERE / "errors").glob("*.s")), *sorted((HERE / "main_errors").glob("*.s")),
                   *sorted((HERE / "chip_errors").glob("*.s"))]:
        out = Path(tmp) / "out.pei"
        core = {"chip_errors": [], "main_errors": ["--core", "main"]}.get(source.parent.name, ["--core", "sc0"])
        r = run(*core, source.name, "-o", str(out), cwd=source.parent)
        warning_only = source.name.startswith("W")
        check(f"{source.name} exit code", r.returncode, 0 if warning_only else 1)
        check(f"{source.name} writes a file", out.exists(), warning_only)
        out.unlink(missing_ok=True)
        want = source.with_suffix(".txt")
        if "--update" in sys.argv:
            want.write_bytes(r.stderr)
        check(f"{source.name} messages", r.stderr.decode(), want.read_text() if want.exists() else None)

# An included file is a source too: never overwrite it
with tempfile.TemporaryDirectory() as tmp:
    part, chip = Path(tmp) / "part.s", Path(tmp) / "chip.s"
    part.write_text("A : -> A\n")
    chip.write_text('.core sc0\n.include "part.s"\n')
    check("output over an included file", run(str(chip), "-o", str(part)).returncode, 1)
    check("the included file is unchanged", part.read_text(), "A : -> A\n")

# `.tap` exists on sc0 and sc2 only
for sc in range(4):
    r = run("--core", f"sc{sc}", str(HERE.parent / "examples/parallel_8080.s"), "-o", "-")
    check(f".tap on sc{sc} is refused", b"error[E0204]" in r.stderr, sc % 2 == 1)

print("FAIL" if failures else "PASS")
sys.exit(failures != 0)
