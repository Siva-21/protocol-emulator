from pe import Program, Chip, PIN_NAMES
import test_uart as tu
# parity = 1 case
tx = tu.run_tx(tu.UART_TX.replace("n=10","n=11"), [tu.frame_8e1(0x07)], 11, 434*14)
dec,_ = tu.decode_uart(tx, 434, 9); print("8E1 0x07 -> data", hex(dec[0][0]&0xFF), "parity", dec[0][0]>>8)
assert dec[0][0] == 0x07 | (1<<8)
# RX sample position relative to the ideal bit centre (pad time)
chip = Chip(Program(tu.UART_RX)); wave = tu.uart_wave([(0x5A,1)], 434, idle=2000)
start = 2000; caps=[]
prev_bc = 0
for t,l in enumerate(wave):
    p=[1]*16; p[PIN_NAMES.index("ui3")]=l
    bc_before = chip.sc.sb["bc"]
    chip.step(p)
    if chip.sc.sb["bc"] != bc_before and chip.sc.sb["bc"]>0: caps.append(t)   # capture committed at end of cycle t
# value sampled = IN_R, which lags the pad by 3 clocks (sync1, sync2, IN_R)
pad_times = [c - 3 for c in caps]
ideal = [start + (i+1.5)*434 for i in range(8)]
print("sample offset from ideal bit centre (clocks):", [round(p-i,1) for p,i in zip(pad_times, ideal)])
