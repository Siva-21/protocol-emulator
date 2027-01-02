; T1 free running: started once, one tick per clock, 10 clocks per period.
; Used by test_timer.py, which reads the count over the debug window.
.tmr T1 per=9 frac=0

GO   : -> IDLE | T1.GO
IDLE : -> IDLE
