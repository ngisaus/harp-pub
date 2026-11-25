"""Which timber marks arrived, and when.

    from harp import log_deliveries
    arrivals, report = log_deliveries.read(paths, month="2026-08", log=log)

WHAT THIS IS FOR
----------------
The chip delivery record says how much fibre arrived. It does not say which
harvest it came from, because a chip carries no mark - which is why most of a
month resolves to a search area.

A log delivery record says the other half: which marks arrived, and when. A
mark on a real arrival names a specific harvest, so these resolve to a cut
block and are finished - no detection needed to narrow them.

They are two records of two different things and neither replaces the other.
**Log arrivals never enter the tonnage arithmetic**: those logs are chipped
elsewhere and arrive later as chips under their own delivery, and counting
both would count the same wood twice. Their volume is cubic metres of log
where everything else is bone-dry tonnes of chip, and it is carried as stated
rather than converted - the factor varies by species and moisture, and a
wrong one is worse than two units side by side.

MORE THAN ONE FORMAT
--------------------
Some suppliers send a scale return straight out of their system - a
multi-section CSV with a header row per record type. Others will send a
spreadsheet somebody typed. More formats will follow.

All of them answer the same three questions, so this reads for the answers
rather than the layout:

    which mark      TIMBER_MARK, MARK, TIMBERMARK, Timber Mark
    when it came    Arrival_Date, DATE_IN, Received, Delivery Date
    how much        METRIC_NET, Volume, m3, Net

`COLUMNS` below is where a new spelling goes. A new supplier's format should
be a line in that table, not a new reader.
"""

from __future__ import annotations

import csv
import os
import re
from collections import defaultdict

# What a column might be called. Matched on a normalised header, most
# specific first - "net volume" should win over "volume" where both appear.
COLUMNS = {
    "mark": ("timber mark", "timbermark", "timber_mark", "mark",
             "harvest mark", "scale mark",
             # The client's own load export calls it this. It is the same
             # field their supply register uses for an identifier, which is
             # why it reads as a unit rather than a mark.
             "unitid", "unit id", "unit"),
    # Deliberately not "boom create date". Every log row in a scale return
    # carries the date its boom was assembled in the water, and matching it
    # dated each log by that instead of by the boom's arrival - one boom was
    # created on 22 January and arrived on 4 March, and was filed under
    # January. A log's date comes from its boom's arrival; see _boom_dates.
    "date": ("arrival date", "arrival_date", "date in", "date_in",
             "received", "receipt date", "delivery date", "scale date",
             "date"),
    "volume": ("metric net", "metric_net", "net volume", "net m3", "volume",
               "m3", "cubic metres", "net"),
    "supplier": ("supplier", "owner name", "owner_name", "vendor",
                 "seller", "supp"),
    "destination": ("destination", "allocation_destinationid", "consignee",
                    "delivered to", "chipper"),
    # One species code per log in a scale return or a load export; a stated
    # mix such as "HE 60%; CE 28%" in a file somebody has combined.
    "species": ("speciesid", "species id", "species"),
    "boom": ("boom_name", "boom name"),
    # Where the logs arrived: a sort yard, which says which chipper they
    # went to. On a scale return this is on the boom's header row.
    "location": ("current_locationid", "location", "scaleid", "storageid"),
}

# The scale codes the client's mill uses, to common name, genus and species.
#
# These are what was measured at the scale - every log of it - which is a
# better answer than the national rasters give. A raster is a model of what
# was standing, right about eighty-six times in a hundred; this is what
# arrived.
#
# Only codes whose meaning is certain are named. An unrecognised code is kept
# and reported rather than guessed at, because a wrong genus would put the
# wrong HS code on the declaration.
SCALE_SPECIES = {
    "FI": ("Douglas-fir", "Pseudotsuga", "menziesii"),
    "HE": ("Western hemlock", "Tsuga", "heterophylla"),
    "CE": ("Western redcedar", "Thuja", "plicata"),
    "CY": ("Yellow-cedar", "Callitropsis", "nootkatensis"),
    "BA": ("Amabilis fir", "Abies", "amabilis"),
    "SP": ("Spruce", "Picea", ""),
    "LO": ("Lodgepole pine", "Pinus", "contorta"),
    "AL": ("Red alder", "Alnus", "rubra"),
    # Groups rather than single species, so the species is left blank. On the
    # coast both are hemlock with some amabilis fir, traded together because
    # the two are hard to tell apart; hemlock's genus and HS code are used
    # because it is the larger part. HB matches the HEMBAL in the client's own
    # lot lists. WH, whitewood, confirmed by Michael.
    "HB": ("Hemlock-balsam", "Tsuga", ""),
    "WH": ("Whitewood", "Tsuga", ""),
    # Any pine is Pinus, which carries the same HS code whichever pine it is,
    # so the genus is safe even where the species is not known.
    "PI": ("Pine", "Pinus", ""),
}

