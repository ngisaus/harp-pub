#!/usr/bin/env python3
"""Write HARP's output as TraceMark's three integration tables.

    python tools/tracemark_export.py 2026-01..2026-09 [--intake <dir>] \
        [--library <dir>] [--advices <dir>] [--out <dir>]

Shipment advices are looked for in the intake folder, where each month's drop
puts them, unless --advices names another.

Three files, newline-delimited JSON, one row per line, shaped exactly as the
`tracemark_integration` tables in BigQuery:

    sce_base.jsonl           every supply chain entity, once
    production_batch.jsonl   inbound batches (supplier-month) and outbound
                             batches (lot), the traceability hierarchy
    transaction.jsonl        shipments, one line per mill shipment advice

and `export_report.json`, which says what was written and what was not.
Nothing is sent anywhere. Each file loads with one `bq load
--source_format=NEWLINE_DELIMITED_JSON` against the table of the same name.

HOW TRACEMARK TRACES
--------------------
A batch is the traceability record: a footprint, with no quantity. Paul
Merenda's description, and the column descriptions in
`harp/reference/tracemark/`:

    inbound batch    one supplier, one month - `sces` lists the harvest areas
                     that supplier's deliveries that month resolve to
    outbound batch   one lot - `production_batch_keys` lists the inbound
                     batches its walkback reached; TraceMark builds the lot's
                     footprint as the de-duplicated union of theirs
    shipment         a transaction line naming the lot it carried

So HARP's walkback is passed to TraceMark as its result - which supplier-
months fed each lot - and TraceMark does no walk of its own. The walk is the
same one the lot packages use; the footprint TraceMark assembles is checked
against the package's plots (`--check-footprints`).

ONE HARVEST AREA, ONE ROW
-------------------------
`sce_base` is geometry-centric and TraceMark degrades badly when geometry
repeats. The library files a harvest area in every month its window covers,
under every supplier it can be delivered through, so the nine months held
20,150 features for about 9,300 pieces of ground. Each piece of ground is
written once:

    the same geometry, in any month, under any supplier   one entity
    the same place and tier, within 5% on area and 95%
      overlapping - the same block cleaned differently    one entity
    a different shape under the same place name           a different entity

The entity carries its latest outline, verbatim. Where an entity's outline
differs between months the change is listed in the report.

The month and the supplier are not part of the entity. They are what the
inbound batches are made of.

THE REACH-BACK MONTHS
---------------------
A lot's walk reaches deliveries in one or more months, and logs arrive as
logs a month or two before they are chipped. So a lot also reaches the
log-arrival and producer-declared plots (P1a, P1d) of the two months before,
and only those - the lot packages' rule. Those are written as their own
inbound batch, `<SUPPLIER>:<month>:P1`, so an outbound batch can name the
full month for a month its walk touched and only the P1 subset for a month
behind it.

WHAT IS NOT WRITTEN
-------------------
Inbound deliveries, production, recipe lines and chip apportionment as
transactions: traceability runs through the batch hierarchy, and a batch has
no quantity. `sce_custom` and `sce_linkages`: vestigial since TraceMark 2.0.
The digester: dropped from the supply chain levels on 20 October 2026.
"""

from __future__ import annotations

import argparse
from collections import Counter
import math
import glob
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harp import tracemark_schema as tms                         # noqa: E402

MILL = "Harmac Pacific, Nanaimo"
MILL_COUNTRY = "CA"
OPERATOR = "Nanaimo Forest Products Ltd"
COMMODITY = "Timber"
HS_PULP = "4703.21"

# Who wrote the row. The created_by TraceMark records against it.
WRITER = "harp"

# The sce_source of a harvest area. An area is shared between suppliers - a
# toll chipper's pool block is reachable through every supplier that uses
# the chipper - so its source cannot be one of them. It is the data source.
HARP_SOURCE = "HARP"

# The sce_source of the mill's own entities, and the supplier_code of its own
# lots. The schema: "a blank string indicates first-party (client) defined".
FIRST_PARTY = ""

HARVEST_AREA = "HarvestArea"
# "Supplier", not "SupplySource": an entity type containing the word Supplier
# is what puts it in TraceMark's Suppliers module (Sarah Partridge, 22 October).
SUPPLY_SOURCE = "Supplier"
CHIP_PILE = "ChipPile"
BALED_STORAGE = "BaledStorage"
PORT_DISCHARGE = "PortDischarge"

# The tiers a reach-back month contributes: log-arrival blocks and producer
# declarations, whose wood arrives as logs before it is chipped.
CARRIED_TIERS = ("P1a", "P1d")
LAG_MONTHS = 2

PILE_OF_SPECIES = {"FI": "DouglasFir", "HE": "HemBal",
                   "CE": "WesternRedCedar", "SPF": "SPF"}
PILE_OF_FURNISH = {"DFIR": "DouglasFir", "HEMBAL": "HemBal",
                   "RCEDAR": "WesternRedCedar"}

# Destination country from the last line of a ship-to address.
COUNTRY_OF_NAME = {
    "KOREA": "KR", "SOUTH KOREA": "KR", "REPUBLIC OF KOREA": "KR",
    "UNITED STATES": "US", "USA": "US", "U.S.A.": "US",
    "UNITED KINGDOM": "GB", "UK": "GB", "ENGLAND": "GB",
    "CHINA": "CN", "JAPAN": "JP", "TAIWAN": "TW", "INDONESIA": "ID",
    "CANADA": "CA", "GERMANY": "DE", "ITALY": "IT", "FRANCE": "FR",
    "NETHERLANDS": "NL", "BELGIUM": "BE", "SPAIN": "ES", "FINLAND": "FI",
    "SWEDEN": "SE", "THAILAND": "TH", "VIETNAM": "VN", "INDIA": "IN",
}

COUNTRY_OF_STATE = {
    "BC": "CA", "AB": "CA", "SK": "CA", "MB": "CA", "ON": "CA", "QC": "CA",
    "YT": "CA", "NT": "CA",
    "WA": "US", "OR": "US", "CA": "US", "AK": "US", "ID": "US", "MT": "US",
}


