        LD   r1, [r2-1]
        ADD  r1, r2
        LI   r1, 5 6
r3:     NOP
2go:    NOP
here:   .equ X, 1
        BEQ  r1, r2, +