# A section-based file names its record type in the first column, and the
# header for each type is a row whose first cell is that type's own name.
# This is the shape a scale return arrives in.
SECTION_HEADS = ("BOOM_HEADER", "LOGS", "SAMPLE_LOGS", "HEADER", "DETAIL")

# The boom scale export some suppliers send - one row per log, a boom number
# first, the scale date sixth, the mark fourth. Usually it arrives with this
# header row. Three of October 2026's files arrived without it, were not
# recognised, and were fixed by hand; a file in this exact shape is now read
# as though the header were there. The last column is unnamed in the export.
BOOM_LAYOUT = (
    "boom_no", "scaler_no", "scale_stn", "hmark", "setting", "scldate",
    "load_no", "loadslip", "vendor", "operation", "truck", "yarder", "loader",
    "pro1", "company", "log_no", "tag_no", "tim_mk", "nmv", "sort_cat", "sp",
    "gr", "len", "td", "bd", "vol", "scrgr", "gl", "gd", "lded", "dded",
    "fbmlen", "fbmdia", "fbmvol", "netvol", "grsvol", "gl2", "gd2", "lded2",
    "dded2", "netvol2", "grsvol2", "extra")


def _headerless_boom(row) -> bool:
    """Is this first row a log from a boom export that lost its header?

    Strict on purpose: the exact width, a date where the scale date goes, a
    mark where the mark goes, and nothing that looks like a column name. A
    file that merely resembles it stays unknown and is reported, as before.
    """
    if not row or len(row) != len(BOOM_LAYOUT):
        return False
    cells = [str(c).strip() for c in row]
    if any(c.lower() in BOOM_LAYOUT for c in cells):
        return False
    return bool(re.match(r"^\d{1,2}/\d{1,2}/\d{4}$", cells[5])
                and MARK.match(cells[3].upper()) and cells[0])


def headerless(path: str) -> bool:
    """Whether a file is a boom export without its header row."""
    if not str(path).lower().endswith((".csv", ".txt")):
        return False
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for row in csv.reader(fh):
                if row:
                    return _headerless_boom(row)
    except (OSError, UnicodeDecodeError):
        return False
    return False

MARK = re.compile(r"^[A-Z0-9][A-Z0-9/'\-]{2,11}$")


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()


def _column(header: list, kind: str):
    """Which column holds this, or None."""
    normed = [_norm(h) for h in header]
    for want in COLUMNS[kind]:
        w = _norm(want)
        if w in normed:
            return normed.index(w)
    for want in COLUMNS[kind]:
        w = _norm(want)
        for i, h in enumerate(normed):
            if w and w in h:
                return i
    return None


# ────────────────────────────── recognising ────────────────────────────────

def looks_like(path: str) -> bool:
    """Is this a log delivery record?

    Recognised by carrying a timber mark column and a date, the same way
    everything else in a drop is recognised - by what is in it rather than
    what it is called.
    """
    low = path.lower()
    if not low.endswith((".csv", ".txt", ".xlsx", ".xls")):
        return False
    try:
        for header in _headers(path):
            if (_column(header, "mark") is not None
                    and _column(header, "date") is not None):
                return True
            # A scale return splits them: marks on the detail rows, the date
            # on the header row. Either alone is enough to recognise it.
            if (_column(header, "mark") is not None
                    and str(header[0]).strip().upper() in SECTION_HEADS):
                return True
    except Exception:
        return False
    return False


def _headers(path: str):
    """Every row that could be a header - one for a plain table, several for
    a sectioned file."""
    if path.lower().endswith((".xlsx", ".xls")):
        import pandas as pd
        d = pd.read_excel(path, header=None, nrows=12)
        yield [str(c) for c in d.iloc[0].tolist()]
        for i in range(1, min(6, len(d))):
            row = [str(c) for c in d.iloc[i].tolist()]
            if str(row[0]).strip().upper() in SECTION_HEADS:
                yield row
        return
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for i, row in enumerate(csv.reader(fh)):
            if i > 40:
                break
            if not row:
                continue
            if i == 0 and _headerless_boom(row):
                yield list(BOOM_LAYOUT)
                return
            if i == 0 or str(row[0]).strip().upper() in SECTION_HEADS:
                yield row


