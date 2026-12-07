"""The console and the portal, offline: a folder for the bucket, a fake job
starter, fake sign-in verifiers and a fake drop check."""

import json
import os

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from harp.web import auth, settings  # noqa: E402
from harp.web.console import create_app as console_app  # noqa: E402
from harp.web.data import Data, Refusal, month_add, safe_name  # noqa: E402
from harp.web.jobs import FakeJobs, JobError, check_args  # noqa: E402
from harp.web.portal import create_app as portal_app  # noqa: E402
from harp.web.store import DirStore, StoreError, safe_key  # noqa: E402

H = {"X-HARP": "1"}
ADMIN, VIEWER, CLIENT = ("michael.sample@ngis.ie", "someone@ngis.com.au",
                         "honey@harmacpacific.com")

RAW = {"cloud": {
    "client": "Harmac Pacific", "environment": "DEV project",
    "export_from": "2026-01",
    "console": {"admins": [ADMIN], "viewer_domains": ["ngis.ie",
                                                       "ngis.com.au"]},
    "portal": {"allowed_domains": ["harmacpacific.com"],
               "support_email": ADMIN,
               "identity_project": "ngis-harmac-tms-dev-uswe1",
               "providers": ["google.com", "password"],
               "tracemark_url": "https://harmac-dev.tracemark.com"},
    "targets": {"harmac-dev": {"label": "DEV"},
                "harmac-tst": {"label": "TEST"},
                "harmac-tm-prd": {"label": "PRD", "access": False}}}}


