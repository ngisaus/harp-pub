#!/usr/bin/env python3
"""Write a month of HARP output in TraceMark's own table shapes.

    python tools/tracemark_export.py 2026-01..2026-09 --intake <dir> \
        --library <dir> --advices <dir> --out <dir>

The tables, in the shapes the Drax deployment uses:

    sce_base.csv                  every entity in the export - identity and
                                  geometry, nine columns and no more
    sce_custom_<level>.csv        client-specific fields, one table per
                                  level; static levels at the top, harvest
                                  areas per month
    YYYY-MM/sce_linkages.csv      harvest area to supply source, with depth,
                                  tier, and the 200% cut as batch_id
    YYYY-MM/transaction_*.csv     deliveries and shipments at load grain;
                                  production batches, with their recipe, at
                                  lot grain

WHY THESE SHAPES AND NOT OURS
-----------------------------
An earlier version of this script invented five tables of its own. They held
the right information in the wrong containers. The Drax traceability data
model, appendices C and D, sets out what TraceMark actually reads, and the
point of standardising on it is that nobody has to translate.

Two corrections it forced:

`sce_type` is the ENTITY LEVEL, not the resolution tier. HarvestArea,
SupplySource, ChipPile, Digester, BaledStorage, PortDischarge. The
earlier version wrote CutBlock, Parcel, DeclaredArea and DetectedBlock into
it, which conflated what a thing IS with how well we know where it is. The
tier is a custom field.

`sce_base` is nine columns. Everything else - the tier, how the area was
linked to a supplier, how its dates were arrived at, which values were
estimated - goes in `sce_custom`, which exists for exactly that. Nothing is
lost at the boundary and nobody has to add columns to a shared table.

ACQUISITION IS A LINKAGE, NOT A TRANSACTION
-------------------------------------------
Harvest area to supply source is the one link in the chain that Harmac does
not record, because it happens between third parties upstream of the mill.
The traceability data model is explicit that it is "stored as a linkage
between entity levels, together with the supply chain depth and precision
tier achieved" rather than reconstructed as a commercial transaction. So it
is written to `sce_linkages` and not to `transaction`.

WHAT IS DERIVED, AND HOW IT IS MARKED
-------------------------------------
Harmac record no movement between a chip pile and a digester. The recipe -
which piles a lot drew on, and how much chip mass from each - is computed
from the lot's measured furnish and the mill's conversion factors, and is
written as lines 02 onward of the lot's Production transaction with
`workflow_code = derived-apportionment`. Line 01 is the product, from the
lot record, marked `mill-record`.

There is no chip silo level and no Charge transaction, and no separate
Reclaim transaction: see production_transactions and the note beside
DIGESTERS.

The plant has no coordinates; nobody has supplied one. A plant entity is
written with a name and an empty geometry, which is legal in the schema and
honest about what is missing.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MILL = "Harmac Pacific, Nanaimo"
MILL_COUNTRY = "CA"

# The entity levels, from the traceability data model section 3.1. The value
# written to sce_base.sce_type.
HARVEST_AREA = "HarvestArea"
SUPPLY_SOURCE = "SupplySource"
CHIP_PILE = "ChipPile"
DIGESTER = "Digester"
BALED_STORAGE = "BaledStorage"
PORT_DISCHARGE = "PortDischarge"

# Delivery species to the pile it is physically tipped on, for the four codes
# the delivery record normally carries. Read off a real month rather than
# guessed: a first attempt mapped Douglas fir as "DF" and left 1,144 of
# June's 2,492 loads with no pile, because the code the mill writes is "FI".
#
# The pile and the pulp group are different things and are kept apart. SPF
# has a pile of its own, but for the walkback it is fir: Michael's ruling of
# 21 September 2026, recorded in the decisions log, with cypress and yellow
# cedar to cedar and anything unlisted to fir, where the mill puts the mix.
# The group comes from harp.pulp_groups, the same table the walkback reads.
PILE_OF_SPECIES = {
    "FI": "DouglasFir",
    "HE": "HemBal",
    "CE": "WesternRedCedar",
    "SPF": "SPF",
}

# Pulp to chips, imported rather than restated so the exporter and the
# walkback cannot drift apart. `chips_required` is the function `harp/lots.py`
# uses to decide how much fibre a lot consumed; the exporter was apportioning
# the lot's own pulp weight instead, which understated every chip mass it
# wrote by about 40%.
from harp.lots import (DEFAULT_FACTORS, SPECIES, bdt_per_vu,       # noqa: E402
                       chips_required)
from harp.lots import Lot as _Lot                                 # noqa: E402

# Precision tier to the confidence band TraceMark carries. The tier itself
# goes to sce_custom; this is only the banding.
TIER_BAND = {"P1a": "HIGH", "P1b": "MEDIUM", "P1c": "HIGH", "P1d": "HIGH",
             "P2a": "MEDIUM", "P2b": "MEDIUM", "P3a": "LOW", "P3b": "LOW",
             "P4": "LOW"}

# How the harvest area reached the supplier, and how many parties sit between
# them. A declaration or a direct delivery is one hop; anything routed
# through a toll chipper is two, because the chipper bought the logs and sold
# the chips.
DEPTH_OF_BASIS = {"declared": 1, "own": 1, "delivered": 1,
                  "pool": 2, "routing": 2, "location": 2, "supplier": 2,
                  "unrouted": 2}


# ── reading ────────────────────────────────────────────────────────────────

def find(folder: str, *patterns) -> str:
    """The first file under folder matching any pattern."""
    for p in patterns:
        hit = sorted(glob.glob(os.path.join(folder, "**", p), recursive=True))
        if hit:
            return hit[0]
    return ""


def read_table(path: str, skip_label_row: bool = True):
    """A Harmac export as a dataframe.

    Their exports carry a second header row of human labels beneath the real
    one - SOURCE.xlsx reads "Source ID", "Supp ID" - and a leading column
    named for the export itself. Both are dropped.
    """
    import pandas as pd
    skip = [1] if skip_label_row else None
    if path.lower().endswith(".csv"):
        frame = pd.read_csv(path, header=0, skiprows=skip, low_memory=False)
    else:
        frame = pd.read_excel(path, header=0, skiprows=skip)
    return frame.loc[:, ~frame.columns.astype(str).str.startswith("[#")]


def text(value) -> str:
    """A value as a string, with pandas' absences as empty rather than 'nan'.

    pandas NaN is truthy, so `str(value or "")` writes the literal "nan" into
    a customer's record. It reached one.
    """
    if value is None:
        return ""
    s = str(value).strip()
    return "" if s.lower() in ("nan", "nat", "none") else s


def number(value, default: float = 0.0) -> float:
    """A value as a float, with pandas' absences as the default.

    `float(value or 0)` does not do this: pandas NaN is truthy, so it
    survives the `or` and then poisons every sum it touches. Three of June's
    four chip piles reported "nan BDT" that way. The same trap as `text`,
    one layer down.
    """
    try:
        f = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return default
    return default if f != f else f


DATE_FORMATS = (
    "%Y-%m-%d",                      # already ISO
    "%Y-%m-%d %H:%M:%S",             # a pandas Timestamp, stringified
    "%m/%d/%Y %H:%M",                # July's delivery record, read from CSV
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y",
    "%d-%b-%Y",                      # the shipment advices
    "%d/%m/%Y",
)


def iso_date(value) -> str:
    """One date, as YYYY-MM-DD, or an empty string.

    This exists because `str(value)[:10]` does not work and the way it fails
    depends on the file the value came from. An xlsx column arrives as a
    pandas Timestamp whose str() is "2026-08-02 00:00:00", and slicing ten
    characters off that happens to be right. The same column in a CSV
    arrives as the string "7/4/2026 14:32", and ten characters of that is
    "7/4/2026 1" - a NOT NULL field filled with nonsense.

    Harmac send the delivery record as xlsx in some months and CSV in
    others, so the slice was correct for August and September and wrong for
    every one of July's 3,047 delivery rows. The shipment advices use
    "17-Jul-2026", which sliced to "17-Jul-202" and lost the year.

    Parsed, not sliced. An unrecognised value returns empty rather than a
    guess, because a wrong date in a traceability record is worse than a
    missing one - a missing date gets rejected at ingestion, a wrong one
    gets published.
    """
    if value is None:
        return ""
    # datetime and pandas Timestamp both satisfy this, and date() is exact
    # where strftime on a string would be a reparse.
    got = getattr(value, "date", None)
    if callable(got):
        try:
            return got().isoformat()
        except (ValueError, TypeError):
            pass
    raw = str(value).strip()
    if not raw or raw.lower() in ("nan", "nat", "none"):
        return ""
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    # A trailing time in an unanticipated shape: try the date part alone.
    head = raw.split()[0]
    if head != raw:
        for fmt in DATE_FORMATS:
            try:
                return datetime.strptime(head, fmt).date().isoformat()
            except ValueError:
                continue
    return ""


def stamp(value) -> str:
    """A timestamp as `YYYY-MM-DD HH:MM:SS`, or empty."""
    if value is None or value != value:
        return ""
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except (AttributeError, ValueError):
        return ""


def suppliers_of(props: dict) -> list:
    """Every supplier this area could have been delivered through."""
    raw = props.get("harp_delivery_suppliers")
    if isinstance(raw, list):
        return [str(s).strip() for s in raw if str(s).strip()]
    try:
        return [str(s).strip() for s in json.loads(raw or "[]")
                if str(s).strip()]
    except Exception:
        return [s.strip() for s in str(raw or "").split(";") if s.strip()]


def write(path: str, rows: list, columns: list) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# ── sce_base ───────────────────────────────────────────────────────────────
#
# Nine columns. Appendix C.1.1. Identity and geometry, nothing else.

SCE_BASE = ["sce_id", "sce_source", "sce_type", "commodity", "geom", "name",
            "country", "province", "district"]


def base_row(sce_id, source, sce_type, geom, name, country="", province="",
             district="") -> dict:
    return {"sce_id": sce_id, "sce_source": source, "sce_type": sce_type,
            "commodity": "Timber", "geom": json.dumps(geom) if geom else "",
            "name": name, "country": country, "province": province,
            "district": district}


# The mill's own plant - piles, digesters, baled storage - and the discharge
# ports are static, so they are keyed without a month. One row then describes
# the entity for every month it appears in, and the master list IS the entity
# list rather than a stack of monthly copies of it.
#
# Harvest areas and supply sources keep their month, because what they are is
# month-specific: a harvest area is ground declared in a particular drop, and
# a supply source carries that month's delivery context.
MILL_KEY = "HARMAC"

# The register's STATEID is a province or state, not a country, and it was
# being truncated to two letters and written as the country - so a British
# Columbia supplier was country "BC" and a Californian one was "CA", which
# reads as Canada. The country is derived from the state instead.
COUNTRY_OF_STATE = {
    "BC": "CA", "AB": "CA", "SK": "CA", "MB": "CA", "ON": "CA", "QC": "CA",
    "YT": "CA", "NT": "CA",
    "WA": "US", "OR": "US", "CA": "US", "AK": "US", "ID": "US", "MT": "US",
}


def country_of(state: str) -> str:
    """ISO 3166 alpha-2 country for a register state, or empty."""
    return COUNTRY_OF_STATE.get(str(state or "").strip().upper()[:2], "")


def own_key(*parts) -> str:
    """A key for one of the mill's own entities, with no month in it."""
    return ":".join([MILL_KEY] + [str(p).replace(" ", "") for p in parts
                                  if str(p)])