# ── small helpers ──────────────────────────────────────────────────────────

def text(value) -> str:
    """A value as a string, with pandas' absences as empty rather than 'nan'."""
    if value is None:
        return ""
    s = str(value).strip()
    return "" if s.lower() in ("nan", "nat", "none") else s


def number(value, default=None):
    """A value as a float, with pandas' absences as the default."""
    try:
        f = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default
    return default if f != f else f


DATE_FORMATS = ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%m/%d/%Y %H:%M",
                "%m/%d/%Y %H:%M:%S", "%m/%d/%Y", "%d-%b-%Y", "%d/%m/%Y")


def iso_date(value) -> str:
    """One date as YYYY-MM-DD, parsed rather than sliced, or empty."""
    if value is None:
        return ""
    got = getattr(value, "date", None)
    if callable(got):
        try:
            return got().isoformat()
        except (ValueError, TypeError):
            pass
    raw = text(value)
    if not raw:
        return ""
    for candidate in (raw, raw.split()[0]):
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).date().isoformat()
            except ValueError:
                continue
    return ""


def months_wanted(spec: list) -> list:
    """The months to export: one, several, or `A..B` inclusive."""
    out = []
    for raw in spec:
        if ".." in raw:
            lo, hi = (x.strip() for x in raw.split("..", 1))
            y, m = int(lo[:4]), int(lo[5:7])
            while "{:04d}-{:02d}".format(y, m) <= hi:
                out.append("{:04d}-{:02d}".format(y, m))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        else:
            out.append(raw.strip())
    return sorted(set(out))


def month_bounds(month: str) -> tuple:
    y, m = int(month[:4]), int(month[5:7])
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    last = (datetime(ny, nm, 1) - datetime(y, m, 1)).days
    return "{}-01".format(month), "{}-{:02d}".format(month, last)


def suppliers_of(props: dict) -> list:
    """Every supplier a harvest area can be delivered through, upper-cased."""
    raw = props.get("harp_delivery_suppliers")
    if isinstance(raw, list):
        got = raw
    else:
        try:
            got = json.loads(raw or "[]")
        except (TypeError, ValueError):
            got = str(raw or "").split(";")
    return sorted({str(s).strip().upper() for s in got if str(s).strip()})


def geom_key(geom) -> str:
    """The geometry, canonicalised, as a key. Exact: no rounding."""
    return json.dumps(geom, sort_keys=True, separators=(",", ":"))


def short_hash(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:8]


def geom_hash(gkey: str) -> str:
    return hashlib.sha1(gkey.encode("utf-8")).hexdigest()


# Every outline ever exported, and the id it went under. Shared by every
# target, since every target is loaded from the same export. Only added to:
# an outline that leaves the library and comes back keeps its id.
IDS = os.path.join("data", "tracemark", "entity-ids.json")


def load_ids(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh).get("ids") or {}
    except (OSError, ValueError):
        return {}


def save_ids(path: str, known: dict, entities: dict) -> int:
    """Add this export's outlines to the record. Returns how many were new."""
    added = 0
    for sce_id, ent in entities.items():
        for it in ent["members"]:
            h = geom_hash(it["gkey"])
            if h not in known:
                known[h] = sce_id
                added += 1
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"note": "geometry hash -> sce_id, as exported. Only "
                           "added to. tracemark_export.py",
                   "ids": known}, fh)
    os.replace(tmp, path)
    return added


def find(folder: str, *patterns) -> str:
    for p in patterns:
        hit = sorted(glob.glob(os.path.join(folder, "**", p), recursive=True))
        if hit:
            return hit[0]
    return ""


def read_table(path: str):
    """A Harmac export, without its second row of labels or its export
    column."""
    import pandas as pd
    if path.lower().endswith(".csv"):
        frame = pd.read_csv(path, header=0, skiprows=[1], low_memory=False)
    else:
        frame = pd.read_excel(path, header=0, skiprows=[1])
    return frame.loc[:, ~frame.columns.astype(str).str.startswith("[#")]


def custom(name: str, value, kind: str = "STRING",
           group: str = "HARP") -> dict | None:
    """One custom field, or None for an empty value."""
    v = text(value)
    if not v:
        return None
    return {"field_name": name, "field_value": v, "field_type": kind,
            "field_group": group}


def customs(*fields, group: str = "") -> list:
    out = [dict(f) for f in fields if f]
    if group:
        for f in out:
            f["field_group"] = group
    return out


def sce_row(sce_id, source, sce_type, name, geom=None, country="",
            province="", district="", fields=None, added="") -> dict:
    row = {"sce_id": sce_id, "sce_source": source, "sce_type": sce_type,
           "commodity": COMMODITY, "name": name or None,
           "geom": geom_key(geom) if geom else None,
           "country": country or None, "province": province or None,
           "district": district or None,
           "custom_fields": fields or [],
           "created_by": WRITER, "created_at": added}
    return row


def own_key(*parts) -> str:
    """A key for one of the mill's own entities."""
    return ":".join(["HARMAC"] + [str(p).replace(" ", "") for p in parts
                                  if str(p)])


def slug(value: str) -> str:
    keep = [c.upper() if c.isalnum() else " " for c in str(value)]
    return "-".join("".join(keep).split())[:60]


# ── harvest areas ──────────────────────────────────────────────────────────

def load_library(library: str, months: list, log=print) -> list:
    """Every harvest feature on the shelf for the months, with its month."""
    out = []
    for month in months:
        path = os.path.join(library, month, "harvest-{}.geojson".format(month))
        if not os.path.isfile(path):
            log("  {}: no library month at {}".format(month, path))
            continue
        with open(path, encoding="utf-8") as fh:
            feats = json.load(fh).get("features") or []
        for n, f in enumerate(feats):
            if not f.get("geometry"):
                continue
            out.append({"month": month, "n": n, "feature": f,
                        "props": f.get("properties") or {},
                        "gkey": geom_key(f.get("geometry"))})
        log("  {}  {:,} harvest feature(s)".format(month, len(feats)))
    return out


