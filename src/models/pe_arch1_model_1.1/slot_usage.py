# Count, per state in the v0.3 deck programs, how many pin actions and other actions fire together.
import re, collections, sys
txt = open(sys.argv[1]).read()
progs = {"UART TX":(990,1003),"UART RX":(1004,1016),"SPI master":(1027,1041),"SPI slave":(1042,1052),
         "I2C master":(1061,1085),"I2C slave":(1103,1127),"WS2812":(1139,1155),"1-Wire":(1171,1195)}
lines = txt.splitlines()
hist = collections.Counter(); per = []
for name,(a,b) in progs.items():
    for ln in lines[a-1:b]:
        m = re.match(r'^\s*([A-Z0-9_]+)\s*:\s*(.*?)\|(.*)$', ln)
        if not m or ln.strip().startswith('.'): continue
        acts = [x.strip() for x in m.group(3).split(';')[0].split(',') if x.strip()]
        acts = [a for a in acts if not a.startswith('[')]
        pins = [a for a in acts if re.match(r'^O\d', a)]
        ops  = [a for a in acts if a not in pins]
        hist[(len(pins),len(ops))] += 1
        per.append((name, m.group(1), len(pins), len(ops), acts))
tot = sum(hist.values())
print("states analysed:", tot)
for k in sorted(hist): print(f"  pins={k[0]} ops={k[1]}: {hist[k]}")
print("states needing >1 pin or >2 ops:")
for p in per:
    if p[2]>1 or p[3]>2: print("  ", p)
