; HDLC stuffing with the bit-stream unit. Bytes BUF..END -> SC0 FIFO A, LSB first.
; From test_mc11.py (HW). BUF and END were Python constants there.

.equ BUF, 0xC0               ; bytes to send, written by the host
.equ END, BUF + 16           ; one past the last byte

        LI   r1, 0
        LIH  r1, 0x1C          ; r1 = 0x1C00, CRC / bit-stream block
        LI   r2, 0x2F          ; CFG: width 16, reflect (input LSB first)
        ST   r2, [r1+0x12]
        LI   r2, 1             ; BS_CFG: EN, TX, K = 5, no NRZI, pack LSB first
        ST   r2, [r1+0x16]
        ST   r2, [r1+0x17]     ; BS_CTL: clear
        LI   r3, BUF
        LI   r4, END
        LI   r6, 0
        LIH  r6, 0x10          ; r6 = 0x1000, SC0 window
byte:   BEQ  r3, r4, done
        LD   r5, [r3+0]
        ADDI r3, r3, 1
        ST   r5, [r1+0x13]     ; DATA: 8 bits (waits while the unit is busy)
        LD   r5, [r1+0x17]     ; BS_STAT
        ANDI r5, r5, 0x20      ; OUT valid?
        BEQ  r5, r0, byte
        LI   r5, 1
        WAIT r5, r5            ; SC0 FIFO A has space
        LD   r5, [r1+0x18]     ; BS_OUT (pops)
        ST   r5, [r6+4]
        JMP  byte
done:   LI   r7, 0
        LIH  r7, 0x20          ; r7 = 0x2000: CRC idle (bit 13)
        WAIT r7, r7            ; let the last bits through
        LD   r5, [r1+0x17]
        ANDI r2, r5, 0x20
        BEQ  r2, r0, part
        LI   r7, 1
        WAIT r7, r7
        LD   r2, [r1+0x18]
        ST   r2, [r6+4]
part:   ANDI r5, r5, 31        ; bits in the packer
        BEQ  r5, r0, end
        LI   r7, 1
        WAIT r7, r7
        ST   r5, [r6+5]        ; tagged: bit count
        LD   r2, [r1+0x19]     ; BS_PART
        LI   r7, 1
        WAIT r7, r7
        ST   r2, [r6+4]
end:    HALT
