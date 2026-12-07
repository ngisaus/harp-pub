"""The provenance record that heads a lot package.

A lot package is geometry: every harvest area the lot's fibre could have come
through. On its own it says nothing about which lot, made when, of what, for
whom. This is that - a block at the head of the file naming the lot, the mill,
the product, what it is made of, and how the areas below it were arrived at.

Three sources, and nothing is invented between them:

    the lot list        the identifier, the customer, the production window,
                        the reported furnish
    the walkback        how far back it reached, which months and suppliers
                        it touched, how many areas answered
    the details sheet   the mill's own record - disposition, weights as
                        shipped, bales and units, where it is stored, and the
                        furnish as the lab measured it

and a profile file for what none of them can know: who the producer is, what
the statement says, the HS code, the certifications. Those are the same on
every lot and are written once.

A field nobody supplies is left out rather than written empty. A record that
says less is honest; a record with blanks where a customer expects a vessel
name is not.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime

# What a lot's furnish is called, in the order a reader expects.
GROUPS = ("DFIR", "HEMBAL", "RCEDAR")


def _clean(value):
    """Drop what nobody supplied, at any depth.

    An empty string, an empty list, a dict whose every field was missing -
    all of it goes, so the record carries what is known and says nothing
    about the rest.
    """
    if isinstance(value, dict):
        out = {k: _clean(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in (None, "", {}, [])}
    if isinstance(value, list):
        out = [_clean(v) for v in value]
        return [v for v in out if v not in (None, "", {}, [])]
    if isinstance(value, str):
        return value.strip() or None
    return value


def load_profile(path: str, log=print) -> dict:
    """The fixed parts, from a YAML file. Missing is not an error."""
    if not path:
        return {}
    if not os.path.isfile(path):
        log("  no provenance profile at {} - the record will carry only what "
            "the lot and its details sheet provide".format(path))
        return {}
    import yaml
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _composition(lot, details: dict, profile: dict) -> dict:
    """What the lot is made of, measured where the mill measured it.

    The lab tests every lot and the lot list reports a split; where both
    exist they have agreed, and the measured one is used because it is the
    reading rather than the rounding.
    """
    measured = (details or {}).get("furnish") or {}
    reported = {g: round(100.0 * (lot.species.get(g, 0.0)), 2)
                for g in GROUPS}
    names = (profile.get("pulp_groups") or {})
    used = measured or reported
    basis = ("percent air-dry furnish, as measured in the mill's lot tests"
             if measured else
             "percent air-dry furnish, as reported on the lot list")
    parts = []
    for group in GROUPS:
        if group not in used:
            continue
        entry = {"sourceCode": group, "percent": round(used[group], 2)}
        entry.update(names.get(group) or {})
        parts.append(entry)
    return {"basis": basis, "components": parts}


def _weights(details: dict) -> dict:
    """The weights the mill recorded, and only those.

    A unit with no number beside it is not a weight - it reads like a field
    the reader failed at rather than one the mill never gave.
    """
    out = {}
    for name, key in (("airDry", "invoice_kg"), ("gross", "gross_kg"),
                      ("shipping", "shipping_kg")):
        value = (details or {}).get(key)
        if value not in (None, ""):
            out[name] = {"value": value, "unit": "kg"}
    return out


def _period(lot, details: dict, profile: dict) -> dict:
    return {"start": str(lot.earliest), "end": str(lot.latest),
            "timezone": profile.get("timezone")}


def _validation(checked: dict) -> dict:
    """What the package was checked against, said once.

    The reader wants to know it was checked and by what, not the findings -
    those are ours to act on, and a list of them in a customer's document
    invites a conversation about rules rather than about origin.
    """
    if not checked or not checked.get("checked"):
        return {}
    try:
        from eudr_geojson import __version__ as checker
    except Exception:
        checker = ""
    try:
        from eudr_clean import __version__ as cleaner
    except Exception:
        cleaner = ""
    return {
        "standard": "NGIS EUDR geometry standard",
        "validatedWith": "eudr_geojson {}".format(checker) if checker else None,
        "cleanedWith": "eudr_clean {}".format(cleaner) if cleaner else None,
        "result": "passed" if checked.get("ok") else "not passed",
    }


def _shipment(advice: dict) -> dict:
    """What the mill's advice says about the shipment.

    The six references the record could not carry until now - the invoice,
    the customer's order, the vessel, where it went, when it sailed, and the
    mark the customer knows it by. They are on the shipping paperwork rather
    than in anything else the intake holds, which is why they were absent.
    """
    if not advice:
        return {}
    return {
        "shippedOn": advice.get("ship_date"),
        "invoiceNumber": advice.get("invoice_no"),
        "customerOrder": advice.get("customer_po")
                         or advice.get("sales_order"),
        "customerMark": advice.get("customer_mark"),
        "vessel": advice.get("voyage_code"),
        "voyageNumber": advice.get("voyage_no"),
        "destination": advice.get("ship_to"),
        "shippedQuantity": {"value": advice.get("admt"), "unit": "ADMT"}
                           if advice.get("admt") else None,
        "grossWeight": {"value": advice.get("gross_kg"), "unit": "kg"}
                       if advice.get("gross_kg") else None,
    }


def _walkback_cover(batches, target) -> dict:
    """What the walkback reached against what it aims for.

    A lot whose deliveries run out before twice the lot is covered used to
    say it covered the target anyway. Now it says how far it got and flags
    itself short (Michael, 1 Dec)."""
    target = float(target or 200)
    worst = None
    short: dict = {}
    for b in batches:
        for sp, need in (getattr(b, "required_bdt", None) or {}).items():
            if need and need > 0:
                got = (getattr(b, "covered_bdt", None) or {}).get(sp, 0.0)
                pct = min(target, target * got / need)
                worst = pct if worst is None else min(worst, pct)
        for sp, v in (getattr(b, "short", None) or {}).items():
            short[sp] = round(short.get(sp, 0.0) + v, 1)
    shown = int(target) if target.is_integer() else target
    out = {"targetPercentOfLot": shown,
           "coversPercentOfLot": shown if worst is None or not short
           else round(worst, 1)}
    if short:
        out["short"] = True
        out["shortBySpeciesBDT"] = short
    return out


def build(lot, batches: list, features: list, details: dict,
          profile: dict, months: list, suppliers: dict,
          harp_version: str = "", validation: dict | None = None,
          advice: dict | None = None, log=print) -> dict:
    """The record for one lot."""
    details = details or {}
    profile = profile or {}
    advice = advice or {}
    # The advice prints the disposition (its order number), bales, units and
    # air-dry percent as shipped. Without the details sheet they come from it.
    def shipped(key):
        value = details.get(key)
        return value if value is not None else advice.get(key)

    countries: dict = {}
    kinds: set = set()
    area = 0.0
    for f in features:
        p = f.get("properties") or {}
        c = str(p.get("ProducerCountry") or "").strip()
        if c:
            countries[c] = countries.get(c, 0) + 1
        kind = (f.get("geometry") or {}).get("type")
        if kind:
            kinds.add(kind)
        try:
            area += float(p.get("Area") or 0)
        except (TypeError, ValueError):
            pass

    record = {
        "record": {
            "recordType": "Lot Traceability & Provenance Record",
            "schemaVersion": "1.1",
            "recordId": str(uuid.uuid4()),
            "language": "EN",
            "written": datetime.now().isoformat(timespec="seconds"),
            "writtenBy": "HARP {}".format(harp_version) if harp_version
                         else None,
            "preparedBy": profile.get("prepared_by"),
            "statement": profile.get("statement"),
        },
        "lot": {
            "lotId": lot.lot_id,
            "dispositionReference": details.get("loaded_to_dispo")
                                    or details.get("reserved_for_dispo")
                                    or advice.get("order_no"),
            "millLotNo": details.get("lot_no"),
            "endUser": lot.customer,
            "specification": lot.spec_name,
            "productionPeriod": _period(lot, details, profile),
            "runs": [{"start": str(b.lot.earliest), "end": str(b.lot.latest),
                      "airDryTonnes": round(b.lot.adt, 1)}
                     for b in batches] if len(batches) > 1 else None,
            "reportedWeights": _weights(details),
            "airDryPercent": shipped("air_dry_pct"),
            "storage": {"warehouse": details.get("warehouse"),
                        "bay": details.get("bay")},
            "shipment": _shipment(advice),
        },
        "product": {
            "description": profile.get("product_description"),
            "commodity": profile.get("commodity"),
            "hsCode": profile.get("hs_code"),
            "grade": details.get("grade") or lot.spec_name,
            "quantity": {"value": round(sum(b.lot.adt for b in batches), 2),
                         "unit": "ADMT", "basis": "air-dry metric tonnes"},
            "unitCount": {"bales": shipped("bales"),
                          "units": shipped("units")},
            # Every country the walkback reached, largest share first, as
            # one string ("CA" or "CA, US") so the field keeps its type.
            # It used to name only the largest (Michael, 1 Dec).
            "countryOfOrigin": (", ".join(sorted(
                countries, key=lambda c: (-countries[c], c)))
                if countries else None),
        },
        "materialComposition": _composition(lot, details, profile),
        "parties": {
            "producer": profile.get("producer"),
            "operator": profile.get("operator") or profile.get("producer"),
            "recordPreparedBy": profile.get("prepared_by"),
        },
        "traceability": {
            "method": "HARP - Harvest Area Resolution Pipeline",
            "summary": profile.get("traceability_summary"),
            "resolutionBasis": profile.get("resolution_basis"),
            "walkback": _walkback_cover(batches,
                                        profile.get("walkback_percent", 200)) | {
                "reachedBackTo": str(min(b.reached for b in batches)),
                "months": sorted(months),
                "supplierCount": len(suppliers),
                "deliveryLoads": sum(len(b.deliveries) for b in batches),
            },
            "sourceDatasets": profile.get("source_datasets"),
            "coordinateReferenceSystem": "EPSG:4326 (WGS 84)",
            "resolutionNote": profile.get("resolution_note"),
        },
        "provenanceCoverage": {
            "featureCount": len(features),
            "geometryTypes": sorted(kinds),
            "countryBreakdown": countries,
            "areaRepresentedHa": round(area, 1),
            "estimatedValues": sum(
                1 for f in features
                if (f.get("properties") or {}).get("harp_estimated")),
            "coverageDescription": profile.get("coverage_description"),
            "validation": _validation(validation or {}),
        },
        "supportingEvidence": profile.get("supporting_evidence"),
    }

    record = _clean(record)
    if not details:
        # Its own line, because the fix is not the profile: the sheet is a
        # file, and it belongs in the month's intake folder.
        missing = ("warehouse, bay, mill lot number, reported weights or "
                   "measured furnish" if advice else
                   "disposition, weights, bales or measured furnish")
        log("  no lot details sheet for {} - the record carries no {}. Put "
            "the mill's sheet in the month's intake folder to "
            "include them.".format(lot.lot_id, missing))
    from_profile = [name for name, present in (
        ("the producer and operator", bool(record.get("parties"))),
        ("the statement and disclaimer",
         bool((record.get("record") or {}).get("statement"))),
        ("the product description", bool(profile.get("product_description"))),
    ) if not present]
    if from_profile:
        log("  the record is written without {} - add them to the "
            "provenance profile".format(", and ".join(from_profile)))
    return record
