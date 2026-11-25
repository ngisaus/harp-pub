"""What a supplier says about where their wood came from.

    from harp import declarations
    feats, report = declarations.read(paths, month="2026-07", log=log)

THE POINT OF THIS MODULE
------------------------
Three suppliers already declare their origins and no two do it the same way.
Mosaic exports GeoJSON, one file per contract and boom, with the harvest
boundary in it. Willis prints a table and scans it, with a state permit number
per entry and no geometry at all. Manke sends a monthly workbook of volume by
owner and unit, with the permit numbers written into a notes column as
"FP# 2424760, 2424761".

Both are the same act: a supplier telling us where their wood came from. What
differs is only what they hand over.

    geometry     taken at their word - the boundary is the evidence
    identifiers  resolved in a public register - the register is the evidence

So this is the roof rather than a third reader. A new supplier's format is a
new reader underneath it, not a new path through the pipeline, and a supplier
who switches from a scan to a spreadsheet changes nothing downstream.

WHAT COMES OUT
--------------
Features, whichever way they arrived, each carrying who declared it and what
the claim rests on. A declaration that ships geometry is P1d and is finished.
A declaration that ships identifiers resolves to register geometry, and that
is P1a and finished too: the supplier named the permit as the origin of the
month's wood and the state gives its boundary - the same footing as a
register block named by a timber mark on a delivery.

Every unit under a declared permit is kept. A permit covers 1.7 units on
average and the supplier has not said which of them fed us, so all of them
are declared - a small over-declaration, in the safe direction. They were
P2a once, searched by detection and kept only where harvest showed inside
them in the detection window. That threw away most of what was declared:
Manke's September named 20 permits over 34 units and detection kept 8,
because a permit numbered in 2024 was mostly cut before the window opened.

WHO DECLARED IT
---------------
A declaration is only useful if it reaches the deliveries it describes. A
lot's walkback arrives holding a supplier's chip deliveries and asks which
areas came in through them, so every resolved unit carries the code of the
supplier who declared it, and the link step joins it to that supplier's
deliveries. The code is taken from the file name, matched against the
suppliers that delivered in the month - "September_2026_Report_Manke.xlsx"
is MANKE's. A file that names no delivering supplier is read and resolved,
and said plainly to be linked to nothing.
"""

from __future__ import annotations

import csv
import json
import os
import re
from collections import Counter

# A Washington Forest Practices number: seven digits, or a tribal or regional
# prefix followed by digits.
PERMIT = re.compile(r"^(?:\d{7}|[A-Z]{2,5}\d{6,9})$")

# Permit numbers written into free text: "FP# 2424760, 2424761", "FPA 2618447".
# The marker is required, so a volume or a phone number in a notes column is
# never read as a permit.
FP_TEXT = re.compile(r"\bFPA?\s*(?:#|NO\.?|NUMBER)?\s*:?\s*"
                     r"((?:\d{7})(?:\s*(?:,|&|AND|/)\s*\d{7})*)", re.I)

MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"), 1)}

# Column names a tabular declaration might use. Matched case-insensitively on
# a normalised header, because a supplier's spreadsheet will not use ours.
COLUMNS = {
    "permit": ("wa state fpa number", "fpa number", "fpa", "permit",
               "permit number", "application number", "notification number"),
    "supplier": ("supplier", "landowner", "vendor", "seller", "source"),
    "county": ("county",),
    "state": ("state",),
}


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", str(s or "").lower()).strip()


def _column(header: list, kind: str):
    want = COLUMNS[kind]
    normed = [_norm(h) for h in header]
    for w in want:
        if w in normed:
            return normed.index(w)
    for i, h in enumerate(normed):
        if any(w in h for w in want):
            return i
    return None


# ─────────────────────────── recognising one ───────────────────────────────

