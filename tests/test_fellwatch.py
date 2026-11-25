"""Fellwatch as the detection service, legacy kept beside it (0.66.0).

No network: the HTTP session is replaced with a script of answers, so these
check what HARP sends and how it reads what comes back.
"""

import json
import os
import types

import pytest

from harp import detection_api as da

FW = da.SERVICES["fellwatch"]["base"]
KEY = "fw_test0000_notarealkey"

CSV = (
    "geo,date,area_ha,feature_type,run_id,aoi_ids\n"
    '"POLYGON ((-124 49, -124 49.01, -123.99 49.01, -123.99 49, -124 49))",'
    "2026-10-12T00:00:00Z,61.2,polygon,2026-11-01-a,1\n"
    '"POINT (-124.5 49.5)",2026-09-03T00:00:00Z,2.1,point,2026-11-01-a,1\n'
)


def _cfg(**det):
    return types.SimpleNamespace(sources={"detection": dict(det)})


class _Resp:
    def __init__(self, code=200, body=None, content=b"", headers=None):
        self.status_code = code
        self._body = body
        self.content = content or (json.dumps(body).encode()
                                   if body is not None else b"")
        self.text = self.content.decode("utf-8", "replace")
        self.headers = headers or {}

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


class _Script:
    """Answers in order; records every request."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def session(self):
        script = self

        class S:
            headers = {}

            def request(self, method, url, headers=None, **kw):
                script.calls.append({"method": method, "url": url,
                                     "headers": dict(headers or {}),
                                     "data": kw.get("data")})
                return script.answers.pop(0)
        return S()


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(da.time, "sleep", lambda *_a: None)
    monkeypatch.setattr(da, "POLL_SECONDS", 0)


def _union(tmp_path):
    p = tmp_path / "union.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {},
        "geometry": {"type": "Polygon", "coordinates": [
            [[-124, 49], [-124, 50], [-123, 50], [-123, 49], [-124, 49]]]}}]}))
    return str(p)


def _completed(job="job-1", run="2026-11-01-a", **extra):
    body = {"jobId": job, "status": "completed", "runId": run,
            "featureCount": 2,
            "coverage": {"areaKm2": 100.0, "outsidePct": 0.0,
                         "message": None},
            "window": {"start": "2025-11-01", "end": "2026-10-31",
                       "message": None},
            "downloadUrls": [FW + "/upload/download/" + job + "?token=t"]}
    body.update(extra)
    return body


# ─────────────────────────── choosing a service ────────────────────────────

def test_fellwatch_is_the_default_and_needs_its_key(monkeypatch):
    monkeypatch.delenv("FELLWATCH_KEY", raising=False)
    assert da.service_name(_cfg()) == "fellwatch"
    with pytest.raises(da.DetectionError) as e:
        da.endpoint(_cfg())
    assert "FELLWATCH_KEY" in str(e.value)


def test_the_key_comes_from_the_environment_and_is_never_printed(
        monkeypatch):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    ep = da.endpoint(_cfg(service="fellwatch"))
    assert ep.key == KEY and ep.base == FW
    assert KEY not in repr(ep) and KEY not in str(ep)


def test_legacy_needs_no_key(monkeypatch):
    monkeypatch.delenv("FELLWATCH_KEY", raising=False)
    ep = da.endpoint(_cfg(service="legacy"))
    assert ep.name == "legacy" and ep.base == da.LEGACY_BASE
    assert ep.headers() == {}


def test_the_command_line_beats_the_config(monkeypatch):
    monkeypatch.delenv("FELLWATCH_KEY", raising=False)
    assert da.endpoint(_cfg(service="fellwatch"),
                       service="legacy").name == "legacy"


def test_an_unknown_service_is_refused():
    with pytest.raises(da.DetectionError):
        da.endpoint(_cfg(service="fellwach"))


def test_the_key_goes_only_to_fellwatch(monkeypatch):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    ep = da.endpoint(_cfg())
    assert ep.headers(FW + "/upload/process") == {"X-API-Key": KEY}
    assert ep.headers("https://storage.googleapis.com/x?sig=1") == {}


def test_a_pinned_run_comes_from_the_config(monkeypatch):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    assert da.endpoint(_cfg(run_id="2026-10-01-b")).run_id == "2026-10-01-b"


def test_no_key_or_service_url_is_in_any_config():
    root = os.path.dirname(os.path.dirname(os.path.abspath(da.__file__)))
    for name in os.listdir(os.path.join(root, "harp", "configs")):
        src = open(os.path.join(root, "harp", "configs", name),
                   encoding="utf-8").read()
        assert "fw_" not in src.replace("fw_test", ""), name


# ─────────────────────────────── a round trip ───────────────────────────────

def test_a_fellwatch_round_trip(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    script = _Script([
        _Resp(200, _completed()),                     # submit
        _Resp(200, {"jobId": "job-1", "status": "completed",
                    "downloadUrls": _completed()["downloadUrls"]}),
        _Resp(200, content=CSV.encode()),             # download
    ])
    monkeypatch.setattr(da, "_session", script.session)
    feats, raw, summary = da.run(_union(tmp_path), "2026-08-01",
                                 "2026-10-31", str(tmp_path),
                                 log=lambda *_a: None,
                                 service=da.endpoint(_cfg()))
    # every call carried the key
    assert all(c["headers"].get("X-API-Key") == KEY for c in script.calls)
    assert script.calls[0]["data"]["format"] == "csv"
    assert "runId" not in script.calls[0]["data"]
    # WKT read, both kinds kept, the layer build recorded under its own name
    assert len(feats) == 2
    assert {f["geometry"]["type"] for f in feats} == {"Polygon", "Point"}
    assert all(f["properties"]["detection_run_id"] == "2026-11-01-a"
               for f in feats)
    assert "run_id" not in feats[0]["properties"]
    assert summary["service"] == "fellwatch"
    assert summary["run_id"] == "2026-11-01-a"
    assert summary["window_held"]["start"] == "2025-11-01"
    prov = da.provenance(summary)
    assert prov["detection_service"] == "fellwatch"
    assert prov["detection_run_id"] == "2026-11-01-a"
    assert "fellwatch" in os.path.basename(raw)


def test_the_dates_read_as_dates(tmp_path):
    from harp import detect
    p = tmp_path / "d.csv"
    p.write_text(CSV)
    dets = detect.read_detections(str(p), log=lambda *_a: None)
    assert sorted(str(d["date"]) for d in dets) == ["2026-09-03",
                                                     "2026-10-12"]


def test_a_pinned_run_is_sent(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    script = _Script([_Resp(200, _completed(run="2026-10-01-b")),
                      _Resp(200, _completed(run="2026-10-01-b")),
                      _Resp(200, content=CSV.encode())])
    monkeypatch.setattr(da, "_session", script.session)
    da.run(_union(tmp_path), "2026-01-01", "2026-03-31", str(tmp_path),
           log=lambda *_a: None,
           service=da.endpoint(_cfg(run_id="2026-10-01-b")))
    assert script.calls[0]["data"]["runId"] == "2026-10-01-b"


def test_window_and_coverage_notes_are_kept(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    body = _completed(window={"start": "2025-11-01", "end": "2026-10-31",
                              "message": "2025-09-01 to 2025-10-31 is "
                                         "before the layer"},
                      coverage={"areaKm2": 9.0, "outsidePct": 12.0,
                                "message": "12% of the area is outside"})
    script = _Script([_Resp(200, body), _Resp(200, body),
                      _Resp(200, content=CSV.encode())])
    monkeypatch.setattr(da, "_session", script.session)
    said = []
    _f, _r, summary = da.run(_union(tmp_path), "2025-09-01", "2025-11-30",
                             str(tmp_path), log=said.append,
                             service=da.endpoint(_cfg()))
    assert len(summary["notes"]) == 2
    assert any("NOTE: 12% of the area is outside" in s for s in said)


# ─────────────────────────── the kinds of nothing ──────────────────────────

def test_422_is_outside_not_a_fault(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    script = _Script([_Resp(422, {"error": "dates entirely outside the "
                                           "run's window"})])
    monkeypatch.setattr(da, "_session", script.session)
    with pytest.raises(da.DetectionError) as e:
        da.run(_union(tmp_path), "2024-01-01", "2024-03-31", str(tmp_path),
               log=lambda *_a: None, service=da.endpoint(_cfg()))
    assert e.value.kind == "outside"
    assert "entirely outside the run's window" in str(e.value)


def test_an_empty_file_is_empty_not_outside(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    head = "geo,date,area_ha,feature_type,run_id,aoi_ids\n"
    script = _Script([_Resp(200, _completed()), _Resp(200, _completed()),
                      _Resp(200, content=head.encode())])
    monkeypatch.setattr(da, "_session", script.session)
    with pytest.raises(da.DetectionError) as e:
        da.run(_union(tmp_path), "2026-08-01", "2026-10-31", str(tmp_path),
               log=lambda *_a: None, service=da.endpoint(_cfg()))
    assert e.value.kind == "empty"
    assert "returned nothing" in str(e.value).splitlines()[0]


def test_a_bad_key_says_so(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    script = _Script([_Resp(401, {"error": "unknown key"})])
    monkeypatch.setattr(da, "_session", script.session)
    with pytest.raises(da.DetectionError) as e:
        da.run(_union(tmp_path), "2026-08-01", "2026-10-31", str(tmp_path),
               log=lambda *_a: None, service=da.endpoint(_cfg()))
    assert e.value.kind == "fault" and "FELLWATCH_KEY" in str(e.value)
    assert KEY not in str(e.value)


# ───────────────────────────────── retries ─────────────────────────────────

def test_429_and_5xx_are_retried(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    script = _Script([
        _Resp(429, {"error": "over limit"}, headers={"Retry-After": "5"}),
        _Resp(503, {"error": "no run published yet"}),
        _Resp(200, _completed()),
        _Resp(502, {"error": "bad gateway"}),
        _Resp(200, _completed()),
        _Resp(200, content=CSV.encode()),
    ])
    monkeypatch.setattr(da, "_session", script.session)
    feats, _r, _s = da.run(_union(tmp_path), "2026-08-01", "2026-10-31",
                           str(tmp_path), log=lambda *_a: None,
                           service=da.endpoint(_cfg()))
    assert len(feats) == 2 and len(script.calls) == 6


def test_retries_give_up(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    script = _Script([_Resp(500, {"error": "boom"})
                      for _ in range(len(da.RETRY_WAITS) + 1)])
    monkeypatch.setattr(da, "_session", script.session)
    with pytest.raises(da.DetectionError) as e:
        da.run(_union(tmp_path), "2026-08-01", "2026-10-31", str(tmp_path),
               log=lambda *_a: None, service=da.endpoint(_cfg()))
    assert "HTTP 500" in str(e.value)


# ────────────────────────────────── legacy ─────────────────────────────────

def test_legacy_still_reads_as_before(tmp_path, monkeypatch, quiet):
    monkeypatch.delenv("FELLWATCH_KEY", raising=False)
    legacy_csv = (
        "geo,date,area_ha,feature_type,geo_json_str,sce_id\n"
        '"POINT (-124.5 49.5)",2026-09-03 00:00:00 UTC,2.1,point,'
        '"{""type"": ""Point"", ""coordinates"": [-124.5, 49.5]}",B1\n')
    script = _Script([
        _Resp(200, {"jobId": "j"}),
        _Resp(200, {"status": "completed",
                    "downloadUrls": ["https://storage.googleapis.com/x"]}),
        _Resp(200, content=legacy_csv.encode())])
    monkeypatch.setattr(da, "_session", script.session)
    feats, _r, summary = da.run(_union(tmp_path), "2026-08-01", "2026-10-31",
                                str(tmp_path), log=lambda *_a: None,
                                service=da.endpoint(_cfg(service="legacy")))
    assert all(c["headers"] == {} for c in script.calls)
    assert "format" not in script.calls[0]["data"]
    assert feats[0]["properties"]["sce_batch_id"] == "B1"
    assert "detection_run_id" not in feats[0]["properties"]
    assert summary["service"] == "legacy" and summary["run_id"] == ""


# ──────────────────────────── every caller uses it ─────────────────────────

def test_every_caller_asks_for_the_configured_service():
    """A caller that builds its own URL bypasses the choice and the key."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(da.__file__)))
    for name in ("harp/cli.py", "harp/dates.py", "harp/run.py"):
        src = open(os.path.join(root, name), encoding="utf-8").read()
        assert src.count("detection_api.run(") == src.count(
            "service=detection_api.endpoint(cfg"), name
        assert "DEFAULT_BASE" not in src, name


