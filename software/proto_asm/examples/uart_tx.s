; --- configuration: how the hardware blocks behave ---
.out O0 pin=uo2 mode=pp idle=1 init=SA
.tmr T1 per=433 rld=1
.shf SA order=lsb n=10 ev=T1P stream=1 udf=1

; --- the program: only 2 states ---
GO  : -> RUN | T1.GO, SA.LOAD
RUN : -> RUN
