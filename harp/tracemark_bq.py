"""Writing the TraceMark tables to BigQuery, and reading back what TraceMark said.

    from harp import tracemark_bq as tbq
    plan = tbq.plan(tbq.read_export(folder), tbq.Ledger.open(path, target))

The exporter (`tools/tracemark_export.py`) builds the three tables for every
month asked for, every time. This module decides which of those rows TraceMark
has not already been given, writes only those, and remembers what it wrote.

WHY ONLY NEW AND CHANGED ROWS
-----------------------------
The tables are staging tables: TraceMark picks up unprocessed rows on a
schedule. Sending January again in October would be harmless for an entity
and harmful for a shipment - a transaction sent again under a new version
deletes the previous version's due diligence and restarts it. So each row is
fingerprinted, the fingerprint of everything sent is kept in a ledger beside
the repo, and a row whose fingerprint has not moved is not sent again.

THE CHOICES, AND WHY EACH IS THE SAFE ONE
-----------------------------------------
Nothing here has been confirmed with the TraceMark team. Each choice is the
one that cannot lose or duplicate a due diligence statement:

  new row               written
  changed entity        written again under the same key. Staging is append
                        only and TraceMark processes the newest row; an
                        entity's outline or attributes moving is an update
  changed batch         written again under the same key, for the same reason
  changed shipment      HELD, and reported. Writing it means a new version,
                        and a new version restarts the DDS. A person decides,
                        with `--resend-changed-shipments`
  row gone from export  reported, never deleted. Something leaving the export
                        is a question - a month not on the shelf, a lot that
                        moved - not an instruction
  unchanged row         not written

And around the write itself:

  - Nothing is written without `--go`. Without it the run is a plan.
  - The target comes from config, and a config with no `tracemark` section
    cannot be written from at all.
  - An empty ledger and a target that already holds rows is a stop: either
    somebody else is writing there, or the ledger was lost, and in both cases
    writing everything again is the wrong answer. `--force` overrides it.
  - Every row is checked against TraceMark's own column definitions, and
    every geometry for validity, before anything is sent. One bad value fails
    a whole load job.
  - Tables are written in reference order - entities, batches, shipments -
    each as one load job, which BigQuery applies whole or not at all. The
    ledger is saved after each table succeeds, and a failure stops the run.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import tempfile
from collections import Counter
from datetime import datetime, timezone

from . import tracemark_schema as tms

ORDER = ("sce_base", "production_batch", "transaction")

# What identifies a row. A shipment's version is left out on purpose: the
# ledger tracks the header and line, and the version is what it decides.
KEYS = {
    "sce_base": ("sce_type", "sce_source", "sce_id"),
    "production_batch": ("supplier_code", "batch_id"),
    "transaction": ("transaction_header", "transaction_line"),
}

# Stamped at export time, so they move on every run and say nothing about
# whether the content did.
VOLATILE = {"created_at", "created_by", "processed_at"}

# What TraceMark writes back into the same dataset once it has ingested a
# load: one row per ingestion job, the rows it rejected, the rows it produced
# and the rows it saw twice. The `*_reply` tables of earlier deployments do
# not exist on the Postgres platform; asking for them gave 404s and reported
# nothing.
REPLY_TABLES = ("data_ingestion_job", "data_ingestion_error",
                "data_ingestion_output", "data_ingestion_duplicate")

# Columns a reply table may carry its verdict in, in the order they are tried.
STATUS_COLUMNS = ("status", "job_status", "state", "batch_status", "verdict",
                  "status_reason", "assessment_status", "result",
                  "dds_status", "outcome", "error_type", "error_code")

# Columns a reply table may be read forward on, in the order they are tried.
WATERMARK_COLUMNS = ("modified_at", "updated_at", "created_at")


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ── rows ───────────────────────────────────────────────────────────────────

def key_of(table: str, row: dict) -> str:
    return "|".join(str(row.get(k) or "") for k in KEYS[table])


def fingerprint(table: str, row: dict) -> str:
    """The row's content, without the fields that move on every export."""
    body = {k: v for k, v in row.items() if k not in VOLATILE}
    if table == "transaction":
        body.pop("transaction_version", None)
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str)
                          .encode("utf-8")).hexdigest()


