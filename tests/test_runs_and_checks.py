"""HARP 0.67.0: picking the right run, progress a person can watch, reading
what TraceMark did with a load, and the drop check as an upload checklist.

No network, no BigQuery: TraceMark's client is replaced with a fake, and
every drop is a folder of real files.
"""

import json
import os
import sys
import time
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from harp import run as run_mod                                  # noqa: E402


def _cfg(tmp_path):
    return types.SimpleNamespace(
        paths=types.SimpleNamespace(outbox=str(tmp_path / "outbox")))


# ───────────────────────────── picking a run ───────────────────────────────

def test_a_run_folder_carries_its_date(tmp_path):
    path = run_mod.run_folder(_cfg(tmp_path), "2026-10", "20261113-095502")
    assert os.path.basename(path) == "2026-10_run-20261113-095502"
    for sub in ("1-resolved", "2-detection", "3-month"):
        assert os.path.isdir(os.path.join(path, sub))


def test_the_latest_run_is_the_one_that_started_last_not_the_last_name(
        tmp_path):
    """The bug: folders named by time alone sort by time of day."""
    out = tmp_path / "outbox"
    early = out / "2026-10_run-140000"     # 12 Nov, 14:00
    later = out / "2026-10_run-095502"     # 13 Nov, 09:55 - sorts first
    for folder, stamp in ((early, "20261112-140000"),
                          (later, "20261113-095502")):
        (folder / "3-month").mkdir(parents=True)
        (folder / "3-month" / "harvest-2026-10.geojson").write_text("{}")
        (folder / "status.json").write_text(json.dumps({"started": stamp}))
    hits = [str(p) for p in out.glob("2026-10_run-*/3-month/*.geojson")]
    assert sorted(hits)[-1].startswith(str(early))          # what it did
    assert run_mod.latest_run(hits).startswith(str(later))  # what it does


def test_a_dated_folder_needs_no_status_file(tmp_path):
    out = tmp_path / "outbox"
    a = out / "2026-10_run-20261112-140000"
    b = out / "2026-10_run-20261113-095502"
    for f in (a, b):
        f.mkdir(parents=True)
    assert run_mod.latest_run([str(a), str(b)]) == str(b)


def test_an_old_folder_falls_back_to_when_its_files_were_written(tmp_path):
    out = tmp_path / "outbox"
    a, b = out / "2026-10_run-210000", out / "2026-10_run-090000"
    for f in (a, b):
        f.mkdir(parents=True)
        (f / "run.log").write_text("x")
    old = time.time() - 86400
    os.utime(a / "run.log", (old, old))
    assert run_mod.latest_run([str(a), str(b)]) == str(b)


def test_without_a_month_the_latest_month_still_wins(tmp_path):
    out = tmp_path / "outbox"
    sep = out / "2026-09_run-20261120-100000"   # run later, earlier month
    octo = out / "2026-10_run-20261113-095502"
    for f in (sep, octo):
        f.mkdir(parents=True)
    assert run_mod.latest_run([str(sep), str(octo)]) == str(octo)


def test_paths_outside_a_run_folder_sort_by_name(tmp_path):
    a = str(tmp_path / "search-areas-20261101-090000.geojson")
    b = str(tmp_path / "search-areas-20261102-090000.geojson")
    assert run_mod.latest_run([b, a]) == b


# ───────────────────────────── progress ────────────────────────────────────

def _status(path):
    with open(os.path.join(path, "status.json"), encoding="utf-8") as fh:
        return json.load(fh)


def test_progress_is_written_as_each_stage_moves(tmp_path):
    folder = tmp_path / "2026-10_run-20261119-100000"
    folder.mkdir()
    st = run_mod.RunStatus()
    st.bind(str(folder), "2026-10", "20261119-100000")
    seen = []
    cb = st.wrap(lambda *a: seen.append(a))
    cb("detect", "running", "08-01 to 10-31")
    doc = _status(folder)
    assert doc["state"] == "running" and doc["stage"] == "detect"
    assert doc["message"] == "asking the detection service: 08-01 to 10-31"
    cb("detect", "done", "2,449")
    assert _status(folder)["stages"]["detect"]["state"] == "done"
    assert seen == [("detect", "running", "08-01 to 10-31"),
                    ("detect", "done", "2,449")]


