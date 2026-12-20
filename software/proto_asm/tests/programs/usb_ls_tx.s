; Architecture 1.0 §7.8
.out O0 pin=uio0 mode=pp idle=0 init=Z            ; D+
.out O1 pin=uio1 mode=pp idle=1 init=Z            ; D-
.tmr T1 per=31 rld=1                              ; 32 clk/bit at 48 MHz
.shf SA order=lsb n=16 lanes=2 ev=T1P stream=1 udf=hold
IDLE : TXNE ? GO   : IDLE | ALL=Z
GO   : -> DRV              | SA.LOAD, T1.GO
DRV : SAD ? REL : DRV      | LANES=SA             ; both lines from the same clock
REL : T1P ? IDLE : REL