def _same_block(a: dict, b: dict, shapes: dict) -> bool:
    """The test the lot packages use for a block the months cleaned
    differently: same place and tier, within 5% on area, 95% overlapping."""
    pa, pb = a["props"], b["props"]
    if pa.get("harp_tier") != pb.get("harp_tier"):
        return False
    ka, kb = number(pa.get("Area"), 0.0), number(pb.get("Area"), 0.0)
    if not ka or not kb or abs(ka - kb) / max(ka, kb) > 0.05:
        return False
    sa, sb = shapes.get(a["gkey"]), shapes.get(b["gkey"])
    if sa is None or sb is None:
        return False
    smaller = min(sa.area, sb.area)
    if not smaller or not sa.intersects(sb):
        return False
    return sa.intersection(sb).area / smaller >= 0.95


def build_entities(items: list, log=print, known: dict | None = None) -> tuple:
    """One entity per piece of ground. Returns (entities, changes).

    `entities` is {sce_id: {"members": [item, ...]}}, and every item gains
    `sce_id`. Exact geometry first, then blocks the months cleaned
    differently, joined with a union-find so the result does not depend on
    the order the months were read in.

    `known` is the id each outline was exported under before ({geometry
    hash: sce_id}, `load_ids`). Ground whose outline was exported before
    keeps that id, whatever its place is called now: a rerun that takes one
    area out renumbers the repeated place names after it ("EU4371-0003"
    becomes "-0002"), and October's rerun would have sent 339 identical
    areas to TraceMark again as new ones.
    """
    known = known or {}
    try:
        from shapely.geometry import shape
    except ImportError:
        shape = None
        log("  shapely is not installed: only identical geometry is merged")

    # 1. Identical geometry is the same ground.
    by_geom: dict = {}
    for it in items:
        by_geom.setdefault(it["gkey"], []).append(it)

    parent = {g: g for g in by_geom}

    def root(g):
        while parent[g] != g:
            parent[g] = parent[parent[g]]
            g = parent[g]
        return g

    # 2. The same block cleaned differently, within one production place.
    if shape is not None:
        by_place: dict = {}
        for g, its in by_geom.items():
            place = text(its[0]["props"].get("ProductionPlace"))
            kind = its[0]["feature"]["geometry"].get("type")
            if place and kind in ("Polygon", "MultiPolygon"):
                by_place.setdefault(place, []).append(g)
        shapes = {}
        for place, gs in by_place.items():
            if len(gs) < 2:
                continue
            for g in gs:
                try:
                    shapes[g] = shape(by_geom[g][0]["feature"]["geometry"])
                except Exception:                           # noqa: BLE001
                    pass
            for i, a in enumerate(gs):
                for b in gs[i + 1:]:
                    if root(a) == root(b):
                        continue
                    if _same_block(by_geom[a][0], by_geom[b][0], shapes):
                        parent[root(b)] = root(a)

    groups: dict = {}
    for g in by_geom:
        groups.setdefault(root(g), []).extend(by_geom[g])

    entities, changes, taken = {}, [], set()
    for members in groups.values():
        members.sort(key=lambda it: (it["month"], it["n"]))
        first, last = members[0], members[-1]
        place = text(first["props"].get("ProductionPlace")) or "AREA"
        # The id this ground was exported under before, if any outline of it
        # was. Otherwise the place name it was first seen under and a hash of
        # the outline it was first seen with: stable, since rebuilding from
        # the same library reproduces it and a later month cannot change
        # what was seen first.
        before = [known[geom_hash(it["gkey"])] for it in members
                  if geom_hash(it["gkey"]) in known]
        before = [b for b in before if b not in taken]
        sce_id = before[0] if before else "{}~{}".format(
            place, short_hash(first["gkey"]))
        while sce_id in taken:                      # a hash collision only
            sce_id += "x"
        taken.add(sce_id)
        for it in members:
            it["sce_id"] = sce_id
        entities[sce_id] = {"members": members, "latest": last}
        outlines = {it["gkey"] for it in members}
        if len(outlines) > 1:
            seen = []
            for it in members:
                if not seen or seen[-1][1] != it["gkey"]:
                    seen.append((it["month"], it["gkey"],
                                 text(it["props"].get("Area"))))
            changes.append({
                "sce_id": sce_id, "outlines": len(outlines),
                "history": [{"month": m, "area_ha": a} for m, _g, a in seen],
                "kept": last["month"]})
    return entities, changes


def display_circle(geom: dict, area_ha) -> str | None:
    """A point's display polygon: a circle round it of the area it states.

    TraceMark draws `display_geom` on its maps, and a point with no polygon
    beside it shows as a pin with no extent. The circle is for display only
    and never replaces `geom`. Null for anything that is not a point, as the
    column's description asks. 64 segments, counter-clockwise, closed exactly.
    """
    if (geom or {}).get("type") != "Point":
        return None
    try:
        ha = float(area_ha)
    except (TypeError, ValueError):
        return None
    if ha <= 0:
        return None
    lon, lat = geom["coordinates"][0], geom["coordinates"][1]
    radius = math.sqrt(ha * 10_000.0 / math.pi)
    dlat = radius / 111_320.0
    dlon = radius / (111_320.0 * max(0.05, math.cos(math.radians(lat))))
    ring = [[round(lon + dlon * math.cos(2 * math.pi * i / 64), 7),
             round(lat + dlat * math.sin(2 * math.pi * i / 64), 7)]
            for i in range(64)]
    ring.append(ring[0])
    return json.dumps({"type": "Polygon", "coordinates": [ring]},
                      separators=(",", ":"))


