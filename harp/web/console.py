"""The admin console: everything HARP does, done by hand, and everything it
holds, seen and changed.

Behind IAP. Admins change things; NGIS viewers see everything and change
nothing (403 on any non-GET, checked here and not left to the pages).
"""

from __future__ import annotations

from fastapi import Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from harp.web import auth
from harp.web.common import (base_app, file_response, preview, refused_page,
                             templates)
from harp.web.data import Refusal


def create_app(cfg, data, verifier=None):
    app = base_app("HARP console")
    app.state.cfg, app.state.data = cfg, data

    def person(request: Request) -> auth.Person:
        p = auth.console_person(request.headers, cfg, verifier)
        if request.method not in ("GET", "HEAD") and not p.can_change:
            raise auth.Refused("{} can look but not change".format(p.email))
        return p

    @app.exception_handler(auth.Refused)
    async def refused(request, exc):
        return refused_page(request, exc)

    def page(request, template, p, nav, **ctx):
        ctx.update({"me": p, "cfg": cfg, "nav": nav,
                    "lock": data.lock_holder(), "app": "console",
                    "late": data.flags()})
        return templates.TemplateResponse(request, "console/" + template, ctx)

    def ok(message, **extra):
        extra["message"] = message
        return JSONResponse(extra)

    # ─────────────────────────── pages ─────────────────────────────────────

    @app.get("/")
    def overview(request: Request, p=Depends(person)):
        return page(request, "overview.html", p, "home",
                    board=data.months_board()[:8],
                    executions=data.executions(8),
                    activity=data.activity(12), settings=data.settings(),
                    drafts=data.drafts(), next_month=data.next_month())

    @app.get("/runs")
    def runs(request: Request, month: str = "", p=Depends(person)):
        return page(request, "runs.html", p, "runs", runs=data.runs(month),
                    month=month, executions=data.executions(30))

    @app.get("/runs/{name}")
    def run(request: Request, name: str, map: str = "", p=Depends(person)):
        r = data.run(name)
        return page(request, "run.html", p, "runs", run=r,
                    map_key=map if map in r["maps"] else r["default_map"])

    @app.get("/live/{eid}")
    def live(request: Request, eid: str, p=Depends(person)):
        return page(request, "live.html", p, "runs", ex=data.execution(eid))

    @app.get("/live/{eid}/log.txt")
    def live_log(eid: str, p=Depends(person)):
        """The whole log, not just the tail the page shows."""
        ex = data.execution(eid, tail=10 ** 9)
        return file_response("harp-{}.log.txt".format(eid),
                             (ex["log"] or "").encode("utf-8"), True)

    @app.get("/api/live/{eid}")
    def live_json(eid: str, p=Depends(person)):
        return data.execution(eid)

    @app.get("/library")
    def library(request: Request, p=Depends(person)):
        return page(request, "library.html", p, "library",
                    months=data.library())

    @app.get("/months")
    def months(request: Request, p=Depends(person)):
        return page(request, "months.html", p, "months",
                    board=data.months_board(), drafts=data.drafts(),
                    next_month=data.next_month())

    @app.get("/months/{month}")
    def month(request: Request, month: str, sub: str = "",
              p=Depends(person)):
        intake = data.intake(month)
        subs = [s for s, _items in intake]
        return page(request, "month.html", p, "months", month=month,
                    intake=intake, commits=data.commits(month),
                    sub=sub if sub in subs else (subs[-1] if subs else ""),
                    runs=data.runs(month),
                    library=[d for d in data.library()
                             if d["month"] == month],
                    draft=data.draft_files(month), meta=data.draft_meta(month),
                    check=data.check_draft(month),
                    submissions=data.submissions(month))

    @app.get("/months/{month}/check")
    def month_check(request: Request, month: str, sub: str = "",
                    p=Depends(person)):
        return templates.TemplateResponse(request, "check_fragment.html", {
            "check": data.check_sent(month, sub)})

    @app.get("/data")
    def browse(request: Request, prefix: str = "", p=Depends(person)):
        return page(request, "data.html", p, "data", b=data.browse(prefix))

    @app.get("/view")
    def view(request: Request, key: str, p=Depends(person)):
        raw = data.store.read_bytes(key)
        name = key.rsplit("/", 1)[-1]
        return page(request, "view.html", p, "data", key=key, name=name,
                    size_bytes=len(raw), pv=preview(name, raw),
                    folder=key.rsplit("/", 1)[0] if "/" in key else "")

    @app.get("/file")
    def file(key: str, download: int = 0, p=Depends(person)):
        return file_response(key.rsplit("/", 1)[-1],
                             data.store.read_bytes(key), bool(download))

    @app.get("/edit")
    def edit(request: Request, key: str, p=Depends(person)):
        raw = data.store.read_bytes(key)
        if len(raw) > 5_000_000 or b"\x00" in raw[:4096]:
            raise Refusal("only text files under 5 MB can be edited here; "
                          "download, change and upload it instead")
        return page(request, "edit.html", p, "data", key=key,
                    text=raw.decode("utf-8", errors="replace"))

    @app.get("/packages")
    def packages(request: Request, month: str = "", p=Depends(person)):
        months = data.intake_months()
        month = month or (months[-1] if months else "")
        return page(request, "packages.html", p, "package", month=month,
                    months=list(reversed(months)),
                    lots=data.lots(month) if month else [],
                    requests=data.package_requests(),
                    shipments=data.shipments())

    @app.post("/api/shipments/package")
    async def ship_packages(request: Request, p=Depends(person)):
        reqs = data.package_shipments(p.email, (await request.json()).get(
            "lots") or [])
        return ok("Making {} package(s)".format(
            sum(len(r["lots"]) for r in reqs)), go="/packages")

    @app.get("/packages/earlier/{lot}")
    def earlier(lot: str, p=Depends(person)):
        key = data.earlier_package(lot)
        return file_response("lot-{}.geojson".format(lot),
                             data.store.read_bytes(key), True)

    @app.get("/packages/{rid}/{lot}")
    def package_file(rid: str, lot: str, p=Depends(person)):
        _req, key = data.package_file(rid, lot)
        return file_response("lot-{}.geojson".format(lot),
                             data.store.read_bytes(key), True)

    @app.get("/activity")
    def activity(request: Request, p=Depends(person)):
        return page(request, "activity.html", p, "activity",
                    items=data.activity(500))

    @app.get("/settings")
    def settings(request: Request, p=Depends(person)):
        return page(request, "settings.html", p, "settings",
                    s=data.settings())

    @app.get("/command")
    def command(request: Request, p=Depends(person)):
        return page(request, "command.html", p, "command",
                    executions=data.executions(15))

    # ─────────────────────────── changes ───────────────────────────────────

    @app.post("/api/approve")
    async def approve(request: Request, p=Depends(person)):
        b = await request.json()
        eid = data.approve(p.email, b.get("month", ""))
        return ok("Approving {}".format(b.get("month")), go="/live/" + eid)

    @app.post("/api/library/discard")
    async def discard(request: Request, p=Depends(person)):
        b = await request.json()
        n = data.discard(p.email, str(b.get("folder", "")),
                         str(b.get("state", "")))
        return ok("Discarded ({} files)".format(n))

    @app.post("/api/rerun")
    async def rerun(request: Request, p=Depends(person)):
        b = await request.json()
        eid = data.rerun(p.email, b.get("month", ""),
                         b.get("submission", ""))
        return ok("Run started", go="/live/" + eid)

    @app.post("/api/flags/close")
    async def close_flag(request: Request, p=Depends(person)):
        b = await request.json()
        data.close_flag(p.email, str(b.get("month", "")),
                        str(b.get("submission", "")), str(b.get("note", "")))
        return ok("Marked as dealt with")

    @app.post("/api/load")
    async def load(request: Request, p=Depends(person)):
        b = await request.json()
        eid = data.load(p.email, b.get("target", ""), bool(b.get("plan")),
                        b.get("from", ""), b.get("to", ""))
        return ok("Started", go="/live/" + eid)

    @app.post("/api/command")
    async def run_command(request: Request, p=Depends(person)):
        b = await request.json()
        eid = data.start_command(p.email, b.get("line", ""))
        return ok("Started", go="/live/" + eid)

    @app.post("/api/settings")
    async def save_settings(request: Request, p=Depends(person)):
        data.save_settings(p.email, await request.json())
        return ok("Settings saved")

    @app.post("/api/lock/clear")
    async def clear_lock(request: Request, p=Depends(person)):
        held = data.clear_lock(p.email)
        return ok("Lock cleared" if held else "No lock was held")

    @app.post("/api/data/upload")
    async def upload(prefix: str = Form(""), files: list[UploadFile] = File(...),
                     p=Depends(person)):
        prefix = prefix.strip("/")
        for f in files:
            name = (f.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
            data.put(p.email, (prefix + "/" if prefix else "") + name,
                     await f.read())
        return ok("{} file(s) uploaded".format(len(files)))

    @app.post("/api/data/save")
    async def save(request: Request, p=Depends(person)):
        b = await request.json()
        data.put(p.email, b.get("key", ""), str(b.get("text", "")).encode())
        return ok("Saved")

    @app.post("/api/data/delete")
    async def delete(request: Request, p=Depends(person)):
        b = await request.json()
        keys = b.get("keys") or [b.get("key", "")]
        for k in keys:
            data.remove(p.email, k)
        return ok("{} file(s) deleted".format(len(keys)))

    @app.post("/api/data/move")
    async def move(request: Request, p=Depends(person)):
        b = await request.json()
        data.move(p.email, b.get("src", ""), b.get("dst", ""))
        return ok("Moved")

    @app.post("/api/packages")
    async def packages_req(request: Request, p=Depends(person)):
        b = await request.json()
        req = data.request_packages(p.email, b.get("month", ""),
                                    b.get("lots") or [])
        return ok("Packages asked for", go="/live/" + req.get(
            "execution", "") if req.get("execution") else "/packages")

    # Drafts, so NGIS can upload and commit on the client's behalf.

    @app.post("/api/draft/{month}/upload")
    async def draft_upload(month: str, files: list[UploadFile] = File(...),
                           p=Depends(person)):
        for f in files:
            data.add_draft_file(p.email, month, f.filename, await f.read())
        return ok("{} file(s) added".format(len(files)))

    @app.post("/api/draft/{month}/remove")
    async def draft_remove(month: str, request: Request, p=Depends(person)):
        data.remove_draft_file(p.email, month, (await request.json()).get(
            "name", ""))
        return ok("Removed")

    @app.post("/api/draft/{month}/clear")
    async def draft_clear(month: str, p=Depends(person)):
        n = data.clear_draft(p.email, month)
        return ok("Draft cleared ({} file(s) removed)".format(n))

    @app.post("/api/draft/{month}/commit")
    async def draft_commit(month: str, request: Request, p=Depends(person)):
        rec = data.commit(p.email, month, (await request.json()).get(
            "typed", ""))
        go = "/live/" + rec["execution"] if rec.get("execution") else \
            "/months/" + month
        return ok("Committed as " + rec["submission"], go=go)

    return app