def read_export(folder: str) -> dict:
    """The three tables as the exporter wrote them."""
    out = {}
    for table in ORDER:
        path = os.path.join(folder, table + ".jsonl")
        rows = []
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                rows = [json.loads(line) for line in fh if line.strip()]
        out[table] = rows
    return out


def check(export: dict) -> list:
    """Every reason a load job would reject this export. Empty if none."""
    problems = []
    for table in ORDER:
        for i, row in enumerate(export.get(table) or []):
            for p in tms.check(table, row):
                problems.append("{} row {}: {}".format(table, i + 1, p))
    try:
        from shapely.geometry import shape
    except ImportError:                                    # pragma: no cover
        return problems
    for i, row in enumerate(export.get("sce_base") or []):
        for col in ("geom", "display_geom"):
            raw = row.get(col)
            if not raw:
                continue
            try:
                g = shape(json.loads(raw))
            except Exception as exc:
                problems.append("sce_base {} {}: unreadable ({})".format(
                    row.get("sce_id"), col, exc))
                continue
            if not g.is_valid:
                problems.append("sce_base {} {}: invalid geometry".format(
                    row.get("sce_id"), col))
    return problems


# ── the ledger ─────────────────────────────────────────────────────────────

class Ledger:
    """What has been written to one target, row by row."""

    def __init__(self, path: str, target: str, data: dict):
        self.path, self.target, self.data = path, target, data

    @classmethod
    def open(cls, path: str, target: str) -> "Ledger":
        data = {"target": target, "tables": {t: {} for t in ORDER},
                "loads": [], "replies": {}}
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("target") != target:
                raise ValueError("{} is the ledger for {}, not {}".format(
                    path, data.get("target"), target))
            for t in ORDER:
                data.setdefault("tables", {}).setdefault(t, {})
            data.setdefault("loads", [])
            data.setdefault("replies", {})
        return cls(path, target, data)

    def entry(self, table: str, key: str):
        return self.data["tables"][table].get(key)

    def empty(self) -> bool:
        return not any(self.data["tables"][t] for t in ORDER)

    def record(self, table: str, rows: list, job: str) -> None:
        stamp = now()
        for row in rows:
            self.data["tables"][table][key_of(table, row)] = {
                "hash": fingerprint(table, row),
                "version": row.get("transaction_version"),
                "sent_at": stamp, "job": job}
        self.data["loads"].append({"table": table, "rows": len(rows),
                                   "job": job, "at": stamp})

    def save(self) -> None:
        """Written to a temporary file and moved into place, so a crash
        mid-write leaves the previous ledger rather than half of one."""
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, indent=1, sort_keys=True)
        os.replace(tmp, self.path)


# ── the plan ───────────────────────────────────────────────────────────────

def plan(export: dict, ledger: Ledger,
         resend_changed_shipments: bool = False) -> dict:
    """For each table: what is new, changed, unchanged, held and gone.

    `write` is what would be sent. A changed shipment is held unless asked
    for; when it is sent, every line of its header goes again under the next
    version, because TraceMark replaces a transaction whole.
    """
    out = {}
    for table in ORDER:
        rows = export.get(table) or []
        p = {"new": [], "changed": [], "unchanged": [], "held": [],
             "gone": [], "write": []}
        seen = set()
        for row in rows:
            key = key_of(table, row)
            seen.add(key)
            was = ledger.entry(table, key)
            if was is None:
                p["new"].append(row)
            elif was["hash"] == fingerprint(table, row):
                p["unchanged"].append(row)
            else:
                p["changed"].append(row)
        p["gone"] = sorted(set(ledger.data["tables"][table]) - seen)

        if table != "transaction":
            p["write"] = p["new"] + p["changed"]
        else:
            p["write"] = list(p["new"])
            moved = {r["transaction_header"] for r in p["changed"]}
            if moved and resend_changed_shipments:
                for row in rows:
                    if row["transaction_header"] in moved:
                        was = ledger.entry(table, key_of(table, row)) or {}
                        row = dict(row)
                        row["transaction_version"] = int(
                            was.get("version") or 1) + 1
                        p["write"].append(row)
            else:
                p["held"] = list(p["changed"])
        out[table] = p
    return out