PROVINCE_CODE = {
    "BRITISH COLUMBIA": "BC", "ALBERTA": "AB", "WASHINGTON": "WA",
    "OREGON": "OR", "CALIFORNIA": "CA", "ALASKA": "AK", "IDAHO": "ID",
    "MONTANA": "MT",
}


def regions_for_tracemark(rows: list) -> int:
    """Country, province and district as TraceMark wants them.

    Left empty on anything with geometry: TraceMark fills all three during
    ingestion by matching the shape against its districts dataset, which is
    consistent where ours was not ("BC" beside "BRITISH COLUMBIA"; a permit
    name standing in for a district). Paul Merenda's request, 23 October.
    An entity with no geometry gives the match nothing to work from, so it
    keeps a standardised value - a two-letter province, and no district.

    The export only. The library keeps every field it had.
    """
    blanked = 0
    for r in rows:
        if r.get("geom"):
            if r.get("country") or r.get("province") or r.get("district"):
                blanked += 1
            r["country"] = r["province"] = r["district"] = None
        else:
            prov = text(r.get("province")).upper()
            r["province"] = PROVINCE_CODE.get(prov, prov) or None
            r["district"] = None
    return blanked


def supplier_linkages(rows: list, entities: dict, supplier_ids: set) -> dict:
    """Each harvest area linked to every supplier that can deliver it.

    TraceMark's linkages are a network diagram, not traceability: "there is,
    or was, some supply relationship between these two nodes" (Paul Merenda).
    So the link is every supplier whose deliveries reach the area in any month
    - the same suppliers whose inbound batches list it - with no volume, since
    none is known per area. Written on the harvest area, pointing downstream to
    the supplier, as `linkages`. A supplier with no entity of its own is left
    out rather than linked to nothing, and counted.
    """
    linked, missing = 0, set()
    for r in rows:
        if r.get("sce_type") != HARVEST_AREA:
            continue
        ent = entities.get(r["sce_id"]) or {}
        sups = set()
        for it in ent.get("members") or []:
            sups.update(suppliers_of(it["props"]))
        missing |= sups - supplier_ids
        r["linkages"] = [{"dest_type": SUPPLY_SOURCE, "dest_source": s,
                          "dest_id": s} for s in sorted(sups & supplier_ids)]
        linked += bool(r["linkages"])
    return {"harvest_areas_linked": linked,
            "suppliers_without_entity": sorted(missing)}


def harvest_area_rows(entities: dict, added: str) -> list:
    rows = []
    for sce_id, ent in sorted(entities.items()):
        last = ent["latest"]
        p = last["props"]
        months = sorted({it["month"] for it in ent["members"]})
        geom = last["feature"]["geometry"]
        fields = customs(
            custom("production_place", p.get("ProductionPlace")),
            custom("precision_tier", p.get("harp_tier")),
            custom("traceability", p.get("harp_traceability")),
            custom("geometry_kind", p.get("harp_geometry_kind")),
            custom("method", p.get("harp_method")),
            custom("evidence", p.get("harp_evidence")),
            custom("source_system", p.get("harp_source_system")),
            custom("timber_mark", p.get("harp_timber_mark")),
            custom("source_id", p.get("harp_source_id")),
            custom("producer_name", p.get("ProducerName")),
            custom("area_ha", p.get("Area"), "NUMERIC"),
            custom("harvest_start", iso_date(p.get("HarvestStartDate")),
                   "DATE"),
            custom("harvest_end", iso_date(p.get("HarvestEndDate")), "DATE"),
            custom("harvest_date_basis", p.get("harp_harvest_basis")),
            custom("species", p.get("harp_species")),
            custom("species_dominant", p.get("harp_species_dominant")),
            custom("species_basis", p.get("harp_species_basis")),
            custom("pulp_group_dominant", p.get("harp_pulp_group_dominant")),
            custom("estimated_values", p.get("harp_estimated")),
            custom("is_envelope", p.get("harp_is_envelope")),
            custom("data_note", p.get("harp_data_note")),
            custom("eudr_sub_type", "Lat_long" if geom.get("type") == "Point"
                   else "parcel"),
            custom("first_seen", months[0]),
            custom("last_seen", months[-1]),
            custom("months_seen", "; ".join(months)))
        rows.append(sce_row(
            sce_id, HARP_SOURCE, HARVEST_AREA,
            text(p.get("ProductionPlace")) or sce_id, geom,
            text(p.get("ProducerCountry")), text(p.get("harp_jurisdiction")),
            text(p.get("harp_district")) or text(p.get("harp_key_name")),
            fields, added))
        circle = display_circle(geom, p.get("Area"))
        if circle:
            rows[-1]["display_geom"] = circle
    return rows


# ── the mill's own entities, suppliers and destinations ────────────────────

def supply_source_rows(intake: str, months: list, added: str) -> list:
    """One entity per supplier, from the client's own source register."""
    seen: dict = {}
    for month in months:
        path = find(os.path.join(intake, month), "SOURCE.xlsx")
        if not path:
            continue
        for _, r in read_table(path).iterrows():
            sup = text(r.get("SUPPID")).upper()
            if not sup:
                continue
            got = seen.setdefault(sup, {"name": text(r.get("NAME")) or sup,
                                        "state": text(r.get("STATEID")),
                                        "sources": set(), "months": set(),
                                        "row": r})
            if text(r.get("SOURCEID")):
                got["sources"].add(text(r.get("SOURCEID")))
            got["months"].add(month)
    rows = []
    for sup, got in sorted(seen.items()):
        r, state = got["row"], got["state"].upper()
        lat, lon = number(r.get("LATITUDE")), number(r.get("LONGITUDE"))
        geom = {"type": "Point", "coordinates": [lon, lat]} \
            if lat is not None and lon is not None \
            and -90 <= lat <= 90 and -180 <= lon <= 180 else None
        months = sorted(got["months"])
        rows.append(sce_row(
            sup, sup, SUPPLY_SOURCE, got["name"], geom,
            COUNTRY_OF_STATE.get(state[:2], ""), state, "",
            customs(custom("source_ids", "; ".join(sorted(got["sources"]))),
                    custom("origin_type", r.get("ORIGIN_TYPE")),
                    custom("product_type", r.get("PRODUCT_TYPE")),
                    custom("delivery_type", r.get("DELIVERY_TYPE")),
                    custom("source_type", r.get("SOURCE_TYPE")),
                    custom("operating_region", r.get("Operating_Region")),
                    custom("tenure", r.get("TENURE")),
                    custom("first_seen", months[0]),
                    custom("last_seen", months[-1]), group="Harmac"),
            added))
    return rows


