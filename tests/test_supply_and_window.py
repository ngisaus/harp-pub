"""The delivery-driven month, and the window it searches.

These two things went wrong together and neither showed up: a missing import
and a variable used before it existed meant every run fell back to resolving
the whole register, and the exception handler that caught them said only that
the delivery record could not be read - which sounded like the client's fault.

So these tests do not check output values. They check that the path runs at
all, on the real modules, with nothing stubbed but the network.
"""

from __future__ import annotations

import pytest

from harp import run as run_stage
from harp import supply


# ─────────────────────────────── the window ────────────────────────────────

def test_window_reaches_back_and_ends_at_the_month():
    """A May run searches March to May and declares for May.

    A chip delivered in May came from a log cut before May, so searching only
    May finds harvest that has not been delivered and misses what fed the
    month. The window still ends at the month's end rather than shifting
    wholesale - some of what a month delivers really was cut within it.
    """
    start, end = run_stage._window("2026-05", 2)
    assert start == "2026-03-01"
    assert end == "2026-05-31"


def test_window_crosses_the_year():
    start, end = run_stage._window("2026-01", 2)
    assert start == "2025-11-01"
    assert end == "2026-01-31"


def test_window_handles_a_short_month():
    _start, end = run_stage._window("2026-02", 2)
    assert end == "2026-02-28"


def test_window_with_no_lag_is_the_month_itself():
    assert run_stage._window("2026-05", 0) == ("2026-05-01", "2026-05-31")


def test_window_refuses_nonsense():
    assert run_stage._window("not a month") == ("", "")


# ─────────────────────── the delivery-driven month ─────────────────────────

REGISTER = [
    {"SOURCEID": "COS-A1", "UNITID": "A81234", "SUPPID": "COS",
     "STATEID": "BC", "PRODUCT_TYPE": "LOG", "ORIGIN_TYPE": "PURCHASE",
     "NAME": "Direct Delivery MIDISL"},
    {"SOURCEID": "MIDISL-QUALICUM", "UNITID": "QUALICUM", "SUPPID": "MIDISL",
     "STATEID": "BC", "PRODUCT_TYPE": "BULK", "ORIGIN_TYPE": "YARD",
     "NAME": "Mid Island Fibre"},
    {"SOURCEID": "SIERRA-BURLINGTON", "UNITID": "BURLINGTON",
     "SUPPID": "SIERRA", "STATEID": "WA", "PRODUCT_TYPE": "BULK",
     "ORIGIN_TYPE": "PURCHASE", "NAME": "Sierra Pacific"},
    {"SOURCEID": "HARMAC-YARD", "UNITID": "YARD", "SUPPID": "HARMAC",
     "STATEID": "BC", "PRODUCT_TYPE": "BULK", "ORIGIN_TYPE": "YARD",
     "NAME": "Harmac Pacific yard"},
    # In the register and delivering nothing this month. The reason the
    # delivery record decides scope rather than the register.
    {"SOURCEID": "DORMANT-1", "UNITID": "Z99999", "SUPPID": "DORM",
     "STATEID": "BC", "PRODUCT_TYPE": "LOG", "ORIGIN_TYPE": "PURCHASE",
     "NAME": "Direct Delivery DCT"},
]

LOADS = [
    {"source": "MIDISL-QUALICUM", "bdt": 4000.0, "date": "2026-05-04"},
    {"source": "MIDISL-QUALICUM", "bdt": 3365.0, "date": "2026-05-19"},
    {"source": "SIERRA-BURLINGTON", "bdt": 7512.0, "date": "2026-05-11"},
    {"source": "HARMAC-YARD", "bdt": 120.0, "date": "2026-05-02"},
]


def test_the_month_is_what_arrived():
    plan, report = supply.plan_month(LOADS, REGISTER, "2026-05",
                                     log=lambda *_a: None)
    delivered = {e["source_id"] for e in plan}
    assert "DORMANT-1" not in delivered, \
        "a source that delivered nothing is not part of the month"
    assert report["sources"] == 3
    assert abs(report["bdt"] - 14997.0) < 0.01


def test_arrivals_are_sorted_by_kind():
    plan, _ = supply.plan_month(LOADS, REGISTER, "2026-05",
                                log=lambda *_a: None)
    kind = {e["source_id"]: e["kind"] for e in plan}
    assert kind["MIDISL-QUALICUM"] == supply.TOLL
    assert kind["SIERRA-BURLINGTON"] == supply.MERCHANT
    assert kind["HARMAC-YARD"] == supply.YARD


def test_a_toll_chipper_gets_the_marks_routed_to_it():
    """The register records where each log purchase was sent, and that
    routing is the only link between a log purchase and the chips that come
    back from it."""
    plan, _ = supply.plan_month(LOADS, REGISTER, "2026-05",
                                log=lambda *_a: None)
    toll = next(e for e in plan if e["kind"] == supply.TOLL)
    assert "A81234" in toll["pool"]


def test_own_yard_material_is_not_resolved():
    """It arrived, but not from a forest this month, and declaring it would
    double count the wood that did."""
    plan, _ = supply.plan_month(LOADS, REGISTER, "2026-05",
                                log=lambda *_a: None)
    ids, pooled, _none = supply.to_records(plan, log=lambda *_a: None)
    assert all(e["source_id"] != "HARMAC-YARD" for e in ids)
    assert pooled, "the toll chipper should have produced a pool"


def test_a_nan_tonnage_does_not_poison_the_totals():
    """One NaN survives float() and turns every total and share into nan."""
    loads = LOADS + [{"source": "SIERRA-BURLINGTON", "bdt": float("nan"),
                      "date": "2026-05-20"}]
    _plan, report = supply.plan_month(loads, REGISTER, "2026-05",
                                      log=lambda *_a: None)
    assert report["bdt"] == report["bdt"], "the total came out as nan"
    for share in report["shares"].values():
        assert share == share


def test_the_delivery_path_has_what_it_needs():
    """The modules the delivery-driven path calls are actually imported.

    A missing import here meant every month silently fell back to resolving
    the whole register, and the handler reported it as an unreadable delivery
    record.
    """
    assert hasattr(run_stage, "lots_stage")
    assert hasattr(run_stage, "supply_stage")
    assert hasattr(run_stage.lots_stage, "read_deliveries")
    assert hasattr(run_stage.supply_stage, "plan_month")


# ─────────────────── one detection, one feature ────────────────────────────

def _square(x, y, s=0.01):
    return {"type": "Polygon",
            "coordinates": [[[x, y], [x + s, y], [x + s, y + s],
                             [x, y + s], [x, y]]]}


def test_a_detection_appears_once_at_its_strongest_tier():
    """A detection inside a registered block is usually inside a district too.

    Emitting both put the same ground in the month twice, making two claims
    of different strength and sometimes naming two different suppliers.
    """
    from harp import detect
    geom = _square(-124.9, 49.6)
    strong = [{"type": "Feature", "geometry": geom, "properties": {
        "harp_tier": "P2b", "harp_supplier": "DCT",
        "harp_timber_mark": "GR2106", "harp_detected_first": "2026-04-15"}}]
    weak = [{"type": "Feature", "geometry": geom, "properties": {
        "harp_tier": "P3b", "harp_supplier": "Coastland",
        "harp_detected_first": "2026-04-15"}}]
    out = detect.merge([], strong, weak)
    assert len(out) == 1
    kept = out[0]["properties"]
    assert kept["harp_tier"] == "P2b"
    assert kept["harp_timber_mark"] == "GR2106"