def slug(value: str) -> str:
    """A destination reduced to something usable as a key.

    Collapses case, whitespace and punctuation, and nothing else. Two
    spellings of one consignee collapse together; two different consignees
    never do. Nothing here merges names on a judgement about who they are -
    that is the client's to confirm, and a wrong merge silently reassigns a
    shipment to the wrong customer.
    """
    keep = [c.upper() if c.isalnum() else " " for c in str(value)]
    return "-".join("".join(keep).split())[:60]


def point(lat, lon) -> dict | None:
    """A point, or None where there is no usable coordinate.

    None and not NaN. The register's latitude and longitude columns are empty
    on every row, pandas reads an empty cell as NaN, and `float(NaN)`
    succeeds - so all 756 supply sources were written as
    `{"type": "Point", "coordinates": [NaN, NaN]}`. NaN is not valid JSON
    and a GEOGRAPHY column rejects it. A missing coordinate is written as an
    empty geometry, which is what it is.
    """
    import math
    try:
        x, y = float(lon), float(lat)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    if not (-180.0 <= x <= 180.0 and -90.0 <= y <= 90.0):
        return None
    return {"type": "Point", "coordinates": [x, y]}


# ── sce_linkages ───────────────────────────────────────────────────────────
#
# Appendix C.1.2. Upstream entity to downstream entity. The two extra columns
# are Harmac's, from the traceability data model section 3.1.1.

SCE_LINKAGES = ["upstream_sce_id", "upstream_sce_source", "upstream_sce_type",
                "downstream_sce_id", "downstream_sce_source",
                "downstream_sce_type", "supply_chain_depth", "precision_tier",
                "batch_id", "batch_supplier_bdt"]

# WHY LINKAGES CARRY A BATCH
# --------------------------------------------------------------------------
# The 200% walkback - the step the client calls the magic step - was not in
# these tables at all. The linkages said which harvest areas sat behind the
# month's deliveries, which for one lot is the whole month's intake of its
# species: for NAK-3, a 27 tonne lot, that was 2,340 harvest areas. True, and
# useless as a declaration.
#
# The cut itself lived only in HARP's lot packages. So `batch_id` scopes the
# edge to a lot: an edge exists where that lot's walkback actually reached
# that ground. The month-wide fan-out is recoverable by ignoring the column.
#
# This is an added attribute on an existing table, not a new table. The Drax
# model already takes that latitude with `supply_chain_depth` and
# `precision_tier`, and a new table would need a schema change nobody has
# agreed to.
#
# `batch_supplier_bdt` IS NOT THE PLOT'S MASS. It is the tonnage the lot drew
# from this plot's SUPPLIER, repeated on every plot that supplier reached.
# Summing it across plots counts the same fibre many times over. Nothing can
# attribute mass to a plot - no record of which truck carried which block's
# wood exists anywhere - and the precision tier is the honest statement of
# how well the ground is known. The column is here so the magnitude is
# visible, and named so that it cannot be mistaken for something it is not.


# ── sce_custom ─────────────────────────────────────────────────────────────
#
# Appendix C.2, one table per entity level. Everything client-specific that
# sce_base has no column for.

CUSTOM_HARVEST_AREA = [
    "sce_id", "month", "declared_in", "production_place", "timber_mark",
    "source_id", "area_ha", "harvest_start", "harvest_end",
    "harvest_date_basis", "species", "species_dominant", "species_basis",
    "pulp_group_dominant", "producer_name", "resolution_tier",
    "geospatial_valid", "geospatial_valid_type", "eudr_sub_type",
    "link_basis", "estimated_values", "parent_kind", "parent_area_ha",
    "data_note", "destination_mill", "date_added"]

CUSTOM_SUPPLY_SOURCE = [
    "sce_id", "source_id", "supplier_code", "supplier_name",
    "origin_type", "product_type", "delivery_type", "is_purchase",
    "is_harvest", "source_type", "operating_region", "tenure", "unit_id",
    "latitude", "longitude", "first_seen", "last_seen", "date_added"]

CUSTOM_BALED_STORAGE = ["sce_id", "warehouse", "bay", "stored_in",
                        "lots_seen", "first_seen", "last_seen", "date_added"]

CUSTOM_PORT = ["sce_id", "destination", "customer", "vessels_seen",
               "spellings_seen", "from_scan", "first_seen", "last_seen",
               "date_added"]


# ── transaction ────────────────────────────────────────────────────────────
#
# Appendix D.2.1. A shipment of one or more items from a source to a
# destination, as a header with versioned lines.

TRANSACTION = [
    "transaction_header", "transaction_version", "transaction_line_count",
    "transaction_line", "shipment_date", "bill_of_lading",
    "from_country_code", "from_description", "from_sce_source",
    "from_sce_type", "from_sce_id",
    "to_country_code", "to_description", "to_sce_source", "to_sce_type",
    "to_sce_id",
    "eudr_relevant", "eudr_operator", "commodity_codes", "hs_code",
    "item_code", "item_description", "item_weight", "item_unit_of_measure",
    "production_period_codes", "production_batch_keys_batch_id",
    "production_batch_keys_supplier_code",
    "eudr_dds_reference", "eudr_dds_verification",
    "purchase_order_id", "purchase_order_line", "workflow_code",
    "load_id", "source_id", "event_time",
    "created_at", "created_by"]

# WHY event_time
# --------------------------------------------------------------------------
# shipment_date is a DATE, and the 200% walk cannot be run on dates. Small
# lots are satisfied inside a single day, so which loads they take depends on
# the order within that day: HARP's own walk, run on day-truncated dates,
# agreed with itself on 7% of lots. event_time is the full timestamp - the
# arrival of a load, the end of a production run - and with load_id it is a
# total order. A walk ordered by (event_time, load_id) descending takes the
# same loads HARP takes.

# WHY load_id AND source_id ARE COLUMNS
# --------------------------------------------------------------------------
# They were already in the data and nobody could find them. The truck's
# LOADID was written to `production_batch_keys_batch_id` - a field that means
# production batch - and the delivery's SOURCEID was left inside the free
# text of `from_description`, as "Alta Forest Products (ALTA-TACOMA-RL)".
#
# Both are joins the client asked for by name. A join key buried in a
# description is not a join key, and one filed under another field's name is
# worse: it reads as correct. These two columns are additions to the
# transaction table rather than new tables, which is the latitude the Drax
# model already takes with `supply_chain_depth` and `precision_tier`.

