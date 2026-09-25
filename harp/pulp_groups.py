"""Species to the mill's three pulp groups.

    from harp import pulp_groups
    table = pulp_groups.load(cfg)
    pulp_groups.of_code("SPF", table)          # "DFIR"
    pulp_groups.rollup(structured, table)      # {"DFIR": 61.0, "HEMBAL": 39.0}

WHY THIS EXISTS
---------------
Species is written four different ways across the chain. A production lot is
measured in three pulp groups - DFIR, HEMBAL, RCEDAR - summing to a hundred.
The chip delivery record and the log scale returns use scale codes - FI, HE,
CE, SPF. The library carries species by common name and genus, from a raster,
a producer, or the mill's own scale.

The lot walkback matches a lot's split against deliveries, and a lookback
will match it against the library. Neither can do that without one
translation, applied the same way everywhere. This is it.

TWO QUESTIONS, KEPT APART
-------------------------
What a tree is - its genus - decides the HS code on the declaration, and lives
in species.py. Which pile the mill puts it in decides the pulp group, and
lives here. They usually agree and sometimes do not: whitewood is hemlock by
genus, so it is declared as hemlock, but the mill mixes it into the fir pile,
so it walks back as DFIR.

HOW AN ENTRY IS PLACED
----------------------
Most specific first: a scale code, then a genus, then a word in a common name,
then the default. The default is DFIR because the fir pile is where the mill
puts whatever does not go to hemlock-balsam or cedar.

The true firs are Abies, which is balsam, and go to HEMBAL. Douglas-fir is
Pseudotsuga and goes to DFIR. That one distinction is most of the table.

The table is `harp/reference/species_groups.csv`, and changes there take
effect without touching code.
"""

from __future__ import annotations

import csv
import json

GROUPS = ("DFIR", "HEMBAL", "RCEDAR")
DEFAULT = "DFIR"


def load(cfg=None, path: str = "") -> dict:
    """The crosswalk, as {"code": {...}, "genus": {...}, "name": [...],
    "default": group}."""
    if not path:
        from . import reference
        path = reference.species_groups(cfg)
    table = {"code": {}, "genus": {}, "name": [], "default": DEFAULT}
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                key = str(r.get("key") or "").strip()
                kind = str(r.get("kind") or "").strip().lower()
                group = str(r.get("pulp_group") or "").strip().upper()
                if group not in GROUPS or not key:
                    continue
                if kind == "code":
                    table["code"][key.upper()] = group
                elif kind == "genus":
                    table["genus"][key.lower()] = group
                elif kind == "name":
                    table["name"].append((key.lower(), group))
                elif kind == "default":
                    table["default"] = group
    except OSError:
        pass
    return table


def of_code(code: str, table: dict) -> str:
    """A scale code's pulp group, or the default."""
    c = str(code or "").strip().upper()
    return table["code"].get(c, table["default"])


def of_entry(entry: dict, table: dict) -> tuple:
    """One species entry's pulp group, and what placed it there.

    Returns (group, via) where via is "code", "genus", "name" or "default".
    """
    code = str(entry.get("ScaleCode") or "").strip().upper()
    if code and code in table["code"]:
        return table["code"][code], "code"
    genus = str(entry.get("Genus") or "").strip().lower()
    if genus and genus in table["genus"]:
        return table["genus"][genus], "genus"
    name = str(entry.get("CommonName") or "").strip().lower()
    for word, group in table["name"]:
        if word in name:
            return group, "name"
    return table["default"], "default"


def rollup(structured, table: dict) -> tuple:
    """A feature's species mix as shares of the three pulp groups.

    `structured` is the harp_species_json list, or its JSON text. Returns
    ({group: pct}, defaulted) where defaulted names the entries that fell
    through to the default rather than being placed by the table.
    """
    if isinstance(structured, str):
        try:
            structured = json.loads(structured or "[]")
        except (TypeError, ValueError):
            structured = []
    shares = {g: 0.0 for g in GROUPS}
    defaulted = []
    total = 0.0
    for entry in structured or []:
        try:
            pct = float(entry.get("ProportionPct") or 0)
        except (TypeError, ValueError):
            pct = 0.0
        if pct <= 0:
            continue
        group, via = of_entry(entry, table)
        shares[group] += pct
        total += pct
        if via == "default":
            defaulted.append(str(entry.get("CommonName") or "?"))
    if total <= 0:
        return {}, defaulted
    return ({g: round(v / total * 100.0, 1) for g, v in shares.items()
             if v > 0}, defaulted)