def put(root, key, data):
    p = os.path.join(root, *key.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as fh:
        fh.write(data.encode() if isinstance(data, str) else data)


GEOJSON = json.dumps({"type": "FeatureCollection", "features": [
    {"type": "Feature", "properties": {"layer": "harvest"},
     "geometry": {"type": "Point", "coordinates": [-124, 49]}}]})


@pytest.fixture
def bucket(tmp_path):
    root = str(tmp_path / "bucket")
    import pandas as pd
    xlsx = tmp_path / "lots.xlsx"
    pd.DataFrame({"Lot ID": ["A1", "A2"], "DFIR": [0.5, 0.6]}).to_excel(
        xlsx, index=False)
    put(root, "state/data/intake/monthly/2026-10/2026-10-001/lots.xlsx",
        xlsx.read_bytes())
    put(root, "state/data/intake/monthly/2026-10/2026-10-001/deliv.csv",
        "a,b\n1,2\n")
    run = "state/data/outbox/2026-10_run-20261101-100000/"
    put(root, run + "status.json", json.dumps({
        "month": "2026-10", "state": "done", "message": "finished",
        "library_state": "pending", "month_features": 12,
        "stages": {"detect": {"state": "done", "note": "", "at": ""}}}))
    put(root, run + "run.log", "all good\n")
    put(root, run + "harvest-2026-10.geojson", GEOJSON)
    put(root, "state/harp-library/pending/2026-10/harvest-2026-10.geojson",
        GEOJSON)
    put(root, "state/harp-library/pending/2026-10/manifest.json",
        json.dumps({"features": 12}))
    put(root, "state/harp-library/2026-09/harvest-2026-09.geojson", GEOJSON)
    put(root, "state/harp-quarantine/2026-08_run-1/harvest-2026-08.geojson",
        GEOJSON)
    put(root, "live/exec-1/meta.json", json.dumps(
        {"args": ["pipeline", "2026-10"], "who": ADMIN, "state": "finished",
         "exit": 0, "started": "2026-11-01T10:00:00Z"}))
    put(root, "live/exec-1/log.txt", "line 1\nline 2\n")
    return root


def fake_check(light="ready", month_red=False):
    def check(folder):
        names = sorted(os.listdir(folder))
        return {"readiness": light, "verdict": "checked {}".format(
                    len(names)),
                "month_check": {"state": "red" if month_red else "green",
                                "note": "files are for 2026-09"},
                "categories": [{"key": "lot_list", "label": "Lot list",
                                "state": "green", "count": 1, "rows": 2,
                                "note": "", "why": ""}],
                "blockers": [], "findings": [],
                "files": [{"file": n, "state": "green", "label": "Lot list",
                           "rows": 2} for n in names]}
    return check


def lot_reader(path, month):
    return [{"id": "A1", "made": "2026-10-03", "adt": 20.0, "spec": "",
             "customer": ""}]


def advice_reader(path):
    name = os.path.basename(path).lower()
    if "advice" not in name:
        return {}
    lot = name.split()[0].upper()
    return {"lot": lot, "ship_date": "10/20/2026", "voyage_code": "V1",
            "ship_to": "Busan", "admt": 1200.0}


def iap_verifier(token, aud):
    if not token.startswith("ok:"):
        raise ValueError("bad signature")
    return {"iss": auth.IAP_ISSUER, "email": token[3:]}


def fb_verifier(token, aud):
    if not token.startswith("fb:"):
        raise ValueError("bad token")
    email, _, provider = token[3:].partition("|")
    return {"aud": aud, "email": email,
            "firebase": {"sign_in_provider": provider or "google.com"}}


def make(bucket, env=None, light="ready", month_red=False):
    env = dict({"HARP_IAP_AUDIENCE": "/projects/1/aud"}, **(env or {}))
    cfg = settings.from_dict(RAW, "harmac-dev", env=env)
    cfg.store = bucket
    jobs = FakeJobs()
    data = Data(DirStore(bucket), cfg, jobs,
                checker=fake_check(light, month_red), lot_reader=lot_reader,
                advice_reader=advice_reader)
    return cfg, data, jobs


@pytest.fixture
def console(bucket):
    cfg, data, jobs = make(bucket)
    client = TestClient(console_app(cfg, data, verifier=iap_verifier))
    client.headers.update({"x-goog-iap-jwt-assertion": "ok:" + ADMIN})
    return client, data, jobs


@pytest.fixture
def portal(bucket):
    cfg, data, jobs = make(bucket)
    client = TestClient(portal_app(cfg, data, verifier=fb_verifier))
    client.cookies.set(auth.SESSION_COOKIE, "fb:" + CLIENT)
    return client, data, jobs


# ───────────────────────────── the pieces ──────────────────────────────────

def test_keys_that_climb_out_are_refused():
    for bad in ("", "/etc/passwd", "a/../b", "a//b", "./a"):
        with pytest.raises(StoreError):
            safe_key(bad)
    assert safe_key("state/data/x.json") == "state/data/x.json"


def test_upload_names_are_checked():
    assert safe_name("C:\\Users\\h\\Lot List Oct.xlsx") == "Lot List Oct.xlsx"
    for bad in ("run.exe", ".hidden.xlsx", "", "script.js"):
        with pytest.raises(Refusal):
            safe_name(bad)


def test_job_arguments_are_checked():
    assert check_args(["harp", "lot", "--lot", "A1,A2"])
    with pytest.raises(JobError):
        check_args(["harp", "run; rm -rf /"])
    with pytest.raises(JobError):
        check_args(["a b"])


def test_month_arithmetic():
    assert month_add("2026-11", 1) == "2026-12"
    assert month_add("2026-12", 1) == "2027-01"
    assert month_add("2026-01", -2) == "2025-11"


def test_local_user_is_ignored_on_cloud_run():
    cfg = settings.from_dict(RAW, env={"K_SERVICE": "harp-console",
                                       "HARP_WEB_LOCAL_USER": ADMIN})
    assert cfg.local_user == "" and cfg.on_cloud_run
    with pytest.raises(auth.Refused):
        auth.console_person({}, cfg, iap_verifier)


def test_roles():
    cfg = settings.from_dict(RAW, env={})
    assert auth.console_role(ADMIN, cfg) == "admin"
    assert auth.console_role(VIEWER, cfg) == "viewer"
    assert auth.console_role(CLIENT, cfg) == ""
    assert auth.portal_role(CLIENT, cfg) == "client"
    assert auth.portal_role(ADMIN, cfg) == "ngis"
    assert auth.portal_role("x@gmail.com", cfg) == ""


# ───────────────────────────── console ─────────────────────────────────────

def test_console_refuses_without_iap(bucket):
    cfg, data, _ = make(bucket)
    client = TestClient(console_app(cfg, data, verifier=iap_verifier))
    assert client.get("/").status_code == 403
    client.headers["x-goog-iap-jwt-assertion"] = "forged"
    assert client.get("/").status_code == 403
    client.headers["x-goog-iap-jwt-assertion"] = "ok:stranger@gmail.com"
    assert client.get("/").status_code == 403
    assert client.get("/health").status_code == 200


def test_console_pages_render(console):
    client, data, _ = console
    pages = ["/", "/months", "/months/2026-10", "/months/2026-11", "/runs",
             "/runs/2026-10_run-20261101-100000", "/live/exec-1",
             "/live/not-started", "/library", "/data",
             "/data?prefix=state/data/outbox", "/packages",
             "/packages?month=2026-10", "/activity", "/settings", "/command",
             "/view?key=state/data/intake/monthly/2026-10/2026-10-001/"
             "lots.xlsx",
             "/view?key=state/data/intake/monthly/2026-10/2026-10-001/"
             "deliv.csv",
             "/view?key=state/harp-library/2026-09/harvest-2026-09.geojson",
             "/edit?key=state/data/outbox/2026-10_run-20261101-100000/"
             "run.log"]
    for url in pages:
        r = client.get(url)
        assert r.status_code == 200, (url, r.text[:300])
    assert "A1" in client.get("/packages?month=2026-10").text
    assert "harvest-2026-10.geojson" in client.get(
        "/runs/2026-10_run-20261101-100000").text


def test_viewer_sees_but_cannot_change(console):
    client, _, jobs = console
    client.headers["x-goog-iap-jwt-assertion"] = "ok:" + VIEWER
    assert client.get("/settings").status_code == 200
    r = client.post("/api/approve", json={"month": "2026-10"}, headers=H)
    assert r.status_code == 403 and not jobs.started


def test_changes_need_the_header(console):
    client, _, jobs = console
    r = client.post("/api/approve", json={"month": "2026-10"})
    assert r.status_code == 403 and not jobs.started


def test_approve_and_rerun_start_jobs(console):
    client, data, jobs = console
    r = client.post("/api/approve", json={"month": "2026-10"}, headers=H)
    assert r.status_code == 200 and r.json()["go"] == "/live/local-1"
    assert jobs.started[0][:7] == ["harp", "--config", "harmac-dev",
                                   "library", "promote", "--month", "2026-10"]
    # and harp itself accepts it, as the job will run it
    from harp import cloudrun
    from harp.cli import build_parser
    cmd = cloudrun.command_for(jobs.started[0])
    build_parser().parse_args(cmd[cmd.index("harp.cli") + 1:])
    client.post("/api/rerun", json={"month": "2026-10"}, headers=H)
    assert jobs.started[1][:3] == ["pipeline", "2026-10", "2026-10-001"]
    assert any(a["action"] == "approve started" for a in data.activity())


def test_load_respects_access(console):
    client, _, jobs = console
    r = client.post("/api/load", json={"target": "harmac-tm-prd"}, headers=H)
    assert r.status_code == 400 and not jobs.started
    client.post("/api/load", json={"target": "harmac-tst", "plan": True,
                                   "to": "2026-10"}, headers=H)
    assert jobs.started[0] == ["load", "harmac-tst", "--by", ADMIN, "--to",
                               "2026-10", "--plan"]


def test_command_runs_only_job_commands(console):
    client, _, jobs = console
    assert client.post("/api/command", json={"line": "bash -c x"},
                       headers=H).status_code == 400
    client.post("/api/command", json={"line": "tracemark plan --config "
                                      "harmac-dev"}, headers=H)
    assert jobs.started == [["tracemark", "plan", "--config", "harmac-dev"]]


def test_settings_are_checked(console):
    client, data, _ = console
    r = client.post("/api/settings", json={"auto_load": True}, headers=H)
    assert r.status_code == 400
    r = client.post("/api/settings", json={"auto_load": True,
                                           "load_target": "harmac-tm-prd"},
                    headers=H)
    assert r.status_code == 400
    r = client.post("/api/settings", json={"auto_approve": True,
                                           "auto_load": True,
                                           "load_target": "harmac-tst"},
                    headers=H)
    assert r.status_code == 200
    s = data.settings()
    assert s["auto_approve"] and s["load_target"] == "harmac-tst"
    assert s["updated_by"] == ADMIN


def test_data_browser_edits_and_lock(console, bucket):
    client, data, _ = console
    key = "state/data/notes.txt"
    assert client.post("/api/data/save", json={"key": key, "text": "hi"},
                       headers=H).status_code == 200
    assert data.store.read_text(key) == "hi"
    assert client.post("/api/data/move", json={"src": key, "dst":
                       "state/data/notes2.txt"}, headers=H).status_code == 200
    assert not data.store.exists(key)
    put(bucket, "state.lock", json.dumps({"execution": "exec-9"}))
    r = client.post("/api/data/delete", json={"key": "state/data/notes2.txt"},
                    headers=H)
    assert r.status_code == 400 and "run holds" in r.json()["error"]
    # outside the state, writes still work while a run holds it
    assert client.post("/api/data/save", json={"key": "portal/x.txt",
                       "text": "y"}, headers=H).status_code == 200
    assert "exec-9" in client.get("/").text
    client.post("/api/lock/clear", json={}, headers=H)
    assert not data.lock_holder()
    assert client.post("/api/data/delete", json={"key":
                       "state/data/notes2.txt"}, headers=H).status_code == 200


def test_data_upload(console):
    client, data, _ = console
    r = client.post("/api/data/upload", data={"prefix": "state/data/x"},
                    files=[("files", ("a.txt", b"hello"))], headers=H)
    assert r.status_code == 200
    assert data.store.read_text("state/data/x/a.txt") == "hello"


# ───────────────────────────── drafts and commits ──────────────────────────

def test_next_month_follows_the_intake(console):
    _, data, _ = console
    assert data.next_month() == "2026-11"


def test_upload_check_commit(portal):
    client, data, jobs = portal
    r = client.post("/api/draft/2026-11/upload", headers=H, files=[
        ("files", ("Lot List Nov.xlsx", b"x" * 10)),
        ("files", ("deliveries.csv", b"y" * 10))])
    assert r.status_code == 200, r.text
    page = client.get("/").text
    assert "Lot List Nov.xlsx" in page and "Everything expected" in page
    r = client.post("/api/draft/2026-11/commit", json={"typed": "2026-1"},
                    headers=H)
    assert r.status_code == 400 and not jobs.started
    r = client.post("/api/draft/2026-11/commit", json={"typed": "2026-11"},
                    headers=H)
    assert r.status_code == 200, r.text
    assert data.submissions("2026-11") == ["2026-11-001"]
    assert data.store.exists(
        "state/data/intake/monthly/2026-11/2026-11-001/deliveries.csv")
    assert jobs.started == [["pipeline", "2026-11", "2026-11-001", "--by",
                             CLIENT, "--config", "harmac-dev"]]
    assert data.draft_files("2026-11") == []
    rec = data.commits("2026-11")[0]
    assert rec["by"] == CLIENT and rec["execution"] == "local-1"
    # a correction is the next submission, never an overwrite
    client.post("/api/draft/2026-11/upload", headers=H,
                files=[("files", ("extra.pdf", b"z"))])
    client.post("/api/draft/2026-11/commit", json={"typed": "2026-11"},
                headers=H)
    assert data.submissions("2026-11") == ["2026-11-001", "2026-11-002"]


def test_red_draft_cannot_be_committed(bucket):
    cfg, data, jobs = make(bucket, light="not ready")
    data.add_draft_file(CLIENT, "2026-11", "a.xlsx", b"1")
    assert data.check_draft("2026-11")["light"] == "red"
    with pytest.raises(Refusal):
        data.commit(CLIENT, "2026-11", "2026-11")
    assert not jobs.started


def test_files_for_another_month_are_red(bucket):
    cfg, data, _ = make(bucket, month_red=True)
    data.add_draft_file(CLIENT, "2026-11", "a.xlsx", b"1")
    check = data.check_draft("2026-11")
    assert check["light"] == "red" and not check["can_commit"]


def test_a_file_already_sent_is_flagged(bucket):
    cfg, data, _ = make(bucket)
    data.add_draft_file(CLIENT, "2026-11", "again.csv", b"a,b\n1,2\n")
    check = data.check_draft("2026-11")
    assert check["light"] == "amber" and check["can_commit"]
    assert "already sent" in check["flags"][0]["why"]


def test_check_is_kept_until_the_files_change(bucket):
    cfg, data, _ = make(bucket)
    calls = []
    inner = data._checker
    data._checker = lambda f: calls.append(1) or inner(f)
    data.add_draft_file(CLIENT, "2026-11", "a.xlsx", b"1")
    data.check_draft("2026-11")
    data.check_draft("2026-11")
    assert len(calls) == 1
    data.add_draft_file(CLIENT, "2026-11", "b.xlsx", b"2")
    data.check_draft("2026-11")
    assert len(calls) == 2


def test_portal_months_are_limited(portal):
    client, _, _ = portal
    r = client.post("/api/draft/2027-05/upload", headers=H,
                    files=[("files", ("a.xlsx", b"1"))])
    assert r.status_code == 400


# ───────────────────────────── portal ──────────────────────────────────────

def test_portal_sends_strangers_to_sign_in(bucket):
    cfg, data, _ = make(bucket)
    client = TestClient(portal_app(cfg, data, verifier=fb_verifier),
                        follow_redirects=False)
    r = client.get("/input")
    assert r.status_code == 303 and r.headers["location"].startswith(
        "/signin")
    assert client.get("/signin").status_code == 200
    assert client.post("/api/draft/2026-11/upload", headers=H, files=[
        ("files", ("a.xlsx", b"1"))]).status_code == 401


def test_session_is_verified_and_checked(bucket):
    cfg, data, _ = make(bucket)
    client = TestClient(portal_app(cfg, data, verifier=fb_verifier))
    assert client.post("/session", json={"token": "forged"},
                       headers=H).status_code in (401, 403)
    assert client.post("/session", json={"token": "fb:x@gmail.com"},
                       headers=H).status_code in (401, 403)
    assert client.post("/session", json={
        "token": "fb:{}|github.com".format(CLIENT)},
        headers=H).status_code in (401, 403)
    r = client.post("/session", json={"token": "fb:" + CLIENT}, headers=H)
    assert r.status_code == 200
    assert auth.SESSION_COOKIE in r.cookies
    assert client.get("/input").status_code == 200


def test_portal_pages_render(portal):
    client, _, _ = portal
    for url in ("/", "/?month=2026-10", "/input", "/input/2026-10", "/months", "/packages",
                "/packages?month=2026-10",
                "/view?key=state/data/intake/monthly/2026-10/2026-10-001/"
                "lots.xlsx"):
        r = client.get(url)
        assert r.status_code == 200, (url, r.text[:300])
    assert "harmac-dev.tracemark.com" in client.get("/").text


def test_portal_opens_only_intake_files(portal):
    client, _, _ = portal
    for key in ("config/settings.json", "state/data/outbox/2026-10_run-"
                "20261101-100000/run.log",
                "state/data/intake/monthly/../../../config/settings.json"):
        assert client.get("/file", params={"key": key}).status_code == 403


def test_portal_hides_the_job_log(portal):
    client, _, _ = portal
    doc = client.get("/api/live/exec-1").json()
    assert "log" not in doc and doc["meta"]["exit"] == 0


def test_packages_round_trip(portal):
    client, data, jobs = portal
    r = client.post("/api/packages", json={"month": "2026-10",
                                           "lots": ["A1", "A1", "A2"]},
                    headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert jobs.started == [["package", rid, "--config", "harmac-dev"]]
    req = json.loads(data.store.read_text(
        "portal/requests/{}/request.json".format(rid)))
    assert req["lots"] == ["A1", "A2"] and req["by"] == CLIENT
    data.store.write("portal/requests/{}/lot-A1.geojson".format(rid), GEOJSON)
    data.store.write("portal/requests/{}/result.json".format(rid), json.dumps(
        {"state": "done", "lots": {"A1": {"ok": True}}}))
    assert "/packages/{}/A1".format(rid) in client.get("/packages").text
    r = client.get("/packages/{}/A1".format(rid))
    assert r.status_code == 200 and "attachment" in r.headers[
        "content-disposition"]
    assert client.post("/api/packages", json={"month": "2026-10",
                       "lots": ["../x"]}, headers=H).status_code == 400


def test_lot_ids_with_a_space_can_be_packaged(portal):
    # ALB-19 B, COAST-398 A: the portal said "not a lot id" (1 Dec)
    client, data, jobs = portal
    r = client.post("/api/packages", json={"month": "2026-10",
                                           "lots": ["ALB-19 B", "K-320"]},
                    headers=H)
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    data.store.write("portal/requests/{}/lot-ALB-19 B.geojson".format(rid),
                     GEOJSON)
    data.store.write("portal/requests/{}/result.json".format(rid), json.dumps(
        {"state": "done", "lots": {"ALB-19 B": {"ok": True}}}))
    assert "/packages/{}/ALB-19%20B".format(rid) in client.get(
        "/packages").text
    assert client.get("/packages/{}/ALB-19%20B".format(rid)).status_code == 200
    for bad in ("ALB-19  B", "x/y", "../x"):
        assert client.post("/api/packages", json={"month": "2026-10",
                           "lots": [bad]}, headers=H).status_code == 400


# ───────────────────────────── the pages' own scripts ──────────────────────

def _scripts(html):
    """Every inline script and on* handler on a page, as the browser runs
    them (attribute values HTML-decoded)."""
    import html as h
    import re
    out = [m.group(1) for m in re.finditer(
        r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S)]
    for m in re.finditer(r'\son\w+="([^"]*)"', html):
        out.append("function _h(event){%s}" % h.unescape(m.group(1)))
    return out


def test_every_page_script_parses(bucket, tmp_path):
    """A script the browser cannot parse fails silently: a button that does
    nothing. Caught on 30 Nov when sign-in did nothing (HTML-escaped JSON in
    a script block)."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    cfg, data, _ = make(bucket)
    cfg.firebase_api_key = 'key"with<odd>&chars'
    data.add_draft_file(CLIENT, "2026-11", "a.xlsx", b"1")
    con = TestClient(console_app(cfg, data, verifier=iap_verifier))
    con.headers["x-goog-iap-jwt-assertion"] = "ok:" + ADMIN
    por = TestClient(portal_app(cfg, data, verifier=fb_verifier))
    por.cookies.set(auth.SESSION_COOKIE, "fb:" + CLIENT)
    pages = [(con, u) for u in (
        "/", "/months", "/months/2026-11", "/runs",
        "/runs/2026-10_run-20261101-100000", "/live/exec-1", "/library",
        "/data?prefix=state/data", "/packages?month=2026-10", "/activity",
        "/settings", "/command",
        "/edit?key=state/data/outbox/2026-10_run-20261101-100000/run.log",
        "/view?key=state/harp-library/2026-09/harvest-2026-09.geojson")]
    pages += [(por, u) for u in ("/signin", "/", "/input", "/input/2026-10",
                                 "/packages?month=2026-10")]
    n = 0
    for client, url in pages:
        r = client.get(url)
        assert r.status_code == 200, url
        for i, js in enumerate(_scripts(r.text)):
            f = tmp_path / "s{}.js".format(n)
            f.write_text(js, encoding="utf-8")
            n += 1
            res = subprocess.run([node, "--check", str(f)],
                                 capture_output=True, text=True)
            assert res.returncode == 0, (url, js[:300], res.stderr[:500])
    assert n > 20


def test_real_iap_verification_with_pem_keys():
    """The real verifier, against IAP's PEM key format, with an ES256 token
    signed here. 30 Nov: the JWK format needed pyjwt, which the image lacks,
    so every console request was refused."""
    import json as _json
    import time as _time
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from google.auth import crypt, jwt as gjwt

    assert auth.IAP_CERTS.endswith("/public_key")
    key = ec.generate_private_key(ec.SECP256R1())
    priv = key.private_bytes(serialization.Encoding.PEM,
                             serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()
    pub = key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    signer = crypt.ES256Signer.from_string(priv, key_id="k1")
    now = int(_time.time())
    token = gjwt.encode(signer, {"iss": auth.IAP_ISSUER, "aud": "/projects/1/aud",
                                 "email": ADMIN, "iat": now, "exp": now + 300})
    token = token.decode() if isinstance(token, bytes) else token

    class Resp:
        status = 200
        data = _json.dumps({"k1": pub}).encode()

    import google.auth.transport.requests as gtr
    orig = gtr.Request.__call__
    gtr.Request.__call__ = lambda self, url, method="GET", **kw: Resp()
    try:
        assert auth.verify_iap(token, "/projects/1/aud") == ADMIN
        with pytest.raises(auth.Refused):
            auth.verify_iap(token, "/projects/2/other")
    finally:
        gtr.Request.__call__ = orig


# ───────────────────────────── readiness, as the portal shows it ───────────

def rich_check(month_red=False):
    """A drop check with a missing category, a short one, an unused file and
    a delivery record."""
    def check(folder):
        names = sorted(os.listdir(folder))
        return {
            "readiness": "not ready" if month_red else "usable",
            "verdict": "x",
            "month_check": {"state": "red" if month_red else "green",
                            "note": "the delivery record is for 2026-10, "
                                    "not 2026-11 - check the month chosen"},
            "categories": [
                {"key": "supply_list", "label": "Supply list",
                 "state": "green", "count": 1, "rows": 9, "note": ""},
                {"key": "timber_marks", "label": "Private timber mark extract",
                 "state": "amber", "count": 0, "note": "not in this drop"},
                {"key": "logs", "label": "Log delivery records",
                 "state": "amber", "count": 1, "note": "only 3 rows"},
            ],
            "blockers": [],
            "findings": [{"file": "FS72.pdf", "note": ""}],
            "files": [{"file": n, "state": "green", "rows": 1,
                       "label": "Chip delivery record" if n == "deliv.xlsx"
                       else "x",
                       "category": "delivery_record" if n == "deliv.xlsx"
                       else "other"} for n in names]}
    return check


def test_readiness_sections(bucket):
    cfg, data, _ = make(bucket)
    data._checker = rich_check()
    data.add_draft_file(CLIENT, "2026-11", "deliv.xlsx", b"d")
    data.add_draft_file(CLIENT, "2026-11", "FS72.pdf", b"p")
    data.add_draft_file(CLIENT, "2026-11", "again.csv", b"a,b\n1,2\n")
    c = data.check_draft("2026-11")
    heads = {s["heading"]: s["items"] for s in c["sections"]}
    assert c["light"] == "amber" and c["can_commit"]
    assert heads["Missing:"] == ["Private timber mark extract"]
    assert heads["Short:"] == ["Log delivery records - only 3 rows"]
    assert heads["Not used:"] == ["FS72.pdf"]
    # one line however many were sent before
    assert heads["Already sent:"] == ["1 file already sent in 2026-10/2026-10-001"]
    assert c["marks"]["again.csv"]["state"] == "amber"
    assert "not used" in c["marks"]["FS72.pdf"]["why"]
    assert "could not" not in json.dumps(c)


def test_wrong_month_marks_the_file_that_carries_the_dates(bucket):
    cfg, data, _ = make(bucket)
    data._checker = rich_check(month_red=True)
    data.add_draft_file(CLIENT, "2026-11", "deliv.xlsx", b"d")
    data.add_draft_file(CLIENT, "2026-11", "lots.xlsx", b"l")
    c = data.check_draft("2026-11")
    assert c["light"] == "red" and not c["can_commit"]
    assert c["sections"][0]["heading"] == "Wrong month:"
    assert c["marks"]["deliv.xlsx"]["state"] == "red"
    assert "lots.xlsx" not in c["marks"]


def test_an_old_saved_check_is_redone(bucket):
    cfg, data, _ = make(bucket)
    data.add_draft_file(CLIENT, "2026-11", "a.xlsx", b"1")
    first = data.check_draft("2026-11")
    old = dict(first, signature=first["signature"][1:])   # as 0.70.2 saved it
    old.pop("sections")
    data.store.write("portal/drafts/2026-11/check.json", json.dumps(old))
    assert "sections" in data.check_draft("2026-11")


def test_readiness_page_layout(portal):
    client, data, _ = portal
    data._checker = rich_check()
    data.add_draft_file(CLIENT, "2026-11", "deliv.xlsx", b"d")
    page = client.get("/").text
    # the commit button comes before the light, at the top of the panel
    assert page.index('id="commitbtn"') < page.index('id="readybox"')
    assert "Missing:" in page and "– Private timber mark extract" in page
    assert "draftBusy" in page


def test_the_whole_log_downloads(console):
    client, data, _ = console
    lines = "\n".join("line {}".format(i) for i in range(1000))
    data.store.write("live/exec-1/log.txt", lines)
    r = client.get("/live/exec-1/log.txt")
    assert r.status_code == 200 and "attachment" in r.headers[
        "content-disposition"]
    assert r.text.count("\n") == 999
    assert "Copy" in client.get("/live/exec-1").text


def test_a_rerun_from_the_console_shows_in_the_portal(portal, bucket):
    client, data, jobs = portal
    data.add_draft_file(CLIENT, "2026-11", "a.xlsx", b"1")
    rec = data.commit(CLIENT, "2026-11", "2026-11")
    assert rec["execution"] == "local-1"
    put(bucket, "live/local-1/meta.json", json.dumps(
        {"state": "finished", "exit": 2}))
    eid = data.rerun(ADMIN, "2026-11", "2026-11-001")
    after = data.commits("2026-11")[0]
    assert after["execution"] == eid == "local-2"
    assert after["executions"] == ["local-1", "local-2"]
    assert after["rerun_by"] == ADMIN
    assert "/api/live/local-2" in client.get("/?month=2026-11").text


def test_an_expired_sign_in_goes_back_through_sign_in(bucket):
    """30 Nov: a portal tab left over an hour said "No access: Token
    expired". It now goes to /signin, which renews the token by itself."""
    cfg, data, _ = make(bucket)

    def expired(token, aud):
        raise ValueError("Token expired, 1796074167 < 1796074438")
    client = TestClient(portal_app(cfg, data, verifier=expired),
                        follow_redirects=False)
    client.cookies.set(auth.SESSION_COOKIE, "old-token")
    r = client.get("/input?x=1")
    assert r.status_code == 303
    assert r.headers["location"] == "/signin?next=/input?x=1"
    # an API call still gets a plain refusal, for the page's own code
    assert client.post("/api/draft/2026-11/remove", json={"name": "a.xlsx"},
                       headers=H).status_code == 401
    assert "onAuthStateChanged" in client.get("/signin").text


def test_someone_not_on_the_list_still_sees_no_access(bucket):
    cfg, data, _ = make(bucket)
    client = TestClient(portal_app(cfg, data, verifier=fb_verifier),
                        follow_redirects=False)
    client.cookies.set(auth.SESSION_COOKIE, "fb:stranger@gmail.com")
    r = client.get("/input")
    assert r.status_code == 403 and "does not have access" in r.text


def test_a_lot_made_over_several_days_is_listed_once():
    from harp.web.data import group_lots
    rows = [{"id": "ALB-18", "made": d, "adt": 123.0, "spec": "M10C FB",
             "customer": ""} for d in ("2026-09-03", "2026-09-04",
                                       "2026-09-05")]
    rows.append({"id": "ID-93", "made": "2026-09-01", "adt": 729.9,
                 "spec": "M10 FB", "customer": ""})
    out = group_lots(rows)
    assert [r["id"] for r in out] == ["ID-93", "ALB-18"]
    alb = out[1]
    assert alb["adt"] == 369.0 and alb["runs"] == 3
    assert alb["made"] == "2026-09-03 to 09-05"



# ───────────────────────────── shipments ───────────────────────────────────

def test_shipments_lead_the_packages_page(portal, bucket):
    client, data, jobs = portal
    put(bucket, "state/data/intake/monthly/2026-10/2026-10-001/"
        "A1 Mill Shipment Advice.pdf", b"%PDF")
    put(bucket, "state/data/intake/monthly/2026-10/2026-10-001/"
        "B9 Mill Shipment Advice.pdf", b"%PDF-b")
    put(bucket, "state/data/intake/monthly/2026-10/2026-10-001/other.pdf",
        b"%PDF-x")
    rows = data.shipments()
    assert {r["lot"] for r in rows} == {"A1", "B9"}
    a1 = next(r for r in rows if r["lot"] == "A1")
    assert a1["month"] == "2026-10" and a1["package"] is None
    b9 = next(r for r in rows if r["lot"] == "B9")
    assert b9["month"] == ""                  # no lot list names it
    page = client.get("/packages").text
    assert "Shipments" in page and "without a package" in page
    assert page.index("Shipments") < page.index("Lots without a shipment")

    r = client.post("/api/shipments/package", json={"lots": ["a1"]},
                    headers=H)
    assert r.status_code == 200, r.text
    assert jobs.started[-1][0] == "package"
    req = data.package_requests()[0]
    assert req["month"] == "2026-10" and req["lots"] == ["A1"]
    # a lot no lot list names is refused, with the way round it
    r = client.post("/api/shipments/package", json={"lots": ["B9"]},
                    headers=H)
    assert r.status_code == 400 and "lots without a shipment" in r.json()[
        "error"]


def test_packages_made_on_the_laptop_count_as_made(portal, bucket):
    client, data, _ = portal
    put(bucket, "state/data/intake/monthly/2026-10/2026-10-001/"
        "A1 Mill Shipment Advice.pdf", b"%PDF")
    put(bucket, "state/data/outbox/lots/A1/lot-A1.geojson", GEOJSON)
    a1 = data.shipments()[0]
    assert a1["package"]["by"] == "earlier"
    assert "/packages/earlier/A1" in client.get("/packages").text
    r = client.get("/packages/earlier/A1")
    assert r.status_code == 200 and "attachment" in r.headers[
        "content-disposition"]
    assert client.get("/packages/earlier/..%2Fx").status_code in (400, 404)


def test_advices_are_read_once(bucket):
    cfg, data, _ = make(bucket)
    calls = []
    data._advice_reader = lambda p: calls.append(p) or advice_reader(p)
    put(bucket, "state/data/intake/monthly/2026-10/2026-10-001/"
        "A1 Mill Shipment Advice.pdf", b"%PDF")
    data.shipments()
    data.shipments()
    assert len(calls) == 1


def test_a_shipped_lot_was_made_no_later_than_it_shipped():
    from harp.web.data import made_in
    # HAN-266: shipped 18 August, named by July's and September's lot lists
    assert made_in(["2026-07", "2026-09"], "2026-08-18") == "2026-07"
    assert made_in(["2026-07", "2026-09"], "") == "2026-09"
    assert made_in(["2026-09"], "2026-08-18") == "2026-09"   # nothing earlier
    assert made_in([], "2026-08-18") == ""


def test_the_customer_is_the_consignee_not_the_seller(portal, bucket):
    client, data, _ = portal
    put(bucket, "state/data/intake/monthly/2026-10/2026-10-001/"
        "A1 Mill Shipment Advice.pdf", b"%PDF")
    data._advice_reader = lambda p: dict(advice_reader(p), customer=
                                         "COASTAL PULP & PAPER LTD.",
                                         ship_to="HANSOL PAPER CO., LTD., 24TH FL")
    row = data.shipments()[0]
    assert row["customer"] == "HANSOL PAPER CO."
    assert row["seller"] == "COASTAL PULP & PAPER LTD."


def test_discard_a_pending_month_never_the_shelf(console, bucket):
    client, data, _ = console
    r = client.post("/api/library/discard", json={"folder": "2026-09",
                    "state": "library"}, headers=H)
    assert r.status_code == 400
    assert data.store.exists("state/harp-library/2026-09/harvest-2026-09.geojson")
    r = client.post("/api/library/discard", json={"folder": "2026-10",
                    "state": "pending"}, headers=H)
    assert r.status_code == 200, r.text
    assert not data.store.list("state/harp-library/pending/2026-10/")
    assert any(a["action"] == "discarded" for a in data.activity())
    r = client.post("/api/library/discard", json={"folder": "2026-08_run-1",
                    "state": "quarantine"}, headers=H)
    assert r.status_code == 200
    assert not data.store.list("state/harp-quarantine/2026-08_run-1/")


def test_discard_waits_for_a_run(console, bucket):
    client, data, _ = console
    put(bucket, "state.lock", json.dumps({"execution": "x"}))
    r = client.post("/api/library/discard", json={"folder": "2026-10",
                    "state": "pending"}, headers=H)
    assert r.status_code == 400 and "run holds" in r.json()["error"]


def test_the_portal_identity_switches_by_config():
    raw = {"cloud": {"portal": {
        "identity": "dev", "allowed_domains": ["harmacpacific.com"],
        "identities": {
            "dev": {"identity_project": "p-dev", "providers": ["google.com"]},
            "prd": {"identity_project": "p-prd",
                    "providers": ["microsoft.com", "google.com"],
                    "microsoft_tenant": "t-1",
                    "tracemark_url": "https://harmac.tracemark.com"}}}}}
    dev = settings.from_dict(raw, env={})
    assert dev.identity_project == "p-dev" and dev.identity == "dev"
    prd = settings.from_dict(raw, env={"HARP_PORTAL_IDENTITY": "prd"})
    assert prd.identity_project == "p-prd"
    assert prd.providers[0] == "microsoft.com" and prd.microsoft_tenant == "t-1"
    assert prd.portal_domains == ["harmacpacific.com"]
    with pytest.raises(ValueError):
        settings.from_dict(raw, env={"HARP_PORTAL_IDENTITY": "qa"})


def test_the_real_dev_config_signs_in_against_dev():
    cfg = settings.load("harmac-dev")
    assert cfg.identity == "dev"
    assert cfg.identity_project == "ngis-harmac-tms-dev-uswe1"


def test_a_sent_month_shows_its_files_and_their_check(portal, console):
    """1 Dec: Input data opens a month and shows the check its files had
    when they were uploaded, worked out again on the files as sent."""
    client, data, _ = portal
    check = data.check_sent("2026-10", "2026-10-001")
    assert check["sent"] and not check["can_commit"]
    assert not any(s["heading"] == "Already sent:" for s in check["sections"])
    # kept, and read back rather than worked out again
    assert data.store.exists("portal/checks/2026-10/2026-10-001.json")
    assert data.check_sent("2026-10", "2026-10-001")["checked"] == \
        check["checked"]
    page = client.get("/input/2026-10")
    assert page.status_code == 200 and "lots.xlsx" in page.text
    frag = client.get("/input/2026-10/check?sub=2026-10-001")
    assert frag.status_code == 200 and "light" in frag.text
    assert client.get("/input/2026-13").status_code in (400, 404)
    assert client.get("/months", follow_redirects=False).headers[
        "location"] == "/input"
    con, _, _ = console
    assert con.get("/months/2026-10").status_code == 200
    assert con.get("/months/2026-10/check?sub=2026-10-001").status_code == 200
    with pytest.raises(Refusal):
        data.check_sent("2026-10", "2026-10-099")


def test_a_draft_says_who_added_what_and_can_be_cleared(portal):
    """1 Dec: Harmac can see the draft is kept, who added each file, and
    clear it to start again; nothing already sent is touched."""
    client, data, _ = portal
    month = data.next_month()
    r = client.post("/api/draft/{}/upload".format(month), headers=H,
                    files=[("files", ("a.xlsx", b"1")),
                           ("files", ("b.csv", b"x,y\n1,2\n"))])
    assert r.status_code == 200
    meta = data.draft_meta(month)
    assert set(meta) == {"a.xlsx", "b.csv"} and meta["a.xlsx"]["by"] == CLIENT
    page = client.get("/?month=" + month).text
    assert "Draft, saved" in page and "Clear draft" in page
    assert "by " + CLIENT in page
    client.post("/api/draft/{}/remove".format(month), headers=H,
                json={"name": "b.csv"})
    assert set(data.draft_meta(month)) == {"a.xlsx"}
    sent_before = [i.key for _s, items in data.intake("2026-10") for i in items]
    r = client.post("/api/draft/{}/clear".format(month), headers=H, json={})
    assert r.status_code == 200 and "1 file" in r.json()["message"]
    assert data.draft_files(month) == [] and data.draft_meta(month) == {}
    assert [i.key for _s, items in data.intake("2026-10")
            for i in items] == sent_before
    assert client.post("/api/draft/{}/clear".format(month), headers=H,
                       json={}).status_code == 400
    assert any(a.get("what") == "draft cleared" or "draft cleared" in str(a)
               for a in data.activity(20))


def test_another_open_draft_is_pointed_out(portal):
    client, data, _ = portal
    nxt = data.next_month()
    from harp.web.data import month_add
    prev = month_add(nxt, -1)
    data.add_draft_file(CLIENT, prev, "a.xlsx", b"1")
    page = client.get("/?month=" + nxt).text
    assert "draft in progress" in page


def test_a_month_shows_how_far_it_has_got(portal):
    """1 Dec: after sending, Harmac sees each month's journey - sent,
    processed, approved, in TraceMark - not just "processing"."""
    client, data, _ = portal
    j = data.journeys(["2026-10"])["2026-10"]
    labels = [s["label"] for s in j["steps"]]
    assert labels == ["Sent", "Processed", "Approved", "In TraceMark"]
    states = {s["label"]: s["state"] for s in j["steps"]}
    # the fixture: a finished run, and the month waiting in pending
    assert states["Processed"] == "done"
    assert states["Approved"] == "now"
    assert states["In TraceMark"] == "todo"
    # a ledger naming October's batches puts it in TraceMark
    import json as _j
    data.store.write("state/data/tracemark/ledger-ngis-harmac-tms-dev-uswe1-"
                     "tracemark_integration.json", _j.dumps({
                         "target": "x", "tables": {"production_batch": {
                             "|HAN-267:2026-10": {"sent_at":
                                                  "2026-11-02T10:00:00Z"}}}})
                     .encode())
    j = data.journeys(["2026-10"])["2026-10"]
    last = j["steps"][-1]
    assert last["state"] == "done" and "DEV" in last["note"]
    assert "Where it is" in client.get("/input").text
    assert "In TraceMark" in client.get("/input/2026-10").text


# ───────────────────────────── late files ──────────────────────────────────

def test_late_files_are_held_for_an_admin(bucket):
    cfg, data, jobs = make(bucket)
    portal_c = TestClient(portal_app(cfg, data, verifier=fb_verifier))
    portal_c.cookies.set(auth.SESSION_COOKIE, "fb:" + CLIENT)
    console_c = TestClient(console_app(cfg, data, verifier=iap_verifier))
    console_c.headers.update({"x-goog-iap-jwt-assertion": "ok:" + ADMIN})

    data.add_draft_file(CLIENT, "2026-11", "Lot List Nov.xlsx", b"1")
    data.commit(CLIENT, "2026-11", "2026-11")
    assert len(jobs.started) == 1                 # the first send runs
    assert not data.flags()

    portal_c.post("/api/draft/2026-11/upload", headers=H,
                  files=[("files", ("HAN-270 Shipment Advice.pdf", b"z"))])
    r = portal_c.post("/api/draft/2026-11/commit",
                      json={"typed": "2026-11"}, headers=H)
    assert r.status_code == 200, r.text
    assert "review by NGIS" in r.json()["message"]
    assert len(jobs.started) == 1                 # nothing ran
    assert data.submissions("2026-11") == ["2026-11-001", "2026-11-002"]
    rec = data.commits("2026-11")[-1]
    assert rec["late"] and not rec["execution"]
    assert "review by NGIS" in portal_c.get("/?month=2026-11").text

    flags = data.flags()
    assert [f["submission"] for f in flags] == ["2026-11-002"]
    page = console_c.get("/runs").text
    assert "Files arrived for a past month" in page
    home = console_c.get("/").text
    assert "Late files: November 2026" in home

    r = console_c.post("/api/rerun", json={"month": "2026-11",
                                           "submission": "all"}, headers=H)
    assert r.status_code == 200, r.text
    assert jobs.started[-1][:3] == ["pipeline", "2026-11", "all"]
    assert data.commits("2026-11")[-1]["execution"]   # the send follows it

    r = console_c.post("/api/flags/close", json={
        "month": "2026-11", "submission": "2026-11-002", "note": "rerun"},
        headers=H)
    assert r.status_code == 200, r.text
    assert not data.flags()
    assert "Files arrived for a past month" not in console_c.get("/runs").text


def test_late_advice_sorts_files_by_what_they_need():
    from harp.web.data import late_advice
    out = late_advice([
        {"file": "a.pdf", "category": "advices"},
        {"file": "SOURCE.xlsx", "category": "supply_list"},
        {"file": "lots.xlsx", "category": "lot_list"},
        {"file": "odd.txt", "category": ""}])
    assert list(out) == ["rerun", "lots", "package", "look"]
    assert out["package"]["files"] == ["a.pdf"]
    assert "No rerun" in out["package"]["action"]


def test_times_are_shown_in_vancouver_time():
    from harp.web.common import when
    shown = when("2026-07-07T15:00:00Z")
    assert shown.startswith("07 Jul 2026 08:00") and "UTC" not in shown


def test_the_prd_config_signs_in_against_tracemark_prd():
    import yaml
    from harp.web.settings import from_dict
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "harp", "configs", "harmac-tm-prd.yaml")
    with open(path, encoding="utf-8") as fh:
        cfg = from_dict(yaml.safe_load(fh), "harmac-tm-prd", env={})
    assert cfg.identity == "prd"
    assert cfg.identity_project == "ngis-harmac-tms-prd-uswe1"
    assert "microsoft.com" in cfg.providers
    assert [t.config for t in cfg.targets] == ["harmac-tm-prd"]
    assert cfg.target("harmac-tm-prd").access


def test_an_oidc_provider_gets_its_own_button(bucket):
    cfg, data, _ = make(bucket)
    cfg.providers = ["oidc.harmac-entra", "google.com"]
    cfg.provider_labels = {"oidc.harmac-entra": "Harmac (Microsoft)"}
    cfg.firebase_api_key, cfg.identity_project = "k", "p"
    client = TestClient(portal_app(cfg, data, verifier=fb_verifier))
    page = client.get("/signin").text
    assert "Sign in with Harmac (Microsoft)" in page
    assert "OAuthProvider(kind)" in page
