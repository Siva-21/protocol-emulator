"""Run the 13 pe.py benches with sc11.BenchSubCore in place of pe.SubCore."""
import sys, os, runpy, io, contextlib
MODEL, HERE = sys.argv[1], os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, MODEL); sys.path.insert(0, HERE)
os.chdir(MODEL)
import pe, sc11
pe.SubCore = sc11.BenchSubCore
ok = 0
benches = sorted(f for f in os.listdir(".") if f.startswith("test_") and f.endswith(".py"))
for b in benches:
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            runpy.run_path(b, run_name="__main__")
        res = "ok"
    except SystemExit as e:
        res = "ok" if not e.code else "FAIL"
    except Exception as e:
        res = f"FAIL {type(e).__name__}: {e}"
    ok += res == "ok"
    print(f"{res:6s} {b}")
print(f"{ok}/{len(benches)} benches pass on sc11")
