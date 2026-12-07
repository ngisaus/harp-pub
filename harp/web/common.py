"""What the console and the portal share: templates, the change guard,
errors, and showing a file."""

from __future__ import annotations

import io
import json
import mimetypes
import os
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from harp import __version__
from harp.web.auth import Refused
from harp.web.data import Refusal
from harp.web.jobs import JobError
from harp.web.store import StoreError

HERE = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(HERE, "templates"))

ICONS = {
    "home": '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/>',
    "runs": '<path d="M4 4h16v16H4z"/><path d="M8 9h8M8 13h8M8 17h5"/>',
    "live": '<circle cx="12" cy="12" r="3"/><path d="M5.6 5.6a9 9 0 0 0 0 12.8M18.4 5.6a9 9 0 0 1 0 12.8"/>',
    "library": '<path d="M4 19V5M9 19V5M14 19l-3-14M19 19l-3-14"/><path d="M3 19h18"/>',
    "months": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "data": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    "package": '<path d="M21 8l-9-5-9 5 9 5 9-5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/>',
    "activity": '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    "command": '<path d="M4 17l6-6-6-6"/><path d="M12 19h8"/>',
    "upload": '<path d="M12 16V4"/><path d="M6 10l6-6 6 6"/><path d="M4 20h16"/>',
    "download": '<path d="M12 4v12"/><path d="M6 10l6 6 6-6"/><path d="M4 20h16"/>',
    "map": '<path d="M9 4L3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14M15 6v14"/>',
    "check": '<path d="M5 12l5 5L20 7"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6"/><path d="M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "external": '<path d="M14 4h6v6"/><path d="M10 14L20 4"/><path d="M20 14v6H4V4h6"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    "file": '<path d="M14 3H6v18h12V7z"/><path d="M14 3v4h4"/>',
    "folder": '<path d="M3 6h6l2 2h10v11H3z"/>',
}


def icon(name: str) -> str:
    return ('<svg class="svg" viewBox="0 0 24 24" aria-hidden="true">{}</svg>'
            .format(ICONS.get(name, "")))


def when(value) -> str:
    """A stamp in words a person reads at a glance."""
    if not value:
        return ""
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return str(value)
    if dt.tzinfo is None:
        return dt.strftime("%d %b %Y %H:%M")
    # Harmac and the mill are in Vancouver, so the pages are (Michael,
    # 1 Dec). PST or PDT, as the date has it.
    zone = _zone()
    if zone is None:
        return dt.astimezone(timezone.utc).strftime("%d %b %Y %H:%M UTC")
    return dt.astimezone(zone).strftime("%d %b %Y %H:%M %Z")


DISPLAY_ZONE = "America/Vancouver"


def _zone():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(DISPLAY_ZONE)
    except Exception:
        return None


def size(n) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("{:.0f} {}" if unit == "B" else "{:.1f} {}").format(n, unit)
        n /= 1024


def month_name(m: str) -> str:
    try:
        return datetime.strptime(m, "%Y-%m").strftime("%B %Y")
    except (TypeError, ValueError):
        return str(m)


LIGHT = {"ready": "green", "usable": "amber", "not ready": "red",
         "done": "green", "running": "navy", "failed": "red",
         "needs attention": "amber", "stopped": "amber", "library": "green",
         "pending": "amber", "quarantine": "red", "finished": "green",
         "making": "navy", "queued": "navy"}

def jsjson(value):
    """A value inside a <script> block: JSON, not HTML-escaped (that breaks
    the script), with <, > and & escaped so it cannot close the block."""
    from markupsafe import Markup
    return Markup(json.dumps(value).replace("<", "\\u003c").replace(
        ">", "\\u003e").replace("&", "\\u0026"))