def test_a_detection_found_only_in_a_district_is_kept():
    from harp import detect
    weak = [{"type": "Feature", "geometry": _square(-120, 52), "properties": {
        "harp_tier": "P3b", "harp_supplier": "Aspen",
        "harp_detected_first": "2026-04-20"}}]
    assert len(detect.merge([], [], weak)) == 1


def test_resolved_harvest_is_not_deduplicated_against_detections():
    """Things resolved from an identifier are not detections and do not
    compete with them - two blocks can legitimately share a boundary."""
    from harp import detect
    harvest = [{"type": "Feature", "geometry": _square(-124.9, 49.6),
                "properties": {"harp_tier": "P1a", "harp_supplier": "A"}},
               {"type": "Feature", "geometry": _square(-124.9, 49.6),
                "properties": {"harp_tier": "P1a", "harp_supplier": "B"}}]
    assert len(detect.merge(harvest, [], [])) == 2


# ───────────────── the four fields identify something ──────────────────────

def test_production_place_identifies_a_harvest_not_a_district():
    """It named the area, so every harvest in one district carried the same
    string - two and a half thousand features called "Campbell River"."""
    from harp import eudr_schema
    feats = [{"type": "Feature", "geometry": _square(-125 + i * 0.02, 49.5),
              "properties": {"harp_tier": "P3b", "harp_key": "DCR",
                             "harp_key_name": "Campbell River",
                             "ProducerName": "Coastland",
                             "harp_jurisdiction": "BC", "harp_area_ha": 30.0}}
             for i in range(3)]
    out, _ = eudr_schema.add(feats, month="2026-05", log=lambda *_a: None)
    places = [f["properties"]["ProductionPlace"] for f in out]
    assert len(set(places)) == 3, "each harvest needs its own place"
    assert places[0].startswith("DCR-202605-")


def test_a_timber_mark_is_used_as_the_place_unchanged():
    """A mark already names a specific harvest and needs nothing added."""
    from harp import eudr_schema
    feats = [{"type": "Feature", "geometry": _square(-120, 52), "properties": {
        "harp_tier": "P2b", "harp_timber_mark": "GR2106",
        "harp_key_name": "Campbell River", "ProducerName": "DCT",
        "harp_jurisdiction": "BC", "harp_area_ha": 40.0}}]
    out, _ = eudr_schema.add(feats, month="2026-05", log=lambda *_a: None)
    assert out[0]["properties"]["ProductionPlace"] == "GR2106"


def test_a_bare_supplier_code_is_named_rather_than_left_blank():
    """The client buys under codes it has not explained. Naming the code says
    what is missing and who can supply it; a blank says nothing."""
    from harp import catchments
    name, why = catchments._producer_of({"code": "RYK"}, "RYK")
    assert "RYK" in name
    assert "not provided" in name
    assert "purchasing code" in why


def test_a_real_name_still_wins_over_the_placeholder():
    from harp import catchments
    name, _why = catchments._producer_of(
        {"code": "COS", "supplier_name": "Coastland Wood Ind."},
        "Coastland Wood Ind.")
    assert name == "Coastland Wood Ind."


# ───────────────────────── log deliveries ──────────────────────────────────

def _write_csv(tmp_path, name, rows):
    import csv
    p = tmp_path / name
    with open(p, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)
    return str(p)


def test_a_hand_made_spreadsheet_reads(tmp_path):
    """More than one format will arrive for the same three facts, so the
    reader looks for the facts rather than the layout."""
    from harp import log_deliveries
    p = _write_csv(tmp_path, "marks.csv", [
        ["Supplier", "Timber Mark", "Date Received", "Net m3"],
        ["Cape Mudge", "GR2106", "12/08/2026", "1,240.5"],
        ["Cape Mudge", "GR2107", "2026-08-20", "880.25"],
    ])
    assert log_deliveries.looks_like(p)
    arrivals, report = log_deliveries.read(p, month="2026-08",
                                           log=lambda *_a: None)
    assert report["marks"] == 2
    assert abs(report["volume_m3"] - 2120.75) < 0.01
    assert arrivals[0]["identifier"] == "GR2106"


def test_arrivals_outside_the_month_are_left_for_it(tmp_path):
    from harp import log_deliveries
    p = _write_csv(tmp_path, "marks.csv", [
        ["Timber Mark", "Date Received", "Net m3"],
        ["GR2106", "2026-08-12", "100"],
        ["GR2107", "2026-09-02", "100"],
    ])
    _arrivals, report = log_deliveries.read(p, month="2026-08",
                                            log=lambda *_a: None)
    assert report["marks"] == 1
    assert report["outside_month"] == 1


def test_a_sectioned_scale_return_reads(tmp_path):
    """A scale return carries the date on its header row and the marks on its
    detail rows, and abbreviates the row type - BOOM_HEADER describes rows
    beginning BH, LOGS describes rows beginning L."""
    from harp import log_deliveries
    p = _write_csv(tmp_path, "scale.csv", [
        ["BOOM_HEADER", "BOOM_NAME", "Arrival_Date", "Volume"],
        ["LOGS", "BOOM_NAME", "TIMBER_MARK", "METRIC_NET"],
        ["BH", "CLRDLS-26-095", "2026-08-21", "495.3"],
        ["L", "CLRDLS-26-095", "GR2108", "83.7"],
        ["L", "CLRDLS-26-095", "A2645", "438.9"],
    ])
    assert log_deliveries.looks_like(p)
    arrivals, report = log_deliveries.read(p, month="2026-08",
                                           log=lambda *_a: None)
    assert report["marks"] == 2
    assert {a["identifier"] for a in arrivals} == {"GR2108", "A2645"}


def test_log_volume_is_not_chip_tonnage(tmp_path):
    """Log cubic metres and chip bone-dry tonnes are different things. The
    same wood arrives twice - as logs, then as chips - and adding both would
    count it twice."""
    from harp import log_deliveries
    p = _write_csv(tmp_path, "marks.csv", [
        ["Timber Mark", "Date Received", "Net m3"],
        ["GR2106", "2026-08-12", "100"],
    ])
    _a, report = log_deliveries.read(p, month="2026-08", log=lambda *_a: None)
    assert "volume_m3" in report
    assert "bdt" not in report



# ─────────────────────────── the version ───────────────────────────────────

def test_the_version_is_the_same_everywhere():
    """It is written in three places: the package, pyproject, and the README.

    A README that states a version is only useful if it is the right one, and
    three copies of a number is how that stops being true quietly.
    """
    import os
    import re
    import harp
    root = os.path.dirname(os.path.dirname(os.path.abspath(harp.__file__)))

    toml = open(os.path.join(root, "pyproject.toml"), encoding="utf-8").read()
    m = re.search(r'^version = "([^"]+)"', toml, re.M)
    assert m, "pyproject.toml has no version"
    assert m.group(1) == harp.__version__, (
        "pyproject says {}, the package says {}".format(m.group(1),
                                                        harp.__version__))

    readme = open(os.path.join(root, "README.md"), encoding="utf-8").read()
    m = re.search(r"\*\*Version ([0-9][^*]*)\*\*", readme)
    assert m, "the README does not state a version"
    assert m.group(1).strip() == harp.__version__, (
        "the README says {}, the package says {}".format(m.group(1).strip(),
                                                         harp.__version__))


