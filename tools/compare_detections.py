#!/usr/bin/env python3
"""Compare two detection returns - legacy against Fellwatch, or any two.

    python tools/compare_detections.py OLD NEW [--out DIR]

OLD and NEW are what a service returned: a run's
`2-detection/returned.geojson`, an outbox `detections-*.geojson`, or a raw
`detections-raw-*.csv`. Same algorithm, same source, so the two should be
nearly identical. This says how nearly, and writes what differs for QGIS.

October 2026, for example:

    python tools/compare_detections.py ^
      data\\outbox\\2026-10_run-20261113-095502-b8a5eb\\2-detection\\returned.geojson ^
      data\\outbox\\detections-<stamp>.geojson

WHAT IT REPORTS
---------------
  counts, kinds, total area and date range of each
  matched     a detection in one that overlaps one in the other (a point
              matches within 30 m, or inside a polygon)
  area        how much of each side's detected ground the other also has
  dates       for matched pairs, how far apart their dates are

WHAT IT WRITES (in --out, default beside NEW)
---------------------------------------------
  compare-only-old.geojson    in OLD with nothing matching in NEW
  compare-only-new.geojson    in NEW with nothing matching in OLD
  compare-date-shifts.geojson matched NEW features whose date moved, with
                              both dates

Read-only on both inputs.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

POINT_TOLERANCE_M = 30.0


def _area_transform():
    """Lon/lat to an equal-area plane (BC Albers), or None without pyproj."""
    try:
        from pyproj import Transformer
        return Transformer.from_crs("EPSG:4326", "EPSG:3005",
                                    always_xy=True).transform
    except Exception:
        return None


def _load(path, log):
    from harp import detect
    from shapely.geometry import shape
    rows = detect.read_detections(path, log=log)
    out = []
    for r in rows:
        try:
            g = shape(r["geometry"])
        except Exception:
            continue
        if g.is_empty:
            continue
        try:
            area = float(r.get("area_ha") or 0)
        except (TypeError, ValueError):
            area = 0.0
        out.append({"geom": g, "date": r.get("date"), "area_ha": area,
                    "kind": (r.get("feature_type") or
                             g.geom_type.lower()).lower()})
    return out


def _project(items, tf):
    import numpy as np
    import shapely

    def coords(c):
        if len(c) == 1:
            # A point. Some pyproj versions take a one-element array down
            # their scalar path and warn; hand them plain floats instead.
            x, y = tf(float(c[0, 0]), float(c[0, 1]))
            return np.array([[x, y]])
        x, y = tf(c[:, 0], c[:, 1])
        return np.column_stack([x, y])

    for it in items:
        it["p"] = shapely.transform(it["geom"], coords) if tf else it["geom"]


def _match(a, b, tol):
    """For each in a, the indexes in b it matches."""
    from shapely.strtree import STRtree
    geoms = [x["p"] for x in b]
    tree = STRtree(geoms) if geoms else None
    hits = []
    for x in a:
        if tree is None:
            hits.append([])
            continue
        g = x["p"]
        probe = g.buffer(tol) if g.geom_type == "Point" else g
        found = []
        for j in tree.query(probe):
            j = int(j)
            other = geoms[j]
            if other.geom_type == "Point" and g.geom_type != "Point":
                ok = other.buffer(tol).intersects(g)
            else:
                ok = probe.intersects(other)
            if ok:
                found.append(j)
        hits.append(found)
    return hits


def _describe(name, items, log):
    kinds = Counter(x["kind"] for x in items)
    dates = sorted(x["date"] for x in items if x["date"])
    area = sum(x["area_ha"] for x in items)
    log("{:<4} {:>7,} detections   {}".format(
        name, len(items),
        ", ".join("{:,} {}".format(n, k) for k, n in kinds.most_common())))
    log("     {:>10,.0f} ha        dated {} to {}".format(
        area, dates[0] if dates else "-", dates[-1] if dates else "-"))
    undated = len(items) - len(dates)
    if undated:
        log("     {:,} undated".format(undated))
    return {"count": len(items), "kinds": dict(kinds), "area_ha": area}


def _write(path, items, extra=None):
    from shapely.geometry import mapping
    feats = []
    for i, x in enumerate(items):
        props = {"date": str(x["date"] or ""), "area_ha": x["area_ha"],
                 "feature_type": x["kind"]}
        if extra:
            props.update(extra[i])
        feats.append({"type": "Feature", "geometry": mapping(x["geom"]),
                      "properties": props})
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": feats}, fh)
    return path


def compare(old_path, new_path, out_dir="", log=print) -> dict:
    from shapely.ops import unary_union

    log("OLD  {}".format(old_path))
    old = _load(old_path, lambda *_a: None)
    log("NEW  {}".format(new_path))
    new = _load(new_path, lambda *_a: None)
    log("")
    s_old = _describe("OLD", old, log)
    s_new = _describe("NEW", new, log)

    tf = _area_transform()
    tol = POINT_TOLERANCE_M if tf else POINT_TOLERANCE_M / 111000.0
    if not tf:
        log("\n  (pyproj not found - matching in degrees, area overlap "
            "skipped)")
    _project(old, tf)
    _project(new, tf)

    o2n = _match(old, new, tol)
    n2o = _match(new, old, tol)
    only_old = [x for x, h in zip(old, o2n) if not h]
    only_new = [x for x, h in zip(new, n2o) if not h]

    def pct(n, d):
        return 100.0 * n / d if d else 0.0

    log("")
    log("MATCHED")
    log("  OLD found in NEW   {:>7,} of {:,}  ({:.1f}%)".format(
        len(old) - len(only_old), len(old), pct(len(old) - len(only_old),
                                                 len(old))))
    log("  NEW found in OLD   {:>7,} of {:,}  ({:.1f}%)".format(
        len(new) - len(only_new), len(new), pct(len(new) - len(only_new),
                                                 len(new))))

    result = {"old": s_old, "new": s_new,
              "only_old": len(only_old), "only_new": len(only_new)}

    if tf:
        po = [x["p"] for x in old if x["p"].geom_type != "Point"]
        pn = [x["p"] for x in new if x["p"].geom_type != "Point"]
        if po and pn:
            uo, un = unary_union(po), unary_union(pn)
            both = uo.intersection(un).area
            log("")
            log("POLYGON GROUND (equal-area)")
            log("  OLD {:>10,.0f} ha   NEW {:>10,.0f} ha   shared {:>10,.0f} "
                "ha".format(uo.area / 1e4, un.area / 1e4, both / 1e4))
            log("  shared is {:.1f}% of OLD, {:.1f}% of NEW".format(
                pct(both, uo.area), pct(both, un.area)))
            result["shared_pct_old"] = round(pct(both, uo.area), 2)
            result["shared_pct_new"] = round(pct(both, un.area), 2)

    shifts, shifted, shifted_extra = [], [], []
    for x, h in zip(new, n2o):
        if not (h and x["date"]):
            continue
        # The nearest-dated match: one block can touch several.
        diffs = [(abs((x["date"] - old[j]["date"]).days), j) for j in h
                 if old[j]["date"]]
        if not diffs:
            continue
        d, j = min(diffs)
        shifts.append(d)
        if d:
            shifted.append(x)
            shifted_extra.append({"old_date": str(old[j]["date"]),
                                  "days_apart": d})
    if shifts:
        same = sum(1 for d in shifts if d == 0)
        log("")
        log("DATES (matched NEW against nearest-dated OLD)")
        log("  identical          {:>7,} of {:,}  ({:.1f}%)".format(
            same, len(shifts), pct(same, len(shifts))))
        log("  within 7 days      {:>7,}".format(
            sum(1 for d in shifts if d <= 7)))
        log("  median gap         {:>7} day(s)   largest {} day(s)".format(
            statistics.median(shifts), max(shifts)))
        result["dates_identical_pct"] = round(pct(same, len(shifts)), 2)

    out_dir = out_dir or os.path.dirname(os.path.abspath(new_path))
    os.makedirs(out_dir, exist_ok=True)
    log("")
    for name, items, extra in (
            ("compare-only-old.geojson", only_old, None),
            ("compare-only-new.geojson", only_new, None),
            ("compare-date-shifts.geojson", shifted, shifted_extra)):
        p = _write(os.path.join(out_dir, name), items, extra)
        log("  {:>6,}  {}".format(len(items), p))
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("old", help="the first return (e.g. legacy)")
    ap.add_argument("new", help="the second return (e.g. Fellwatch)")
    ap.add_argument("--out", default="", help="where to write the "
                    "difference files (default: beside NEW)")
    a = ap.parse_args(argv)
    for p in (a.old, a.new):
        if not os.path.isfile(p):
            print("not found: " + p)
            return 1
    compare(a.old, a.new, a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