def describe(p: dict, log=print) -> int:
    """The plan in a few lines. Returns the number of rows to write."""
    total = 0
    log("")
    log("{:<18}{:>9}{:>9}{:>11}{:>7}{:>7}{:>9}".format(
        "", "new", "changed", "unchanged", "held", "gone", "to write"))
    for table in ORDER:
        t = p[table]
        total += len(t["write"])
        log("{:<18}{:>9,}{:>9,}{:>11,}{:>7,}{:>7,}{:>9,}".format(
            table, len(t["new"]), len(t["changed"]), len(t["unchanged"]),
            len(t["held"]), len(t["gone"]), len(t["write"])))
    held = p["transaction"]["held"]
    if held:
        log("")
        log("{} shipment(s) changed since they were sent and are held - "
            "writing them would start a new version and restart their DDS:"
            .format(len(held)))
        for r in held[:12]:
            log("  {}  lot {}".format(r.get("transaction_header"),
                                      r.get("lot_number")))
        log("  send them with --resend-changed-shipments once checked")
    for table in ORDER:
        gone = p[table]["gone"]
        if gone:
            log("")
            log("{} {} row(s) sent before are not in this export. Nothing is "
                "deleted; check why:".format(len(gone), table))
            for k in gone[:8]:
                log("  " + k)
    return total


# ── BigQuery ───────────────────────────────────────────────────────────────

def client_for(project: str):
    """A BigQuery client on the person's own gcloud login."""
    from google.cloud import bigquery
    return bigquery.Client(project=project)


def remote_counts(client, project: str, dataset: str) -> dict:
    out = {}
    for table in ORDER:
        sql = "SELECT COUNT(*) AS n FROM `{}.{}.{}`".format(project, dataset,
                                                           table)
        out[table] = int(list(client.query(sql).result())[0]["n"])
    return out


def load_rows(client, table_id: str, rows: list) -> tuple:
    """One load job. BigQuery applies it whole or not at all."""
    from google.cloud import bigquery
    cfg = bigquery.LoadJobConfig(
        source_format=bigquery.SourceFormat.NEWLINE_DELIMITED_JSON,
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        create_disposition=bigquery.CreateDisposition.CREATE_NEVER,
        ignore_unknown_values=False, max_bad_records=0)
    body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    job = client.load_table_from_file(io.BytesIO(body.encode("utf-8")),
                                      table_id, job_config=cfg)
    job.result()
    return job.job_id, int(job.output_rows or 0)


