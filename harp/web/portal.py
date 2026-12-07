"""The client portal: send a month's files, follow the run, see what was
sent, and make lot packages.

Sign-in is TraceMark's own (the identity project's Firebase, unchanged).
The page signs in in the browser and hands the ID token to /session, which
verifies it and keeps it in an HttpOnly cookie; every request re-verifies.
"""

from __future__ import annotations

from fastapi import Depends, File, Request, UploadFile
from urllib.parse import quote

from fastapi.responses import JSONResponse, RedirectResponse

from harp.web import auth
from harp.web.common import (base_app, file_response, month_name, preview,
                             refused_page, templates)
from harp.web.data import MONTH, Refusal, month_add

SESSION_MAX_AGE = 3600          # a Firebase ID token lives an hour


def create_app(cfg, data, verifier=None):
    app = base_app("HARP portal")
    app.state.cfg, app.state.data = cfg, data

    def person(request: Request) -> auth.Person:
        return auth.portal_person(request.cookies, cfg, verifier)

    @app.exception_handler(auth.Refused)
    async def refused(request, exc):
        signed_in = bool(request.cookies.get(auth.SESSION_COOKIE))
        # Not signed in, or a sign-in past its hour: the sign-in page renews
        # it from the browser's Firebase session without a click, and comes
        # back here. Only someone signed in but not on the list sees "No
        # access" (30 Nov: an hour-old tab said "Token expired").
        if request.method == "GET" and isinstance(exc, auth.Unverified) and \
                not request.url.path.startswith("/api/"):
            nxt = request.url.path + ("?" + request.url.query
                                      if request.url.query else "")
            return RedirectResponse("/signin?next=" + quote(nxt, safe="/?=&"),
                                    status_code=303)
        signed_in = signed_in and not isinstance(exc, auth.Unverified)
        return refused_page(request, exc, 401 if not signed_in else 403,
                            signin="/signin")

    def page(request, template, p, tab, **ctx):
        ctx.update({"me": p, "cfg": cfg, "tab": tab, "app": "portal"})
        return templates.TemplateResponse(request, "portal/" + template, ctx)

    def months_open() -> list:
        """The months a drop can be sent for: the next expected one first,
        then the two before it (a correction), never a future month."""
        nxt = data.next_month()
        return [nxt, month_add(nxt, -1), month_add(nxt, -2)]

    # ─────────────────────────── sign-in ───────────────────────────────────

    @app.get("/signin")
    def signin(request: Request, next: str = "/"):
        if not next.startswith("/") or next.startswith("//"):
            next = "/"
        return templates.TemplateResponse(request, "portal/signin.html", {
            "cfg": cfg, "next": next, "app": "portal", "me": None})

    @app.post("/session")
    async def session(request: Request):
        token = str((await request.json()).get("token", ""))
        claims = auth.verify_firebase(token, cfg.identity_project, verifier)
        email = str(claims.get("email") or "").lower()
        provider = str((claims.get("firebase") or {}).get(
            "sign_in_provider", ""))
        if cfg.providers and provider not in cfg.providers:
            raise auth.Refused("sign in with your usual TraceMark account")
        if not auth.portal_role(email, cfg):
            raise auth.Refused("{} does not have access to this portal. "
                               "Ask {} for access.".format(
                                   email, cfg.support_email or "NGIS"))
        resp = JSONResponse({"ok": True, "email": email})
        resp.set_cookie(auth.SESSION_COOKIE, token, max_age=SESSION_MAX_AGE,
                        httponly=True, secure=cfg.on_cloud_run,
                        samesite="lax", path="/")
        return resp

    @app.post("/signout")
    def signout():
        resp = JSONResponse({"ok": True, "go": "/signin"})
        resp.delete_cookie(auth.SESSION_COOKIE, path="/")
        return resp

    # ─────────────────────────── send a month ──────────────────────────────

    @app.get("/")
    def submit(request: Request, month: str = "", p=Depends(person)):
        open_months = months_open()
        month = month if month in open_months else open_months[0]
        commits = data.commits(month)
        return page(request, "submit.html", p, "submit", month=month,
                    months=open_months, files=data.draft_files(month),
                    meta=data.draft_meta(month),
                    others=[d for d in data.drafts_open()
                            if d["month"] != month and d["month"] in open_months],
                    check=data.check_draft(month), commits=commits,
                    last=commits[-1] if commits else None,
                    trip=data.journeys([month])[month] if commits else None)

    @app.post("/api/draft/{month}/upload")
    async def upload(month: str, files: list[UploadFile] = File(...),
                     p=Depends(person)):
        if month not in months_open():
            raise Refusal("files cannot be sent for {} here".format(month))
        names = [data.add_draft_file(p.email, month, f.filename,
                                     await f.read()) for f in files]
        return {"message": "{} file(s) added".format(len(names)),
                "names": names}

    @app.post("/api/draft/{month}/remove")
    async def remove(month: str, request: Request, p=Depends(person)):
        data.remove_draft_file(p.email, month, (await request.json()).get(
            "name", ""))
        return {"message": "Removed"}

    @app.post("/api/draft/{month}/clear")
    async def clear(month: str, p=Depends(person)):
        n = data.clear_draft(p.email, month)
        return {"message": "Draft cleared ({} file(s) removed)".format(n)}

    @app.get("/api/draft/{month}/check")
    def check(month: str, p=Depends(person)):
        return data.check_draft(month)

    @app.post("/api/draft/{month}/commit")
    async def commit(month: str, request: Request, p=Depends(person)):
        if month not in months_open():
            raise Refusal("files cannot be sent for {} here".format(month))
        rec = data.commit(p.email, month, (await request.json()).get(
            "typed", ""))
        # The files are in either way. If the run could not be started,
        # say so rather than claim it is processing; NGIS starts it.
        if rec.get("late"):
            msg = ("Thanks. {} already had files, so these need review by "
                   "NGIS, and a rerun where it applies. Please stand by: an "
                   "admin will deal with them as soon as possible.")
        elif rec.get("execution"):
            msg = "Sent. HARP is processing {}."
        else:
            msg = "Sent. Processing of {} will be started by NGIS."
        return {"message": msg.format(month_name(month)),
                "go": "/?month=" + month}

    @app.get("/api/live/{eid}")
    def live(eid: str, p=Depends(person)):
        ex = data.execution(eid, tail=0)
        ex.pop("log", None)                 # the log is NGIS's, not the page's
        return ex

    # ─────────────────────────── months ────────────────────────────────────

    @app.get("/months")
    def months_old():
        return RedirectResponse("/input", status_code=301)

    @app.get("/input")
    def input_data(request: Request, p=Depends(person)):
        rows = []
        months = list(reversed(data.intake_months()))
        trips = data.journeys(months)
        for m in months:
            groups = data.intake(m)
            commits = data.commits(m)
            rows.append({"month": m, "sends": len(commits),
                         "last": commits[-1] if commits else None,
                         "files": sum(len(items) for _s, items in groups),
                         "journey": trips.get(m)})
        return page(request, "months.html", p, "input", rows=rows)

    def _sent(month: str, sub: str):
        if not MONTH.match(month or ""):
            raise Refusal("not a month")
        intake = data.intake(month)
        subs = [s for s, _items in intake]
        if not subs:
            raise Refusal("nothing has been sent for {}".format(month))
        return intake, (sub if sub in subs else subs[-1])

    @app.get("/input/{month}")
    def input_month(request: Request, month: str, sub: str = "",
                    p=Depends(person)):
        intake, sub = _sent(month, sub)
        return page(request, "month.html", p, "input", month=month,
                    intake=intake, commits=data.commits(month), sub=sub,
                    trip=data.journeys([month])[month])

    @app.get("/input/{month}/check")
    def input_check(request: Request, month: str, sub: str = "",
                    p=Depends(person)):
        _intake, sub = _sent(month, sub)
        return templates.TemplateResponse(request, "check_fragment.html", {
            "check": data.check_sent(month, sub)})

    def _intake_key(key: str) -> str:
        base = data.intake_base() + "/"
        if not key.startswith(base) or ".." in key:
            raise auth.Refused("not a file you can open here")
        return key

    @app.get("/view")
    def view(request: Request, key: str, p=Depends(person)):
        key = _intake_key(key)
        raw = data.store.read_bytes(key)
        name = key.rsplit("/", 1)[-1]
        return templates.TemplateResponse(request, "portal/view.html", {
            "key": key, "name": name, "pv": preview(name, raw),
            "size_bytes": len(raw)})

    @app.get("/file")
    def file(key: str, download: int = 0, p=Depends(person)):
        key = _intake_key(key)
        return file_response(key.rsplit("/", 1)[-1],
                             data.store.read_bytes(key), bool(download))

    # ─────────────────────────── packages ──────────────────────────────────

    @app.get("/packages")
    def packages(request: Request, month: str = "", p=Depends(person)):
        months = list(reversed(data.intake_months()))
        month = month if month in months else (months[0] if months else "")
        return page(request, "packages.html", p, "packages", month=month,
                    months=months, lots=data.lots(month) if month else [],
                    requests=data.package_requests(),
                    shipments=data.shipments())

    @app.post("/api/packages")
    async def ask(request: Request, p=Depends(person)):
        b = await request.json()
        if not MONTH.match(str(b.get("month", ""))):
            raise Refusal("choose a month")
        req = data.request_packages(p.email, b["month"], b.get("lots") or [])
        return {"message": "Making {} package(s)".format(len(req["lots"])),
                "id": req["id"]}

    @app.post("/api/shipments/package")
    async def ship_packages(request: Request, p=Depends(person)):
        reqs = data.package_shipments(p.email, (await request.json()).get(
            "lots") or [])
        n = sum(len(r["lots"]) for r in reqs)
        return {"message": "Making {} package(s)".format(n),
                "ids": [r["id"] for r in reqs]}

    @app.get("/packages/earlier/{lot}")
    def earlier(lot: str, p=Depends(person)):
        key = data.earlier_package(lot)
        return file_response("lot-{}.geojson".format(lot),
                             data.store.read_bytes(key), True)

    @app.get("/api/packages")
    def requests(p=Depends(person)):
        return {"requests": data.package_requests(limit=20)}

    @app.get("/packages/{rid}/{lot}")
    def package_file(rid: str, lot: str, p=Depends(person)):
        req, key = data.package_file(rid, lot)
        if not req:
            raise Refusal("no such request")
        return file_response("lot-{}.geojson".format(lot),
                             data.store.read_bytes(key), True)

    return app