def pile_of(species: str) -> str:
    code = str(species or "").strip().upper()
    if code in PILE_OF_SPECIES:
        return PILE_OF_SPECIES[code]
    try:
        from harp import pulp_groups
        return PILE_OF_FURNISH.get(
            pulp_groups.of_code(code, pulp_groups.load()) or "", "")
    except Exception:                                   # noqa: BLE001
        return ""


def pile_deliveries(intake: str, months: list) -> tuple:
    """Which pile each supplier's loads were tipped on, month by month.

    Returns ({pile: species names seen}, {(supplier, month): {pile}}). A
    load's pile is its species; the delivery record says which supplier
    brought it and when.
    """
    piles: dict = {}
    fed: dict = {}
    for month in months:
        path = find(os.path.join(intake, month), "*Load_Delivery*")
        if not path or not path.lower().endswith((".xlsx", ".csv")):
            continue
        for _, r in read_table(path).iterrows():
            pile = pile_of(text(r.get("SPECIESID")))
            if not pile:
                continue
            piles.setdefault(pile, set()).add(
                text(r.get("SP_NAME")) or text(r.get("SPECIESID")))
            sup = text(r.get("SUPPID")).upper()
            if sup:
                fed.setdefault((sup, month), set()).add(pile)
    return piles, fed


def chip_pile_rows(piles: dict, added: str) -> list:
    """The chip piles the months' loads were tipped on."""
    return [sce_row(own_key("PILE", p), FIRST_PARTY, CHIP_PILE, p, None,
                    MILL_COUNTRY, "BC", "",
                    customs(custom("species_seen",
                                   "; ".join(sorted(x for x in s if x)))),
                    added)
            for p, s in sorted(piles.items())]


def pile_linkages(rows: list, entities: dict, fed: dict) -> dict:
    """Suppliers and harvest areas linked to the chip piles they fed.

    A supplier links to every pile its loads were tipped on, in any month of
    the export. A harvest area links to the piles its supplier-months fed:
    the same footing as the inbound batch that lists it, so a supplier
    delivering two species in a month links its areas that month to both.
    Appended to whatever linkages a row already has. No volume.
    """
    def link(pile):
        return {"dest_type": CHIP_PILE, "dest_source": FIRST_PARTY,
                "dest_id": own_key("PILE", pile)}

    by_supplier: dict = {}
    for (sup, _month), got in fed.items():
        by_supplier.setdefault(sup, set()).update(got)
    areas = suppliers = 0
    for r in rows:
        piles = set()
        if r.get("sce_type") == SUPPLY_SOURCE:
            piles = by_supplier.get(r["sce_id"], set())
            suppliers += bool(piles)
        elif r.get("sce_type") == HARVEST_AREA:
            for it in (entities.get(r["sce_id"]) or {}).get("members") or []:
                for sup in suppliers_of(it["props"]):
                    piles |= fed.get((sup, it["month"]), set())
            areas += bool(piles)
        if piles:
            r["linkages"] = (r.get("linkages") or []) + [
                link(p) for p in sorted(piles)]
    return {"harvest_areas_linked": areas, "suppliers_linked": suppliers}


BALE_ALL = "Baled storage"


def bale_key(house: str = "") -> str:
    return own_key("BALE", slug(house)) if house else \
        own_key("BALE", "BaledStorage")


def family(lot: str) -> str:
    """The consignee a lot belongs to: Harmac number lots by customer."""
    head = str(lot or "").strip().upper().rsplit("-", 1)[0]
    return head or "UNKNOWN"


def country_of_address(address: str) -> str:
    """ISO country from a ship-to address, by its country line."""
    parts = [p.strip().upper().rstrip(".") for p in str(address).split(",")
             if p.strip()]
    for part in reversed(parts):
        if part in COUNTRY_OF_NAME:
            return COUNTRY_OF_NAME[part]
        for name, code in COUNTRY_OF_NAME.items():
            if part.startswith(name + " ") or part.endswith(" " + name):
                return code
    return ""


def read_advices(folder: str, log=print) -> list:
    """Every shipment advice under a folder, read once."""
    from harp import shipment_advice
    out, seen = [], set()
    for path in sorted(glob.glob(os.path.join(folder, "**", "*.pdf"),
                                 recursive=True)):
        try:
            if not shipment_advice.looks_like(path):
                continue
            got = shipment_advice.read(path, log=lambda *_a: None)
        except Exception as exc:                        # noqa: BLE001
            log("  could not read {}: {}".format(os.path.basename(path),
                                                 str(exc)[:50]))
            continue
        key = (got.get("lot"), got.get("order_no"))
        if not got.get("lot") or key in seen:
            continue
        seen.add(key)
        out.append(got)
    return out


def destinations(advices: list) -> dict:
    """One destination per consignee, from the cleanest advices.

    Typed advices before scans; among those, the name most of them give;
    among those, the earliest shipped. Not the longest: October's two new
    Hankuk scans read the consignee as "HANKUK PAPER MEG. CO., LTD.", a
    character longer than the "MFG," the earlier scans gave, and the longest
    won - renaming the destination and changing HANK-100 and HANK-101, which
    had already been sent, so both were held. A new advice should not
    rewrite where an old shipment went.
    """
    groups: dict = {}
    for got in advices:
        dest = text(got.get("ship_to")) or text(got.get("customer"))
        if dest:
            groups.setdefault(family(got.get("lot")), []).append(
                (not got.get("scanned"),
                 iso_date(got.get("ship_date")) or
                 iso_date(got.get("order_date")) or "9999", dest))
    out = {}
    for fam, g in groups.items():
        best = max(typed for typed, _d, _n in g)
        pool = [(d, n) for typed, d, n in g if typed == best]
        votes = Counter(" ".join(n.upper().split()) for _d, n in pool)
        top = max(votes.values())
        name = min((d, n) for d, n in pool
                   if votes[" ".join(n.upper().split())] == top)[1]
        out[fam] = {"name": name, "key": own_key("DEST", fam),
                    "country": country_of_address(name),
                    "from_scan": not best}
    return out


