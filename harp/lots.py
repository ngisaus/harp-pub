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

import os
import re
from dataclasses import dataclass, field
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

def read_lots(path: str, log=print) -> list[Lot]:
    """A production lot list. Weight is finished pulp, in kilograms."""
    import pandas as pd
    d = pd.read_excel(path)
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
            spec_name=str(r.get("Spec Name") or "").strip(),
            customer=str(r.get("End User Name") or "").strip()))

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
    loads, months = [], []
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
    if months:
        log("{:,} delivery load(s) from {} month(s) of the intake "
            "library".format(len(loads), len(months)))
        log("  {}".format(", ".join("{} ({:,})".format(m, n)
                                    for m, n in sorted(months))))
    return loads


def _is_delivery(name: str) -> bool:
    """A chip delivery record, by its name.

    Log delivery records are not included: those are logs arriving somewhere
    to be chipped, and the same wood arrives again later as chips. Counting
    both would satisfy a lot twice over.
    """
    low = name.lower()
    if not low.endswith((".xlsx", ".xls", ".csv")):
        return False
    return "delivery" in low and "log" not in low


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
            "species": shares,
            "unsplit": not shares,
            "unweighed": unweighed,
            "derived": derived,
        })

    rows.sort(key=lambda x: x["when"])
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
                    key=lambda d: d["when"], reverse=True)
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


def pull_geometry(walks: list, cfg, root: str = "", log=print) -> dict:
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
    log("pulling geometry for {} month(s): {}".format(len(wanted),
                                                       ", ".join(wanted)))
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

    for w in walks:
        if not w.satisfied:
            continue
        feats = []
        lot_suppliers = {str(k).strip().upper(): v
                         for k, v in w.suppliers.items()}
        reach = sorted(set(w.months) | {months_before(m, n) for m in w.months
                                        for n in range(1, lag + 1)})
        for m in reach:
            back = m not in w.months
            for ft in shelf.get(m, []):
                props = ft.get("properties") or {}
                via = lot_reaches(props, lot_suppliers, w.sources, back)
                if not via:
                    continue
                feats.append({"type": "Feature",
                              "geometry": ft.get("geometry"),
                              "properties": {
                                  **props,
                                  "harp_lot": w.lot.lot_id,
                                  "harp_lot_month": m,
                                  # Which of the lot's suppliers this plot
                                  # was reached through.
                                  "harp_lot_via": "; ".join(via),
                                  "harp_supplier_bdt": round(sum(
                                      lot_suppliers.get(str(v).upper(), 0)
                                      for v in via), 1),
                                  **species_match(w.lot, props)}})
        # Best match first. Nothing is dropped for its species - most of it
        # comes from a raster that is right about eighty-six times in a
        # hundred, and a harvest area is a mix rather than one species - but
        # the areas whose mix is closest to the lot's lead the file.
        feats.sort(key=lambda g: -(g["properties"].get(
            "harp_lot_species_match") or -1))
        if not feats:
            log("  {}: no geometry for any of its suppliers".format(
                w.lot.lot_id))
            continue
        path = io.write_json(
            "{}/lot-{}.geojson".format(cfg.paths.outbox, w.lot.lot_id),
            {"type": "FeatureCollection",
             "name": "harp_lot_{}".format(w.lot.lot_id),
             "metadata": {
                 "lot": w.lot.lot_id, "customer": w.lot.customer,
                 "produced": [str(w.lot.earliest), str(w.lot.latest)],
                 "pulp_adt": round(w.lot.adt, 1),
                 "walked_back_to": str(w.reached),
                 "months": sorted(w.months),
                 "suppliers": len(w.suppliers),
                 "loads": len(w.deliveries),
                 "features": len(feats),
                 "note": ("every harvest area that could have entered through "
                          "a delivery in this lot's walkback window. The chips "
                          "were mixed before use, so which of these fed this "
                          "lot cannot be narrowed further.")},
             "features": feats})
        out["written"].append(path)
        log("  {:<12}{:>7,} feature(s)  {} supplier(s)".format(
            w.lot.lot_id, len(feats), len(w.suppliers)))
    log("")
    log("{} lot package(s) written to {}".format(len(out["written"]),
                                                   cfg.paths.outbox))
    out["ok"] = True
    return out
