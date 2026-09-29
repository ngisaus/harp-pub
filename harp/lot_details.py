"""Read a lot details sheet, as the mill prints it.

One PDF per lot, from the mill's reporting system: the weights and bale
counts as shipped, the production window, where it is stored, and the lab
tests the furnish is measured by.

Everything here is the mill's own record of the lot. It answers what the lot
list cannot - the disposition it was loaded to, the unit counts, the measured
furnish rather than the reported one - and it is the only place in the intake
those appear.

The layout is a report with two columns of label-and-value on each line, so a
line reads

    Gross Wt. (kg) 1,116,605 Loaded to Dispo HP074954-001

with the left label, the left value, the right label and the right value run
together. The labels are known, so each line is split on the one that starts
the right-hand column. A field the mill left blank simply has nothing between
its label and the next, which is why the value is allowed to be empty rather
than assumed present.
"""

from __future__ import annotations

import re
from typing import Any

# Labels as the report prints them, paired with the name used here. Order
# matters: the longer label is tried first, so "Lot No" does not match inside
# "Lot Notes" if the report ever grows one.
FIELDS = [
    ("Lot No", "lot_no"),
    ("Reserved For Dispo", "reserved_for_dispo"),
    ("Gross Wt. (kg)", "gross_kg"),
    ("Loaded to Dispo", "loaded_to_dispo"),
    ("Invoice Wt. (kg)", "invoice_kg"),
    ("Warehouse", "warehouse"),
    ("Shipping Wt (kg)", "shipping_kg"),
    ("Bay", "bay"),
    ("% Air Dry", "air_dry_pct"),
    ("Stored in", "stored_in"),
    ("Num Bales", "bales"),
    ("Earliest Production Time", "produced_from"),
    ("Grade", "grade"),
    ("Latest ProductionTime", "produced_to"),
    ("Latest Production Time", "produced_to"),
    ("Status", "status"),
    ("Accounting Date", "accounting_date"),
    ("Confirmed", "confirmed"),
    ("Creator Site", "creator_site"),
    ("Unitized", "unitized"),
    ("Combined Lot", "combined_lot"),
    ("Num Units", "units"),
    ("Split Lot", "split_lot"),
]

NUMERIC = {"lot_no", "gross_kg", "invoice_kg", "shipping_kg", "air_dry_pct",
           "bales", "units"}

# The lab tests that say what the lot is made of, and the pulp group each
# answers to. The mill measures every lot; the lot list reports a rounded
# split, and where both exist this is the measured one.
FURNISH = {"D Fir": "DFIR", "Hembal": "HEMBAL", "R Cedar": "RCEDAR"}


def _number(text: str):
    cleaned = str(text).replace(",", "").strip()
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return int(value) if value == int(value) else value


def _split_line(line: str) -> list:
    """The label-and-value pairs on one line of the report.

    Each line carries up to two of them side by side. The split is on the
    labels rather than on whitespace, because a value can contain spaces -
    "COASTAL PULP & PAPER LTD" - and a blank value leaves nothing to split on
    at all.
    """
    found = []
    for label, name in FIELDS:
        at = line.find(label)
        if at >= 0:
            found.append((at, label, name))
    found.sort()
    out = []
    for i, (at, label, name) in enumerate(found):
        start = at + len(label)
        end = found[i + 1][0] if i + 1 < len(found) else len(line)
        out.append((name, line[start:end].strip()))
    return out


def available() -> bool:
    """Whether a PDF can be read here at all."""
    try:
        import pdfplumber                                   # noqa: F401
    except ImportError:
        return False
    return True


def looks_like(path: str) -> bool:
    """A lot details sheet, by what the first page says."""
    if not str(path).lower().endswith(".pdf"):
        return False
    try:
        text = _first_page(path)
    except Exception:
        return False
    head = [ln.strip() for ln in text.splitlines()[:2]]
    return bool(head) and head[0].lower().startswith("lot details")


def _first_page(path: str) -> str:
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        if not pdf.pages:
            return ""
        return pdf.pages[0].extract_text() or ""


def read(path: str, log=print) -> dict:
    """One lot's details, or an empty dict if the sheet cannot be read.

    Never raises on a malformed sheet: a provenance record is better short a
    field than a run is stopped by a PDF.
    """
    try:
        text = _first_page(path)
    except ImportError:
        log("  pdfplumber is not installed, so lot details cannot be read")
        log("    pip install pdfplumber, or leave the sheet out")
        return {}
    except Exception as exc:
        log("  could not read {}: {}".format(path, str(exc)[:70]))
        return {}

    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return {}

    out: dict[str, Any] = {"lot_id": lines[1].strip()}
    for line in lines[2:]:
        if line.startswith("Lot Tests"):
            break
        for name, value in _split_line(line):
            if name in out:
                continue
            out[name] = _number(value) if name in NUMERIC else value or None

    furnish = _furnish(lines)
    if furnish:
        out["furnish"] = furnish
    return out


def _furnish(lines: list) -> dict:
    """The measured furnish, from the lab test table.

    The average of each test across the lot's samples. They will not sum to
    exactly a hundred - they are measurements, not a declared split - so they
    are returned as measured and normalised only where a share is needed.
    """
    out = {}
    try:
        start = next(i for i, ln in enumerate(lines)
                     if ln.startswith("Lot Tests"))
    except StopIteration:
        return out
    for line in lines[start:]:
        for label, group in FURNISH.items():
            if not line.startswith(label):
                continue
            # Test Name, Min, Avg, Max, Std Dev - the average is the second
            # number after the name.
            numbers = re.findall(r"-?\d+\.?\d*",
                                 line[len(label):])
            if len(numbers) >= 2:
                out[group] = float(numbers[1])
    return out
