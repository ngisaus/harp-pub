"""From a production lot back to the deliveries that fed it.

    harp lot <lot list.xlsx> --deliveries <load summary.xlsx>
    harp lot <lot list.xlsx> --deliveries ... --lot HANK-96
    harp lot <lot list.xlsx> --deliveries ... --dry-run

WHAT THIS ANSWERS
-----------------
A pulp lot is made from chips that arrived over the preceding weeks, already
mixed. Nothing records which delivery went into which lot, and once wood is in
a pile the question has no exact answer.

So the answer is bounded rather than exact: walk back through the delivery
record from the lot's production date, accumulating by species, until twice the
lot's requirement is covered. Every supplier in that window is a possible
contributor and all of them are declared.

**Twice** is the safety margin. Piles do not empty cleanly - Harmac reclaims
from the top, so material at the bottom can sit a long time - and
over-declaring is the failure that survives an audit.

**Species are tracked separately but selection is not filtered by them.** Each
species has its own counter and its own target, and the walk continues until
the slowest is satisfied - so a lot that is mostly fir still reaches far enough
back to cover its hemlock. But a load is taken if it carries any outstanding
species at all, with no minimum share. A load that is 95% cedar enters a
no-cedar lot on the strength of its 2% fir, because that fir is real and
plausibly came off the same cut block as the cedar. A stand is rarely one
species.

THE ARITHMETIC
--------------
A lot's weight is finished pulp, not chips. Roughly half the wood dissolves in
the digester as lignin and leaves as black liquor, so a tonne of pulp took
something like two tonnes of dry chips. The conversion runs:

    air-dry tonnes of pulp
      x species share            per species, as measured, not the recipe
      x m3 of chips per Adt      5.00 fir, 5.50 hem, 7.75 cedar
      / m3 per BDU               chip volume to bone-dry units
      x tonnes per BDU           1.089, a BDU being 2,400 lb
      = bone-dry tonnes          the unit the delivery record uses

Every factor is in config. They came from the client's own master data table
and will be confirmed; none of them should need a code change.

ONE FACTOR IS RECORDED THE OTHER WAY UP
---------------------------------------
The client's table reads `3.375 BDU/m3`. Taken literally that is 3.7 tonnes of
dry fibre in a cubic metre of chips, which is denser than solid wood - chips
are mostly air. Read as `3.375 m3/BDU` it gives about 0.32 BDT/m3, which is
right for coastal softwood.

It is used as m3/BDU here. `chip_m3_per_bdu` in config, and a note in the
output saying so, because a silent unit inversion would send the walkback
eleven times too deep and still look plausible.
"""

from __future__ import annotations

import json as _json
import os
import re
from dataclasses import dataclass, field, replace
from datetime import datetime

# The pulp groups a production lot is measured in.
#
# This used to say the delivery record carried the same three columns, "which
# is the one thing about these two files that was not a fight". It does not.
# A delivery carries one scale code per load - FI, HE, CE, SPF - and reading
# for three columns that were never there left every load unsplit. An unsplit
# load counts against every species at once, so the walkback matched on total
# mass and species did nothing. Each load's code now goes through the pulp
# group crosswalk; see pulp_groups.py.
SPECIES = ("DFIR", "HEMBAL", "RCEDAR")

DEFAULT_FACTORS = {
    # Cubic metres of chips per air-dry tonne of pulp, by species. Cedar takes
    # over half again as much volume as fir for the same tonne of pulp.
    "chip_m3_per_adt": {"DFIR": 5.00, "HEMBAL": 5.50, "RCEDAR": 7.75},
    # See the note above. Recorded by the client as BDU/m3; used as m3/BDU.
    # One figure for every species, as the client applies it.
    "chip_m3_per_bdu": 3.375,
    # Cubic metres of chips per VU - the volumetric unit barge deliveries are
    # recorded in, with the BDT column left blank. The client's figure, and
    # it matches the record: VU runs at 0.490 per cubic metre of chips for
    # every species.
    "chip_m3_per_vu": 2.039,
    # A bone dry unit is 2,400 lb.
    "tonnes_per_bdu": 1.0886,
    # The walkback covers twice the lot's requirement.
    "walkback_multiple": 2.0,
}


def factors(cfg) -> dict:
    """Conversion factors, from config where present."""
    out = {k: (dict(v) if isinstance(v, dict) else v)
           for k, v in DEFAULT_FACTORS.items()}
    given = ((getattr(cfg, "sources", None) or {}).get("lots") or {})
    for k, v in given.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k].update(v)
        elif k in out:
            out[k] = v
    return out


@dataclass
class Lot:
    lot_id: str
    earliest: datetime
    latest: datetime
    adt: float                       # air-dry tonnes of pulp
    species: dict                    # share by species, as a fraction
    spec_name: str = ""
    customer: str = ""

    @property
    def span_days(self) -> float:
        try:
            return (self.latest - self.earliest).total_seconds() / 86400
        except Exception:
            return 0.0


@dataclass
class Walk:
    lot: Lot
    required_bdt: dict = field(default_factory=dict)   # per species, doubled
    covered_bdt: dict = field(default_factory=dict)
    deliveries: list = field(default_factory=list)
    suppliers: dict = field(default_factory=dict)      # code -> bdt
    # The sources those deliveries actually came from. A supplier can deliver
    # from several, and only some of them fed this lot - selecting geometry by
    # supplier pulls in ground that had nothing to do with it.
    sources: dict = field(default_factory=dict)        # source id -> bdt
    months: set = field(default_factory=set)
    reached: datetime | None = None
    short: dict = field(default_factory=dict)

    @property
    def satisfied(self) -> bool:
        return not self.short

    @property
    def days_back(self) -> float:
        """How far back from the lot's finish the walk reached.

        Measured from the finish, where the walk starts. It was measured from
        the start, left over from when the walk began there, and came out
        negative whenever the walk stopped inside the production window.
        """
        if not self.reached:
            return 0.0
        return (self.lot.latest - self.reached).total_seconds() / 86400


# ─────────────────────────────── reading ───────────────────────────────────

MONTH_NAMES = ("january", "february", "march", "april", "may", "june",
               "july", "august", "september", "october", "november",
               "december")


