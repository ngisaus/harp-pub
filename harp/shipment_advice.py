"""Read a Mill Shipment Advice, as the mill prints it.

One PDF per shipment: the order it was shipped against, who it went to and
where, the vessel, and the lot itself with its bales, units and weight as
loaded.

This is the only document that says a lot left the mill. The lot list says a
lot was made; the details sheet says what it is made of and where it is
stored; the advice says it was sent, to whom, on what, and when. Without it a
package can name the disposition and nothing else about the shipment.

THE LAYOUT
    A Crystal Reports sheet with a left column of label-and-value pairs and a
    right column holding the ship-to address, the two interleaved on the same
    lines. Underneath, an ORDER ITEM(S) table with one row per lot.

    The labels differ by customer. An export order carries Invoice No and
    Customer P.O.; a domestic one carries Warehouse and Sales Order. Both
    shapes are read, and a field the sheet does not have is simply absent.

SCANNED COPIES
    Some arrive as a scan with no text layer - printed and scanned rather
    than exported. Those are read through OCR, which this module does when it
    finds no text, and the result is cached beside the file so it is done
    once.
"""

from __future__ import annotations

import os
import re

# Labels as the sheet prints them, paired with the name used here. Longest
# first, so "Customer P.O." is not matched as "Customer".
FIELDS = [
    ("Customer Mark", "customer_mark"),
    ("Customer P.O.", "customer_po"),
    ("Invoice No", "invoice_no"),
    ("Sales Order", "sales_order"),
    ("Order Status", "order_status"),
    ("Order Origin", "order_origin"),
    ("Order Date", "order_date"),
    ("Order No.", "order_no"),
    ("Warehouse", "warehouse"),
    ("Pulp Spec", "pulp_spec"),
    ("Customer", "customer"),
    ("Voyage Code", "voyage_code"),
    ("Voyage No.", "voyage_no"),
    ("Company", "company"),
]

# The lot row: lot, ship item, date, bales, units, air dry, weight, admt.
ITEM = re.compile(
    r"^\s*(?P<lot>[A-Z0-9][A-Z0-9'\-/]{2,})\s+"
    r"(?P<ship_item>\d{5,})\s+"
    r"(?P<ship_date>\d{1,2}/\d{1,2}/\d{4})\s+"
    r"(?P<bales>[\d,]+)\s+"
    r"(?P<units>[\d,]+)\s+"
    r"(?P<air_dry_pct>[\d.,]+)\s+"
    r"(?P<gross_kg>[\d,]+)\s+"
    r"(?P<admt>[\d,.]+)\s*$")

# The order number has a fixed shape - HP, six digits, a dash, three - and
# that is more reliable than the label beside it. The label is printed as
# "Order No." and arrives from OCR as "Order No," with the number prefixed by
# a dash or an underscore, and on an export sheet the banner "Invoice is
# Posted!" follows it with only a single space between.
# Not \b at the front: OCR prefixes the number with an underscore, which
# is a word character, so the boundary never matches.
ORDER_NO = re.compile(r"(?<![A-Z0-9])HP\d{6}-\d{3}\b")

NUMERIC = {"bales", "units", "gross_kg"}
DECIMAL = {"air_dry_pct", "admt"}


def _number(text: str, decimal: bool = False):
    cleaned = str(text).strip()
    # OCR reads a decimal point as a comma often enough to matter: an air-dry
    # percentage of 93.7092 comes back as 93,7092. A comma with no point in a
    # decimal field is the point; anywhere else it separates thousands.
    if decimal and "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".", 1)
    cleaned = cleaned.replace(",", "")
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return value if decimal else int(value)


def looks_like(path: str) -> bool:
    """A shipment advice, by what the first page says."""
    if not str(path).lower().endswith(".pdf"):
        return False
    try:
        text = read_text(path)
    except Exception:
        return False
    return is_advice(text)


def is_advice(text: str) -> bool:
    """Whether a page of text is a shipment advice.

    Not an exact match on the title: OCR read one scan's heading as "Milli
    Shipment Advice". Two of the three words plus the order block is enough
    to tell this sheet from a lot details sheet or an invoice, and none of
    them has a voyage on it.
    """
    low = " ".join(text.lower().split())
    if not low:
        return False
    title = sum(word in low for word in ("shipment", "advice", "mill"))
    return title >= 2 and ("voyage" in low or ORDER_NO.search(text) is not None)


def read_text(path: str, ocr: bool = True) -> str:
    """The first page as text, through OCR where there is no text layer.

    The OCR result is cached beside the file. A scan takes a few seconds to
    read and the answer does not change, so it is read once.
    """
    text = _text_layer(path)
    if text.strip() or not ocr:
        return text

    cache = os.path.splitext(path)[0] + ".ocr.txt"
    if os.path.isfile(cache):
        with open(cache, encoding="utf-8") as fh:
            return fh.read()

    text = _ocr(path)
    if text.strip():
        try:
            with open(cache, "w", encoding="utf-8") as fh:
                fh.write(text)
        except OSError:
            pass                      # a read-only intake is not a failure
    return text


