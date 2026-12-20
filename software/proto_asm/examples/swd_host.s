; Architecture 1.0 §7.9
.out O0 pin=uio2 mode=pp idle=0 init=AUX aux=CLK1                 ; SWCLK
.out O1 pin=uio3 mode=pp idle=0 init=SA lane=0 oe=lane             ; SWDIO: value lane 0, drive lane 1
.tmr T1 per=9 cmp=4 gate=1
.cnt dec=T1P
.shf SA order=lsb n=16 lanes=2 ev=T1P stream=1 udf=hold
.shf SB order=lsb n=12 ev=T1C pin=uio3 stream=1
.disp src=FBNEW base=9 width=2                                    ; {ACK1, ACK0}
IDLE : TXNE ? CW    : IDLE
CW   : TXTAG ? RAW : PKT    | SB.ARM
RAW : -> RGO               | CNT.LDF
RGO : -> RUN               | SA.LOAD, T1.GO
AFLT : -> ERR                                                      ; 00 FAULT
AOK : -> RUN                                                       ; 01 OK: data phase streams on
AWT : -> ERR                                                       ; 10 WAIT
ANON : -> ERR                                                      ; 11 no target
RUN : CNT0 ? FIN : RUN
FIN : -> IDLE              | SB.PUSH
PKT : -> PGO               | CNT.LDF
PGO : -> HDR               | SA.LOAD, T1.GO
HDR : SBD    ? ACK : HDR
ACK : -> AFLT              | DISP                                 ; 4-way on the ACK bits
ERR : -> STOP              | T1.STOP, MARK
STOP : -> IDLE             | HALT                                 ; main core: soft reset, retry