@pytest.mark.parametrize("result,state", [
    ({"ok": True, "stopped_at": "staged", "library_state": "pending"},
     "done"),
    ({"ok": True, "stopped_at": "staged", "library_state": "quarantine"},
     "needs attention"),
    ({"ok": True, "stopped_at": "detection", "why": "outside coverage"},
     "stopped"),
    ({"ok": False}, "failed"),
])
def test_the_end_of_a_run_is_said_plainly(tmp_path, result, state):
    folder = tmp_path / "r"
    folder.mkdir()
    st = run_mod.RunStatus()
    st.bind(str(folder), "2026-10", "20261119-100000")
    st.finish(result)
    doc = _status(folder)
    assert doc["state"] == state and doc["finished"]


def test_an_exception_still_closes_the_status(tmp_path, monkeypatch):
    cfg = _cfg(tmp_path)

    def broken(cfg, folder, _status=None, **k):
        out = run_mod.run_folder(cfg, "2026-10", "20261119-100000")
        _status.bind(out, "2026-10", "20261119-100000")
        raise ValueError("boom")

    monkeypatch.setattr(run_mod, "_run", broken)
    with pytest.raises(ValueError):
        run_mod.run(cfg, str(tmp_path))
    doc = _status(os.path.join(cfg.paths.outbox,
                               "2026-10_run-20261119-100000"))
    assert doc["state"] == "failed" and "boom" in doc["message"]


# ───────────────────── all geometry goes to the cleaner ────────────────────

def test_registry_geometry_is_no_longer_held_back_from_cleaning():
    from harp import validate
    coll = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": None,
         "properties": {"harp_registry": "FTEN"}},
        {"type": "Feature", "geometry": None, "properties": {}}]}
    findings = [{"error_type": "Required", "feature_id": 0},
                {"error_type": "Recommended", "feature_id": 1}]
    ok, failing = validate.split_failures(coll, findings)
    assert len(failing["features"]) == 1
    assert failing["features"][0]["properties"]["harp_registry"] == "FTEN"
    assert len(ok["features"]) == 1
    assert not hasattr(validate, "REGISTRY_SOURCES")


# ─────────────────── declared plots dated after the lot ────────────────────

def test_a_declared_plot_cut_after_the_lot_is_flagged_not_dropped():
    from datetime import datetime
    from harp import lots
    feats = [
        {"properties": {"harp_tier": "P1d", "HarvestStartDate": "2026-09-08"}},
        {"properties": {"harp_tier": "P1d", "HarvestStartDate": "2026-08-01"}},
        {"properties": {"harp_tier": "P3b", "HarvestStartDate": "2026-09-30"}},
    ]
    n = lots._flag_dated_after(feats, datetime(2026, 8, 21, 18, 0),
                               log=lambda *_a: None)
    assert n == 1 and len(feats) == 3
    assert "2026-09-08" in feats[0]["properties"]["harp_lot_flag"]
    assert "harp_lot_flag" not in feats[1]["properties"]
    assert "harp_lot_flag" not in feats[2]["properties"]


# ──────────────────── what TraceMark did with a load ───────────────────────

class _Field:
    def __init__(self, name):
        self.name = name


class _Row(dict):
    def items(self):
        return super().items()


class _FakeBQ:
    def __init__(self, tables):
        self.tables = tables          # name -> (columns, rows)
        self.sql = []

    def get_table(self, table_id):
        name = table_id.split(".")[-1]
        if name not in self.tables:
            raise Exception("404 Not found: Table {}".format(table_id))
        return types.SimpleNamespace(
            schema=[_Field(c) for c in self.tables[name][0]])

    def query(self, sql, job_config=None):
        self.sql.append(sql)
        name = sql.split("`")[1].split(".")[-1]
        rows = [_Row(r) for r in self.tables[name][1]]
        return types.SimpleNamespace(result=lambda: rows)


