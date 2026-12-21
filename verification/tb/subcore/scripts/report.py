#!/usr/bin/env python3
"""Summary report of a run: written after every `make` and every scripts/run_seeds.py.

    verification/reports/tb_subcore/<date>_<time>_<commit>.md    one file per run
    verification/reports/tb_subcore/latest.md                    copy of the last one

The folder is git-ignored (as every verification report). A report has: what ran
(command, git commit, proto-asm version, seeds), pass/fail per test, the command
that repeats each failure, and the coverage with its holes.

`make` calls it as a script on results.xml and OUT_DIR; run_seeds.py imports it.
`update_readme()` puts the one-line result of a regression into README.md (Results).
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parents[2]
REPORTS = REPO / "verification/reports/tb_subcore"
sys.path.insert(0, str(HERE))
from env.coverage import merge  # noqa: E402


def results(xml):
    """[(test name, passed, failure message)] from a cocotb results.xml, and its seed."""
    if not Path(xml).exists():
        return [("<simulation did not finish>", False, "no results.xml")], None
    root = ET.parse(xml).getroot()
    out = []
    for tc in root.iter("testcase"):
        bad = tc.find("failure") if tc.find("failure") is not None else tc.find("error")
        msg = (bad.get("message") or bad.text or "").strip().splitlines() if bad is not None else []
        out.append((tc.get("name"), bad is None, msg[0][:200] if msg else ""))
    seed = next((p.get("value") for p in root.iter("property") if p.get("name") == "random_seed"), None)
    return out, seed


def coverage(dirs):
    """Coverage of every cov_*.json in `dirs`, merged: {name: {point: {bin: hits}}}."""
    cov = defaultdict(dict)
    for d in dirs:
        for f in sorted(Path(d).glob("cov_*.json")):
            merge(cov[f.stem[4:]], json.loads(f.read_text()))
    return cov


def _run(cmd):
    try:
        return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def build_info():
    commit = _run(["git", "rev-parse", "--short", "HEAD"]) or "unknown"
    if _run(["git", "status", "--porcelain", "--", "verification/tb/subcore", "software", "src"]):
        commit += "-dirty"                       # uncommitted changes in TB, programs or RTL
    asm = os.environ.get("PROTO_ASM", str(REPO / "software/proto_asm/build/proto-asm"))
    version = (_run([asm, "--version"]).split() or ["", "unknown"])[1]
    return dict(branch=_run(["git", "rev-parse", "--abbrev-ref", "HEAD"]) or "unknown",
                commit=commit, proto_asm=version)


def write(runs, cov, command, started, extra_filter=""):
    """runs: {seed: [(test, passed, message)]}. Writes the report, returns (path, summary)."""
    info = build_info()
    per_test = defaultdict(lambda: [0, []])          # test -> [passes, [(seed, message)]]
    for seed, rs in runs.items():
        for name, ok, msg in rs:
            if ok:
                per_test[name][0] += 1
            else:
                per_test[name][1].append((seed, msg))
    total = sum(len(rs) for rs in runs.values())
    failed = sum(len(f) for _, f in per_test.values())
    bins = sum(len(b) for pts in cov.values() for b in pts.values())
    hit = sum(1 for pts in cov.values() for b in pts.values() for n in b.values() if n)
    now = time.localtime()
    summary = dict(date=time.strftime("%Y-%m-%d", now), **info, seeds=len(runs), tests=len(per_test),
                   runs=total, failed=failed, bins=bins, hit=hit,
                   failing=sorted(n for n, (_, f) in per_test.items() if f))

    L = [f"# tb/subcore run {time.strftime('%Y-%m-%d %H:%M', now)}", "",
         "| | |", "|---|---|",
         f"| Result | **{'PASS' if not failed else 'FAIL'}**: {total - failed}/{total} test runs passed "
         f"({len(per_test)} tests x {len(runs)} seed{'s' if len(runs) != 1 else ''}) |",
         f"| Command | `{command}` |",
         f"| Branch, commit | `{info['branch']}`, `{info['commit']}` |",
         f"| proto-asm | {info['proto_asm']} |",
         f"| Seeds | {', '.join(str(s) for s in runs)} |",
         f"| Duration | {time.time() - started:.0f} s |",
         f"| Coverage | {hit}/{bins} bins hit |", "",
         "## Tests", "", "| Result | Passed | Test |", "|---|---|---|"]
    for name in sorted(per_test):
        p, f = per_test[name]
        L.append(f"| {'PASS' if not f else '**FAIL**'} | {p}/{p + len(f)} | `{name}` |")
    if failed:
        L += ["", "## Failures", "", "Repeat one with the command (from `verification/tb/subcore`):", ""]
        for name in sorted(n for n, (_, f) in per_test.items() if f):
            for seed, msg in per_test[name][1]:
                L.append(f"- `make SEED={seed} TEST='{name.split('.')[-1]}'{extra_filter}`: {msg}")
    L += ["", "## Coverage", ""]
    if not cov:
        L.append("No coverage in this run.")
    for group, points in sorted(cov.items()):
        L += [f"**{group}**", "", "| Point | Hit | Holes |", "|---|---|---|"]
        for p, b in sorted(points.items()):
            holes = [k for k, n in b.items() if not n]
            L.append(f"| {p} | {len(b) - len(holes)}/{len(b)} | {', '.join(holes)} |")
        L.append("")

    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"{time.strftime('%Y-%m-%d_%H%M%S', now)}_{info['commit']}.md"
    text = "\n".join(L) + "\n"
    path.write_text(text)
    (REPORTS / "latest.md").write_text(text)
    return path, summary


def update_readme(s):
    """Replace the Results line of README.md with this regression."""
    readme = HERE / "README.md"
    text = readme.read_text()
    result = "all pass" if not s["failed"] else f"**{s['failed']} failed**: {', '.join(s['failing'])}"
    row = (f"| {s['date']} | `{s['commit']}` | {s['proto_asm']} | {s['seeds']} | "
           f"{s['tests']} x {s['seeds']} = {s['runs']} | {result} | {s['hit']}/{s['bins']} bins |")
    new, n = re.subn(r"(<!-- results -->\n(?:.*\n){2}).*\n", lambda m: m.group(1) + row + "\n", text)
    if n != 1:
        raise SystemExit("README.md has no Results table after '<!-- results -->'")
    readme.write_text(new)


def main():
    ap = argparse.ArgumentParser(description="Report of one `make` run (results.xml + coverage).")
    ap.add_argument("--results", default="results.xml")
    ap.add_argument("--out-dir", default=os.environ.get("OUT_DIR", "sim_build/out"))
    ap.add_argument("--command", default="make")
    ap.add_argument("--started", type=float, default=time.time())
    args = ap.parse_args()
    rs, seed = results(args.results)
    extra = f" PROGRAM={os.environ['PROGRAM']}" if os.environ.get("PROGRAM") else ""
    path, s = write({seed or "?": rs}, coverage([args.out_dir]), args.command, args.started, extra)
    print(f"report: {path.relative_to(REPO)} ({s['runs'] - s['failed']}/{s['runs']} passed)")


if __name__ == "__main__":
    main()
