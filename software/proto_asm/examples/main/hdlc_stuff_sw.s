; HDLC-style bit stuffing: after five 1s in a row, insert a 0.
; Input : LEN bytes at BUF, sent LSB first.
; Output: 16-bit words to SC0 FIFO A (bit 0 is sent first).
; Last  : tagged word = number of valid bits, then the partial word.
; r1 temp   r2 in ptr   r3 end ptr   r4 byte+sentinel
; r5 out word   r6 out bit mask   r7 run of 1s
; From stuff_test.py (SRC). BUF and END were Python constants there.

.equ BUF, 0xC0               ; bytes to send, written by the host
.equ END, BUF + 16           ; one past the last byte

start:  LI   r2, BUF
        LI   r3, END
        LI   r5, 0
        LI   r6, 1
        LI   r7, 0
byte:   BEQ  r2, r3, done      ; all bytes sent
        LD   r4, [r2+0]
        ADDI r2, r2, 1
        LI   r1, 0
        LIH  r1, 1             ; r1 = 0x100
        OR   r4, r4, r1        ; sentinel above bit 7
bit:    LI   r1, 1
        BEQ  r4, r1, byte      ; only the sentinel left: next byte
        ANDI r1, r4, 1         ; next data bit
        SHI  r4, r4, SRL 1
        BEQ  r1, r0, zero
        OR   r5, r5, r6        ; emit 1
        ADDI r7, r7, 1
        JMP  adv
zero:   LI   r7, 0             ; emit 0 (bit already 0), run ends
adv:    SHI  r6, r6, SLL 1     ; next output bit position
        BNE  r6, r0, chk       ; word not full yet
        LI   r1, 1
        WAIT r1, r1            ; sleep until SC0 FIFO A has space
        LI   r1, 0
        LIH  r1, 0x10          ; r1 = 0x1000, SC0 window
        ST   r5, [r1+4]        ; push data word
        LI   r5, 0
        LI   r6, 1
chk:    LI   r1, 5
        BNE  r7, r1, bit
        LI   r7, 0             ; five 1s: stuff a 0
        JMP  adv
done:   LI   r4, 0             ; count bits in the partial word
cnt:    SHI  r6, r6, SRL 1
        BEQ  r6, r0, flush
        ADDI r4, r4, 1
        JMP  cnt
flush:  BEQ  r4, r0, end
        LI   r1, 0
        LIH  r1, 0x10
        LI   r6, 1
        WAIT r6, r6
        ST   r4, [r1+5]        ; tagged word: valid bits in the last word
        LI   r6, 1
        WAIT r6, r6
        ST   r5, [r1+4]        ; last (partial) word
end:    HALT
