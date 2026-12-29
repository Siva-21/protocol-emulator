"""Split a LibreLane Magic DRC report into markers inside and outside a box.

usage: python3 magic_drc_split.py drc.magic.rpt X0 Y0 X1 Y1
A marker counts as inside when it lies entirely within the box (um).
Prints totals and, for markers outside, the rules and first coordinates.
Exit code 1 if any marker is outside.
"""
import sys
from collections import Counter

rpt, *box = sys.argv[1:]
x0, y0, x1, y1 = map(float, box)
rule, inside, outside = None, Counter(), Counter()
first_out = []
lines = open(rpt).read().splitlines()
for i, line in enumerate(lines):
    s = line.strip()
    if s.startswith("---") or not s or s.startswith("[INFO]"):
        continue
    if s.endswith("um") and s.count("um") == 4:
        a, b, c, d = (float(t[:-2]) for t in s.split())
        if a >= x0 and b >= y0 and c <= x1 and d <= y1:
            inside[rule] += 1
        else:
            outside[rule] += 1
            if len(first_out) < 20:
                first_out.append((rule, s))
    elif i > 0 and lines[i + 1].strip().startswith("---") if i + 1 < len(lines) else False:
        rule = s
print(f"inside  ({x0},{y0})-({x1},{y1}): {sum(inside.values())}")
print(f"outside: {sum(outside.values())}")
print("inside, by rule:")
for r, n in inside.most_common(25):
    print(f"  {n:6d}  {r}")
for r, n in outside.most_common():
    print(f"  {n:6d}  {r}")
for r, s in first_out:
    print(f"  e.g. {s}   [{r}]")
sys.exit(1 if outside else 0)
