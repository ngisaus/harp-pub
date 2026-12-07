"""Run one HARP command as a Cloud Run job, with its state kept in a bucket.

    python -m harp.cloudrun <command> [args...]

The container holds the code; the bucket holds everything HARP remembers -
the library, the quarantine, and data/ (intake, staging, outbox, manifest,
rejects, registry, the TraceMark ledgers and replies). Each execution:

    1. takes a lock object in the bucket - if another run holds it, stops;
    2. copies the state down into the working folder;
    3. runs the command;
    4. copies back what changed - new and changed files up, files the
       command removed deleted - and releases the lock.

COMMANDS
    harp ...     python -m harp.cli ...           (run, promote, library, lot...)
    export ...   python tools/tracemark_export.py ...
    tracemark .. python tools/tracemark_load.py ...   (plan, load, replies)
    check ...    python tools/drop_check.py ...
    status       list what the bucket holds and whether it is locked
    pipeline <month> <submission> [--by EMAIL] [--config NAME] [-- run args]
                 what a commit starts: `harp run` on the submission, then
                 auto-approve and auto-load if config/settings.json turns them
                 on (both off unless set). Submission `all` runs the month on
                 every file sent for it (later sends win on a shared name),
                 pinned to the detection run the shelved month was made on;
                 an admin's rerun after late files.
    load <target> [--from M] [--to M] [--plan] [--by EMAIL]
                 export the months and load (or only plan) one TraceMark
                 target, in one execution so the two cannot run out of order
    package <request-id> [--config NAME]
                 lot packages asked for in the portal or console: reads
                 portal/requests/<id>/request.json, runs `harp lot`, and
                 writes the packages and result.json beside the request

A Cloud Run job passes its arguments comma-separated:

    gcloud run jobs execute harp --args=export,2026-09 ...

WHEN A COMMAND FAILS
    Nothing is copied back, so the bucket stays as it was before the run -
    except after `tracemark`. A load that wrote some rows and then failed has
    still changed TraceMark, and the ledger is the only record of what
    TraceMark holds, so after a load the state always goes back up.

WHILE A RUN IS GOING
    The run's output is copied to live/<execution>/log.txt, and its newest
    status.json to live/<execution>/status.json, every few seconds, so the
    console and portal can show progress before the state goes back up.
    Nothing in live/ is state; the run folder remains the record.

    A command that finds the lock held waits for it (HARP_LOCK_WAIT seconds,
    checking every 30), so a commit made during a run queues behind it.

ENVIRONMENT
    HARP_BUCKET       the bucket name, without gs://           (required)
    HARP_PREFIX       folder inside it holding the state       (default state)
    HARP_BREAK_LOCK   1 to clear a lock left by a run that died
    HARP_LOCK_WAIT    seconds to wait for a held lock           (default 7200)
    HARP_WHO          who started it, set by the console or portal
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

# The folders that are state. Anything else in the working folder is code.
STATE_DIRS = ("data", "harp-library", "harp-quarantine")
SKIP_PARTS = {"__pycache__", ".pytest_cache"}

COMMANDS = {
    "harp": [sys.executable, "-m", "harp.cli"],
    "export": [sys.executable, "tools/tracemark_export.py"],
    "tracemark": [sys.executable, "tools/tracemark_load.py"],
    "check": [sys.executable, "tools/drop_check.py"],
}

# Commands handled here rather than by one subprocess.
COMPOSITE = ("pipeline", "package", "load")

# Commands after which the state goes back up even if they failed.
ALWAYS_SAVE = {"tracemark"}

# Outside the state prefix: written by the pages, read by the job.
SETTINGS_KEY = "config/settings.json"
LIVE_PREFIX = "live"
REQUESTS_PREFIX = "portal/requests"
ACTIVITY_PREFIX = "activity"
LIVE_LOG = ".harp-live.log"

WORKERS = 16


class Locked(RuntimeError):
    pass


# ───────────────────────────── the bucket ──────────────────────────────────

class GcsBucket:
    """The few things the runner needs from Cloud Storage."""

    def __init__(self, name: str, prefix: str):
        from google.cloud import storage            # type: ignore
        self._client = storage.Client()
        self._bucket = self._client.bucket(name)
        self.prefix = prefix.strip("/")
        self.url = "gs://{}/{}".format(name, self.prefix)

    def _key(self, rel: str) -> str:
        return "{}/{}".format(self.prefix, rel)

    def listing(self) -> dict:
        """relative path -> md5 (base64), for every object under the prefix."""
        out = {}
        start = len(self.prefix) + 1
        for blob in self._client.list_blobs(self._bucket,
                                            prefix=self.prefix + "/"):
            if blob.name.endswith("/"):
                continue
            out[blob.name[start:]] = blob.md5_hash
        return out

    def download(self, rel: str, path: str) -> None:
        self._bucket.blob(self._key(rel)).download_to_filename(path)

    def upload(self, path: str, rel: str) -> None:
        self._bucket.blob(self._key(rel)).upload_from_filename(path)

    def delete(self, rel: str) -> None:
        self._bucket.blob(self._key(rel)).delete()

    def lock(self, holder: str) -> None:
        from google.api_core import exceptions      # type: ignore
        blob = self._bucket.blob(self.prefix + ".lock")
        try:
            blob.upload_from_string(holder, if_generation_match=0)
        except exceptions.PreconditionFailed:
            raise Locked(blob.download_as_text())

    def unlock(self) -> None:
        from google.api_core import exceptions      # type: ignore
        try:
            self._bucket.blob(self.prefix + ".lock").delete()
        except exceptions.NotFound:
            pass

    def lock_holder(self) -> str:
        blob = self._bucket.blob(self.prefix + ".lock")
        return blob.download_as_text() if blob.exists() else ""

    # Objects outside the state prefix (live/, config/, portal/, activity/),
    # by their full key.

    def get_text(self, key: str):
        blob = self._bucket.blob(key)
        return blob.download_as_text() if blob.exists() else None

    def put_text(self, key: str, text: str,
                 content_type: str = "application/json") -> None:
        self._bucket.blob(key).upload_from_string(text,
                                                  content_type=content_type)

    def put_file(self, path: str, key: str) -> None:
        self._bucket.blob(key).upload_from_filename(path)


# ───────────────────────────── the sync ────────────────────────────────────

def md5_b64(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode("ascii")


def is_state(rel: str) -> bool:
    parts = rel.split("/")
    return parts[0] in STATE_DIRS and not (SKIP_PARTS & set(parts))


def local_state(root: str) -> dict:
    """relative path -> md5, for every state file in the working folder."""
    out = {}
    for top in STATE_DIRS:
        base = os.path.join(root, top)
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in SKIP_PARTS]
            for f in files:
                path = os.path.join(dirpath, f)
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                out[rel] = md5_b64(path)
    return out


def pull(bucket, root: str, log=print) -> dict:
    """Copy the state down. Returns what the bucket held, as pulled."""
    remote = {k: v for k, v in bucket.listing().items() if is_state(k)}

    def one(rel):
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        bucket.download(rel, path)

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, remote))
    log("pulled {} file(s) from {}".format(len(remote), bucket.url))
    return remote


def plan_push(before: dict, after: dict) -> tuple:
    """What to upload and what to delete, given the state as pulled and the
    state now."""
    upload = sorted(k for k, v in after.items() if before.get(k) != v)
    delete = sorted(k for k in before if k not in after)
    return upload, delete


def push(bucket, root: str, before: dict, log=print) -> tuple:
    after = local_state(root)
    upload, delete = plan_push(before, after)

    def up(rel):
        bucket.upload(os.path.join(root, *rel.split("/")), rel)

    # The ledgers first: if anything below fails, the record of what
    # TraceMark holds is already safe.
    first = [k for k in upload if k.startswith("data/tracemark/")]
    rest = [k for k in upload if k not in first]
    for rel in first:
        up(rel)
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(up, rest))
        list(pool.map(bucket.delete, delete))
    log("pushed {} file(s), deleted {} from {}".format(
        len(upload), len(delete), bucket.url))
    return upload, delete


# ───────────────────────────── the run ─────────────────────────────────────

def harp_cmd(py: str, cfg: str, *args) -> list:
    """A harp.cli command line. --config belongs to harp itself, so it goes
    before the subcommand (`harp --config X run ...`); after it, argparse
    refuses it - the first cloud run, 30 Nov, failed on exactly that."""
    return [py, "-m", "harp.cli", "--config", cfg] + [str(a) for a in args]


def command_for(args: list) -> list:
    if args and args[0] in COMPOSITE:
        return list(args)
    if not args or args[0] not in COMMANDS:
        raise SystemExit("first argument must be one of: {}, {}, status".format(
            ", ".join(COMMANDS), ", ".join(COMPOSITE)))
    return COMMANDS[args[0]] + list(args[1:])


def holder_text() -> str:
    return json.dumps({
        "execution": os.environ.get("CLOUD_RUN_EXECUTION", ""),
        "host": socket.gethostname(),
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })


def take_lock(bucket, log=print, wait: float = 0, sleep=time.sleep,
              every: float = 30) -> bool:
    """Take the lock, waiting up to `wait` seconds for a run that holds it.

    A commit made while a month is running starts its own execution; rather
    than fail, it queues behind the run that is going.
    """
    waited = 0.0
    while True:
        try:
            bucket.lock(holder_text())
            return True
        except Locked as exc:
            if waited >= wait:
                log("another run holds the lock - stopping. Held by: "
                    "{}".format(exc))
                log("If that run died, execute again with HARP_BREAK_LOCK=1.")
                return False
            if waited == 0:
                log("another run holds the lock - waiting for it "
                    "(up to {:.0f} min)".format(wait / 60))
            sleep(every)
            waited += every


def execute(bucket, args: list, root: str, runner=subprocess.call,
            log=print, break_lock: bool = False, lock_wait: float = 0,
            sleep=time.sleep, live=None) -> int:
    cmd = command_for(args)
    if break_lock:
        log("clearing the lock: " + (bucket.lock_holder() or "(none held)"))
        bucket.unlock()
    if not take_lock(bucket, log=log, wait=lock_wait, sleep=sleep):
        return 75

    code, save = 1, False
    try:
        before = pull(bucket, root, log=log)
        if live:
            live.start()
        if args[0] == "pipeline":
            code, save = pipeline(bucket, args[1:], root, runner, log)
        elif args[0] == "package":
            code, save = package(bucket, args[1:], root, runner, log)
        elif args[0] == "load":
            code, save = load(bucket, args[1:], root, runner, log)
        else:
            log("running: " + " ".join(cmd[1:]))
            code = runner(cmd, cwd=root)
            log("exit code {}".format(code))
            save = code == 0 or args[0] in ALWAYS_SAVE
        if save:
            push(bucket, root, before, log=log)
        else:
            log("command failed - nothing copied back; the bucket is as it "
                "was before this run")
    finally:
        if live:
            live.stop(code)
        bucket.unlock()
    return code


# ───────────────────────────── composites ──────────────────────────────────

def _get_json(bucket, key: str, default=None):
    try:
        text = bucket.get_text(key)
        return json.loads(text) if text else default
    except (ValueError, AttributeError):
        return default


def record(bucket, who: str, action: str, subject: str, detail: str = "",
           log=print) -> None:
    """One event in the activity log: one object each, so nothing written by
    a page while a run is going can be overwritten by the run."""
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    key = "{}/{}-{}.json".format(ACTIVITY_PREFIX, now.replace(":", ""),
                                 uuid.uuid4().hex[:8])
    try:
        bucket.put_text(key, json.dumps({"at": now, "who": who,
                                         "action": action, "subject": subject,
                                         "detail": detail}))
    except Exception as exc:                # a record must never stop a run
        log("activity not recorded: {}".format(exc))


def _options(args: list, names: tuple) -> tuple:
    """Pull `--name value` pairs out of an argument list. Anything after a
    bare `--` is passed through untouched."""
    opts, rest, extra = {}, [], []
    args = list(args)
    if "--" in args:
        i = args.index("--")
        args, extra = args[:i], args[i + 1:]
    it = iter(args)
    for a in it:
        if a.startswith("--") and a[2:] in names:
            opts[a[2:]] = next(it, "")
        else:
            rest.append(a)
    return opts, rest, extra


def newest_status(root: str, month: str, since: float = 0) -> dict:
    """The status.json of the newest run folder for a month, written since a
    moment, or {}."""
    base = os.path.join(root, "data", "outbox")
    best, best_t = None, since
    if os.path.isdir(base):
        for name in os.listdir(base):
            if not name.startswith(month + "_run-"):
                continue
            path = os.path.join(base, name, "status.json")
            if os.path.isfile(path) and os.path.getmtime(path) >= best_t:
                best, best_t = path, os.path.getmtime(path)
    if not best:
        return {}
    try:
        with open(best, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def pipeline(bucket, args: list, root: str, runner, log=print) -> tuple:
    """What a commit starts. Returns (exit code, whether to save the state).

    1. `harp run` on the committed submission.
    2. Auto-approve, if turned on: promote a month that came through clean.
       A month with anything in quarantine always waits for a person.
    3. Auto-load, if turned on: export from the first month to this one and
       load the chosen target. Changed shipments are still held, as always.
    """
    opts, rest, extra = _options(args, ("by", "config"))
    if len(rest) < 2:
        log("pipeline needs <month> <submission>")
        return 2, False
    month, submission = rest[0], rest[1]
    cfg = opts.get("config") or "harmac-dev"
    who = opts.get("by") or "unknown"
    if submission == "all":
        folder = merge_month(root, month, log=log)
        pinned = shelved_detection_run(root, month)
        if pinned and "--detection-run" not in extra:
            log("pinning detection to run {} (the shelved month's)".format(
                pinned))
            extra = list(extra) + ["--detection-run", pinned]
    else:
        folder = "data/intake/monthly/{}/{}".format(month, submission)
    if not folder or not os.path.isdir(os.path.join(root, *folder.split("/"))):
        log("no such submission: " + folder)
        record(bucket, who, "pipeline failed", month,
               "no such submission " + submission, log)
        return 2, False

    settings = _get_json(bucket, SETTINGS_KEY, {}) or {}
    started = time.time()
    py = sys.executable
    record(bucket, who, "run started", month, submission, log)
    log("running: harp run {} --month {}".format(folder, month))
    code = runner(harp_cmd(py, cfg, "run", folder, "--month", month) + extra,
                  cwd=root)
    status = newest_status(root, month, since=started - 1)
    state = status.get("library_state") or ""
    log("run exit code {}; library state: {}".format(code, state or "none"))
    record(bucket, "HARP", "run finished", month,
           "exit {}; {}".format(code, status.get("message") or state), log)
    if code != 0:
        # The run folder says what went wrong; keep it, as a failed month is
        # exactly what someone will want to look at.
        return code, True

    promoted = False
    if settings.get("auto_approve") and state == "pending":
        log("auto-approve is on and the month is clean - promoting")
        c = runner(harp_cmd(py, cfg, "library", "promote", "--month", month,
                            "--who", "auto-approve"), cwd=root)
        promoted = c == 0
        record(bucket, "HARP", "auto-approved" if promoted else
               "auto-approve failed", month, "exit {}".format(c), log)
        if c != 0:
            return c, True
    elif settings.get("auto_approve"):
        log("auto-approve is on, but the month is {} - it waits for a "
            "person".format(state or "not staged"))

    if settings.get("auto_load") and promoted:
        target = settings.get("load_target") or cfg
        first = settings.get("export_from") or "2026-01"
        log("auto-load is on - exporting {}..{} and loading {}".format(
            first, month, target))
        c = runner([py, "tools/tracemark_export.py",
                    "{}..{}".format(first, month)], cwd=root)
        if c == 0:
            c = runner([py, "tools/tracemark_load.py", "load", "--config",
                        target, "--go"], cwd=root)
        record(bucket, "HARP", "auto-loaded" if c == 0 else
               "auto-load failed", month, "target {}; exit {}".format(
                   target, c), log)
        return c, True                       # a load changes TraceMark: save
    return 0, True


SHEETS = (".xlsx", ".xls", ".xlsm", ".csv")
MERGED = "_merged"          # in the working folder, not state: never pushed


def _lot_folder(root: str, month: str) -> str:
    """The folder holding a month's lot list: the latest submission folder
    that has a spreadsheet in it, or the month folder itself where the files
    sit directly in it.

    A late send holding only a shipment advice is the newest submission and
    has no lot list; taking it made every package for the month fail."""
    rel = "data/intake/monthly/" + month
    base = os.path.join(root, *rel.split("/"))
    if not os.path.isdir(base):
        return ""
    subs = sorted(d for d in os.listdir(base)
                  if os.path.isdir(os.path.join(base, d)))
    files = [f for f in os.listdir(base)
             if os.path.isfile(os.path.join(base, f))]
    if subs and not any(f.lower().endswith(SHEETS) for f in files):
        for sub in reversed(subs):
            if any(f.lower().endswith(SHEETS)
                   for f in os.listdir(os.path.join(base, sub))):
                return rel + "/" + sub
        return rel + "/" + subs[-1]
    return rel


def merge_month(root: str, month: str, log=print) -> str:
    """Every file sent for a month in one folder, for an admin's rerun.

    Files in the month folder itself (sent before the portal) first, then
    each submission in order; a later file of the same name replaces an
    earlier one, since a resend is a correction. Written outside the state,
    so it is never pushed. Returns the folder, relative to root, or ""."""
    import shutil
    base = os.path.join(root, "data", "intake", "monthly", month)
    if not os.path.isdir(base):
        return ""
    dest_rel = "{}/{}".format(MERGED, month)
    dest = os.path.join(root, MERGED, month)
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    sources = [base] + [os.path.join(base, d) for d in sorted(os.listdir(base))
                        if os.path.isdir(os.path.join(base, d))]
    n = 0
    for src in sources:
        for name in sorted(os.listdir(src)):
            path = os.path.join(src, name)
            if os.path.isfile(path):
                if os.path.exists(os.path.join(dest, name)):
                    log("  {} replaced by the copy in {}".format(
                        name, os.path.basename(src)))
                shutil.copy2(path, os.path.join(dest, name))
                n += 1
    log("{} file(s) from {} folder(s) of {} merged for the run".format(
        n, len(sources), month))
    return dest_rel


def shelved_detection_run(root: str, month: str) -> str:
    """The Fellwatch layer build the shelved month was made on, or ""."""
    path = os.path.join(root, "harp-library", month,
                        "harvest-{}.geojson".format(month))
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            meta = json.load(fh).get("metadata") or {}
    except (OSError, ValueError):
        return ""
    run_id = str(meta.get("detection_run_id") or "").strip()
    # A month built from several batches can name more than one; a single
    # build is the only thing that can be pinned.
    return "" if ";" in run_id else run_id


def _outbox_name(folder: str, lot: str) -> str:
    """The folder name `harp lot` used for this lot: exact if present, else
    the one that differs only in case, else the lot as asked."""
    if os.path.isdir(os.path.join(folder, lot)) or not os.path.isdir(folder):
        return lot
    for name in sorted(os.listdir(folder)):
        if name.upper() == lot.upper() and os.path.isdir(
                os.path.join(folder, name)):
            return name
    return lot


def package(bucket, args: list, root: str, runner, log=print) -> tuple:
    """Lot packages on request. Returns (exit code, whether to save)."""
    opts, rest, _ = _options(args, ("config",))
    if not rest:
        log("package needs <request-id>")
        return 2, False
    rid = rest[0]
    cfg = opts.get("config") or "harmac-dev"
    base = "{}/{}".format(REQUESTS_PREFIX, rid)
    req = _get_json(bucket, base + "/request.json")
    if not req or not req.get("lots") or not req.get("month"):
        log("no usable request at " + base + "/request.json")
        return 2, False

    def result(doc):
        bucket.put_text(base + "/result.json", json.dumps(doc, indent=1))

    lots = [str(x) for x in req["lots"]]
    folder = _lot_folder(root, req["month"])
    if not folder:
        result({"state": "failed", "why": "no intake for " + req["month"]})
        return 2, False
    result({"state": "making", "lots": lots})
    log("making packages for {} from {}".format(", ".join(lots), folder))
    code = runner(harp_cmd(sys.executable, cfg, "lot", folder, "--lot",
                           ",".join(lots), "--provenance"), cwd=root)
    made = {}
    for lot in lots:
        # `harp lot` names the folder as the lot list writes the id, which
        # can differ in case from what was asked (a shipment's lot is read
        # upper case). Linux is case-sensitive; find it either way.
        name = _outbox_name(os.path.join(root, "data", "outbox", "lots"), lot)
        bad_name = _outbox_name(os.path.join(root, "data", "outbox", "lots",
                                             "failed"), lot)
        ok = os.path.join(root, "data", "outbox", "lots", name,
                          "lot-{}.geojson".format(name))
        bad = os.path.join(root, "data", "outbox", "lots", "failed", bad_name,
                           "lot-{}-FAILED.geojson".format(bad_name))
        if os.path.isfile(ok):
            bucket.put_file(ok, "{}/lot-{}.geojson".format(base, lot))
            made[lot] = {"ok": True, "file": "lot-{}.geojson".format(lot)}
        elif os.path.isfile(bad):
            made[lot] = {"ok": False, "why": "the package failed its check; "
                         "NGIS will look at it"}
        else:
            made[lot] = {"ok": False, "why": "no package was made"}
    state = "done" if code == 0 and all(v["ok"] for v in made.values()) \
        else "failed"
    result({"state": state, "lots": made, "exit": code})
    record(bucket, req.get("by") or "unknown", "package " + state, rid,
           ", ".join(lots), log)
    return code, code == 0


def load(bucket, args: list, root: str, runner, log=print) -> tuple:
    """Export, then plan or load one target. Returns (exit code, save).

    A plan changes nothing in TraceMark, so it saves only if it succeeded
    (the export's files are worth keeping). A load always saves: rows may
    have been written even if it failed, and the ledger is the record.
    """
    plan = "--plan" in args
    args = [a for a in args if a != "--plan"]
    opts, rest, extra = _options(args, ("from", "to", "by"))
    if not rest:
        log("load needs <target>")
        return 2, False
    target = rest[0]
    who = opts.get("by") or "unknown"
    settings = _get_json(bucket, SETTINGS_KEY, {}) or {}
    first = opts.get("from") or settings.get("export_from") or "2026-01"
    last = opts.get("to") or time.strftime("%Y-%m", time.gmtime())
    py = sys.executable
    word = "plan" if plan else "load"
    record(bucket, who, word + " started", target,
           "{}..{}".format(first, last), log)
    log("exporting {}..{}".format(first, last))
    code = runner([py, "tools/tracemark_export.py",
                   "{}..{}".format(first, last)], cwd=root)
    if code != 0:
        record(bucket, "HARP", "export failed", target,
               "exit {}".format(code), log)
        return code, False
    cmd = [py, "tools/tracemark_load.py", word, "--config", target]
    if not plan:
        cmd.append("--go")
    code = runner(cmd + extra, cwd=root)
    record(bucket, "HARP", "{} {}".format(
        word, "finished" if code == 0 else "failed"), target,
        "exit {}".format(code), log)
    return code, (code == 0) if plan else True


# ───────────────────────────── live progress ───────────────────────────────

def tee_runner(log_path: str):
    """A runner that prints a command's output as usual and also writes it
    to a file the live watcher copies up."""
    def run(cmd, cwd):
        with open(log_path, "a", encoding="utf-8") as out:
            out.write("$ " + " ".join(cmd[1:]) + "\n")
            out.flush()
            proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True,
                                    errors="replace")
            for line in proc.stdout:
                sys.stdout.write(line)
                out.write(line)
                out.flush()
            return proc.wait()
    return run


class LiveProgress:
    """Copies the run's output and newest status.json to live/<execution>/
    every few seconds. Only reads the working folder."""

    def __init__(self, bucket, root: str, execution: str, args: list,
                 interval: float = 10, who: str = ""):
        self.bucket, self.root = bucket, root
        self.base = "{}/{}".format(LIVE_PREFIX, execution or "local")
        self.args, self.who, self.interval = args, who, interval
        self.started = 0.0
        self._stop = threading.Event()
        self._thread = None

    def meta(self, extra: dict) -> None:
        doc = {"args": self.args, "who": self.who,
               "started": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                        time.gmtime(self.started))}
        doc.update(extra)
        self.bucket.put_text(self.base + "/meta.json", json.dumps(doc))

    def tick(self) -> None:
        log = os.path.join(self.root, LIVE_LOG)
        if os.path.isfile(log):
            self.bucket.put_file(log, self.base + "/log.txt")
        newest, t = None, self.started - 1
        outbox = os.path.join(self.root, "data", "outbox")
        if os.path.isdir(outbox):
            for name in os.listdir(outbox):
                p = os.path.join(outbox, name, "status.json")
                if os.path.isfile(p) and os.path.getmtime(p) > t:
                    newest, t = p, os.path.getmtime(p)
        if newest:
            self.bucket.put_file(newest, self.base + "/status.json")

    def _loop(self):
        while not self._stop.wait(self.interval):
            try:
                self.tick()
            except Exception:
                pass                    # progress is a courtesy

    def start(self) -> None:
        self.started = time.time()
        try:
            self.meta({"state": "running"})
        except Exception:
            pass
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self, code: int) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        try:
            self.tick()
            self.meta({"state": "finished", "exit": code,
                       "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                                 time.gmtime())})
        except Exception:
            pass


def status(bucket, log=print) -> int:
    listing = bucket.listing()
    tops = {}
    for rel in listing:
        top = "/".join(rel.split("/")[:2])
        tops[top] = tops.get(top, 0) + 1
    for top in sorted(tops):
        log("  {:<40} {:>7} file(s)".format(top, tops[top]))
    log("{} file(s) under {}".format(len(listing), bucket.url))
    log("lock: " + (bucket.lock_holder() or "free"))
    return 0


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    name = os.environ.get("HARP_BUCKET", "").replace("gs://", "").strip("/")
    if not name:
        raise SystemExit("HARP_BUCKET is not set")
    bucket = GcsBucket(name, os.environ.get("HARP_PREFIX", "state"))
    if args[:1] == ["status"]:
        return status(bucket)
    root = os.getcwd()
    opts, _, _ = _options(args, ("by", "who"))
    who = os.environ.get("HARP_WHO") or opts.get("by") or opts.get("who", "")
    live = LiveProgress(bucket, root, os.environ.get("CLOUD_RUN_EXECUTION",
                                                     ""), args, who=who)
    return execute(bucket, args, root,
                   runner=tee_runner(os.path.join(root, LIVE_LOG)),
                   break_lock=os.environ.get("HARP_BREAK_LOCK") == "1",
                   lock_wait=float(os.environ.get("HARP_LOCK_WAIT", "7200")),
                   live=live)


if __name__ == "__main__":
    sys.exit(main())