def lot_sheet(path: str, month: str = ""):
    """Which sheet of a lot list holds `month`'s lots (YYYY-MM).

    A lot list used to be one month per workbook. October 2026 arrived as
    "January to Oct 2026 Lot List.xlsx", one tab per month, and the first
    tab was read as October: January's lots were exported as October's and
    October's own were never seen. A one-sheet workbook is read as it is. A
    workbook of several is read at the tab named for the month ("Oct",
    "October", "2026-10"), and refused if none is, rather than guessed at.
    Without a month, one is taken from the path (the drop folder carries it).
    """
    import openpyxl
    try:
        wb = openpyxl.load_workbook(path, read_only=True)
        names = list(wb.sheetnames)
        wb.close()
    except Exception:                                   # noqa: BLE001
        return 0
    if len(names) <= 1:
        return 0
    if not month:
        hit = re.findall(r"(20\d\d)[-_]?(0[1-9]|1[0-2])", path.replace("\\", "/"))
        if hit:
            month = "{}-{}".format(*hit[-1])
    if not re.match(r"^\d{4}-\d{2}$", month or ""):
        raise RuntimeError(
            "{} has {} sheets ({}) and no month to choose one by".format(
                os.path.basename(path), len(names), ", ".join(names)))
    name = MONTH_NAMES[int(month[5:7]) - 1]
    for n in names:
        low = n.strip().lower()
        if low.startswith(name[:3]) and name.startswith(low.split()[0][:len(name)]) \
                or month in low:
            return n
    raise RuntimeError(
        "{} has a sheet per month ({}) but none for {}".format(
            os.path.basename(path), ", ".join(names), month))


def read_lots(path: str, log=print, month: str = "") -> list[Lot]:
    """A production lot list. Weight is finished pulp, in kilograms.

    `month` picks the tab of a workbook that holds several (`lot_sheet`)."""
    import pandas as pd
    sheet = lot_sheet(path, month)
    d = pd.read_excel(path, sheet_name=sheet)
    d = d.drop(columns=[c for c in d.columns
                        if str(c).strip() == "" or str(c).startswith("[#")],
               errors="ignore")
    if "Lot ID" not in d.columns:
        raise RuntimeError(
            "no 'Lot ID' column in {} - is that a lot list?".format(path))
    d = d[d["Lot ID"].notna()]

    lots = []
    for _, r in d.iterrows():
        shares, total = {}, 0.0
        for s in SPECIES:
            try:
                v = float(r.get(s) or 0)
            except (TypeError, ValueError):
                v = 0.0
            shares[s] = v
            total += v
        if total <= 0:
            continue
        # Recorded as percentages summing to about 100. Normalising rather
        # than dividing by 100 absorbs the rounding - they run 99.9 to 100.08.
        shares = {k: v / total for k, v in shares.items()}
        try:
            kg = float(r.get("Inv Wt (kg)") or 0)
        except (TypeError, ValueError):
            kg = 0.0
        if kg <= 0:
            continue
        lots.append(Lot(
            lot_id=str(r["Lot ID"]).strip(),
            earliest=r.get("Earliest Prod Time"),
            latest=r.get("Latest Prod Time"),
            adt=kg / 1000.0,
            species=shares,
            spec_name=_text(r.get("Spec Name")),
            customer=_text(r.get("End User Name"))))

    log("{} lot(s), {:,.0f} Adt of pulp".format(
        len(lots), sum(l.adt for l in lots)))
    if lots:
        spans = sorted(l.span_days for l in lots)
        log("  produced {} to {}".format(
            min(l.earliest for l in lots).date(),
            max(l.latest for l in lots).date()))
        log("  production spans a window, not a moment: median {:.1f} h, "
            "longest {:.1f} days".format(spans[len(spans) // 2] * 24,
                                         spans[-1]))
    return lots


def intake_months(root: str) -> list[tuple]:
    """Every month in the intake library, newest first.

    The layout is the one the cloud deployment specifies:

        <intake>/YYYY-MM/<submission-id>/

    A submission id exists for corrections: a month arrives once as -001, and
    a corrected month arrives as -002 with the original left exactly as it
    was processed. The latest is used unless one is named.

    Returns [(month, folder), ...].
    """
    out = []
    if not root or not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root), reverse=True):
        if not re.match(r"^\d{4}-\d{2}$", name):
            continue
        month_dir = os.path.join(root, name)
        if not os.path.isdir(month_dir):
            continue
        subs = sorted((d for d in os.listdir(month_dir)
                       if os.path.isdir(os.path.join(month_dir, d))),
                      reverse=True)
        out.append((name, os.path.join(month_dir, subs[0]) if subs
                    else month_dir))
    return out


def read_intake(root: str, until: str = "", submission: str = "",
                log=print, f: dict | None = None) -> list[dict]:
    """Every delivery in the intake library, newest month first.

    A lot is satisfied by walking back from when it finished until the mass
    is covered, and a large lot can reach back through several months of
    deliveries. So the walkback reads the library rather than one file -
    which is what the library is for.

    `until` as YYYY-MM stops at that month; nothing delivered after a lot was
    made can have gone into it. `submission` names one instead of taking the
    latest.
    """
    loads, months, empty = [], [], []
    for month, folder in intake_months(root):
        if until and month > until:
            continue
        if submission:
            named = os.path.join(os.path.dirname(folder), submission)
            if os.path.isdir(named):
                folder = named
        found = [os.path.join(folder, f) for f in sorted(os.listdir(folder))
                 if _is_delivery(f)]
        for path in found:
            try:
                got = read_deliveries(path, log=lambda *_a: None, f=f)
            except Exception as exc:
                log("  {}: {}".format(os.path.basename(path),
                                      str(exc).splitlines()[0][:80]))
                continue
            loads.extend(got)
            months.append((month, len(got)))
        if not found:
            empty.append(month)
    if empty:
        # Said out loud. A month that contributes nothing looks exactly like a
        # month that is not there, and the walkback carries on either way -
        # reaching further back for chips that should have come from here.
        log("  no delivery record in: {}".format(", ".join(sorted(empty))))
    if months:
        log("{:,} delivery load(s) from {} month(s) of the intake "
            "library".format(len(loads), len(months)))
        log("  {}".format(", ".join("{} ({:,})".format(m, n)
                                    for m, n in sorted(months))))
    return loads


