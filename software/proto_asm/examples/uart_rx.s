; --- configuration ---
.evu E0 pin=ui3 edge=fall
.tmr T2 per=216 rst=E0 oneshot=1
.tmr T1 per=433 rld=4
.shf SB order=lsb n=8 ev=T1P pin=ui3

; --- program: 8 states ---
IDLE : E0   ? CHK  : IDLE
CHK  : T2P  ? VAL  : CHK
VAL  : ui3  ? IDLE : DATA
DATA : SBD  ? STOP : DATA  | T1.GO, SB.ARM
STOP : T1P  ? SCHK : STOP
SCHK : ui3  ? OK   : FERR  | T1.STOP
OK   : -> IDLE             | SB.PUSH
FERR : -> IDLE             | SB.PUSH, MARK
