#!/usr/bin/env python3
"""Write a month of HARP output as the tables TraceMark ingests.

    python tracemark_export.py <month> --intake <dir> --library <dir> --out <dir>
    python tracemark_export.py 2026-06

Five CSVs, one per table, as set out in the ingestion schema document:

    supply_source.csv         who each supplier is, from SOURCE.xlsx
    harvest_area.csv          sce_base rows, one per area per supplier
    inbound_transaction.csv   one per chip delivery load
    production_lot.csv        one per lot, from the lot list
    shipment.csv              one per shipment, where an advice exists

A sample, not the finished article. It exists so the first load into
TraceMark is a load rather than a build, and so the mapping problems surface
here rather than in front of whoever is loading it.

THE ENTITY KEY
    <month>:<supplier>:<production place>

    Deterministic: rebuilding a month reproduces the same key for the same
    ground, so transactions are not orphaned. Not a geometry hash, which
    moves whenever cleaning alters a boundary. Not a sequential index, which
    shifts for every row after an insertion.

THE SUPPLIER JOIN
    harp_delivery_suppliers, not harp_supplier_code. All 38 of June's
    delivery suppliers are valid SUPPIDs in the register; only 22 of its 125
    supplier codes are, the rest being tenure client numbers and licence
    identifiers.

A harvest area reached through several suppliers is written once per
supplier. 518 of June's 3,257 features are in that position, so the table is
larger than the month: 5,479 rows.
"""

from __future__ import annotations

import argparse
import csv
import glob
import json
import os
from datetime import datetime, timezone

MILL = "Harmac Pacific, Nanaimo"

# tier → (sce_type, GeospatialValid). Proposed, not confirmed with TraceMark.
TIERS = {
    "P1a": ("CutBlock", "HIGH"),
    "P1b": ("Parcel", "HIGH"),
    "P1c": ("Parcel", "HIGH"),
    "P1d": ("DeclaredArea", "HIGH"),
    "P2b": ("DetectedBlock", "MEDIUM"),
    "P3b": ("DetectedBlock", "LOW"),
    "P4": ("Unresolved", "LOW"),
}


def find(folder: str, *patterns) -> str:
    """The first file under folder matching any pattern."""
    for p in patterns:
        hit = sorted(glob.glob(os.path.join(folder, "**", p), recursive=True))
        if hit:
            return hit[0]
    return ""


def read_table(path: str, skip_label_row: bool = True):
    """A Harmac export as rows of dicts.

    Their exports carry a second header row of human labels beneath the real
    one - SOURCE.xlsx reads "Source ID", "Supp ID" - and a leading column
    named for the export itself. Both are dropped.
    """
    import pandas as pd
    if path.lower().endswith((".xlsx", ".xls")):
        frame = pd.read_excel(path, header=0,
                              skiprows=[1] if skip_label_row else None)
    else:
        frame = pd.read_csv(path, header=0,
                            skiprows=[1] if skip_label_row else None,
                            low_memory=False, encoding="latin-1")
    frame = frame.drop(columns=[c for c in frame.columns
                                if str(c).startswith("[#")], errors="ignore")
    frame.columns = [str(c).strip() for c in frame.columns]
    return frame


def text(value) -> str:
    """A cell as text, with an empty cell empty rather than the word nan."""
    if value is None or value != value:
        return ""
    out = str(value).strip()
    return "" if out.lower() in ("nan", "nat", "none") else out


def suppliers_of(props: dict) -> list:
    """Every supplier this area could have been delivered through."""
    raw = props.get("harp_delivery_suppliers")
    if isinstance(raw, list):
        return [str(s).strip() for s in raw if str(s).strip()]
    try:
        return [str(s).strip() for s in json.loads(raw or "[]") if str(s).strip()]
    except Exception:
        return [s.strip() for s in str(raw or "").split(";") if s.strip()]


def write(path: str, rows: list, columns: list) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# ── the tables ─────────────────────────────────────────────────────────────

SUPPLY_SOURCE = ["source_id", "supplier_code", "name", "origin_type",
                 "product_type", "delivery_type", "is_purchase", "is_harvest",
                 "jurisdiction", "operating_region", "source_type",
                 "latitude", "longitude", "tenure", "unit_id", "issued_for"]