def destination_rows(dest: dict, added: str) -> list:
    return [sce_row(d["key"], FIRST_PARTY, PORT_DISCHARGE, d["name"], None,
                    d["country"], "", "",
                    customs(custom("consignee_code", fam),
                            custom("read_from_scan",
                                   "yes" if d["from_scan"] else "no")),
                    added)
            for fam, d in sorted(dest.items())]


# ── batches ────────────────────────────────────────────────────────────────

def inbound_key(supplier: str, month: str, carried: bool = False) -> str:
    return "{}:{}{}".format(supplier, month, ":P1" if carried else "")


def inbound_batches(items: list) -> dict:
    """{(supplier, batch_id): set(sce_id)} for every supplier-month.

    A full batch for each supplier in each month, and a P1 batch holding the
    log-arrival and declared areas alone, for lots reaching back into it.
    """
    out: dict = {}
    for it in items:
        tier = it["props"].get("harp_tier")
        for sup in suppliers_of(it["props"]):
            out.setdefault((sup, inbound_key(sup, it["month"])),
                           set()).add(it["sce_id"])
            if tier in CARRIED_TIERS:
                out.setdefault((sup, inbound_key(sup, it["month"], True)),
                               set()).add(it["sce_id"])
    return out


def lot_dispositions(path: str, month: str = "") -> dict:
    """Lot id to the mill order it was made against, from the lot list."""
    import pandas as pd
    from harp import lots as L
    try:
        frame = pd.read_excel(path, sheet_name=L.lot_sheet(path, month))
    except Exception:                                   # noqa: BLE001
        return {}
    out: dict = {}
    for _, r in frame.iterrows():
        lot, dispo = text(r.get("Lot ID")), text(r.get("In Dispo"))
        if lot and dispo:
            out.setdefault(lot, set()).add(dispo)
    return out


def months_before(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7]) - n
    while m < 1:
        y, m = y - 1, m + 12
    return "{:04d}-{:02d}".format(y, m)


def lot_keys(runs: list, batches: dict, exported: set) -> tuple:
    """The inbound batches one lot names, and suppliers with none to name.

    `runs` is [(suppliers, months walked)] - one per run of the lot. A month
    a run walked is named in full; a month up to LAG_MONTHS behind it by its
    P1 batch alone, the lot packages' rule. A month reached in full by one
    run and only behind another is named in full.
    """
    keys, missing = set(), set()
    for suppliers, walked in runs:
        span = set(walked) | {months_before(m, k) for m in walked
                              for k in range(1, LAG_MONTHS + 1)}
        for m in sorted(span & set(exported)):
            back = m not in walked
            for sup in suppliers:
                key = (sup, inbound_key(sup, m, back))
                if key in batches:
                    keys.add(key)
                elif not back:
                    missing.add(sup)
    keys = {k for k in keys if not (k[1].endswith(":P1")
                                    and (k[0], k[1][:-3]) in keys)}
    return keys, missing


def outbound_batches(intake: str, months: list, batches: dict,
                     log=print) -> tuple:
    """One outbound batch per lot. Returns (lots, report).

    The lot id with the month of the lot list it came from, because Harmac
    reuse lot ids: TIANH-110 is a February lot and a different May lot.
    """
    from harp import lots as L

    f = dict(L.DEFAULT_FACTORS)
    exported = set(months)
    lots, report = [], {"lots": 0, "short": [], "unreached": [],
                        "suppliers_without_areas": {}}
    for month in months:
        path = find(os.path.join(intake, month), "*Lot List*")
        if not path:
            log("  {}: no lot list".format(month))
            continue
        the_lots = L.read_lots(path, log=lambda *_a: None, month=month)
        dispo = lot_dispositions(path, month)
        deliveries = L.read_intake(intake, until=month,
                                   log=lambda *_a: None, f=f)
        walks = [L.walk(lot, deliveries, f, log=None) for lot in the_lots]
        n = 0
        for runs in L._by_lot(walks):
            lot = runs[0].lot
            keys, missing = lot_keys(
                [({str(k).strip().upper() for k in b.suppliers},
                  set(b.months)) for b in runs], batches, exported)
            batch_id = "{}:{}".format(lot.lot_id, month)
            entry = {
                "batch_id": batch_id, "lot": lot.lot_id, "month": month,
                "start": min(str(b.lot.earliest)[:10] for b in runs),
                "end": max(str(b.lot.latest)[:10] for b in runs),
                "grade": lot.spec_name, "customer": lot.customer,
                "dispositions": sorted(dispo.get(lot.lot_id, set())),
                "keys": sorted(keys),
                "short": any(not b.satisfied for b in runs)}
            for sup in missing:
                report["suppliers_without_areas"].setdefault(
                    sup, set()).add(batch_id)
            if not keys:
                report["unreached"].append(batch_id)
                continue
            if entry["short"]:
                report["short"].append(batch_id)
            lots.append(entry)
            n += 1
        report["lots"] += n
        log("  {}  {} lot(s)".format(month, n))
    report["suppliers_without_areas"] = {
        k: sorted(v) for k, v in sorted(
            report["suppliers_without_areas"].items())}
    return lots, report


