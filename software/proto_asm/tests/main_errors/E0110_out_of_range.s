.equ BUF, 0x1F0
        LI   r1, 300
        LIH  r1, -1
        ADDI r1, r1, 32
        ANDI r1, r1, -1
        SHI  r1, r1, SLL 16
        LD   r1, [r2+BUF]
        JMP  512
        LA   r1, 0x10000
.word 65536
.byte 256
.equ BIG, 4096 * 4096 * 4096
.equ HUGE, 99999999999
        HALT