def _one_block_once(feats: list, log=print) -> list:
    """Collapse a block the months cleaned differently.

    A plot is filed in every month whose window it covers, and each month is
    cleaned on its own, so the same block comes back with a vertex here or
    there removed: `95381` as 55.138 ha from July and 54.901 ha from May, a
    fifth of a percent apart and lying on top of one another. Exact-geometry
    keying cannot see those as one, and numbering them keeps 110 ha of
    package where there are 55 ha of forest.

    Collapsed only where all four agree - the same place, the same tier, all
    but entirely overlapping, and within five percent on area. That leaves
    alone what only looks similar: a 1.27 ha detection sitting inside a
    20.5 ha registered block shares neither name nor tier, and a parcel and
    the block within it differ on both.

    The one kept is the one already sorted first, which is the closer species
    match. Needs shapely; without it the plots are left as they are and
    numbered instead.
    """
    try:
        from shapely.geometry import shape
    except ImportError:
        log("    shapely is not installed, so blocks the months cleaned "
            "differently cannot be recognised as one")
        return feats

    def area_of(props) -> float:
        try:
            return float(props.get("Area") or 0)
        except (TypeError, ValueError):
            return 0.0

    by_place: dict = {}
    for ft in feats:
        props = ft.get("properties") or {}
        by_place.setdefault(str(props.get("ProductionPlace") or ""),
                            []).append(ft)

    drop = set()
    for place, group in by_place.items():
        if not place or len(group) < 2:
            continue
        shapes = {}
        for ft in group:
            kind = (ft.get("geometry") or {}).get("type")
            if kind in ("Polygon", "MultiPolygon"):
                try:
                    shapes[id(ft)] = shape(ft["geometry"])
                except Exception:
                    pass
        for i, keep in enumerate(group):
            if id(keep) in drop or id(keep) not in shapes:
                continue
            a, pa = shapes[id(keep)], keep["properties"]
            for other in group[i + 1:]:
                if id(other) in drop or id(other) not in shapes:
                    continue
                b, pb = shapes[id(other)], other["properties"]
                if pa.get("harp_tier") != pb.get("harp_tier"):
                    continue
                ka, kb = area_of(pa), area_of(pb)
                if not ka or not kb:
                    continue
                if abs(ka - kb) / max(ka, kb) > 0.05:
                    continue
                smaller = min(a.area, b.area)
                if not smaller or not a.intersects(b):
                    continue
                if a.intersection(b).area / smaller < 0.95:
                    continue
                # The same ground. Keep the months it was reached through,
                # and the routes, from both.
                months = set(str(pa.get("harp_lot_month") or "").split("; "))
                months |= set(str(pb.get("harp_lot_month") or "").split("; "))
                pa["harp_lot_month"] = "; ".join(sorted(m for m in months
                                                        if m))
                via = set(str(pa.get("harp_lot_via") or "").split("; "))
                via |= set(str(pb.get("harp_lot_via") or "").split("; "))
                pa["harp_lot_via"] = "; ".join(sorted(v for v in via if v))
                drop.add(id(other))

    if drop:
        log("    {} plot(s) were the same block cleaned differently in "
            "another month and were carried once".format(len(drop)))
    return [f for f in feats if id(f) not in drop]


def _check_package(feats: list, cfg, log=print) -> dict:
    """Validate, clean, validate again - the cycle a month goes through.

    The same settings, the same suppressions, the same number of passes. A
    package is what reaches a customer, so it is held to the library's
    standard rather than to a looser one of its own.

    Returns the features as they came out, whether they passed, and enough to
    say so in the record.
    """
    from . import library as library_stage
    opts = library_stage.settings(cfg)
    # The library's geometry was already cleaned when the month was built.
    # Thinning its vertices again would compound on every package and every
    # rerun, so the package cleans without it: what it needs is the holes
    # opened and any duplicate the union introduced removed, not the
    # producer's boundaries moved a second time.
    clean = dict(opts.get("clean") or {})
    clean["remove_proximate_vertices"] = False
    log("  checking the package")
    try:
        out = library_stage.cycle(feats, opts.get("max_passes", 3), clean,
                                  opts.get("country_iso2"), log=lambda text:
                                  log("  " + str(text)),
                                  suppress=opts.get("suppress", ()),
                                  always_clean=True)
    except Exception as exc:
        log("    could not check it: {}".format(str(exc).splitlines()[0][:70]))
        return {"ok": True, "features": feats, "checked": False}
    return {"ok": bool(out.get("ok")), "features": out.get("features", feats),
            "checked": True, "passes": out.get("passes"),
            "required": out.get("required", 0),
            "recommended": out.get("recommended", 0)}


def _flag_dated_after(feats: list, finished, log=print) -> int:
    """Mark declared plots whose stated harvest began after the lot finished.

    A plot cut after a lot was made cannot be in it. Declared plots are read
    from neighbouring months and were not checked against the lot's window
    (DEMO-001, 15 October 2026: two plots stated 8 September in a lot made
    20-21 August). Flagged, not dropped - the producer's stated date may be
    the thing that is wrong, and a person decides.
    """
    try:
        cutoff = finished.date().isoformat()
    except AttributeError:
        cutoff = str(finished or "")[:10]
    if not cutoff:
        return 0
    n = 0
    for f in feats:
        p = f.get("properties") or {}
        if p.get("harp_tier") != "P1d":
            continue
        start = str(p.get("HarvestStartDate") or "")[:10]
        if start and start > cutoff:
            p["harp_lot_flag"] = ("declared harvest starts {}, after the lot "
                                  "finished {}".format(start, cutoff))
            n += 1
    if n:
        log("  {:,} declared plot(s) state a harvest that began after the lot "
            "finished - flagged for review (harp_lot_flag)".format(n))
    return n


def _drop_inside_declared(feats: list, log=print) -> list:
    """A detection on ground the producer already declared, across months.

    The month build drops a detection sitting half or more inside an area the
    producer declared that month: the same harvest, and the producer's own
    word for where they cut beats a satellite's reading of it.

    A month can only see itself. A block Mosaic declared in June and a
    detection of that same ground in July were each correct in their own
    month, and only meet here - a package is the first place several months
    sit together. GLAT-156 carried twenty-five of them.

    The same test, the same threshold, asked where it can finally see the
    answer.
    """
    try:
        from shapely.geometry import shape
        from shapely.strtree import STRtree
    except ImportError:
        return feats
    from . import detect as detect_stage

    declared = []
    for f in feats:
        props = f.get("properties") or {}
        if detect_stage.is_declared(props):
            try:
                declared.append(shape(f["geometry"]))
            except Exception:
                pass
    if not declared:
        return feats

    tree = STRtree(declared)
    drop = set()
    for f in feats:
        props = f.get("properties") or {}
        if str(props.get("harp_tier") or "") not in ("P1c", "P2b", "P3b"):
            continue
        try:
            g = shape(f["geometry"])
        except Exception:
            continue
        if g.geom_type == "Point":
            if any(declared[int(i)].contains(g) for i in tree.query(g)):
                drop.add(id(f))
            continue
        if not g.area:
            continue
        for i in tree.query(g):
            d = declared[int(i)]
            if g.intersects(d) and g.intersection(d).area / g.area >= 0.5:
                drop.add(id(f))
                break
    if drop:
        log("    {} detection(s) dropped as ground the producer had already "
            "declared in another month".format(len(drop)))
    return [f for f in feats if id(f) not in drop]