def test_a_load_export_with_no_volume_reads(tmp_path):
    """The client's own load export lists a mark and a date per load and
    carries no volume at all. Which marks arrived is the useful half."""
    import csv
    from harp import log_deliveries
    p = tmp_path / "2026-06_LOADS.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["LOADID", "DATE_IN", "SCALEID", "SUPPID", "UNITID"])
        w.writerow(["Load ID", "Date In", "Scale ID", "Supp ID", "Unit ID"])
        w.writerow(["1", "2026-06-17", "HP", "COS", "GU3008"])
        w.writerow(["2", "2026-06-23", "HP", "CWI", "95381"])
    arrivals, report = log_deliveries.read(str(p), month="2026-06",
                                           log=lambda *_a: None)
    assert report["marks"] == 2
    assert report["volume_m3"] == 0
    assert {a["identifier"] for a in arrivals} == {"GU3008", "95381"}


def test_the_units_row_is_not_read_as_data(tmp_path):
    """Some exports carry a row of labels under the header - "Date In",
    "Unit ID". Its values would otherwise be read as a mark."""
    import csv
    from harp import log_deliveries
    p = tmp_path / "loads.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["LOADID", "DATE_IN", "UNITID"])
        w.writerow(["Load ID", "Date In", "Unit ID"])
        w.writerow(["1", "2026-06-17", "GU3008"])
    arrivals, _r = log_deliveries.read(str(p), log=lambda *_a: None)
    assert [a["identifier"] for a in arrivals] == ["GU3008"]


def test_a_log_marks_file_is_not_taken_for_a_supplier_register(tmp_path):
    """A log file headed "Timber Mark" also has a Supplier column, and the
    register's signature is a Supplier column. It was sorted as the register,
    replaced the real one for the whole run, read no log marks, and built no
    search areas - and the desktop window auto-filled it into the register
    field because the sorter said that is what it was."""
    import csv
    from harp import package
    p = tmp_path / "Log_Marks_2026-01.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Timber Mark", "Date Received", "Net m3", "Supplier"])
        w.writerow(["A2645", "2026-01-12", "438.9", "COS"])
    assert package.classify(str(p)).kind == "log_delivery"


# ──────────────────────── register harvest dates ───────────────────────────

def _sq(x, y):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + .01, y],
            [x + .01, y + .01], [x, y + .01], [x, y]]]}


def test_a_register_date_survives_in_either_services_form():
    """REST gives epoch milliseconds and WFS gives 2025-08-01Z. Both were
    fetched and then stripped by the schema before anything used them."""
    from harp.assemble import _register_date
    assert _register_date(1754006400000) == "2025-08-01"
    assert _register_date("2025-08-01Z") == "2025-08-01"
    assert _register_date(None) == ""


def test_a_registered_block_is_dated_from_the_register():
    """The register records the harvest; a detection only observes change."""
    from harp import dates
    f = {"type": "Feature", "geometry": _sq(-125, 49.5), "properties": {
        "harp_tier": "P1a",
        "harp_register_harvest_start": "2025-08-01",
        "harp_register_harvest_end": "2025-10-31"}}
    dates.from_register([f], log=lambda *_a: None)
    p = f["properties"]
    assert p["HarvestStartDate"] == "2025-08-01"
    assert p["HarvestEndDate"] == "2025-10-31"
    assert "register" in p["harp_harvest_basis"]


def test_a_registered_block_with_no_date_is_not_estimated():
    """A delivered log's block can be cut long before the window. A
    neighbour's date would be a confident wrong answer, so none is given."""
    from harp import gaps
    feats = [{"type": "Feature", "geometry": _sq(-125.04, 49.5),
              "properties": {"harp_tier": "P1a"}}]
    feats += [{"type": "Feature", "geometry": _sq(-125 + i * .01, 49.52),
               "properties": {"harp_tier": "P3b",
                              "HarvestStartDate": "2025-12-01",
                              "harp_harvest_basis":
                                  "detection bracketed 30 days either side"}}
              for i in range(5)]
    gaps.fill_dates(feats, 5, 20.0, log=lambda *_a: None)
    p = feats[0]["properties"]
    assert not p.get("HarvestStartDate")
    assert not p.get("harp_estimated")
    assert "no date is estimated" in p["harp_harvest_basis"]


def test_only_detections_lend_their_dates():
    """A register or producer date is not bracketed - unbracketing shifts it a
    month - and it can describe an old harvest."""
    from harp import gaps
    feats = [{"type": "Feature", "geometry": _sq(-125.00, 49.5),
              "properties": {"harp_tier": "P1a",
                             "HarvestStartDate": "2020-01-01",
                             "harp_harvest_basis":
                                 "the harvest recorded in the public forest "
                                 "register"}},
             {"type": "Feature", "geometry": _sq(-125.01, 49.5),
              "properties": {"harp_tier": "P3b"}}]
    report = gaps.fill_dates(feats, 5, 20.0, log=lambda *_a: None)
    # the only dated feature is a register date, so there is nothing to lend
    assert report.get("why") == "no donors"


# ───────────────────────── scaled species ──────────────────────────────────

def _scale_return(tmp_path, rows_after_headers):
    import csv
    p = tmp_path / "boom.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["BOOM_HEADER", "BOOM_NAME", "Arrival_Date",
                    "BOOM_CREATE_DATE"])
        w.writerow(["LOGS", "BOOM_NAME", "TIMBER_MARK", "SPECIESID",
                    "METRIC_NET", "BOOM_CREATE_DATE"])
        for r in rows_after_headers:
            w.writerow(r)
    return str(p)


def test_a_log_is_dated_by_its_booms_arrival_not_its_creation(tmp_path):
    """A boom is assembled in the water and can sit for weeks before it is
    towed in. Every log row carries the creation date, and matching it filed
    a boom created on 22 January and arrived on 4 March under January."""
    from harp import log_deliveries
    p = _scale_return(tmp_path, [
        ["BH", "JAG-26-LS05", "2026-03-04", "2026-01-22"],
        ["L", "JAG-26-LS05", "61/260", "FI", "1.2", "2026-01-22"],
    ])
    jan, _ = log_deliveries.read(p, month="2026-01", log=lambda *_a: None)
    mar, _ = log_deliveries.read(p, month="2026-03", log=lambda *_a: None)
    assert not jan
    assert [a["identifier"] for a in mar] == ["61/260"]


def test_species_is_weighted_by_scaled_volume(tmp_path):
    from harp import log_deliveries
    p = _scale_return(tmp_path, [
        ["BH", "B1", "2026-08-21", "2026-08-20"],
        ["L", "B1", "A2645", "HE", "3.0", "2026-08-20"],
        ["L", "B1", "A2645", "CE", "1.0", "2026-08-20"],
    ])
    arr, _ = log_deliveries.read(p, log=lambda *_a: None)
    assert arr[0]["species"] == {"HE": 75.0, "CE": 25.0}
    dominant, readable, structured, unknown = \
        log_deliveries.species_mix(arr[0]["species"])
    assert dominant == "Western hemlock"
    assert structured[0]["HSCode"] == "4403.26"
    assert not unknown


def test_an_unmapped_scale_code_is_not_named_by_guesswork():
    """A wrong genus would put the wrong HS code on the declaration."""
    from harp import log_deliveries
    _d, _r, structured, unknown = log_deliveries.species_mix(
        {"FI": 90.0, "ZZ": 10.0})
    assert "ZZ" in unknown
    assert all(s["ScaleCode"] != "ZZ" for s in structured)


def test_the_three_confirmed_group_codes_are_named():
    from harp import log_deliveries
    _d, _r, structured, unknown = log_deliveries.species_mix(
        {"HB": 50.0, "WH": 30.0, "PI": 20.0})
    assert not unknown
    by = {s["ScaleCode"]: s for s in structured}
    assert by["HB"]["CommonName"] == "Hemlock-balsam"
    assert by["WH"]["CommonName"] == "Whitewood"
    assert by["PI"]["HSCode"] == "4403.24"