def _text_layer(path: str) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            if not pdf.pages:
                return ""
            return pdf.pages[0].extract_text(layout=True) or ""
    except Exception:
        return ""


def _ocr(path: str) -> str:
    """Read a scanned page. Needs pytesseract and pdf2image."""
    try:
        import pytesseract
        from pdf2image import convert_from_path
    except ImportError:
        return ""
    try:
        pages = convert_from_path(path, dpi=300, first_page=1, last_page=1)
        if not pages:
            return ""
        return pytesseract.image_to_string(pages[0])
    except Exception:
        return ""


def _pairs(line: str) -> list:
    """The label-and-value pairs on one line, split on the labels.

    Split on labels rather than whitespace, because a value contains spaces -
    "COASTAL PULP & PAPER LTD" - and because the right-hand address column
    shares the line and must not be mistaken for a value.
    """
    # "Ship To" heads the right-hand column. It is not a field, but a value
    # that runs up to it would swallow it.
    stop = line.find("Ship To")
    if stop >= 0:
        line = line[:stop]

    found: list = []
    for label, name in FIELDS:
        at = line.find(label)
        if at >= 0 and not any(a <= at < a + len(l) for a, l, _ in found):
            found.append((at, label, name))
    found.sort()
    out = []
    for i, (at, label, name) in enumerate(found):
        start = at + len(label)
        end = found[i + 1][0] if i + 1 < len(found) else len(line)
        value = line[start:end].strip(" :_\t")
        out.append((name, value))
    return out


def _ship_to(lines: list) -> str:
    """The address, from the right-hand column.

    It begins at the "Ship To" label and runs down the right of the page,
    sharing lines with the left column's labels. Everything to the right of
    where "Ship To" started is the address; everything to its left is not.
    """
    start = None
    for i, line in enumerate(lines):
        at = line.find("Ship To")
        if at >= 0:
            # A couple of characters to the left of the label, because OCR
            # shifts a line by a character and the slice would otherwise cut
            # the first letter off: MARINETTE read as ARINETTE.
            start, column = i, max(0, at - 2)
            break
    if start is None:
        return ""

    parts = []
    for line in lines[start + 1:]:
        # The address ends where the voyage line begins: its right-hand half
        # is the vessel, not another line of the address.
        if "ORDER ITEM" in line or "Voyage" in line:
            break
        fragment = line[column:].strip() if len(line) > column else ""
        # A left-column label that runs long is not part of the address.
        if fragment and not any(fragment.startswith(l) for l, _ in FIELDS):
            parts.append(fragment)
    return ", ".join(parts)


def read(path: str, log=print) -> dict:
    """One shipment, or an empty dict if the sheet cannot be read.

    Never raises: a provenance record is better short a field than a run is
    stopped by a PDF.
    """
    try:
        text = read_text(path)
    except Exception as exc:
        log("  could not read {}: {}".format(os.path.basename(path),
                                             str(exc)[:60]))
        return {}
    if not text.strip():
        log("  {} has no text and could not be read by OCR".format(
            os.path.basename(path)))
        return {}

    lines = [ln.rstrip() for ln in text.splitlines()]
    out: dict = {}
    for line in lines:
        if "ORDER ITEM" in line:
            break
        for name, value in _pairs(line):
            if name not in out and value:
                out[name] = value

    hit = ORDER_NO.search(text)
    if hit:
        out["order_no"] = hit.group(0)

    # The invoice is printed with its status beside it: "HP086558 Posted".
    invoice = str(out.get("invoice_no") or "")
    if invoice:
        out["invoice_no"] = invoice.split()[0]

    address = _ship_to(lines)
    if address:
        out["ship_to"] = address

    for line in lines:
        hit = ITEM.match(line)
        if not hit:
            continue
        row = hit.groupdict()
        for key, value in row.items():
            if key in NUMERIC:
                row[key] = _number(value)
            elif key in DECIMAL:
                row[key] = _number(value, decimal=True)
        out.update(row)
        break                          # one lot to a sheet

    # The lot is taken from the item row, which is tabular and reads
    # reliably. The customer mark says the same thing but is free text, is
    # prefixed on export orders - "HARMAC GLAT-156" - and OCR mangles it:
    # HANK-100's sheet reads "eae    en".
    if not out.get("lot"):
        mark = str(out.get("customer_mark") or "")
        out["lot"] = mark.replace("HARMAC", "").strip()
    out["scanned"] = not _text_layer(path).strip()
    return out
