"""Estimate what the services could not answer, from the nearest that could.

    from harp import gaps
    features, report = gaps.apply(features, cfg, log=log)

Some features come back from the detection service and the species rasters
with nothing. Across two real lot files that was about 7% for dates and under
1% for species. This estimates those from their neighbours so a month can go
out complete.

**On by default, and part of the pipeline rather than an option.** A
deliverable with blank fields is not a deliverable, and the services leave a
few percent unanswered on every month. This closes that.

What it is not is a way to paper over a bad month. Above a threshold - 15% of
features by default - the run says so loudly and marks the stage as needing
attention. A month where one feature in six had to be estimated is not a month
with a few gaps; it is a month where something upstream went wrong, and the
number is there so nobody has to notice it themselves.

HOW
---
For each feature with a gap, the nearest features that do have a value are
found and their values combined:

    dates      the median observation of the nearest neighbours, bracketed
               the same thirty days either side as a real one
    species    their composition, weighted by proximity, most common first

**Nearest by distance, not by supplier.** Two blocks a kilometre apart came
off the same forest whoever bought them; two blocks of one supplier two
hundred kilometres apart did not.

A neighbour beyond the radius is not a neighbour. Where nothing is close
enough the month's own median is used, and the basis says which of the two
happened.

WHY THE BASIS MATTERS MORE HERE THAN ANYWHERE
----------------------------------------------
Every other feature carries a basis naming where its value came from - a
register, a raster, a producer's own file. An estimate that looked like an
observation would be the only one that did not, and this is a regulatory
deliverable.

So every filled feature says so twice: on `harp_estimated`, and in the same
basis field the real ones use:

    estimated from the 5 nearest dated area(s), median 2026-03-15, all
    within 5.3 km. Not observed on this area.

`harp_estimated` is carried into the delivered view, so a month that contains
estimates can be told from one that does not after the `harp_` fields are
stripped.
"""

from __future__ import annotations

import json
import math
import statistics
from datetime import date, timedelta

# How many neighbours to draw on. Enough to smooth out one odd block, few
# enough that the estimate is still local.
NEIGHBOURS = 5

# Beyond this a feature is not a neighbour. Two blocks twenty kilometres apart
# may still be one operation; beyond that they are not.
MAX_KM = 20.0

# The bracket comes from the dates stage rather than being repeated here.
#
# The whole point of filling a gap is that an estimated date reads exactly
# like an observed one. Two copies of the number, and two copies of the
# function applying it, is a way for that to quietly stop being true - one
# gets changed and the other does not, and nothing says so.
from .dates import BRACKET_DAYS, bracket          # noqa: E402

# Below this share a species is noise rather than composition. Taken from the
# species stage for the same reason as the bracket: a mix estimated from
# neighbours has to read like one read from the raster, and two copies of the
# threshold is a way for that to stop being true.
from .species import MIN_SHARE                    # noqa: E402


def settings(cfg) -> dict:
    g = ((getattr(cfg, "sources", None) or {}).get("gaps") or {})
    return {
        # On. The alternative is a deliverable with blank fields, and the
        # services leave a few percent unanswered every month.
        "enabled": g.get("enabled", True),
        "neighbours": int(g.get("neighbours", NEIGHBOURS)),
        "max_km": float(g.get("max_km", MAX_KM)),
        "dates": g.get("dates", True),
        "species": g.get("species", True),
        # Above this share of features, estimating is no longer filling gaps -
        # it is covering for something that went wrong earlier.
        "warn_above": float(g.get("warn_above", 0.15)),
        # A registered block with no end date is dated from when its mark
        # arrived. See from_arrival.
        "from_arrival": g.get("from_arrival", True),
        # The end of a harvest whose start is known, as a percentile of how
        # long the register's own dated harvests ran. The median: the spread
        # is wide - 0 to 1,022 days across the library - and the mean is
        # dragged up by a handful of multi-year permits.
        "open_pct": float(g.get("open_pct", 0.50)),
        # The start of a harvest where neither date is known. A higher
        # percentile, because those blocks are the ones detection missed,
        # which means they were cut long enough ago to be untypical. A wider
        # window is likelier to contain the truth, and a wide window that
        # still postdates the EUDR cutoff costs nothing.
        "unknown_pct": float(g.get("unknown_pct", 0.90)),
        # Below this many dated blocks a month uses the whole library's
        # figure instead of its own.
        "own_month_floor": int(g.get("own_month_floor", 30)),
    }