# ─────────────────────────────── reading ───────────────────────────────────

def _rows(path: str):
    """Every data row, paired with the header that describes it.

    A sectioned file has a header per record type and rows that name their
    type in the first cell, sometimes abbreviated - `BOOM_HEADER` describes
    rows beginning `BH`, `LOGS` describes rows beginning `L`. The abbreviation
    is not stated anywhere, so it is matched on initials.
    """
    if path.lower().endswith((".xlsx", ".xls")):
        import pandas as pd
        d = pd.read_excel(path, header=0)
        header = [str(c) for c in d.columns]
        for _i, r in d.iterrows():
            row = [r[c] for c in d.columns]
            # Some exports carry a row of column labels under the header -
            # "Date In", "Unit ID". It is not data and its values would be
            # read as a mark.
            if str(row[0]).strip().lower() in ("date in", "date_in", "date"):
                continue
            yield header, row
        return

    with open(path, encoding="utf-8-sig", newline="") as fh:
        raw = list(csv.reader(fh))
    first_row = next((r for r in raw if r), None)
    if first_row is not None and _headerless_boom(first_row):
        header = list(BOOM_LAYOUT)
        for row in raw:
            if row:
                yield header, row
        return
    heads, plain = {}, None
    for row in raw:
        if not row:
            continue
        first = str(row[0]).strip().upper()
        if first in SECTION_HEADS:
            heads[first] = row
            heads["".join(w[0] for w in first.split("_"))] = row
        elif plain is None and not heads:
            plain = row
    for row in raw:
        if not row:
            continue
        first = str(row[0]).strip().upper()
        if first in heads and row is not heads[first]:
            yield heads[first], row
        elif plain is not None and row is not plain and not heads:
            yield plain, row