def test_a_stated_mix_in_a_combined_file_reads(tmp_path):
    import csv
    from harp import log_deliveries
    p = tmp_path / "Log_Marks.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Timber Mark", "Date Received", "Net m3", "Species"])
        w.writerow(["A2645", "2026-08-21", "438.9", "HE 70.1%; CE 18.0%"])
    arr, _ = log_deliveries.read(str(p), log=lambda *_a: None)
    assert arr[0]["species"] == {"HE": 70.1, "CE": 18.0}


def test_the_raster_does_not_overwrite_stated_or_scaled_species():
    """A producer's stated species survived only where the raster returned
    nothing; everywhere else a raster read replaced it."""
    import inspect
    from harp import species
    assert 'startswith(("stated", "scaled"))' in inspect.getsource(
        species.apply)


# ─────────────────────────── pulp groups ───────────────────────────────────

def test_every_confirmed_scale_code_has_its_pulp_group():
    from harp import pulp_groups as P
    t = P.load()
    want = {"FI": "DFIR", "SPF": "DFIR", "SP": "DFIR", "LO": "DFIR",
            "PI": "DFIR", "WH": "DFIR", "AL": "DFIR",
            "HE": "HEMBAL", "BA": "HEMBAL", "HB": "HEMBAL",
            "CE": "RCEDAR", "MIXED CE": "RCEDAR", "CY": "RCEDAR"}
    for code, group in want.items():
        assert P.of_code(code, t) == group, code


def test_true_firs_are_balsam_and_douglas_fir_is_not():
    """The distinction that decides most of the table."""
    from harp import pulp_groups as P
    t = P.load()
    assert P.of_entry({"Genus": "Abies"}, t)[0] == "HEMBAL"
    assert P.of_entry({"Genus": "Pseudotsuga"}, t)[0] == "DFIR"


def test_whitewood_is_declared_as_hemlock_but_walks_back_as_fir():
    """Botany decides the HS code; the mill's pile decides the pulp group."""
    from harp import pulp_groups as P, log_deliveries as L
    _d, _r, structured, _u = L.species_mix({"WH": 100.0})
    assert structured[0]["HSCode"] == "4403.26"          # hemlock's code
    shares, _ = P.rollup(structured, P.load())
    assert shares == {"DFIR": 100.0}                     # the fir pile


def test_an_unknown_species_goes_to_the_fir_pile_and_is_named():
    from harp import pulp_groups as P
    shares, defaulted = P.rollup(
        [{"CommonName": "Tanoak", "Genus": "Notholithocarpus",
          "ProportionPct": 100}], P.load())
    assert shares == {"DFIR": 100.0}
    assert defaulted == ["Tanoak"]


def test_a_delivery_load_takes_its_pulp_group_from_its_scale_code(tmp_path):
    """The delivery record carries one code per load, not three group
    columns. Reading for columns that were never there left every load
    unsplit, and an unsplit load counts against every species at once."""
    import csv
    from harp import lots
    p = tmp_path / "deliveries.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["DATE_IN", "SUPPID", "SOURCEID", "SPECIESID", "BDT"])
        w.writerow(["units", "", "", "", ""])
        w.writerow(["2026-05-03", "A", "S1", "CE", "10"])
        w.writerow(["2026-05-04", "A", "S1", "SPF", "20"])
        w.writerow(["2026-05-05", "A", "S2", "HE", ""])       # unweighed
    loads = lots.read_deliveries(str(p), log=lambda *_a: None)
    # An unweighed load is still a delivery: its source belongs in the month.
    # Dropping these once took eight real sources out of a month.
    assert len(loads) == 3
    unweighed = [l for l in loads if l["unweighed"]]
    assert len(unweighed) == 1 and unweighed[0]["bdt"] == 0.0
    assert not any(l["unsplit"] for l in loads)
    by = {l["source"]: l for l in loads}
    assert by["S1"]["species"]["RCEDAR"] + by["S1"]["species"]["DFIR"] == 1.0
    assert by["S2"]["species"]["HEMBAL"] == 1.0


def test_a_pulled_feature_is_scored_against_its_lots_species():
    """Annotation rather than a filter: a feature is pulled because its source
    fed the lot, and this says how well its species agree.

    Calls the function by name, which is what would have caught it being
    referenced from the geometry pull without being defined - a mistake that
    compiles cleanly and only fails when a lot is run."""
    import json as _json
    from harp import cli

    class Lot:
        species = {"DFIR": 0.01, "HEMBAL": 0.03, "RCEDAR": 0.96}

    def score(mix):
        props = {"harp_pulp_groups": _json.dumps(mix)} if mix else {}
        return cli._species_match(Lot(), props)["harp_lot_species_match"]

    assert score({"RCEDAR": 90, "HEMBAL": 10}) == 93.0
    assert score({"DFIR": 100}) == 1.0
    # a month built before pulp groups: blank, not nought
    assert score(None) is None


def test_a_barge_recorded_in_vu_is_converted_to_bdt(tmp_path):
    """Barges carry their tonnage as VU - a volumetric unit - with BDT blank.
    Counted as nothing, they were about thirty per cent of the fibre."""
    import csv
    from harp import lots
    assert abs(lots.bdt_per_vu() - 0.6577) < 0.0005
    p = tmp_path / "deliveries.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["DATE_IN", "SUPPID", "SOURCEID", "SPECIESID", "BDT", "VU"])
        w.writerow(["units", "", "", "", "", ""])
        w.writerow(["2026-01-10", "DELTA", "D1", "CE", "", "1000"])  # barge
        w.writerow(["2026-01-11", "S&R", "S1", "FI", "", ""])        # neither
        w.writerow(["2026-01-12", "A", "A1", "FI", "25", "27.6"])    # weighed
    loads = {l["source"]: l for l in
             lots.read_deliveries(str(p), log=lambda *_a: None)}
    assert loads["D1"]["derived"] and abs(loads["D1"]["bdt"] - 657.7) < 0.1
    assert loads["S1"]["unweighed"] and loads["S1"]["bdt"] == 0.0
    # a weighed load keeps its own BDT, never the conversion
    assert loads["A1"]["bdt"] == 25.0 and not loads["A1"]["derived"]


def test_a_toll_chipper_with_nothing_routed_takes_the_unrouted_log_marks():
    """S&R chips the client's own logs, but the register routes no marks to
    it. Its pool falls back to the log purchases routed to no other chipper -
    and never to a supplier's name sitting in the identifier column."""
    from harp import supply
    register = [
        {"SOURCEID": "L1", "UNITID": "A1375", "PRODUCT_TYPE": "LOG",
         "NAME": "Direct Delivery MIDISL", "ORIGIN_TYPE": "PURCHASE"},
        {"SOURCEID": "L2", "UNITID": "EDTBZ", "PRODUCT_TYPE": "LOG",
         "NAME": "", "ORIGIN_TYPE": "PURCHASE"},
        {"SOURCEID": "L3", "UNITID": "INTERFOR", "PRODUCT_TYPE": "LOG",
         "NAME": "INTERFOR", "ORIGIN_TYPE": "PURCHASE"},
        {"SOURCEID": "S&R-CHIP-FIR", "UNITID": "", "SUPPID": "S&R",
         "PRODUCT_TYPE": "BULK", "NAME": "S&R YARD FIR",
         "ORIGIN_TYPE": "YARD"},
    ]
    loads = [{"source": "S&R-CHIP-FIR", "bdt": 500.0,
              "when": __import__("datetime").datetime(2026, 1, 10)}]
    plan, _ = supply.plan_month(loads, register, "2026-01",
                                log=lambda *_a: None)
    entry = next(e for e in plan if e["source_id"] == "S&R-CHIP-FIR")
    assert entry["kind"] == supply.TOLL          # not own yard any more
    assert entry["pool_basis"] == "unrouted"
    # MIDISL's mark is routed elsewhere; INTERFOR is a name, not a mark
    assert entry["pool"] == ["EDTBZ"]


