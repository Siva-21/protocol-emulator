; UART TX without its pin, so that several sub-cores can use it
.tmr T1 per=433 rld=1
.shf SA n=10 ev=T1P udf=1
.include "wait.s"
RUN  : SAD ? WAIT : RUN
