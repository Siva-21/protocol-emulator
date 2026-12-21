; Send BUF[0..LEN-1] as UART 8E1 on sub-core 0, followed by a CRC-8/SMBUS byte.
; Parity, framing and CRC are computed here; the sub-core only streams bits.
; From architecture 1.0, test_system.py (MAIN). Runs with examples/uart_tx.s on sc0, n=11.
; BUF and LEN were Python constants there.

.equ BUF, 0xF0               ; 9 bytes, written by the host
.equ LEN, 9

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