def test_a_date_column_mixing_two_forms_loses_no_rows(tmp_path):
    """The CSV exports mix "4/1/2026" and "4/2/2026 1:35:00 PM" in one column.
    Parsed as a column, every row in the second form became a blank date and
    was skipped - 1,700 of April's 2,531 loads, which looked like a short
    export."""
    import csv
    from harp import lots
    p = tmp_path / "April.CSV"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["DATE_IN", "SUPPID", "SOURCEID", "SPECIESID", "BDT"])
        w.writerow(["units", "", "", "", ""])
        w.writerow(["4/1/2026", "A", "S1", "FI", "12.8"])
        w.writerow(["4/2/2026 1:35:00 PM", "A", "S1", "FI", "12.9"])
        w.writerow(["4/16/2026 3:13:00 PM", "A", "S1", "HE", "11.5"])
    loads = lots.read_deliveries(str(p), log=lambda *_a: None)
    assert len(loads) == 3
    assert {l["when"].strftime("%Y-%m") for l in loads} == {"2026-04"}



# ──────────────────── linking plots to chip deliveries ──────────────────────

_REGISTER = [
    {"UNITID": "GR2106", "SUPPID": "CAPE", "PRODUCT_TYPE": "LOG",
     "NAME": "Direct Delivery MIDISL"},
    {"UNITID": "EDBEM", "SUPPID": "MOSAIC", "PRODUCT_TYPE": "LOG",
     "NAME": "Direct Delivery DCT"},
    {"UNITID": "EDRWD", "SUPPID": "MOSAIC", "PRODUCT_TYPE": "LOG",
     "NAME": "Direct Delivery DCT"},
    {"UNITID": "PRO01", "SUPPID": "PRO", "PRODUCT_TYPE": "LOG",
     "NAME": "Direct Delivery DCT"},
]
_YARDS = {"DCT": ["CLM", "CLN", "JDR"]}


def _router(arrivals=None):
    from harp import supply
    return supply.MarkRouter(_REGISTER, supply.TOLL_CHIPPERS, _YARDS,
                             arrivals or [])


def test_a_mark_finds_its_chipper_most_certain_first():
    r = _router([{"identifier": "GR2106", "location": "CLM"},
                 {"identifier": "A2645", "location": "JDR"},
                 {"identifier": "NEWMK", "location": "", "supplier": "PRO"}])
    # the boom arrived at a DCT yard - that beats the register's routing
    assert r.for_mark("GR2106") == (["DCT"], "location")
    assert r.for_mark("A2645") == (["DCT"], "location")
    # routed by the register
    assert r.for_mark("EDBEM") == (["DCT"], "routing")
    # not in the register, but its supplier sends its other marks to DCT
    assert r.for_mark("NEWMK") == (["DCT"], "supplier")
    # nothing to go on
    assert r.for_mark("NOPE") == ([], "unrouted")
    assert r.for_supplier("MOSAIC") == (["DCT"], "supplier")


def test_a_log_arrival_carries_its_boom_location(tmp_path):
    """On a scale return the location is on the boom's header row, as the
    arrival date is; each log takes its own boom's."""
    from harp import log_deliveries
    p = _scale_return(tmp_path, [
        ["BH", "B1", "2026-08-21", "2026-08-20"],
        ["L", "B1", "A2645", "HE", "3.0", "2026-08-20"],
    ])
    rows = open(p).read().replace("BOOM_HEADER,BOOM_NAME,Arrival_Date,"
                                  "BOOM_CREATE_DATE",
                                  "BOOM_HEADER,BOOM_NAME,Arrival_Date,"
                                  "BOOM_CREATE_DATE,CURRENT_LOCATIONID")
    rows = rows.replace("BH,B1,2026-08-21,2026-08-20",
                        "BH,B1,2026-08-21,2026-08-20,JDR")
    open(p, "w").write(rows)
    arr, _ = log_deliveries.read(p, log=lambda *_a: None)
    assert arr[0]["location"] == "JDR"


def _plan_entry(source, supplier, kind, chipper=""):
    return {"source_id": source, "supplier": supplier, "kind": kind,
            "chipper": chipper}


def test_every_kind_of_plot_is_linked_to_a_chip_delivery():
    import json as _json
    from harp import run, supply
    plan = [_plan_entry("CWI-CC-NANAIMO", "CWI", supply.TOLL, "CWI-CC"),
            _plan_entry("DCT-CHAMBERS", "DCT", supply.TOLL, "DCT"),
            _plan_entry("RICHPLY-1", "RICHPLY", supply.MERCHANT)]

    def feat(**props):
        return {"type": "Feature", "geometry": None, "properties": props}

    feats = [
        feat(harp_supplier_code="RICHPLY"),                   # search area
        feat(harp_path="R1", harp_identifier="GR2106",        # pool block
             harp_pool_chipper="CWI-CC"),
        feat(harp_geometry_kind="producer_declared",          # Mosaic
             harp_producer_code="MOSAIC"),
        feat(harp_path="R1", harp_identifier="ZZZ99"),        # unrouted
    ]

    class Cfg:
        sources = {"supply": {"chipper_yards": _YARDS}}

    run._link_deliveries(feats, _REGISTER, [], plan, Cfg(),
                         log=lambda *_a: None)
    got = [(_json.loads(f["properties"]["harp_delivery_suppliers"]),
            f["properties"]["harp_delivery_basis"]) for f in feats]
    assert got[0] == (["RICHPLY"], "own")
    # CWI-CC is the config's name; its chips arrive as CWI - and GR2106 is
    # also routed to Mid Island, which did not deliver, so it stays MIDISL
    assert "CWI" in got[1][0] and got[1][1] == "pool"
    assert got[2] == (["DCT"], "supplier")
    # no route anywhere: every toll chipper that delivered, never nothing
    assert got[3] == (["CWI", "DCT"], "unrouted")


def test_a_block_in_two_pools_keeps_both_chippers():
    """S&R and Coastland's chipper share a fallback pool, so one block is
    resolved twice; de-duplication kept one copy and one link."""
    from harp import assemble
    from harp.resolution import Resolution, Tier

    def res(chipper):
        r = Resolution(source_id="L1", identifier="EDTBZ")
        r.tier = Tier.P2A
        r.pool_chipper = chipper
        r.features = [{"type": "Feature", "geometry": None,
                       "properties": {"TIMBER_MARK": "EDTBZ",
                                      "CUT_BLOCK_ID": "1"}}]
        return r

    coll, _rep = assemble.assemble([res("S&R"), res("CWI-CC")])
    chippers = {f["properties"]["harp_pool_chipper"]
                for f in coll["features"]}
    assert any(set(c.split(";")) == {"S&R", "CWI-CC"} for c in chippers)


def test_a_candidate_supplier_reaches_the_plot():
    """A small mill sharing a district with a bigger one is only ever a
    candidate. A walkback that checked only the named owner never found it."""
    from harp import cli

    class Lot:
        pass

    props = {"harp_tier": "P3b",
             "harp_supplier_code": "S&R",
             "harp_delivery_suppliers": '["CIPA", "RICHPLY", "S&R"]'}
    assert cli._lot_reaches(props, {"RICHPLY": 40.0}, {}) == ["RICHPLY"]
    assert cli._lot_reaches(props, {"DCT": 40.0}, {}) == []


