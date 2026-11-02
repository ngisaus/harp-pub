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

A Cloud Run job passes its arguments comma-separated:

    gcloud run jobs execute harp --args=export,2026-09 ...

WHEN A COMMAND FAILS
    Nothing is copied back, so the bucket stays as it was before the run -
    except after `tracemark`. A load that wrote some rows and then failed has
    still changed TraceMark, and the ledger is the only record of what
    TraceMark holds, so after a load the state always goes back up.

ENVIRONMENT
    HARP_BUCKET       the bucket name, without gs://           (required)
    HARP_PREFIX       folder inside it holding the state       (default state)
    HARP_BREAK_LOCK   1 to clear a lock left by a run that died
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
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

# Commands after which the state goes back up even if they failed.
ALWAYS_SAVE = {"tracemark"}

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

def command_for(args: list) -> list:
    if not args or args[0] not in COMMANDS:
        raise SystemExit("first argument must be one of: {}, status".format(
            ", ".join(COMMANDS)))
    return COMMANDS[args[0]] + list(args[1:])


def holder_text() -> str:
    return json.dumps({
        "execution": os.environ.get("CLOUD_RUN_EXECUTION", ""),
        "host": socket.gethostname(),
        "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })


def execute(bucket, args: list, root: str, runner=subprocess.call,
            log=print, break_lock: bool = False) -> int:
    cmd = command_for(args)
    if break_lock:
        log("clearing the lock: " + (bucket.lock_holder() or "(none held)"))
        bucket.unlock()
    try:
        bucket.lock(holder_text())
    except Locked as exc:
        log("another run holds the lock - stopping. Held by: {}".format(exc))
        log("If that run died, execute again with HARP_BREAK_LOCK=1.")
        return 75

    code = 1
    try:
        before = pull(bucket, root, log=log)
        log("running: " + " ".join(cmd[1:]))
        code = runner(cmd, cwd=root)
        log("exit code {}".format(code))
        if code == 0 or args[0] in ALWAYS_SAVE:
            push(bucket, root, before, log=log)
        else:
            log("command failed - nothing copied back; the bucket is as it "
                "was before this run")
    finally:
        bucket.unlock()
    return code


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
    return execute(bucket, args, os.getcwd(),
                   break_lock=os.environ.get("HARP_BREAK_LOCK") == "1")


if __name__ == "__main__":
    sys.exit(main())