OPERATOR = "Nanaimo Forest Products Ltd"


def txn(header, line, lines, date, frm, to, **kw) -> dict:
    """One transaction line. `frm` and `to` are (type, id, source, label)."""
    row = {
        "transaction_header": header,
        "transaction_version": 1,
        "transaction_line_count": lines,
        "transaction_line": "{:02d}".format(line),
        "shipment_date": date,
        "from_sce_type": frm[0], "from_sce_id": frm[1],
        "from_sce_source": frm[2], "from_description": frm[3],
        "from_country_code": kw.pop("from_country", MILL_COUNTRY),
        "to_sce_type": to[0], "to_sce_id": to[1],
        "to_sce_source": to[2], "to_description": to[3],
        "to_country_code": kw.pop("to_country", MILL_COUNTRY),
        "eudr_operator": OPERATOR,
        "commodity_codes": "Timber",
        "item_unit_of_measure": "KG",
        "created_at": kw.pop("created_at", ""),
        "created_by": "harp",
    }
    row.update(kw)
    return row


# ── the entities ───────────────────────────────────────────────────────────

def harvest_areas(path: str, month: str, added: str) -> tuple:
    """Harvest areas as entities, their custom fields, and their linkages.

    One entity per area per supplier. An area reached through several
    suppliers is written once for each, because a linkage has to stand on its
    own: picking one supplier would assert something the data does not
    support, and listing them in a field would make every consumer understand
    our list semantics.
    """
    with open(path, encoding="utf-8") as fh:
        features = json.load(fh).get("features", [])

    base, custom, links, taken = [], [], [], set()
    pairs: list = []
    for feature in features:
        props = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        tier = text(props.get("harp_tier"))
        place = text(props.get("ProductionPlace"))
        basis = text(props.get("harp_delivery_basis"))

        for supplier in suppliers_of(props) or [""]:
            # Deterministic: rebuilding a month reproduces the same key for
            # the same ground, so transactions are not orphaned. A repeat
            # takes the next FREE number rather than assuming -0002 is free.
            key = "{}:{}:{}".format(month, supplier, place)
            if key in taken:
                n = 2
                while "{}-{:04d}".format(key, n) in taken:
                    n += 1
                key = "{}-{:04d}".format(key, n)
            taken.add(key)

            base.append(base_row(
                key, supplier, HARVEST_AREA, geom, place,
                text(props.get("ProducerCountry")),
                text(props.get("harp_jurisdiction")),
                text(props.get("harp_district"))))

            custom.append({
                "sce_id": key, "month": month,
                "declared_in": text(props.get("harp_declared_in")),
                "production_place": place,
                "timber_mark": text(props.get("harp_timber_mark")
                                    or props.get("harp_identifier")),
                "source_id": text(props.get("harp_source_id")),
                "area_ha": text(props.get("Area")),
                "harvest_start": text(props.get("HarvestStartDate")),
                "harvest_end": text(props.get("HarvestEndDate")),
                "harvest_date_basis": text(props.get("harp_harvest_basis")),
                "species": text(props.get("harp_species")),
                "species_dominant": text(props.get("harp_species_dominant")),
                "species_basis": text(props.get("harp_species_basis")),
                "pulp_group_dominant": text(
                    props.get("harp_pulp_group_dominant")),
                "producer_name": text(props.get("ProducerName")),
                "resolution_tier": tier,
                "geospatial_valid": TIER_BAND.get(tier, "LOW"),
                "geospatial_valid_type": text(props.get("harp_evidence")
                                              or props.get("harp_method")),
                "eudr_sub_type": ("Lat_long" if geom.get("type") == "Point"
                                  else "parcel"),
                "link_basis": basis,
                "estimated_values": text(props.get("harp_estimated")),
                "parent_kind": text(props.get("harp_parent_kind")),
                "parent_area_ha": text(props.get("harp_parent_area_ha")),
                "data_note": text(props.get("harp_data_note")),
                "destination_mill": MILL, "date_added": added,
            })

            if supplier:
                # Acquisition. Harvest area upstream, supply source
                # downstream. Not a transaction - see the module docstring.
                edge = {
                    "upstream_sce_id": key,
                    "upstream_sce_source": supplier,
                    "upstream_sce_type": HARVEST_AREA,
                    "downstream_sce_id": supply_key(supplier),
                    "downstream_sce_source": supplier,
                    "downstream_sce_type": SUPPLY_SOURCE,
                    "supply_chain_depth": DEPTH_OF_BASIS.get(basis, ""),
                    "precision_tier": tier,
                    "batch_id": "",
                    "batch_supplier_bdt": "",
                }
                links.append(edge)
                # The edge kept beside the properties that produced it. The
                # 200% cut is then a selection from these, rather than a
                # second set of keys built the same way twice - which is how
                # 17,283 dangling endpoints happened on the first run: the
                # walkback knows supplier codes the register does not list,
                # so rebuilding a downstream id from a walk invented
                # entities that nothing in sce_base described.
                pairs.append((feature, edge))
    return base, custom, links, pairs


def supply_key(supplier: str) -> str:
    """The supply source entity key, which is the supplier ID itself.

    Bare, with no month. The supplier ID - `ALTA-MORTON` - is also the
    inbound batch: every delivery carries it, and every harvest area links
    to it. Keyed by month it was a different entity in each month for the
    same supplier, which a consumer then had to collapse again.
    """
    return str(supplier or "").strip()


def supply_sources(path: str, month: str, added: str) -> tuple:
    """Supply sources as entities, from the client's own register.

    The register is an index of suppliers rather than a record of a month,
    so each supplier is one static entity for the whole export, with
    first_seen and last_seen showing which months' registers carried it.
    """
    base, custom, seen = [], [], set()
    for _, r in read_table(path).iterrows():
        supplier = text(r.get("SUPPID"))
        source_id = text(r.get("SOURCEID"))
        if not supplier or supplier in seen:
            continue
        seen.add(supplier)
        key = supply_key(supplier)
        state = text(r.get("STATEID"))
        base.append(base_row(
            key, supplier, SUPPLY_SOURCE,
            point(r.get("LATITUDE"), r.get("LONGITUDE")),
            text(r.get("NAME")) or supplier,
            country_of(state), state.upper()))
        custom.append({
            "sce_id": key, "source_id": source_id,
            "supplier_code": supplier,
            "supplier_name": text(r.get("NAME")),
            "origin_type": text(r.get("ORIGIN_TYPE")),
            "product_type": text(r.get("PRODUCT_TYPE")),
            "delivery_type": text(r.get("DELIVERY_TYPE")),
            "is_purchase": text(r.get("IS_PURCHASE")),
            "is_harvest": text(r.get("IS_HARVEST")),
            "source_type": text(r.get("SOURCE_TYPE")),
            "operating_region": text(r.get("Operating_Region")),
            "tenure": text(r.get("TENURE")),
            "unit_id": text(r.get("UNITID")),
            "latitude": text(r.get("LATITUDE")),
            "longitude": text(r.get("LONGITUDE")),
            "first_seen": month, "last_seen": month,
            "date_added": added,
        })
    return base, custom


def read_advices(folder: str, log=print) -> list:
    """Every shipment advice in a drop, read once."""
    try:
        from harp import shipment_advice
    except ImportError:
        log("  harp.shipment_advice not importable; no shipments")
        return []
    out, seen = [], set()
    for path in sorted(glob.glob(os.path.join(folder, "**", "*.pdf"),
                                 recursive=True)):
        try:
            if not shipment_advice.looks_like(path):
                continue
            got = shipment_advice.read(path, log=lambda *_a: None)
        except Exception as exc:
            log("  could not read {}: {}".format(os.path.basename(path),
                                                 str(exc)[:50]))
            continue
        if not got.get("lot"):
            continue
        key = (got.get("lot"), got.get("order_no"))
        if key in seen:
            continue
        seen.add(key)
        out.append(got)
    return out


def read_lot_sheets(folder: str, log=print) -> list:
    """Every lot details sheet in a drop. Where baled storage comes from."""
    try:
        from harp import lot_details
    except ImportError:
        log("  harp.lot_details not importable; no baled storage")
        return []
    out = []
    for path in sorted(glob.glob(os.path.join(folder, "**", "*.pdf"),
                                 recursive=True)):
        try:
            if not lot_details.looks_like(path):
                continue
            got = lot_details.read(path, log=lambda *_a: None)
        except Exception:
            continue
        if got:
            out.append(got)
    return out