def test_a_toll_chippers_walkback_reaches_the_blocks_its_logs_came_from():
    from harp import cli
    props = {"harp_tier": "P1a", "harp_supplier": "Mosaic",
             "harp_delivery_suppliers": '["DCT"]'}
    assert cli._lot_reaches(props, {"DCT": 900.0}, {}) == ["DCT"]


def test_an_earlier_month_is_read_only_for_log_arrival_and_declared():
    """Logs are chipped after they arrive, so a lot can hold logs from a
    month or two before. Detected harvest is windowed already."""
    from harp import cli
    detected = {"harp_tier": "P3b", "harp_delivery_suppliers": '["DCT"]'}
    arrived = {"harp_tier": "P1a", "harp_delivery_suppliers": '["DCT"]'}
    assert cli._lot_reaches(detected, {"DCT": 1}, {}, back=True) == []
    assert cli._lot_reaches(arrived, {"DCT": 1}, {}, back=True) == ["DCT"]
    assert cli._months_before("2026-01", 2) == "2025-11"


def test_a_month_built_before_links_still_walks_back_as_before():
    from harp import cli
    old = {"harp_tier": "P3b", "harp_supplier_code": "RICHPLY"}
    assert cli._lot_reaches(old, {"RICHPLY": 5}, {}) == ["RICHPLY"]


def test_search_areas_only_for_merchants_who_delivered():
    """Building them from the standing register put 144 plots into January
    for four suppliers who delivered nothing all year."""
    from harp import run, supply
    plan = [_plan_entry("A-1", "RICHPLY", supply.MERCHANT),
            _plan_entry("DCT-CHAMBERS", "DCT", supply.TOLL, "DCT"),
            _plan_entry("S&R-SURREY", "S&R", supply.MERCHANT),
            _plan_entry("S&R-CHIP-FIR", "S&R", supply.TOLL, "S&R")]
    # a pure toll chipper gets no search area; S&R also sells its own chips
    assert run._delivered_merchants(plan) == {"RICHPLY", "S&R"}


def test_a_detection_takes_every_areas_links_not_just_the_named_one():
    """The union is written at detection, so the walkback's candidate reach
    rests on something the run actually produces."""
    import json as _json
    from datetime import date
    from harp import detect

    def area(code, links):
        return {"type": "Feature", "geometry": _square(-123.2, 49.1, 0.5),
                "properties": {"harp_supplier": code,
                               "harp_supplier_code": code,
                               "ProducerName": code,
                               "harp_jurisdiction": "BC",
                               "harp_delivery_suppliers": _json.dumps(links),
                               "harp_delivery_basis": "own"}}

    areas = [area("S&R", ["S&R"]), area("RICHPLY", ["RICHPLY"]),
             area("CIPA", ["CIPA"])]
    dets = [{"geometry": _square(-123.0, 49.3, 0.01),
             "date": date(2026, 1, 10), "area_ha": 12.0,
             "feature_type": "polygon"}]
    _b, c, _r = detect.enrich([], areas, dets, date(2025, 11, 1),
                              date(2026, 1, 31),
                              weights={"S&R": 900.0, "RICHPLY": 300.0,
                                       "CIPA": 200.0},
                              log=lambda *_a: None)
    assert len(c) == 1
    p = c[0]["properties"]
    assert p["ProducerName"] == "S&R"                  # the name: unchanged
    assert set(_json.loads(p["harp_delivery_suppliers"])) == {
        "S&R", "RICHPLY", "CIPA"}                      # the reach: everyone


# ───────────────────── one shared walkback ─────────────────────────────────

def test_the_command_and_the_window_share_one_walkback():
    """The window had its own copy, matching plots by the named supplier only
    and reading a single delivery file. It fell behind every change since."""
    import os
    from harp import cli
    root = os.path.dirname(os.path.dirname(os.path.abspath(cli.__file__)))
    gui = open(os.path.join(root, "tools", "harp_gui.py"),
               encoding="utf-8").read()
    assert "lots_stage.pull_geometry" in gui
    assert "lots_stage.deliveries_for" in gui
    assert "if sup in w.suppliers" not in gui
    from harp import lots
    assert cli._lot_reaches is lots.lot_reaches


def test_deliveries_come_from_the_intake_library_unless_a_file_is_named(
        tmp_path):
    import csv
    from datetime import datetime
    from harp import lots

    def record(folder, day):
        folder.mkdir(parents=True)
        p = folder / "Load_Delivery_Summary.csv"
        with open(p, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["DATE_IN", "SUPPID", "SOURCEID", "SPECIESID", "BDT"])
            w.writerow(["units", "", "", "", ""])
            w.writerow([day, "A", "S1", "FI", "10"])
        return str(p)

    intake = tmp_path / "monthly"
    april = record(intake / "2026-04" / "2026-04-001", "2026-04-20")
    record(intake / "2026-05" / "2026-05-001", "2026-05-20")

    class Paths:
        pass

    class Cfg:
        paths = Paths()
        sources = {}

    Cfg.paths.intake = str(intake)

    class Lot:
        latest = datetime(2026, 5, 30)

    both = lots.deliveries_for([Lot()], Cfg(), log=lambda *_a: None)
    assert {d["when"].strftime("%Y-%m") for d in both} == {"2026-04",
                                                          "2026-05"}
    one = lots.deliveries_for([Lot()], Cfg(), path=april,
                              log=lambda *_a: None)
    assert {d["when"].strftime("%Y-%m") for d in one} == {"2026-04"}


def test_days_back_is_measured_from_the_lots_finish():
    """It was measured from the start, left over from when the walk began
    there, and came out negative inside the production window."""
    from datetime import datetime
    from harp import lots
    lot = lots.Lot(lot_id="X", earliest=datetime(2026, 4, 17),
                   latest=datetime(2026, 5, 14), adt=1.0,
                   species={"DFIR": 1.0})
    w = lots.Walk(lot=lot)
    w.reached = datetime(2026, 5, 8)
    assert round(w.days_back) == 6


# ───────────────────── a submission too large to post ──────────────────────

def _union_file(tmp_path, n_parts):
    import json as _json

    def ring(i):
        x = -125 + i * 0.001
        return [[[x, 49], [x + .0005, 49], [x + .0005, 49.0005],
                 [x, 49.0005], [x, 49]]]

    p = tmp_path / "DIST_UNION_HARMAC_202603_094348.geojson"
    p.write_text(_json.dumps({
        "type": "FeatureCollection", "name": "harp_search_union",
        "metadata": {"window": ["2026-01-01", "2026-03-31"]},
        "features": [{"type": "Feature", "properties": {"harp_note": "x"},
                      "geometry": {"type": "MultiPolygon",
                                   "coordinates": [ring(i)
                                                   for i in range(n_parts)]}}]
    }), encoding="utf-8")
    return str(p)


def test_a_union_too_large_is_sent_in_batches_losing_nothing(tmp_path):
    """One month came to 39.76 MB and the service refused it with HTTP 413.
    How large a month is depends on how much of it dissolves into a district,
    which varies with who delivered, so it cannot be hoped about."""
    import json as _json
    import os
    from harp import detection_api
    path = _union_file(tmp_path, 4000)
    out = detection_api.split_for_submit(path, str(tmp_path), max_mb=0.3,
                                         log=lambda *_a: None)
    assert len(out) > 1
    parts = sum(len(_json.load(open(f))["features"][0]["geometry"]
                    ["coordinates"]) for f in out)
    assert parts == 4000                       # every part still submitted
    for f in out:
        assert os.path.getsize(f) / (1024 * 1024) <= 0.31