def _number_repeats(feats: list, log=print) -> int:
    """Give every plot in the package a name of its own.

    A place is numbered within its own month, so the same name in two months
    is not the same ground - and sometimes plainly is not. SAMW-34 carried
    `95381` as a 55.1 ha block in July and a 54.9 ha one in May, the same
    block cleaned differently, and `A2297-0001` as a 20.5 ha registered block
    in May and a 1.27 ha detection in July.

    They are numbered rather than merged. Merging the first pair would be
    right and the second wrong, and nothing in the data says which is which;
    a reader can see two plots and judge, where a silent merge decides for
    them. The first keeps the name it arrived with.
    """
    taken: set = set()
    renamed = 0
    for ft in feats:
        props = ft.get("properties") or {}
        place = str(props.get("ProductionPlace") or "")
        if not place:
            continue
        if place not in taken:
            taken.add(place)
            continue
        # The next free number, not the next number: a name built here can
        # collide with one that already exists, and asserting it is free is
        # how two plots ended up called AA589-0001_002-0002.
        n = 2
        while "{}-{:04d}".format(place, n) in taken:
            n += 1
        new_name = "{}-{:04d}".format(place, n)
        props["ProductionPlace"] = new_name
        taken.add(new_name)
        # Kept, so the mark it came from is still readable.
        props.setdefault("harp_place_as_built", place)
        renamed += 1
    if renamed:
        log("    {} plot(s) shared a name with another and were "
            "numbered".format(renamed))
    return renamed


def _text(value) -> str:
    """A cell as text, with an empty cell empty.

    A blank in a spreadsheet arrives as a float nan, which is truthy, so
    `str(value or "")` yields the literal "nan" and it reaches the customer's
    record as the end user's name. GLAT-156 went out that way.
    """
    if value is None or value != value:              # nan is not equal to nan
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("nan", "nat", "none") else text


def _by_lot(walks: list) -> list:
    """The walks for each lot id, largest first, in the order first seen.

    A lot is often made in batches and written as a row each: SEN-289 is four
    runs over nine days in January, COASTAL-2 four rows from March to August.
    Each row is walked on its own terms - anchored at its own finish, covering
    its own mass - because that is what actually happened, and no single
    anchor speaks for a lot made in March and in August.

    They are gathered here because the client holds one receipt per lot id,
    and what the customer needs is every plot that could have fed that lot.
    """
    order, groups = [], {}
    for w in walks:
        key = w.lot.lot_id.upper()
        if key not in groups:
            order.append(key)
            groups[key] = []
        groups[key].append(w)
    return [sorted(groups[k], key=lambda w: -w.lot.adt) for k in order]


def _file_name(lot_id: str, taken: dict) -> str:
    """A file name for this lot that no other lot in the run will take.

    Harmac's July list holds SAMW-34 and Samw-34 - two lots, 52 Adt and 4
    Adt, differing only in case. Windows treats those file names as one, so
    the second package silently overwrote the first and what was left on disk
    was the smaller lot under the larger one's name.

    The id is kept exactly as the client wrote it; only a collision is
    numbered, and the numbering says which came second rather than guessing
    which is meant.
    """
    key = lot_id.upper()
    seen = taken.get(key, 0)
    taken[key] = seen + 1
    return lot_id if not seen else "{}-{}".format(lot_id, seen + 1)


def _is_delivery(name: str) -> bool:
    """A chip delivery record, by its name.

    Log delivery records are not included: those are logs arriving somewhere
    to be chipped, and the same wood arrives again later as chips. Counting
    both would satisfy a lot twice over.
    """
    low = name.lower()
    if not low.endswith((".xlsx", ".xls", ".csv")):
        return False
    # "deliver", not "delivery": a drop whose record had been saved as
    # `deliveries.xlsx` was skipped entirely, and the month simply did not
    # appear in the walkback. June went missing that way - eight months in
    # the intake, six read, and nothing said so.
    return "deliver" in low and "log" not in low


def _dates(col):
    """A column of dates, each row read on its own terms.

    The CSV exports mix two forms in one column - "4/1/2026" and
    "4/2/2026 1:35:00 PM". Parsed as a column, pandas settles on the first
    row's form and turns every row in the other into a blank date, and a
    load with no date is skipped: April lost 1,700 of its 2,531 loads that
    way, and July 900, which looked for all the world like a short export.
    """
    import pandas as pd
    try:
        return pd.to_datetime(col, errors="coerce", format="mixed")
    except (TypeError, ValueError):
        # Older pandas has no "mixed". One value at a time does the same.
        return col.map(lambda v: pd.to_datetime(v, errors="coerce"))


def bdt_per_vu(f: dict | None = None) -> float:
    """Bone-dry tonnes in one VU, through the client's own factors.

    VU to cubic metres, cubic metres to bone-dry units, units to tonnes.
    """
    f = f or DEFAULT_FACTORS
    return (float(f["chip_m3_per_vu"]) / float(f["chip_m3_per_bdu"])
            * float(f["tonnes_per_bdu"]))


