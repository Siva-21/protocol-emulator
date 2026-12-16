"""Checks of the environment itself, before any protocol test is trusted:
the Image reader, the bus master and address decode, and the loader."""

import struct

import cocotb

from env import image
from env.tb import HALT, PIN_LAYER, WINDOW, SubcoreTB, out_pad_index

PROGRAM = "software/proto_asm/examples/uart_tx.s"     # any program with a pad section


@cocotb.test()
async def test_image_reader(dut):
    """The reader accepts the assembler's Image and refuses each broken one (§9)."""
    img = image.assemble(PROGRAM)
    kinds = [s.kind for s in img.sections]
    assert kinds == sorted(kinds, key=lambda k: k == "pad"), "pad sections must come last"
    assert len(img.writes()) == img.header["word_count"]
    assert img.symbols("sc0") and img.config("sc0"), "metadata missing"

    raw = image.assemble_bytes(PROGRAM)
    words_end = 32 + 8 * img.header["section_count"] + 2 * img.header["word_count"]

    def patched(offset, fmt, value):
        b = bytearray(raw)
        struct.pack_into(fmt, b, offset, value)
        return bytes(b)

    broken = {
        "short file": raw[:20],
        "magic": b"XMSS" + raw[4:],
        "version": patched(4, "<H", 2),
        "word data past the end": raw[:words_end - 2],
        "crc": patched(28, "<I", img.header["crc32"] ^ 1),
        "a word changed": patched(words_end - 2, "<H", 0xBEEF),
        "metadata not JSON": raw[:words_end] + b"x" + raw[words_end + 1:],
    }
    for what, data in broken.items():
        try:
            image.load(data)
        except image.ImageError as e:
            dut._log.info("refused (%s): %s", what, e)
        else:
            raise AssertionError(f"reader accepted a broken Image: {what}")


@cocotb.test()
async def test_bus(dut):
    """Writes and reads reach the right target; unmapped addresses are refused."""
    tb = SubcoreTB(dut)
    await tb.reset()
    for v in (0x5A5A & 0x7FFF, 0x25A5, 0):
        await tb.bus.write(PIN_LAYER + 0x10, v)                 # GPIO_OUT, read back
        assert await tb.bus.read(PIN_LAYER + 0x10) == v
    for core, value in (("sc0", 0x5), ("sc1", 0xA)):
        assert await tb.window(core).mailbox(value) == value
    assert await tb.sc0.mailbox() == 0x5, "SC1 write reached SC0"
    for core in WINDOW:
        st = await tb.window(core).status()
        assert st["halted"] and st["state"] == 0, f"{core} after reset: {st}"
        assert await tb.window(core).levels() == dict(fa=0, fb=0, fb_tag=0)
    for addr in (0x0000, 0x1100, 0x1820, 0x1C00):
        try:
            await tb.bus.write(addr, 0)
        except ValueError:
            pass
        else:
            raise AssertionError(f"address 0x{addr:04X} accepted")
    await tb.finish(cores=WINDOW)


@cocotb.test()
@cocotb.parametrize(core=["sc0", "sc1"], same_clock=[False, True])
async def test_load(dut, core, same_clock):
    """The loader brings a program up on either sub-core (CTRL.RUN or run_i)
    and the output pad shows the idle level; HALT stops it again. Also checks
    that an SVA failure reaches finish(): PAD-2 must fire when the program's
    own pad is declared unused."""
    tb = SubcoreTB(dut)
    img = image.assemble(PROGRAM, core=core)
    await tb.load(img, start=False)
    pad = next(p["pad"] for p in img.pins(core).values() if "pad" in p)
    assert tb.pads.level(pad) == 1, f"{pad} not at its idle level after load"
    await tb.start([core], same_clock=same_clock)
    await tb.cycles(1000)

    sva = dut.u_pads_sva
    tb.log.info("self-check: the next PAD-2 'SVA FAIL' lines are expected")
    sva.quiet.value = int(sva.quiet.value) | (1 << out_pad_index(pad))
    await tb.cycles(5)
    assert tb.sva_errors() > 0, "PAD-2 did not fire on a driven pad marked unused"
    sva.quiet.value = int(sva.quiet.value) & ~(1 << out_pad_index(pad))
    await tb.cycles(2)
    tb.sva_base[sva._name] = int(sva.errors.value)          # expected failures, not counted

    await tb.window(core).ctrl(HALT)
    assert (await tb.window(core).status())["halted"]
    await tb.finish([core], allow=("fa_empty",))
