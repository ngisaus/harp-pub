"""What the console and portal show, and the few things they change.

Everything here reads and writes the bucket through a store (store.py) and
starts work through a jobs object (jobs.py). Nothing here runs HARP itself:
a page that ran the pipeline in a web request would be a second HARP with
its own idea of the state.

Bucket layout (see cloudrun.py for the job's side):

    state/...                      the job's state (data, library, quarantine)
    state.lock                     held while a job runs
    config/settings.json           auto_approve, auto_load, load_target, ...
    activity/<stamp>-<id>.json     one event each
    live/<execution>/              meta.json, log.txt, status.json
    portal/drafts/<month>/files/   files uploaded, not yet committed
    portal/drafts/<month>/check.json
    portal/drafts/<month>/meta.json      who added each draft file, and when
    portal/commits/<month>/<submission>.json
    portal/flags/<month>/<submission>.json   late files, held for an admin
    portal/requests/<id>/          request.json, result.json, lot-*.geojson
    portal/lots/<month>.json       the month's lot list, read once
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import uuid
from datetime import datetime, timezone

from harp.web.store import StoreError, safe_key

MONTH = re.compile(r"^\d{4}-\d{2}$")
SUBMISSION = re.compile(r"^(\d{4}-\d{2})-(\d{3})$")
RUN_FOLDER = re.compile(r"^(\d{4}-\d{2})_run-[\w-]+$")
# Harmac's lot ids can hold a space: "ALB-19 B", "COAST-398 A" (the portal's
# lot picker refused them as "not a lot id", 1 Dec). Single spaces between
# characters are allowed; nothing that could climb a path.
LOT_ID = re.compile(r"^(?=.{1,41}$)[A-Za-z0-9](?:[A-Za-z0-9_.-]| (?=[A-Za-z0-9]))*$")

SETTINGS_KEY = "config/settings.json"
ACTIVITY = "activity"
LIVE = "live"
DRAFTS = "portal/drafts"
COMMITS = "portal/commits"
FLAGS = "portal/flags"
REQUESTS = "portal/requests"
LOTS = "portal/lots"
TRACEMARK_MONTHS = "portal/tracemark_months.json"
JOURNEY_FORMAT = 1          # bump when portal/tracemark_months.json changes
BATCH_MONTH = re.compile(r":(\d{4}-\d{2})(?::|$)")    # MIDISL:2026-09, HAN-267:2026-09:P1
CHECKS = "portal/checks"          # checks of files already sent

CHECK_FORMAT = 2            # bump when check.json changes shape
LOTS_FORMAT = 2             # bump when portal/lots/<month>.json changes
SHIPMENTS_FORMAT = 1        # bump when portal/shipments.json changes
SHIPMENTS = "portal/shipments.json"
ADVICE_SIDECARS = (".ocr.txt", ".columns.json")   # HARP's own reading aids

DEFAULT_SETTINGS = {"auto_approve": False, "auto_load": False,
                    "load_target": "", "export_from": "2026-01"}

# Files a drop may hold. Anything else is refused at upload, so nothing
# executable or unexpected ever reaches the intake.
UPLOAD_TYPES = (".xlsx", ".xls", ".xlsm", ".csv", ".pdf", ".geojson", ".json",
                ".kml", ".kmz", ".zip", ".shp", ".shx", ".dbf", ".prj",
                ".cpg", ".gpkg", ".txt", ".docx", ".doc", ".png", ".jpg",
                ".jpeg", ".tif", ".tiff", ".msg", ".eml")


def _journey_status(steps: list, reached: int) -> tuple:
    """(words, colour) for where a month stands, as one short phrase."""
    s = steps[reached]
    words = {
        ("Sent", "done"): "Sent",
        ("Processed", "now"): "Processing",
        ("Processed", "problem"): "Processing stopped - NGIS is on it",
        ("Processed", "done"): "Processed",
        ("Approved", "now"): "Waiting for approval",
        ("Approved", "problem"): "Held for review",
        ("Approved", "done"): "Approved",
        ("In TraceMark", "now"): "Approved, waiting to load",
        ("In TraceMark", "done"): "In TraceMark ({})".format(s["note"]),
    }.get((s["label"], s["state"]), s["label"])
    colour = {"done": "green", "now": "amber", "problem": "red"}.get(
        s["state"], "grey")
    if s["label"] != "In TraceMark" and s["state"] == "done":
        colour = "amber"          # done so far, still on its way
    return words, colour


class Refusal(ValueError):
    """Something a person asked for that cannot be done, with the reason in
    words they can act on."""


# What an admin does about each kind of file sent late, by the draft check's
# category (tools/drop_check.py). Advice on the flag; nothing here runs.
LATE_ACTIONS = {
    "package": ("Rebuild that lot's package; export and load its shipment. "
                "No rerun."),
    "lots": "Re-export the lots; plan and load. No rerun.",
    "rerun": ("Changes the month's harvest areas: decide on a rerun of the "
              "month (Run the month on every file sent). Not for January to "
              "October 2026 unless it clearly helps."),
    "look": "Not a file HARP recognised: look at it.",
}
LATE_KIND = {
    "advices": "package", "lot_details": "package",
    "lot_list": "lots",
    "supply_list": "rerun", "deliveries": "rerun", "log_deliveries": "rerun",
    "declarations": "rerun", "private_marks": "rerun",
}
LATE_ORDER = ["rerun", "lots", "package", "look"]


def late_advice(files: list) -> dict:
    """The late files sorted by what they need, worst first."""
    out = {}
    for f in files or []:
        what = LATE_KIND.get(f.get("category") or "", "look")
        out.setdefault(what, []).append(f.get("file") or "")
    return {k: {"files": out[k], "action": LATE_ACTIONS[k]}
            for k in LATE_ORDER if k in out}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json(store, key, default=None):
    try:
        return json.loads(store.read_text(key))
    except (StoreError, ValueError):
        return default


def _put_json(store, key, doc) -> None:
    store.write(key, json.dumps(doc, indent=1), "application/json")


def month_add(month: str, n: int) -> str:
    y, m = int(month[:4]), int(month[5:7])
    m += n
    while m > 12:
        y, m = y + 1, m - 12
    while m < 1:
        y, m = y - 1, m + 12
    return "{:04d}-{:02d}".format(y, m)


def check_month(month: str) -> str:
    if not MONTH.match(month or ""):
        raise Refusal("not a month: {!r}".format(month))
    return month


def safe_name(name: str) -> str:
    """An uploaded file's name, kept as the client named it where possible:
    the name is evidence of what they sent."""
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = re.sub(r"[\x00-\x1f/]", "", name)
    if not name or name in (".", "..") or name.startswith("."):
        raise Refusal("not a usable file name: {!r}".format(name))
    if not name.lower().endswith(UPLOAD_TYPES):
        raise Refusal("{} is not a kind of file a drop holds".format(name))
    return name[:180]


class Data:
    """The bucket, as both pages see it."""

    def __init__(self, store, cfg, jobs=None, checker=None, lot_reader=None,
                 advice_reader=None):
        self.store, self.cfg, self.jobs = store, cfg, jobs
        self._advice_reader = advice_reader  # for the tests
        self.state = cfg.state_prefix
        self._checker = checker            # for the tests: replaces drop_check
        self._lot_reader = lot_reader      # for the tests: replaces read_lots

    # ───────────────────────── state, lock, settings ───────────────────────

    def skey(self, rel: str) -> str:
        return "{}/{}".format(self.state, rel.strip("/"))

    @property
    def lock_key(self) -> str:
        return self.state + ".lock"

    def lock_holder(self) -> dict:
        if not self.store.exists(self.lock_key):
            return {}
        try:
            return json.loads(self.store.read_text(self.lock_key)) or {
                "held": True}
        except (StoreError, ValueError):
            return {"held": True}

    def clear_lock(self, who: str) -> dict:
        held = self.lock_holder()
        self.store.delete(self.lock_key)
        self.record(who, "lock cleared", "state", json.dumps(held))
        return held

    def settings(self) -> dict:
        doc = dict(DEFAULT_SETTINGS)
        doc["export_from"] = self.cfg.export_from or doc["export_from"]
        doc.update(_json(self.store, SETTINGS_KEY, {}) or {})
        return doc

    def save_settings(self, who: str, changes: dict) -> dict:
        doc = self.settings()
        for k in ("auto_approve", "auto_load"):
            if k in changes:
                doc[k] = bool(changes[k])
        if "load_target" in changes:
            t = str(changes["load_target"] or "")
            if t and not self.cfg.target(t):
                raise Refusal("not a target in config: " + t)
            if t and not self.cfg.target(t).access:
                raise Refusal("HARP has no access to {} yet".format(t))
            doc["load_target"] = t
        if "export_from" in changes:
            doc["export_from"] = check_month(str(changes["export_from"]))
        if doc["auto_load"] and not doc["load_target"]:
            raise Refusal("choose a target before turning auto-load on")
        doc["updated"], doc["updated_by"] = now_iso(), who
        _put_json(self.store, SETTINGS_KEY, doc)
        self.record(who, "settings changed", "settings", ", ".join(
            "{}={}".format(k, doc[k]) for k in DEFAULT_SETTINGS))
        return doc

    # ───────────────────────────── activity ────────────────────────────────

    def record(self, who, action, subject, detail="") -> None:
        at = now_iso()
        key = "{}/{}-{}.json".format(ACTIVITY, at.replace(":", ""),
                                     uuid.uuid4().hex[:8])
        _put_json(self.store, key, {"at": at, "who": who, "action": action,
                                    "subject": subject, "detail": detail})

    def activity(self, limit: int = 100, who: str = "") -> list:
        items = sorted(self.store.list(ACTIVITY + "/"), key=lambda i: i.key,
                       reverse=True)
        out = []
        for it in items:
            doc = _json(self.store, it.key)
            if not doc or (who and doc.get("who") != who):
                continue
            doc["key"] = it.key
            out.append(doc)
            if len(out) >= limit:
                break
        return out

    # ───────────────────────────── jobs ────────────────────────────────────

    def start(self, who: str, args: list, what: str, subject: str) -> str:
        if not self.jobs:
            raise Refusal("this page cannot start runs (HARP_JOB is not set)")
        execution = self.jobs.start(list(args), who)
        self.record(who, what, subject, "execution {}: {}".format(
            execution or "?", " ".join(args)))
        return execution

    def start_command(self, who: str, line: str) -> str:
        """Anything the job can do, typed as the job's own arguments."""
        args = line.split()
        if not args or args[0] not in ("harp", "export", "tracemark", "check",
                                       "pipeline", "package", "load",
                                       "status"):
            raise Refusal("start with harp, export, tracemark, check, "
                          "pipeline, package, load or status")
        return self.start(who, args, "command started", args[0])

    def approve(self, who: str, month: str) -> str:
        check_month(month)
        # --config before the subcommand: it is harp's own switch.
        return self.start(who, ["harp", "--config", self.cfg.config_name,
                                "library", "promote", "--month", month,
                                "--who", who], "approve started", month)

    def rerun(self, who: str, month: str, submission: str = "") -> str:
        check_month(month)
        subs = self.submissions(month)
        submission = submission or (subs[-1] if subs else "")
        if submission == "all":
            if not any(items for _s, items in self.intake(month)):
                raise Refusal("nothing has been sent for {}".format(month))
        elif not submission or submission not in subs:
            raise Refusal("{} has no submission folder to run".format(month))
        eid = self.start(who, ["pipeline", month, submission, "--by", who,
                               "--config", self.cfg.config_name],
                         "run started", month)
        # The drop's own record follows the run, so the portal shows this
        # run and not the one that failed before it (30 Nov: a rerun from
        # the console left Harmac's page saying "failed").
        # A run on every file sent follows the newest send.
        follows = (subs[-1] if subs else "") if submission == "all" \
            else submission
        key = "{}/{}/{}.json".format(COMMITS, month, follows)
        rec = _json(self.store, key) if follows else None
        if rec is not None:
            runs = rec.setdefault("executions", [rec.get("execution")]
                                  if rec.get("execution") else [])
            runs.append(eid)
            rec.pop("start_error", None)
            rec["execution"] = eid
            rec["rerun_by"], rec["rerun_at"] = who, now_iso()
            _put_json(self.store, key, rec)
        return eid

    def load(self, who: str, target: str, plan: bool, first: str = "",
             last: str = "") -> str:
        t = self.cfg.target(target)
        if not t:
            raise Refusal("not a target in config: " + target)
        if not t.access:
            raise Refusal("HARP has no access to {} yet".format(t.label))
        args = ["load", target, "--by", who]
        if first:
            args += ["--from", check_month(first)]
        if last:
            args += ["--to", check_month(last)]
        if plan:
            args.append("--plan")
        return self.start(who, args, ("plan" if plan else "load") +
                          " started", target)

    # ───────────────────────────── live ────────────────────────────────────

    def executions(self, limit: int = 30) -> list:
        out = []
        for it in self.store.list(LIVE + "/"):
            parts = it.key.split("/")
            if len(parts) == 3 and parts[2] == "meta.json":
                doc = _json(self.store, it.key, {}) or {}
                doc["id"] = parts[1]
                doc.setdefault("started", it.updated.strftime(
                    "%Y-%m-%dT%H:%M:%SZ"))
                out.append(doc)
        out.sort(key=lambda d: d.get("started", ""), reverse=True)
        return out[:limit]

    def execution(self, eid: str, tail: int = 400) -> dict:
        safe_key(eid)
        base = "{}/{}".format(LIVE, eid)
        meta = _json(self.store, base + "/meta.json")
        status = _json(self.store, base + "/status.json", {})
        try:
            log = self.store.read_text(base + "/log.txt")
        except StoreError:
            log = ""
        lines = log.splitlines()
        return {"id": eid, "meta": meta, "status": status or {},
                "log": "\n".join(lines[-tail:]), "lines": len(lines),
                "found": meta is not None}

    # ───────────────────────────── runs ────────────────────────────────────

    def runs(self, month: str = "") -> list:
        base = self.skey("data/outbox") + "/"
        out = []
        for it in self.store.list(base):
            rel = it.key[len(base):].split("/")
            if len(rel) != 2 or rel[1] != "status.json":
                continue
            m = RUN_FOLDER.match(rel[0])
            if not m or (month and m.group(1) != month):
                continue
            doc = _json(self.store, it.key, {}) or {}
            doc.setdefault("month", m.group(1))
            doc["run"] = rel[0]
            doc["updated_at"] = it.updated.strftime("%Y-%m-%dT%H:%M:%SZ")
            out.append(doc)
        out.sort(key=lambda d: d["run"].split("_run-", 1)[-1], reverse=True)
        return out

    def run(self, name: str) -> dict:
        if not RUN_FOLDER.match(name or ""):
            raise Refusal("not a run folder: {!r}".format(name))
        base = self.skey("data/outbox/" + name) + "/"
        files = self.store.list(base)
        if not files:
            raise Refusal("no such run: " + name)
        try:
            log = self.store.read_text(base + "run.log")
        except StoreError:
            log = ""
        maps = [f.key for f in files if f.key.endswith(".geojson")]
        return {"name": name, "month": name[:7],
                "status": _json(self.store, base + "status.json", {}) or {},
                "files": files, "log": log, "maps": maps,
                "default_map": next((k for k in maps if os.path.basename(
                    k).startswith("harvest-")), maps[0] if maps else "")}

    # ───────────────────────────── library ─────────────────────────────────

    def library(self) -> list:
        """Every month on the shelf, waiting, or in quarantine."""
        out = []
        lib = self.skey("harp-library") + "/"
        qua = self.skey("harp-quarantine") + "/"
        seen = {}
        for it in self.store.list(lib):
            parts = it.key[len(lib):].split("/")
            if len(parts) == 2 and MONTH.match(parts[0]):
                state, folder = "library", parts[0]
            elif len(parts) == 3 and parts[0] == "pending" and \
                    MONTH.match(parts[1]):
                state, folder = "pending", parts[1]
            else:
                continue
            seen.setdefault((state, folder), []).append(it)
        for it in self.store.list(qua):
            parts = it.key[len(qua):].split("/")
            if len(parts) == 2 and MONTH.match(parts[0][:7]):
                seen.setdefault(("quarantine", parts[0]), []).append(it)
        for (state, folder), items in seen.items():
            prefix = {"library": lib + folder, "pending": lib + "pending/" +
                      folder, "quarantine": qua + folder}[state]
            man = _json(self.store, prefix + "/manifest.json", {}) or {}
            out.append({"month": folder[:7], "folder": folder, "state": state,
                        "prefix": prefix, "files": items,
                        "features": man.get("features"),
                        "approved_by": man.get("approved_by"),
                        "approved_at": man.get("approved_at"),
                        "findings": man.get("findings_remaining"),
                        "map": next((i.key for i in items
                                     if i.key.endswith(".geojson") and
                                     "harvest-" in i.key), "")})
        order = {"pending": 0, "quarantine": 1, "library": 2}
        out.sort(key=lambda d: (d["month"], -order[d["state"]]), reverse=True)
        return out

    def discard(self, who: str, folder: str, state: str) -> int:
        """Throw away a month waiting for approval, or one in quarantine.
        Never a month on the shelf: that is what TraceMark was loaded from.
        The bucket keeps old versions, so a discard can be undone by NGIS."""
        if state not in ("pending", "quarantine"):
            raise Refusal("only a pending or quarantined month can be "
                          "discarded")
        if self.lock_holder():
            raise Refusal("a run holds the state - wait for it to finish")
        match = [d for d in self.library()
                 if d["state"] == state and d["folder"] == folder]
        if not match:
            raise Refusal("no {} month {}".format(state, folder))
        n = 0
        for it in match[0]["files"]:
            self.store.delete(it.key)
            n += 1
        self.record(who, "discarded", folder, "{} month, {} file(s)".format(
            state, n))
        return n

    # ───────────────────────────── journey ─────────────────────────────────

    def tracemark_months(self) -> dict:
        """target label -> {month: last sent}: which months each TraceMark
        target holds, read from the load ledgers (the record of every row
        sent). A month is in when its batches are. Kept beside the portal's
        other records and redone only when a ledger changes."""
        found = []
        for t in self.cfg.targets:
            try:
                from harp import config as harp_config
                tm = (harp_config.load(t.config).raw or {}).get("tracemark") \
                    or {}
            except Exception:
                continue
            if not tm.get("project"):
                continue
            rel = tm.get("ledger") or "data/tracemark/ledger-{}-{}.json".format(
                tm["project"], tm.get("dataset", "tracemark_integration"))
            found.append((t.label, self.skey(rel.replace("\\", "/"))))
        listing = {}
        for _label, key in found:
            folder = key.rsplit("/", 1)[0] + "/"
            for it in self.store.list(folder):
                listing[it.key] = it.md5 or str(it.size)
        sig = [JOURNEY_FORMAT] + [[k, listing.get(k, "")] for _l, k in found]
        cached = _json(self.store, TRACEMARK_MONTHS)
        if cached and cached.get("signature") == sig:
            return cached["months"]
        out = {}
        for label, key in found:
            months = {}
            if key in listing:
                doc = _json(self.store, key, {}) or {}
                rows = (doc.get("tables") or {}).get("production_batch") or {}
                for k, v in rows.items():
                    m = BATCH_MONTH.search(k)
                    if m:
                        at = (v or {}).get("sent_at", "")
                        months[m.group(1)] = max(months.get(m.group(1), ""), at)
            out[label] = months
        _put_json(self.store, TRACEMARK_MONTHS, {"signature": sig,
                                                 "months": out})
        return out

    def journeys(self, months=None) -> dict:
        """month -> the four steps a drop goes through, as far as it has
        got: sent, processed, approved, in TraceMark. Each step is
        {label, state, when, note}; state is done, now (under way or
        waiting), problem, or todo. Read from records the console already
        keeps: the commit, the run, the library and the load ledgers."""
        months = list(months) if months is not None else self.intake_months()
        runs = {}
        for r in self.runs():
            runs.setdefault(r["month"], r)          # newest first
        lib = {}
        for d in self.library():
            lib.setdefault(d["month"], []).append(d)
        try:
            loaded = self.tracemark_months()
        except Exception:
            loaded = {}
        out = {}
        for m in months:
            commits = self.commits(m)
            c = commits[-1] if commits else None
            steps = []
            steps.append({"label": "Sent", "state": "done",
                          "when": c["at"] if c else "",
                          "note": ("by " + c["by"]) if c else
                          "before the portal"})
            # Processed: the drop's own run first, then the month's newest.
            r, state, note = runs.get(m), "todo", "not started"
            ex = {}
            if c and c.get("execution"):
                ex = self.execution(c["execution"], tail=0)
            meta = (ex.get("meta") or {}) if ex else {}
            if meta.get("state") == "finished":
                state = "done" if meta.get("exit") == 0 else "problem"
                note = "finished" if state == "done" else \
                    "did not finish - NGIS has been shown why"
            elif meta:
                state, note = "now", "running"
            elif r:
                rs = r.get("state", "")
                state = {"done": "done", "failed": "problem"}.get(rs, "now")
                note = {"done": "finished", "failed": "did not finish"}.get(
                    rs, "running")
            elif c and c.get("start_error"):
                state, note = "now", "waiting for NGIS to start it"
            when = (meta.get("finished") or meta.get("started") or
                    (r or {}).get("updated_at", "")) if state != "todo" else ""
            steps.append({"label": "Processed", "state": state, "when": when,
                          "note": note})
            # Approved
            entries = {d["state"]: d for d in lib.get(m, [])}
            if "library" in entries and "pending" not in entries:
                e = entries["library"]
                a = {"state": "done", "when": e.get("approved_at") or "",
                     "note": ("by " + e["approved_by"]) if e.get(
                         "approved_by") else "approved"}
            elif "pending" in entries:
                a = {"state": "now", "when": "", "note": "waiting for NGIS "
                     "to review"}
            elif "quarantine" in entries:
                a = {"state": "problem", "when": "", "note": "held for review "
                     "by NGIS"}
            else:
                a = {"state": "todo", "when": "", "note": "after processing"}
            a["label"] = "Approved"
            steps.append(a)
            # In TraceMark: every target that holds the month.
            where = [(label, ms[m]) for label, ms in loaded.items() if m in ms]
            if where:
                steps.append({"label": "In TraceMark", "state": "done",
                              "when": max(w for _l, w in where),
                              "note": ", ".join(label for label, _w in where)})
            else:
                steps.append({"label": "In TraceMark",
                              "state": "now" if a["state"] == "done" else
                              "todo", "when": "",
                              "note": "waiting to be loaded" if
                              a["state"] == "done" else "after approval"})
            reached = max([i for i, s in enumerate(steps)
                           if s["state"] != "todo"] or [0])
            out[m] = {"month": m, "steps": steps, "at": steps[reached],
                      "status": _journey_status(steps, reached)}
        return out

    # ───────────────────────────── intake ──────────────────────────────────

    def intake_base(self, month: str = "") -> str:
        base = self.skey("data/intake/monthly")
        return base + ("/" + month if month else "")

    def intake_months(self) -> list:
        return [m for m in self.store.folders(self.intake_base())
                if MONTH.match(m)]

    def submissions(self, month: str) -> list:
        return [s for s in self.store.folders(self.intake_base(month))
                if SUBMISSION.match(s) and s.startswith(month)]

    def intake(self, month: str) -> list:
        """A month's files as committed: [(submission or "", [Item])]."""
        base = self.intake_base(check_month(month)) + "/"
        groups = {}
        for it in self.store.list(base):
            parts = it.key[len(base):].split("/")
            sub = parts[0] if len(parts) > 1 else ""
            groups.setdefault(sub, []).append(it)
        return sorted(groups.items())

    def next_month(self) -> str:
        """The month the next drop is for: the one after the newest month
        in the intake, or last calendar month if there is none."""
        months = self.intake_months()
        if months:
            return month_add(months[-1], 1)
        return month_add(datetime.now(timezone.utc).strftime("%Y-%m"), -1)

    def months_board(self) -> list:
        """One line per month: what came in, what ran, where it sits."""
        months = set(self.intake_months())
        lib = {}
        for d in self.library():
            months.add(d["month"])
            if d["month"] not in lib or d["state"] == "library":
                lib[d["month"]] = d
        latest = {}
        for r in self.runs():
            months.add(r["month"])
            latest.setdefault(r["month"], r)
        out = []
        for m in sorted(months, reverse=True):
            commits = self.commits(m)
            out.append({"month": m, "submissions": self.submissions(m)
                        if m in months else [],
                        "run": latest.get(m), "library": lib.get(m),
                        "commits": commits})
        return out

    # ───────────────────────────── drafts ──────────────────────────────────

    def draft_prefix(self, month: str) -> str:
        return "{}/{}/files/".format(DRAFTS, check_month(month))

    def draft_files(self, month: str) -> list:
        return self.store.list(self.draft_prefix(month))

    def drafts(self) -> list:
        return [m for m in self.store.folders(DRAFTS) if MONTH.match(m)]

    def _draft_meta_key(self, month: str) -> str:
        return "{}/{}/meta.json".format(DRAFTS, check_month(month))

    def draft_meta(self, month: str) -> dict:
        """file name -> {by, at}: who added each file of a draft, and when."""
        return _json(self.store, self._draft_meta_key(month), {}) or {}

    def _set_draft_meta(self, month: str, meta: dict) -> None:
        if meta:
            _put_json(self.store, self._draft_meta_key(month), meta)
        elif self.store.exists(self._draft_meta_key(month)):
            self.store.delete(self._draft_meta_key(month))

    def drafts_open(self) -> list:
        """Drafts with files in them, newest activity first: what someone
        started and has not committed. [{month, files, by, at}]"""
        out = []
        for m in self.drafts():
            files = self.draft_files(m)
            if not files:
                continue
            meta = self.draft_meta(m)
            last = max(meta.values(), key=lambda v: v.get("at", ""),
                       default={})
            out.append({"month": m, "files": len(files),
                        "by": last.get("by", ""), "at": last.get("at", "")})
        return sorted(out, key=lambda d: d["at"], reverse=True)

    def clear_draft(self, who: str, month: str) -> int:
        """Every file of a draft removed, so the month starts again. Only the
        draft: nothing already committed is touched."""
        files = self.draft_files(month)
        if not files:
            raise Refusal("the draft for {} is already empty".format(month))
        for f in files:
            self.store.delete(f.key)
        ck = "{}/{}/check.json".format(DRAFTS, month)
        if self.store.exists(ck):
            self.store.delete(ck)
        self._set_draft_meta(month, {})
        self.record(who, "draft cleared", month,
                    "{} file(s) removed".format(len(files)))
        return len(files)

    def add_draft_file(self, who: str, month: str, name: str, data: bytes):
        name = safe_name(name)
        limit = self.cfg.max_upload_mb * 1024 * 1024
        if len(data) > limit:
            raise Refusal("{} is larger than {} MB".format(
                name, self.cfg.max_upload_mb))
        if not data:
            raise Refusal("{} is empty".format(name))
        self.store.write(self.draft_prefix(month) + name, data)
        meta = self.draft_meta(month)
        meta[name] = {"by": who, "at": now_iso()}
        self._set_draft_meta(month, meta)
        self.record(who, "file added to draft", month, name)
        return name

    def remove_draft_file(self, who: str, month: str, name: str) -> None:
        key = self.draft_prefix(month) + safe_name(name)
        if not self.store.exists(key):
            raise Refusal("{} is not in the draft".format(name))
        self.store.delete(key)
        meta = self.draft_meta(month)
        if meta.pop(safe_name(name), None) is not None:
            self._set_draft_meta(month, meta)
        self.record(who, "file removed from draft", month, name)

    def _committed_hashes(self) -> dict:
        """md5 -> (month, submission/file) for every committed intake file."""
        base = self.intake_base() + "/"
        out = {}
        for it in self.store.list(base):
            if it.md5:
                out.setdefault(it.md5, it.key[len(base):])
        return out

    def check_draft(self, month: str, force: bool = False) -> dict:
        """The Christmas tree for a draft: the drop check, plus the portal's
        own tests. Kept beside the draft until the files change."""
        return self._check(month, self.draft_files(month),
                           "{}/{}/check.json".format(DRAFTS, month), force,
                           sent=False)

    def check_sent(self, month: str, submission: str = "",
                   force: bool = False) -> dict:
        """The same check on files already sent: one submission, or the
        files of a month sent before the portal (submission ""). Shown on a
        month's page so the check is there to look back at."""
        groups = dict(self.intake(month))
        if submission not in groups:
            raise Refusal("{} has no {}".format(
                month, "submission " + submission if submission
                else "files sent before the portal"))
        return self._check(month, groups[submission], "{}/{}/{}.json".format(
            CHECKS, month, submission or "before-portal"), force, sent=True)

    def _check(self, month: str, files: list, ck: str, force: bool,
               sent: bool) -> dict:
        if not files:
            return {"month": month, "light": "empty", "files": [],
                    "categories": [], "blockers": [], "flags": [],
                    "sections": [], "marks": {},
                    "verdict": "no files yet", "can_commit": False}
        # The format number makes a check saved by an older version count
        # as stale, so a page never shows a check it cannot read.
        signature = [CHECK_FORMAT] + [[f.key.rsplit("/", 1)[-1], f.size, f.md5]
                                      for f in files]
        cached = _json(self.store, ck)
        if cached and not force and cached.get("signature") == signature:
            return cached

        with tempfile.TemporaryDirectory(prefix="harp-draft-") as tmp:
            folder = os.path.join(tmp, "monthly", month)
            os.makedirs(folder)
            for f in files:
                with open(os.path.join(folder, f.key.rsplit("/", 1)[-1]),
                          "wb") as fh:
                    fh.write(self.store.read_bytes(f.key))
            try:
                result = (self._checker or _drop_check)(folder)
            except Exception as exc:
                result = {"readiness": "not ready", "verdict":
                          "the files could not be checked: {}".format(exc),
                          "blockers": [{"label": "Check", "state": "red",
                                        "why": str(exc)[:200]}],
                          "categories": [], "files": [], "findings": [],
                          "month_check": {}}

        name = lambda f: f.key.rsplit("/", 1)[-1]          # noqa: E731
        marks = {}          # file -> {state, why}: shown on the file's own row
        sections = []       # [{heading, state, items}]: under the big light

        def mark(file, state, why):
            old = marks.get(file)
            if not old or (state == "red" and old["state"] != "red"):
                marks[file] = {"state": state, "why": why}

        # The month: red, and on the very files that carry the dates.
        mc = result.get("month_check") or {}
        if mc.get("state") == "red":
            why = mc.get("note") or "these files are for another month"
            sections.append({"heading": "Wrong month:", "state": "red",
                             "items": [why]})
            for row in result.get("files") or []:
                if row.get("category") == "delivery_record":
                    mark(row["file"], "red", why)

        # What the month needs and does not have (or has too little of).
        missing, short = [], []
        for c in result.get("categories") or []:
            if c.get("state") not in ("red", "amber"):
                continue
            if c.get("count"):
                short.append("{} - {}".format(c["label"], c.get("note") or
                                               c.get("why") or "short"))
            else:
                missing.append(c["label"])
        if missing:
            sections.append({"heading": "Missing:", "state": light_of(
                result, missing), "items": missing})
        if short:
            sections.append({"heading": "Short:", "state": "amber",
                             "items": short})

        # Files the check does not use: kept with the drop, read by nobody.
        unused = []
        for x in result.get("findings") or []:
            f = x.get("file", "")
            unused.append(f)
            mark(f, "amber", "not used - HARP does not read this kind of "
                 "file; it is kept with the drop")
        if unused:
            sections.append({"heading": "Not used:", "state": "amber",
                             "items": unused})

        # Files sent before: one line, however many. Not asked of files
        # already sent, which would only find themselves.
        committed = {} if sent else self._committed_hashes()
        dupes = {}
        for f in files:
            if f.md5 and f.md5 in committed:
                where = committed[f.md5].rsplit("/", 1)[0]
                dupes.setdefault(where, []).append(name(f))
                mark(name(f), "amber", "already sent in " + where)
        if dupes:
            sections.append({"heading": "Already sent:", "state": "amber",
                             "items": ["{} file{} already sent in {}".format(
                                 len(v), "" if len(v) == 1 else "s", where)
                                 for where, v in sorted(dupes.items())]})

        readiness = result.get("readiness", "not ready")
        if readiness == "not ready" or mc.get("state") == "red":
            light = "red"
        elif readiness == "usable" or sections:
            light = "amber"
        else:
            light = "green"
        # Kept for the console and older pages: one line per problem.
        flags = [{"file": f, "state": m["state"], "why": m["why"]}
                 for f, m in sorted(marks.items())]
        if mc.get("state") == "red":
            flags.insert(0, {"file": "", "state": "red",
                             "why": sections[0]["items"][0]})
        doc = {"month": month, "light": light, "readiness": readiness,
               "verdict": result.get("verdict", ""),
               "sections": sections, "marks": marks,
               "categories": result.get("categories") or [],
               "blockers": result.get("blockers") or [],
               "files": result.get("files") or [],
               "flags": flags, "month_check": mc,
               "can_commit": light in ("green", "amber") and not sent,
               "sent": sent,
               "checked": now_iso(), "signature": signature}
        _put_json(self.store, ck, doc)
        return doc

    def commit(self, who: str, month: str, typed: str) -> dict:
        """No takesy backsies: the draft becomes the month's next submission
        and the pipeline starts on it."""
        check_month(month)
        if (typed or "").strip() != month:
            raise Refusal("type {} to confirm".format(month))
        files = self.draft_files(month)
        if not files:
            raise Refusal("the draft for {} is empty".format(month))
        check = self.check_draft(month)
        if not check["can_commit"]:
            raise Refusal("this draft cannot be committed: " +
                          (check.get("verdict") or "it is not ready"))
        subs = self.submissions(month)
        # Files for a month that already has some are late. They go in as
        # the next submission like any other, but nothing runs: an admin
        # reviews them and decides (Michael, 2 Dec).
        late = any(items for _s, items in self.intake(month))
        n = max([int(SUBMISSION.match(s).group(2)) for s in subs] or [0]) + 1
        sub = "{}-{:03d}".format(month, n)
        dest = "{}/{}/".format(self.intake_base(month), sub)
        names = []
        for f in files:
            name = f.key.rsplit("/", 1)[-1]
            self.store.copy(f.key, dest + name)
            names.append(name)
        rec = {"month": month, "submission": sub, "by": who, "at": now_iso(),
               "files": names, "light": check["light"],
               "verdict": check.get("verdict", ""), "flags": check["flags"]}
        self.record(who, "committed", month, "{}: {} file(s), {}".format(
            sub, len(names), check["light"]))
        if late:
            advice = late_advice(check.get("files") or [])
            rec["execution"], rec["late"] = "", True
            _put_json(self.store, "{}/{}/{}.json".format(FLAGS, month, sub),
                      {"month": month, "submission": sub, "by": who,
                       "at": rec["at"], "state": "open", "files": names,
                       "advice": advice})
            self.record(who, "late files - held for NGIS", month,
                        "{}: {}".format(sub, ", ".join(
                            "{} {}".format(len(v["files"]), k)
                            for k, v in advice.items())))
        else:
            try:
                rec["execution"] = self.start(
                    who, ["pipeline", month, sub, "--by", who, "--config",
                          self.cfg.config_name], "run started", month)
            except Exception as exc:
                # The files are in; NGIS starts the run from the console.
                rec["execution"], rec["start_error"] = "", str(exc)[:300]
        _put_json(self.store, "{}/{}/{}.json".format(COMMITS, month, sub),
                  rec)
        for f in files:
            self.store.delete(f.key)
        self.store.delete("{}/{}/check.json".format(DRAFTS, month))
        self._set_draft_meta(month, {})
        return rec

    # ───────────────────────────── late files ──────────────────────────────

    def flags(self, state: str = "open") -> list:
        """Late sends waiting for an admin, newest first."""
        out = []
        for it in self.store.list(FLAGS + "/"):
            doc = _json(self.store, it.key)
            if doc and (not state or doc.get("state") == state):
                out.append(doc)
        return sorted(out, key=lambda d: d.get("at", ""), reverse=True)

    def flag(self, month: str, submission: str) -> dict:
        check_month(month)
        if not SUBMISSION.match(submission or ""):
            raise Refusal("not a submission: " + str(submission))
        doc = _json(self.store, "{}/{}/{}.json".format(FLAGS, month,
                                                        submission))
        if not doc:
            raise Refusal("no late files recorded for " + submission)
        return doc

    def close_flag(self, who: str, month: str, submission: str,
                   note: str = "") -> dict:
        """An admin has dealt with a late send."""
        doc = self.flag(month, submission)
        doc.update({"state": "dealt with", "closed_by": who,
                    "closed_at": now_iso(), "note": (note or "")[:300]})
        _put_json(self.store, "{}/{}/{}.json".format(FLAGS, month,
                                                      submission), doc)
        self.record(who, "late files dealt with", month,
                    submission + (": " + note if note else ""))
        return doc

    def commits(self, month: str) -> list:
        out = []
        for it in self.store.list("{}/{}/".format(COMMITS, month)):
            doc = _json(self.store, it.key)
            if doc:
                out.append(doc)
        return sorted(out, key=lambda d: d.get("submission", ""))

    # ───────────────────────────── packages ────────────────────────────────

    def lots(self, month: str) -> list:
        """The month's production lots, from its lot list, read once."""
        check_month(month)
        key = "{}/{}.json".format(LOTS, month)
        groups = self.intake(month)
        sig = [LOTS_FORMAT] + [i.md5 for _s, items in groups for i in items]
        cached = _json(self.store, key)
        if cached and cached.get("signature") == sig:
            return cached["lots"]
        found = []
        reader = self._lot_reader or _read_lots
        candidates = [i for _s, items in reversed(groups) for i in items
                      if i.key.lower().endswith((".xlsx", ".xls", ".xlsm"))]
        with tempfile.TemporaryDirectory(prefix="harp-lots-") as tmp:
            for it in candidates:
                p = os.path.join(tmp, os.path.basename(it.key))
                with open(p, "wb") as fh:
                    fh.write(self.store.read_bytes(it.key))
                try:
                    found = reader(p, month)
                except Exception:
                    continue
                if found:
                    break
        _put_json(self.store, key, {"signature": sig, "lots": found,
                                    "read": now_iso()})
        return found

    # ───────────────────────────── shipments ───────────────────────────────

    def shipments(self) -> list:
        """Every shipment advice in the intake, newest first, each with its
        lot, the month the lot was made, and any package already made.

        A package is per shipment - the advice is the only document that
        says a lot left the mill - so the packages page leads with these
        (Michael, 30 Nov). Read across every month: a lot made in July can
        ship in August with its advice filed in September. Read once and
        kept until an advice changes; scanned advices are read by OCR, and
        HARP's own .ocr.txt beside a file is used where the laptop left one.
        """
        base = self.intake_base() + "/"
        pdfs, side = [], {}
        for it in self.store.list(base):
            low = it.key.lower()
            if low.endswith(".pdf"):
                pdfs.append(it)
            elif low.endswith(ADVICE_SIDECARS):
                side[it.key] = it
        sig = [SHIPMENTS_FORMAT] + sorted(i.md5 for i in pdfs)
        cached = _json(self.store, SHIPMENTS)
        if cached and cached.get("signature") == sig:
            found = cached["shipments"]
        else:
            found = []
            reader = self._advice_reader or _read_advice
            with tempfile.TemporaryDirectory(prefix="harp-advice-") as tmp:
                for it in pdfs:
                    rel = it.key[len(base):]
                    folder = os.path.join(tmp, *rel.split("/")[:-1])
                    os.makedirs(folder, exist_ok=True)
                    path = os.path.join(folder, rel.rsplit("/", 1)[-1])
                    with open(path, "wb") as fh:
                        fh.write(self.store.read_bytes(it.key))
                    stem = it.key[:-4]
                    for ext in ADVICE_SIDECARS:
                        if stem + ext in side:
                            with open(path[:-4] + ext, "wb") as fh:
                                fh.write(self.store.read_bytes(stem + ext))
                    try:
                        got = reader(path)
                    except Exception:
                        got = None
                    if got and got.get("lot"):
                        got = {k: v for k, v in got.items()
                               if isinstance(v, (str, int, float))}
                        got["lot"] = str(got["lot"]).strip().upper()
                        got["file"] = it.key
                        got["filed"] = rel.split("/")[0]
                        found.append(got)
            _put_json(self.store, SHIPMENTS, {"signature": sig,
                                              "shipments": found,
                                              "read": now_iso()})
        # One line per lot: a lot's advice can arrive twice (two drops).
        by = {}
        for sh in found:
            by.setdefault(sh["lot"], sh)
        made = self.made_packages()
        where = self.lot_months(all_months=True)
        out = []
        for lot, sh in by.items():
            row = dict(sh)
            row["month"] = made_in(where.get(lot, []), _ship_key(row))
            # The advice's "Customer" is the mill's selling company (Coastal
            # Pulp & Paper on nearly every sheet); who the pulp went to is
            # the consignee, first in the ship-to address.
            row["seller"] = row.pop("customer", "")
            row["customer"] = str(row.get("ship_to") or "").split(",")[0] \
                .strip()
            row["package"] = made.get(lot)
            out.append(row)
        return sorted(out, key=lambda r: (_ship_key(r), r["lot"]),
                      reverse=True)

    def lot_months(self, all_months: bool = False) -> dict:
        """lot -> the month whose lot list names it (the latest), or with
        all_months, every month that does - a lot list covering several
        months (October's "January to Oct") repeats earlier lots, and the
        shipment's date decides between them (made_in)."""
        every = {}
        for m in self.intake_months():
            try:
                for lot in self.lots(m):
                    every.setdefault(lot["id"].upper(), []).append(m)
            except Exception:
                continue
        if all_months:
            return every
        return {k: {"month": v[-1]} for k, v in every.items()}

    def made_packages(self) -> dict:
        """lot -> how its package was made: by a portal or console request
        (newest first), or on the laptop before the cloud (in the state)."""
        out = {}
        for req in reversed(self.package_requests(limit=500)):
            for lot, res in (req.get("result", {}).get("lots") or {}).items():
                if res.get("ok"):
                    out[lot.upper()] = {"by": "request", "id": req["id"],
                                        "at": req.get("at", ""),
                                        "who": req.get("by", "")}
        base = self.skey("data/outbox/lots") + "/"
        for it in self.store.list(base):
            parts = it.key[len(base):].split("/")
            if len(parts) == 2 and parts[1] == "lot-{}.geojson".format(
                    parts[0]) and parts[0].upper() not in out:
                out[parts[0].upper()] = {"by": "earlier", "key": it.key,
                                         "at": it.updated.strftime(
                                             "%Y-%m-%d")}
        return out

    def package_shipments(self, who: str, lots: list) -> list:
        """Packages for these shipments, one request per month their lots
        were made in, since each month's lot list is what a package reads."""
        lots = list(dict.fromkeys(str(x).strip().upper() for x in lots
                                  if str(x).strip()))
        if not lots:
            raise Refusal("choose at least one shipment")
        ships = {r["lot"]: r for r in self.shipments()}
        every = self.lot_months(all_months=True)
        where = {x: {"month": ships[x]["month"] if x in ships and
                     ships[x]["month"] else (every.get(x) or [""])[-1]}
                 for x in lots if every.get(x)}
        missing = [x for x in lots if not where.get(x, {}).get("month")]
        if missing:
            raise Refusal("no lot list names {} - make it from 'lots without "
                          "a shipment' with its month".format(
                              ", ".join(missing[:5])))
        groups = {}
        for x in lots:
            groups.setdefault(where[x]["month"], []).append(x)
        return [self.request_packages(who, m, ls)
                for m, ls in sorted(groups.items())]

    def earlier_package(self, lot: str) -> str:
        """The key of a package made on the laptop before the cloud."""
        if not LOT_ID.match(lot or ""):
            raise Refusal("not a lot id")
        key = self.skey("data/outbox/lots/{0}/lot-{0}.geojson".format(lot))
        if not self.store.exists(key):
            raise Refusal("no earlier package for " + lot)
        return key

    def request_packages(self, who: str, month: str, lots: list) -> dict:
        check_month(month)
        lots = [str(x).strip() for x in lots if str(x).strip()]
        lots = list(dict.fromkeys(lots))
        if not lots:
            raise Refusal("choose at least one lot")
        if len(lots) > 60:
            raise Refusal("at most 60 lots at a time")
        bad = [x for x in lots if not LOT_ID.match(x)]
        if bad:
            raise Refusal("not a lot id: " + ", ".join(bad[:5]))
        rid = "{}-{}".format(time.strftime("%Y%m%d-%H%M%S", time.gmtime()),
                             uuid.uuid4().hex[:6])
        base = "{}/{}".format(REQUESTS, rid)
        req = {"id": rid, "month": month, "lots": lots, "by": who,
               "at": now_iso()}
        _put_json(self.store, base + "/request.json", req)
        _put_json(self.store, base + "/result.json", {"state": "queued"})
        try:
            req["execution"] = self.start(who, ["package", rid, "--config",
                                                self.cfg.config_name],
                                          "packages asked for", month)
        except Exception as exc:
            _put_json(self.store, base + "/result.json",
                      {"state": "failed", "why": "could not start: {}".format(
                          str(exc)[:200])})
            raise
        _put_json(self.store, base + "/request.json", req)
        return req

    def package_requests(self, who: str = "", limit: int = 50) -> list:
        out = []
        for rid in sorted(self.store.folders(REQUESTS), reverse=True):
            req = _json(self.store, "{}/{}/request.json".format(REQUESTS, rid))
            if not req or (who and req.get("by") != who):
                continue
            req["result"] = _json(self.store, "{}/{}/result.json".format(
                REQUESTS, rid), {}) or {}
            out.append(req)
            if len(out) >= limit:
                break
        return out

    def package_file(self, rid: str, lot: str) -> tuple:
        safe_key(rid)
        if not LOT_ID.match(lot or ""):
            raise Refusal("not a lot id")
        key = "{}/{}/lot-{}.geojson".format(REQUESTS, rid, lot)
        req = _json(self.store, "{}/{}/request.json".format(REQUESTS, rid))
        return req, key

    # ───────────────────────────── data browser ────────────────────────────

    def browse(self, prefix: str = "") -> dict:
        prefix = prefix.strip("/")
        if prefix:
            safe_key(prefix)
        folders = self.store.folders(prefix)
        base = prefix + "/" if prefix else ""
        files = [i for i in self.store.list(base, recursive=False)
                 if "/" not in i.key[len(base):]]
        return {"prefix": prefix, "folders": folders, "files": files,
                "parent": prefix.rsplit("/", 1)[0] if "/" in prefix else ""}

    def _writable(self, key: str) -> str:
        key = safe_key(key)
        if key == self.lock_key:
            raise Refusal("clear the lock with Clear lock, not by editing it")
        if key.startswith(self.state + "/") and self.lock_holder():
            raise Refusal("a run holds the state - wait for it to finish, "
                          "or clear the lock if it died")
        return key

    def put(self, who: str, key: str, data: bytes) -> None:
        key = self._writable(key)
        self.store.write(key, data)
        self.record(who, "file written", key, "{:,} bytes".format(len(data)))

    def remove(self, who: str, key: str) -> None:
        key = self._writable(key)
        if not self.store.exists(key):
            raise Refusal("no such file: " + key)
        self.store.delete(key)
        self.record(who, "file deleted", key)

    def move(self, who: str, src: str, dst: str) -> None:
        src, dst = self._writable(src), self._writable(dst)
        if not self.store.exists(src):
            raise Refusal("no such file: " + src)
        if self.store.exists(dst):
            raise Refusal("there is already a file at " + dst)
        self.store.copy(src, dst)
        self.store.delete(src)
        self.record(who, "file moved", src, "to " + dst)


