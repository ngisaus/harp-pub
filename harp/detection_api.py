"""The harvest detection service - submit, wait, and read what comes back.

TWO PROVIDERS, ONE CONVERSATION
-------------------------------
    fellwatch   NGIS's harvest detection API. The default from 0.66.0.
    legacy      harmac-api-test in eo-sandbox, hand-loaded. Kept for testing.

Same algorithm, same DIST source, same three calls:

    POST /upload/process        multipart: file, startDate, endDate
    GET  /upload/status/{id}    poll until completed, then a download URL
    GET  <downloadUrls[0]>      the result

Which one is used is `sources.detection.service` in the config, overridden by
`--service` on the command line. Fellwatch wants a key on every call, read
from the environment variable FELLWATCH_KEY - never from code or config, and
never logged. Legacy wants none.

WHAT COMES BACK
---------------
A CSV (whatever the file is named):

    geo             the geometry as WKT
    date            the disturbance date of the block
    area_ha         its size
    feature_type    'polygon'; or 'point' for a block under four hectares,
                    in Fellwatch runs before 2026-11-23-a or when asked for
                    with smallAs=point

Fellwatch adds `run_id` (the layer build it came from - kept as
`detection_run_id`, so an answer can be repeated exactly) and `aoi_ids`
(which submitted area it touched; HARP sends one, so it is ignored). Legacy
adds `geo_json_str` (the same geometry as GeoJSON) and `sce_id` (one batch id
for the whole job, not something to join on).

Fellwatch also says what the answer was built on: `runId`, `window` (the
dates the layer holds - a rolling year) and `coverage` (how much of the area
it covers). Those are logged and kept with the month.

TWO KINDS OF "NOTHING"
----------------------
A 422 means the area or the dates are entirely outside what Fellwatch holds.
An empty file means it looked and found nothing. Both stop the month, but
they are different answers and are reported differently.

WHY THE FILENAME IS NOT TRUSTED
-------------------------------
The legacy service names everything `.geojson`. A CSV arriving under that
name looked like a corrupt file for twenty minutes before anyone read the
first line. The content is checked instead: a leading `{` or `[` means JSON,
anything else is a table.

WHAT A SUB-FOUR-HECTARE DETECTION LOOKS LIKE
--------------------------------------------
A point, not a polygon - but it still carries an area. Measured against a
Georgia control: points ran 1.00 to 3.99 ha, polygons 4.01 to 515. So a small
detection is a centroid with a known size rather than a boundary, and it is
still worth keeping.

ONE POLYGON GOES IN
-------------------
The service takes crude, large bounding areas. Handing it a constellation of
small polygons is not what it is for, so the search areas are unioned before
submission and attribution is recovered afterwards by spatial join. The union
is a submission artefact and is never declared.
"""

from __future__ import annotations

import csv
import io
import json
import os
import time
from dataclasses import dataclass, replace
from datetime import datetime

SERVICES = {
    "fellwatch": {
        "base": "https://fellwatch-api-183302365043.us-west1.run.app",
        "key_env": "FELLWATCH_KEY",
    },
    "legacy": {
        "base": "https://harmac-api-test-183302365043.us-west1.run.app",
        "key_env": "",
    },
}
DEFAULT_SERVICE = "fellwatch"
DEFAULT_BASE = SERVICES[DEFAULT_SERVICE]["base"]
LEGACY_BASE = SERVICES["legacy"]["base"]

# Fellwatch asks for a poll every 3 to 5 seconds and a give-up at 15 minutes.
POLL_SECONDS = 4
MAX_WAIT_SECONDS = 900

# Retried: over the hourly limit (429) and the service's own faults (5xx).
# The waits grow; a 429's Retry-After is honoured when it is given.
RETRY_WAITS = (15, 60, 180, 600)


class DetectionError(RuntimeError):
    """The service refused, failed, or returned something unusable.

    `kind` says which: "fault" (something broke), "outside" (Fellwatch holds
    nothing for that area or those dates - an answer), "empty" (it looked and
    found nothing - also an answer).
    """

    def __init__(self, msg: str, kind: str = "fault"):
        super().__init__(msg)
        self.kind = kind