def read_deliveries(path: str, log=print, groups: dict | None = None,
                    f: dict | None = None) -> list[dict]:
    """The load delivery record. Mass is bone-dry tonnes.

    One row per load, with a date, a supplier, a source, and the measured
    species split of that load.
    """
    import pandas as pd
    # Some months arrive as CSV and some as a workbook. Same columns, same
    # second row of units to skip.
    if str(path).lower().endswith((".csv", ".txt")):
        d = pd.read_csv(path, header=0, skiprows=[1], low_memory=False)
    else:
        d = pd.read_excel(path, header=0, skiprows=[1])
    d = d.drop(columns=[c for c in d.columns if str(c).startswith("[#")],
               errors="ignore")

    date_col = next((c for c in d.columns
                     if "DATE" in str(c).upper()
                     or "TIME" in str(c).upper()), None)
    if not date_col:
        raise RuntimeError("no date column in the delivery record")
    if "BDT" not in d.columns:
        raise RuntimeError(
            "no BDT column - GROSS is truck weight, not fibre, and is not a "
            "substitute")

    # A workbook gives real timestamps; a CSV gives strings. The walkback
    # compares dates, so they have to be dates either way.
    d[date_col] = _dates(d[date_col])

    rows = []
    for _, r in d.iterrows():
        when = r.get(date_col)
        if when is None or when != when:
            continue
        try:
            bdt = float(r.get("BDT") or 0)
        except (TypeError, ValueError):
            bdt = 0.0
        # A blank BDT is a load that arrived and was never weighed - Delta
        # Cedar, S&R and Cipa all have them, with nothing in cubic metres or
        # net weight either. The source still delivered, so the load stays:
        # dropping it took eight real sources out of a month. It carries no
        # mass, so it is kept at zero and the walkback passes over it.
        #
        # It has to be caught explicitly. A blank arrives as NaN, `NaN or 0`
        # is still NaN, and NaN passes a `<= 0` test - which is how it once
        # turned every total it was added to into NaN.
        unweighed = bdt != bdt
        derived = False
        if unweighed:
            # A barge. Its tonnage is recorded as VU, a volumetric unit, with
            # the BDT column blank - about thirty per cent of the client's
            # fibre from January to July, which was counted as nothing. It is
            # converted through the client's own factors and marked as
            # derived rather than weighed.
            try:
                vu = float(r.get("VU") or 0)
            except (TypeError, ValueError):
                vu = 0.0
            if vu == vu and vu > 0:
                bdt = vu * bdt_per_vu(f)
                derived, unweighed = True, False
            else:
                bdt = 0.0
        if when is None or (bdt <= 0 and not unweighed):
            continue
        shares, total = {}, 0.0
        for s in SPECIES:
            try:
                v = float(r.get(s) or 0)
            except (TypeError, ValueError):
                v = 0.0
            shares[s] = v
            total += v
        if total <= 0:
            # The delivery records as they actually arrive: one scale code
            # for the whole load. The load is wholly that pulp group.
            code = str(r.get("SPECIESID") or "").strip()
            if code and code.upper() != "NAN":
                if groups is None:
                    from . import pulp_groups
                    groups = pulp_groups.load()
                from . import pulp_groups as _pg
                shares = {g: (1.0 if g == _pg.of_code(code, groups) else 0.0)
                          for g in SPECIES}
                total = 1.0
        if total > 0:
            shares = {k: v / total for k, v in shares.items()}
        else:
            # No measured split on this load. It still carries fibre and
            # still has a supplier, so it is kept and flagged rather than
            # dropped - dropping it would quietly deepen the walkback.
            shares = {}
        rows.append({
            "when": when,
            "bdt": bdt,
            "supplier": str(r.get("SUPPID") or "").strip(),
            "supplier_name": str(r.get("SUPP_NAME") or "").strip(),
            "source": str(r.get("SOURCEID") or "").strip(),
            # The load, kept so the walk has a total order. See walk().
            "load": str(r.get("LOADID") or "").strip(),
            "species": shares,
            "unsplit": not shares,
            "unweighed": unweighed,
            "derived": derived,
        })

    rows.sort(key=load_order)
    unsplit = sum(1 for r in rows if r["unsplit"])
    log("{:,} delivery load(s), {:,.0f} BDT".format(
        len(rows), sum(r["bdt"] for r in rows)))
    if rows:
        log("  delivered {} to {}".format(rows[0]["when"].date(),
                                          rows[-1]["when"].date()))
    if unsplit:
        log("  {:,} load(s) carry no species split and can only be counted "
            "against the total".format(unsplit))
    derived = [r for r in rows if r.get("derived")]
    if derived:
        log("  {:,} load(s) recorded in VU rather than BDT - barges - "
            "converted at {:.3f} BDT per VU: {:,.0f} BDT".format(
                len(derived), bdt_per_vu(f), sum(r["bdt"] for r in derived)))
    unweighed = sum(1 for r in rows if r.get("unweighed"))
    if unweighed:
        log("  {:,} load(s) with neither BDT nor VU - their sources stay in "
            "the month, with no mass to count".format(unweighed))
    return rows


# ─────────────────────────────── the walk ──────────────────────────────────

def chips_required(lot: Lot, f: dict) -> dict:
    """Bone-dry tonnes of chips per species for one lot, before the multiple.

    Pulp to volume to bone-dry units to tonnes. The species factors differ by
    more than half, so this cannot be done on the total and apportioned after.
    """
    per_adt = f["chip_m3_per_adt"]
    m3_per_bdu = f["chip_m3_per_bdu"]
    t_per_bdu = f["tonnes_per_bdu"]
    out = {}
    for s in SPECIES:
        adt = lot.adt * lot.species.get(s, 0.0)
        m3 = adt * per_adt.get(s, 0.0)
        out[s] = (m3 / m3_per_bdu) * t_per_bdu if m3_per_bdu else 0.0
    return out


def load_order(d: dict) -> tuple:
    """The order the walk takes loads in: arrival time, then LOADID.

    The time alone is not an order. A third of the client's loads carry a
    date with no time of day, and many more share a minute, so loads with
    the same timestamp were taken in whatever order the delivery file listed
    them. Shuffling the file changed the declared supplier set for about a
    quarter of all lots - the same data, a different declaration, which is
    not something a declaration can survive. LOADID is a unique number on
    every load and breaks every tie.

    The same order is what a walk run from the exported tables has to use to
    reproduce this one: `event_time`, then `load_id`, both descending.
    """
    load = str(d.get("load") or "")
    return (d["when"], len(load), load)


