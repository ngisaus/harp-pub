#!/usr/bin/env python3
"""HARP service status - is everything HARP reaches out to answering?

    python harp_status.py

Standard library only. Runs the checks when it opens; press Check to rerun.

GREEN  answering, and a real query came back sound
AMBER  answering, but slow or the query itself failed - the tenure register
       did exactly this during its outage: the server was up and every query
       returned an error, so "is it there?" alone would have said green
RED    no answer at all
"""

from __future__ import annotations

import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 20          # seconds before a service counts as not answering
SLOW = 8              # seconds before an answer counts as slow

BCGW = ("https://delivery.maps.gov.bc.ca/arcgis/rest/services/mpcm/bcgwpub/"
        "MapServer")

# name, what HARP uses it for, how to check it, url
#
# "query" runs a small ArcGIS count and expects a count back. "wfs" asks the
# WFS for one feature and expects GeoJSON. "reach" only asks whether the
# server answers at all - used where a real check needs a sign-in.
CHECKS = [
    ("BC tenure register (REST)", "timber marks to cut blocks - the main one",
     "query", BCGW + "/340/query?" + urllib.parse.urlencode({
         "where": "TIMBER_MARK='GR2106'", "returnCountOnly": "true",
         "f": "json"})),
    ("BC tenure register (WFS)", "the fallback when REST fails",
     "wfs", "https://openmaps.gov.bc.ca/geo/pub/wfs?" + urllib.parse.urlencode({
         "service": "WFS", "version": "2.0.0", "request": "GetFeature",
         "typeName": "pub:WHSE_FOREST_TENURE.FTEN_CUT_BLOCK_POLY_SVW",
         "count": "1", "outputFormat": "application/json",
         "CQL_FILTER": "TIMBER_MARK='GR2106'"})),
    ("BC natural resource districts", "search areas by district",
     "query", BCGW + "/748/query?" + urllib.parse.urlencode({
         "where": "1=1", "returnCountOnly": "true", "f": "json"})),
    ("BC Harvest Billing System", "private and Crown marks",
     "reach", "https://a100.gov.bc.ca/pub/hbs/opq/timberMarkQuery.do"),
    ("Detection service (Fellwatch)", "change detection for each month",
     "reach", "https://fellwatch-api-183302365043.us-west1.run.app/health"),
    ("Detection service (legacy)", "the old service, kept for comparison",
     "reach", "https://harmac-api-test-183302365043.us-west1.run.app"),
    ("BigQuery", "where detection jobs run",
     "reach", "https://bigquery.googleapis.com/"),
    ("Earth Engine", "species rasters",
     "reach", "https://earthengine.googleapis.com/"),
    ("WA Forest Practices", "Washington permits",
     "query", "https://gis.dnr.wa.gov/site2/rest/services/"
              "Public_Forest_Practices?f=json"),
    ("US Census TIGERweb", "US county search areas",
     "query", "https://tigerweb.geo.census.gov/arcgis/rest/services?f=json"),
    ("USDA Forest Service", "US national forests",
     "query", "https://apps.fs.usda.gov/arcx/rest/services/EDW?f=json"),
]


def check(kind: str, url: str) -> tuple:
    """(status, seconds, detail) for one service."""
    start = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": "harp-status"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT,
                                    context=ssl.create_default_context()) as r:
            code, body = r.status, r.read(200000)
    except urllib.error.HTTPError as e:
        took = time.time() - start
        if kind == "reach" and e.code < 500:
            # A sign-in page, a 404 at the root: the server is there, which
            # is all a reach check can say without credentials.
            return "UP", took, "answering (HTTP {}) - sign-in not checked" \
                .format(e.code)
        return "DOWN", took, "HTTP {} {}".format(e.code, e.reason)
    except (urllib.error.URLError, socket.timeout, TimeoutError,
            ConnectionError, ssl.SSLError) as e:
        return "DOWN", time.time() - start, \
            str(getattr(e, "reason", e))[:90] or "no answer"
    took = time.time() - start
    return _judge(kind, code, body, took)


