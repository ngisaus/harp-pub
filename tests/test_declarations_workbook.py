"""A supplier's monthly workbook of permit numbers, through to its deliveries.

Manke send their September volume by owner and unit, with the Washington
Forest Practices numbers written into a notes cell. The tests build that
layout as a real workbook, because recognition from contents is the thing
being tested, and stub only the state register, which is a network call.
"""

import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from harp import declarations                                    # noqa: E402

MANKE_ROWS = [
    ("Owner/Brand", "Sept 2026 Volume",
     "Washington State Dept of Natural Resources "),
    ("HANCOCKMR", None, "Forest Practices Permit"),
    ("N/A", 267710, "Hancock & Muckleshoot Fed Corp properties are third party"),
    ("LUSIGNAN", None, None),
    ("COB", 11030, "FP# 2424387"),
    ("MTC", None, None),
    ("NISQUA", 361660, "FP# 2424760, 2424761"),
    ("WEYCO", None, "(SFI Certifiaction #: NSF-SFI-FM-C0792543"),
    ("V949335", 15380, None),
    (None, 655780, None),
]


def _workbook(rows, name="September_2026_Report_Manke.xlsx"):
    import openpyxl
    d = tempfile.mkdtemp()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Report"
    for r in rows:
        ws.append(list(r))
    path = os.path.join(d, name)
    wb.save(path)
    return path


def _stub_register(monkeypatch):
    from harp.sources import fpars

    def geometry(permits, log=print):
        feats = [{"type": "Feature",
                  "geometry": {"type": "Polygon", "coordinates": [[
                      [-122.5, 47.0], [-122.49, 47.0], [-122.49, 47.01],
                      [-122.5, 47.0]]]},
                  "properties": fpars._props(p, {"COUNTY_NAME": "Pierce"})}
                 for p in permits]
        return feats, {"asked": len(permits), "found": len(permits)}
    monkeypatch.setattr(fpars, "geometry", geometry)


def test_the_workbook_is_recognised_by_what_is_in_it():
    assert declarations.looks_like(_workbook(MANKE_ROWS)) == "identifiers"
    assert declarations.workbook_month(_workbook(MANKE_ROWS)) == "2026-09"


def test_a_register_with_a_cut_permit_column_is_not_a_declaration():
    rows = [("SOURCEID", "NAME", "CUT_PERMIT"), ("MANKE-TACOMA", "Manke", "A12")]
    assert declarations.looks_like(_workbook(rows, "SOURCE.xlsx")) == ""


def test_owners_units_and_every_permit_in_a_cell_are_read():
    rows = declarations.read_table(_workbook(MANKE_ROWS), log=lambda *a: None)
    permits = {r["permit"]: r for r in rows if r["permit"]}
    assert set(permits) == {"2424387", "2424760", "2424761"}
    assert permits["2424761"]["supplier"] == "MTC"
    assert permits["2424761"]["unit"] == "NISQUA"
    assert permits["2424761"]["volume"] == 361660


def test_a_unit_with_no_permit_is_kept_not_dropped_and_the_total_is_not_a_unit():
    rows = declarations.read_table(_workbook(MANKE_ROWS), log=lambda *a: None)
    bare = {(r["supplier"], r["unit"]) for r in rows if not r["permit"]}
    assert bare == {("HANCOCKMR", "N/A"), ("WEYCO", "V949335")}


def test_the_declarant_is_the_delivering_supplier_the_file_names():
    path = _workbook(MANKE_ROWS)
    assert declarations.declarant(path, ["DCT", "MANKE", "MIDISL"]) == "MANKE"
    assert declarations.declarant(path, ["DCT", "MIDISL"]) == ""


def test_resolved_units_carry_the_declarant_so_they_reach_its_deliveries(
        monkeypatch):
    _stub_register(monkeypatch)
    feats, report = declarations.read(
        [_workbook(MANKE_ROWS)], month="2026-09", log=lambda *a: None,
        suppliers=["DCT", "MANKE"])
    assert len(feats) == 3
    for f in feats:
        p = f["properties"]
        assert p["harp_supplier_code"] == "MANKE"
        assert p["harp_tier"] == "P1a"
        assert p["harp_traceability"] == "direct"
        assert p["ProducerName"] in ("LUSIGNAN", "MTC")
    assert {e["unit"] for e in report["declared_without_permit"]} == {
        "N/A", "V949335"}
    assert report["declarations_unlinked"] == []