# ─────────────────────────────── geometry ──────────────────────────────────

def centroid(feature: dict):
    """Roughly where a feature is, in degrees."""
    coords = (feature.get("geometry") or {}).get("coordinates")
    if not coords:
        return None
    xs, ys = [], []

    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for part in c:
                walk(part)

    try:
        walk(coords)
    except Exception:
        return None
    return (sum(xs) / len(xs), sum(ys) / len(ys)) if xs else None


def km_between(a, b) -> float:
    """Great-circle distance, near enough for choosing neighbours."""
    lon1, lat1 = a
    lon2, lat2 = b
    p = math.pi / 180.0
    x = (0.5 - math.cos((lat2 - lat1) * p) / 2
         + math.cos(lat1 * p) * math.cos(lat2 * p)
         * (1 - math.cos((lon2 - lon1) * p)) / 2)
    return 12742 * math.asin(math.sqrt(max(0.0, x)))


def neighbours(point, donors: list, k: int, max_km: float) -> list:
    """The k nearest donors, and how far away each is."""
    out = []
    for idx, centre, payload in donors:
        d = km_between(point, centre)
        if d <= max_km:
            out.append((d, idx, payload))
    out.sort(key=lambda t: t[0])
    return out[:k]


# ──────────────────────────────── dates ────────────────────────────────────

def _iso(value) -> str:
    return str(value or "").strip()[:10]


