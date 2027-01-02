"""Waveform recorder and load-image encoder: UART TX bit widths from the trace, and the exact register writes."""
import contextlib
import io
from pe import Program, Chip
from wave import run
from image import config_words, program_words, pad_words, load_script

with contextlib.redirect_stdout(io.StringIO()):
    import test_uart as tu

frames = [tu.frame_8n1(0x55), tu.frame_8n1(0xA3)]
q = list(frames)


def host(t, chip):
    while q and chip.sc.push(q[0]):
        q.pop(0)


tr = run(Chip(Program(tu.UART_TX)), 434 * 21, host=host)
runs = tr.runs("uo2")
assert all(n % 434 == 0 for v, n in runs[1:-1]), runs
assert tr.edges("uo2")[0] == 1                                   # start bit two clocks after GO (state 0 at reset)
print("trace: UART TX runs", runs[:6], "... every inner run a multiple of 434")

p = Program(tu.UART_TX)
cw = config_words(p)
assert cw[0x10] == 433 and cw[0x11] == 0xFFFF and cw[0x12] == 0x0001 and cw[0x1B] == 0x1409 and cw[0x21] == 0x0021
assert program_words(p) == {(0, 0x40): 0x0101, (0, 0x41): 0x0042, (0, 0x42): 0x0000, (0, 0x43): 0x0042}
assert pad_words({0: p}) == {1: 0x0008}
assert len(cw) == 34 and "W 0x1c02 0x0001" in load_script({0: p})
print("image: UART TX config, program and pad words as documented")
print("Tool checks passed")