def load(export_dir: str, project: str, dataset: str, ledger_path: str,
         go: bool = False, force: bool = False,
         resend_changed_shipments: bool = False, client=None,
         log=print) -> int:
    """Plan, and with `go`, write. Returns a process exit code."""
    target = "{}.{}".format(project, dataset)
    log("target   {}".format(target))
    log("export   {}".format(os.path.abspath(export_dir)))
    log("ledger   {}".format(os.path.abspath(ledger_path)))

    export = read_export(export_dir)
    if not any(export.values()):
        log("\nno tables in {} - run the exporter first".format(export_dir))
        return 1
    problems = check(export)
    if problems:
        log("\n{} problem(s); nothing written:".format(len(problems)))
        for p in problems[:20]:
            log("  " + p)
        return 1

    ledger = Ledger.open(ledger_path, target)
    p = plan(export, ledger, resend_changed_shipments)
    total = describe(p, log)

    if not total:
        log("\nnothing new to write")
        return 0
    if not go:
        log("\nplan only - nothing written. Add --go to write {:,} row(s) "
            "to {}.".format(total, target))
        return 0

    client = client or client_for(project)
    counts = remote_counts(client, project, dataset)
    log("\nrows already in the target: " + ", ".join(
        "{} {:,}".format(t, n) for t, n in counts.items()))
    if ledger.empty() and any(counts.values()) and not force:
        log("\nStopped. The ledger records nothing sent to {}, but the "
            "target already holds rows. Either someone else is writing "
            "there or the ledger was lost; writing everything again would "
            "duplicate it. Check, then rerun with --force if it is "
            "right.".format(target))
        return 1

    # Stamped now, not when the export was made. TraceMark's ingestion picks
    # up rows by a recent `created_at` (Paul Merenda, 23 October); an export
    # loaded a day after it was written would otherwise be skipped silently.
    # The fingerprint leaves `created_at` out, so this changes nothing about
    # what counts as new.
    stamp = now()
    for table in ORDER:
        rows = [dict(r, created_at=stamp) for r in p[table]["write"]]
        if not rows:
            continue
        table_id = "{}.{}.{}".format(project, dataset, table)
        log("writing {:,} row(s) to {}".format(len(rows), table_id))
        try:
            job, n = load_rows(client, table_id, rows)
        except Exception as exc:
            log("  failed: {}".format(str(exc).splitlines()[0][:300]))
            errors = getattr(exc, "errors", None) or []
            for e in errors[:10]:
                log("    {}".format(e))
            log("  stopped. Tables before this one were written and are in "
                "the ledger; this one and those after it were not.")
            return 1
        ledger.record(table, rows, job)
        ledger.save()
        log("  done - job {}, {:,} row(s)".format(job, n))

    log("\nwritten. TraceMark picks the rows up on its schedule; read its "
        "answer with `replies` once it has run.")
    return 0


# ── what TraceMark said ────────────────────────────────────────────────────

def replies(project: str, dataset: str, ledger_path: str, out_dir: str,
            since: str = "", client=None, log=print) -> int:
    """New rows in TraceMark's ingestion tables since the last read, to CSV.

    Read forward on the first of `WATERMARK_COLUMNS` a table has. Each
    table's watermark is kept in the ledger, so a second read returns only
    what changed. A table that is missing is reported and skipped.
    """
    target = "{}.{}".format(project, dataset)
    ledger = Ledger.open(ledger_path, target)
    client = client or client_for(project)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = os.path.join(out_dir, stamp)
    os.makedirs(folder, exist_ok=True)
    log("reading replies from {}".format(target))

    for table in REPLY_TABLES:
        table_id = "{}.{}.{}".format(project, dataset, table)
        try:
            meta = client.get_table(table_id)
        except Exception as exc:
            log("  {}: not readable ({})".format(
                table, str(exc).splitlines()[0][:80]))
            continue
        cols = [f.name for f in meta.schema]
        wm = next((c for c in WATERMARK_COLUMNS if c in cols), None)
        mark = since or ledger.data["replies"].get(table, "")
        sql = "SELECT * FROM `{}`".format(table_id)
        params = []
        if wm and mark:
            from google.cloud import bigquery
            sql += " WHERE `{}` > @mark".format(wm)
            params = [bigquery.ScalarQueryParameter("mark", "TIMESTAMP",
                                                    mark)]
        if wm:
            sql += " ORDER BY `{}`".format(wm)
        if params:
            from google.cloud import bigquery
            job = client.query(sql, job_config=bigquery.QueryJobConfig(
                query_parameters=params))
        else:
            job = client.query(sql)
        rows = [dict(r.items()) for r in job.result()]
        path = os.path.join(folder, table + ".csv")
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({c: (json.dumps(v, default=str)
                                if isinstance(v, (list, dict)) else v)
                            for c, v in r.items()})
        status = next((c for c in STATUS_COLUMNS if c in cols), None)
        summary = ""
        if status and rows:
            summary = "  " + ", ".join(
                "{} {:,}".format(k or "(blank)", n) for k, n in
                Counter(str(r.get(status) or "") for r in rows).most_common(6))
        log("  {:<24}{:>7,} new row(s){}".format(table, len(rows), summary))
        if wm and any(r.get(wm) for r in rows):
            ledger.data["replies"][table] = str(max(
                r[wm] for r in rows if r.get(wm)))
    ledger.save()
    log("written to {}".format(folder))
    return 0
