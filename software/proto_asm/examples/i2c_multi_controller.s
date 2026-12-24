; Architecture 1.0 §7.6: needs 24 states, so it borrows 8 rows from sc1 (or sc3)
.split 24                                          ; borrow states 16-23 from sub-core 1
.out O0 pin=uio0 mode=od idle=1                    ; SCL
.out O1 pin=uio1 mode=od idle=1 init=SA            ; SDA: always the shifter's current bit
.evu E0 pin=uio0 edge=rise                         ; real SCL rise
.evu E1 pin=uio0 edge=fall                         ; real SCL fall
.evu E2 pin=uio1 edge=rise qual=uio0:1             ; a STOP on the bus (SDA rises while SCL is high)
.tmr T1 per=249                                    ; tLOW, tSU;STA, tHD;STA
.tmr T2 per=243 rst=E0                             ; tHIGH, tSU;STO, from the real rise
.cnt pre=9
.shf SA order=msb n=12 ev=E1 udf=1
.shf SB order=msb n=9 ev=E0 pin=uio1
.disp src=FAHEAD base=12 width=2                   ; word type in bits 13:12
IDLE : TXNE ? CHK  : IDLE
CHK  : -> LDW              | DISP, SB.ARM           ; 4-way on the word type
STB  : uio0 ? STC  : STB   | O0=1                   ; release SCL, wait until high
STC  : T1P  ? STD  : STC   | T1.GO                  ; tSU;STA
LDW  : -> WLOW             | SA.LOAD, CNT.LDP       ; type 0: write byte (arbitrated)
LDS  : -> STB              | SA.LOAD, CNT.LDP       ; type 1: START + write byte
LDR  : -> RLOW             | SA.LOAD, CNT.LDP       ; type 2: read byte
LOST : -> BUSY             | ALL=IDLE, MARK         ; type 3, or arbitration lost: let go of both lines
STD  : T1P  ? STE  : STD   | SA.STEP, T1.GO         ; START
STE  : -> WLOW             | O0=0, SB.ARM
WLOW : T1P  ? WHI  : WLOW  | T1.GO                  ; transmit bit: tLOW
WHI  : T2P  ? AR1  : WHI   | O0=1, T2.STOP, CNT.DEC ; tHIGH from the real (synchronised) rise
AR1  : CNT0 ? WFAL : AR2                            ; ACK slot: not arbitrated
AR2  : SBIT ? AR3  : WFAL                           ; we drive 0: nothing to check
AR3  : uio1 ? WFAL : LOST                           ; we released SDA and it is low: arbitration lost
WFAL : CNT0 ? ENDB : WLOW  | O0=0
RLOW : T1P  ? RHI  : RLOW  | T1.GO                  ; receive bit
RHI  : T2P  ? RFAL : RHI   | O0=1, T2.STOP, CNT.DEC
RFAL : CNT0 ? ENDB : RLOW  | O0=0
ENDB : T1P  ? EB3  : ENDB  | SB.PUSH, T1.GO         ; byte + ACK to FIFO B; SA shows STOP_n
EB3  : SBIT ? IDLE : STP
STP  : T2P  ? STR  : STP   | O0=1, T2.STOP          ; tSU;STO
STR  : -> IDLE             | SA.STEP                ; STOP
BUSY : E2   ? IDLE : BUSY  | SA.STOP                ; wait for the winner's STOP before touching the bus