def test_replies_read_the_ingestion_tables_tracemark_actually_has(tmp_path):
    from harp import tracemark_bq as tbq
    fake = _FakeBQ({
        "data_ingestion_job": (["job_id", "status", "created_at"], [
            {"job_id": "j1", "status": "completed",
             "created_at": "2026-11-13 15:45:00"}]),
        "data_ingestion_error": (["job_id", "error_type", "created_at"], []),
    })
    said = []
    ledger = str(tmp_path / "ledger.json")
    rc = tbq.replies("proj", "tracemark_integration", ledger,
                     str(tmp_path / "out"), client=fake, log=said.append)
    assert rc == 0
    asked = " ".join(fake.sql)
    assert "data_ingestion_job" in asked and "reply" not in asked
    assert any("data_ingestion_output: not readable" in s for s in said)
    assert any("completed 1" in s for s in said)
    # read forward next time, on the column the table has
    with open(ledger, encoding="utf-8") as fh:
        assert "2026-11-13 15:45:00" in fh.read()


# ──────────────────────── the drop check as a checklist ────────────────────

def _csv(path, header, rows):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(",".join(header) + "\n")
        for r in rows:
            fh.write(",".join(str(x) for x in r) + "\n")


def _drop(folder, load_dates):
    _csv(os.path.join(folder, "sources.csv"), ["SOURCEID", "PRODUCT_TYPE"],
         [["S1", "CHIPS"]])
    # A delivery record as the mill exports it: a second row of units.
    rows = [["", "", "(bdt)", "", ""]]
    rows += [["S1", "L{}".format(i), "10", "SUP", d]
             for i, d in enumerate(load_dates)]
    _csv(os.path.join(folder, "loads.csv"),
         ["SOURCEID", "LOADID", "BDT", "SUPPID", "LOAD_DATE"], rows)
    _csv(os.path.join(folder, "lots.csv"), ["Lot ID", "Grade"], [["L1", "X"]])


def _month_folder(tmp_path, month="2026-10"):
    d = tmp_path / month
    d.mkdir()
    return str(d)


def test_each_category_has_a_plain_line(tmp_path):
    import drop_check
    d = _month_folder(tmp_path)
    _drop(d, ["2026-10-02", "2026-10-03"])
    out = drop_check.check(d, ocr=False)
    lines = {c["key"]: c["summary"] for c in out["categories"]}
    assert lines["supply_list"].startswith("Supply list: found, 1 file")
    assert lines["private_marks"] == ("Private timber mark extract: not in "
                                      "this drop")


def test_a_short_drop_is_usable_and_a_broken_one_is_not_ready(tmp_path):
    import drop_check
    d = _month_folder(tmp_path)
    _drop(d, ["2026-10-02"])
    out = drop_check.check(d, ocr=False)
    # Log deliveries are missing (red), so this one cannot run.
    assert out["readiness"] == "not ready"
    assert out["verdict"].startswith("cannot run:")
    _csv(os.path.join(d, "booms.csv"), ["Timber Mark", "Volume"],
         [["ABC", "1"]])
    out = drop_check.check(d, ocr=False)
    assert out["readiness"] == "usable"
    assert "Private timber mark extract" in out["verdict"]


def test_files_for_another_month_are_caught_before_submit(tmp_path):
    import drop_check
    d = _month_folder(tmp_path, "2026-10")
    _drop(d, ["2026-09-02", "2026-09-20"])
    out = drop_check.check(d, ocr=False)
    assert out["month_check"]["state"] == "red"
    assert out["month_check"]["content_months"] == {"2026-09": 2}
    assert out["blockers"][0]["category"] == "month"
    assert out["readiness"] == "not ready"


def test_the_right_month_says_so(tmp_path):
    import drop_check
    d = _month_folder(tmp_path, "2026-10")
    _drop(d, ["2026-10-02", "2026-10-20", "2026-09-30"])
    mc = drop_check.check(d, ocr=False)["month_check"]
    assert mc["state"] == "green" and "67% of 3 loads" in mc["note"]


# ──────────────────────────── the packer ───────────────────────────────────