def read(paths, month: str = "", log=print) -> tuple:
    """Marks that arrived, from one or more log delivery records.

    Returns (arrivals, report). Each arrival is a mark, when it came, how
    much, and where it was read from. `month` as YYYY-MM keeps only arrivals
    in it; without one, everything is returned.
    """
    if isinstance(paths, str):
        paths = [paths]

    found = defaultdict(lambda: {"volume": 0.0, "rows": 0, "first": "",
                                 "last": "", "supplier": "",
                                 "destination": "", "files": set(),
                                 # per species code: scaled volume, log count,
                                 # and a share stated in a combined file
                                 "sp_vol": defaultdict(float),
                                 "sp_n": defaultdict(int),
                                 "sp_stated": {},
                                 "locations": set()})
    read_files, outside = 0, 0

    for path in paths:
        seen_here = 0
        rows_here = list(_rows(path))
        # In a scale return the arrival date is on the boom's header row and
        # the marks are on the log rows, linked by the boom's name. Each log
        # is dated by its own boom - looked up by name, not carried from the
        # last header read, so a file with several booms arriving on
        # different days files each log where it belongs.
        if headerless(path):
            log("  {}: no header row - read as the boom scale export".format(
                os.path.basename(path)))
        order = _date_order(rows_here)
        arrivals_by_boom = _boom_dates(rows_here, order)
        yards_by_boom = _boom_locations(rows_here)
        current_date, current_loc = "", ""
        for header, row in rows_here:
            first = str(header[0]).strip().upper() if header else ""
            if first == "BOOM_HEADER":
                continue
            if first == "LOGS":
                ib = _column(header, "boom")
                boom = (str(row[ib]).strip()
                        if ib is not None and ib < len(row) else "")
                current_date = arrivals_by_boom.get(boom, "")
                current_loc = yards_by_boom.get(boom, "")
            im = _column(header, "mark")
            idate = _column(header, "date")

            if first != "LOGS" and idate is not None and idate < len(row):
                d = _iso(row[idate], order)
                if d:
                    current_date = d
            if im is None or im >= len(row):
                continue

            mark = str(row[im] or "").strip().upper()
            if not mark or not MARK.match(mark):
                continue

            when = current_date
            if month and when and when[:7] != month:
                outside += 1
                continue

            e = found[mark]
            e["rows"] += 1
            e["files"].add(os.path.basename(path))
            iv = _column(header, "volume")
            if iv is not None and iv < len(row):
                try:
                    v = float(str(row[iv]).replace(",", "") or 0)
                    e["volume"] += v if v == v else 0.0
                except (TypeError, ValueError):
                    pass
            isp = _column(header, "species")
            if isp is not None and isp < len(row):
                raw_sp = str(row[isp] or "").strip()
                if "%" in raw_sp:
                    # A stated mix, from a file somebody has already combined.
                    for code, pct in _parse_mix(raw_sp).items():
                        e["sp_stated"][code] = pct
                elif raw_sp and raw_sp.upper() not in ("NAN", "SPECIES ID"):
                    code = raw_sp.upper()
                    try:
                        v = float(str(row[iv]).replace(",", "") or 0) \
                            if iv is not None and iv < len(row) else 0.0
                    except (TypeError, ValueError):
                        v = 0.0
                    e["sp_vol"][code] += v if v == v else 0.0
                    e["sp_n"][code] += 1
            if first == "LOGS":
                if current_loc:
                    e["locations"].add(current_loc)
            else:
                iloc = _column(header, "location")
                if iloc is not None and iloc < len(row):
                    for loc in str(row[iloc] or "").split(";"):
                        loc = loc.strip().upper()
                        if loc and loc not in ("NAN", "LOCATION", "SCALE ID"):
                            e["locations"].add(loc)
            for key in ("supplier", "destination"):
                ic = _column(header, key)
                if ic is not None and ic < len(row) and not e[key]:
                    v = str(row[ic] or "").strip()
                    # A numeric code is not a name, and `000` appears where a
                    # supplier field was left unset.
                    if v and not v.isdigit():
                        e[key] = v
            if when:
                if not e["first"] or when < e["first"]:
                    e["first"] = when
                if not e["last"] or when > e["last"]:
                    e["last"] = when
            seen_here += 1
        if seen_here:
            read_files += 1

    arrivals = []
    for mark, e in found.items():
        mix, basis = _species_shares(e)
        arrivals.append({
            "identifier": mark,
            "volume_m3": round(e["volume"], 3),
            "rows": e["rows"],
            "first_arrival": e["first"],
            "last_arrival": e["last"],
            "supplier": e["supplier"],
            "destination": e["destination"],
            "source_file": "; ".join(sorted(e["files"])),
            "species": mix,
            "species_basis": basis,
            "location": "; ".join(sorted(e["locations"])),
        })
    arrivals.sort(key=lambda a: -a["volume_m3"])

    if arrivals:
        log("")
        log("{} log delivery record(s): {} mark(s) arrived{}".format(
            read_files, len(arrivals),
            " in {}".format(month) if month else ""))
        total = sum(a["volume_m3"] for a in arrivals)
        if not total:
            # One export is a load list with no volume column at all. Which
            # marks arrived is the useful half and it is all we need; saying
            # nothing here would leave a zero looking like a failed read.
            log("  no volume in this record - it lists which marks arrived "
                "and when, which is what is used.")
        if total:
            log("  {:,.0f} m3 of log. Not added to the month's tonnage - "
                "these are chipped elsewhere and arrive again as chips."
                .format(total))
        for a in arrivals[:8]:
            log("    {:<14}{:>10,.1f} m3   {}".format(
                a["identifier"], a["volume_m3"], a["first_arrival"] or "-"))
        if len(arrivals) > 8:
            log("    ... and {} more".format(len(arrivals) - 8))
    if outside:
        log("  {:,} row(s) arrived outside {} and were left for that "
            "month".format(outside, month))

    return arrivals, {"files": read_files, "marks": len(arrivals),
                      "volume_m3": round(sum(a["volume_m3"]
                                             for a in arrivals), 3),
                      "outside_month": outside}


def _date_order(rows) -> str:
    """Whether a file writes its dates day-first or month-first.

    A slashed date with both parts twelve or under cannot tell you on its
    own: 10/05/2026 is 10 May or 5 October. One file is one system and writes
    them one way, so any date in it with a part over twelve settles all the
    others. The boom scale export is month-first (03/24/2026); read one date
    at a time, its first twelve days of every month were taken day-first and
    filed under the wrong month. Returns "dmy", "mdy", or "" when nothing in
    the file decides it.
    """
    for header, row in rows:
        cols = [i for i, h in enumerate(header or [])
                if "date" in _norm(h)]
        for i in cols:
            if i >= len(row):
                continue
            m = re.match(r"^\s*(\d{1,2})[-/](\d{1,2})[-/]\d{4}",
                         str(row[i] or ""))
            if not m:
                continue
            a, b = int(m.group(1)), int(m.group(2))
            if a > 12:
                return "dmy"
            if b > 12:
                return "mdy"
    return ""


