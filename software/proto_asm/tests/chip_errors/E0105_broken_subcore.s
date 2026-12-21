; sc0 has an error: the main core says nothing more about its labels
.core main
        LI   r1, sc0.FERR
        HALT

.core sc0
IDLE : -> FERR
FERR : -> NOWHERE
