from mc import assemble, MainCore, CRCUnit
from pe import Program, Chip
import test_uart as tu

# CRC unit check value: CRC-8/SMBUS (poly 0x07, init 0) of "123456789" is 0xF4
u = CRCUnit(); u.poly, u.width = 0x07, 8
for ch in b"123456789":
    u.write_data(ch)
    while u.busy:
        u.tick()
assert u.val == 0xF4, hex(u.val)
# reflected CRC-16/ARC (poly 0xA001 reflected, init 0) check value 0xBB3D
u = CRCUnit(); u.poly, u.width, u.reflect = 0xA001, 16, 1
for ch in b"123456789":
    u.write_data(ch)
    while u.busy:
        u.tick()
assert u.val == 0xBB3D, hex(u.val)
u = CRCUnit(); u.poly, u.width, u.reflect, u.val = 0xEDB88320, 32, 1, 0xFFFFFFFF
for ch in b"123456789":
    u.write_data(ch)
    while u.busy:
        u.tick()
assert u.val ^ 0xFFFFFFFF == 0xCBF43926, hex(u.val ^ 0xFFFFFFFF)
print("CRC unit check values OK (CRC-8/SMBUS 0xF4, CRC-16/ARC 0xBB3D, CRC-32 0xCBF43926)")

MAIN = """
; Send BUF[0..LEN-1] as UART 8E1 on sub-core 0, followed by a CRC-8/SMBUS byte.
; Parity, framing and CRC are computed here; the sub-core only streams bits.
        LI   r1, 0
        LIH  r1, 0x10          ; r1 = 0x1000  sub-core 0 window
        LI   r2, 0
        LIH  r2, 0x1C          ; r2 = 0x1C00  system block (CRC unit at +0x10)
        LI   r6, 7
        ST   r6, [r2+0x10]     ; CRC_POLY_L = 0x07 (POLY_H stays 0)
        ST   r6, [r2+0x12]     ; CRC_CFG    = width 8, MSB first
        ST   r0, [r2+0x14]     ; CRC_VAL    = 0
        LI   r3, LEN
        LI   r5, 1             ; WAIT mask: sub-core 0 FIFO A not full
        LI   r2, BUF
loop:   LD   r4, [r2]
        JAL  send
        ADDI r2, r2, 1
        ADDI r3, r3, -1
        BNE  r3, r0, loop
        LI   r2, 0
        LIH  r2, 0x1C
        LD   r4, [r2+0x14]     ; CRC result (stalls until the unit is idle)
        LI   r2, -1            ; mark: do not feed the CRC with its own value
        JAL  send
        HALT

; send r4 as 8E1; r2 >= 0 means also feed the CRC unit
send:   SHI  r6, r4, SRL 4
        XOR  r6, r6, r4
        SHI  r5, r6, SRL 2
        XOR  r6, r6, r5
        SHI  r5, r6, SRL 1
        XOR  r6, r6, r5
        ANDI r6, r6, 1         ; even parity bit
        SHI  r6, r6, SLL 9
        SHI  r5, r4, SLL 1     ; data at [8:1], start bit [0] = 0
        OR   r6, r6, r5
        LI   r5, 1
        SHI  r5, r5, SLL 10    ; stop bit [10] = 1
        OR   r6, r6, r5
        LI   r5, 1
        WAIT r5, r5            ; sleep until sub-core 0 FIFO A has space
        ST   r6, [r1+0x04]     ; push frame (FIFO A, window offset 4)
        BLTU r2, r1, feed      ; r2 is a buffer pointer (< 0x1000): feed CRC
        JR   r7
feed:   LI   r5, 0
        LIH  r5, 0x1C
        ST   r4, [r5+0x13]     ; CRC_DATA <- byte (8 clocks, bit-serial)
        JR   r7
"""
BUF, data = 0xF0, [0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39]
words, sym = assemble(MAIN, {"BUF": BUF, "LEN": len(data)})
print(f"main-core program: {len(words)} words")
chip = Chip(Program(tu.UART_TX.replace("n=10", "n=11")))
core = MainCore(words, [chip.sc], {BUF + i: b for i, b in enumerate(data)})
tx = []
for t in range(434 * 11 * 12 + 2000):
    core.tick()
    chip.step([1] * 16)
    tx.append(chip.pads_out()["uo2"][0])
dec, starts = tu.decode_uart(tx, 434, 9)
vals = [v & 0xFF for v, s in dec]
print("UART out:", [hex(v) for v in vals], " parity ok:",
      all((bin(v & 0x1FF).count("1") % 2) == 0 for v, s in dec), " gaps:", sorted(set(b - a for a, b in zip(starts, starts[1:]))))
assert vals == data + [0xF4] and core.halted
print("System check passed: main core framing + parity + CRC trailer, sub-core streaming")
