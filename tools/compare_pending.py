"""Compare a month's pending run with the one on the shelf, before promoting.

    python tools/compare_pending.py 2026-10

Counts by tier, and which areas are new or gone (by ProductionPlace and tier).
Reads only; changes nothing.
"""
import glob
import json
import os
import sys
from collections import Counter

LIB = "./harp-library"


def load(folder):
    files = sorted(glob.glob(os.path.join(folder, "harvest-*.geojson")))
    if not files:
        sys.exit("no harvest file in {}".format(folder))
    with open(files[-1], encoding="utf-8") as fh:
        feats = json.load(fh)["features"]
    return files[-1], feats


def key(f):
    p = f.get("properties") or {}
    return (p.get("harp_tier") or "?", p.get("ProductionPlace") or "")


month = sys.argv[1] if len(sys.argv) > 1 else "2026-10"
shelf_path, shelf = load(os.path.join(LIB, month))
pend_path, pend = load(os.path.join(LIB, "pending", month))
print("shelved:", shelf_path)
print("pending:", pend_path)

tiers = sorted({key(f)[0] for f in shelf + pend})
a = Counter(key(f)[0] for f in shelf)
b = Counter(key(f)[0] for f in pend)
print("\n{:<6}{:>9}{:>9}{:>8}".format("tier", "shelved", "pending", "change"))
for t in tiers:
    print("{:<6}{:>9,}{:>9,}{:>+8,}".format(t, a[t], b[t], b[t] - a[t]))
print("{:<6}{:>9,}{:>9,}{:>+8,}".format("all", len(shelf), len(pend),
                                         len(pend) - len(shelf)))

ks, kp = {key(f) for f in shelf}, {key(f) for f in pend}
new, gone = sorted(kp - ks), sorted(ks - kp)
print("\nnew in pending: {}   gone from shelved: {}".format(len(new), len(gone)))
for label, rows in (("new", new), ("gone", gone)):
    by = Counter(t for t, _ in rows)
    if by:
        print("  {}: {}".format(label, ", ".join(
            "{} {}".format(t, n) for t, n in sorted(by.items()))))
for t, place in [r for r in new if r[0] in ("P1b", "P1c")][:20]:
    print("    new {}  {}".format(t, place))