def middle_date(dates: list) -> str:
    """The median of some dates.

    Median rather than mean: one block cut months before the rest should not
    drag the estimate, and either middle value is a date somebody observed.
    """
    days = []
    for d in dates:
        try:
            days.append(date.fromisoformat(d).toordinal())
        except ValueError:
            continue
    if not days:
        return ""
    days.sort()
    return date.fromordinal(days[len(days) // 2]).isoformat()


def unbracket(start: str) -> str:
    """The observation a bracketed start date was built from.

    Averaging start dates and re-bracketing would widen the window every time
    it was done, so the estimate works from the observations.
    """
    try:
        return (date.fromisoformat(_iso(start))
                + timedelta(days=BRACKET_DAYS)).isoformat()
    except ValueError:
        return ""


def _mark(props: dict, what: str) -> None:
    prev = str(props.get("harp_estimated") or "")
    other = "species" if what == "dates" else "dates"
    props["harp_estimated"] = ("dates and species" if other in prev
                               else what)


def fill_dates(features: list[dict], k: int, max_km: float,
               log=print) -> dict:
    donors, holes, left = [], [], 0
    for i, f in enumerate(features):
        c = centroid(f)
        if c is None:
            continue
        p = f.get("properties") or {}
        start = _iso(p.get("HarvestStartDate"))
        basis = str(p.get("harp_harvest_basis") or "")
        if start:
            # Only a date that came from a detection lends itself. Those are
            # bracketed, so unbracketing recovers the observation; and they
            # describe harvest seen in this window, which is what the
            # features being estimated are.
            #
            # A date from the register or a producer is not bracketed -
            # unbracketing would shift it a month - and it can describe a
            # harvest long before this window, which would drag a fresh
            # detection's estimate back toward it.
            if basis.startswith("detection"):
                seen = unbracket(start)
                if seen:
                    donors.append((i, c, seen))
            continue
        if str(p.get("harp_tier") or "") == "P1a":
            # A block named by a mark on a delivery, with no date from the
            # register and none from detection. It was often cut well before
            # this window - which is why detection found nothing - so a
            # neighbour's date would be a confident wrong answer. Left
            # undated, and saying why.
            p["harp_harvest_basis"] = (
                "no harvest date in the register, and none observed in this "
                "window - a delivered log's block can be cut long before, so "
                "no date is estimated")
            left += 1
            continue
        holes.append((i, c))
    if left:
        log("  {:,} registered block(s) with no date anywhere left undated "
            "rather than estimated".format(left))

    if not holes:
        log("  every feature already has dates")
        return {"filled": 0}
    if not donors:
        log("  no feature has a date, so there is nothing to estimate from")
        return {"filled": 0, "why": "no donors"}

    log("  {:,} gap(s), {:,} feature(s) to draw on".format(len(holes),
                                                           len(donors)))
    whole = middle_date([d for _i, _c, d in donors])
    log("  the month's own median observation is {}".format(whole))

    filled, far, dists = 0, 0, []
    for idx, point in holes:
        near = neighbours(point, donors, k, max_km)
        if near:
            seen = middle_date([d for _dist, _i, d in near])
            furthest = near[-1][0]
            dists.append(furthest)
            note = ("estimated from the {} nearest dated area(s), median {}, "
                    "all within {:.1f} km. Not observed on this area."
                    .format(len(near), seen, furthest))
        else:
            # Nothing close enough. The month's median is a weaker answer and
            # says so rather than pretending to be local.
            seen = whole
            far += 1
            note = ("estimated from the median of every dated area in this "
                    "month, {}, because nothing lay within {:.0f} km. Not "
                    "observed on this area.".format(seen, max_km))
        a, b = bracket(seen)
        if not a:
            continue
        p = features[idx].setdefault("properties", {})
        p["HarvestStartDate"], p["HarvestEndDate"] = a, b
        p["harp_harvest_basis"] = note
        _mark(p, "dates")
        filled += 1

    log("  {:,} filled".format(filled))
    if dists:
        log("  neighbours a median of {:.1f} km away".format(
            statistics.median(dists)))
    if far:
        log("  {:,} had nothing within {:.0f} km and used the month "
            "median".format(far, max_km))
    return {"filled": filled, "far": far}


# ─────────────────────────────── species ───────────────────────────────────

def _days(a: str, b: str):
    """Days from a to b, or None if either is missing or they run backwards."""
    from datetime import date
    try:
        x = date.fromisoformat(_iso(a)[:10])
        y = date.fromisoformat(_iso(b)[:10])
    except ValueError:
        return None
    return (y - x).days if y >= x else None


def harvest_durations(features: list[dict]) -> list:
    """How long the register's own dated harvests ran, in days.

    Only blocks the register dated at both ends: a producer's declaration is
    a different kind of statement, and a detection-bracketed date is sixty
    days wide by construction and would say nothing.
    """
    out = []
    for f in features:
        p = f.get("properties") or {}
        if "register" not in str(p.get("harp_harvest_basis") or "").lower():
            continue
        # Not one we placed ourselves. An estimated end says "register" in
        # its basis too, and counting it would measure the run against dates
        # derived from the run - the figure would drift toward itself every
        # time a month was rebuilt.
        if "dates" in str(p.get("harp_estimated") or ""):
            continue
        n = _days(p.get("HarvestStartDate"), p.get("HarvestEndDate"))
        if n is not None:
            out.append(n)
    return sorted(out)


def at_percentile(values: list, pct: float):
    """The value at a percentile of a sorted list, or None if it is empty."""
    if not values:
        return None
    i = min(len(values) - 1, max(0, int(round(pct * (len(values) - 1)))))
    return values[i]


def from_arrival(features: list[dict], arrivals: dict, opts: dict,
                 pooled: list | None = None, log=print) -> int:
    """Date a registered block from when its mark arrived at the mill.

    A P1a block exists because a mark arrived on a delivery, so the arrival
    is evidence rather than inference: the wood was cut by then. Two cases,
    and both can only err late - a harvest cannot have finished after its
    logs reached the mill.

    A block with a start and no end is a harvest the register never closed
    out. The end is put at the start plus the median run, and never later
    than the arrival.

    A block with neither date is one the register never dated and detection
    never saw, usually because it was cut before the window. The end is the
    arrival itself and the start is set back by a wider percentile.

    Both are marked estimated and say how they were placed. The alternative
    is a plot that goes to a customer with an open-ended harvest, which is
    not more honest - only emptier.
    """
    if not opts.get("from_arrival", True):
        return 0
    own = harvest_durations(features)
    floor = int(opts.get("own_month_floor", 30))
    source, thin = "this month", False
    if len(own) < floor:
        if pooled:
            own, source = sorted(pooled), "the library"
        else:
            # Used anyway - a run measured from sixteen harvests is a weaker
            # figure than one measured from three hundred, but it is still
            # measured, and the alternative is leaving the block open-ended.
            thin = True
    if not own:
        log("  no dated register harvest to measure a run from - blocks with "
            "no end date are left as they are")
        return 0

    open_days = at_percentile(own, float(opts.get("open_pct", 0.50)))
    wide_days = at_percentile(own, float(opts.get("unknown_pct", 0.90)))
    log("  {:,} dated register harvest(s) in {}: {} days at the median, "
        "{} at the 90th".format(len(own), source, open_days, wide_days))
    if thin:
        log("    fewer than {} to measure from, so this month's own figure "
            "is used - a narrower sample than the rule asks for".format(floor))

    from datetime import date, timedelta
    closed = opened = 0
    for f in features:
        p = f.get("properties") or {}
        if str(p.get("harp_tier") or "") != "P1a":
            continue
        if _iso(p.get("HarvestEndDate")):
            continue
        mark = str(p.get("harp_timber_mark") or "").strip().upper()
        arrived = _iso(arrivals.get(mark, ""))
        if not arrived:
            continue
        try:
            arrived_on = date.fromisoformat(arrived[:10])
        except ValueError:
            continue
        start = _iso(p.get("HarvestStartDate"))
        if start:
            try:
                began = date.fromisoformat(start[:10])
            except ValueError:
                continue
            # Never past the arrival: the logs were at the mill by then.
            ends = min(began + timedelta(days=open_days), arrived_on)
            if ends < began:
                ends = began
            p["HarvestEndDate"] = ends.isoformat()
            p["harp_harvest_basis"] = (
                "the register recorded the start and no end; the end is put "
                "{} days later, the median run, and no later than the mark's "
                "arrival on {}".format(open_days, arrived_on.isoformat()))
            closed += 1
        else:
            p["HarvestEndDate"] = arrived_on.isoformat()
            p["HarvestStartDate"] = (
                arrived_on - timedelta(days=wide_days)).isoformat()
            p["harp_harvest_basis"] = (
                "the register held no dates and no harvest was observed in "
                "this window; the harvest is placed at the mark's arrival on "
                "{}, reaching back {} days".format(arrived_on.isoformat(),
                                                   wide_days))
            opened += 1
        _mark(p, "dates")
    if closed:
        log("  {:,} block(s) had a start and no end - closed at the median "
            "run".format(closed))
    if opened:
        log("  {:,} block(s) had neither - placed from when the mark "
            "arrived".format(opened))
    return closed + opened


def blend(mixes: list) -> tuple:
    """Several compositions as one, weighted by how near each came from."""
    weighted = {}
    for weight, entries in mixes:
        for sp in entries:
            name = sp.get("CommonName")
            if not name:
                continue
            try:
                pct = float(sp.get("ProportionPct") or 0)
            except (TypeError, ValueError):
                continue
            if pct <= 0:
                continue
            key = (name, sp.get("Genus", ""), sp.get("Species", ""),
                   sp.get("HSCode", ""))
            weighted[key] = weighted.get(key, 0.0) + weight * pct
    if not weighted:
        return "", "", []

    total = sum(weighted.values())
    pcts = {k: v / total * 100.0 for k, v in weighted.items()}
    kept = {k: v for k, v in pcts.items() if v >= MIN_SHARE}
    if not kept:
        kept = dict(sorted(pcts.items(), key=lambda kv: -kv[1])[:1])
    kept_total = sum(kept.values())
    ordered = sorted(kept.items(), key=lambda kv: -kv[1])

    parts, structured = [], []
    for (name, genus, sp, hs), pct in ordered:
        share = round(pct / kept_total * 100.0, 1)
        parts.append("{} {:.0f}%".format(name, share))
        structured.append({"CommonName": name, "Genus": genus, "Species": sp,
                           "HSCode": hs, "ProportionPct": share})
    return ordered[0][0][0], "; ".join(parts), structured


def fill_species(features: list[dict], k: int, max_km: float,
                 log=print) -> dict:
    donors, holes = [], []
    for i, f in enumerate(features):
        c = centroid(f)
        if c is None:
            continue
        p = f.get("properties") or {}
        raw = str(p.get("harp_species_json") or "").strip()
        if raw and str(p.get("harp_species") or "").strip():
            try:
                donors.append((i, c, json.loads(raw)))
            except ValueError:
                pass
        elif not str(p.get("harp_species") or "").strip():
            holes.append((i, c))

    if not holes:
        log("  every feature already has species")
        return {"filled": 0}
    if not donors:
        log("  no feature has species, so there is nothing to estimate from")
        return {"filled": 0, "why": "no donors"}

    log("  {:,} gap(s), {:,} feature(s) to draw on".format(len(holes),
                                                           len(donors)))
    whole = blend([(1.0, entries) for _i, _c, entries in donors])

    filled, far, dists = 0, 0, []
    for idx, point in holes:
        near = neighbours(point, donors, k, max_km)
        if near:
            # A neighbour half a kilometre away should count for more than one
            # nineteen kilometres off. Inverse distance, floored so the very
            # nearest does not swamp the rest.
            dominant, readable, structured = blend(
                [(1.0 / max(0.5, dist), entries)
                 for dist, _i, entries in near])
            furthest = near[-1][0]
            dists.append(furthest)
            note = ("estimated from the {} nearest area(s) with species, all "
                    "within {:.1f} km, weighted by distance. Not read from "
                    "the raster over this area.".format(len(near), furthest))
        else:
            dominant, readable, structured = whole
            far += 1
            note = ("estimated from every area with species in this month, "
                    "because nothing lay within {:.0f} km. Not read from the "
                    "raster over this area.".format(max_km))
        if not readable:
            continue
        p = features[idx].setdefault("properties", {})
        p["harp_species_dominant"] = dominant
        p["harp_species"] = readable
        p["harp_species_json"] = json.dumps(structured)
        p["harp_species_basis"] = note
        _mark(p, "species")
        filled += 1

    log("  {:,} filled".format(filled))
    if dists:
        log("  neighbours a median of {:.1f} km away".format(
            statistics.median(dists)))
    if far:
        log("  {:,} had nothing within {:.0f} km and used the whole "
            "month".format(far, max_km))
    return {"filled": filled, "far": far}


# ──────────────────────────────── the stage ────────────────────────────────

def apply(features: list[dict], cfg, arrivals: dict | None = None,
          pooled: list | None = None, log=print) -> tuple:
    """Fill whatever the earlier stages could not answer."""
    opts = settings(cfg)
    if not opts["enabled"]:
        # Switched off deliberately. Worth saying what that means rather than
        # passing silently, because the month will go out with blank fields.
        log("filling gaps is switched off in config. Features the services "
            "could not answer keep their empty fields, and their basis says "
            "why.")
        return features, {"enabled": False}

    before_d = sum(1 for f in features
                   if _iso((f.get("properties") or {}).get(
                       "HarvestStartDate")))
    before_s = sum(1 for f in features
                   if str((f.get("properties") or {}).get("harp_species")
                          or "").strip())

    report = {"enabled": True}
    if opts["dates"]:
        log("dates")
        report["dates"] = fill_dates(features, opts["neighbours"],
                                     opts["max_km"], log=log)
        # After the neighbours, because a block with a neighbour's date needs
        # nothing from its arrival; before the count below, so these show as
        # estimated like everything else.
        report["from_arrival"] = from_arrival(features, arrivals or {}, opts,
                                              pooled=pooled, log=log)
    if opts["species"]:
        log("")
        log("species")
        report["species"] = fill_species(features, opts["neighbours"],
                                         opts["max_km"], log=log)

    after_d = sum(1 for f in features
                  if _iso((f.get("properties") or {}).get(
                      "HarvestStartDate")))
    after_s = sum(1 for f in features
                  if str((f.get("properties") or {}).get("harp_species")
                         or "").strip())
    est = sum(1 for f in features
              if str((f.get("properties") or {}).get("harp_estimated")
                     or "").strip())

    log("")
    log("{:,} have dates ({:+,}), {:,} have species ({:+,})".format(
        after_d, after_d - before_d, after_s, after_s - before_s))
    log("{:,} feature(s) carry an estimated value, marked on "
        "harp_estimated".format(est))

    total = len(features) or 1
    share = est / total
    report["estimated"] = est
    report["share"] = share
    report["over_threshold"] = share > opts["warn_above"]

    if report["over_threshold"]:
        # Loud, because the alternative is a month that looks complete and is
        # a third guesswork. The threshold is not a rule about what is
        # acceptable; it is the point at which somebody should look.
        log("")
        log("!" * 66)
        log("{:.0f}% of this month had to be estimated, over the {:.0f}% "
            "mark.".format(share * 100, opts["warn_above"] * 100))
        log("")
        log("That is not a few gaps. Something upstream did not answer:")
        log("  - the detection window may not cover when this wood was cut")
        log("  - the detection record has a floor and nothing before it "
            "exists to be found")
        log("  - a jurisdiction may be unset, sending features to the wrong "
            "raster")
        log("")
        log("The month is complete and every estimate is marked, but it "
            "should be looked at before it goes anywhere.")
        log("!" * 66)
    elif est:
        log("  {:.1f}% of the month, within the {:.0f}% mark".format(
            share * 100, opts["warn_above"] * 100))

    return features, report