def baled_storage(sheets: list, month: str, added: str) -> tuple:
    """Baled storage as entities, from the mill's own lot details sheets.

    Every sheet carries Warehouse, Bay and Stored in. The distinct values are
    the entity list - evidenced from the mill's records rather than asserted,
    which is as good as this level gets until Harmac describe the facility.
    No coordinates: nothing in the sheets carries one.
    """
    base, custom, seen = [], [], {}
    for got in sheets:
        name = text(got.get("warehouse")) or text(got.get("stored_in"))
        if not name:
            continue
        # Keyed on the warehouse alone, with the bays listed beside it. A
        # shipment advice names the warehouse and not the bay, so keying on
        # both would leave every shipment pointing at an entity that does
        # not exist.
        key = own_key("BALE", slug(name))
        row = seen.setdefault(key, {
            "sce_id": key, "warehouse": name,
            "bay": set(), "stored_in": set(), "lots_seen": 0,
            "first_seen": month, "last_seen": month, "date_added": added})
        row["first_seen"] = min(row["first_seen"], month)
        row["last_seen"] = max(row["last_seen"], month)
        if text(got.get("bay")):
            row["bay"].add(text(got.get("bay")))
        if text(got.get("stored_in")):
            row["stored_in"].add(text(got.get("stored_in")))
        row["lots_seen"] += 1
    for key, row in seen.items():
        row["bay"] = "; ".join(sorted(row["bay"]))
        row["stored_in"] = "; ".join(sorted(row["stored_in"]))
        base.append(base_row(key, MILL_KEY, BALED_STORAGE, None,
                             row["warehouse"], MILL_COUNTRY, "BC"))
        custom.append(row)
    return base, custom


def family(lot: str) -> str:
    """The consignee a lot belongs to, from its own id.

    Harmac number lots by customer: K-319 is Ahlstrom, HAN-266 Hansol,
    HANK-101 Hankuk, SAMW-34 Samwha, GLAT-156 Glatfelter. The prefix is the
    mill's own convention, not an inference of ours.
    """
    head = str(lot or "").strip().upper().rsplit("-", 1)[0]
    return head or "UNKNOWN"


def resolve_destinations(advices: list) -> dict:
    """One destination per consignee, chosen from the cleanest advice.

    Resolved over EVERY advice in the export, not month by month. Done per
    month it produced two entities for one consignee: a month holding only
    the scanned Hansol advice picked its OCR mush, a month holding the
    digital one picked the real address, and the master list carried both -
    the same splitting the per-month entity copies caused and that the master
    lists exist to stop.

    WHY NOT ONE PER ADVICE
    ----------------------
    Five of the eleven advices Harmac have sent are scans with no text
    layer. OCR reads most of each one correctly - the lot, the order, the
    weights, the voyage - but the Ship To block sits beside three other
    columns and comes out interleaved with them: the advice for K-317 gives
    its destination as "7, 2026 onan STATES, ved, THILMANY", where the
    digital advice for its sibling K-319 gives "MARINETTE, WI, UNITED
    STATES".

    Keying an entity on each document's own string would put both of those
    in the master list as separate discharge points, and no amount of
    punctuation-collapsing merges them, because one of them is not a place
    name at all.

    So the destination is resolved per consignee, preferring a digital
    advice over a scanned one. Nothing is invented and nothing is merged on
    a judgement about who a customer is: the grouping is Harmac's own lot
    numbering, and every raw string is kept in `spellings_seen` so they can
    see what was set aside. `from_scan` marks a consignee whose destination
    could only be read from a scan, which is the list Harmac need in order
    to re-send those documents as exports rather than photographs.
    """
    groups: dict = {}
    for got in advices:
        fam = family(got.get("lot"))
        dest = text(got.get("ship_to")) or text(got.get("customer"))
        if not dest:
            continue
        g = groups.setdefault(fam, {"clean": [], "scanned": [], "raw": set()})
        g["raw"].add(dest)
        g["scanned" if text(got.get("scanned")) == "True"
          else "clean"].append(dest)
    out = {}
    for fam, g in sorted(groups.items()):
        # The longest clean read: the Ship To block runs over several lines
        # and a truncated one is the usual failure.
        pick = max(g["clean"], key=len) if g["clean"] else \
            max(g["scanned"], key=len)
        # Keyed by the consignee code - HAN, HANK, K, GLAT, SAMW - which
        # is Harmac's own lot prefix. Keyed by the address it ran to sixty
        # characters of OCR and changed whenever a cleaner advice arrived.
        out[fam] = {"name": pick, "key": own_key("DEST", fam),
                    "from_scan": "yes" if not g["clean"] else "no",
                    "spellings": sorted(g["raw"])}
    return out


def ports(advices: list, month: str, added: str, picked: dict) -> tuple:
    """Discharge destinations as entities, one per consignee.

    No coordinates. The advice names a consignee's address, not a position,
    and geocoding one would put a point of our making into a traceability
    record. Harmac can supply the discharge port for each.
    """
    base, custom = [], []
    vessels: dict = {}
    for got in advices:
        fam = family(got.get("lot"))
        if got.get("voyage_no"):
            vessels[fam] = vessels.get(fam, 0) + 1
    for fam, got in sorted(picked.items()):
        base.append(base_row(got["key"], fam, PORT_DISCHARGE, None,
                             got["name"]))
        custom.append({
            "sce_id": got["key"], "destination": got["name"],
            "customer": fam, "vessels_seen": vessels.get(fam, 0),
            "spellings_seen": " | ".join(got["spellings"]),
            "from_scan": got["from_scan"],
            "first_seen": month, "last_seen": month, "date_added": added})
    return base, custom


# ── the transactions ───────────────────────────────────────────────────────

CUSTOM_CHIP_PILE = ["sce_id", "pile", "species_seen", "first_seen",
                    "last_seen", "date_added"]

CUSTOM_STORAGE = ["sce_id", "entity", "capacity", "carries_transactions",
                  "date_added"]

# WHY THERE IS NO CHIP SILO LEVEL
# --------------------------------------------------------------------------
# There was one, and it was removed. The silos are species-segregated hoppers
# that feed the digesters and are kept perpetually topped up - Harmac never
# let one fall below about half - so movement into a silo is continuous,
# undocumented, and carries no information a declaration could rest on.
# Modelling it meant deriving a Charge transaction from a Reclaim that was
# itself derived: a second invented hop between two invented endpoints, which
# adds a join without adding evidence.
#
# So Reclaim now runs pile to digester directly. Four transaction types
# instead of five. The silo capacities in Appendix A of the traceability data
# model go unused; if Harmac ever meter the draw from a silo the hop comes
# back, and this comment is here so that it is re-added deliberately rather
# than by somebody assuming it was an oversight.
DIGESTERS = [("Digester 1", "charge volume not stated"),
             ("Digester 2", "charge volume not stated"),
             ("Digester 3", "charge volume not stated")]

# One digester entity carries every charge. Harmac record which lot was made
# but not which of the three vessels made it, so attributing a lot to
# Digester 2 would be a guess written into a traceability record. The three
# real vessels are written as entities with nothing pointing at them, so the
# plant is described honestly, and the day Harmac supply the attribution the
# transactions move onto them without the entity list changing.
DIGESTER_ALL = ("Digester", "all digesters, attribution not recorded")

PILE_OF_FURNISH = {"DFIR": "DouglasFir", "HEMBAL": "HemBal",
                   "RCEDAR": "WesternRedCedar"}


def chip_bdt(adt: float, shares: dict) -> dict:
    """Bone-dry tonnes of chips for a lot, by furnish group.

    WHY THIS IS NOT THE LOT'S OWN WEIGHT
    ------------------------------------
    The earlier version wrote the lot's pulp invoice weight, split by the
    lab's furnish percentages, into the Reclaim and Charge rows. That says a
    26.9 tonne lot of pulp consumed 26.9 tonnes of chips, which is not how a
    kraft mill works - the ratio is nearer two to one, and it differs by
    species, because cedar takes over half again as much volume as fir for
    the same tonne of pulp.

    So the mass is computed the way the walkback computes it: pulp to cubic
    metres by species, to bone-dry units, to tonnes. For NAK-3 that turns
    26,944 kg of "chips" into 44,600 - and the two numbers now agree with
    `harp/lots.py`, which is the point. If they ever disagree again it will
    be because somebody changed the factors in one place only, and this
    import is what stops that.
    """
    lot = _Lot(lot_id="", earliest=None, latest=None, adt=adt, species=shares)
    return chips_required(lot, DEFAULT_FACTORS)


def storage_entities(added: str) -> tuple:
    """The digesters as entities, named from Appendix A.

    Static. The mill's own plant does not change month to month, so these
    rows go once to the master list rather than into every month's folder.
    """
    base, custom = [], []
    catch_all, note = DIGESTER_ALL
    for entity, capacity in [(catch_all, note)] + list(DIGESTERS):
        key = own_key("DIGESTER", entity)
        base.append(base_row(key, MILL_KEY, DIGESTER, None, entity,
                             MILL_COUNTRY, "BC"))
        custom.append({"sce_id": key, "entity": entity, "capacity": capacity,
                       "carries_transactions":
                       "yes" if entity == catch_all else "no",
                       "date_added": added})
    return base, custom