def batch_rows(batches: dict, lots: list, supplier_names: dict,
               added: str) -> list:
    rows = []
    used = {k for lot in lots for k in lot["keys"]}
    for (sup, bid), sces in sorted(batches.items()):
        if (sup, bid) not in used:
            continue
        month = bid.split(":")[1]
        start, end = month_bounds(month)
        rows.append({
            "batch_id": bid, "supplier_code": sup,
            "start_date": start, "end_date": end,
            "commodity_codes": [COMMODITY],
            "item_code": "chips",
            "from_description": supplier_names.get(sup, sup),
            "sces": [{"source": HARP_SOURCE, "type": HARVEST_AREA, "id": s}
                     for s in sorted(sces)],
            "production_batch_keys": [],
            "created_at": added, "created_by": WRITER})
    for lot in lots:
        rows.append({
            "batch_id": lot["batch_id"], "supplier_code": FIRST_PARTY,
            "start_date": lot["start"], "end_date": lot["end"],
            "commodity_codes": [COMMODITY],
            "item_code": lot["grade"] or None,
            "from_description": MILL,
            "sces": [],
            "production_batch_keys": [{"batch_id": bid, "supplier_code": sup}
                                      for sup, bid in lot["keys"]],
            "created_at": added, "created_by": WRITER})
    return rows


# ── shipments ──────────────────────────────────────────────────────────────

def shipment_rows(advices: list, lots: list, dest: dict, added: str) -> tuple:
    """One transaction line per advice, naming the lot it carried."""
    by_lot: dict = {}
    for lot in lots:
        by_lot.setdefault(lot["lot"], []).append(lot)
    rows, unmatched = [], []
    for got in advices:
        lot_id = text(got.get("lot"))
        order = text(got.get("order_no"))
        ship = iso_date(got.get("ship_date")) or \
            iso_date(got.get("invoice_date")) or iso_date(got.get("order_date"))
        cands = by_lot.get(lot_id, [])
        # The lot made against this order; otherwise the last one finished
        # before it shipped.
        pick = [c for c in cands if order and order in c["dispositions"]]
        if not pick:
            pick = sorted((c for c in cands if not ship or c["end"] <= ship),
                          key=lambda c: c["end"])[-1:]
        if not pick:
            unmatched.append({"lot": lot_id, "order": order, "ship": ship})
            continue
        lot = pick[0]
        d = dest.get(family(lot_id)) or {}
        admt = number(got.get("admt"))
        # The lot list's grade, which is typed; the advice's is often a scan.
        grade = lot["grade"] or text(got.get("pulp_spec"))
        house = text(got.get("warehouse"))
        months = sorted({lot["start"][:7], lot["end"][:7]})
        rows.append({
            "transaction_header": order or "SHP-{}".format(lot["batch_id"]),
            "transaction_version": 1,
            "transaction_line_count": 1,
            "transaction_line": "01",
            "shipment_date": ship or lot["end"],
            "from_country_code": MILL_COUNTRY,
            "from_description": MILL,
            "from_sce_source": FIRST_PARTY,
            "from_sce_type": BALED_STORAGE,
            "from_sce_id": bale_key(house),
            "to_country_code": d.get("country", ""),
            "to_description": d.get("name") or text(got.get("ship_to")) or None,
            "to_sce_source": FIRST_PARTY,
            "to_sce_type": PORT_DISCHARGE,
            "to_sce_id": d.get("key") or None,
            "eudr_operator": OPERATOR,
            "commodity_codes": [COMMODITY],
            "hs_code": HS_PULP,
            "item_code": grade or None,
            "item_description": "pulp, {}".format(grade) if grade else "pulp",
            "item_weight": round(admt * 1000, 3) if admt else 0,
            "item_unit_of_measure": "KG",
            "production_period_codes": months,
            "production_batch_keys": [{"batch_id": lot["batch_id"],
                                       "supplier_code": FIRST_PARTY}],
            "end_user_po": text(got.get("customer_po")) or None,
            "lot_number": lot_id,
            "production_date": lot["end"],
            "ship_to": family(lot_id),
            "ship_to_name": d.get("name") or None,
            "sold_to_name": text(got.get("customer")) or None,
            "carrier_name": text(got.get("voyage_code")) or None,
            "additional_reference": text(got.get("voyage_no")) or None,
            "created_at": added, "created_by": WRITER})
    return rows, unmatched


# ── checks ─────────────────────────────────────────────────────────────────

def check_rows(table: str, rows: list) -> list:
    problems = []
    for i, row in enumerate(rows):
        for p in tms.check(table, row):
            problems.append("{} row {}: {}".format(table, i + 1, p))
    return problems


def check_references(sce: list, batches: list, txns: list) -> list:
    """Every key a row names has a row of its own."""
    known_sce = {(r["sce_source"], r["sce_type"], r["sce_id"]) for r in sce}
    known_batch = {(r["supplier_code"], r["batch_id"]) for r in batches}
    out = []
    for r in batches:
        for s in r["sces"]:
            if (s["source"], s["type"], s["id"]) not in known_sce:
                out.append("batch {} names entity {} with no row".format(
                    r["batch_id"], s["id"]))
        for k in r["production_batch_keys"]:
            if (k["supplier_code"], k["batch_id"]) not in known_batch:
                out.append("batch {} names batch {} with no row".format(
                    r["batch_id"], k["batch_id"]))
    for r in txns:
        for side in ("from", "to"):
            sid = r.get(side + "_sce_id")
            if sid and (r.get(side + "_sce_source"), r.get(side + "_sce_type"),
                        sid) not in known_sce:
                out.append("transaction {} {} entity {} has no row".format(
                    r["transaction_header"], side, sid))
        for k in r["production_batch_keys"]:
            if (k["supplier_code"], k["batch_id"]) not in known_batch:
                out.append("transaction {} names batch {} with no row".format(
                    r["transaction_header"], k["batch_id"]))
    return out


def write_jsonl(path: str, rows: list) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