def supply_source(path: str, month: str) -> list:
    """Who each supplier is. Reference data, replaced whole each month.

    The register is an index of suppliers rather than a record of a month:
    September's copy holds 278 rows against July's 280, with 17 added and 19
    removed. Every source July's deliveries reference is still present, so
    replacing it is safe - but it is reissued per month and stamped, so that
    a later question about which register explained a month can be answered.
    """
    rows = []
    for _, r in read_table(path).iterrows():
        if not text(r.get("SOURCEID")):
            continue
        rows.append({
            "source_id": text(r.get("SOURCEID")),
            "supplier_code": text(r.get("SUPPID")),
            "name": text(r.get("NAME")),
            "origin_type": text(r.get("ORIGIN_TYPE")),
            "product_type": text(r.get("PRODUCT_TYPE")),
            "delivery_type": text(r.get("DELIVERY_TYPE")),
            "is_purchase": text(r.get("IS_PURCHASE")),
            "is_harvest": text(r.get("IS_HARVEST")),
            "jurisdiction": text(r.get("STATEID")),
            "operating_region": text(r.get("Operating_Region")),
            "source_type": text(r.get("SOURCE_TYPE")),
            "latitude": text(r.get("LATITUDE")),
            "longitude": text(r.get("LONGITUDE")),
            "tenure": text(r.get("TENURE")),
            "unit_id": text(r.get("UNITID")),
            "issued_for": month,
        })
    return rows


HARVEST_AREA = [
    # as sce_base has them
    "sce_id", "batch_ID", "sce_type", "eudr_sub_type", "sce_source",
    "commodity", "chip_id", "chip_date", "idx", "date_added",
    "DestinationMill", "country", "province", "district",
    "GeospatialValid", "GeospatialValid_type", "geo",
    # the EUDR declaration fields, which sce_base has no column for
    "producer_name", "production_place", "area_ha",
    "harvest_start", "harvest_end", "species",
    # what a provenance record needs and sce_base does not carry
    "resolution_tier", "link_basis", "harvest_date_basis", "species_basis",
    "estimated_values", "data_note",
]


def harvest_area(path: str, month: str, added: str) -> list:
    """One row per harvest area per supplier.

    An area reached through several suppliers is written once for each,
    because a batch has to stand on its own: picking one supplier would
    assert something the data does not support, and listing them in a field
    would make every consumer understand our list semantics.
    """
    with open(path, encoding="utf-8") as fh:
        features = json.load(fh).get("features", [])

    # A place name is numbered within its own month, and the library does
    # not make them unique: June carries GU3008-0002_002 twice, on 0.02 ha and
    # 1.96 ha of different ground. The key has to be unique even where the
    # name is not, so a repeat takes the next free number.
    taken: set = set()

    rows, idx = [], 0
    for feature in features:
        props = feature.get("properties") or {}
        geom = feature.get("geometry") or {}
        tier = text(props.get("harp_tier"))
        sce_type, valid = TIERS.get(tier, ("Unresolved", "LOW"))
        place = text(props.get("ProductionPlace"))
        for supplier in suppliers_of(props) or [""]:
            idx += 1
            key = "{}:{}:{}".format(month, supplier, place)
            if key in taken:
                n = 2
                while "{}-{:04d}".format(key, n) in taken:
                    n += 1
                key = "{}-{:04d}".format(key, n)
            taken.add(key)
            rows.append({
                "sce_id": key,
                "batch_ID": "{}-{}".format(supplier, month),
                "sce_type": sce_type,
                "eudr_sub_type": ("Lat_long" if geom.get("type") == "Point"
                                  else "parcel"),
                "sce_source": supplier,
                "commodity": "Wood",
                "chip_id": text(props.get("harp_timber_mark")
                                or props.get("harp_key")),
                "chip_date": text(props.get("HarvestEndDate")),
                "idx": idx,
                "date_added": added,
                "DestinationMill": MILL,
                "country": text(props.get("ProducerCountry")),
                "province": text(props.get("harp_jurisdiction")),
                "district": text(props.get("harp_district")),
                "GeospatialValid": valid,
                "GeospatialValid_type": text(props.get("harp_evidence")),
                "geo": json.dumps(geom),
                "producer_name": text(props.get("ProducerName")),
                "production_place": place,
                "area_ha": text(props.get("Area")),
                "harvest_start": text(props.get("HarvestStartDate")),
                "harvest_end": text(props.get("HarvestEndDate")),
                "species": text(props.get("harp_species")),
                "resolution_tier": tier,
                "link_basis": text(props.get("harp_delivery_basis")),
                "harvest_date_basis": text(props.get("harp_harvest_basis")),
                "species_basis": text(props.get("harp_species_basis")),
                "estimated_values": text(props.get("harp_estimated")),
                "data_note": text(props.get("harp_data_note")),
            })
    return rows