# Baled storage on the same terms as the digester. No lot list carries a
# warehouse, so every Production row - 693 of them - had no destination, and
# seven of twelve shipments had no origin. A catch-all entity gives each an
# endpoint without naming a warehouse nobody recorded; the warehouses the
# lot details sheets do name are still written as entities of their own.
BALE_ALL = ("Baled storage", "warehouse not recorded")


def bale_key(house: str = "") -> str:
    """A named warehouse where one was recorded, the catch-all otherwise."""
    return own_key("BALE", slug(house)) if house else \
        own_key("BALE", "BaledStorage")


def bale_entity(added: str) -> tuple:
    """The catch-all baled storage entity, written once."""
    key = bale_key("")
    base = [base_row(key, MILL_KEY, BALED_STORAGE, None, BALE_ALL[0],
                     MILL_COUNTRY, "BC")]
    custom = [{"sce_id": key, "warehouse": BALE_ALL[0], "bay": "",
               "stored_in": BALE_ALL[1], "lots_seen": "", "first_seen": "",
               "last_seen": "", "date_added": added}]
    return base, custom


def digester_key() -> str:
    """The one digester every Production transaction, and its recipe, points at."""
    return own_key("DIGESTER", DIGESTER_ALL[0])


def chip_piles(path: str, month: str, added: str) -> tuple:
    """Chip piles as entities, from the species the month's loads arrived as.

    The pile is the one storage level whose identity is not in doubt: the
    data model names four lines and Harmac have confirmed the silos are
    segregated by species, so a load of Red Cedar is piled on the cedar
    line. What is missing is a coordinate and a capacity, not a name.

    Written because a Delivery transaction has to point at something. An id
    with no row behind it is a dangling reference, and James would find it
    the moment he loaded the tables.
    """
    base, custom = [], {}
    for _, r in read_table(path).iterrows():
        species = text(r.get("SPECIESID")).upper()
        pile = pile_of(species)
        if not pile:
            continue
        key = own_key("PILE", pile)
        row = custom.setdefault(key, {
            "sce_id": key, "pile": pile, "species_seen": set(),
            "first_seen": month, "last_seen": month, "date_added": added})
        row["species_seen"].add(text(r.get("SP_NAME")) or species)
        row["first_seen"] = min(row["first_seen"], month)
        row["last_seen"] = max(row["last_seen"], month)
    for key, row in custom.items():
        row["species_seen"] = "; ".join(sorted(x for x in row["species_seen"]
                                               if x))
        base.append(base_row(key, MILL_KEY, CHIP_PILE, None, row["pile"],
                             MILL_COUNTRY, "BC"))
    return base, list(custom.values())


def pile_of(species: str) -> str:
    """The pile a load's species code is piled on.

    The four codes the delivery record normally carries first, so SPF keeps
    its own line. Anything else through `harp.pulp_groups`, the table the
    walkback itself reads: January carries 17 cedar loads coded `MIXED CE`,
    which the walkback counted as cedar and this export wrote with no pile.
    One reference table for both, so they cannot disagree about a load.
    """
    code = str(species or "").strip().upper()
    if code in PILE_OF_SPECIES:
        return PILE_OF_SPECIES[code]
    try:
        from harp import pulp_groups
        group = pulp_groups.of_code(code, _groups())
    except Exception:                                   # noqa: BLE001
        return ""
    return PILE_OF_FURNISH.get(group or "", "")


def group_of(species: str) -> str:
    """The pulp group a load counts toward in the walkback."""
    try:
        from harp import pulp_groups
        return pulp_groups.of_code(str(species or ""), _groups()) or ""
    except Exception:                                   # noqa: BLE001
        return ""


_GROUPS: dict = {}


def _groups():
    if "g" not in _GROUPS:
        from harp import pulp_groups
        _GROUPS["g"] = pulp_groups.load()
    return _GROUPS["g"]


def pile_key(pile: str) -> str:
    """The pile a species is piled on, as an entity key."""
    return own_key("PILE", pile) if pile else ""


def delivery_transactions(path: str, month: str, added: str) -> list:
    """Delivery. Supply source to chip pile, one line per load.

    The best evidenced transaction in the supply chain: every arrival at the
    mill gate writes a row in LIMS with the load, the supplier, the source,
    the species and the quantity. The pile is derived from the species,
    because that is what decides which line a load is piled on.
    """
    # The arrival time as the walkback reads it - same reader, same column,
    # same parsing - so the order the tables give is the order HARP walks.
    from harp import lots as L
    when_of = {d["load"]: d["when"] for d in
               L.read_deliveries(path, log=lambda *_a: None,
                                 f=dict(DEFAULT_FACTORS))}
    rows = []
    for _, r in read_table(path).iterrows():
        supplier = text(r.get("SUPPID"))
        load = text(r.get("LOADID"))
        if not supplier or not load:
            continue
        species = text(r.get("SPECIESID")).upper()
        pile = pile_of(species)
        group = group_of(species)
        # A barge records its tonnage as VU with the BDT column blank. The
        # walkback converts it through the mill's own factor; this export
        # wrote those 252 loads with no weight at all, so a walk run from
        # the tables could never count them and fell back further than
        # HARP's own. Converted the same way here, through the same
        # function, and marked as derived rather than weighed.
        bdt = number(r.get("BDT"), default=float("nan"))
        derived = False
        if bdt != bdt or bdt <= 0:
            vu = number(r.get("VU"))
            bdt = vu * bdt_per_vu(DEFAULT_FACTORS) if vu > 0 else 0.0
            derived = vu > 0
        kg = bdt * 1000.0
        # The source, as its own value. SOURCEID where the record carries
        # one, the supplier code where it does not - a supplier delivering
        # its own wood is its own source, and leaving the column empty there
        # would read as missing data rather than as the same thing twice.
        source_id = text(r.get("SOURCEID")) or supplier
        rows.append(txn(
            header="DEL-{}-{}".format(month, load), line=1, lines=1,
            date=iso_date(r.get("DATE_IN")),
            frm=(SUPPLY_SOURCE, supply_key(supplier), supplier,
                 text(r.get("SOURCE_NAME")) or text(r.get("SUPP_NAME"))),
            to=(CHIP_PILE, pile_key(pile), MILL_KEY if pile else "",
                pile or "chip pile not identified"),
            # The pulp group, which is what a lot's recipe is expressed
            # in, so a recipe line and the deliveries that can satisfy it
            # share item_code. The walk joins on it rather than on the pile:
            # SPF is tipped on its own pile but counts as fir, and walking
            # the Douglas Fir pile alone would miss 766 loads the walkback
            # includes. PRODUCTID was here and is CHIP on every load.
            item_code=group,
            item_description=text(r.get("SP_NAME")),
            item_weight="{:.0f}".format(kg) if kg else "",
            load_id=load,
            source_id=source_id,
            workflow_code="derived-from-vu" if derived else "mill-record",
            event_time=stamp(when_of.get(load)),
            # The inbound batch: the supply source the load came from. In
            # TraceMark's terms production_batch_keys on an inbound
            # transaction identifies the batch arriving, and the supplier ID
            # is what links the delivery to the harvest areas behind it. It
            # is not the load - load_id carries that - and not a lot, which
            # no delivery can be attributed to.
            production_batch_keys_batch_id=supplier,
            production_batch_keys_supplier_code=supplier,
            # No purchase order on a delivery. The weigh scale ticket was
            # written here and it is not one - the model's own field mapping
            # leaves this empty for the delivery record.
            hs_code="4401.21",
            created_at=added))
    return rows