# ── the run ────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("month", nargs="+",
                    help="months to export: 2026-08, or 2026-01..2026-09")
    ap.add_argument("--intake", default="data/intake/monthly")
    ap.add_argument("--library", default="harp-library")
    ap.add_argument("--advices", default="",
                    help="folder of shipment advices, searched recursively. "
                         "Default: the intake folder, where the drops put them")
    ap.add_argument("--out", default="data/outbox/tracemark")
    ap.add_argument("--ids", default=IDS,
                    help="the record of the id each outline was exported "
                         "under (default %(default)s)")
    args = ap.parse_args(argv)

    added = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    months = months_wanted(args.month)
    os.makedirs(args.out, exist_ok=True)
    print("exporting {} month(s): {}".format(len(months), ", ".join(months)))

    print("\nharvest areas")
    items = load_library(args.library, months)
    known = load_ids(args.ids)
    if not known:
        print("  no record of earlier ids ({}) - ids are built from the "
              "library, and recorded".format(args.ids))
    entities, changes = build_entities(items, known=known)
    print("  {:,} feature(s) are {:,} piece(s) of ground; {} changed outline "
          "between months".format(len(items), len(entities), len(changes)))

    batches = inbound_batches(items)
    print("\nlots")
    lots, lot_report = outbound_batches(args.intake, months, batches)

    sce = harvest_area_rows(entities, added)
    suppliers = supply_source_rows(args.intake, months, added)
    sce += suppliers
    piles, fed = pile_deliveries(args.intake, months)
    sce += chip_pile_rows(piles, added)
    sce.append(sce_row(bale_key(""), FIRST_PARTY, BALED_STORAGE, BALE_ALL,
                       None, MILL_COUNTRY, "BC", "",
                       customs(custom("note", "warehouse not recorded")),
                       added))

    advices = read_advices(args.advices or args.intake)
    if not advices:
        print("\nWARNING: no shipment advices found under {} - no shipments, "
              "ports or warehouses will be written".format(
                  args.advices or args.intake))
    dest = destinations(advices)
    sce += destination_rows(dest, added)
    for got in advices:
        house = text(got.get("warehouse"))
        if house and bale_key(house) not in {r["sce_id"] for r in sce}:
            sce.append(sce_row(bale_key(house), FIRST_PARTY, BALED_STORAGE,
                               house, None, MILL_COUNTRY, "BC", "", [], added))

    names = {r["sce_id"]: r["name"] for r in suppliers}
    links = supplier_linkages(sce, entities, {r["sce_id"] for r in suppliers})
    pile_links = pile_linkages(sce, entities, fed)
    blanked = regions_for_tracemark(sce)
    print("\nlinkages: {:,} harvest area(s) linked to their suppliers".format(
        links["harvest_areas_linked"]))
    if links["suppliers_without_entity"]:
        print("  no supplier entity for: {}".format(
            ", ".join(links["suppliers_without_entity"])))
    print("  {:,} harvest area(s) and {:,} supplier(s) linked to the chip piles "
          "they fed".format(pile_links["harvest_areas_linked"],
                            pile_links["suppliers_linked"]))
    print("regions: left for TraceMark's geo match on {:,} row(s) with "
          "geometry".format(blanked))
    pb = batch_rows(batches, lots, names, added)
    txns, unmatched = shipment_rows(advices, lots, dest, added)

    problems = (check_rows("sce_base", sce) + check_rows("production_batch", pb)
                + check_rows("transaction", txns)
                + check_references(sce, pb, txns))

    write_jsonl(os.path.join(args.out, "sce_base.jsonl"), sce)
    write_jsonl(os.path.join(args.out, "production_batch.jsonl"), pb)
    write_jsonl(os.path.join(args.out, "transaction.jsonl"), txns)

    by_type: dict = {}
    for r in sce:
        by_type[r["sce_type"]] = by_type.get(r["sce_type"], 0) + 1
    inbound = sum(1 for r in pb if r["supplier_code"] != FIRST_PARTY)
    report = {
        "written": added, "months": months,
        "sce_base": by_type,
        "production_batch": {"inbound": inbound, "outbound": len(pb) - inbound},
        "transaction": {"shipments": len(txns)},
        "harvest_features_read": len(items),
        "linkages": dict(links, chip_piles=pile_links),
        "outline_changes": changes,
        "lots": lot_report,
        "shipments_not_matched_to_a_lot": unmatched,
        "destinations_without_country": sorted(
            k for k, d in dest.items() if not d["country"]),
        "problems": problems,
    }
    with open(os.path.join(args.out, "export_report.json"), "w",
              encoding="utf-8") as fh:
        json.dump(report, fh, indent=1, ensure_ascii=False, default=list)

    print("\n" + "-" * 66)
    print("sce_base          {:>8,}".format(len(sce)))
    for t, n in sorted(by_type.items()):
        print("  {:<16}{:>8,}".format(t, n))
    print("production_batch  {:>8,}  ({:,} inbound, {:,} lots)".format(
        len(pb), inbound, len(pb) - inbound))
    print("transaction       {:>8,}  shipments".format(len(txns)))
    if not txns:
        print("  NONE - check where the shipment advices are (--advices)")
    if lot_report["short"]:
        # Written, and flagged: the lot's package says how far it got.
        print("  SHORT: {} lot(s) whose deliveries do not cover 200% - "
              "written, and flagged short in their packages:".format(
                  len(lot_report["short"])))
        for bid in lot_report["short"]:
            print("    " + bid)
    if lot_report["unreached"]:
        print("  {} lot(s) reached no harvest area and were not "
              "written".format(len(lot_report["unreached"])))
    if unmatched:
        print("  {} advice(s) matched no lot".format(len(unmatched)))
    print("\n{}".format("{} problem(s) - see export_report.json".format(
        len(problems)) if problems else
        "every row fits its table, and every key it names has a row"))
    print("written to {}".format(args.out))
    if not problems:
        n = save_ids(args.ids, known, entities)
        print("ids: {:,} outline(s) recorded, {:,} new ({})".format(
            len(known), n, args.ids))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