@dataclass(frozen=True)
class Endpoint:
    """Which service, where, and how to identify to it."""
    name: str
    base: str
    key: str = ""
    token: str = ""
    run_id: str = ""
    small_as: str = ""

    def headers(self, url: str = "") -> dict:
        """Auth headers - only for the service's own host, so a key never
        goes to a signed storage URL or anywhere else."""
        if url and not url.startswith(self.base.rstrip("/")):
            return {}
        if self.key:
            return {"X-API-Key": self.key}
        if self.token:
            return {"Authorization": "Bearer " + self.token}
        return {}

    def __repr__(self):                       # never print the key
        return "Endpoint({}, {}{})".format(
            self.name, self.base,
            ", run " + self.run_id if self.run_id else "")


def _settings(cfg) -> dict:
    return ((getattr(cfg, "sources", None) or {}).get("detection") or {})


def service_name(cfg=None, service: str = "") -> str:
    """Which service a run will use, without needing its key."""
    return (service or _settings(cfg).get("service")
            or DEFAULT_SERVICE).strip().lower()


def endpoint(cfg=None, base: str = "", service: str = "",
             token: str = "") -> Endpoint:
    """The configured service, ready to call.

    `service` beats the config; `base` replaces the URL but keeps the
    service's way of identifying. A Fellwatch endpoint without its key is
    refused here, before anything is sent.
    """
    name = service_name(cfg, service)
    if name not in SERVICES:
        raise DetectionError("unknown detection service '{}' - use {}".format(
            name, " or ".join(SERVICES)))
    spec = SERVICES[name]
    key = ""
    if spec["key_env"]:
        key = os.environ.get(spec["key_env"], "").strip()
        if not key:
            raise DetectionError(
                "{0} is not set, so Fellwatch cannot be called.\n"
                "  On Windows:  setx {0} \"<the key>\"   then open a new "
                "PowerShell window.\n"
                "  Or use the old service:  --service legacy".format(
                    spec["key_env"]))
    small_as = str(_settings(cfg).get("small_as") or "").strip().lower()
    if small_as and small_as not in ("shape", "point"):
        raise DetectionError("sources.detection.small_as is '{}' - use shape, "
                             "point, or leave it blank".format(small_as))
    return Endpoint(name=name, base=(base or spec["base"]).rstrip("/"),
                    key=key, token=token,
                    run_id=str(_settings(cfg).get("run_id") or "").strip(),
                    small_as=small_as)


def _legacy(base: str = "", token: str = "") -> Endpoint:
    """For a caller that passed a URL rather than an endpoint."""
    base = (base or LEGACY_BASE).rstrip("/")
    return Endpoint(name="legacy" if base == LEGACY_BASE else "custom",
                    base=base, token=token)


def _session():
    import requests
    s = requests.Session()
    s.headers.update({"User-Agent": "NGIS-HARP/1.0"})
    return s


def _error_text(r) -> str:
    try:
        body = r.json()
        if isinstance(body, dict) and body.get("error"):
            return str(body["error"])
    except ValueError:
        pass
    return r.text[:400]


def _send(s, method: str, url: str, ep: Endpoint, log=print, **kw):
    """One request, retried on 429, 5xx and a dropped connection, with a
    growing wait. Anything else is returned for the caller to judge."""
    import requests
    r = None
    for attempt in range(len(RETRY_WAITS) + 1):
        last = attempt == len(RETRY_WAITS)
        try:
            r = s.request(method, url, headers=ep.headers(url), **kw)
        except (requests.ConnectionError, requests.Timeout) as exc:
            if last:
                raise DetectionError("could not reach {}: {}".format(
                    ep.name, type(exc).__name__))
            wait_s = RETRY_WAITS[attempt]
            log("  no answer ({}), trying again in {}s".format(
                type(exc).__name__, wait_s))
            time.sleep(wait_s)
            continue
        if (r.status_code != 429 and r.status_code < 500) or last:
            return r
        wait_s = RETRY_WAITS[attempt]
        if r.status_code == 429:
            try:
                wait_s = max(wait_s, min(int(r.headers.get("Retry-After")
                                             or 0), 900))
            except ValueError:
                pass
            log("  over the hourly limit, waiting {}s".format(wait_s))
        else:
            log("  HTTP {} from {}, trying again in {}s".format(
                r.status_code, ep.name, wait_s))
        time.sleep(wait_s)
    return r


# What the submit call said, by job. Fellwatch's immediate answer carries the
# run, window and coverage, and the status body need not repeat them.
_SUBMITTED: dict = {}


