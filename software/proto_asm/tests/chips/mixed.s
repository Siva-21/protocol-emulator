; Order in the file does not matter; code can stand next to includes.
.core sc3
.out O0 pin=uo6 idle=1 init=SA
.include "parts/uart_tx_body.s"

  .core sc1                     ; a comment
.out O1 pin=uo7 idle=1 init=SA name=TX
.include "parts/uart_tx_body.s" ; the same program again
LAST : -> LAST

.core sc0
.include "../../examples/spi_controller.s"
