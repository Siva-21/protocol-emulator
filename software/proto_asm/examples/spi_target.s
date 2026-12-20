; Architecture 1.0 §7.4
.out O0 pin=uio2 mode=pp idle=1 init=Z                                 ; MISO, released while not selected
.evu E0 pin=ui5 edge=fall                                              ; CS_n fall
.evu E1 pin=ui5 edge=rise                                              ; CS_n rise
.evu E2 pin=ui6 edge=rise                                              ; SCK rise: sample MOSI
.evu E3 pin=ui6 edge=fall                                              ; SCK fall: next MISO bit
.shf SA order=msb n=8 ev=E3 stream=1 udf=1
.shf SB order=msb n=8 ev=E2 pin=ui7 stream=1
.pre P0 ev=E1 vec=ABORT always=1                                       ; CS_n rising aborts from any state
.entry IDLE
ABORT: -> IDLE              | O0=Z, SA.STOP
IDLE : E0 ? XFER : IDLE     | SB.ARM
XFER : -> XFER              | O0=SA, SA.LOAD
