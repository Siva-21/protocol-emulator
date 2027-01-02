"""Run every test bench and the area model; exit non-zero if any bench fails."""
import glob
import subprocess
import sys

benches = sorted(glob.glob("test_*.py"))
failed = []
for b in benches:
    r = subprocess.run([sys.executable, b], capture_output=True, text=True)
    status = "ok" if r.returncode == 0 else "FAIL"
    print(f"{status:4s} {b}")
    if r.returncode:
        failed.append(b)
        print(r.stdout[-2000:], r.stderr[-2000:])
print()
subprocess.run([sys.executable, "area_model.py"])
print(f"\n{len(benches) - len(failed)}/{len(benches)} benches passed")
sys.exit(1 if failed else 0)