def test_a_union_that_fits_is_sent_as_it_is(tmp_path):
    from harp import detection_api
    path = _union_file(tmp_path, 10)
    assert detection_api.split_for_submit(
        path, str(tmp_path), max_mb=50, log=lambda *_a: None) == [path]


def test_every_submitter_reads_the_configured_batch_size():
    """`harp detect` called the API without it and quietly used the default,
    so a limit set in config had no effect on the command that needed it."""
    import os
    from harp import detection_api
    root = os.path.dirname(os.path.dirname(
        os.path.abspath(detection_api.__file__)))
    for name in ("harp/cli.py", "harp/dates.py", "harp/run.py"):
        src = open(os.path.join(root, name), encoding="utf-8").read()
        assert src.count("detection_api.run(") == src.count(
            "max_mb=detection_api.limit_from(cfg)"), name


def test_batch_files_do_not_pile_up(tmp_path, monkeypatch):
    """Forty megabytes a month of duplication - every part of them is in the
    union beside them, which is kept."""
    import os
    from harp import detection_api

    path = _union_file(tmp_path, 3000)
    calls = {"n": 0}

    def fake_submit(p, *_a, **_k):
        calls["n"] += 1
        return "job-{}".format(calls["n"])

    monkeypatch.setattr(detection_api, "submit", fake_submit)
    monkeypatch.setattr(detection_api, "wait", lambda *a, **k: {})
    monkeypatch.setattr(detection_api, "download", lambda *a, **k: "raw.csv")
    monkeypatch.setattr(detection_api, "to_features",
                        lambda *a, **k: [{"geometry": None}])
    monkeypatch.setattr(detection_api, "describe", lambda *a, **k: {})
    detection_api.run(path, "2026-01-01", "2026-03-31", str(tmp_path),
                      log=lambda *_a: None, max_mb=0.2)
    assert calls["n"] > 1                                  # it did batch
    left = os.listdir(tmp_path)
    assert os.path.basename(path) in left                  # the union stays
    assert not [f for f in left if "_part" in f]           # the batches go


def test_a_failed_batch_leaves_its_file_to_be_looked_at(tmp_path,
                                                        monkeypatch):
    import os
    import pytest
    from harp import detection_api

    path = _union_file(tmp_path, 3000)

    def boom(*_a, **_k):
        raise detection_api.DetectionError("the job failed")

    monkeypatch.setattr(detection_api, "submit", boom)
    with pytest.raises(detection_api.DetectionError):
        detection_api.run(path, "2026-01-01", "2026-03-31", str(tmp_path),
                          log=lambda *_a: None, max_mb=0.2)
    assert [f for f in os.listdir(tmp_path) if "_part" in f]


def test_a_detection_takes_its_country_from_its_own_ground():
    """Weyerhaeuser is registered as "BRITISH COLUMBIA, WASHINGTON". A
    supplier spanning two countries has no single answer, so 93 of June's
    detections went out with no ProducerCountry - a required EUDR field. A
    detection is not the supplier: it is a piece of ground with coordinates."""
    from harp import eudr_schema

    def at(lon, lat):
        return {"type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {"ProducerName": "Weyerhaeuser",
                               "harp_jurisdiction":
                                   "BRITISH COLUMBIA, WASHINGTON",
                               "harp_area_ha": 3.0}}

    out, missing = eudr_schema.project_feature(at(-123.9, 47.1))
    assert out["properties"]["ProducerCountry"] == "US"
    assert "ProducerCountry" not in missing
    out, _ = eudr_schema.project_feature(at(-126.0, 50.3))
    assert out["properties"]["ProducerCountry"] == "CA"
    # An unambiguous supplier does not override the ground either. This read
    # CA until the Alta case showed why: a supplier registered in one place
    # can have plots in another, and the plot is the thing being declared.
    f = at(-123.9, 47.1)
    f["properties"]["harp_jurisdiction"] = "BC"
    out, _ = eudr_schema.project_feature(f)
    assert out["properties"]["ProducerCountry"] == "US"
    # and nothing to go on stays empty rather than guessed
    f = at(-123.9, 47.1)
    f["geometry"] = None
    f["properties"]["harp_jurisdiction"] = "BRITISH COLUMBIA, WASHINGTON"
    out, missing = eudr_schema.project_feature(f)
    assert "ProducerCountry" in missing


# ───────────────────── which country a plot is in ──────────────────────────

