.cnt dec=SB.CAPT
.ext mask=E0,T3P,MB
.pat P1 O0=2
.pat P6 O0=1
.sbit SC
.pre P0 ev=E0 vec=3X
.tmr T1 per=^
.tap pins=ui3:8
A : -> A
