; Architecture 1.0 §7.12
.evu E0 pin=ui4 edge=rise qual=ui5:0                      ; A rises, B low: forward
.evu E1 pin=ui4 edge=rise qual=ui5:1                      ; A rises, B high: backward
.cnt inc=E0 dec=E1 wrap=1
.ext mask=MB mb=0                                         ; snapshot request from the main core
RUN : EXT ? SNAP : RUN
SNAP : -> HOLD             | CAP
HOLD : EXT ? HOLD : RUN