# ───────────────────────────── the real readers ────────────────────────────

def made_in(months: list, shipped: str) -> str:
    """The month a shipped lot was made in: of the months whose lot lists
    name it, the latest not after it shipped. HAN-266 shipped on 18 August
    and September's list names it too - a lot is not made after it ships."""
    months = sorted(m for m in months if m)
    if shipped and len(shipped) >= 7 and shipped[4] == "-":
        before = [m for m in months if m <= shipped[:7]]
        if before:
            return before[-1]
    return months[-1] if months else ""


def _ship_key(row: dict) -> str:
    """A shipment's date as YYYY-MM-DD for sorting (the advice prints
    M/D/YYYY), else the month it was filed in."""
    d = str(row.get("ship_date") or "")
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})$", d)
    if m:
        return "{}-{:02d}-{:02d}".format(m.group(3), int(m.group(1)),
                                         int(m.group(2)))
    return str(row.get("filed") or "")


def _read_advice(path: str) -> dict:
    from harp import shipment_advice
    if not shipment_advice.looks_like(path):
        return {}
    return shipment_advice.read(path, log=lambda *_: None)


def light_of(result: dict, labels: list) -> str:
    """Red if any of these categories is red (the run cannot go without it),
    else amber."""
    red = {c["label"] for c in result.get("categories") or []
           if c.get("state") == "red"}
    return "red" if red & set(labels) else "amber"