def production_transactions(path: str, month: str, added: str) -> list:
    """Production: one outbound batch per lot, carrying its recipe.

    Line 01 is the product - digester to baled storage, the lot's pulp
    weight, from the lot record. Lines 02 onward are the recipe - one per
    chip pile the lot drew on, the chip mass it consumed from that pile.

    WHY THE RECIPE IS ON THE BATCH
    ------------------------------
    The recipe was a separate Reclaim transaction, RCL-<month>-<lot>. It
    described no movement anybody recorded: it was the formula for selecting
    the deliveries behind a lot, written as if it were a transfer. TraceMark
    applies the 200% walkback itself, from the inbound deliveries and the
    recipe, so the recipe belongs with the batch it describes. One header,
    one batch.

    The recipe's mass is chip mass at 100%. The 200% is applied by whoever
    walks back; doubling it here would double it twice.

    The digester is the catch-all entity: Harmac record which lot was made
    but not which vessel made it.
    """
    frame = read_table(path, skip_label_row=False)
    lots: dict = {}
    for _, r in frame.iterrows():
        lot = text(r.get("Lot ID"))
        if not lot:
            continue
        row = lots.setdefault(lot.upper(), {
            "lot": lot, "kg": 0.0, "from": "", "to": "",
            "spec": "", "customer": "", "dispo": "", "house": "",
            "DFIR": 0.0, "HEMBAL": 0.0, "RCEDAR": 0.0})
        mass = number(r.get("Inv Wt (kg)"))
        row["kg"] += mass
        start, end = text(r.get("Earliest Prod Time")), \
            text(r.get("Latest Prod Time"))
        if start and (not row["from"] or start < row["from"]):
            row["from"] = start
        if end and (not row["to"] or end > row["to"]):
            row["to"] = end
        for name, column in (("spec", "Spec Name"),
                             ("customer", "End User Name"),
                             ("dispo", "In Dispo"),
                             ("house", "Warehouse")):
            if not row[name]:
                row[name] = text(r.get(column))
        # The furnish is a percentage per run, weighted by the run's mass so
        # a lot made in four runs is not an average of averages.
        for group in SPECIES:
            row[group] += number(r.get(group)) / 100.0 * mass

    # The runs, as the walkback reads them. A lot made in two runs is walked
    # twice, each run from its own end and for its own mass, so the recipe
    # carries one set of lines per run with that run's anchor in event_time.
    from harp import lots as L
    runs: dict = {}
    for lot in L.read_lots(path, log=lambda *_a: None):
        runs.setdefault(lot.lot_id.upper(), []).append(lot)

    rows = []
    for row in lots.values():
        header = "PRD-{}-{}".format(month, row["lot"])
        date = iso_date(row["to"])
        recipe = []
        for run in runs.get(row["lot"].upper(), []):
            need = chips_required(run, DEFAULT_FACTORS)
            for g in SPECIES:
                if need.get(g, 0) > 0:
                    recipe.append((g, need[g], run.latest))
        lines = 1 + len(recipe)
        house = row["house"]
        rows.append(txn(
            header=header, line=1, lines=lines, date=date,
            frm=(DIGESTER, digester_key(), MILL_KEY, DIGESTER_ALL[0]),
            to=(BALED_STORAGE, bale_key(house), MILL_KEY,
                house or BALE_ALL[0]),
            item_code=row["spec"],
            item_description="pulp, {}".format(row["spec"]) if row["spec"]
            else "pulp",
            item_weight="{:.0f}".format(row["kg"]) if row["kg"] else "",
            production_period_codes=month,
            production_batch_keys_batch_id=row["lot"],
            production_batch_keys_supplier_code="",
            purchase_order_id=row["dispo"],
            workflow_code="mill-record",
            event_time=stamp(max((r.latest for r in
                                  runs.get(row["lot"].upper(), [])),
                                 default=None)),
            hs_code="4703.21",
            created_at=added))
        for n, (group, tonnes, end) in enumerate(recipe, start=2):
            pile = PILE_OF_FURNISH.get(group, "")
            rows.append(txn(
                header=header, line=n, lines=lines, date=date,
                frm=(CHIP_PILE, pile_key(pile), MILL_KEY if pile else "",
                     pile or group),
                to=(DIGESTER, digester_key(), MILL_KEY, DIGESTER_ALL[0]),
                # The walk joins deliveries to this line on item_code, the
                # pulp group, not on from_sce_id: the fir group draws on
                # the SPF pile as well as the Douglas Fir pile.
                item_code=group,
                item_description="chips, {} - recipe".format(group),
                item_weight="{:.0f}".format(tonnes * 1000.0),
                production_period_codes=month,
                production_batch_keys_batch_id=row["lot"],
                production_batch_keys_supplier_code="",
                purchase_order_id=row["dispo"],
                workflow_code="derived-apportionment",
                event_time=stamp(end),
                hs_code="4401.21",
                created_at=added))
    return rows


def shipment_transactions(advices: list, month: str, added: str,
                          picked: dict) -> list:
    """Shipment. Baled storage to discharge port, one line per advice.

    The advice is the only document that says a lot left the mill, so it is
    the only source for the outbound transaction - and the only place the
    vessel, the voyage and the destination appear.
    """
    rows = []
    for got in advices:
        lot = text(got.get("lot"))
        chosen = picked.get(family(lot)) or {}
        dest = chosen.get("name") or text(got.get("ship_to"))
        kg = number(got.get("gross_kg"))
        # The warehouse names the baled storage the pulp left from, and it
        # is an entity with a row of its own, so the transaction points at
        # it rather than naming it in a description and leaving the id
        # empty. The bay is part of that key where the sheet gave one.
        house = text(got.get("warehouse"))
        frm_id = bale_key(house)
        # The ship date first. The advice is the movement record and the
        # ship date is when the movement happened; the order date is when
        # it was booked, and taking it first had HAN-267 shipping on 31
        # August, a week before its own production ended on 8 September.
        # The advice for it says 20 September.
        when = text(got.get("ship_date")) or text(got.get("invoice_date")) \
            or text(got.get("order_date"))
        order = text(got.get("order_no"))
        rows.append(txn(
            # The order number itself. Every advice so far is one order and
            # one lot; were an order ever split, its second shipment would
            # be a further line under the same header.
            header=order or "SHP-{}-{}".format(month, lot),
            line=1, lines=1,
            date=iso_date(when),
            frm=(BALED_STORAGE, frm_id, MILL_KEY, house or BALE_ALL[0]),
            to=(PORT_DISCHARGE, chosen.get("key", ""), family(lot),
                dest or "destination not read"),
            to_country="",
            bill_of_lading=text(got.get("voyage_code")),
            item_code=text(got.get("pulp_spec")),
            item_description="pulp, {}".format(text(got.get("pulp_spec")))
            if got.get("pulp_spec") else "pulp",
            item_weight="{:.0f}".format(kg) if kg else "",
            production_period_codes=month,
            production_batch_keys_batch_id=lot,
            production_batch_keys_supplier_code="",
            # The mill order, which is what the Production row carries in
            # the same field, so the two join. The customer's own PO was here
            # and matched nothing.
            purchase_order_id=order,
            purchase_order_line=text(got.get("customer_po")),
            workflow_code="mill-record",
            eudr_relevant="",
            hs_code="4703.21",
            created_at=added))
    return rows


# ── the run ────────────────────────────────────────────────────────────────