def walk(lot: Lot, deliveries: list[dict], f: dict, log=None) -> Walk:
    """Back through the deliveries until twice the lot is covered.

    From the moment the lot finished, reaching back until the mass is
    covered. Not from when it started: a lot can run for weeks, and fibre
    that arrived partway through went into it. Walking back from the start
    would exclude everything delivered during production, which for a
    seventy-day lot is most of it.

    (Superseded reasoning, kept so the change is not silently re-reverted:
    from the earliest production time, on the reasoning that chips consumed on
    the first day of a run must have arrived before it. For a lot that ran
    eleven days that is a materially earlier start than the last day, and it
    is the conservative end.
    """
    multiple = f["walkback_multiple"]
    need = {s: v * multiple for s, v in chips_required(lot, f).items()}
    w = Walk(lot=lot, required_bdt=dict(need))
    got = {s: 0.0 for s in SPECIES}

    # Sorted here rather than relying on the caller. One delivery record is
    # in date order and reversing it walked backwards correctly; a pool of
    # several months is in whatever order the months were read, and reversing
    # that walked forwards from the oldest - which satisfied every lot from
    # the start of the year and made them all look identical.
    before = sorted((d for d in deliveries if d["when"] <= lot.latest),
                    key=load_order, reverse=True)
    for d in before:                    # newest first
        if d["bdt"] <= 0:
            # An unweighed load: its source delivered, but there is no mass
            # to count toward a lot.
            continue
        outstanding = [s for s in SPECIES if got[s] < need[s] - 1e-9]
        if not outstanding:
            break
        # A load is taken if it carries ANY species still outstanding, with
        # no minimum share.
        #
        # This lets a load that is 95% cedar into a lot that used no cedar,
        # because it also carried 2% fir. That is deliberate. The 2% is real
        # fibre and it plausibly came off the same cut block as the cedar did
        # - a stand is rarely one species, and a load reflects what was
        # standing there. Excluding it would decline to declare ground the
        # wood may genuinely have come from.
        #
        # A minimum share was considered and rejected. Any threshold would be
        # arbitrary, and the direction of its error is under-declaration.
        #
        # The load is taken whole. Part of a truckload cannot be assigned to
        # one lot and part to another, and splitting it would imply a
        # precision the record does not have.
        if d["species"]:
            contributes = any(d["species"].get(s, 0) > 0 for s in outstanding)
        else:
            contributes = True          # unsplit: counts against everything
        if not contributes:
            continue
        for s in SPECIES:
            share = d["species"].get(s, 0.0) if d["species"] else 0.0
            got[s] += d["bdt"] * share
        w.deliveries.append(d)
        w.suppliers[d["supplier"]] = w.suppliers.get(d["supplier"], 0.0) + d["bdt"]
        sid = str(d.get("source") or "").strip()
        if sid:
            w.sources[sid] = w.sources.get(sid, 0.0) + d["bdt"]
        w.months.add("{:04d}-{:02d}".format(d["when"].year, d["when"].month))
        w.reached = d["when"]

    w.covered_bdt = got
    w.short = {s: need[s] - got[s] for s in SPECIES
               if got[s] < need[s] - 1e-6 and need[s] > 0}
    return w


def describe(w: Walk, f: dict, log=print) -> None:
    lot = w.lot
    log("")
    log("{}  {}  {}".format(lot.lot_id, lot.spec_name,
                            ("to " + lot.customer) if lot.customer else ""))
    log("  produced {} to {}  ({:.1f} h)".format(
        lot.earliest, lot.latest, lot.span_days * 24))
    log("  {:,.0f} Adt of pulp".format(lot.adt))

    req = chips_required(lot, f)
    log("")
    log("  {:<10}{:>9}{:>14}{:>14}{:>14}".format(
        "", "share", "chips BDT", "at {:.0f}%".format(
            f["walkback_multiple"] * 100), "covered"))
    for s in SPECIES:
        log("  {:<10}{:>8.1f}%{:>14,.0f}{:>14,.0f}{:>14,.0f}".format(
            s, lot.species.get(s, 0) * 100, req[s],
            w.required_bdt.get(s, 0), w.covered_bdt.get(s, 0)))

    ratio = (sum(req.values()) / lot.adt) if lot.adt else 0
    log("")
    log("  {:,.0f} BDT of chips for {:,.0f} Adt of pulp - {:.2f}:1 by mass"
        .format(sum(req.values()), lot.adt, ratio))
    if not 1.5 <= ratio <= 3.0:
        # Roughly half the wood leaves as black liquor, so about two tonnes of
        # dry chips per tonne of pulp. Well outside that and a factor is wrong
        # or inverted, which is worth saying loudly rather than burying.
        log("  That is outside the 1.5 to 3 range a kraft mill should show. "
            "Check the conversion factors before trusting this.")

    log("")
    if w.satisfied:
        log("  {:,} load(s) from {} supplier(s), reaching back {:.1f} days "
            "to {}".format(len(w.deliveries), len(w.suppliers),
                           w.days_back, w.reached.date() if w.reached else "?"))
    else:
        log("  {:,} load(s) from {} supplier(s) - NOT ENOUGH".format(
            len(w.deliveries), len(w.suppliers)))
        for s, v in w.short.items():
            log("    {} short by {:,.0f} BDT".format(s, v))
        log("  The delivery record does not reach far enough back. Load "
            "earlier months before declaring this lot.")

    if w.months:
        log("  months touched: {}".format(", ".join(sorted(w.months))))

    top = sorted(w.suppliers.items(), key=lambda kv: -kv[1])[:8]
    if top:
        log("")
        log("  largest contributors:")
        for code, bdt in top:
            name = next((d["supplier_name"] for d in w.deliveries
                         if d["supplier"] == code and d["supplier_name"]), "")
            log("    {:<12}{:>10,.0f} BDT   {}".format(code, bdt, name[:40]))


# ─────────────────── from a walk to its lot package ─────────────────────────
#
# One copy of this, used by both `harp lot` and the desktop window. They had
# a copy each, and the window's fell behind: it matched plots by the named
# supplier only and read a single delivery file, so it missed candidates,
# toll chippers' blocks and log-arrival plots, and called large lots short.

def months_before(month: str, n: int) -> str:
    """YYYY-MM, n months earlier."""
    y, m = (int(x) for x in str(month)[:7].split("-"))
    m -= n
    while m < 1:
        m += 12
        y -= 1
    return "{:04d}-{:02d}".format(y, m)