def _drop_check(folder: str) -> dict:
    import importlib.util
    import sys
    if "drop_check" not in sys.modules:
        here = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        spec = importlib.util.spec_from_file_location(
            "drop_check", os.path.join(here, "tools", "drop_check.py"))
        mod = importlib.util.module_from_spec(spec)
        sys.modules["drop_check"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["drop_check"].check(folder, peers=None, ocr=True)


def _read_lots(path: str, month: str) -> list:
    from harp import lots as harp_lots
    rows = []
    for lot in harp_lots.read_lots(path, log=lambda *_: None, month=month):
        rows.append({"id": str(lot.lot_id),
                     "made": lot.latest.strftime("%Y-%m-%d")
                     if hasattr(lot.latest, "strftime") else "",
                     "adt": round(float(lot.adt or 0), 1),
                     "spec": lot.spec_name or "",
                     "customer": lot.customer or ""})
    return group_lots(rows)


def group_lots(rows: list) -> list:
    """One line per lot. A lot list has a row per production run, so a lot
    made over four days came up four times (ALB-18, 30 Nov) - and a package
    is per lot, not per row."""
    by = {}
    for r in rows:
        g = by.setdefault(r["id"], {"id": r["id"], "first": r["made"],
                                    "made": r["made"], "adt": 0.0,
                                    "spec": [], "customer": [], "runs": 0})
        if r["made"]:
            g["first"] = min(filter(None, [g["first"], r["made"]]))
            g["made"] = max(filter(None, [g["made"], r["made"]]))
        g["adt"] += float(r.get("adt") or 0)
        g["runs"] += 1
        for k in ("spec", "customer"):
            if r.get(k) and r[k] not in g[k]:
                g[k].append(r[k])
    out = []
    for g in by.values():
        span = g["first"] if g["first"] == g["made"] else \
            "{} to {}".format(g["first"], g["made"][5:])
        out.append({"id": g["id"], "made": span or "", "adt": round(g["adt"], 1),
                    "spec": ", ".join(g["spec"]),
                    "customer": ", ".join(g["customer"]), "runs": g["runs"]})
    return sorted(out, key=lambda x: (x["made"], x["id"]))