def submit(path: str, start: str, end: str, ep: Endpoint,
           log=print) -> str:
    """Send a file for detection. Returns the job id."""
    s = _session()
    size = os.path.getsize(path) / (1024 * 1024)
    log("submitting {} ({:.2f} MB) to {}, {} to {}".format(
        os.path.basename(path), size, ep.name, start, end))
    with open(path, "rb") as fh:
        blob = fh.read()          # read once, so a retry can send it again
    data = {"startDate": start, "endDate": end}
    if ep.name == "fellwatch":
        data["format"] = "csv"
        if ep.run_id:
            data["runId"] = ep.run_id
            log("  pinned to run {}".format(ep.run_id))
        if ep.small_as:
            # Blocks under 4 ha as their shape (Fellwatch's default from run
            # 2026-11-23-a) or as their centre point (as before).
            data["smallAs"] = ep.small_as
    r = _send(s, "POST", ep.base + "/upload/process", ep, log,
              files={"file": (os.path.basename(path), blob,
                              "application/geo+json")},
              data=data, timeout=600)
    if r.status_code == 422:
        raise DetectionError(
            "{} holds nothing for this request (HTTP 422): {}\n"
            "  The area or the dates are entirely outside what the layer "
            "holds. That is an answer, not a fault.\n"
            "  Fellwatch's current layer keeps a rolling year. A window "
            "older than that needs a run that held it: set "
            "sources.detection.run_id.".format(ep.name, _error_text(r)),
            kind="outside")
    if r.status_code == 401:
        raise DetectionError(
            "{} refused the key (HTTP 401): {}\n"
            "  Check FELLWATCH_KEY holds the whole key and that it has not "
            "been revoked.".format(ep.name, _error_text(r)))
    if not r.ok:
        raise DetectionError("submit failed, HTTP {}: {}".format(
            r.status_code, _error_text(r)))
    try:
        body = r.json()
    except ValueError:
        raise DetectionError("submit returned non-JSON: " + r.text[:300])
    job = body.get("jobId")
    if not job:
        raise DetectionError("no jobId in the response: " + json.dumps(body))
    _SUBMITTED[job] = body
    log("  job {}".format(job))
    return job