templates.env.globals.update(icon=icon, version=__version__)
templates.env.filters.update(when=when, size=size, month_name=month_name,
                             light=lambda s: LIGHT.get(str(s), "grey"),
                             base=lambda k: str(k).rsplit("/", 1)[-1],
                             # tojson: for onclick="..." attributes, where
                             # the HTML escaping is decoded before the JS runs
                             tojson=lambda v: json.dumps(v), jsjson=jsjson)


def base_app(title: str) -> FastAPI:
    app = FastAPI(title=title, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")),
              name="static")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Changes only by script with the header set: a page on another site
        # can post a form here, but cannot add a header.
        if request.method not in ("GET", "HEAD", "OPTIONS") and \
                request.headers.get("x-harp") != "1":
            return JSONResponse({"error": "refused"}, status_code=403)
        resp = await call_next(request)
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    @app.get("/health")
    def health():
        return {"ok": True, "version": __version__}

    @app.exception_handler(Refusal)
    async def refusal(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    @app.exception_handler(JobError)
    async def job_error(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    @app.exception_handler(StoreError)
    async def store_error(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=404)

    return app


def refused_page(request: Request, exc: Refused, status: int = 403,
                 signin: str = "") -> Response:
    if request.method != "GET" or request.url.path.startswith("/api/"):
        return JSONResponse({"error": str(exc)}, status_code=status)
    return templates.TemplateResponse(request, "refused.html",
                                      {"why": str(exc), "signin": signin},
                                      status_code=status)


# ───────────────────────────── showing a file ──────────────────────────────

TEXT = (".txt", ".log", ".json", ".csv", ".yaml", ".yml", ".md", ".html",
        ".xml", ".kml", ".geojson", ".prj", ".cpg")
INLINE = (".pdf", ".png", ".jpg", ".jpeg", ".gif")      # never svg: it can carry script
MAX_ROWS = 500


def preview(name: str, data: bytes) -> dict:
    """What a viewer shows for a file: a table, text, a map, an embedded
    document, or nothing but a download."""
    low = name.lower()
    if low.endswith((".xlsx", ".xlsm", ".xls")):
        try:
            import pandas as pd
            sheets = pd.read_excel(io.BytesIO(data), sheet_name=None,
                                   header=None, nrows=MAX_ROWS)
            out = []
            for sname, df in list(sheets.items())[:12]:
                df = df.dropna(how="all").dropna(axis=1, how="all")
                rows = [["" if (isinstance(v, float) and v != v) else str(v)
                         for v in r] for r in df.values.tolist()]
                out.append({"name": str(sname), "rows": rows,
                            "cut": len(df) >= MAX_ROWS})
            return {"kind": "sheets", "sheets": out}
        except Exception as exc:
            return {"kind": "none", "why": "could not be read: {}".format(exc)}
    if low.endswith(".csv"):
        import csv
        text = data.decode("utf-8-sig", errors="replace")
        rows = []
        for i, r in enumerate(csv.reader(io.StringIO(text))):
            if i >= MAX_ROWS:
                break
            rows.append(r)
        return {"kind": "sheets", "sheets": [{"name": name, "rows": rows,
                                              "cut": i >= MAX_ROWS}]}
    if low.endswith(".geojson"):
        return {"kind": "map", "bytes": len(data)}
    if low.endswith(INLINE):
        return {"kind": "inline"}
    if low.endswith(TEXT) or b"\x00" not in data[:4096]:
        text = data[:2_000_000].decode("utf-8", errors="replace")
        return {"kind": "text", "text": text,
                "cut": len(data) > 2_000_000}
    return {"kind": "none", "why": "no preview for this kind of file"}


def file_response(name: str, data: bytes, download: bool) -> Response:
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    if name.lower().endswith(".geojson"):
        ctype = "application/geo+json"
    if not download and not name.lower().endswith(INLINE + (".geojson",)):
        download = True
    disp = "attachment" if download else "inline"
    safe = name.replace('"', "")
    return Response(data, media_type=ctype, headers={
        "Content-Disposition": '{}; filename="{}"'.format(disp, safe),
        "Cache-Control": "private, no-store"})