def _judge(kind: str, code: int, body: bytes, took: float) -> tuple:
    """What an answer means, apart from how it was fetched."""
    if code >= 500:
        return "DOWN", took, "HTTP {}".format(code)
    if kind in ("query", "wfs"):
        try:
            data = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            return "DEGRADED", took, "answered, but not with a result"
        if isinstance(data, dict) and data.get("error"):
            err = data["error"]
            msg = err.get("message") if isinstance(err, dict) else str(err)
            return "DEGRADED", took, "answering, but the query failed: {}" \
                .format(str(msg)[:70])
        if kind == "wfs" and not isinstance(data, dict):
            return "DEGRADED", took, "answered, but not with features"
        if kind == "wfs" and "features" not in data:
            return "DEGRADED", took, "answered, but not with features"
        detail = "query answered"
        if isinstance(data, dict) and "count" in data:
            detail = "query answered ({} record(s))".format(data["count"])
        elif kind == "wfs":
            detail = "query answered ({} feature(s))".format(
                len(data.get("features") or []))
    else:
        detail = "answering (HTTP {})".format(code)
    if took > SLOW:
        return "DEGRADED", took, "slow - " + detail
    return "UP", took, detail


# ─────────────────────────────── window ────────────────────────────────────

def main():
    import tkinter as tk
    from tkinter import ttk

    colours = {"UP": "#2e7d32", "DEGRADED": "#b26a00", "DOWN": "#c62828",
               "...": "#666666"}
    words = {"UP": "UP", "DEGRADED": "SLOW / FAILING", "DOWN": "DOWN",
             "...": "checking"}

    root = tk.Tk()
    root.title("HARP service status")
    root.geometry("1040x400")

    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")
    stamp = ttk.Label(top, text="")
    stamp.pack(side="left")
    auto = tk.BooleanVar(value=False)
    ttk.Checkbutton(top, text="recheck every 5 minutes",
                    variable=auto).pack(side="right")
    btn = ttk.Button(top, text="Check")
    btn.pack(side="right", padx=8)

    cols = ("service", "use", "status", "time", "detail")
    tree = ttk.Treeview(root, columns=cols, show="headings", height=12)
    for c, w, label in (("service", 210, "Service"),
                        ("use", 240, "HARP uses it for"),
                        ("status", 110, "Status"), ("time", 60, "Time"),
                        ("detail", 400, "Detail")):
        tree.heading(c, text=label)
        tree.column(c, width=w, anchor="w")
    tree.pack(fill="both", expand=True, padx=8, pady=(0, 8))
    for k, col in colours.items():
        tree.tag_configure(k, foreground=col)

    rows = {}
    for name, use, _kind, _url in CHECKS:
        rows[name] = tree.insert("", "end", values=(name, use, "checking",
                                                    "", ""), tags=("...",))

    running = [False]

    def run_all():
        if running[0]:
            return
        running[0] = True
        btn.state(["disabled"])
        for name, *_ in CHECKS:
            tree.item(rows[name], values=(name, tree.item(rows[name],
                      "values")[1], "checking", "", ""), tags=("...",))
        left = [len(CHECKS)]

        def one(name, use, kind, url):
            status, took, detail = check(kind, url)

            def show():
                tree.item(rows[name], values=(name, use, words[status],
                                              "{:.1f}s".format(took), detail),
                          tags=(status,))
                left[0] -= 1
                if left[0] == 0:
                    running[0] = False
                    btn.state(["!disabled"])
                    stamp.config(text="last checked " +
                                 time.strftime("%H:%M:%S"))
            root.after(0, show)

        for name, use, kind, url in CHECKS:
            threading.Thread(target=one, args=(name, use, kind, url),
                             daemon=True).start()

    def tick():
        if auto.get():
            run_all()
        root.after(300000, tick)

    btn.config(command=run_all)
    root.after(200, run_all)
    root.after(300000, tick)
    root.mainloop()


if __name__ == "__main__":
    main()