def looks_like(path: str) -> str:
    """What kind of declaration this file is, or an empty string.

    Returns "geometry", "identifiers", or "". Recognised by structure rather
    than by name or extension, the same as everything else in a drop.
    """
    low = path.lower()
    if low.endswith(".json"):
        try:
            with open(path, encoding="utf-8-sig") as fh:
                doc = json.load(fh)
        except Exception:
            return ""
        feats = doc.get("features") if isinstance(doc, dict) else doc
        if isinstance(feats, list) and feats:
            props = (feats[0].get("properties") or feats[0]) or {}
            if "Originator" in props and "Products" in props:
                return "geometry"
        return ""

    if low.endswith((".csv", ".txt")):
        try:
            with open(path, encoding="utf-8-sig", newline="") as fh:
                header = next(csv.reader(fh), [])
        except Exception:
            return ""
        return "identifiers" if _column(header, "permit") is not None else ""

    if low.endswith((".xlsx", ".xlsm")):
        # A permit column, or permit numbers written into the cells. Either
        # makes it a declaration; a delivery summary or a lot list has
        # neither.
        rows = _sheet_rows(path, limit=300)
        if not rows:
            return ""
        if _header_row(rows) is not None:
            return "identifiers"
        return "identifiers" if any(
            FP_TEXT.search(str(c)) for r in rows for c in r
            if isinstance(c, str)) else ""

    if low.endswith(".pdf"):
        # A scan carries no text, so the only way to know is to read it - and
        # reading it is expensive. The name is a weak signal but it is the
        # only one available before OCR.
        return "identifiers" if any(w in os.path.basename(low)
                                    for w in ("eudr", "fpa", "declaration",
                                              "fiber", "fibre")) else ""
    return ""


# ────────────────────────────── the readers ────────────────────────────────

def read_table(path: str, log=print) -> list:
    """A declaration that lists identifiers - CSV, or a scan read by OCR."""
    rows = []
    if path.lower().endswith(".pdf"):
        rows = _read_pdf(path, log=log)
    elif path.lower().endswith((".xlsx", ".xlsm")):
        rows = _read_workbook(path, log=log)
    else:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            r = list(csv.reader(fh))
        if not r:
            return []
        header, body = r[0], r[1:]
        ip = _column(header, "permit")
        if ip is None:
            return []
        isup, ico, ist = (_column(header, "supplier"),
                          _column(header, "county"), _column(header, "state"))
        for line in body:
            if ip >= len(line):
                continue
            permit = str(line[ip]).strip().upper()
            if not PERMIT.match(permit):
                continue
            rows.append({
                "permit": permit,
                "supplier": line[isup].strip() if isup is not None
                and isup < len(line) else "",
                "county": line[ico].strip() if ico is not None
                and ico < len(line) else "",
                "state": (line[ist].strip().upper() if ist is not None
                          and ist < len(line) else ""),
            })
    return rows


def _sheet_rows(path: str, limit: int = 0) -> list:
    """The first sheet's rows as lists of cell values, blank rows dropped."""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        return []
    try:
        ws = wb.worksheets[0]
        out = []
        for row in ws.iter_rows(values_only=True):
            if any(c not in (None, "") for c in row):
                out.append(list(row))
            if limit and len(out) >= limit:
                break
        return out
    finally:
        wb.close()