def batch_linkages(pairs_by_month: dict, lot_list: str, intake_root: str,
                   month: str, lag: int = 2, log=print) -> tuple:
    """Harvest area to supply source, scoped to the lot that reached it.

    Runs HARP's own walkback rather than a copy of it. For each lot in the
    month: walk back through the pooled deliveries until twice the lot's
    chip requirement is covered, then ask the shelf which harvest areas one
    of that walk's suppliers reaches. `lots.lot_reaches` is the same
    function the lot packages use, and the two reductions below are the same
    two the packages apply, so a plot in a package appears here as well.

    `pairs_by_month` is {month: [(feature, edge)]} from `harvest_areas`. A
    hit copies that edge and stamps the lot on it, so every batch-scoped row
    names the two entities the graph already named, and referential
    integrity is a property of the construction rather than something to
    check afterwards.

    WHY SEVERAL MONTHS OF SHELF
    ---------------------------
    A lot does not draw on one month of ground. Log-arrival blocks and
    producer declarations sit in the month their logs arrived, and those
    logs are chipped and delivered as chips one or two months later - so a
    lot reaching a chipper's deliveries in July can hold wood declared in
    May. `pull_geometry` reads back `lag` months for exactly those plots,
    through the same `lot_reaches(.., back=True)` test that restricts a
    reach-back month to P1a and P1d, and this does the same.

    Reading one month instead put GLAT-156 at 1,196 plots against its
    package's 1,104 and HAN-265 at 777 against 1,322 - over on one lot and
    40% under on another, which is what a missing reach-back looks like if
    you check one lot and conclude you are close.

    A reach-back month has to be one of the months being exported or its
    entities have no row in sce_base, so a narrow export reaches back only
    as far as its own range and says so.

    Returns (rows, report). The report is counted, not inferred: how many
    lots walked, how many were short, and how many edges came out.
    """
    from harp import lots as L

    the_lots = L.read_lots(lot_list, log=lambda *_a: None)
    if not the_lots:
        log("  no lots read from the lot list; no batch linkages")
        return [], {}

    f = dict(DEFAULT_FACTORS)
    deliveries = L.read_intake(intake_root, until=month,
                               log=lambda *_a: None, f=f)
    if not deliveries:
        log("  no deliveries in the intake library; no batch linkages")
        return [], {}

    missing = sorted({L.months_before(month, n) for n in range(1, lag + 1)}
                     - set(pairs_by_month))
    if missing:
        log("  not in this export, so log-arrival and declared plots from "
            "them cannot be reached: {}".format(", ".join(missing)))

    # Walked per row, then gathered per lot id, which is what `_by_lot`
    # does and what the lot packages carry.
    #
    # A lot is often made in several runs and the lot list writes a row for
    # each: GLAT-156 is two. Each row is walked on its own terms - its own
    # finish, its own mass - but the ground behind the lot is the union, and
    # the same block reached by two runs is one piece of forest. Walking the
    # rows independently and emitting both wrote GLAT-156 at 2,590 plots
    # against its package's 1,233: every plot twice, which looked like a
    # methodology difference and was a missing group-by.
    walks = [L.walk(lot, deliveries, f, log=None) for lot in the_lots]
    rows, report = [], {"lots": 0, "short": 0, "edges": 0, "unreached": 0}
    for batches in L._by_lot(walks):
        lot = batches[0].lot
        report["lots"] += 1
        if any(not b.satisfied for b in batches):
            report["short"] += 1
        # Every supplier across the runs, tonnages added: the lot was fed by
        # all of them however its rows were written. Used for the mass only -
        # which months each run reaches, and with which suppliers, is decided
        # per run below.
        suppliers: dict = {}
        for b in batches:
            for k, v in b.suppliers.items():
                key = str(k).strip().upper()
                suppliers[key] = suppliers.get(key, 0) + v
        if not suppliers:
            report["unreached"] += 1
            continue
        # Collected, then reduced the way a lot package is reduced. The
        # reductions are not cosmetic: without them this wrote 4,078 plots
        # for GLAT-156 where HARP's own package for the same lot carries
        # 1,104. Publishing the wider set would have put a declaration into
        # TraceMark three times the size of the one we hand the client for
        # the same lot, which is the worst kind of divergence - both ours,
        # both defensible on their own, and contradictory.
        # Run by run, each with its own months and its own suppliers. The
        # union was wrong in a way that only showed on the tiers the
        # reach-back gates: `back` is what restricts an earlier month to
        # P1a and P1d, so taking it against the union of every run's months
        # made months non-back that were back for the run being read, and
        # admitted 62 extra P1a and P1d plots to K-317 - 5% over its
        # package, in exactly the two tiers the flag governs.
        picked: dict = {}
        for b in batches:
            own = {str(k).strip().upper(): v for k, v in b.suppliers.items()}
            span = sorted(set(b.months) | {L.months_before(m, n)
                                           for m in b.months
                                           for n in range(1, lag + 1)})
            for m in [x for x in span if x in pairs_by_month]:
                back = m not in b.months
                for feature, edge in pairs_by_month.get(m, []):
                    props = feature.get("properties") or {}
                    hit = L.lot_reaches(props, own, b.sources, back)
                    if not hit:
                        continue
                    # Keyed by the ground itself, as the package keys it.
                    # The same block reached through two suppliers, or met
                    # in two months or two runs, is one piece of forest.
                    key = json.dumps(feature.get("geometry"), sort_keys=True)
                    # The mass is the supplier's, not the plot's - see the
                    # note on SCE_LINKAGES. Where several of the lot's
                    # suppliers reach one plot the largest is written rather
                    # than a sum, because a sum of overlapping attributions
                    # is not a quantity.
                    bdt = max((suppliers.get(h, 0.0) for h in hit),
                              default=0.0)
                    if key in picked:
                        continue
                    picked[key] = (feature, edge, bdt)

        feats = []
        for n, (feature, edge, bdt) in enumerate(picked.values()):
            match = L.species_match(lot, feature.get("properties") or {})
            feats.append({
                "type": "Feature",
                "geometry": feature.get("geometry"),
                "properties": {**(feature.get("properties") or {}), **match,
                               "_edge": n}})
        # Closest species match first, because that is the order the two
        # reductions below assume: the one they keep is the one sorted first.
        feats.sort(key=lambda g: -(g["properties"].get(
            "harp_lot_species_match") or -1))
        feats = L._drop_inside_declared(feats, log=lambda *_a: None)
        feats = L._one_block_once(feats, log=lambda *_a: None)

        order = list(picked.values())
        for g in feats:
            n = (g.get("properties") or {}).get("_edge")
            if n is None:
                continue
            _feature, edge, bdt = order[n]
            row = dict(edge)
            row["batch_id"] = lot.lot_id
            row["batch_supplier_bdt"] = "{:.1f}".format(bdt)
            rows.append(row)
            report["edges"] += 1
    return rows, report


def months_wanted(args) -> list:
    """The months to export. One, several, or `A..B` as an inclusive range."""
    out = []
    for raw in args.month:
        if ".." in raw:
            lo, hi = (x.strip() for x in raw.split("..", 1))
            y, m = int(lo[:4]), int(lo[5:7])
            while "{:04d}-{:02d}".format(y, m) <= hi:
                out.append("{:04d}-{:02d}".format(y, m))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        else:
            out.append(raw.strip())
    return sorted(set(out))


# The transaction table, split by grain. The client asked for the movement
# records to be separated from the batch records, and they were already two
# different things sharing one file: a Delivery is one truck, a Reclaim or a
# Production is one lot. Shipments go with the movements - they are the
# outbound counterpart of a delivery and carry an order, not a furnish.
def kind(row: dict) -> str:
    """What a transaction row is, read from the row rather than its header.

    Headers no longer share a prefix - a shipment is keyed by its order
    number - so the type is taken from the endpoints.
    """
    frm = row.get("from_sce_type")
    if frm == SUPPLY_SOURCE:
        return "Delivery"
    if frm == BALED_STORAGE:
        return "Shipment"
    if frm == CHIP_PILE:
        return "Recipe"
    return "Production"


def grain(header: str) -> str:
    """Which file a transaction goes to. Production is lot grain; a
    delivery or a shipment is one load or one advice."""
    return "batches" if str(header).startswith("PRD-") else "deliveries"


GRAINS = ("batches", "deliveries")


def advice_month(got: dict) -> str:
    """The month a shipment advice belongs to: when the pulp shipped."""
    for key in ("ship_date", "order_date", "invoice_date"):
        iso = iso_date(got.get(key))
        if iso:
            return iso[:7]
    return ""


def group_advices(folder: str, log=print) -> dict:
    """Every advice in one folder, grouped by the month it shipped in.

    The advices arrive as a corpus of their own - one folder per customer,
    not one per month - because that is how Harmac keep them. Reading them
    out of each month's drop found one document in August and none in
    September, which looked like a parsing failure and was not: the drops do
    not contain them.
    """
    out: dict = {}
    if not folder or not os.path.isdir(folder):
        return out
    got_any = read_advices(folder, log=log)
    for got in got_any:
        month = advice_month(got)
        if not month:
            log("  advice for {} has no readable date; skipped".format(
                got.get("lot")))
            continue
        out.setdefault(month, []).append(got)
    if got_any:
        log("advices: {} read, {} with a month, across {}".format(
            len(got_any), sum(len(v) for v in out.values()),
            ", ".join(sorted(out)) or "no months"))
        scans = sum(1 for g in got_any if text(g.get("scanned")) == "True")
        if scans:
            log("  {} of them are scans with no text layer; their Ship To "
                "block is read by OCR".format(scans))
    return out


def export_month(month: str, args, added: str, statics: dict,
                 advices_by_month: dict, destinations: dict) -> dict:
    """One month. Volatile tables returned; static entities accumulated."""
    drop = os.path.join(args.intake, month)
    shelf = os.path.join(args.library, month,
                         "harvest-{}.geojson".format(month))
    register = find(drop, "SOURCE.xlsx")
    deliveries = find(drop, "*Load_Delivery*", "deliveries.*")
    lots = find(drop, "*Lot List*")

    print("\nmonth {}".format(month))
    for label, path in (("library", shelf), ("register", register),
                        ("deliveries", deliveries), ("lot list", lots)):
        print("  {:<11}{}".format(label, os.path.basename(path) if path
                                  else "NOT FOUND"))

    base, links, txns, customs = [], [], [], {}

    pairs: list = []
    if os.path.isfile(shelf):
        b, c, lk, pairs = harvest_areas(shelf, month, added)
        base += b
        links += lk
        customs["harvest_area"] = (c, CUSTOM_HARVEST_AREA)

    # From the advice corpus where one was given, otherwise out of the drop
    # as before, so a drop that does contain advices still works.
    advices = advices_by_month.get(month) if advices_by_month \
        else read_advices(drop)
    advices = advices or []
    sheets = read_lot_sheets(drop)

    # The static entities. Collected into `statics` rather than written per
    # month: the mill's plant and the discharge destinations are the same
    # entities every month, and the client asked for one master list of each
    # instead of twelve copies.
    for name, columns, rows in (
            ("supply_source", CUSTOM_SUPPLY_SOURCE,
             supply_sources(register, month, added) if register
             else ([], [])),
            ("chip_pile", CUSTOM_CHIP_PILE,
             chip_piles(deliveries, month, added) if deliveries else ([], [])),
            ("baled_storage", CUSTOM_BALED_STORAGE,
             baled_storage(sheets, month, added) if sheets else ([], [])),
            ("port_discharge", CUSTOM_PORT,
             ports(advices, month, added, destinations) if advices
             else ([], []))):
        b, c = rows
        bucket = statics.setdefault(name, {"columns": columns, "base": {},
                                           "custom": {}})
        for row in b:
            bucket["base"].setdefault(row["sce_id"], row)
        for row in c:
            seen = bucket["custom"].get(row["sce_id"])
            bucket["custom"][row["sce_id"]] = merge_static(seen, row)

    if deliveries:
        txns += delivery_transactions(deliveries, month, added)
    if lots:
        txns += production_transactions(lots, month, added)
    if advices:
        txns += shipment_transactions(advices, month, added, destinations)

    for name, (rows, columns) in customs.items():
        out = os.path.join(args.out, month)
        os.makedirs(out, exist_ok=True)
        write(os.path.join(out, "sce_custom_{}.csv".format(name)),
              rows, columns)

    kinds: dict = {}
    for r in txns:
        kinds[kind(r)] = kinds.get(kind(r), 0) + 1
    print("  entities {:,} | graph edges {:,} | transactions {:,} "
          "({})".format(len(base), len(links), len(txns),
                        ", ".join("{} {:,}".format(k, v)
                                  for k, v in sorted(kinds.items()))))
    # The 200% cut is not computed here. It reaches back into months either
    # side of this one, so it cannot be done until every month in the export
    # has been loaded - see the second pass in main().
    return {"base": base, "links": links, "txns": txns, "pairs": pairs,
            "lot_list": lots}


