#!/usr/bin/env python3
"""Qualify a monthly drop — is everything there, and is anything short?

    python tools/drop_check.py <folder>              one month
    python tools/drop_check.py --root <intake>       every month, newest first
    python tools/drop_check.py <folder> --json x.json

A client sends a folder once a month. Before anything is run against it,
somebody has to answer one question: is this a complete drop? Today that is
answered by running the month and seeing what comes out thin. This answers it
in a few seconds, before the run.

The states are the ones a dashboard needs:

    GREEN   present, and recognised as what it should be
    AMBER   present but short, or more than one where one was expected, or
            absent where the pipeline carries on without it and comes out
            weaker for it
    RED     absent, and the month cannot be run or declared without it
    GREY    absent, and HARP ships its own copy — nothing to chase

RECOGNISED, NOT NAMED
    Every verdict comes from `harp.package`, which recognises a file by the
    columns it carries. Nothing here reads a filename to decide what a file
    is: the filenames in this data have been proven wrong three separate ways
    and a checker that trusted them would pass a drop that the run then
    failed on.

    Three kinds of file have no columns to read — a lot details sheet, a
    shipment advice and a producer's declaration are all documents — so
    anything the sorter could not place is offered to those three readers
    before it is called a finding. That is what the run and the GUI do, and a
    checker that skipped it would report a shipment advice as an unknown file.

WHY "SHOULD THERE BE MORE OF THESE?" IS ANSWERED FROM THE OTHER MONTHS
    Some categories arrive as one file and some as forty. A boom contract
    count of 26 is normal and a count of 0 is a missing export, but there is
    no fixed number to test against — the mill's own export habits changed
    twice this year. So the test is the other months in the same intake: a
    category that every other month fills with dozens, and this one fills
    with two, is flagged. It needs three other months to say anything, and
    says nothing until it has them rather than inventing a threshold.

A finding is not an error. A file nothing matched may be the client sending
something new, and it is listed so it is noticed rather than skipped.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harp import package                                        # noqa: E402

GREEN, AMBER, RED, GREY = "green", "amber", "red", "grey"
WORST = [GREY, GREEN, AMBER, RED]          # ascending severity
GLYPH = {GREEN: "●", AMBER: "●", RED: "●", GREY: "○"}
ANSI = {GREEN: "\033[32m", AMBER: "\033[33m", RED: "\033[31m",
        GREY: "\033[90m", "off": "\033[0m"}

# A category is one row of the dashboard.
#
#   kinds       what `harp.package` calls it. More than one where the same
#               thing arrives in two shapes - a producer declares either a
#               boundary or a list of permit numbers, and both are the same
#               act
#   absent      the state when nothing in the drop matched
#   one_only    one file is the whole statement, so a second is ambiguity
#               rather than more data - the run takes the first and ignores
#               the rest, which is worth saying out loud
#   peers       whether a thin count is tested against the other months
#   why         what the pipeline does with it, and what is lost without it
CATEGORIES = [
    ("supply_list", "Supply list", ("job_list",), RED, True, False,
     "the client's own record of what needs answering. The run stops without "
     "it."),
    ("deliveries", "Chip delivery record", ("delivery_record",), RED, True,
     False,
     "what actually arrived, by mass. Without it the month resolves the whole "
     "register instead of the month, and no lot can be walked back."),
    ("log_deliveries", "Log delivery records", ("log_delivery",), RED, False,
     True,
     "which timber marks arrived and when - booms, scale returns and load "
     "exports. These are a month's strongest evidence; a drop short of them "
     "does not fail, it comes out quietly thinner."),
    ("private_marks", "Private timber mark extract", ("private_marks",),
     AMBER, False, False,
     "private marks to the parcels they were scaled from. Accumulates, so "
     "earlier extracts still stand - a month without one loses only the marks "
     "first seen this month."),
    ("declarations", "Supplier declarations",
     ("producer_geodata", "declaration"), AMBER, False, True,
     "harvest areas a producer gave us in their own file, taken at their "
     "word. The highest tier of evidence in the drop."),
    ("lot_list", "Lot list", ("lot_list",), RED, True, False,
     "the month's production lots - what was made, when, how much, and the "
     "measured species split. Every lot package starts here."),
    # Grey rather than amber when absent. These two are asked for one lot at a
    # time, after a customer requests a package - they are not part of the
    # monthly dump, and two standing amber lights on every complete drop would
    # train whoever is looking at this screen to ignore the amber ones.
    ("lot_details", "Lot details sheets", ("lot_details",), GREY, False,
     False,
     "the mill's own record of one lot: weights as shipped, bale and unit "
     "counts, measured furnish. Asked for per lot, so absence is normal - but "
     "a provenance record for a lot in this month will be short those "
     "fields."),
    ("advices", "Shipment advices", ("shipment_advice",), GREY, False, False,
     "customer, vessel, voyage and destination for a shipment. Also per lot. "
     "Without one a provenance record can name the disposition and nothing "
     "else about where the pulp went."),
    ("register", "Supplier register", ("supplier_register",), GREY, True,
     False,
     "ours, not the client's - says which suppliers still need a search area. "
     "A packaged copy is used when the drop has none."),
    ("mills", "Mill locations", ("mill_locations",), GREY, True, False,
     "ours. Reference data for the search areas; a packaged copy is used when "
     "the drop has none."),
]

# Why a grey circle is grey. Four categories are absent from a complete drop
# for two different reasons, and "nothing to chase" and "HARP has its own" are
# not the same answer to whoever is looking at the screen.
GREY_NOTE = {
    "lot_details": "none here, and none expected with a month - asked for "
                   "per lot",
    "advices": "none here, and none expected with a month - asked for per lot",
    "register": "not in this drop - HARP uses its own copy",
    "mills": "not in this drop - HARP uses its own copy",
}

# How far below the other months a count has to fall before it is called
# short, and how many other months are needed before the comparison means
# anything. Half the median is deliberately loose: the point is to catch an
# export that did not run, not to police a quiet month.
PEER_SHARE = 0.5
PEER_MONTHS = 3

# Which `harp.package` kinds each category claims, from the table above, so
# the lookup exists in one place rather than being rebuilt wherever it is
# wanted.
CATEGORY_KINDS = {key: kinds for key, _l, kinds, *_rest in CATEGORIES}

# Who each category belongs to. Three audiences, and the upload screen should
# only ever show one of them.
#
#   month   what the client sends every month. These are the rows that belong
#           on their screen, and the only ones that decide whether a month is
#           complete
#   lot     asked for one lot at a time, after a customer requests a package.
#           Not part of a monthly upload, so a row for it on the upload screen
#           is a light nobody can turn green
#   ours    the supplier register and the mill locations. HARP ships both, and
#           when a client does have new mills or suppliers for us it is a
#           change we make at the back end, not a file they drop in a folder.
#           Showing these to whoever is uploading asks them for something
#           that was never theirs to send
OURS = {"register", "mills"}
PER_LOT = {"lot_details", "advices"}


def audience(key: str) -> str:
    return "ours" if key in OURS else "lot" if key in PER_LOT else "month"


@dataclass
class Row:
    key: str
    label: str
    state: str
    count: int
    audience: str = "month"
    files: list = field(default_factory=list)
    note: str = ""
    why: str = ""
    rows: int = 0           # records across the category's files
    summary: str = ""       # one plain line for the upload screen


def submission(folder: str) -> str:
    """The folder a run would actually read.

    A month arrives as <intake>/YYYY-MM/<submission-id>/, and a correction
    arrives as a second submission with the first left exactly as processed.
    Pointed at the month, this takes the latest submission - the same choice
    the pipeline makes, because a checker that qualified a different folder
    from the one that runs would be worse than no checker.
    """
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        return folder
    subs = sorted((d for d in os.listdir(folder)
                   if re.match(r"^\d{4}-\d{2}-\d{3}$", d)
                   and os.path.isdir(os.path.join(folder, d))), reverse=True)
    return os.path.join(folder, subs[0]) if subs else folder


def month_of(folder: str) -> str:
    """The month a folder belongs to, from the intake layout alone."""
    for part in reversed(os.path.abspath(folder).split(os.sep)):
        m = re.match(r"^(\d{4}-\d{2})", part)
        if m:
            return m.group(1)
    return ""


def months_in(root: str) -> list:
    """Every month in an intake root, newest first, as (month, folder)."""
    out = []
    if not root or not os.path.isdir(root):
        return out
    for name in sorted(os.listdir(root), reverse=True):
        if not re.match(r"^\d{4}-\d{2}$", name):
            continue
        path = os.path.join(root, name)
        if os.path.isdir(path):
            out.append((name, submission(path)))
    return out


def recognise(folder: str, ocr: bool = True) -> dict:
    """What is in a drop, by kind.

    `package.sort_package` does the work. What is added here is the second
    look at anything it could not place: a document has no columns, so a lot
    details sheet, a shipment advice and a scanned declaration all arrive as
    unknown and have to be offered to the readers that know their shape.
    Without this a drop holding a shipment advice reports a finding and an
    absent category, which is two wrong answers from one missed file.
    """
    items = package.sort_package(folder)
    left = []
    for it in items.pop("unknown", []) or []:
        path = getattr(it, "path", "")
        kind = _sniff(path, ocr)
        if kind:
            it.kind = kind
            items.setdefault(kind, []).append(it)
        else:
            left.append(it)
    if left:
        items["unknown"] = left
    # A declaration can also be filed as plain geometry, which is not wrong -
    # it does carry a geometry column - but it is a producer's own account of
    # where their wood came from and belongs in that category.
    for it in list(items.get("supplier_geodata") or []):
        if _declaration(getattr(it, "path", "")):
            items["supplier_geodata"].remove(it)
            it.kind = "declaration"
            items.setdefault("declaration", []).append(it)
    if not items.get("supplier_geodata"):
        items.pop("supplier_geodata", None)
    return items


def _sniff(path: str, ocr: bool) -> str:
    """What an unplaced file turns out to be, or an empty string.

    Order matters. A lot details sheet and a shipment advice are both the
    mill's own stationery and both mention a lot; the details sheet is asked
    first because its test is the stricter of the two - a heading in the first
    two lines - and a shipment advice never has it.
    """
    if _declaration(path):
        return "declaration"
    try:
        from harp import lot_details
        if lot_details.looks_like(path):
            return "lot_details"
    except Exception:
        pass
    try:
        from harp import shipment_advice
        if path.lower().endswith(".pdf"):
            # A scan has no text layer, and reading one costs a few seconds
            # of OCR. The answer is cached beside the file, so it is paid
            # once - but --fast skips it for a check that has to be quick.
            text = shipment_advice.read_text(path, ocr=ocr)
            if shipment_advice.is_advice(text):
                return "shipment_advice"
    except Exception:
        pass
    try:
        from harp import log_deliveries
        if log_deliveries.looks_like(path):
            return "log_delivery"
    except Exception:
        pass
    return ""


def _declaration(path: str) -> str:
    try:
        from harp import declarations
        return declarations.looks_like(path)
    except Exception:
        return ""


# Opened and ignored on purpose. An Excel lock file is not a delivery, and an
# OCR cache is something HARP wrote itself.
IGNORE_EXT = (".ocr.txt",)
IGNORE_PREFIX = ("~$", ".")
# Ours, left in the drop by us: a README written when the month was filed, and
# a tree listing written by pack_source. These are named rather than
# recognised, which is the one place in this tool where a filename decides
# anything - and it decides only whether a file of OURS is worth reporting,
# never what a client's file is.
IGNORE_NAME = ("readme.md", "readme.txt")
IGNORE_START = ("tree_map_",)


def _not_opened(folder: str) -> list:
    """Files in the drop that the sorter never opens, and subfolders.

    `package.READABLE` is six extensions. A shapefile, a KML, a zip, a Word
    document or an email sitting in a drop is invisible to every other part of
    HARP - it is not unrecognised, it is unseen, which is the one failure a
    completeness check must not reproduce. Subfolders are named for the same
    reason: the sorter reads one level, so a client who nests their exports
    gets a green light over an empty folder.
    """
    out = []
    if not os.path.isdir(folder):
        return out
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        low = name.lower()
        if (name.startswith(IGNORE_PREFIX) or low.endswith(IGNORE_EXT)
                or low in IGNORE_NAME or low.startswith(IGNORE_START)):
            continue
        if os.path.isdir(path):
            out.append({"file": name + os.sep,
                        "note": "a subfolder - the sorter reads one level "
                                "only, so nothing in it is seen"})
            continue
        if not name.lower().endswith(package.READABLE):
            out.append({"file": name,
                        "note": "never opened - {} is not a file type HARP "
                                "reads".format(
                                    os.path.splitext(name)[1] or "no extension")})
    return out


def _file_list(items: dict, rows: list, extras: list) -> list:
    """Every file in the drop, with what it turned out to be.

    The categories answer "is the drop complete". This answers the other
    question the upload screen has to answer, which is "what did I just send
    you" - one line per file, as it lands. A file inherits its category's
    colour, because the thing wrong with a second supply list is wrong with
    both copies of it and belongs on both lines.
    """
    where = {k: r for r in rows for k in CATEGORY_KINDS[r.key]}
    out = []
    for kind in sorted(items):
        row = where.get(kind)
        for it in items[kind] or []:
            path = getattr(it, "path", "")
            out.append({
                "file": os.path.basename(path),
                "kind": kind,
                "category": row.key if row else "",
                "label": row.label if row else "not accounted for",
                "state": row.state if row else AMBER,
                "rows": getattr(it, "rows", 0) or 0,
                "why": (getattr(it, "note", "") or "")[:200],
            })
    known = {f["file"] for f in out}
    for e in extras:
        if e["file"] in known:
            continue
        out.append({"file": e["file"], "kind": "", "category": "",
                    "label": "not accounted for", "state": AMBER,
                    "rows": 0, "why": e["note"]})
    return sorted(out, key=lambda f: (WORST.index(f["state"]) * -1, f["file"]))


def _summary(label: str, state: str, n: int, records: int, note: str) -> str:
    """One category in a line a client can read without the legend."""
    if not n:
        return "{}: {}".format(label, note or "not in this drop")
    found = "{} file{}".format(n, "" if n == 1 else "s")
    if records:
        found += ", {:,} record{}".format(records, "" if records == 1 else "s")
    line = "{}: found, {}".format(label, found)
    return line + (" - " + note if note and state != GREEN else "")


def _month_check(month: str, items: dict) -> dict:
    """Which months the delivery record's loads fall in, against the folder.

    Read through the same reader the walkback uses, so a date the run would
    read is the date judged here. Says nothing - rather than guessing - when
    there is no month to compare with or no dated delivery record.
    """
    out = {"month": month, "content_months": {}, "state": "", "note": ""}
    paths = [getattr(it, "path", "") for it in
             (items.get("delivery_record") or [])]
    if not month or not paths:
        return out
    from collections import Counter
    from harp import lots
    seen: Counter = Counter()
    for path in paths:
        try:
            for r in lots.read_deliveries(path, log=lambda *_a: None):
                when = r.get("when")
                if when is not None:
                    seen[when.strftime("%Y-%m")] += 1
        except Exception:
            continue
    if not seen:
        return out
    total = sum(seen.values())
    out["content_months"] = dict(sorted(seen.items()))
    share = seen.get(month, 0) / total
    if not seen.get(month):
        out["state"] = RED
        out["note"] = ("the delivery record is for {}, not {} - check the "
                       "month chosen".format(" and ".join(sorted(seen)),
                                             month))
    elif share < 0.5:
        out["state"] = AMBER
        out["note"] = ("only {:.0f}% of the loads in the delivery record are "
                       "dated {}".format(100 * share, month))
    else:
        out["state"] = GREEN
        out["note"] = "{:.0f}% of {:,} loads dated {}".format(
            100 * share, total, month)
    return out


def _readiness(rows: list, blockers: list, readable: int,
               backfill: bool) -> tuple:
    """Whether the month can go forward, as a word and a sentence.

        ready       every monthly category green
        usable      nothing missing that stops a run, but something short:
                    it can run, and will come out thinner
        not ready   something the run cannot do without
    """
    if backfill:
        return "not ready", ("declarations only - nothing was submitted for "
                             "this month")
    if not readable:
        return "not ready", "nothing in this drop could be read"
    red = [b for b in blockers if b["state"] == RED]
    amber = [b for b in blockers if b["state"] == AMBER]
    if red:
        return "not ready", "cannot run: " + "; ".join(
            "{} - {}".format(b["label"], b["why"]) for b in red)
    if amber:
        return "usable", "can run, but short: " + "; ".join(
            b["label"] for b in amber)
    return "ready", "everything expected is here"


def check(folder: str, peers: dict | None = None, ocr: bool = True) -> dict:
    """One drop, qualified.

    `peers` is {category key: [counts from other months]}. Without it the
    "should there be more of these?" test is simply not run, which is the
    right answer when there is nothing to compare against.
    """
    folder = submission(folder)
    items = recognise(folder, ocr=ocr)
    rows = []
    for key, label, kinds, absent, one_only, use_peers, why in CATEGORIES:
        found = [it for k in kinds for it in (items.get(k) or [])]
        names = [os.path.basename(getattr(it, "path", "")) for it in found]
        n = len(found)
        state, note = GREEN, ""
        if not n:
            state = absent
            note = "not in this drop" if absent != GREY else GREY_NOTE[key]
        elif one_only and n > 1:
            state = AMBER
            note = ("{} of these, where one is the whole statement - the run "
                    "takes {} and ignores the rest".format(n, names[0]))
        elif use_peers and peers:
            other = [c for c in (peers.get(key) or []) if c > 0]
            if len(other) >= PEER_MONTHS:
                med = statistics.median(other)
                if n < med * PEER_SHARE:
                    state = AMBER
                    note = ("{} here, against {:.0f} in a typical month - "
                            "should there be more?".format(n, med))
        records = sum(getattr(it, "rows", 0) or 0 for it in found)
        rows.append(Row(key=key, label=label, state=state, count=n,
                        audience=audience(key), files=names, note=note,
                        why=why, rows=records,
                        summary=_summary(label, state, n, records, note)))

    # Everything the ten categories did not claim. Two things end up here and
    # both would otherwise be counted nowhere at all, which is worse than a
    # red light: `harp.package` knows kinds no category covers - bare supplier
    # geometry with no originator, and a harvest units download from an old
    # DMP - and a folder can hold file types the sorter never opens. A drop
    # cannot be called complete while anything in it is unaccounted for, so
    # anything not claimed is named.
    claimed = {k for _key, _l, kinds, *_rest in CATEGORIES for k in kinds}
    findings = []
    for kind in sorted(items):
        if kind in claimed:
            continue
        for it in items[kind] or []:
            note = (getattr(it, "note", "") or "")
            if kind != "unknown":
                note = "read as {} - no category covers it. {}".format(
                    kind, note)
            findings.append({"file": os.path.basename(getattr(it, "path", "")),
                             "note": note[:160]})
    extras = _not_opened(folder)
    findings.extend(extras)
    readable = sum(len(v) for v in items.values())
    overall = max((r.state for r in rows), key=WORST.index) if rows else RED
    if not readable:
        overall = RED

    # A month that holds declarations and nothing else was never a client
    # drop. Mosaic's boom contracts name the production month they belong to,
    # so a 2026 delivery backfills 2025-10 - and marking that month red for a
    # missing supply list raises an alarm about a month nobody ever declared.
    # Said plainly instead, so a complete intake can read as complete.
    filled = {r.key for r in rows if r.count}
    backfill = bool(filled) and filled <= {"declarations"}
    if backfill:
        overall = GREY
        for r in rows:
            # The empty rows go grey with it. A red circle beside "Lot list"
            # on 2025-10 sends somebody to ask the client for a lot list that
            # was never going to exist.
            if not r.count:
                r.state, r.note = GREY, "nothing was submitted for this month"
            # And the declarations that ARE here stop being judged thin. Eight
            # booms against a typical month's thirty-two is what a backfill
            # looks like, not a short one - the comparison is against months
            # that were submitted, and this one never was.
            elif r.state == AMBER and "should there be more" in r.note:
                r.state, r.note = GREEN, "back-dated from a later drop"

    # Whether the month can be accepted, and if not, what is standing in the
    # way. A screen that offers an Accept button needs this as an answer, not
    # as something to work out from ten colours - and the reasons have to come
    # back with it, because "cannot accept" with nothing named is the most
    # annoying message software produces.
    # Only the monthly categories can block a month. The two that are ours
    # are never the client's to send, and the per-lot sheets are asked for
    # after a month is long accepted.
    blockers = [{"category": r.key, "label": r.label, "state": r.state,
                 "why": r.note or r.why}
                for r in rows
                if r.audience == "month" and r.state in (RED, AMBER)]

    # Whether the files are for the month they were submitted under. The
    # folder's month is a label somebody typed; the delivery record's dates
    # are what the run will actually declare. A drop filed under the wrong
    # month is red, because running it names one month and fills it with
    # another - the run itself stops on the same test, but an upload screen
    # should say so before anyone presses Submit.
    month_check = _month_check(month_of(folder), items)
    if month_check.get("state") == RED and not backfill:
        blockers.insert(0, {"category": "month", "label": "Month",
                            "state": RED, "why": month_check["note"]})
        overall = RED
    readiness, verdict = _readiness(rows, blockers, readable, backfill)
    return {
        "month": month_of(folder),
        "readiness": readiness,
        "verdict": verdict,
        "month_check": month_check,
        "folder": folder,
        "checked": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "overall": overall,
        "acceptable": not blockers and not backfill,
        "blockers": blockers,
        "files_read": readable,
        "backfill": backfill,
        "note": ("declarations only - a backfill from a later drop, not a "
                 "month that was ever submitted" if backfill else ""),
        "categories": [asdict(r) for r in rows],
        "files": _file_list(items, rows, extras),
        "findings": findings,
    }


def peer_counts(root: str, skip: str = "", ocr: bool = False) -> dict:
    """Category counts for every month in an intake, for the thin test.

    Run without OCR and without the document readers: the categories that use
    this test are all recognised by their columns, and a peer scan that opened
    every scanned PDF in thirteen months would take minutes to answer a
    question about boom contracts.
    """
    out: dict = {}
    for month, folder in months_in(root):
        if skip and os.path.abspath(folder) == os.path.abspath(skip):
            continue
        items = package.sort_package(folder)
        for key, _l, kinds, _a, _o, use_peers, _w in CATEGORIES:
            if not use_peers:
                continue
            out.setdefault(key, []).append(
                sum(len(items.get(k) or []) for k in kinds))
    return out


def report(result: dict, colour: bool = True, verbose: bool = False,
           show_all: bool = False) -> str:
    """The console form. One line per category, worst-case headline first.

    Only the monthly categories by default - the same six rows the upload
    screen should carry. `show_all` adds the per-lot sheets and the two files
    that are ours, which is a view for us and not for a client.
    """
    def paint(text, state):
        if not colour:
            return text
        return ANSI[state] + text + ANSI["off"]

    out = []
    head = "{}   {} file(s) read   {}".format(
        result.get("month") or os.path.basename(result["folder"]),
        result["files_read"], result["overall"].upper())
    out.append("")
    out.append(paint(head, result["overall"]))
    if result.get("note"):
        out.append("  " + result["note"])
    mc = result.get("month_check") or {}
    if mc.get("note"):
        out.append("  month: " + paint(mc["note"], mc["state"] or GREY))
    out.append("-" * 72)
    for c in result["categories"]:
        if not show_all and c.get("audience", "month") != "month":
            continue
        count = str(c["count"]) if c["count"] else "–"
        # The state is spelt out as well as coloured. A log file, a pipe and
        # a Windows console with no ANSI all drop the colour, and amber and
        # red are the same glyph without it - which is the one distinction
        # this whole tool exists to draw.
        out.append("  {} {:<5} {:<28} {:>3}  {}".format(
            paint(GLYPH[c["state"]], c["state"]),
            c["state"] if c["state"] != GREEN else "", c["label"], count,
            c["note"] or (", ".join(c["files"][:2])
                          + ("  +{}".format(len(c["files"]) - 2)
                             if len(c["files"]) > 2 else ""))))
        if verbose and c["why"]:
            out.append("      {}".format(c["why"]))
    if result["findings"]:
        out.append("")
        out.append("  {} file(s) not accounted for by any category - a "
                   "finding, not an error".format(len(result["findings"])))
        for f in result["findings"]:
            out.append("      {:<46} {}".format(f["file"][:46], f["note"][:80]))
    out.append("")
    if result["acceptable"]:
        out.append("  accepted")
    elif result.get("backfill"):
        # Not "not accepted". There is nothing here to accept or to chase -
        # saying a month failed when it was never submitted is how a clean
        # intake comes to look like a broken one.
        out.append("  nothing to accept - a backfill")
    else:
        out.append("  not accepted - {}".format(
            ", ".join(b["label"] for b in result["blockers"])))
    if result.get("verdict"):
        out.append("  {}: {}".format(result.get("readiness", ""),
                                     result["verdict"]))
    return "\n".join(out)


def file_report(result: dict, colour: bool = True) -> str:
    """What each file in the drop turned out to be.

    The upload screen's other half: the categories say whether the month can
    be accepted, this says what the client actually sent. Worst first, because
    the file somebody has to do something about should not be below the
    fold.
    """
    def paint(text, state):
        return text if not colour else ANSI[state] + text + ANSI["off"]

    out = ["", "  {} file(s) in {}".format(len(result["files"]),
                                           result["month"]
                                           or result["folder"]), "-" * 72]
    for f in result["files"]:
        out.append("  {} {:<46} {:<22} {}".format(
            paint(GLYPH[f["state"]], f["state"]), f["file"][:46],
            f["label"][:22],
            "{:,} row{}".format(f["rows"], "" if f["rows"] == 1 else "s")
            if f["rows"] else ""))
        if f["state"] != GREEN and f["why"]:
            out.append("      {}".format(f["why"][:100]))
    return "\n".join(out)


def year_report(results: list, colour: bool = True,
                show_all: bool = False) -> str:
    """Every category against every month of a year, as a grid.

    One month at a time answers "can I accept this drop". A declaration covers
    a year, and the question there is different: has any category been missed
    across the whole period? A column of green with one amber in March is
    invisible when the months are read one after another and obvious here.
    """
    # In the grid there is no room to spell the state out, so the glyph has to
    # carry it whether or not there is colour. One circle for green, amber and
    # red makes a red September read as a clean month the moment the grid is
    # pasted into an email, a ticket or a chat - which is most of what a grid
    # like this gets used for.
    mark = {GREEN: "●", AMBER: "▲", RED: "✗", GREY: "○"}

    def paint(text, state):
        return text if not colour else ANSI[state] + text + ANSI["off"]

    out = []
    years = sorted({r["month"][:4] for r in results if r["month"]},
                   reverse=True)
    for year in years:
        months = sorted((r for r in results if r["month"].startswith(year)),
                        key=lambda r: r["month"])
        label = {c["key"]: c["label"] for c in months[0]["categories"]}
        out.append("")
        out.append("  {}   {} month(s) in the intake".format(year,
                                                             len(months)))
        out.append("-" * 72)
        out.append("  {:<28}{}".format(
            "", " ".join(m["month"][5:] for m in months)))
        keys = [c["key"] for c in months[0]["categories"]
                if show_all or c.get("audience", "month") == "month"]
        for key in keys:
            cells = []
            for m in months:
                c = next(x for x in m["categories"] if x["key"] == key)
                cells.append(paint(mark[c["state"]], c["state"]) + " ")
            out.append("  {:<28}{}".format(label[key][:28], " ".join(cells)))
        out.append("  {:<28}{}".format(
            "the month", " ".join(paint(mark[m["overall"]], m["overall"])
                                  + " " for m in months)))
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Qualify a monthly drop: green, amber or red per category.")
    ap.add_argument("folder", nargs="?", default="",
                    help="a month folder or one submission inside it")
    ap.add_argument("--root", default="",
                    help="an intake root - check every month in it")
    ap.add_argument("--json", default="",
                    help="write the result as JSON (for the upload screen)")
    ap.add_argument("--fast", action="store_true",
                    help="skip OCR - a scanned advice will not be recognised")
    ap.add_argument("--no-peers", action="store_true",
                    help="skip the comparison against the other months")
    ap.add_argument("--no-colour", action="store_true")
    ap.add_argument("--why", action="store_true",
                    help="print what each category is used for")
    ap.add_argument("--all", action="store_true",
                    help="also show the per-lot sheets and our own reference "
                         "files - a view for us, not for a client")
    ap.add_argument("--files", action="store_true",
                    help="also list every file and what it was taken to be")
    ap.add_argument("--year", action="store_true",
                    help="with --root, a grid of category against month")
    args = ap.parse_args()

    if not args.folder and not args.root:
        ap.error("give a folder, or --root an intake directory")

    colour = not args.no_colour and sys.stdout.isatty()
    results = []

    if args.root:
        root = os.path.abspath(args.root)
        peers = {} if args.no_peers else peer_counts(root)
        for month, folder in months_in(root):
            results.append(check(folder, peers=peers, ocr=not args.fast))
    else:
        folder = submission(args.folder)
        root = os.path.dirname(os.path.dirname(folder))
        peers = {}
        if not args.no_peers and re.match(r"^\d{4}-\d{2}$",
                                          os.path.basename(
                                              os.path.dirname(folder))):
            peers = peer_counts(root, skip=folder)
        results.append(check(folder, peers=peers, ocr=not args.fast))

    for r in results:
        print(report(r, colour=colour, verbose=args.why,
                     show_all=args.all))
        if args.files:
            print(file_report(r, colour=colour))

    if len(results) > 1:
        if args.year:
            print(year_report(results, colour=colour,
                              show_all=args.all))
        print()
        print("-" * 72)
        mark = {GREEN: "●", AMBER: "▲", RED: "✗", GREY: "○"}
        for r in results:
            print("  {}  {}   {}{}".format(
                mark[r["overall"]], r["month"], r["overall"].upper(),
                "" if r["acceptable"] or r["backfill"] else "   not accepted"))

    if args.json:
        blob = results[0] if len(results) == 1 else {"months": results}
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(blob, fh, indent=2)
        print("\nwritten to {}".format(args.json))

    return 1 if any(r["overall"] == RED for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