def lot_reaches(props: dict, lot_suppliers: dict, lot_sources: dict,
                back: bool = False) -> list:
    """Which of a lot's suppliers reach this plot - empty if none do.

    `lot_suppliers` is the lot's delivery suppliers, upper-cased;
    `lot_sources` its delivery sources. `back` is a month before the ones the
    walk touched, where only log-arrival and declared plots are read.
    """
    import json
    if back and props.get("harp_tier") not in ("P1a", "P1d"):
        return []
    raw = props.get("harp_delivery_suppliers")
    if raw:
        # The chip deliveries this plot can have entered through. It matches
        # if any fed this lot - which reaches a toll chipper's pool blocks and
        # log-arrival blocks, and a small mill sharing a district with a
        # bigger one.
        try:
            links = {str(x).strip().upper() for x in json.loads(raw)}
        except (TypeError, ValueError):
            links = set()
        return sorted(links & set(lot_suppliers))
    if back:
        return []
    # A month built before plots carried their links. By source first, then
    # supplier, as before.
    sup = str(props.get("harp_supplier_code") or props.get("harp_supplier")
              or "").strip().upper()
    sid = str(props.get("harp_source_id") or "").strip()
    if sid and lot_sources:
        return [sup] if sid in lot_sources else []
    return [sup] if sup in lot_suppliers else []


def species_match(lot, props: dict) -> dict:
    """How closely a feature's species mix matches a lot's, as two fields.

    The overlap of the two splits across the mill's three pulp groups - the
    sum, group by group, of the smaller of the two shares. A hundred is the
    same mix; nought is none of what the lot was made of.

    Annotation, not a filter. A feature is pulled because it could have fed
    the lot; this says how well its species agree, so the result can be read
    and ranked without anything being thrown away.
    """
    import json
    lot_mix = {s: round(float(lot.species.get(s, 0) or 0) * 100.0, 1)
               for s in SPECIES}
    out = {"harp_lot_species": "; ".join(
        "{} {:.0f}%".format(s, v) for s, v in lot_mix.items() if v > 0)}
    try:
        feature_mix = json.loads(props.get("harp_pulp_groups") or "{}")
    except (TypeError, ValueError):
        feature_mix = {}
    if not feature_mix:
        # A month built before pulp groups were added. Left blank rather than
        # scored as nought, which would read as no match at all.
        out["harp_lot_species_match"] = None
        return out
    out["harp_lot_species_match"] = round(sum(
        min(lot_mix.get(s, 0.0), float(feature_mix.get(s, 0) or 0))
        for s in SPECIES), 1)
    return out


def deliveries_for(lots: list, cfg, path: str = "", submission: str = "",
                   log=print) -> list:
    """The deliveries a set of lots walks back through.

    One named file where one is given. Otherwise the intake library, as many
    months back as the walks need, up to the latest month a lot finished in.
    Returns [] with a message when neither is available.
    """
    f = factors(cfg)
    if path:
        return read_deliveries(path, log=log, f=f)
    root = str(getattr(getattr(cfg, "paths", None), "intake", "") or "")
    if not root or not os.path.isdir(root):
        log("no delivery record given and no intake library at {}".format(
            root or "(unset)"))
        log("  set paths.intake in the config, or name a delivery record")
        return []
    until = max((l.latest.strftime("%Y-%m") for l in lots), default="")
    return read_intake(root, until=until, submission=submission, log=log,
                       f=f)