def _header_row(rows: list):
    """The index of a header row naming a permit column, in the first ten.

    Stricter than the CSV test, because a workbook in a drop is far more
    likely to be something else. The header must name the column exactly, and
    the column must hold Washington permit numbers - at least a quarter of
    its values - since the source register has a CUT_PERMIT column full of
    BC cutting permits, and is not a declaration.
    """
    want = set(COLUMNS["permit"])
    for i, r in enumerate(rows[:10]):
        normed = [_norm(c) for c in r]
        ip = next((j for j, h in enumerate(normed) if h in want), None)
        if ip is None:
            continue
        vals = [str(x[ip]).strip().upper() for x in rows[i + 1:i + 51]
                if ip < len(x) and x[ip] not in (None, "")]
        # A quarter, not a half: one list can carry several states, and
        # Alta's (October) had more Oregon notification numbers than
        # Washington permits. The exact header is what keeps other files
        # out; the Washington numbers are read and the rest are left alone.
        wa = sum(bool(re.fullmatch(r"\d{7}", v)) for v in vals)
        if vals and wa >= max(1, min(3, len(vals)), len(vals) // 4):
            return i
    return None


def _permits_in(text) -> list:
    """Every permit number a cell's text names, in order."""
    if not isinstance(text, str):
        return []
    out = []
    for m in FP_TEXT.finditer(text):
        out.extend(re.findall(r"\d{7}", m.group(1)))
    return out


def _number(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def workbook_month(path: str) -> str:
    """The month a workbook declares for, read from its header - "Sept 2026
    Volume" gives 2026-09. Empty if the header does not say."""
    for r in _sheet_rows(path, limit=5):
        for c in r:
            m = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{4})\b", str(c or ""))
            if m and m.group(1)[:3].lower() in MONTHS:
                return "{}-{:02d}".format(int(m.group(2)),
                                          MONTHS[m.group(1)[:3].lower()])
    return ""


def _read_workbook(path: str, log=print) -> list:
    """A declaration kept in a workbook.

    Two layouts are read. A sheet with a permit column is read like a CSV.
    A sheet without one is read the way Manke lay theirs out: an owner on a
    line of its own, then its units beneath it, each with a volume and the
    permit numbers written into a notes cell. A unit with a volume and no
    permit is kept with an empty permit, so the run can say what it could
    not place rather than letting it vanish.
    """
    rows = _sheet_rows(path)
    if not rows:
        return []

    # Permit numbers written as "FP# ..." mean the free layout, even under a
    # column titled "Forest Practices Permit" - Manke's is, and reading it as
    # a plain column would lose the owner, the unit and the volume.
    marked = any(FP_TEXT.search(c) for r in rows for c in r
                 if isinstance(c, str))
    hi = None if marked else _header_row(rows)
    if hi is not None:
        header = [str(c) if c is not None else "" for c in rows[hi]]
        ip = _column(header, "permit")
        isup, ico, ist = (_column(header, "supplier"),
                          _column(header, "county"), _column(header, "state"))

        def cell(line, i):
            return (str(line[i]).strip() if i is not None and i < len(line)
                    and line[i] is not None else "")
        out = []
        for line in rows[hi + 1:]:
            raw = cell(line, ip).upper()
            permits = ([raw] if PERMIT.match(raw) else _permits_in(raw)
                       or re.findall(r"\d{7}", raw))
            for permit in permits:
                out.append({"permit": permit, "supplier": cell(line, isup),
                            "county": cell(line, ico),
                            "state": cell(line, ist).upper()})
        return out

    out, owner = [], ""
    for line in rows:
        label = next((str(c).strip() for c in line
                      if isinstance(c, str) and str(c).strip()), "")
        volume = next((n for n in (_number(c) for c in line)
                       if n is not None), None)
        permits = []
        for c in line:
            permits.extend(_permits_in(c))
        first = str(line[0]).strip() if line and line[0] is not None else ""
        if "volume" in " ".join(str(c or "") for c in line).lower() \
                and volume is None:
            continue                                   # the header
        if not first and volume is not None and not permits:
            continue                                   # the total
        if first and volume is None and not permits:
            owner = first                              # an owner line
            continue
        if volume is None and not permits:
            continue
        unit = first or label
        notes = " ".join(str(c).strip() for c in line[1:]
                         if isinstance(c, str) and str(c).strip())
        base = {"supplier": owner or unit, "unit": unit, "county": "",
                "state": "", "volume": volume, "notes": notes}
        if permits:
            for p in dict.fromkeys(permits):
                out.append(dict(base, permit=p))
        else:
            out.append(dict(base, permit=""))
    n = len({e["permit"] for e in out if e["permit"]})
    if out:
        log("  {} permit(s) read from {}".format(n, os.path.basename(path)))
    return out


def _read_pdf(path: str, log=print) -> list:
    """A scanned declaration, read by OCR.

    The suppliers who send these are loggers, and a printed table scanned to
    PDF is what arrives. It is a better target than it sounds: the layout is
    a plain grid, and nothing here has to be trusted - a permit that misreads
    will not resolve in the register, and a permit that resolves is right.

    Read by word position rather than as text. Tesseract reads this table
    column by column otherwise, which puts every supplier name in one block
    and every permit in another.
    """
    try:
        import pdfplumber
        import pytesseract
    except ImportError:
        log("  reading a scanned declaration needs pdfplumber and "
            "pytesseract, and tesseract itself")
        return []

    rows = []
    with pdfplumber.open(path) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            try:
                im = page.to_image(resolution=300).original
            except Exception:
                continue
            try:
                d = pytesseract.image_to_data(
                    im, output_type=pytesseract.Output.DATAFRAME)
            except Exception as exc:
                log("  page {}: {}".format(page_no,
                                           str(exc).splitlines()[0][:70]))
                continue
            d = d[(d.conf > 30) & d.text.notna()
                  & (d.text.astype(str).str.strip() != "")]
            if d.empty:
                continue
            d = d.assign(cy=d.top + d.height / 2).sort_values("cy")

            # Words on the same printed line, clustered on their centre. The
            # gap is generous: a table row is a good deal taller than the
            # jitter within one.
            lines, cur, last = [], [], None
            for _i, w in d.iterrows():
                if last is not None and abs(w.cy - last) > 18:
                    lines.append(cur)
                    cur = []
                cur.append(w)
                last = w.cy
            lines.append(cur)

            for line in lines:
                line = sorted(line, key=lambda w: w.left)
                toks = [str(w.text).strip() for w in line]
                permit = next((t for t in toks if PERMIT.match(t.upper())), "")
                if not permit:
                    continue
                i = toks.index(permit)
                # Numbers after the permit are volumes and totals. They are
                # dropped first, because a trailing volume otherwise hides
                # the state - "Grays Harbor WA 97.21" leaves the state in
                # with the county and the county reading as three words.
                rest = [t for t in toks[i + 1:]
                        if not re.match(r"^[\d,]+\.?\d*$", t)]
                # The state is a two-letter code somewhere after the permit,
                # not necessarily last: a marginal note like "FPA copy
                # attached" sits to the right of it on some rows and would
                # otherwise be read as the county.
                si = next((j for j in range(len(rest) - 1, -1, -1)
                           if len(rest[j]) == 2 and rest[j].isalpha()
                           and rest[j].isupper()), None)
                state = rest[si].upper() if si is not None else ""
                words = rest[:si] if si is not None else rest
                rows.append({"permit": permit.upper(),
                             "supplier": " ".join(toks[:i]),
                             "county": " ".join(words),
                             "state": state})
            if page_no == 1 and rows:
                # The table is on the first page. Later pages are the
                # supporting permits themselves, which are forms rather than
                # tables and have nothing to add.
                break
    if rows:
        log("  {} entr(ies) read from the scan".format(len(rows)))
    return rows


# ────────────────────────────── the roof ───────────────────────────────────

def declarant(path: str, suppliers) -> str:
    """The delivering supplier a declaration file belongs to, by its name.

    Matched against the codes that delivered in the month, so a name only has
    to mention the supplier the way the delivery record does. The longest
    match wins, so a file naming MANKE-TACOMA is not taken for a shorter code
    that happens to sit inside it. Empty if no code is named.
    """
    name = re.sub(r"[^A-Z0-9]", " ", os.path.basename(path).upper())
    tokens = set(name.split())
    joined = name.replace(" ", "")
    best = ""
    for s in suppliers or ():
        code = re.sub(r"[^A-Z0-9]", "", str(s).upper())
        if len(code) < 3:
            continue
        if code in tokens or (len(code) >= 4 and code in joined):
            if len(code) > len(re.sub(r"[^A-Z0-9]", "", best)):
                best = str(s).upper()
    return best


def read(paths, month: str = "", mark_lookup=None, log=print,
         suppliers=None) -> tuple:
    """Every supplier declaration in these files, whatever shape they are in.

    Returns (features, report). Geometry-bearing declarations come back as
    P1d and are finished. Identifier-bearing ones are resolved against their
    register and come back as P2a, to be searched.

    `suppliers` is the month's delivering supplier codes. With it, each
    identifier declaration is joined to the supplier whose file it is; without
    it, the units resolve but reach no delivery.
    """
    if isinstance(paths, str):
        paths = [paths]

    by_kind = {"geometry": [], "identifiers": []}
    for p in paths:
        kind = looks_like(p)
        if kind:
            by_kind[kind].append(p)

    feats, report = [], {"geometry_files": len(by_kind["geometry"]),
                         "identifier_files": len(by_kind["identifiers"])}

    if by_kind["geometry"]:
        from .sources import producer_geodata
        log("")
        log("{} file(s) of producer geodata".format(len(by_kind["geometry"])))
        got, rep = producer_geodata.read(by_kind["geometry"], month=month,
                                         mark_lookup=mark_lookup, log=log)
        feats.extend(got)
        report["declared_areas"] = len(got)
        report.update({"geodata_" + k: v for k, v in (rep or {}).items()})

    if by_kind["identifiers"]:
        log("")
        log("{} supplier declaration(s) listing permit numbers".format(
            len(by_kind["identifiers"])))
        entries, unplaced, unlinked = [], [], []
        for p in by_kind["identifiers"]:
            got = read_table(p, log=log)
            who = declarant(p, suppliers)
            if not who:
                unlinked.append(os.path.basename(p))
            said = (workbook_month(p)
                    if p.lower().endswith((".xlsx", ".xlsm")) else "")
            if said and month and said != month:
                # Said, not stopped. A report saved into the wrong month's
                # folder is a filing slip the person running the month can
                # see and fix; refusing the whole run over it would not help.
                log("  {} says it is for {}, and this run is {}".format(
                    os.path.basename(p), said, month))
            for e in got:
                e["file"] = os.path.basename(p)
                e["declarant"] = who
            entries.extend(e for e in got if e.get("permit"))
            unplaced.extend(e for e in got if not e.get("permit"))
        if unlinked:
            log("  no delivering supplier named in: {}. Their units resolve "
                "but reach no delivery - put the supplier's code in the file "
                "name.".format(", ".join(unlinked)))
        if unplaced:
            # Volume a supplier declared with nothing to place it by - a
            # third-party owner, a federal sale, a yard of mixed logs. Named
            # with its volume, because the share of a month it represents is
            # what decides whether it is worth chasing.
            log("  {} declared entr(ies) carry no permit number:".format(
                len(unplaced)))
            for e in unplaced:
                log("    {:<12} {:<12} {:>12}  {}".format(
                    e.get("supplier", "")[:12], e.get("unit", "")[:12],
                    "{:,.0f}".format(e["volume"])
                    if isinstance(e.get("volume"), (int, float)) else "",
                    e.get("notes", "")[:60]))
        if entries:
            feats.extend(_resolve_permits(entries, log=log))
            report["declared_permits"] = len({e["permit"] for e in entries})
        report["declared_without_permit"] = [
            {k: e.get(k) for k in ("file", "declarant", "supplier", "unit",
                                   "volume", "notes")} for e in unplaced]
        report["declarations_unlinked"] = unlinked

    return feats, report


def _resolve_permits(entries: list, log=print) -> list:
    """Permit numbers to the register geometry they name."""
    from .sources import fpars

    wa = [e for e in entries
          if not e.get("state") or e["state"] in ("WA", "WASHINGTON")]
    other = [e for e in entries if e not in wa]
    if other:
        # Named rather than dropped. A permit filed with a tribal nation or
        # another state is a real declaration this pipeline cannot resolve
        # yet, and it should not vanish into a count.
        log("  {} permit(s) outside Washington are not resolved: {}".format(
            len(other), ", ".join(sorted({e["permit"] for e in other})[:6])))

    if not wa:
        return []
    # One lookup per declaring supplier. Two suppliers declaring the same
    # permit each get their own copy of its units, the same as any area two
    # suppliers share, so each copy links to its own deliveries.
    by_declarant = {}
    for e in wa:
        by_declarant.setdefault(e.get("declarant", ""), {}).setdefault(
            e["permit"], e)

    feats = []
    for who, by_permit in sorted(by_declarant.items()):
        got, _rep = fpars.geometry(list(by_permit), log=log)
        for f in got:
            e = by_permit.get(f["properties"].get("harp_key"), {})
            f["properties"]["_entry"] = e
        feats.extend(got)

    for f in feats:
        p = f["properties"]
        e = p.pop("_entry", {})
        who = e.get("declarant", "")
        # The supplier is who declared it and delivered it; the producer is
        # the owner they named. Kept apart, because the walkback matches on
        # the first and the declaration names the second.
        p["harp_supplier"] = who
        p["harp_supplier_code"] = who
        p["ProducerName"] = e.get("supplier") or ""
        if e.get("unit") and e.get("unit") != e.get("supplier"):
            p["harp_key_name"] = "{} ({})".format(
                p.get("harp_key_name", ""), e["unit"]).strip()
        p["harp_producer_source"] = ("named on the supplier's own monthly "
                                     "declaration")
        if e.get("county") and not p.get("harp_county"):
            p["harp_county"] = e["county"]
        p["harp_source_file"] = e.get("file", "")
        # The supplier named the permit; the state gives its boundary. That
        # is a register block named for this supply, which is P1a - finished,
        # not searched. Every unit under the permit is kept, because the
        # supplier did not say which of them the wood came off.
        p["harp_tier"] = "P1a"
        p["harp_traceability"] = "direct"
        p["harp_note"] = (
            "a harvest unit under a Washington Forest Practices permit this "
            "supplier declared for the month's wood. The boundary is the "
            "state's. They named the permit, not the unit, so every unit "
            "under it is declared.")
    if feats:
        who = Counter(f["properties"].get("ProducerName") or "?"
                      for f in feats)
        log("  {} unit(s) across {} owner(s)".format(len(feats), len(who)))
    return feats
