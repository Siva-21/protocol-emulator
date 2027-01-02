"""Timer T1 and its 8-bit fraction, seen from the main core's side (bus only).

    test_t1_fraction       average period = PER + 1 + FRAC/256, exact over 256 periods
    test_t1_fraction_off   T1_FRAC changed to 0 without SOFT_RESET: every later
                           period is PER + 1 again, also after a carry (KAN-45)
"""

import cocotb

from env import image
from env.tb import HALT, SubcoreTB

PROGRAM = "verification/tb/subcore/protocols/timer/t1_free_run.s"
DBG_T1, T1_FRAC = 0x0A, 0x13
PERIOD = 10                                   # PER + 1 of the program


async def setup(dut, core):
    """T1 running, core halted: timers run on while halted, and configuration
    writes are only accepted then."""
    tb = SubcoreTB(dut)
    await tb.load(image.assemble(PROGRAM, core=core))
    await tb.cycles(20)
    win = tb.window(core)
    await win.ctrl(HALT)
    assert (await win.status())["halted"]
    return tb, win


async def periods(tb, win, n):
    """Lengths in clocks of the next n full T1 periods, from one DBG_T1 read per clock."""
    lengths, length, prev = [], None, None
    while len(lengths) < n:
        cnt = await tb.bus.read(win.base + DBG_T1)
        if cnt == 0 and prev not in (None, 0):
            if length is not None:
                lengths.append(length)
            length = 0
        if length is not None:
            length += 1
        prev = cnt
    return lengths


@cocotb.test()
@cocotb.parametrize(core=["sc0", "sc1"])
async def test_t1_fraction(dut, core):
    """Each period is PER + 1 or PER + 2, and 256 of them add exactly FRAC clocks."""
    tb, win = await setup(dut, core)
    for frac in (0x00, 0x01, 0x80, 0xC7, 0xFF):
        await tb.bus.write(win.base + T1_FRAC, frac)
        await tb.cycles(3 * PERIOD)
        got = await periods(tb, win, 256)
        assert set(got) <= {PERIOD, PERIOD + 1}, f"FRAC=0x{frac:02X}: period lengths {sorted(set(got))}"
        assert sum(got) == 256 * PERIOD + frac, \
            f"FRAC=0x{frac:02X}: 256 periods took {sum(got)} clocks, expected {256 * PERIOD + frac}"
    await tb.finish([core])


@cocotb.test()
@cocotb.parametrize(core=["sc0", "sc1"])
async def test_t1_fraction_off(dut, core):
    """Switch FRAC off at 32 points spread over the accumulator sequence. With
    FRAC = 0xC7 most of them fall in a stretched period (carry set)."""
    tb, win = await setup(dut, core)
    wrong = []
    for k in range(32):
        await tb.bus.write(win.base + T1_FRAC, 0xC7)
        await tb.cycles(5 * PERIOD + 7 * k)
        await tb.bus.write(win.base + T1_FRAC, 0)
        await tb.cycles(3 * PERIOD)           # the period with the carry may still be long
        got = await periods(tb, win, 4)
        if got != [PERIOD] * 4:
            wrong.append((k, got))
    assert not wrong, (f"T1 still stretched with FRAC = 0 in {len(wrong)} of 32 cases, "
                       f"first: case {wrong[0][0]}, periods {wrong[0][1]} (expected {PERIOD})")
    await tb.finish([core])
