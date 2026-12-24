; A whole chip: the 24-state I2C controller on sc0, and UART TX on sc1 in the 8 states that are left
.core sc0
.include "i2c_multi_controller.s"

.core sc1
.base 8
.include "uart_tx.s"
