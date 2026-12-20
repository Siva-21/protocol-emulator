; Architecture 1.0 §7.10
.out O0 pin=uo2 mode=pp idle=1                          ; WR_n
.out O1 pin=uo3 mode=pp idle=1                          ; D/C_n
.out O2 pin=uo4 mode=pp idle=1                          ; CS_n
.out O5 mode=pp idle=0                                  ; no pad: its drive enable is the bus direction
.tap pins=uio0:8                                        ; uio0..7 <- SA lanes 0..7
.tmr T1 per=4                                           ; 100 ns WR_n phases
.shf SA order=lsb n=8 lanes=8 ev=T1P udf=hold
.pat P1 O1=0 O2=0                                       ; command: D/C_n and CS_n low, same clock
.pat P2 O1=1 O2=0                                       ; data
.pat P3 O1=1 O2=1                                       ; deselect
IDLE : TXNE ? CHK : IDLE
CHK : TXTAG ? CMD : DAT                                 ; tagged word = command byte
CMD : -> WRL               | PAT1, SA.LOAD
DAT : -> WRL               | PAT2, SA.LOAD
WRL : T1P    ? WRH : WRL | O0=0, T1.GO
WRH : T1P    ? NXT : WRH | O0=1, T1.GO                  ; WR_n rise latches the byte
NXT : TXNE ? CHK : END
END : -> IDLE              | PAT3