def test_service_on_the_command_line_reaches_the_config(monkeypatch):
    from harp import cli
    seen = {}

    def fake_detect(cfg, args):
        seen["service"] = da.service_name(cfg)
        return 0

    monkeypatch.setattr(cli, "cmd_detect", fake_detect)
    parser = cli.build_parser()
    for action in parser._subparsers._group_actions[0].choices.values():
        if action.prog.endswith(" detect"):
            action.set_defaults(fn=fake_detect)
    cfgs = os.listdir(os.path.join(os.path.dirname(
        os.path.dirname(os.path.abspath(da.__file__))), "harp", "configs"))
    name = sorted(c for c in cfgs if "dev" in c)[0].rsplit(".", 1)[0]
    monkeypatch.setattr(cli, "build_parser", lambda: parser)
    assert cli.main(["--config", name, "detect", "--month", "2026-10",
                     "--service", "legacy"]) == 0
    assert seen["service"] == "legacy"


# ─────────────────────────────── the comparison ────────────────────────────

def _cmp_module():
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(da.__file__)))
    spec = importlib.util.spec_from_file_location(
        "compare_detections", os.path.join(root, "tools",
                                           "compare_detections.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_identical_returns_compare_as_identical(tmp_path):
    old = tmp_path / "old.csv"
    new = tmp_path / "new.csv"
    old.write_text(CSV)
    new.write_text(CSV)
    r = _cmp_module().compare(str(old), str(new), str(tmp_path / "o"),
                              log=lambda *_a: None)
    assert r["only_old"] == 0 and r["only_new"] == 0
    assert r["dates_identical_pct"] == 100.0


def test_a_missing_block_and_a_moved_date_are_found(tmp_path):
    old = tmp_path / "old.csv"
    new = tmp_path / "new.csv"
    old.write_text(CSV)
    lines = CSV.splitlines()
    new.write_text("\n".join([lines[0],
                              lines[1].replace("2026-10-12", "2026-10-20")])
                   + "\n")
    out = tmp_path / "o"
    r = _cmp_module().compare(str(old), str(new), str(out),
                              log=lambda *_a: None)
    assert r["only_old"] == 1 and r["only_new"] == 0
    shifts = json.load(open(out / "compare-date-shifts.geojson"))
    assert shifts["features"][0]["properties"]["days_apart"] == 8


# ─────────────────────── small blocks (Fellwatch 0.9.1) ────────────────────

def test_small_as_is_sent_when_set(tmp_path, monkeypatch, quiet):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    script = _Script([_Resp(200, _completed()), _Resp(200, _completed()),
                      _Resp(200, content=CSV.encode())])
    monkeypatch.setattr(da, "_session", script.session)
    da.run(_union(tmp_path), "2026-08-01", "2026-10-31", str(tmp_path),
           log=lambda *_a: None,
           service=da.endpoint(_cfg(small_as="point")))
    assert script.calls[0]["data"]["smallAs"] == "point"


def test_small_as_left_blank_takes_fellwatchs_default(monkeypatch):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    assert da.endpoint(_cfg()).small_as == ""


def test_a_wrong_small_as_is_refused_before_sending(monkeypatch):
    monkeypatch.setenv("FELLWATCH_KEY", KEY)
    with pytest.raises(da.DetectionError):
        da.endpoint(_cfg(small_as="circle"))
