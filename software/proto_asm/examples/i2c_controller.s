; Architecture 1.0 §7.5
.out O0 pin=uio0 mode=od idle=1                    ; SCL: the only pin the program drives
.out O1 pin=uio1 mode=od idle=1 init=SA            ; SDA: always the shifter's current bit
.evu E0 pin=uio0 edge=rise                         ; real SCL rise
.evu E1 pin=uio0 edge=fall                         ; real SCL fall
.tmr T1 per=249                                    ; tLOW, tSU;STA, tHD;STA (5 us)
.tmr T2 per=243 rst=E0                             ; tHIGH, tSU;STO, from the real rise
.cnt pre=9
.shf SA order=msb n=12 ev=E1 udf=1
.shf SB order=msb n=9 ev=E0 pin=uio1
IDLE : TXNE ? CHK : IDLE
CHK : TXTAG ? LDS : LDN | SB.ARM                    ; tagged word = START first
LDS : -> STB               | SA.LOAD, CNT.LDP       ; SA shows 1: SDA released
LDN : -> LOW               | SA.LOAD, CNT.LDP       ; SA shows b7 while SCL is low
STB : uio0 ? STC : STB | O0=1                       ; release SCL, wait until high
STC : T1P    ? STD : STC | T1.GO                    ; tSU;STA
STD : T1P    ? STE : STD | SA.STEP, T1.GO           ; SDA falls with SCL high = START
STE : -> LOW               | O0=0, SB.ARM
LOW : T1P    ? HIGH : LOW | T1.GO                   ; tLOW
HIGH : T2P   ? FALL : HIGH | O0=1, T2.STOP, CNT.DEC ; tHIGH from the real rise
FALL : CNT0 ? ENDB : LOW | O0=0
ENDB : T1P   ? EB3 : ENDB | SB.PUSH, T1.GO          ; SA now shows STOP_n
EB3 : SBIT ? IDLE : STP
STP : T2P    ? STR : STP | O0=1, T2.STOP            ; tSU;STO
STR : -> IDLE              | SA.STEP                ; SDA rises with SCL high = STOP