INBOUND = ["load_id", "date_in", "supplier_code", "source_id", "batch_ID",
           "species_id", "species_name", "bdt", "vu", "m3",
           "delivery_method", "ws_ticket", "truck", "dry_pct",
           "supplier_name", "source_name"]


def inbound(path: str, month: str) -> list:
    """One row per chip delivery load. The transactional record.

    batch_ID is the join: a delivery points at its supplier's batch of
    harvest areas for that month, which is the whole of the inbound link.
    """
    rows = []
    for _, r in read_table(path).iterrows():
        supplier = text(r.get("SUPPID"))
        if not supplier:
            continue
        rows.append({
            "load_id": text(r.get("LOADID")),
            "date_in": text(r.get("DATE_IN"))[:10],
            "supplier_code": supplier,
            "source_id": text(r.get("SOURCEID")),
            "batch_ID": "{}-{}".format(supplier, month),
            "species_id": text(r.get("SPECIESID")),
            "species_name": text(r.get("SP_NAME")),
            "bdt": text(r.get("BDT")),
            "vu": text(r.get("VU")),
            "m3": text(r.get("M3")),
            "delivery_method": text(r.get("DELIVERY_METHOD")),
            "ws_ticket": text(r.get("WS_TICKET")),
            "truck": text(r.get("TRUCK")),
            "dry_pct": text(r.get("DRY_PCT")),
            "supplier_name": text(r.get("SUPP_NAME")),
            "source_name": text(r.get("SOURCE_NAME")),
        })
    return rows


LOT = ["lot_id", "produced_from", "produced_to", "disposition_ref",
       "customer", "air_dry_kg", "gross_kg", "specification",
       "pct_dfir", "pct_hembal", "pct_rcedar", "runs", "month"]


def production_lot(path: str, month: str) -> list:
    """One row per lot, with a count of the runs it was made in.

    A lot is often several rows: SEN-289 is four runs in January, GLAT-156
    two in July. They are the same lot made in stages, so they are gathered
    here, and a field that one row left blank is taken from whichever row
    has it.
    """
    frame = read_table(path, skip_label_row=False)
    seen: dict = {}
    for _, r in frame.iterrows():
        lot = text(r.get("Lot ID"))
        if not lot:
            continue
        row = seen.setdefault(lot.upper(), {
            "lot_id": lot, "runs": 0, "month": month,
            "air_dry_kg": 0.0, "gross_kg": 0.0})
        row["runs"] += 1
        for name, column in (("disposition_ref", "In Dispo"),
                             ("customer", "End User Name"),
                             ("specification", "Spec Name"),
                             ("pct_dfir", "DFIR"),
                             ("pct_hembal", "HEMBAL"),
                             ("pct_rcedar", "RCEDAR")):
            if not row.get(name):
                row[name] = text(r.get(column))
        for name, column in (("air_dry_kg", "Inv Wt (kg)"),
                             ("gross_kg", "Grs Wt (kg)")):
            try:
                row[name] += float(r.get(column) or 0)
            except (TypeError, ValueError):
                pass
        start, end = text(r.get("Earliest Prod Time")), text(r.get("Latest Prod Time"))
        if start and (not row.get("produced_from") or start < row["produced_from"]):
            row["produced_from"] = start
        if end and (not row.get("produced_to") or end > row["produced_to"]):
            row["produced_to"] = end
    return list(seen.values())


SHIPMENT = ["shipment_id", "lot_id", "ship_item", "ship_date", "customer",
            "ship_to", "voyage_no", "voyage_code", "bales", "units",
            "air_dry_pct", "gross_kg", "admt", "pulp_spec", "order_date",
            "order_status", "invoice_no", "customer_po", "sales_order",
            "warehouse", "customer_mark", "from_scan", "month"]