def test_the_packer_no_longer_carries_the_removed_folders():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "pack_source", os.path.join(ROOT, "pack_source.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert "functions" not in mod.CARRY_DIRS
    assert "terraform" not in mod.CARRY_DIRS
    assert not os.path.exists(os.path.join(ROOT, "functions"))
    assert not os.path.exists(os.path.join(ROOT, "terraform"))


# ───────────────────── boom files without their header ─────────────────────

def _boom_row(boom, mark, date, sp="FI"):
    from harp import log_deliveries as ld
    row = [""] * len(ld.BOOM_LAYOUT)
    row[0], row[1], row[3], row[5] = boom, " 972G", " " + mark, " " + date
    row[17], row[20], row[25] = " " + mark, " " + sp, " 0.096"
    return row


def _write_boom(path, rows, header=True):
    import csv
    from harp import log_deliveries as ld
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if header:
            w.writerow([h + (" " if h != "extra" else "")
                        for h in ld.BOOM_LAYOUT])
        w.writerows(rows)


def test_a_boom_file_without_its_header_reads_as_if_it_had_one(tmp_path):
    from harp import log_deliveries as ld, package
    rows = [_boom_row("SWP26-177-012M", "A0040", "10/24/2026"),
            _boom_row("SWP26-177-012M", "A0041", "10/25/2026")]
    with_h, without = tmp_path / "a.CSV", tmp_path / "b.CSV"
    _write_boom(str(with_h), rows, header=True)
    _write_boom(str(without), rows, header=False)
    assert not ld.headerless(str(with_h)) and ld.headerless(str(without))
    assert ld.looks_like(str(without))
    q = lambda *_a: None
    a1, _ = ld.read(str(with_h), month="2026-10", log=q)
    a2, _ = ld.read(str(without), month="2026-10", log=q)
    key = lambda arr: sorted((x["identifier"], x["first_arrival"]) for x in arr)
    assert key(a1) == key(a2) == [("A0040", "2026-10-24"),
                                  ("A0041", "2026-10-25")]
    item = package.classify(str(without))
    assert item.kind == "log_delivery" and "no header row" in item.note


def test_something_merely_similar_stays_unrecognised(tmp_path):
    from harp import log_deliveries as ld
    row = _boom_row("SWP26-177-012M", "A0040", "10/24/2026")[:-1]  # 42 wide
    p = tmp_path / "c.CSV"
    _write_boom(str(p), [row], header=False)
    assert not ld.headerless(str(p))


def test_month_first_dates_are_read_month_first_throughout_a_file(tmp_path):
    """10/05/2026 is 5 October in a file that also says 10/24/2026."""
    from harp import log_deliveries as ld
    p = tmp_path / "d.CSV"
    _write_boom(str(p), [_boom_row("B1", "A0040", "10/05/2026"),
                         _boom_row("B1", "A0041", "10/24/2026")])
    arr, _ = ld.read(str(p), month="2026-10", log=lambda *_a: None)
    assert sorted((x["identifier"], x["first_arrival"]) for x in arr) == [
        ("A0040", "2026-10-05"), ("A0041", "2026-10-24")]


def test_day_first_files_keep_reading_day_first(tmp_path):
    from harp import log_deliveries as ld
    assert ld._iso("05/10/2026") == "2026-10-05"        # unchanged default
    assert ld._iso("05/10/2026", "mdy") == "2026-05-10"
    assert ld._iso("24/10/2026", "mdy") == "2026-10-24"  # >12 still decides


# ──────────── a lot list with a tab per month (October 2026) ─────────────

def _lot_book(path, sheets):
    import datetime
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    head = ["", "Lot ID", "Earliest Prod Time", "Latest Prod Time",
            "In Dispo", "End User Name", "Num Bales", "Inv Wt (kg)",
            "Grs Wt (kg)", "Spec Name", "DFIR", "HEMBAL", "CEDAR"]
    for name, lots in sheets.items():
        ws = wb.create_sheet(name)
        ws.append(head)
        for lot in lots:
            ws.append(["", lot, datetime.datetime(2026, 10, 10),
                       datetime.datetime(2026, 10, 11),
                       "HP1-001", "HANSOL", 100, 100000, 105000, "M10C FB",
                       50, 50, 0])
    wb.save(path)


def test_a_lot_list_with_a_tab_per_month_is_read_at_the_month(tmp_path):
    """'January to Oct 2026 Lot List.xlsx': the first tab was read as
    October, so January's lots were exported as October's."""
    from harp import lots
    p = str(tmp_path / "January to Oct 2026 Lot List.xlsx")
    _lot_book(p, {"January": ["HANJ-167"], "Sep": ["HANK-100"],
                  "Oct": ["HAN-268", "SAMW-36"]})
    got = [l.lot_id for l in lots.read_lots(p, log=lambda *_a: None,
                                            month="2026-10")]
    assert got == ["HAN-268", "SAMW-36"]
    assert [l.lot_id for l in lots.read_lots(
        p, log=lambda *_a: None, month="2026-09")] == ["HANK-100"]


def test_the_month_is_taken_from_the_drop_folder(tmp_path):
    from harp import lots
    d = tmp_path / "2026-10"
    d.mkdir()
    p = str(d / "Lot List.xlsx")
    _lot_book(p, {"January": ["HANJ-167"], "October": ["HAN-268"]})
    assert [l.lot_id for l in lots.read_lots(p, log=lambda *_a: None)] \
        == ["HAN-268"]


def test_a_month_with_no_tab_is_refused_not_guessed(tmp_path):
    import pytest
    from harp import lots
    p = str(tmp_path / "list.xlsx")
    _lot_book(p, {"January": ["HANJ-167"], "Feb": ["HUAT-139"]})
    with pytest.raises(RuntimeError, match="none for 2026-10"):
        lots.read_lots(p, log=lambda *_a: None, month="2026-10")


def test_a_one_sheet_lot_list_is_read_as_it_is(tmp_path):
    from harp import lots
    p = str(tmp_path / "October Lot List.xlsx")
    _lot_book(p, {"Sheet1": ["HAN-268"]})
    assert [l.lot_id for l in lots.read_lots(
        p, log=lambda *_a: None, month="2026-03")] == ["HAN-268"]


# ──────────── only what fails is cleaned (October 2026) ──────────────────

def _fake_eudr(monkeypatch, cleaned_log):
    """A validator that fails features marked bad, and a cleaner that marks
    what it was given."""
    import types

    def validate_file(coll, country_iso2=None):
        out = []
        for i, f in enumerate(coll["features"]):
            p = f.get("properties") or {}
            if p.get("bad") and not p.get("cleaned"):
                out.append({"feature_id": i, "error_type": "Required",
                            "error_code": "1.2.6", "label": "dangling"})
            if p.get("orphan") and not p.get("cleaned"):
                out.append({"feature_id": None, "error_type": "Required",
                            "error_code": "2.1.9", "label": "collection"})
        return out

    def clean_file(coll, **_kw):
        got = []
        for f in coll["features"]:
            g = dict(f, properties=dict(f.get("properties") or {},
                                        cleaned=True))
            got.append(g)
        cleaned_log.append(len(got))
        return {"valid_features": got, "failed_features": []}

    monkeypatch.setitem(sys.modules, "eudr_geojson",
                        types.SimpleNamespace(validate_file=validate_file))
    monkeypatch.setitem(sys.modules, "eudr_clean",
                        types.SimpleNamespace(clean_file=clean_file))


def _feats(n, bad=(), orphan=()):
    return [{"type": "Feature",
             "geometry": {"type": "Point", "coordinates": [-124.0 - i, 49.0]},
             "properties": {"ProductionPlace": "P{}".format(i),
                            "bad": i in bad, "orphan": i in orphan}}
            for i in range(n)]


def test_six_bad_features_do_not_reshape_the_other_two_thousand(monkeypatch):
    """October's rerun: six features failed, the whole month went to the
    cleaner, and only 923 of 2,434 harvest areas came out as they went in."""
    from harp import library
    log = []
    _fake_eudr(monkeypatch, log)
    feats = _feats(10, bad=(2, 7))
    out = library.cycle(feats, 3, {}, log=lambda *_a: None)
    assert out["ok"] and log == [2]
    untouched = [f for f in out["features"]
                 if not f["properties"].get("cleaned")]
    assert len(untouched) == 8
    assert untouched == [f for i, f in enumerate(_feats(10, bad=(2, 7)))
                         if i not in (2, 7)]


def test_a_finding_naming_no_feature_cleans_the_whole_month(monkeypatch):
    from harp import library
    log = []
    _fake_eudr(monkeypatch, log)
    out = library.cycle(_feats(5, orphan=(1,)), 3, {}, log=lambda *_a: None)
    assert log[0] == 5 and out["ok"]


def test_a_lot_package_is_still_cleaned_whole(monkeypatch):
    from harp import library
    log = []
    _fake_eudr(monkeypatch, log)
    library.cycle(_feats(4), 3, {}, log=lambda *_a: None, always_clean=True)
    assert log == [4]
