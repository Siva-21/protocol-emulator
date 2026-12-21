#!/usr/bin/env python3
"""Write tests/expected/*.words with the architecture's reference assemblers.

    reference.py <pe_arch1_model folder> <folder with mc11.py>

The model (pe_arch1_model.zip) belongs to Architecture 1.0, and mc11.py (the main-core
model 1.1) to the Main Subsystem specification; neither is in this repository.
Run this after adding or changing an example; read the diff before committing it.

Sub-cores (examples/*.s, placed on sc0): one line per word that is not 0: address, value.
Main core (examples/main/*.s): every word. mc11.py has no `.equ`: those lines are
taken out and their values passed in as its constants.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[2])
from image import config_words, pad_words, program_words  # noqa: E402
from mc11 import assemble  # noqa: E402
from pe import Program  # noqa: E402

HERE = Path(__file__).parent
for source in sorted((HERE.parent / "examples").glob("*.s")):
    text = source.read_text()
    if re.search(r"^\s*\.core", text, re.M):
        continue                                        # whole chips: see run.py
    program = Program(re.sub(r"\sname=\w+", "", text))  # `name=` is only in proto-asm
    words = {0x1000 + offset: w for offset, w in config_words(program).items()}
    words |= {0x1000 + 0x80 * bank + offset: w for (bank, offset), w in program_words(program).items()}
    words |= {0x1800 + pad: w for pad, w in pad_words({0: program}).items()}
    lines = [f"{address:04X} {word:04X}\n" for address, word in sorted(words.items()) if word]
    (HERE / "expected" / f"{source.stem}.words").write_text("".join(lines))

(HERE / "expected" / "main").mkdir(exist_ok=True)
for source in sorted((HERE.parent / "examples" / "main").glob("*.s")):
    text, consts = source.read_text(), {}
    for name, value in re.findall(r"^\.equ\s+(\w+)\s*,\s*([^;\n]+)", text, re.M):
        consts[name] = eval(value, {"__builtins__": {}}, dict(consts))     # numbers, names, + - *
    words, _ = assemble(re.sub(r"^\.equ.*$", "", text, flags=re.M), consts)
    lines = [f"{address:04X} {word:04X}\n" for address, word in enumerate(words)]
    (HERE / "expected" / "main" / f"{source.stem}.words").write_text("".join(lines))