def wait(job: str, ep: Endpoint, log=print) -> dict:
    """Poll until the job finishes. Returns the status body, with anything
    the submit call said that the status call did not repeat."""
    s = _session()
    t0 = time.time()
    last = ""
    while time.time() - t0 < MAX_WAIT_SECONDS:
        r = _send(s, "GET", "{}/upload/status/{}".format(ep.base, job), ep,
                  log, timeout=120)
        if not r.ok:
            raise DetectionError("status failed, HTTP {}: {}".format(
                r.status_code, _error_text(r)))
        try:
            body = r.json()
        except ValueError:
            raise DetectionError("status returned non-JSON: " + r.text[:300])
        state = body.get("status", "?")
        if state != last:
            # Elapsed time is diagnostic. A job that finishes almost instantly
            # has usually found nothing; one that takes several seconds has
            # usually found something.
            log("  {:>6.1f}s  {}".format(time.time() - t0, state))
            last = state
        if state == "completed":
            early = _SUBMITTED.pop(job, None) or {}
            merged = dict(early)
            merged.update({k: v for k, v in body.items()
                           if v not in (None, "", [], {})})
            return merged
        if state == "failed":
            _SUBMITTED.pop(job, None)
            msg = (body.get("errorMessage") or body.get("error")
                   or "(no message given)")
            raise DetectionError("the job failed: {}{}".format(
                msg, _explain(msg)))
        time.sleep(POLL_SECONDS)
    raise DetectionError("gave up after {} minutes".format(
        MAX_WAIT_SECONDS // 60))


def notes(status: dict, log=print) -> dict:
    """What the answer was built on, said once and kept.

    Fellwatch reports its run, the window of dates the layer holds, and how
    much of the area it covers. Legacy reports none of it.
    """
    status = status or {}
    run_id = status.get("runId") or ""
    window = status.get("window") or {}
    coverage = status.get("coverage") or {}
    if run_id:
        log("  run {}".format(run_id))
    if window.get("start") or window.get("end"):
        log("  layer holds {} to {}".format(window.get("start", "?"),
                                            window.get("end", "?")))
    warn = []
    for m in (window.get("message"), coverage.get("message")):
        if m:
            log("  NOTE: {}".format(m))
            warn.append(m)
    return {"run_id": run_id, "window_held": window, "coverage": coverage,
            "notes": warn}


def _explain(msg: str) -> str:
    """Say what a known failure actually means. Cheap, and saves an hour."""
    m = (msg or "").lower()
    if "db-dtypes" in m:
        return ("\n  That is a missing Python package on the service, not a "
                "problem with the file. google-cloud-bigquery needs db-dtypes "
                "to read date columns - and its absence also strips the date "
                "field from an otherwise successful result.")
    if "timeout" in m or "deadline" in m:
        return "\n  The query ran too long. A narrower window would confirm it."
    if "memory" in m or "resource" in m:
        return "\n  The service ran out of room. Try a smaller area."
    return ""


def download(status: dict, out_dir: str, job: str, ep: Endpoint = None,
             log=print) -> str:
    """Fetch the result and save it under an extension matching its contents.

    The legacy service names everything `.geojson` regardless of what it
    sends, so the first bytes decide. Saving a CSV as `.geojson` is how a
    perfectly good result came to look like a corrupt one.
    """
    ep = ep or _legacy()
    urls = status.get("downloadUrls") or []
    if not urls:
        raise DetectionError("completed, but with no download URL")
    r = _send(_session(), "GET", urls[0], ep, log, timeout=900)
    if not r.ok:
        raise DetectionError("download failed, HTTP {}: {}".format(
            r.status_code, _error_text(r)))
    raw = r.content
    log("  {:,} bytes".format(len(raw)))

    head = raw[:400].decode("utf-8", "replace").lstrip()
    ext = "geojson" if head.startswith(("{", "[")) else "csv"
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(out_dir, "detections-raw-{}-{}-{}.{}".format(
        ep.name, stamp, job[:8], ext))
    with open(path, "wb") as fh:
        fh.write(raw)
    return path


# ─────────────────────────── reading the result ────────────────────────────

def to_features(path: str, log=print) -> list[dict]:
    """Whatever came back, as GeoJSON features.

    A legacy CSV row carries GeoJSON in `geo_json_str`; a Fellwatch row has
    only the WKT in `geo`, which is read with shapely.
    """
    with open(path, "rb") as fh:
        raw = fh.read()
    head = raw[:400].decode("utf-8", "replace").lstrip()

    if head.startswith(("{", "[")):
        gj = json.loads(raw.decode("utf-8"))
        feats = gj.get("features") or []
        for f in feats:
            p = f.setdefault("properties", {}) or {}
            if "run_id" in p:
                p["detection_run_id"] = p.pop("run_id")
        log("  GeoJSON, {:,} feature(s)".format(len(feats)))
        return feats

    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig",
                                                      "replace"))))
    if not rows:
        cols = head.splitlines()[0] if head.strip() else ""
        log("  CSV with a header and no rows: {}".format(cols))
        return []

    log("  CSV, {:,} row(s)".format(len(rows)))
    feats, no_geom = [], 0
    for row in rows:
        geom = None
        blob = (row.get("geo_json_str") or "").strip()
        if blob:
            try:
                geom = json.loads(blob)
            except ValueError:
                geom = None
        if geom is None:
            wkt = (row.get("geo") or "").strip()
            if wkt:
                try:
                    from shapely import wkt as shapely_wkt
                    from shapely.geometry import mapping
                    geom = mapping(shapely_wkt.loads(wkt))
                except Exception:
                    geom = None
        if geom is None:
            no_geom += 1
            continue
        props = {
            "date": row.get("date", ""),
            "area_ha": row.get("area_ha", ""),
            "feature_type": row.get("feature_type", ""),
        }
        if row.get("run_id"):
            # Fellwatch's layer build. Named apart from HARP's own run_id.
            props["detection_run_id"] = row["run_id"]
        if row.get("sce_id"):
            # Legacy: a batch id for the whole job rather than a per-feature
            # one - not something to join on.
            props["sce_batch_id"] = row["sce_id"]
        feats.append({"type": "Feature", "geometry": json.loads(
            json.dumps(geom)), "properties": props})
    if no_geom:
        log("  {} row(s) had no readable geometry".format(no_geom))
    return feats


