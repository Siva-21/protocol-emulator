.core main
        LI   r1, sc0.FER
        LI   r2, sc1.DONE
        LI   r3, sc4.FERR
        LI   r4, main.start
start:  HALT

.core sc0
IDLE : -> FERR
FERR : -> IDLE