def _somewhere(lon, lat, **props):
    p = {"ProducerName": "X", "harp_area_ha": 3.0}
    p.update(props)
    return {"type": "Feature", "properties": p,
            "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def test_the_ground_decides_the_country_not_the_supplier():
    """Alta Forest Products mills at Morton, Washington and is registered as
    "BRITISH COLUMBIA", so 36 of January's plots were declared Canadian while
    sitting a median of 54 km inside the United States."""
    from harp import eudr_schema
    f = _somewhere(-123.51, 48.08, harp_jurisdiction="BRITISH COLUMBIA")
    out, _m = eudr_schema.project_feature(f)
    assert out["properties"]["ProducerCountry"] == "US"


def test_a_producers_own_country_is_still_believed():
    from harp import eudr_schema
    f = _somewhere(-123.51, 48.08, ProducerCountry="CA",
                   harp_geometry_kind="producer_declared")
    out, _m = eudr_schema.project_feature(f)
    assert out["properties"]["ProducerCountry"] == "CA"


def test_a_country_already_written_is_not_read_as_stated():
    """Otherwise the step does nothing on a second pass over a month it has
    already written, which is how the first version of this fix passed its
    own check and changed nothing."""
    from harp import eudr_schema
    f = _somewhere(-123.51, 48.08, ProducerCountry="CA",
                   harp_geometry_kind="detected_block")
    out, _m = eudr_schema.project_feature(f)
    assert out["properties"]["ProducerCountry"] == "US"


def test_vancouver_island_and_the_alaska_panhandle():
    """The 49th parallel alone put Mosaic's blocks near Port Renfrew in
    Washington, and Viking Lumber's ground at Klawock in British Columbia."""
    from harp.sources.producer_geodata import _jurisdiction

    def at(lon, lat):
        return _jurisdiction({"type": "Point", "coordinates": [lon, lat]})

    for lon, lat, want in (
            (-124.42, 48.56, "BC"),    # Port Renfrew, Vancouver Island
            (-123.37, 48.43, "BC"),    # Victoria
            (-123.43, 48.12, "WA"),    # Port Angeles, across the strait
            (-123.07, 48.53, "WA"),    # San Juan Island
            (-133.10, 55.55, "AK"),    # Klawock - Viking Lumber
            (-131.65, 55.34, "AK"),    # Ketchikan
            (-134.42, 58.30, "AK"),    # Juneau
            (-129.99, 55.94, "BC"),    # Stewart, BC - east of the panhandle
            (-132.10, 53.25, "BC"),    # Haida Gwaii - south of it
            (-130.32, 54.31, "BC"),    # Prince Rupert
            (-133.70, 59.58, "BC")):   # Atlin, BC
        assert at(lon, lat) == want, (lon, lat, at(lon, lat))


def test_production_place_is_unique_across_a_submission():
    """A timber mark names a harvest, and one harvest can hold several cut
    blocks, so the mark alone repeated - January had 28 marks shared by 145
    features, one used fifteen times. A value naming fifteen plots identifies
    none of them."""
    from harp import eudr_schema

    def block(mark):
        return {"type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-125.0, 50.0]},
                "properties": {"ProducerName": "X", "harp_timber_mark": mark,
                               "harp_jurisdiction": "BC", "harp_area_ha": 3.0}}

    out, _r = eudr_schema.add([block("A2500"), block("A2500"),
                               block("A0704")],
                              month="2026-01", log=lambda *_a: None)
    places = [f["properties"]["ProductionPlace"] for f in out]
    assert len(set(places)) == 3
    # a mark used once is left exactly as it is
    assert "A0704" in places
    # and the repeats stay readable as that mark
    assert sorted(p for p in places if p.startswith("A2500")) == [
        "A2500-0001", "A2500-0002"]
    # not an underscore suffix: eudr_clean strips those when it numbers
    # exploded parts, and would undo this
    assert not [p for p in places if "_" in p]


def test_a_detection_inside_a_declared_area_is_dropped():
    """January declared 16 pieces of Mosaic's ground twice: once as Mosaic's
    own declared block, once as a detection in someone else's search area."""
    from harp import detect

    def box(x0, y0, x1, y1, **props):
        return {"type": "Feature", "properties": props,
                "geometry": {"type": "Polygon", "coordinates": [[
                    [x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]}}

    declared = box(-125.0, 50.0, -124.9, 50.1,
                   harp_geometry_kind="producer_declared",
                   harp_tier="P1d", harp_supplier="Mosaic")
    # wholly inside it, found again and named for someone else
    inside = box(-124.99, 50.01, -124.97, 50.03,
                 harp_geometry_kind="detected_block", harp_tier="P3b",
                 harp_supplier="Comox Valley Shakes")
    # mostly outside - real ground the declared area does not cover
    mostly_out = box(-124.91, 50.09, -124.80, 50.20,
                     harp_geometry_kind="detected_block", harp_tier="P3b",
                     harp_supplier="Comox Valley Shakes")
    # nowhere near
    far = box(-123.0, 49.0, -122.9, 49.1,
              harp_geometry_kind="detected_block", harp_tier="P3b",
              harp_supplier="Coastland")

    out = detect.merge([declared], [inside, mostly_out, far], [],
                       log=lambda *_a: None)
    kinds = [f["properties"].get("harp_supplier") for f in out]
    assert len(out) == 3                      # the declared area and two finds
    assert kinds.count("Mosaic") == 1         # the declared area is untouched
    geoms = [f["geometry"]["coordinates"][0][0] for f in out]
    assert [-124.99, 50.01] not in geoms      # the duplicate is gone
    assert [-124.91, 50.09] in geoms          # the partial one is kept
    assert [-123.0, 49.0] in geoms

# ────────────────────── the lot walkback ───────────────────────────────────

def test_the_walkback_starts_from_when_a_lot_finished():
    """Not from when it started. A lot can run for weeks and fibre arriving
    partway through went into it; walking back from the start would exclude
    everything delivered during production."""
    import inspect
    from harp import lots
    src = inspect.getsource(lots.walk)
    assert 'd["when"] <= lot.latest' in src
    assert 'd["when"] <= lot.earliest' not in src


def test_the_walkback_sorts_before_it_walks():
    """One delivery record is in date order and reversing it walked backwards
    correctly. A pool of several months is in whatever order the months were
    read, and reversing that walked forwards from the oldest - which
    satisfied every lot from the start of the year."""
    import inspect
    from harp import lots
    src = inspect.getsource(lots.walk)
    assert "reverse=True" in src


def test_the_intake_library_takes_the_latest_submission(tmp_path):
    """A corrected month arrives as -002 with the original left as it was."""
    from harp import lots
    root = tmp_path / "monthly"
    for sub in ("2026-05-001", "2026-05-002"):
        (root / "2026-05" / sub).mkdir(parents=True)
    months = lots.intake_months(str(root))
    assert len(months) == 1
    assert months[0][1].endswith("2026-05-002")


def test_a_log_record_is_not_read_as_a_delivery():
    """Logs arriving to be chipped are the same wood that arrives later as
    chips. Counting both would satisfy a lot twice over."""
    from harp import lots
    assert lots._is_delivery("May 2026-NFP_Load_Delivery_Summary.xlsx")
    assert not lots._is_delivery("Log_Delivery_Record_2026-08.xlsx")
    assert not lots._is_delivery("SOURCE.xlsx")


# ───────────────────────────── species ─────────────────────────────────────

SPECIES_TABLE = {30: ("Douglas-fir", "Pseudotsuga", "menziesii"),
                 35: ("Western hemlock", "Tsuga", "heterophylla"),
                 47: ("", "", "")}


def test_every_return_from_describe_has_the_same_shape():
    """One early return kept the old four-value shape when a fifth was added,
    and species failed for a whole month - every feature fell through to
    neighbour estimation and 79% of the month came back estimated."""
    from harp import species
    for hist in ({}, {47: 100}, {30: 600, 35: 400}):
        got = species.describe(hist, SPECIES_TABLE)
        assert len(got) == 5, "describe({}) returned {}".format(hist,
                                                                len(got))


def test_a_class_with_no_published_name_is_dropped():
    """Not given a placeholder: a placeholder reads as a species and is not
    one."""
    from harp import species
    dominant, readable, _st, _px, nameless = species.describe(
        {30: 600, 35: 300, 47: 100}, SPECIES_TABLE)
    assert dominant == "Douglas-fir"
    assert "class 47" not in readable
    assert 47 in nameless


def test_a_feature_that_is_only_a_nameless_class_has_no_species():
    """So the gaps stage estimates it from neighbours, which is a real answer
    rather than a label for a hole."""
    from harp import species
    dominant, _r, _st, _px, nameless = species.describe({47: 1000},
                                                        SPECIES_TABLE)
    assert dominant == ""
    assert 47 in nameless


def test_a_declared_area_carries_a_dominant_species(tmp_path):
    """The producer states a species per product with its volume. Without a
    dominant these counted as a blank species name in the month's tally,
    which read as a raster class we could not name and was nothing of the
    kind."""
    import json as _json
    from harp.sources import producer_geodata
    doc = {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates":
                     [[[-125, 49.5], [-125, 49.51], [-124.99, 49.51],
                       [-125, 49.5]]]},
        "properties": {
            "Originator": "mosaicforests.com", "SourceID": "TEST-1",
            "CountryOfProduction": "CA",
            "Products": [
                {"CommonName": "Douglas-fir", "NetVolume_m3": 100,
                 "ProductionFromDate": "2026-05-02",
                 "ProductionToDate": "2026-05-09"},
                {"CommonName": "Western hemlock", "NetVolume_m3": 400,
                 "ProductionFromDate": "2026-05-02",
                 "ProductionToDate": "2026-05-09"}]}}]}
    p = tmp_path / "Contract-1 Boom-A.json"
    p.write_text(_json.dumps(doc), encoding="utf-8")
    feats, _rep = producer_geodata.read([str(p)], month="2026-05",
                                        log=lambda *_a: None)
    assert feats
    props = feats[0]["properties"]
    # Most volume first - the area is mostly hemlock and should say so.
    assert props["harp_species_dominant"] == "Western hemlock"
    assert props["harp_species"].startswith("Western hemlock")
    assert "producer" in props["harp_species_basis"]


@pytest.mark.parametrize("month,lag,expect_start", [
    ("2026-07", 2, "2026-05-01"),
    ("2026-03", 3, "2025-12-01"),
    ("2026-12", 1, "2026-11-01"),
])
def test_window_across_configurations(month, lag, expect_start):
    start, _end = run_stage._window(month, lag)
    assert start == expect_start