def pull_geometry(walks: list, cfg, root: str = "",
                  provenance_profile: dict | None = None,
                  details: dict | None = None,
                  advices: dict | None = None,
                  want_provenance: bool = False, log=print) -> dict:
    """Every plot each covered lot could have been made from, written as one
    package per lot.

    Returns {"written": [paths], "missing": [messages], "ok": bool}. A lot
    the deliveries could not cover gets nothing: a partial answer that looks
    complete is worse than none.
    """
    from . import io, library as library_stage, run as run_stage
    opts = library_stage.settings(cfg)
    root = root or opts["path"]
    out = {"written": [], "missing": [], "ok": False}
    wanted = sorted({m for w in walks for m in w.months})
    if not wanted:
        log("")
        log("no months to pull geometry from")
        return out
    # Log-arrival blocks and producer-declared areas sit only in the month
    # their logs arrived, but those logs are chipped and delivered as chips
    # afterwards. A lot reaching a chipper's deliveries in one month can hold
    # logs that arrived one or two months before, so for those plots the
    # walkback reads back as far as the detection window does. Detected
    # harvest is windowed already and is not read twice.
    lag = int(((getattr(cfg, "sources", None) or {}).get("detection")
               or {}).get("lag_months", run_stage.LAG_MONTHS))
    earlier = sorted({months_before(m, n) for m in wanted
                      for n in range(1, lag + 1)} - set(wanted))

    log("")
    # Every month it reads, not only the ones the walkback touched. It said
    # one month while reading three, and the two it did not name held 417 of
    # GLAT-156's 1,137 plots - including every declared area the detections
    # were overlapping.
    reading = sorted(set(wanted) | set(earlier))
    log("pulling geometry for {} month(s): {}".format(len(reading),
                                                      ", ".join(reading)))
    if earlier:
        log("  {} of those are reached back into for plots that arrived "
            "later: {}".format(len(earlier), ", ".join(earlier)))
    shelf = {}
    for m in wanted:
        try:
            shelf[m] = library_stage.read_month(
                root, m, opts.get("quarantine", ""), log=log)
        except FileNotFoundError as exc:
            out["missing"].append(str(exc))
    for m in earlier:
        try:
            shelf[m] = library_stage.read_month(
                root, m, opts.get("quarantine", ""), log=lambda *_a: None)
        except FileNotFoundError:
            # Only where log-arrival plots might be. Their absence narrows
            # the answer; it does not stop it.
            log("  {} is not on the shelf - log-arrival plots from that "
                "month cannot be reached".format(m))
    if out["missing"]:
        log("")
        for msg in out["missing"]:
            log("  " + msg)
        log("")
        log("A lot cannot be declared from months that are not on the shelf.")
        log("  harp library                      to see what is there")
        log("  harp library build --month YYYY-MM   to prepare one")
        return out

    # Lot ids that differ only in case take the same file name on Windows.
    written: dict = {}
    for batches in _by_lot([w for w in walks if w.satisfied]):
        lead = batches[0].lot
        # The lot is named for its largest run, but a field the largest run
        # left blank is still the lot's. GLAT-156's larger row carries no end
        # user and its smaller one says Glatfelter UK; named for the larger
        # alone, the record went out with no customer on it.
        lead = replace(
            lead,
            customer=next((w.lot.customer for w in batches if w.lot.customer),
                          ""),
            spec_name=next((w.lot.spec_name for w in batches
                            if w.lot.spec_name), ""))
        # Every supplier across the batches, with their tonnages added: the
        # lot was fed by all of them, however its rows were written.
        lot_suppliers: dict = {}
        for w in batches:
            for k, v in w.suppliers.items():
                key = str(k).strip().upper()
                lot_suppliers[key] = lot_suppliers.get(key, 0) + v

        # Keyed by the plot itself, so a block reached by two batches is
        # carried once. Where they disagree, the closer species match is kept
        # and the routes are combined - the plot was reached both ways.
        kept: dict = {}
        for w in batches:
            own = {str(k).strip().upper(): v for k, v in w.suppliers.items()}
            reach = sorted(set(w.months) | {months_before(m, n)
                                            for m in w.months
                                            for n in range(1, lag + 1)})
            for m in reach:
                back = m not in w.months
                for ft in shelf.get(m, []):
                    props = ft.get("properties") or {}
                    via = lot_reaches(props, own, w.sources, back)
                    if not via:
                        continue
                    # Keyed by the ground itself. A plot is carried in every
                    # month whose window it falls in, and the walkback reaches
                    # back through months either side, so the same block is
                    # met several times - the same geometry under the same
                    # mark, from May and June and July. Keyed by month it was
                    # kept once per month; keyed by the geometry it is kept
                    # once, which is what it is.
                    key = _json.dumps(ft.get("geometry"), sort_keys=True)
                    match = species_match(w.lot, props)
                    seen = kept.get(key)
                    months_seen = {m}
                    if seen is not None:
                        was = set(seen["properties"]["harp_lot_via"].split("; "))
                        via = sorted(was | set(via))
                        months_seen |= set(
                            str(seen["properties"].get("harp_lot_month")
                                or "").split("; ")) - {""}
                        better = (match.get("harp_lot_species_match") or -1) > (
                            seen["properties"].get("harp_lot_species_match") or -1)
                        if not better:
                            props = seen["properties"]
                            match = {k: seen["properties"][k] for k in match
                                     if k in seen["properties"]}
                    kept[key] = {"type": "Feature",
                                 "geometry": ft.get("geometry"),
                                 "properties": {
                                     **props,
                                     "harp_lot": lead.lot_id,
                                     # Every month this ground was
                                     # reached through.
                                     "harp_lot_month": "; ".join(
                                         sorted(months_seen)),
                                     # Which of the lot's suppliers this plot
                                     # was reached through.
                                     "harp_lot_via": "; ".join(via),
                                     "harp_supplier_bdt": round(sum(
                                         lot_suppliers.get(str(v).upper(), 0)
                                         for v in via), 1),
                                     **match}}
        feats = list(kept.values())
        # Best match first. Nothing is dropped for its species - most of it
        # comes from a raster that is right about eighty-six times in a
        # hundred, and a harvest area is a mix rather than one species - but
        # the areas whose mix is closest to the lot's lead the file.
        feats.sort(key=lambda g: -(g["properties"].get(
            "harp_lot_species_match") or -1))
        dated_after = _flag_dated_after(
            feats, max(w.lot.latest for w in batches), log=log)
        feats = _drop_inside_declared(feats, log=log)
        feats = _one_block_once(feats, log=log)
        if not feats:
            log("  {}: no geometry for any of its suppliers".format(
                lead.lot_id))
            continue
        adt = sum(w.lot.adt for w in batches)
        months = sorted({m for w in batches for m in w.months})
        # A folder per lot. The package is one file today and will not stay
        # that way - a lot is asked about as a lot, and everything answering
        # for it belongs together rather than scattered through the outbox
        # among every month's run folders.
        # Checked the way a month is checked: validate, clean, validate
        # again. A package goes to a customer, so it is held to the standard
        # the library is held to rather than to a looser one.
        checked = _check_package(feats, cfg, log=log)
        feats = checked["features"]
        # Last, because cleaning makes names of its own: exploding a
        # multipolygon numbers its parts _001, _002, and one of those can land
        # on a name that already existed. Numbering before the clean left two
        # plots called AA589-0001_002, 12 ha and 50 ha, on different ground.
        _number_repeats(feats, log=log)

        name = _file_name(lead.lot_id, written)
        package: dict = {"type": "FeatureCollection",
                         "name": "harp_lot_{}".format(lead.lot_id)}
        if want_provenance:
            from . import provenance as provenance_stage
            from . import __version__ as harp_version
            package["provenance"] = provenance_stage.build(
                lead, batches, feats,
                (details or {}).get(lead.lot_id.upper()),
                provenance_profile or {}, months, lot_suppliers,
                harp_version=harp_version, validation=checked,
                advice=(advices or {}).get(lead.lot_id.upper()), log=log)
        # A package that did not pass says so in its own name and sits
        # apart, so it cannot be sent by reaching for the obvious file.
        folder = "lots" if checked["ok"] else "lots/failed"
        stem = name if checked["ok"] else name + "-FAILED"
        path = io.write_json(
            "{}/{}/{}/lot-{}.geojson".format(cfg.paths.outbox, folder, name,
                                             stem),
            {**package,
             "metadata": {
                 "lot": lead.lot_id, "customer": lead.customer,
                 "produced": [str(min(w.lot.earliest for w in batches)),
                              str(max(w.lot.latest for w in batches))],
                 "pulp_adt": round(adt, 1),
                 "batches": len(batches),
                 "batch_adt": [round(w.lot.adt, 1) for w in batches],
                 "walked_back_to": str(min(w.reached for w in batches)),
                 "months": months,
                 "suppliers": len(lot_suppliers),
                 "loads": sum(len(w.deliveries) for w in batches),
                 "features": len(feats),
                 "dated_after_lot": dated_after,
                 "note": ("every harvest area that could have entered through "
                          "a delivery in this lot's walkback window. The chips "
                          "were mixed before use, so which of these fed this "
                          "lot cannot be narrowed further."
                          + ("" if len(batches) == 1 else
                             " The lot was made in {} runs, each walked back "
                             "from its own finish; this is the union of "
                             "them.".format(len(batches))))},
             "features": feats})
        out["written"].append(path)
        log("  {:<12}{:>7,} feature(s)  {} supplier(s){}".format(
            lead.lot_id, len(feats), len(lot_suppliers),
            "" if len(batches) == 1 else
            "  ({} runs, {:,.0f} Adt)".format(len(batches), adt)))
    log("")
    log("{} lot package(s) written to {}".format(
        len(out["written"]), os.path.join(cfg.paths.outbox, "lots")))
    out["ok"] = True
    return out
