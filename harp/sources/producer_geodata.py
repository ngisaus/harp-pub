"""Harvest areas a producer declared, in their own files.

    from harp.sources import producer_geodata
    feats, report = producer_geodata.read(paths, month="2026-07")

WHAT THESE ARE
--------------
A supplier exports their own harvest areas as GeoJSON, one file per contract
and boom, each feature carrying a geometry, a source id, a supplier, and a
list of products with timber marks, volumes and production dates.

They are taken at their word. The producer is asserting they harvested here,
and that assertion is the evidence - which is what makes these P1d rather than
P1a. Nothing here is checked against a register.

WHY NOT CHECKED
---------------
It was tried. Of 63 distinct timber marks in one batch, 21 resolved in the BC
tenure register and only 6% of features produced a good geometric match. Not
because the data is bad: the two largest suppliers work private fee-simple land
on Vancouver Island - the old E&N Railway grant - which is outside Crown tenure
by definition. Their marks were never going to be there.

Where a mark does resolve the match is exact - 38.01 ha against 38.01 ha,
centroids 1.3 m apart. So the register is used for one thing only: finding a
better producer name than a placeholder.

FOUR THINGS THE READER FIXES OR RECORDS
---------------------------------------
**Longitude in 0-360.** Some records give Vancouver Island as 235.5 rather
than -124.5 - the same place counted eastward from Greenwich instead of west.
Normalised before anything touches the geometry, because everything downstream
produces confident nonsense otherwise.

**Duplication.** One batch held 1,450 features and 346 distinct ones. A block
feeding several booms is exported once per boom. Deduplicated on source id and
geometry, or area is overcounted four times over.

**Placeholder identity.** `"PURCHASE Name"` where the supplier will not name
their upstream. Never shipped as a producer name - see `producer_of`.

**Geometry that cannot be shipped.** Points with no boundary, and slivers under
a twentieth of a hectare. Kept and annotated rather than dropped, because a
feature quietly discarded is one nobody can ask about later.

THE MONTH A FEATURE BELONGS TO
------------------------------
The month the file arrived in. Not its production dates, and not its harvest
dates.

This used to key off production dates, and it discarded anything whose
production fell outside the month being run. It was wrong for the one case
that matters most: a boom cut in July 2025, produced in December 2025 and
handed to us in the September 2026 drop was dropped by a September run and
appeared nowhere. Logs went out, nothing failed, and the strongest evidence in
the drop was silently absent. A log sitting in a yard for a year is ordinary,
and the lookback is two months, so nothing downstream recovers it.

The producer handing us a file is the statement we have. Mosaic sending a boom
with the September drop says this reached the mill in September, and that is
better evidence of what a month consumed than any date we could infer from the
file. So the drop decides, and the dates inside stay on the feature as
`harp_production_months` for anyone who wants them.

The dates were never trustworthy for this anyway: harvest dates are 65%
populated and one reads 2001-12-31.

The one thing the old filter was right about is kept. A feature whose
production is entirely LATER than the month is skipped: Mosaic sends booms in
advance, and a boom handed over in January whose chips were not produced until
April cannot have fed a January lot. Production in the past, or spanning the
month, is kept - that is wood that sat. Nothing is lost by skipping ahead of
itself, because the producer sends the same boom again with the drop for the
month it was produced in.

A block the producer sends in three drops belongs to all three. That is not
duplication; it is the same ground feeding three months of production, said by
the producer rather than worked out by us. It also means a boom is filed once,
in the drop it came with - copying one file into every month its production
dates touched was a workaround for the filter this replaces.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from datetime import date

# A producer's own name for itself, where the file gives a domain.
ORIGINATOR_NAMES = {
    "mosaicforests.com": "Mosaic Forest Management",
}

# The same producers by the client's own supplier code, as the supply
# register writes it. A declared area has no mark of its own to route, so its
# chipper is found through the producer's other marks - and that needs the
# producer's code. harp_supplier_code on these carries the producer's block id
# instead, and is left as it is.
ORIGINATOR_CODES = {
    "mosaicforests.com": "MOSAIC",
}

# Values that are not a name. `PURCHASE Name` is the literal string a supplier
# exports where they will not identify their upstream.
PLACEHOLDER_NAMES = {"PURCHASE NAME", "PURCHASE", "NAME", "SUPPLIER NAME",
                     "UNKNOWN", "N/A", ""}

# Below this a polygon is a sliver rather than a harvest area.
MIN_AREA_HA = 0.05


def looks_like_producer_geodata(obj) -> bool:
    """Is this one of these files?

    Recognised by shape rather than by the supplier's domain, so a second
    producer exporting the same structure works without a code change.
    """
    if not isinstance(obj, dict) or obj.get("type") != "FeatureCollection":
        return False
    for f in obj.get("features") or []:
        p = f.get("properties") or {}
        if "Originator" in p and "Products" in p:
            return True
    return False


# ─────────────────────────────── geometry ──────────────────────────────────

def normalise_longitude(geom: dict) -> tuple[dict, bool]:
    """Bring 0-360 longitudes back to -180..180.

    Returns the geometry and whether anything moved.
    """
    moved = [False]

    def fix(c):
        if c[0] > 180:
            moved[0] = True
            return [c[0] - 360] + list(c[1:])
        return list(c)

    def walk(coords, depth):
        if depth == 0:
            return fix(coords)
        return [walk(c, depth - 1) for c in coords]

    depth = {"Point": 0, "MultiPoint": 1, "LineString": 1, "Polygon": 2,
             "MultiPolygon": 3}.get(geom.get("type"))
    if depth is None:
        return geom, False
    out = {"type": geom["type"],
           "coordinates": walk(geom.get("coordinates") or [], depth)}
    return out, moved[0]


def area_ha(geom: dict) -> float:
    try:
        from pyproj import Geod
        from shapely.geometry import shape
        s = shape(geom)
        if s.geom_type not in ("Polygon", "MultiPolygon"):
            return 0.0
        g = Geod(ellps="WGS84")
        polys = [s] if s.geom_type == "Polygon" else list(s.geoms)
        return sum(abs(g.geometry_area_perimeter(p)[0]) for p in polys) / 10000.0
    except Exception:
        return 0.0


def _repair(geom: dict) -> tuple[dict, bool]:
    """A self-intersection or a repeated vertex. buffer(0) is the usual fix."""
    try:
        from shapely.geometry import mapping, shape
        s = shape(geom)
        if s.is_valid:
            return geom, False
        fixed = s.buffer(0)
        if fixed.is_empty:
            return geom, False
        return mapping(fixed), True
    except Exception:
        return geom, False


# ─────────────────────────────── identity ──────────────────────────────────

def producer_of(props: dict, mark_lookup=None) -> tuple[str, str, str]:
    """Who cut this, and how confident we are of the answer.

    Three rungs. The first is the producer's own word. The second is used only
    where the first is a placeholder, and it is a lookup for a name - not a
    check on their geometry. The third names whoever declared the file, which
    is honest about being the declaring party rather than the harvester.

    Returns (name, source, note).
    """
    name = str((props.get("Supplier") or {}).get("Name") or "").strip()
    if name and name.upper() not in PLACEHOLDER_NAMES:
        return name, "producer declaration", ""

    # The supplier would not say. A Crown mark names its holder, and that is a
    # better answer than a placeholder even though most of these are private
    # land and will not resolve.
    marks = [str(p.get("Timbermark") or "").strip()
             for p in props.get("Products") or []]
    marks = [m for m in marks if m]
    if mark_lookup:
        for m in marks:
            holder = mark_lookup(m)
            if holder:
                return (holder, "forest register, via the declared timber mark",
                        'the producer was given as "{}"'.format(name or "blank"))

    origin = str(props.get("Originator") or "").strip()
    display = ORIGINATOR_NAMES.get(origin.lower(), origin)
    if display:
        return (display,
                "originator - the declaring party, not the harvester",
                'the producer was given as "{}"'.format(name or "blank"))
    return "", "", 'the producer was given as "{}"'.format(name or "blank")


# ──────────────────────────────── dates ────────────────────────────────────

def _months(props: dict) -> tuple[set, str, str]:
    """Every month this feature had production in.

    Production, not harvest. A block consumed over three months belongs to all
    three - it is the same ground feeding three months of output.
    """
    months, first, last = set(), "", ""
    for p in props.get("Products") or []:
        for key in ("ProductionFromDate", "ProductionToDate"):
            v = str(p.get(key) or "").strip()
            if len(v) >= 7 and v[4] == "-":
                months.add(v[:7])
                if not first or v < first:
                    first = v
                if not last or v > last:
                    last = v
    return months, first, last


def _date_note(props: dict) -> str:
    hs = str(props.get("HarvestStartDate") or "").strip()
    he = str(props.get("HarvestEndDate") or "").strip()
    if he == "2001-12-31" and not hs:
        return "the harvest end date is a placeholder"
    if hs and he and he < hs:
        return "the harvest dates run backwards: {} to {}".format(hs, he)
    return ""


# ──────────────────────────────── reading ──────────────────────────────────

def _juan_de_fuca_at(lon: float) -> float:
    """The latitude of the boundary through Juan de Fuca Strait.

    It is not a parallel. At the western entrance the Olympic Peninsula
    reaches north to Cape Flattery at 48.39, so the boundary sits near 48.50;
    by Victoria and Port Angeles it has dropped to about 48.29. A flat cutoff
    at 48.29 declared Cape Flattery to be Canada, and eleven plots of WFP's
    ground at Neah Bay went out as Canadian, fifteen to nineteen kilometres
    inside Washington.

    North of the returned latitude is British Columbia, south is Washington.
    """
    marks = [(-124.85, 48.50), (-124.40, 48.42), (-124.00, 48.35),
             (-123.60, 48.30), (-123.20, 48.29)]
    if lon <= marks[0][0]:
        return marks[0][1]
    for (a_lon, a_lat), (b_lon, b_lat) in zip(marks, marks[1:]):
        if lon <= b_lon:
            f = (lon - a_lon) / (b_lon - a_lon)
            return a_lat + f * (b_lat - a_lat)
    return marks[-1][1]


def _panhandle_at(lat: float) -> float:
    """The longitude of the Alaska-BC boundary at this latitude.

    Coarse, from the boundary's shape: it sits near the coast in the south and
    swings west as the panhandle narrows. West of this line is Alaska, east is
    British Columbia. Haida Gwaii and Prince Rupert sit south of where this
    applies and are unaffected.
    """
    marks = [(54.6, -130.9), (56.0, -130.0), (57.0, -132.0), (58.0, -133.4),
             (59.0, -136.0), (60.0, -139.0)]
    if lat <= marks[0][0]:
        return marks[0][1]
    for (a_lat, a_lon), (b_lat, b_lon) in zip(marks, marks[1:]):
        if lat <= b_lat:
            f = (lat - a_lat) / (b_lat - a_lat)
            return a_lon + f * (b_lon - a_lon)
    return marks[-1][1]


def _jurisdiction(geom) -> str:
    """Where a declared area is, from where it is.

    Coarse on purpose: a longitude and latitude are enough to say which side
    of a border a harvest area sits, and a producer's own file is the one
    place we have coordinates before anything else has run.
    """
    try:
        from shapely.geometry import shape
        c = shape(geom).centroid
        lon, lat = c.x, c.y
    except Exception:
        return ""
    # The Alaska panhandle, which reaches south to 54.7 and lies west of a
    # boundary that runs inland up the coast. Without this, Viking Lumber's
    # ground at Klawock - 56 N, 133 W - reads as British Columbia.
    if lat >= 54.6 and lon <= _panhandle_at(lat):
        return "AK"
    if lat >= 60:
        return "YT" if lon < -123 else "NT"
    if lat >= 49:
        return "BC" if lon <= -114 else "AB"
    if lon <= -123.2 and lat >= _juan_de_fuca_at(lon):
        # Vancouver Island reaches below the 49th parallel, and the boundary
        # runs along Juan de Fuca Strait beneath it. The 49th alone put
        # Mosaic's blocks near Port Renfrew in Washington.
        return "BC"
    if lat >= 45.5:
        return "WA" if lon <= -117 else "ID"
    if lat >= 42:
        return "OR"
    return "CA"


def read(paths, month: str = "", mark_lookup=None, log=print) -> tuple:
    """Every distinct harvest area across these files.

    `month` as YYYY-MM is the month these files ARRIVED in. It is recorded on
    every feature and it does not filter: see THE MONTH A FEATURE BELONGS TO.
    `mark_lookup` is an optional callable taking a timber mark and returning a
    holder name, used only to replace a placeholder producer.
    """
    if isinstance(paths, str):
        paths = [paths]

    seen, feats = {}, []
    counts = Counter()
    files_read = 0

    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
        except Exception as exc:
            log("  could not read {}: {}".format(os.path.basename(path), exc))
            continue
        if not looks_like_producer_geodata(doc):
            continue
        files_read += 1

        for f in doc.get("features") or []:
            props = f.get("properties") or {}
            geom = f.get("geometry") or {}
            if not geom:
                counts["no geometry"] += 1
                continue

            geom, moved = normalise_longitude(geom)
            if moved:
                counts["longitude normalised"] += 1

            source_id = str(props.get("SourceID") or "").strip()
            key = (source_id,
                   json.dumps(geom.get("coordinates"), sort_keys=True))
            if key in seen:
                # The same block, exported again for another boom. Its
                # production dates and volumes still count, so they are merged
                # into the copy already held.
                seen[key]["_props"].append(props)
                counts["duplicate occurrence"] += 1
                continue
            seen[key] = {"geom": geom, "_props": [props],
                         "file": os.path.basename(path)}

    log("{} file(s) of producer geodata, {:,} distinct feature(s)".format(
        files_read, len(seen)))
    if counts["duplicate occurrence"]:
        log("  {:,} duplicate occurrence(s) merged - a block feeding several "
            "booms is exported once per boom".format(
                counts["duplicate occurrence"]))
    if counts["longitude normalised"]:
        log("  {:,} had longitude in 0-360 and were normalised".format(
            counts["longitude normalised"]))

    kept, older, ahead = [], 0, 0
    for rec in seen.values():
        props = rec["_props"][0]
        # Products and dates pool across every occurrence of this block.
        products, months = [], set()
        first = last = ""
        for p in rec["_props"]:
            products.extend(p.get("Products") or [])
            m, a, b = _months(p)
            months |= m
            if a and (not first or a < first):
                first = a
            if b and (not last or b > last):
                last = b

        # Production before the month, or spanning it, is kept: that is wood
        # that sat in a yard, which is the case this reader exists to handle.
        # It is counted so a month's log says how much of what arrived was cut
        # earlier.
        #
        # Production entirely AFTER the month is a different thing and is
        # skipped. A boom Mosaic sent in January whose chips were not produced
        # until April cannot have fed a January lot, and declaring it in
        # January puts ground in a month that could not have consumed it. The
        # producer sends the same boom again with the April drop - 15 of
        # January's 40 recovered features were in this position and every one
        # of them is also filed under the month it was produced in - so
        # skipping here loses nothing and claims nothing early.
        if month and months:
            if all(m > month for m in months):
                ahead += 1
                continue
            if month not in months:
                older += 1

        geom, repaired = _repair(rec["geom"])
        if repaired:
            counts["geometry repaired"] += 1
        area = area_ha(geom)

        notes = []
        n = _date_note(props)
        if n:
            notes.append(n)
            counts["date irregularity"] += 1
        gtype = geom.get("type", "")
        if gtype in ("Point", "MultiPoint"):
            notes.append("a point, with no boundary - the producer gave a "
                         "location rather than an area")
            counts["point, no boundary"] += 1
        elif area < MIN_AREA_HA:
            notes.append("{:.3f} ha - too small to be a harvest area".format(
                area))
            counts["sliver"] += 1

        marks = sorted({str(p.get("Timbermark") or "").strip()
                        for p in products
                        if str(p.get("Timbermark") or "").strip()})
        name, name_source, name_note = producer_of(props, mark_lookup)
        if name_note:
            notes.append(name_note)
            counts["placeholder producer"] += 1
        volume = sum(float(p.get("NetVolume_m3") or 0) for p in products)

        # The producer states a species per product with its volume, so the
        # mix and the dominant both come from what they said rather than from
        # a raster. Ordered by volume: a declared area that is mostly hemlock
        # should say hemlock first.
        #
        # Without a dominant these features counted as a blank species name
        # in the month's tally - forty-three of them in one month - which
        # read as a raster class we could not name and was nothing of the
        # kind.
        by_volume: dict = {}
        for prod in products:
            cn = str(prod.get("CommonName") or "").strip()
            if not cn:
                continue
            try:
                v = float(prod.get("NetVolume_m3") or 0)
            except (TypeError, ValueError):
                v = 0.0
            by_volume[cn] = by_volume.get(cn, 0.0) + (v if v == v else 0.0)
        ranked = sorted(by_volume.items(), key=lambda kv: (-kv[1], kv[0]))
        species = [n for n, _v in ranked]
        total_v = sum(by_volume.values())
        species_json = [
            {"CommonName": n,
             "ProportionPct": round(v / total_v * 100.0, 1) if total_v else 0,
             "Source": "declared by the producer"}
            for n, v in ranked]

        kept.append({"type": "Feature", "geometry": geom, "properties": {
            "ProducerName": name,
            "ProducerCountry": str(props.get("CountryOfProduction")
                                   or "").strip(),
            "harp_producer_source": name_source,
            "harp_supplier": ORIGINATOR_NAMES.get(
                str(props.get("Originator") or "").lower(),
                str(props.get("Originator") or "")),
            "harp_supplier_code": source_id_of(rec),
            "harp_producer_code": ORIGINATOR_CODES.get(
                str(props.get("Originator") or "").lower(), ""),
            "harp_geometry_kind": "producer_declared",
            "harp_method": "declared by the producer",
            "harp_source_system": str(props.get("Originator") or ""),
            "harp_key": source_id_of(rec),
            "harp_timber_mark": "; ".join(marks),
            "harp_area_ha": round(area, 4),
            "harp_tier": "P1d",
            "harp_traceability": "declared",
            "harp_is_envelope": False,
            "harp_declared_by_supplier": True,
            # What the producer said about the harvest itself, kept apart
            # from the production dates - those say when the wood ran at the
            # mill, which is a different question.
            "harp_declared_start": str(props.get("HarvestStartDate")
                                       or "").strip()[:10],
            "harp_declared_end": str(props.get("HarvestEndDate")
                                     or "").strip()[:10],
            # From the geometry rather than a default. These arrive with no
            # jurisdiction at all, so the EUDR country field fell back to
            # whatever the config said - right for a BC producer by luck and
            # wrong the first time a US one declares.
            "harp_jurisdiction": _jurisdiction(geom),
            "harp_production_from": first,
            "harp_production_to": last,
            "harp_production_months": " ".join(sorted(months)),
            # The month the producer handed this to us, which is the month it
            # is declared in. Kept beside the production months rather than
            # instead of them, so a reader can see both the arrival and the
            # cut - and so an audit can tell the two apart.
            "harp_declared_in": month,
            "harp_volume_m3": round(volume, 3),
            "harp_species": "; ".join(species),
            "harp_species_dominant": species[0] if species else "",
            "harp_species_json": (json.dumps(species_json)
                                  if species_json else ""),
            "harp_species_basis": (
                "stated by the producer in their own file, ordered by "
                "declared volume" if species else ""),
            "harp_boom": str(props.get("BoomName") or ""),
            "harp_source_file": rec["file"],
            "harp_data_note": "; ".join(notes),
            "harp_note": ("a harvest area the producer declared. Taken at "
                          "their word - nothing here was checked against a "
                          "register."),
        }})

    if month:
        log("  {:,} declared in {}".format(len(kept), month))
        if older:
            log("    {:,} of them were produced before {} - wood that sat "
                "before it was chipped. Declared here because this is the "
                "month it arrived in.".format(older, month))
        if ahead:
            log("    {:,} skipped - produced after {}, so no lot in this "
                "month can hold them. They declare in the month they were "
                "produced in.".format(ahead, month))

    shippable = [f for f in kept
                 if f["properties"]["harp_area_ha"] >= MIN_AREA_HA]
    if len(shippable) != len(kept):
        log("")
        log("  {:,} feature(s) carry no usable area - {} point(s) and {} "
            "sliver(s). Kept and annotated rather than dropped.".format(
                len(kept) - len(shippable), counts["point, no boundary"],
                counts["sliver"]))
    for label in ("geometry repaired", "date irregularity",
                  "placeholder producer"):
        if counts[label]:
            log("  {:,} {}".format(counts[label], label))

    return kept, {"files": files_read, "distinct": len(seen),
                  "kept": len(kept), "counts": dict(counts),
                  "unshippable": len(kept) - len(shippable)}


def source_id_of(rec: dict) -> str:
    return str((rec["_props"][0] or {}).get("SourceID") or "").strip()
