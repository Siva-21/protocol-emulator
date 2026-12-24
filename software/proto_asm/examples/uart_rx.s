; UART RX, 8N1, 115200 baud
;
; Clock:   50 MHz, 434 clocks per bit (T1 per + 1)
; Pin:     ui3 = RX
; FIFO A:  not used
; FIFO B:  one word per frame, data in bits 7:0. If the stop bit is 0, a second, tagged
;          word follows; its bits 4:0 are the state number of FERR.
; The main core must read FIFO B in time: it holds two words.
; A start bit that is back at 1 after half a bit is ignored as a glitch.

; --- configuration ---
.evu E0 pin=ui3 edge=fall name=RX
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