def describe(feats: list[dict], log=print) -> dict:
    """What came back, in the terms that matter."""
    from collections import Counter
    kinds = Counter((f.get("properties") or {}).get("feature_type")
                    or "unspecified" for f in feats)
    dates = sorted((f.get("properties") or {}).get("date", "")[:10]
                   for f in feats if (f.get("properties") or {}).get("date"))
    area = 0.0
    for f in feats:
        try:
            area += float((f.get("properties") or {}).get("area_ha") or 0)
        except (TypeError, ValueError):
            pass

    log("  " + ", ".join("{:,} {}".format(n, k) for k, n in kinds.most_common()))
    if area:
        log("  {:,.0f} ha detected".format(area))
    if dates:
        log("  dated {} to {}".format(dates[0], dates[-1]))
    undated = len(feats) - len(dates)
    if undated:
        log("  {:,} carry no date and cannot be placed in a window".format(
            undated))
    return {"features": len(feats), "kinds": dict(kinds), "area_ha": area,
            "first": dates[0] if dates else "", "last": dates[-1] if dates
            else "", "undated": undated}


# The legacy service refused a request much over 30 MB - one month came to
# 39.76 MB and was turned away with HTTP 413. Fellwatch's stated limit is
# 10 MB. A month's size depends on how much of it dissolves into a district:
# where a district is present, thousands of blocks merge into one outline;
# where none is, they stay separate and carry every vertex. That varies month
# to month with who delivered, so the submission is split rather than hoped
# about.
MAX_SUBMIT_MB = 10.0
# Fellwatch's own limits are 10 MB and 10,000 areas a request, and it has
# none of the legacy service's trouble with large jobs. HARP sent it 2 MB
# batches anyway (the legacy setting), 22 requests for one month where other
# callers send one (30 Nov). It gets its own size, just under its limit.
FELLWATCH_SUBMIT_MB = 9.0
FELLWATCH_MAX_AREAS = 9000


def limit_from(cfg) -> float:
    """The configured batch size for the service the run will use. One
    helper, because a caller that forgets it silently uses a different limit
    from the one in the config - which is exactly what `harp detect` did."""
    s = _settings(cfg)
    if service_name(cfg) == "fellwatch":
        return float(s.get("fellwatch_max_submit_mb", FELLWATCH_SUBMIT_MB))
    return float(s.get("max_submit_mb", MAX_SUBMIT_MB))


def _parts_of(feature: dict) -> list:
    """A union feature's parts, each as its own polygon geometry."""
    geom = feature.get("geometry") or {}
    if geom.get("type") == "MultiPolygon":
        return [{"type": "Polygon", "coordinates": c}
                for c in geom.get("coordinates") or []]
    if geom.get("type") == "Polygon":
        return [geom]
    return []


def split_for_submit(path: str, out_dir: str, max_mb: float = MAX_SUBMIT_MB,
                     log=print, max_parts: int = 0) -> list:
    """The submission, in as few files as fit under the limit.

    Returns [path] unchanged where it already fits. Splitting the union does
    not change what is searched: the parts are the same parts, sent in
    batches.
    """
    small = os.path.getsize(path) / (1024 * 1024) <= max_mb
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    feats = doc.get("features") or []
    parts, props = [], {}
    for f in feats:
        parts.extend(_parts_of(f))
        props = props or (f.get("properties") or {})
    if small and (not max_parts or len(parts) <= max_parts):
        return [path]
    if len(parts) < 2:
        # One enormous part. Nothing to split on; let the service answer.
        return [path]

    limit = max_mb * 1024 * 1024
    batches, current, size = [], [], 0
    for part in parts:
        n = len(json.dumps(part))
        if current and (size + n > limit or
                        (max_parts and len(current) >= max_parts)):
            batches.append(current)
            current, size = [], 0
        current.append(part)
        size += n
    if current:
        batches.append(current)

    stem = os.path.splitext(os.path.basename(path))[0]
    out = []
    for i, batch in enumerate(batches, 1):
        p = os.path.join(out_dir, "{}_part{}of{}.geojson".format(
            stem, i, len(batches)))
        with open(p, "w", encoding="utf-8") as fh:
            json.dump({"type": "FeatureCollection",
                       "name": doc.get("name", "harp_search_union"),
                       "metadata": doc.get("metadata", {}),
                       "features": [{"type": "Feature",
                                     "properties": dict(props),
                                     "geometry": {
                                         "type": "MultiPolygon",
                                         "coordinates": [b["coordinates"]
                                                         for b in batch]}}]},
                      fh)
        out.append(p)
    log("  {:.1f} MB, {:,} part(s) - over the {:g} MB{} a request takes, so "
        "sent as {} batches of the same parts".format(
            os.path.getsize(path) / (1024 * 1024), len(parts), max_mb,
            " or {:,} areas".format(max_parts) if max_parts else "", len(out)))
    return out