def _boom_dates(rows, order: str = "") -> dict:
    """Each boom's arrival date, from its header row in a scale return.

    The boom's arrival, not its creation. A boom is assembled in the water
    and can sit there for weeks before it is towed in; the logs belong to the
    month they arrived. Where a header has no arrival date the creation date
    is the only thing there is, and is used.
    """
    out = {}
    for header, row in rows:
        if not header or str(header[0]).strip().upper() != "BOOM_HEADER":
            continue
        d = dict(zip(header, row))
        name = str(d.get("BOOM_NAME") or "").strip()
        when = (_iso(d.get("Arrival_Date"), order)
                or _iso(d.get("BOOM_CREATE_DATE"), order))
        if name and when:
            out[name] = when
    return out


def _boom_locations(rows) -> dict:
    """Each boom's location, from its header row in a scale return."""
    out = {}
    for header, row in rows:
        if not header or str(header[0]).strip().upper() != "BOOM_HEADER":
            continue
        d = dict(zip(header, row))
        name = str(d.get("BOOM_NAME") or "").strip()
        loc = str(d.get("CURRENT_LOCATIONID") or d.get("STORAGEID")
                  or "").strip().upper()
        if name and loc:
            out[name] = loc
    return out


def _parse_mix(text: str) -> dict:
    """"HE 60%; CE 28.5%" to {"HE": 60.0, "CE": 28.5}."""
    out = {}
    for part in re.split(r"[;,]", text):
        m = re.match(r"^\s*([A-Za-z]{1,4})\s+([0-9.]+)\s*%", part)
        if m:
            try:
                out[m.group(1).upper()] = float(m.group(2))
            except ValueError:
                pass
    return out


def _species_shares(e: dict) -> tuple:
    """A mark's species as shares of 100, and what they rest on.

    Scaled volume first, since a few large logs outweigh many small ones.
    Where a record carries no volume - the load export does not - the count
    of loads per species is the best measure there is. A mix stated in a
    combined file is used as given.
    """
    if sum(e["sp_vol"].values()) > 0:
        src, basis = e["sp_vol"], "volume"
    elif sum(e["sp_n"].values()) > 0:
        src, basis = e["sp_n"], "load count"
    elif e["sp_stated"]:
        return dict(e["sp_stated"]), "as stated in a combined file"
    else:
        return {}, ""
    total = float(sum(src.values()))
    return ({k: round(v / total * 100.0, 1) for k, v in src.items()
             if v > 0}, basis)


def species_mix(shares: dict) -> tuple:
    """Shares of scale codes as the species fields every other source uses.

    Returns (dominant, readable, structured, unknown). `unknown` holds codes
    not in SCALE_SPECIES - kept out of the mix and reported, rather than
    named by guesswork.
    """
    from .species import HS, HS_OTHER
    known = {c: p for c, p in shares.items() if c in SCALE_SPECIES}
    unknown = {c: p for c, p in shares.items() if c not in SCALE_SPECIES}
    if not known:
        return "", "", [], unknown
    total = sum(known.values())
    ordered = sorted(known.items(), key=lambda kv: -kv[1])
    readable, structured = [], []
    for code, pct in ordered:
        name, genus, sp = SCALE_SPECIES[code]
        share = round(pct / total * 100.0, 1)
        # Every measured share is kept in the structured list. The readable
        # one leaves out what would print as "0%", which says nothing.
        if share >= 0.5:
            readable.append("{} {:.0f}%".format(name, share))
        structured.append({"CommonName": name, "Genus": genus,
                           "Species": sp, "HSCode": HS.get(genus, HS_OTHER),
                           "ScaleCode": code, "ProportionPct": share})
    return (SCALE_SPECIES[ordered[0][0]][0], "; ".join(readable), structured,
            unknown)


def _iso(v, order: str = "") -> str:
    """A date as YYYY-MM-DD, from whatever it was written as.

    `order` ("dmy" or "mdy", from `_date_order`) settles a slashed date whose
    parts are both twelve or under. Without it, day-first is assumed.
    """
    s = str(v or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m:
        return "{}-{:02d}-{:02d}".format(m.group(1), int(m.group(2)),
                                         int(m.group(3)))
    m = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})", s)
    if m:
        # Ambiguous between day-first and month-first. Day-first is assumed
        # because these come from Canadian and European systems, and where it
        # matters the value above twelve settles it.
        a, b = int(m.group(1)), int(m.group(2))
        if a > 12:
            day, mon = a, b
        elif b > 12 or order == "mdy":
            day, mon = b, a
        else:
            day, mon = a, b
        return "{}-{:02d}-{:02d}".format(m.group(3), mon, day)
    try:
        import pandas as pd
        d = pd.to_datetime(s, errors="coerce")
        return "" if d is None or d != d else d.date().isoformat()
    except Exception:
        return ""