def test_the_link_step_joins_them_to_the_declarants_deliveries(monkeypatch):
    """The walkback asks the library for areas by delivery supplier. A unit
    with no supplier code reached nothing; one carrying MANKE reaches
    Manke's loads."""
    _stub_register(monkeypatch)
    from harp import run
    feats, _ = declarations.read(
        [_workbook(MANKE_ROWS)], month="2026-09", log=lambda *a: None,
        suppliers=["MANKE"])
    run._link_deliveries(feats, [], [], [], {}, log=lambda *a: None)
    for f in feats:
        assert json.loads(f["properties"]["harp_delivery_suppliers"]) == [
            "MANKE"]


def test_declared_permit_units_are_finished_harvest_not_searched(monkeypatch):
    """Every unit under a declared permit is kept as a harvest area. As P2a
    they went to detection, and only 8 of Manke's 34 survived it."""
    _stub_register(monkeypatch)
    from harp import run
    feats, _ = declarations.read(
        [_workbook(MANKE_ROWS)], month="2026-09", log=lambda *a: None,
        suppliers=["MANKE"])
    run._link_deliveries(feats, [], [], [], {}, log=lambda *a: None)
    harvest, tenure, search, _sizes = run._split(feats, 2000.0)
    assert len(harvest) == 3 and not tenure and not search
    for f in harvest:
        p = f["properties"]
        assert p["harp_tier"] == "P1a"
        assert p["harp_geometry_kind"] == "cut_block"
        assert json.loads(p["harp_delivery_suppliers"]) == ["MANKE"]
        assert p["ProducerName"] in ("LUSIGNAN", "MTC")


def test_a_lot_reaching_back_a_month_still_finds_them():
    """P1a areas are read from the months behind a walk, as log-arrival
    blocks are - logs bought in September may be chipped in October."""
    from harp import lots
    props = {"harp_tier": "P1a", "harp_delivery_suppliers": '["MANKE"]'}
    assert lots.lot_reaches(props, {"MANKE": 1}, {}, back=True) == ["MANKE"]
    props["harp_tier"] = "P2a"
    assert lots.lot_reaches(props, {"MANKE": 1}, {}, back=True) == []


def test_a_detection_inside_a_declared_permit_unit_is_not_declared_twice(
        monkeypatch):
    """Manke's county search area overlaps its own permit units. A detection
    on that ground is the same harvest the unit already declares."""
    _stub_register(monkeypatch)
    from harp import detect
    feats, _ = declarations.read(
        [_workbook(MANKE_ROWS)], month="2026-09", log=lambda *a: None,
        suppliers=["MANKE"])
    unit = feats[0]
    ring = unit["geometry"]["coordinates"][0]
    inside = {"type": "Feature",
              "geometry": {"type": "Point", "coordinates": [
                  (ring[0][0] + ring[1][0] + ring[2][0]) / 3,
                  (ring[0][1] + ring[1][1] + ring[2][1]) / 3]},
              "properties": {"harp_tier": "P3b",
                             "harp_detected_first": "2026-08-01"}}
    outside = {"type": "Feature",
               "geometry": {"type": "Point", "coordinates": [-120.0, 46.0]},
               "properties": {"harp_tier": "P3b",
                              "harp_detected_first": "2026-08-02"}}
    out = detect.merge(feats, [], [inside, outside], log=lambda *a: None)
    tiers = sorted(f["properties"]["harp_tier"] for f in out)
    assert tiers == ["P1a", "P1a", "P1a", "P3b"]


def test_a_register_block_named_by_a_mark_is_not_treated_as_declared():
    from harp import detect
    assert not detect.is_declared({"harp_tier": "P1a"})
    assert detect.is_declared({"harp_tier": "P1a",
                               "harp_declared_by_supplier": True})
    assert detect.is_declared({"harp_tier": "P1d"})
