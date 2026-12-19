; Architecture 1.0 §7.7
.out O0 pin=uo2 mode=pp idle=1 init=SA            ; TMS = lane 0
.out O1 pin=uo3 mode=pp idle=0 init=SA            ; TDI = lane 1
.out O2 pin=uo4 mode=pp idle=0 init=AUX aux=CLK1 ; TCK
.tmr T1 per=9 cmp=4 gate=1
.cnt dec=T1P
.shf SA order=lsb n=16 lanes=2 ev=T1P stream=1 udf=hold
.shf SB order=lsb n=8 ev=T1C pin=ui5 stream=1     ; TDO at TCK rise
IDLE : TXNE ? CNTW : IDLE
CNTW : -> GO               | CNT.LDF, SB.ARM
GO   : -> RUN              | SA.LOAD, T1.GO
RUN : CNT0 ? FIN : RUN
FIN : -> IDLE              | SB.PUSH              ; partial TDO word
