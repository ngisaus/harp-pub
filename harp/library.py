"""The monthly library, and how a month gets into it.

    harp library                        what is on the shelf
    harp library build --month 2026-05  raw month → validate → clean → pending
    harp library promote --month 2026-05  pending → library, once a person says so

WHY A LIBRARY
-------------
A lot's chips reach back past the month the lot was made - a June lot has
already been seen reaching twelve days into May. So resolving a lot means
opening several months, and that only works if each month has one obvious file
rather than five timestamped candidates.

The outbox is a working area: run a month four times while getting it right and
all four are in there. The library holds the one that was right.

    <library>/2026-05/harvest.geojson     the geometry
    <library>/2026-05/deliveries.csv      the loads, for the walkback
    <library>/2026-05/manifest.json       what it was built from, and by whom

THREE STATES, NOT TWO
---------------------
    working     data/outbox/<month>_run-<n>   runs, reruns, experiments
    pending     <library>/pending/YYYY-MM     waiting on a person
    library     <library>/YYYY-MM             approved
    quarantine  <quarantine>/YYYY-MM_run-<n>  needs hands on it

**Quarantine is outside the library**, not a folder within it. The library is
an archive of finished months and nothing in it should need qualifying; a month
that failed validation is a work item and belongs where work items live. Its
own top-level path, keyed by run rather than by month, because a month can fail
more than once.

That is not a failure state so much as an admission. Early months will contain
geometry the automated cleaner cannot fix, and a month sitting in quarantine
with its findings beside it is more useful than one that failed silently or,
worse, one that was promoted while still broken.

THE CYCLE
---------
A raw month is validated, cleaned, and validated again, up to a limit. If
Required findings remain after the last pass, it goes to quarantine rather than
pending.

    raw → validate → clean → validate → clean → validate → pending
                                                         └→ quarantine

Recommended findings never block. They are reported and carried through,
because a warning that stops a month is a warning that gets switched off.

PROMOTION IS DELIBERATE
-----------------------
Nothing reaches the library without a person saying so. `require_approval` in
config is the switch, and it defaults to on. The eventual intent is a service
that promotes clean months by itself; until the cleaner is tuned for this data
rather than for supplier submissions, a human looks first.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from collections import Counter
from datetime import datetime

MONTH = re.compile(r"^\d{4}-\d{2}$")

# How many validate/clean rounds before giving up and asking for a person.
DEFAULT_MAX_PASSES = 3

# Passed to eudr_clean. Every one of these changes what is being asserted about
# a plot, so they are opt-in and configured rather than assumed.
# Passed to eudr_clean. Every one of these changes what is being asserted
# about a plot, so each was decided rather than defaulted - see
# docs/HPA1_EUDR_Processing_Settings_v1_0.md for the reasoning behind each.
# The config can override any of them.
DEFAULT_CLEAN = {
    # Fill every hole. They are real - reserves and riparian strips a
    # producer says they did not cut - but EUDR wants solid polygons and
    # TRACES NT fills them anyway, so better it happens here and is recorded.
    # The largest seen is 3.8 ha; this threshold swallows all of them.
    "hole_mode": "fill",
    "hole_threshold": 99999.0,
    # Exact duplicate geometry only, in 0.5.6 - a producer exporting blocks
    # that share constituent polygons.
    "fix_overlaps": True,
    # Purge slivers rather than convert them: they are artefacts of geometry
    # repair, and converting them to points would declare them as plots.
    "convert_degenerate_to_points": False,
    # The EUDR convention: a plot under 4 ha may be given as one coordinate.
    "convert_small_polygons": True,
    "clean_properties": True,
    "pad_short_coordinates": True,
    "remove_proximate_vertices": True,
    "parallel": True,
}

# Findings reported but not enforced. See _split_findings.
DEFAULT_SUPPRESS = ("2.1.2", "2.1.5")


def settings(cfg) -> dict:
    lib = ((getattr(cfg, "sources", None) or {}).get("library") or {})
    out = {
        "path": lib.get("path") or os.path.join(cfg.paths.outbox, "..",
                                                "library"),
        "require_approval": lib.get("require_approval", True),
        "max_passes": int(lib.get("max_passes", DEFAULT_MAX_PASSES)),
        "country_iso2": lib.get("country_iso2") or None,
        "clean": {**DEFAULT_CLEAN, **(lib.get("clean") or {})},
        "suppress": tuple(lib.get("suppress", DEFAULT_SUPPRESS) or ()),
    }
    out["path"] = os.path.abspath(os.path.expandvars(
        os.path.expanduser(out["path"])))
    q = lib.get("quarantine")
    out["quarantine"] = os.path.abspath(os.path.expandvars(
        os.path.expanduser(q))) if q else _dirs(out["path"])["quarantine"]
    return out


def _dirs(root: str, quarantine: str = "") -> dict:
    return {"root": root,
            "pending": os.path.join(root, "pending"),
            # Alongside the library rather than inside it, unless configured
            # elsewhere. See the note at the top.
            "quarantine": quarantine or os.path.join(
                os.path.dirname(root.rstrip(os.sep)) or ".",
                "harp-quarantine")}


# ──────────────────────────────── reading ──────────────────────────────────

def months(root: str, quarantine: str = "") -> list[dict]:
    """What is on the shelf, and what is waiting."""
    out = []
    if not os.path.isdir(root):
        return out
    d = _dirs(root, quarantine)
    for state, base in (("library", root), ("pending", d["pending"]),
                        ("quarantine", d["quarantine"])):
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            # A quarantined folder is `YYYY-MM_run-nnnnnn`; the others are
            # plain months.
            month_part = name.split("_")[0]
            if not MONTH.match(month_part):
                continue
            path = os.path.join(base, name)
            if not os.path.isdir(path):
                continue
            man = {}
            mp = os.path.join(path, "manifest.json")
            if os.path.isfile(mp):
                try:
                    with open(mp, encoding="utf-8") as fh:
                        man = json.load(fh)
                except Exception:
                    man = {}
            out.append({"month": month_part, "folder": name,
                        "state": state, "path": path,
                        "features": man.get("features"),
                        "approved_by": man.get("approved_by"),
                        "findings": man.get("findings_remaining"),
                        "manifest": man})
    return out


def _month_file(folder: str) -> str:
    """The one harvest file in a folder, chosen rather than stumbled upon.

    A validated file beats an unvalidated one, and a real month beats a
    quarantined copy. Directory order is not an answer: "-UNVALIDATED" sorts
    before "-pending", so taking the first match shelved last week's
    unchecked month over the one that had just passed.
    """
    best, rank = "", 9
    for name in sorted(os.listdir(folder)):
        if not (name.startswith("harvest-") and name.endswith(".geojson")):
            continue
        r = (2 if "UNVALIDATED" in name else
             3 if "QUARANTINED" in name else 1)
        if r < rank:
            best, rank = os.path.join(folder, name), r
    return best


def read_month(root: str, month: str, quarantine: str = "",
               log=print) -> list[dict]:
    """A month's geometry, from the library only.

    Deliberately does not fall back to pending. A lot resolved against an
    unapproved month would look identical to one resolved against an approved
    one, and the difference matters.
    """
    path = os.path.join(root, month, "harvest-{}.geojson".format(month))
    if not os.path.isfile(path):
        # A month approved before the naming changed.
        legacy = os.path.join(root, month, "harvest.geojson")
        if os.path.isfile(legacy):
            path = legacy
    if not os.path.isfile(path):
        d = _dirs(root, quarantine)
        if os.path.isdir(os.path.join(d["pending"], month)):
            raise FileNotFoundError(
                "{} is pending, not on the shelf. It has not been approved, "
                "so nothing should be declared from it yet.".format(month))
        if os.path.isdir(d["quarantine"]):
            for name in os.listdir(d["quarantine"]):
                if name.startswith(month):
                    raise FileNotFoundError(
                        "{} is in quarantine with findings outstanding. It "
                        "needs work before it can be declared from.".format(
                            month))
        raise FileNotFoundError(
            "no month {} in the library at {}".format(month, root))
    with open(path, encoding="utf-8") as fh:
        feats = json.load(fh).get("features") or []
    log("  {:>7,} feature(s) from {}".format(len(feats), month))
    return feats


# ──────────────────────────── the validate cycle ───────────────────────────

def _as_json_types(value):
    """The same structure with tuples turned into lists.

    Shapely hands back coordinates as tuples, and several stages build
    geometry through it. Written to a file that difference disappears - JSON
    has one kind of sequence - but the cleaner is handed the collection in
    memory and checks the type, so a month that had been through geometry
    repair failed on "'coordinates' must be a list, got tuple". It never
    showed while the month was cleaned from a file on disk.
    """
    if isinstance(value, dict):
        return {k: _as_json_types(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_as_json_types(v) for v in value]
    return value


def _split_findings(findings: list, suppress=()) -> tuple[list, list, list]:
    """Required, recommended, and required-but-held.

    A code in `suppress` is reported rather than enforced: it still appears,
    but it does not send a month to quarantine. That is for rules we have
    judged and decided to carry - 2.1.2 fires on the BC coast because
    Natural Earth is accurate to about a kilometre and a cut block is two
    hundred metres across; 2.1.5 fires because a month holds both countries,
    which is a packaging question and not a fault in the data.

    Held, not hidden. A suppressed finding nobody sees is a rule quietly
    turned off.
    """
    codes = {str(c) for c in (suppress or ())}
    req, held, rec = [], [], []
    for f in findings:
        required = str(f.get("error_type", "")).lower() == "required"
        if required and str(f.get("error_code", "")) in codes:
            held.append(f)
        elif required:
            req.append(f)
        else:
            rec.append(f)
    return req, rec, held


def _summarise(findings: list, log, indent="    ") -> None:
    by = Counter("{} {}".format(f.get("error_code", "?"),
                                str(f.get("label", ""))[:52])
                 for f in findings)
    for label, n in by.most_common(8):
        log("{}{:>5}  {}".format(indent, n, label))
    if len(by) > 8:
        log("{}{:>5}  other codes".format(indent, len(by) - 8))


def _after_cleaning(feats: list[dict], log=print) -> list[dict]:
    """Two things the cleaner leaves behind. Done once, where it is cheap.

    `harp_area_ha` goes stale. A multipolygon the cleaner explodes gives every
    part the parent's total area while `Area` holds the part's own, so a
    27.8 ha figure sits beside an `Area` of 0.018 ha on the same feature -
    427 of January's 872. `Area` is the field EUDR reads and the only one that
    has to be right, so it is the one the other follows.

    `ProductionPlace` stops being unique. The cleaner's suffixing strips an
    existing `_NNN` and renumbers from `_001` within whatever operation is
    running, so a second round collides with the first: January shipped
    'AA545; F-0001_001' on both a polygon and a point. The collision belongs
    to the cleaner and wants fixing there, but uniqueness is HARP's claim to
    make, so HARP is what guarantees it rather than trusting the cleaner to.
    """
    areas = 0
    for f in feats:
        p = f.get("properties") or {}
        a = p.get("Area")
        if isinstance(a, (int, float)) and "harp_area_ha" in p \
                and p["harp_area_ha"] != a:
            p["harp_area_ha"] = a
            areas += 1
    if areas:
        log("  {:,} feature(s) had harp_area_ha refreshed from Area".format(
            areas))

    # Every name first, then the renaming. Taking them as they come would
    # hand a duplicate a number that a later feature already holds - the same
    # mistake as assuming -0002 is free because -0001 was taken.
    taken = {str((f.get("properties") or {}).get("ProductionPlace") or "")
             for f in feats}
    taken.discard("")
    seen, renamed = set(), 0
    for f in feats:
        p = f.get("properties") or {}
        name = str(p.get("ProductionPlace") or "")
        if not name:
            continue
        if name not in seen:
            seen.add(name)
            continue
        base = re.sub(r"_\d+$", "", name)
        n = 1
        while "{}_{:03d}".format(base, n) in taken:
            n += 1
        p["ProductionPlace"] = "{}_{:03d}".format(base, n)
        taken.add(p["ProductionPlace"])
        seen.add(p["ProductionPlace"])
        renamed += 1
        log("    {} was already used - this one is {}".format(
            name, p["ProductionPlace"]))
    if renamed:
        log("  {:,} duplicate ProductionPlace value(s) renumbered".format(
            renamed))
    return feats


def _failing(required: list, n: int):
    """The features the required findings name, or None if any names none."""
    bad = set()
    for f in required:
        i = f.get("feature_id")
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < n:
            return None
        bad.add(i)
    return bad


def cycle(features: list[dict], max_passes: int, clean_opts: dict,
          country_iso2: str | None = None, log=print, suppress=(),
          always_clean: bool = False) -> dict:
    """Validate, clean, validate again. Returns the outcome.

    Recommended findings never block. A warning that stops a month is a
    warning somebody switches off.

    With `always_clean`, one cleaning pass runs even where nothing required
    it. A lot package is what reaches a customer: Harmac returned files over
    holes in the geometry, and a hole is a recommendation rather than a
    requirement, so a package with nothing required of it was going out
    uncleaned. Holes are the cleaner's to fill - filling them here as well
    would be the same rule kept in two places.
    """
    try:
        from eudr_geojson import validate_file
        from eudr_clean import clean_file
    except ImportError as exc:
        raise RuntimeError(
            "the EUDR libraries are not installed: {}.\n"
            "  pip install eudr_geojson eudr_clean".format(exc))

    # Once, at the door. Geometry built through shapely carries tuples, and
    # the validator reads a tuple as "invalid geometry type" (1.2.1) - real
    # findings that vanish the moment the month is written to a file, because
    # json.dump turns every tuple into an array. April reported twelve of
    # them against geometry nobody could find anything wrong with.
    coll = {"type": "FeatureCollection",
            "features": _as_json_types(list(features))}
    history, passes = [], 0

    for attempt in range(max_passes + 1):
        findings = validate_file(coll, country_iso2=country_iso2)
        req, rec, held = _split_findings(findings, suppress)
        log("  pass {}: {:,} required, {:,} recommended".format(
            attempt, len(req), len(rec)))
        if held:
            log("    {:,} required finding(s) held by configuration, not "
                "enforced:".format(len(held)))
            _summarise(held, log, indent="      ")
        if req:
            _summarise(req, log)
        history.append({"pass": attempt, "required": len(req),
                        "recommended": len(rec)})

        if not req and not (always_clean and passes == 0):
            return {"ok": True, "features": coll["features"], "passes": passes,
                    "required": 0, "recommended": len(rec),
                    "findings": rec, "history": history}
        if not req:
            log("  nothing required, cleaning once anyway")

        if attempt == max_passes:
            # Out of passes with Required findings still standing. Not a
            # failure of the run - a month that needs hands on it.
            return {"ok": False, "features": coll["features"],
                    "passes": passes, "required": len(req),
                    "recommended": len(rec), "findings": req,
                    "history": history}

        # Only what failed is cleaned. Cleaning the whole month because six
        # features failed reshaped every other one - split multipart
        # outlines, small polygons turned to points, vertices stripped - and
        # a harvest area whose outline changes is a new entity to TraceMark:
        # October's rerun (25 Nov) would have sent 1,600 duplicates. A
        # feature that passed is left exactly as it was. A finding that names
        # no feature cleans the whole month, as before, and says so; so does
        # `always_clean`, for a lot package going to a customer.
        feats = coll["features"]
        bad = _failing(req, len(feats))
        if always_clean or bad is None:
            if bad is None and req:
                log("  a required finding names no feature - cleaning the "
                    "whole month")
            todo, keep = list(range(len(feats))), []
        else:
            todo = sorted(bad)
            keep = [f for i, f in enumerate(feats) if i not in bad]
        log("  cleaning {:,} of {:,} feature(s)…".format(len(todo),
                                                         len(feats)))
        result = clean_file({"type": "FeatureCollection",
                             "features": [feats[i] for i in todo]},
                            **clean_opts)
        # And on the way back. The cleaner builds geometry through shapely
        # too - every polygon it converts to a point comes back with tuple
        # coordinates - so without this the next pass reports them all as
        # "invalid point shape" and cleans the whole month again to no
        # purpose. February took three passes instead of one that way, each
        # pass stripping vertices it did not need to.
        # Untouched features first, so a name the cleaner's output collides
        # with is the cleaned feature's to give up, not theirs.
        kept = _after_cleaning(
            keep + _as_json_types(result.get("valid_features") or []), log)
        failed = result.get("failed_features") or []
        if failed:
            log("  {:,} feature(s) the cleaner could not fix".format(
                len(failed)))
        if len(kept) == len(coll["features"]) and attempt and \
                history[-1]["required"] == history[-2]["required"]:
            # Same count twice running and nothing dropped: the cleaner has
            # nothing further to offer and more passes will not change that.
            log("  no change since the last pass - stopping early")
            return {"ok": False, "features": kept, "passes": passes,
                    "required": len(req), "recommended": len(rec),
                    "findings": req, "history": history,
                    "stalled": True}
        coll = {"type": "FeatureCollection", "features": kept}
        passes += 1

    return {"ok": False, "features": coll["features"], "passes": passes,
            "required": -1, "recommended": 0, "findings": [],
            "history": history}


# ──────────────────────────────── building ─────────────────────────────────

def build(root: str, month: str, features: list[dict], deliveries_path: str,
          opts: dict, source_files: list[str] | None = None,
          run_id: str = "", validate: bool = True, log=print) -> dict:
    """Take a raw month through the cycle and stage it.

    Lands in pending if it comes out clean, quarantine if it does not.

    `validate=False` shelves the month without checking it. The duplicate
    geometry check is quadratic and a month of several thousand features can
    take longer than everything else put together, which is a real cost when
    the point of a run is to see whether the resolution worked.

    A month staged this way is marked unvalidated in its manifest and its
    filename, because the whole reason for the pending state is that somebody
    checked. One that was not checked should not be mistaken for one that was.
    """
    if not MONTH.match(month):
        raise RuntimeError("month wants YYYY-MM, got '{}'".format(month))

    log("{:,} raw feature(s) for {}".format(len(features), month))
    if validate and len(features) > 3000:
        # The duplicate-geometry check is quadratic. On a month of several
        # thousand features it can take longer than everything before it put
        # together, and it produces no output while it runs - so say what is
        # about to happen rather than appearing to hang.
        log("  this is a large month and validation compares every geometry "
            "against every other, so the next step is slow and quiet. "
            "--no-validate skips it.")
    if not validate:
        log("")
        log("validation and cleaning skipped by request.")
        log("  This month has not been checked against the EUDR geometry "
            "rules. It is staged so the rest of the run can be looked at, "
            "and it is marked unvalidated - it should not be promoted or "
            "delivered from until it has been through the cycle.")
        out = {"ok": True, "features": list(features), "findings": [],
               "required": 0, "recommended": 0, "passes": 0,
               "history": [], "skipped": True}
    else:
        out = cycle(features, opts["max_passes"], opts["clean"],
                    opts["country_iso2"], log=log,
                    suppress=opts.get("suppress", ()))

    d = _dirs(root, opts.get("quarantine", ""))
    state = "pending" if out["ok"] else "quarantine"
    if state == "quarantine":
        # Keyed by run, because a month can fail more than once and each
        # attempt is worth keeping.
        dest = os.path.join(d["quarantine"],
                            "{}_run-{}".format(month, run_id or
                                               datetime.now().strftime("%Y%m%d-%H%M%S")))
    else:
        dest = os.path.join(d["pending"], month)
    os.makedirs(dest, exist_ok=True)

    # A month being staged again replaces the last attempt; it does not join
    # it. Left to accumulate, a folder ends up holding both an old
    # UNVALIDATED file and a new validated one - and promote then has to
    # guess which is meant.
    for name in os.listdir(dest):
        if name.startswith("harvest-") and name.endswith(".geojson"):
            try:
                os.remove(os.path.join(dest, name))
            except OSError:
                pass

    # Named for what it is and what state it is in. `harvest.geojson` in a
    # folder somebody has moved says nothing; this says both.
    fname = ("harvest-{}-QUARANTINED.geojson".format(month)
             if state == "quarantine"
             else "harvest-{}-pending{}.geojson".format(
                 month, "-UNVALIDATED" if out.get("skipped") else ""))
    with open(os.path.join(dest, fname), "w",
              encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "name": "harp_harvest",
                   "features": out["features"]}, fh)

    if deliveries_path and os.path.isfile(deliveries_path):
        # The loads live with the geometry. The walkback needs both, and a
        # month whose deliveries went missing is a month that cannot be used.
        shutil.copy2(deliveries_path,
                     os.path.join(dest, "deliveries" +
                                  os.path.splitext(deliveries_path)[1]))

    manifest = {
        "month": month,
        "state": state,
        "built": datetime.now().isoformat(timespec="seconds"),
        "features": len(out["features"]),
        "features_raw": len(features),
        "clean_passes": out["passes"],
        "findings_remaining": out["required"],
        "recommended_remaining": out["recommended"],
        "history": out["history"],
        "clean_options": opts["clean"],
        "source_files": source_files or [],
        "approved_by": None,
        "approved_at": None,
    }
    if out.get("stalled"):
        manifest["note"] = ("the cleaner stopped making progress before the "
                            "pass limit")
    with open(os.path.join(dest, "manifest.json"), "w",
              encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    if out["findings"]:
        # Named for what they are. On a month that passed these are
        # Recommended findings that were reported and carried through; on one
        # that did not they are what stopped it.
        fn = ("findings-blocking.json" if state == "quarantine"
              else "findings-advisory.json")
        with open(os.path.join(dest, fn), "w", encoding="utf-8") as fh:
            json.dump(out["findings"], fh, indent=2)
    if state == "quarantine" and out["findings"]:
        # Only where something actually went wrong. A month that passed still
        # records its Recommended findings in findings.json, but calling that
        # "what went wrong" would be untrue and would train people to ignore
        # the file.
        with open(os.path.join(dest, "what-went-wrong.txt"), "w",
                  encoding="utf-8") as fh:
            fh.write("{}  -  {} Required finding(s) still standing after {} "
                     "cleaning pass(es)\n\n".format(
                         month, out["required"], out["passes"]))
            by = Counter("{}  {}".format(f.get("error_code", "?"),
                                         str(f.get("label", ""))[:60])
                         for f in out["findings"])
            for label, n in by.most_common():
                fh.write("{:>7,}  {}\n".format(n, label))
            fh.write("\nThe geometry is in {}. It is not wrong so much as "
                     "unfinished - fix these and it can be promoted.\n"
                     .format(fname))

    log("")
    if out["ok"]:
        log("{} is in pending, {:,} feature(s) after {} cleaning pass(es)."
            .format(month, len(out["features"]), out["passes"]))
        log("Nothing is declared from pending. Approve it to shelve it:")
        log("  harp library promote --month {}".format(month))
    else:
        log("{} went to quarantine with {:,} Required finding(s) still "
            "standing.".format(month, out["required"]))
        log("The findings are beside it in findings.json. This needs hands on "
            "it, not another pass.")
    return {"state": state, "path": dest, "manifest": manifest}


def promote(root: str, month: str, who: str, force: bool = False,
            quarantine: str = "", log=print) -> str:
    """Move a month from pending onto the shelf.

    A month staged without validation is refused unless forced. It reached
    pending because somebody asked to skip the check, not because it passed
    one, and the shelf is where a month goes once it is finished.
    """
    d = _dirs(root, quarantine)
    src = os.path.join(d["pending"], month)
    if os.path.isdir(src) and not force:
        # Staged without being checked. Promoting it would put a month on the
        # shelf that nobody validated, and the shelf is what a lot resolves
        # against.
        #
        # Judged on the file that would actually be shelved, not on anything
        # sharing the folder with it. A stale UNVALIDATED file left by an
        # earlier run once blocked a month that had since been validated.
        if "UNVALIDATED" in os.path.basename(_month_file(src) or ""):
            raise RuntimeError(
                "{} was staged without validation and cannot be promoted.\n"
                "  Re-run the month with validation on, or use --force if "
                "you mean to shelve an unchecked month.".format(month))
    if not os.path.isdir(src):
        q = ""
        if os.path.isdir(d["quarantine"]):
            hits = sorted(n for n in os.listdir(d["quarantine"])
                          if n.startswith(month))
            q = os.path.join(d["quarantine"], hits[-1]) if hits else ""
        if q:
            if not force:
                raise RuntimeError(
                    "{} is in quarantine, not pending. It still has Required "
                    "findings.\n  Fix them, or promote with --force if you "
                    "have decided they are acceptable - which will be "
                    "recorded.".format(month))
            src = q
        else:
            raise RuntimeError("nothing pending for {}".format(month))

    dest = os.path.join(root, month)
    if os.path.isdir(dest):
        # Replacing a shelved month is a real thing to want - a rerun with
        # better data - but the old one goes somewhere recoverable first.
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.move(dest, os.path.join(root, "_replaced",
                                       "{}-{}".format(month, stamp)))
        log("the previous {} was moved to _replaced".format(month))

    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    shutil.move(src, dest)

    # On the shelf a month is finished, so the file says so rather than
    # carrying the state it was in on the way there.
    final = os.path.join(dest, "harvest-{}.geojson".format(month))
    chosen = _month_file(dest)
    if chosen and chosen != final:
        os.replace(chosen, final)
    # Anything else claiming to be the month goes: one file on the shelf, so
    # there is never a question about which one was declared from.
    for name in os.listdir(dest):
        path = os.path.join(dest, name)
        if name.startswith("harvest-") and name.endswith(".geojson") \
                and path != final:
            os.remove(path)

    mp = os.path.join(dest, "manifest.json")
    man = {}
    if os.path.isfile(mp):
        with open(mp, encoding="utf-8") as fh:
            man = json.load(fh)
    man["state"] = "library"
    man["approved_by"] = who
    man["approved_at"] = datetime.now().isoformat(timespec="seconds")
    if force:
        man["approved_over_findings"] = man.get("findings_remaining")
    with open(mp, "w", encoding="utf-8") as fh:
        json.dump(man, fh, indent=2)

    log("{} is on the shelf, approved by {}.".format(month, who))
    if force:
        log("Promoted over {} Required finding(s). That is recorded in the "
            "manifest.".format(man.get("findings_remaining")))
    return dest