def merge_static(old: dict | None, new: dict) -> dict:
    """One static entity seen in two months, as a single row.

    Earliest first_seen, latest last_seen, counts added, and the semicolon
    lists unioned. Taking the later month wholesale would make the master
    list describe only the last month it ran, which is the thing the master
    list exists to avoid.
    """
    if not old:
        return new
    out = dict(old)
    for key, value in new.items():
        if key == "first_seen":
            out[key] = min(out.get(key, value), value)
        elif key == "last_seen":
            out[key] = max(out.get(key, value), value)
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = out.get(key, 0) + value
        elif key in ("species_seen", "bay", "stored_in", "spellings_seen"):
            sep = " | " if key == "spellings_seen" else "; "
            parts = set()
            for side in (out.get(key, ""), value):
                parts |= {p.strip() for p in str(side).split(sep.strip())
                          if p.strip()}
            out[key] = sep.join(sorted(parts))
        elif not out.get(key):
            out[key] = value
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("month", nargs="+",
                    help="months to export: 2026-08, or 2026-01..2026-09")
    ap.add_argument("--intake", default="data/intake/monthly")
    ap.add_argument("--library", default="harp-library")
    ap.add_argument("--out", default="data/outbox/tracemark")
    ap.add_argument("--advices", default="",
                    help="folder of shipment advices, searched recursively; "
                         "they are grouped by ship date, not by drop")
    args = ap.parse_args()

    added = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    os.makedirs(args.out, exist_ok=True)
    wanted = months_wanted(args)
    print("exporting {} month(s): {}".format(len(wanted), ", ".join(wanted)))

    advices_by_month = group_advices(args.advices)
    # One destination per consignee for the whole export - see
    # resolve_destinations.
    destinations = resolve_destinations(
        [a for month in advices_by_month for a in advices_by_month[month]])

    statics: dict = {}
    base: list = []
    links: list = []
    txns: list = []
    loaded: dict = {}
    for month in wanted:
        got = export_month(month, args, added, statics, advices_by_month,
                           destinations)
        base += got["base"]
        txns += got["txns"]
        loaded[month] = got
        links += got["links"]

    # Second pass: the 200% cut. Every month's shelf is loaded by now, so a
    # lot can reach back into the months before it the way its lot package
    # does. One month on its own cannot, which is why this is not inside
    # export_month.
    pairs_by_month = {m: got["pairs"] for m, got in loaded.items()}
    print("\n{}".format("-" * 66))
    print("the 200% cut, lot by lot")
    for month in wanted:
        got = loaded[month]
        if not got["lot_list"] or not got["pairs"]:
            continue
        rows, rep = batch_linkages(pairs_by_month, got["lot_list"],
                                   args.intake, month)
        got["links"] = got["links"] + rows
        links += rows
        if rep:
            print("  {}  {lots} lots, {short} short, {edges:,} "
                  "linkages".format(month, **rep))

    for month in wanted:
        out = os.path.join(args.out, month)
        os.makedirs(out, exist_ok=True)
        write(os.path.join(out, "sce_linkages.csv"), loaded[month]["links"],
              SCE_LINKAGES)
        for g in GRAINS:
            rows = [r for r in loaded[month]["txns"]
                    if grain(r["transaction_header"]) == g]
            write(os.path.join(out, "transaction_{}.csv".format(g)),
                  rows, TRANSACTION)

    # The catch-all baled storage, beside whatever warehouses were named.
    b, c = bale_entity(added)
    bucket = statics.setdefault("baled_storage", {
        "columns": CUSTOM_BALED_STORAGE, "base": {}, "custom": {}})
    for row in b:
        bucket["base"].setdefault(row["sce_id"], row)
    for row in c:
        bucket["custom"].setdefault(row["sce_id"], row)

    # The digesters, which come from the data model and not from any month.
    b, c = storage_entities(added)
    bucket = statics.setdefault("storage", {"columns": CUSTOM_STORAGE,
                                            "base": {}, "custom": {}})
    for row in b:
        bucket["base"].setdefault(row["sce_id"], row)
    for row in c:
        bucket["custom"].setdefault(row["sce_id"], row)

    # One sce_base for every entity in every month exported, and one
    # sce_custom per level. Harvest areas and supply sources carry their
    # month in the key so nothing collides; the static levels appear once.
    for bucket in statics.values():
        base += list(bucket["base"].values())
    write(os.path.join(args.out, "sce_base.csv"), base, SCE_BASE)
    for name, bucket in sorted(statics.items()):
        write(os.path.join(args.out, "sce_custom_{}.csv".format(name)),
              list(bucket["custom"].values()), bucket["columns"])

    print("\n{}".format("-" * 66))
    by_type: dict = {}
    for r in base:
        by_type[r["sce_type"]] = by_type.get(r["sce_type"], 0) + 1
    print("sce_base               {:>8,} rows".format(len(base)))
    for t in (HARVEST_AREA, SUPPLY_SOURCE, CHIP_PILE, DIGESTER,
              BALED_STORAGE, PORT_DISCHARGE):
        if by_type.get(t):
            print("  {:<20} {:>8,}".format(t, by_type[t]))
    graph = sum(1 for r in links if not r.get("batch_id"))
    print("sce_linkages           {:>8,} rows".format(len(links)))
    print("  {:<20} {:>8,}  the entity graph".format("no batch", graph))
    print("  {:<20} {:>8,}  the 200% cut, per lot".format(
        "batch-scoped", len(links) - graph))
    print("transactions           {:>8,} rows".format(len(txns)))
    kinds: dict = {}
    for r in txns:
        kinds[kind(r)] = kinds.get(kind(r), 0) + 1
    for label, note in (
            ("Delivery", "one load, from the mill's own LIMS"),
            ("Production", "one lot, from the lot list"),
            ("Recipe", "lines on the Production batch, from the furnish"),
            ("Shipment", "one advice")):
        print("  {:<20} {:>8,}  {}".format(label, kinds.get(label, 0), note))
    print("  {:<20} {:>8,}  written as linkages, not transactions".format(
        "Acquisition", graph))

    # Every endpoint a transaction or a linkage names should have a row in
    # sce_base. Checked here rather than discovered by whoever loads the
    # tables, which is the only kind of check worth having.
    known = {r["sce_id"] for r in base}
    dangling: dict = {}
    for r in txns:
        for side in ("from", "to"):
            sid = r.get("{}_sce_id".format(side))
            if sid and sid not in known:
                dangling[sid] = dangling.get(sid, 0) + 1
    for r in links:
        for side in ("upstream", "downstream"):
            sid = r.get("{}_sce_id".format(side))
            if sid and sid not in known:
                dangling[sid] = dangling.get(sid, 0) + 1
    empty = sum(1 for r in txns if not r.get("shipment_date"))
    print()
    if dangling:
        print("{} endpoint(s) name an entity with no row in "
              "sce_base:".format(sum(dangling.values())))
        for sid, n in sorted(dangling.items(), key=lambda kv: -kv[1])[:8]:
            print("    {:<44} x{}".format(sid[:44], n))
    else:
        print("every endpoint resolves to a row in sce_base")
    # shipment_date is NOT NULL in the schema, so an empty one is a reject
    # and not a cosmetic gap.
    print("{} transaction(s) with no shipment_date".format(empty)
          if empty else "every transaction carries a shipment_date")

    print("\nwritten to {}".format(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
