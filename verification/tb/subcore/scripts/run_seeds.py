#!/usr/bin/env python3
"""Run the sub-core tests over many seeds, in parallel, and summarize.

    python3 scripts/run_seeds.py                          every test, 10 random seeds
    python3 scripts/run_seeds.py --seeds 50 --test test_uart_rx
    python3 scripts/run_seeds.py --seed 1234 5678         given seeds
    python3 scripts/run_seeds.py --program software/.../uart_tx2.s --test test_uart_tx

Run it from tb/subcore inside pe-verif. Per seed: runs/seed_<n>/{sim.log,
results.xml, cov_*.json}. Prints pass/fail per test, the command that reproduces
each failure, and the merged functional coverage with its holes. Exit code 1 if
anything failed.
"""

import argparse
import json
import os
import random
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from env.coverage import merge, report  # noqa: E402


def run_seed(seed, args, out):
    d = out / f"seed_{seed}"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("cov_*.json"):
        f.unlink()
    cmd = ["make", f"SEED={seed}", f"COCOTB_RESULTS_FILE={d / 'results.xml'}", f"COV_DIR={d}"]
    if args.test:
        cmd.append(f"TEST={args.test}")
    if args.program:
        cmd.append(f"PROGRAM={args.program}")
    with open(d / "sim.log", "w") as log:
        subprocess.run(cmd, cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
    results = []
    xml = d / "results.xml"
    if xml.exists():
        for tc in ET.parse(xml).iter("testcase"):
            failed = tc.find("failure") is not None or tc.find("error") is not None
            results.append((tc.get("name"), not failed))
    else:
        results.append(("<simulation did not finish>", False))
    return seed, results


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=10, help="number of random seeds (default 10)")
    ap.add_argument("--seed", type=int, nargs="+", help="run these seeds instead")
    ap.add_argument("--test", help="test name filter (regex), as TEST= in make")
    ap.add_argument("--program", help="one program instead of the test's list, as PROGRAM= in make")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    ap.add_argument("--out", default="runs", help="output folder (default runs/, git-ignored)")
    args = ap.parse_args()

    seeds = args.seed or random.sample(range(1, 2**31), args.seeds)
    out = (HERE / args.out).resolve()

    print("building ...", flush=True)
    if subprocess.run(["make", "sim_build/Vtop", "prepare"], cwd=HERE, stdout=subprocess.DEVNULL).returncode:
        sys.exit("build failed: run `make` to see why")

    print(f"{len(seeds)} seeds, {args.jobs} in parallel, output in {out}", flush=True)
    per_test = defaultdict(lambda: [0, []])                     # name -> [passes, failing seeds]
    with ThreadPoolExecutor(args.jobs) as pool:
        for seed, results in pool.map(lambda s: run_seed(s, args, out), seeds):
            bad = [n for n, ok in results if not ok]
            print(f"  seed {seed:>10}: {len(results) - len(bad)}/{len(results)} passed"
                  + (f"  FAIL: {', '.join(bad)}" if bad else ""), flush=True)
            for name, ok in results:
                if ok:
                    per_test[name][0] += 1
                else:
                    per_test[name][1].append(seed)

    print("\nper test (passed / runs):")
    for name in sorted(per_test):
        passed, failed = per_test[name]
        print(f"  {'PASS' if not failed else 'FAIL'}  {passed}/{passed + len(failed)}  {name}")
    failures = [(n, s) for n, (_, f) in per_test.items() for s in f]
    if failures:
        print("\nreproduce a failure (log: runs/seed_<n>/sim.log):")
        for name, seed in failures[:20]:
            extra = f" PROGRAM={args.program}" if args.program else ""
            print(f"  make SEED={seed} TEST='{name.split('.')[-1]}'{extra}")

    cov = defaultdict(dict)
    for f in out.glob("seed_*/cov_*.json"):
        if int(f.parent.name.split("_")[1]) in seeds:
            merge(cov[f.stem[4:]], json.loads(f.read_text()))
    for name, points in sorted(cov.items()):
        print("\n" + report(points, f"coverage {name}:"))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