def shipment(folder: str, month: str, log=print) -> list:
    """One row per shipment, from the mill's advices.

    The advice is the only document that says a lot left the mill, so this is
    the only source for the outbound transaction. A month has one per lot
    shipped, and they arrive late - a lot made in July ships in August - so
    they are filed under the month the lot was produced rather than the month
    it sailed.
    """
    try:
        import shipment_advice
    except ImportError:
        log("  shipment_advice.py not beside this script; no shipment table")
        return []

    rows: list = []
    seen: set = set()
    for path in sorted(glob.glob(os.path.join(folder, "**", "*.pdf"),
                                 recursive=True)):
        try:
            if not shipment_advice.looks_like(path):
                continue
            got = shipment_advice.read(path, log=log)
        except Exception as exc:
            log("  could not read {}: {}".format(os.path.basename(path),
                                                 str(exc)[:50]))
            continue
        if not got.get("lot"):
            continue
        # One row per lot and order. The same advice is sometimes filed twice
        # under different names - the mill's own and a renamed copy.
        key = (got.get("lot"), got.get("order_no"))
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "shipment_id": got.get("order_no") or "",
            "lot_id": got.get("lot"),
            "ship_item": got.get("ship_item") or "",
            "ship_date": got.get("ship_date") or "",
            "customer": got.get("customer") or "",
            "ship_to": got.get("ship_to") or "",
            "voyage_no": got.get("voyage_no") or "",
            "voyage_code": got.get("voyage_code") or "",
            "bales": got.get("bales") or "",
            "units": got.get("units") or "",
            "air_dry_pct": got.get("air_dry_pct") or "",
            "gross_kg": got.get("gross_kg") or "",
            "admt": got.get("admt") or "",
            "pulp_spec": got.get("pulp_spec") or "",
            "order_date": got.get("order_date") or "",
            "order_status": got.get("order_status") or "",
            "invoice_no": got.get("invoice_no") or "",
            "customer_po": got.get("customer_po") or "",
            "sales_order": got.get("sales_order") or "",
            "warehouse": got.get("warehouse") or "",
            "customer_mark": got.get("customer_mark") or "",
            "from_scan": "yes" if got.get("scanned") else "",
            "month": month,
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("month", help="the month to export, YYYY-MM")
    ap.add_argument("--intake", default="data/intake/monthly")
    ap.add_argument("--library", default="harp-library")
    ap.add_argument("--out", default="data/outbox/tracemark")
    args = ap.parse_args()

    month = args.month
    drop = os.path.join(args.intake, month)
    added = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    out = os.path.join(args.out, month)
    os.makedirs(out, exist_ok=True)

    shelf = os.path.join(args.library, month, "harvest-{}.geojson".format(month))
    register = find(drop, "SOURCE.xlsx")
    deliveries = find(drop, "*Load_Delivery*", "deliveries.*")
    lots = find(drop, "*Lot List*")

    print("month {}".format(month))
    for label, path in (("library", shelf), ("register", register),
                        ("deliveries", deliveries), ("lot list", lots)):
        print("  {:<11}{}".format(label, os.path.basename(path) if path
                                  else "NOT FOUND"))
    print()

    if register:
        rows = supply_source(register, month)
        write(os.path.join(out, "supply_source.csv"), rows, SUPPLY_SOURCE)
        print("  supply_source        {:>7,} rows".format(len(rows)))

    if os.path.isfile(shelf):
        rows = harvest_area(shelf, month, added)
        write(os.path.join(out, "harvest_area.csv"), rows, HARVEST_AREA)
        batches = len({r["batch_ID"] for r in rows})
        print("  harvest_area         {:>7,} rows  in {} batch(es)".format(
            len(rows), batches))

    if deliveries:
        rows = inbound(deliveries, month)
        write(os.path.join(out, "inbound_transaction.csv"), rows, INBOUND)
        print("  inbound_transaction  {:>7,} rows".format(len(rows)))

    if lots:
        rows = production_lot(lots, month)
        write(os.path.join(out, "production_lot.csv"), rows, LOT)
        print("  production_lot       {:>7,} rows".format(len(rows)))

    rows = shipment(drop, month)
    if rows:
        write(os.path.join(out, "shipment.csv"), rows, SHIPMENT)
        scans = sum(1 for r in rows if r["from_scan"])
        print("  shipment             {:>7,} rows{}".format(
            len(rows), "  ({} read by OCR)".format(scans) if scans else ""))
    else:
        print("  shipment                   0 rows  no advices in this drop")

    print("\nwritten to {}".format(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