def run(union_path: str, start: str, end: str, out_dir: str,
        base: str = "", token: str = "", log=print,
        max_mb: float = MAX_SUBMIT_MB, keep_batches: bool = False,
        service: Endpoint = None) -> tuple:
    """Submit, wait, download, read. Returns (features, raw_path, summary).

    `service` is the endpoint to call (see endpoint()). Without one, `base`
    and `token` are used as before - the legacy URL if neither is given.

    Sent in batches where the file is over what the service accepts. Each
    batch is a separate job; their detections are read together, because the
    parts were one submission and the month does not care how it was posted.
    Every batch after the first is pinned to the first one's run, so a month
    cannot straddle two layer builds if the layer is rebuilt mid-month.
    The batch files are removed once they have been answered, unless
    keep_batches - they rebuild from the union, which is kept.
    """
    ep = service or _legacy(base, token)
    paths = split_for_submit(union_path, out_dir, max_mb, log,
                             max_parts=FELLWATCH_MAX_AREAS
                             if ep.name == "fellwatch" else 0)
    jobs, raws, feats, built_on = [], [], [], []
    for i, p in enumerate(paths, 1):
        if len(paths) > 1:
            log("  batch {} of {}".format(i, len(paths)))
        job = submit(p, start, end, ep, log)
        status = wait(job, ep, log)
        info = notes(status, log)
        if info["run_id"] and not ep.run_id and len(paths) > 1:
            ep = replace(ep, run_id=info["run_id"])
        raw = download(status, out_dir, job, ep, log)
        jobs.append(job)
        raws.append(raw)
        built_on.append(info)
        feats.extend(to_features(raw, log))
    job = "; ".join(jobs)
    raw = raws[0] if raws else ""

    if not feats:
        # An empty result is a real answer, but it is not a month's work and
        # should not be written as one. It may mean nothing was cut; another
        # day it could mean a broken submission, and those must not look
        # alike.
        raise DetectionError(
            "{} returned nothing for this area and window.\n"
            "  That is an answer rather than an error - but it is not a "
            "month, so nothing has been written.\n"
            "  The raw response is at {}".format(ep.name, raw), kind="empty")

    if len(paths) > 1:
        log("  {} batch(es) returned {:,} detection(s) between them".format(
            len(paths), len(feats)))
        # The batch files are duplication: every part of them is in the union
        # beside them, which is kept, so any of them can be rebuilt. At forty
        # megabytes a month they would pile up for nothing. The raw responses
        # stay - those are the service's own answers and cannot be rebuilt.
        if not keep_batches:
            freed = 0
            for f in paths:
                if f == union_path:
                    continue
                try:
                    freed += os.path.getsize(f)
                    os.remove(f)
                except OSError:
                    pass
            if freed:
                log("  batch file(s) removed, {:.0f} MB - they rebuild from "
                    "the union beside them".format(freed / (1024 * 1024)))
    summary = describe(feats, log) or {}
    summary["job"] = job
    summary["raw"] = raw
    summary["raws"] = raws
    summary["service"] = ep.name
    run_ids = sorted({b["run_id"] for b in built_on if b["run_id"]})
    summary["run_id"] = "; ".join(run_ids)
    first = built_on[0] if built_on else {}
    summary["window_held"] = first.get("window_held") or {}
    summary["coverage"] = first.get("coverage") or {}
    summary["notes"] = [n for b in built_on for n in b["notes"]]
    return feats, raw, summary


def provenance(summary: dict) -> dict:
    """The detection fields a written month carries in its metadata."""
    out = {"detection_service": summary.get("service", "")}
    for k in ("run_id", "window_held", "coverage", "notes"):
        v = summary.get(k)
        if v:
            out["detection_" + k] = v
    return out
