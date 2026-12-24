; Architecture 1.0 §7.11
.evu E0 pin=ui4 edge=fall                                 ; mark starts (receiver output low)
.evu E1 pin=ui4 edge=rise
.evu E2 pin=ui4 edge=both
.tmr T1 per=49                                            ; 1 us tick
.tmr T2 per=37499 psc=1 rst=E2 oneshot=1                  ; 12 ms without an edge = end of frame
.cnt inc=T1P                                              ; counts microseconds, saturates
.ext mask=E0,T2P                                          ; next mark OR timeout
IDLE : E0    ? M0  : IDLE
M0   : -> WR               | CNT.LDP, T1.GO
WR   : E1   ? SP   : WR
SP   : -> WF               | CAP, CNT.LDP                 ; mark width
WF   : EXT ? CK    : WF
CK   : ui4 ? END : MK                                     ; line high: it was the timeout
MK   : -> WR               | CAP, CNT.LDP                 ; space width
END : -> IDLE              | MARK
