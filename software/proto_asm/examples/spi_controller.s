; Architecture 1.0 §7.3
.out O0 pin=uo3 mode=pp idle=0 init=AUX aux=CLK1                       ; SCK = T1 wave
.out O1 pin=uo4 mode=pp idle=0 init=SA                                 ; MOSI
.out O2 pin=uo5 mode=pp idle=1                                         ; CS_n
.tmr T1 per=9 cmp=4 gate=1                                             ; clk/10; burst ends when CNT = 0
.tmr T2 per=4 oneshot=1                                                ; CS_n hold
.cnt pre=8 dec=T1P
.shf SA order=msb n=8 ev=T1P
.shf SB order=msb n=8 ev=T1C pin=ui4 stream=1
IDLE : TXNE ? LOAD : IDLE   | O2=1, SB.ARM
LOAD : -> XFER              | SA.LOAD, CNT.LDP
XFER : CNT0 ? NEXT : XFER   | O2=0, T1.GO
NEXT : TXNE ? LOAD : HOLD                                                ; back-to-back bytes keep CS_n low
HOLD : T2P ? IDLE : HOLD    | T2.GO
