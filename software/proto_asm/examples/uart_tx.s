; UART TX, 8N1, 115200 baud
;
; Clock:   50 MHz, 434 clocks per bit (T1 per + 1)
; Pin:     uo2 = TX, idles at 1
; FIFO A:  one word per frame, sent from bit 0 up. The main core builds the frame:
;            bit 0     start bit, 0
;            bits 8:1  data
;            bit 9     stop bit, 1
;          For a data byte d the word is 0x200 | d << 1.
; FIFO B:  not used
; Frames follow each other without a gap while FIFO A has words.

; --- configuration: how the hardware blocks behave ---
.out O0 pin=uo2 mode=pp idle=1 init=SA name=TX
.tmr T1 per=433 rld=1
.shf SA order=lsb n=10 ev=T1P stream=1 udf=1

; --- the program: only 2 states ---
GO  : -> RUN | T1.GO, SA.LOAD
RUN : -> RUN
