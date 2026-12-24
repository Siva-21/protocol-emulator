"""Functional coverage: named points with fixed bins, merged across tests and seeds.

    cov = Coverage("uart_tx")
    cov.point("format", ["8N1", "7E1", "7O1", "7N2"])
    cov.hit("format", "8N1")
    tb.coverage.append(cov)          # SubcoreTB.finish() writes it

Each run writes (and adds to) <OUT_DIR>/cov_<name>.json; scripts/run_seeds.py
merges every seed's files and prints the bins never hit.
"""

import json
from pathlib import Path


class Coverage:
    def __init__(self, name):
        self.name = name
        self.points = {}                         # point -> {bin: hits}

    def point(self, name, bins):
        self.points[name] = {str(b): 0 for b in bins}

    def hit(self, point, value):
        bins = self.points[point]
        key = str(value)
        if key not in bins:
            raise KeyError(f"coverage {self.name}.{point}: {value!r} is not a bin")
        bins[key] += 1

    def write(self, directory):
        path = Path(directory) / f"cov_{self.name}.json"
        merged = json.loads(path.read_text()) if path.exists() else {}
        merge(merged, self.points)
        path.write_text(json.dumps(merged, indent=1, sort_keys=True))


def merge(into, points):
    for p, bins in points.items():
        dst = into.setdefault(p, {})
        for b, n in bins.items():
            dst[b] = dst.get(b, 0) + n
    return into


def report(points, title=""):
    """Text summary: per point, bins hit / total and the holes."""
    lines = [title] if title else []
    for p, bins in sorted(points.items()):
        hit = [b for b, n in bins.items() if n]
        holes = [b for b, n in bins.items() if not n]
        lines.append(f"  {p:<22} {len(hit):>3}/{len(bins):<3}" + (f"  holes: {', '.join(holes)}" if holes else ""))
    return "\n".join(lines)
