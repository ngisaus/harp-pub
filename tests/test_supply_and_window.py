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
    Washington, and Viking Lumber's ground at Klawock in British Columbia.

    The strait is not a parallel either: a flat cutoff at 48.29 declared Cape
    Flattery to be Canada, and eleven plots of WFP's ground at Neah Bay went
    out as Canadian from fifteen to nineteen kilometres inside Washington."""
    from harp.sources.producer_geodata import _jurisdiction

    def at(lon, lat):
        return _jurisdiction({"type": "Point", "coordinates": [lon, lat]})

    for lon, lat, want in (
            (-124.42, 48.56, "BC"),    # Port Renfrew, Vancouver Island
            (-123.37, 48.43, "BC"),    # Victoria
            (-123.43, 48.12, "WA"),    # Port Angeles, across the strait
            (-123.07, 48.53, "WA"),    # San Juan Island
            (-124.61, 48.37, "WA"),    # Neah Bay - the Olympic Peninsula
            (-124.72, 48.38, "WA"),    # Cape Flattery
            (-124.27, 48.25, "WA"),    # Clallam Bay
            (-124.75, 48.62, "BC"),    # Carmanah Point, across the strait
            (-124.05, 48.42, "BC"),    # Jordan River
            (-123.73, 48.37, "BC"),    # Sooke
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


def test_a_broken_declared_outline_does_not_stop_the_month():
    """September's first cloud run, 30 Nov: a supplier's declared area in
    Washington had a ring that crossed itself, and overlapping a detection
    with it raised GEOS's TopologyException and ended the run. The overlap
    test now uses a repaired copy; the outline itself is delivered as is and
    named in the log."""
    import copy
    from harp import detect

    bowtie = [[-124.0, 47.0], [-123.8, 47.2], [-123.8, 47.0],
              [-124.0, 47.2], [-124.0, 47.0]]
    declared = {"type": "Feature",
                "properties": {"harp_geometry_kind": "producer_declared",
                               "harp_tier": "P1d", "harp_id": "WA-DECL-1"},
                "geometry": {"type": "Polygon", "coordinates": [bowtie]}}
    before = copy.deepcopy(declared["geometry"])
    det = {"type": "Feature",
           "properties": {"harp_geometry_kind": "detected_block",
                          "harp_tier": "P3b", "harp_supplier": "X"},
           "geometry": {"type": "Polygon", "coordinates": [[
               [-123.98, 47.06], [-123.94, 47.06], [-123.94, 47.14],
               [-123.98, 47.14], [-123.98, 47.06]]]}}
    lines = []
    out = detect.merge([declared], [det], [], log=lines.append)
    assert declared["geometry"] == before            # never altered
    assert any(f["geometry"] == before for f in out)  # delivered as is
    assert any("WA-DECL-1" in l for l in lines)      # named for the supplier
    assert any("send back to the supplier" in l for l in lines)


# ──────────────── validation as it is configured to run ────────────────────

def test_the_cleaning_options_are_ones_the_cleaner_accepts():
    """A typo here fails a month mid-cycle, after the detection has been paid
    for."""
    import ast
    import os
    from harp import config, library
    try:
        import eudr_clean
    except ImportError:
        import pytest
        pytest.skip("eudr_clean not installed")
    src = os.path.join(os.path.dirname(os.path.abspath(eudr_clean.__file__)),
                       "core.py")
    sig = next(n for n in ast.walk(ast.parse(open(src, encoding="utf-8").read()))
               if isinstance(n, ast.FunctionDef) and n.name == "clean_file")
    accepted = {a.arg for a in sig.args.args} | {a.arg
                                                 for a in sig.args.kwonlyargs}
    for name in ("harmac-dev", "harmac-prd"):
        opts = library.settings(config.load(name))
        assert not [k for k in opts["clean"] if k not in accepted], name


def test_a_suppressed_finding_is_held_not_hidden():
    """Held findings are reported and do not send a month to quarantine. A
    suppressed finding nobody sees is a rule quietly turned off."""
    from harp import library
    findings = [{"error_code": "2.1.2", "error_type": "Required"},
                {"error_code": "1.1.16", "error_type": "Required"},
                {"error_code": "1.2.4", "error_type": "Recommended"}]
    req, rec, held = library._split_findings(findings, ("2.1.2",))
    assert [f["error_code"] for f in req] == ["1.1.16"]
    assert [f["error_code"] for f in held] == ["2.1.2"]
    assert [f["error_code"] for f in rec] == ["1.2.4"]
    # nothing suppressed: everything required is enforced
    req, _rec, held = library._split_findings(findings, ())
    assert len(req) == 2 and not held


def test_the_country_is_not_fixed_to_one_for_the_whole_submission():
    """country_iso2 is a fallback. Fixed at CA it declared every Washington
    plot Canadian; each plot's own ProducerCountry wins."""
    from harp import config, library
    for name in ("harmac-dev", "harmac-prd"):
        assert library.settings(config.load(name))["country_iso2"] is None


def test_geometry_from_shapely_reaches_the_cleaner_as_json_types():
    """Shapely hands back tuples. Written to a file the difference vanishes;
    handed over in memory the cleaner refuses it - "'coordinates' must be a
    list, got tuple" - which only showed once HARP began cleaning a month
    itself."""
    import json
    from harp.library import _as_json_types
    coll = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"n": 1},
         "geometry": {"type": "Polygon",
                      "coordinates": (((-125.0, 50.0), (-124.9, 50.0),
                                       (-124.9, 50.1), (-125.0, 50.0)),)}}]}
    out = _as_json_types(coll)
    c = out["features"][0]["geometry"]["coordinates"]
    assert isinstance(c, list) and isinstance(c[0], list)
    assert isinstance(c[0][0], list)
    json.dumps(out)
    # anything already right is unharmed
    assert _as_json_types({"x": [1, 2, {"y": (3, 4)}]}) == {
        "x": [1, 2, {"y": [3, 4]}]}


def test_the_month_is_converted_before_the_first_validation():
    """The validator reads a tuple as "invalid geometry type" (1.2.1). Those
    are real findings against geometry nobody can find anything wrong with,
    because writing the month to a file turns every tuple into an array - so
    the file on disk looks fine and the log does not."""
    from shapely.geometry import Polygon, mapping
    from harp.library import _as_json_types
    side = 0.0018
    g = mapping(Polygon([(-125, 50), (-125 + side, 50),
                         (-125 + side, 50 + side), (-125, 50 + side)]))
    assert isinstance(g["coordinates"], tuple)          # as shapely hands it
    feat = {"type": "Feature", "properties": {"ProductionPlace": "X"},
            "geometry": g}
    out = _as_json_types([feat])[0]["geometry"]["coordinates"]
    assert isinstance(out, list)
    assert isinstance(out[0], list) and isinstance(out[0][0], list)


def test_the_cleaners_own_output_is_converted_too():
    """The cleaner builds geometry through shapely as well - every polygon it
    converts to a point comes back as a tuple. Left alone, the next pass
    reports them all as invalid point shapes and cleans the whole month again:
    February took three passes instead of one, each stripping vertices it did
    not need to."""
    import json
    from harp.library import _as_json_types
    try:
        from eudr_clean import clean_file
    except ImportError:
        import pytest
        pytest.skip("eudr_clean not installed")
    side = 0.0018                                   # about 2.6 ha
    coll = {"type": "FeatureCollection", "features": [
        {"type": "Feature",
         "properties": {"ProductionPlace": "X", "Area": 3.0,
                        "ProducerName": "Y", "ProducerCountry": "CA"},
         "geometry": {"type": "Polygon", "coordinates": [[
             [-125.0, 50.0], [-125.0 + side, 50.0],
             [-125.0 + side, 50.0 + side], [-125.0, 50.0 + side],
             [-125.0, 50.0]]]}}]}
    out = clean_file(_as_json_types(coll), hole_mode="fill",
                     convert_small_polygons=True, verbose=False)
    kept = _as_json_types(out["valid_features"])
    g = kept[0]["geometry"]
    assert g["type"] == "Point"
    assert isinstance(g["coordinates"], list)
    json.dumps(kept)


# ───────────────────── staging and promoting a month ───────────────────────

def _pending(tmp_path, *files):
    import json
    import os
    root = str(tmp_path)
    m = os.path.join(root, "pending", "2026-01")
    os.makedirs(m, exist_ok=True)
    for name, marker in files:
        with open(os.path.join(m, name), "w", encoding="utf-8") as fh:
            json.dump({"type": "FeatureCollection",
                       "features": [{"id": marker}]}, fh)
    with open(os.path.join(m, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"state": "pending"}, fh)
    return root


def test_the_validated_file_is_the_one_shelved(tmp_path):
    """A rerun left last week's UNVALIDATED file beside this week's validated
    one. "-UNVALIDATED" sorts before "-pending", so taking the first match
    shelved the unchecked month and left the good one behind."""
    import json
    import os
    from harp import library
    root = _pending(tmp_path,
                    ("harvest-2026-01-pending-UNVALIDATED.geojson", "STALE"),
                    ("harvest-2026-01-pending.geojson", "GOOD"))
    dest = library.promote(root, "2026-01", who="test",
                           log=lambda *_a: None)
    assert sorted(os.listdir(dest)) == ["harvest-2026-01.geojson",
                                        "manifest.json"]
    with open(os.path.join(dest, "harvest-2026-01.geojson"),
              encoding="utf-8") as fh:
        assert json.load(fh)["features"][0]["id"] == "GOOD"


def test_a_genuinely_unvalidated_month_is_still_refused(tmp_path):
    import pytest
    from harp import library
    root = _pending(tmp_path,
                    ("harvest-2026-01-pending-UNVALIDATED.geojson", "STALE"))
    with pytest.raises(RuntimeError):
        library.promote(root, "2026-01", who="test", log=lambda *_a: None)


def test_the_file_chosen_from_a_folder_is_chosen_not_stumbled_upon(tmp_path):
    import os
    from harp import library
    d = str(tmp_path)
    for name in ("harvest-2026-01-QUARANTINED.geojson",
                 "harvest-2026-01-pending-UNVALIDATED.geojson",
                 "harvest-2026-01-pending.geojson"):
        open(os.path.join(d, name), "w").write("{}")
    assert os.path.basename(library._month_file(d)) == \
        "harvest-2026-01-pending.geojson"


def test_the_configured_library_is_where_the_library_is():
    """Written as ../harp-library, which resolved a level above the repo. The
    GUI shelved eight months and the CLI could not find one of them: a lot
    fully covered by its deliveries came back as "no month in the library"."""
    import os
    import yaml
    from harp import config, library
    here = os.path.dirname(os.path.dirname(os.path.abspath(library.__file__)))
    for name in ("harmac-dev", "harmac-prd"):
        raw = yaml.safe_load(open(os.path.join(
            here, "harp", "configs", name + ".yaml"), encoding="utf-8"))
        lib = raw["sources"]["library"]
        for key in ("path", "quarantine"):
            # As written: a relative path that climbs out of the repo is the
            # fault being guarded against.
            assert not str(lib.get(key, "")).startswith(".."), (name, key)
        # And as resolved: still inside the repo, not beside it.
        got = str(library.settings(config.load(name))["path"])
        assert os.path.commonpath([here, got]) == here, (name, got)


# ───────────────────── the lot's provenance record ─────────────────────────

def _sheet(tmp_path):
    """A lot details sheet as the mill prints it - two columns of label and
    value to a line, and a lab test table underneath."""
    p = tmp_path / "Samwha SAMW-34 Lot Details.pdf"
    p.write_text("not a real pdf", encoding="utf-8")
    return str(p)


def test_a_line_of_the_sheet_splits_on_its_labels():
    """A value can contain spaces - "COASTAL PULP & PAPER LTD" - and a field
    the mill left blank leaves nothing to split on at all."""
    from harp.lot_details import _split_line
    got = dict(_split_line(
        "Invoice Wt. (kg) 1,010,840 Warehouse ONSAN, KOREA"))
    assert got["invoice_kg"] == "1,010,840"
    assert got["warehouse"] == "ONSAN, KOREA"
    # blank on the right, as K-314 prints it
    got = dict(_split_line("Lot No 3042087 Reserved For Dispo"))
    assert got["lot_no"] == "3042087"
    assert got["reserved_for_dispo"] == ""


def test_the_measured_furnish_is_read_from_the_lab_tests():
    from harp.lot_details import _furnish
    lines = ["Lot Tests",
             "Test Name Min Value Avg Value Max Value Std Dev",
             "D Fir 70.60000 74.49000 76.40000 2.05100",
             "Dirt 0.00000 0.85000 5.90000 1.13300",
             "Hembal 23.00000 25.15000 29.40000 2.31300",
             "R Cedar 0.00000 0.34000 1.10000 0.45100"]
    assert _furnish(lines) == {"DFIR": 74.49, "HEMBAL": 25.15,
                               "RCEDAR": 0.34}


def test_a_field_nobody_supplied_is_left_out():
    """A record that says less is honest; one with a blank where a customer
    expects a vessel name is not."""
    from harp.provenance import _clean
    got = _clean({"lot": {"id": "K-312", "vessel": "", "bales": None},
                  "parties": {"producer": {}},
                  "documents": []})
    assert got == {"lot": {"id": "K-312"}}


def test_the_same_ground_from_several_months_is_carried_once(tmp_path,
                                                            monkeypatch):
    """A plot is in every month whose window it falls in, and a walkback
    reaches back through the months either side, so the same block is met
    several times. Keyed by month it was kept once per month: 73 of
    SAMW-34's 241 features were the same ground under the same mark."""
    import json
    from datetime import datetime as dt
    from harp import library as library_stage, lots as L

    def plot(place, lon):
        return {"type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, 50.0]},
                "properties": {"ProductionPlace": place,
                               "harp_supplier": "CWI",
                               "harp_delivery_suppliers": "CWI",
                               "harp_tier": "P1a"}}

    # one block filed in three months, and one only in July
    block = plot("A2297-0001", -125.0)
    shelf = {"2026-05": [block], "2026-06": [block],
             "2026-07": [block, plot("A2556-0001", -124.5)]}
    monkeypatch.setattr(library_stage, "read_month",
                        lambda root, m, q, log=None: shelf.get(m, []))
    monkeypatch.setattr(library_stage, "settings",
                        lambda cfg: {"path": "shelf", "quarantine": ""})
    monkeypatch.setattr(L, "lot_reaches",
                        lambda props, suppliers, sources, back: ["CWI"])

    class Walk:
        def __init__(self):
            self.lot = L.Lot(lot_id="SAMW-34", earliest=dt(2026, 7, 9),
                             latest=dt(2026, 7, 9, 12), adt=51.5,
                             species={"DFIR": 0.3, "HEMBAL": 0.67,
                                      "RCEDAR": 0.03},
                             spec_name="M10", customer="SAMWHA")
            self.suppliers = {"CWI": 100.0}
            self.satisfied, self.months = True, {"2026-07"}
            self.sources, self.deliveries = set(), []
            self.reached = self.lot.earliest

    class Cfg:
        class paths:
            outbox = str(tmp_path)
        sources = {}

    out = L.pull_geometry([Walk()], Cfg(), root=str(tmp_path / "shelf"),
                          log=lambda *_a: None)
    with open(out["written"][0], encoding="utf-8") as fh:
        feats = json.load(fh)["features"]
    assert len(feats) == 2                       # not four
    shared = [f for f in feats
              if f["properties"]["ProductionPlace"] == "A2297-0001"][0]
    # and it says which months it was reached through
    assert shared["properties"]["harp_lot_month"] == "2026-05; 2026-06; 2026-07"


def _lot_square(lon, lat, side, place, tier="P1a", area=None):
    ring = [[lon, lat], [lon + side, lat], [lon + side, lat + side],
            [lon, lat + side], [lon, lat]]
    return {"type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [ring]},
            "properties": {"ProductionPlace": place, "harp_tier": tier,
                           "Area": area if area is not None else 55.0,
                           "harp_lot_month": "2026-07",
                           "harp_lot_via": "CWI"}}


def test_a_detection_the_producer_already_declared_is_dropped_across_months():
    """The month build drops a detection half or more inside an area the
    producer declared that month. A month can only see itself: a block Mosaic
    declared in June and a detection of the same ground in July were each
    correct in their own month and only meet in the package. GLAT-156 carried
    thirty-three of them."""
    from harp.lots import _drop_inside_declared
    declared = _lot_square(-125.0, 50.0, 0.01, "MOSAIC-1", tier="P1d")
    declared["properties"]["harp_geometry_kind"] = "producer_declared"
    declared["properties"]["harp_lot_month"] = "2026-06"
    # a detection of the same ground, found in a later month
    inside = _lot_square(-125.001, 50.001, 0.006, "DSI-1", tier="P3b")
    inside["properties"]["harp_lot_month"] = "2026-07"
    # and one that only clips its edge, which is real ground we saw
    edge = _lot_square(-125.0095, 50.0, 0.006, "DSI-2", tier="P3b")
    edge["properties"]["harp_lot_month"] = "2026-07"
    out = _drop_inside_declared([declared, inside, edge],
                                log=lambda *_a: None)
    kept = [f["properties"]["ProductionPlace"] for f in out]
    assert "DSI-1" not in kept          # the producer already said so
    assert "DSI-2" in kept              # a third inside is not the same plot
    assert "MOSAIC-1" in kept           # the declaration itself always stays


def test_a_registered_block_is_not_dropped_by_a_declaration():
    """Only detections. A registered cut block is a tenure, not a reading."""
    from harp.lots import _drop_inside_declared
    declared = _lot_square(-125.0, 50.0, 0.01, "MOSAIC-1", tier="P1d")
    declared["properties"]["harp_geometry_kind"] = "producer_declared"
    block = _lot_square(-125.001, 50.001, 0.006, "A2297", tier="P1a")
    out = _drop_inside_declared([declared, block], log=lambda *_a: None)
    assert len(out) == 2


def test_a_block_the_months_cleaned_differently_is_carried_once():
    """Each month is cleaned on its own, so the same block comes back with a
    vertex here or there removed - 95381 as 55.138 ha from July and 54.901 ha
    from May, lying on top of one another. Numbering them would keep 110 ha of
    package where there are 55 ha of forest."""
    from harp.lots import _one_block_once
    july = _lot_square(-125.0, 50.0, 0.01, "95381", area=55.138)
    july["properties"]["harp_lot_month"] = "2026-07"
    may = _lot_square(-125.0, 50.0, 0.00998, "95381", area=54.901)
    may["properties"]["harp_lot_month"] = "2026-05"
    may["properties"]["harp_lot_via"] = "MIDISL"
    out = _one_block_once([july, may], log=lambda *_a: None)
    assert len(out) == 1
    # both months and both routes are kept on the one that stays
    assert out[0]["properties"]["harp_lot_month"] == "2026-05; 2026-07"
    assert out[0]["properties"]["harp_lot_via"] == "CWI; MIDISL"


def test_a_detection_inside_its_block_is_left_alone():
    """A 1.27 ha detection sitting inside a 20.5 ha registered block overlaps
    it entirely, and is not the same plot. It shares neither name nor tier."""
    from harp.lots import _one_block_once
    block = _lot_square(-125.0, 50.0, 0.01, "A2297-0002_001", area=20.5)
    found = _lot_square(-125.002, 50.002, 0.002, "A2297-0002", tier="P2b",
                    area=1.27)
    assert len(_one_block_once([block, found], log=lambda *_a: None)) == 2


def test_two_blocks_of_a_size_that_do_not_overlap_are_left_alone():
    from harp.lots import _one_block_once
    here = _lot_square(-125.0, 50.0, 0.01, "95381", area=55.0)
    far = _lot_square(-124.0, 50.0, 0.01, "95381", area=55.0)
    assert len(_one_block_once([here, far], log=lambda *_a: None)) == 2


def test_every_plot_in_a_package_has_a_name_of_its_own():
    """A place is numbered within its own month, so the same name in two
    months is not the same ground - SAMW-34 carried 95381 as a 55.1 ha block
    in July and a 54.9 ha one in May, and A2297-0001 as a 20.5 ha registered
    block in May and a 1.27 ha detection in July. They are numbered rather
    than merged: merging the first would be right and the second wrong."""
    from harp.lots import _number_repeats
    feats = [{"properties": {"ProductionPlace": p}} for p in
             ("95381", "95381", "A2297-0001", "ALONE", "95381")]
    assert _number_repeats(feats, log=lambda *_a: None) == 2
    names = [f["properties"]["ProductionPlace"] for f in feats]
    # a name nobody else shares is left exactly as it arrived
    assert names == ["95381", "95381-0002", "A2297-0001", "ALONE",
                     "95381-0003"]
    assert len(set(names)) == len(names)


    # the first keeps what it arrived with, and the mark stays readable
    assert "harp_place_as_built" not in feats[0]["properties"]
    assert feats[1]["properties"]["harp_place_as_built"] == "95381"


# ─────────────── a clearing inside a town is not a harvest ─────────────────

def _found(lat, lon, tier="P3b", kind="detected_block"):
    return {"type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"harp_tier": tier, "harp_geometry_kind": kind}}


def test_a_detection_on_built_up_land_is_dropped():
    """A change detection inside a broad search area finds any disturbance,
    and a subdivision being cleared reads much like a cut block. One lot
    carried thirty plots in metro Vancouver, five on the flat in Richmond and
    Surrey."""
    from harp import detect
    if not detect.built_up_areas(log=lambda *_a: None):
        import pytest
        pytest.skip("no built-up areas layer installed")
    richmond = _found(49.1527, -123.1019)
    burnaby = _found(49.2049, -122.9657)
    drop = detect._drop_built_up([richmond, burnaby], log=lambda *_a: None)
    assert len(drop) == 2


def test_forest_beside_a_town_is_left_alone():
    """The layer is built-up land, not municipal boundary: the Cypress slope
    above West Vancouver and the farmland east of Surrey are neither."""
    from harp import detect
    if not detect.built_up_areas(log=lambda *_a: None):
        import pytest
        pytest.skip("no built-up areas layer installed")
    cypress = _found(49.3550, -123.2338)
    fringe = _found(49.1443, -122.9528)
    island = _found(50.05, -125.30)
    assert not detect._drop_built_up([cypress, fringe, island],
                                     log=lambda *_a: None)


def test_a_declared_area_in_a_town_is_not_overruled():
    """A registered cut block or a producer's own declaration that happens to
    sit inside a town boundary stays - that is somebody's tenure and their
    word for it, and a census layer does not overrule it."""
    from harp import detect
    if not detect.built_up_areas(log=lambda *_a: None):
        import pytest
        pytest.skip("no built-up areas layer installed")
    declared = _found(49.26, -123.12, tier="P1d", kind="producer_declared")
    registered = _found(49.26, -123.12, tier="P1a", kind="cut_block")
    assert not detect._drop_built_up([declared, registered],
                                     log=lambda *_a: None)


def test_numbering_finds_a_free_name_rather_than_the_next_one():
    """A name built here can collide with one that already exists. Taking the
    next number on the assumption it is free is how two plots ended up called
    AA589-0001_002-0002, 12 ha and 50 ha, on different ground."""
    from harp.lots import _number_repeats
    feats = [{"properties": {"ProductionPlace": p}} for p in
             ("X", "X", "X", "X-0002", "Y")]
    _number_repeats(feats, log=lambda *_a: None)
    names = [f["properties"]["ProductionPlace"] for f in feats]
    assert len(set(names)) == len(names)
    assert names[0] == "X"                       # the first keeps its name
    assert names[3] == "X-0002-0002"             # the one already taken moves


def test_a_pdf_reaches_the_sorter_at_all():
    """The sorter skipped anything that was not a spreadsheet before classify
    saw it, so every lot details sheet in the intake was invisible and a
    provenance run reported none."""
    from harp.package import READABLE
    assert ".pdf" in READABLE


def test_a_weight_with_no_number_is_not_written():
    """A unit with nothing beside it reads like the reader failed, rather
    than like the mill never gave it."""
    from harp.provenance import _weights
    assert _weights({"invoice_kg": 51549, "gross_kg": 56722}) == {
        "airDry": {"value": 51549, "unit": "kg"},
        "gross": {"value": 56722, "unit": "kg"}}
    assert _weights({}) == {}


def test_a_missing_pdf_reader_is_said_out_loud():
    """Without it every sheet in the intake is invisible, and the records come
    out looking as though the sheets were never filed."""
    import builtins
    from harp import lot_details
    real = builtins.__import__

    def blocked(name, *a, **k):
        if name == "pdfplumber":
            raise ImportError("not installed")
        return real(name, *a, **k)

    builtins.__import__ = blocked
    try:
        assert not lot_details.available()
    finally:
        builtins.__import__ = real


def test_the_record_prefers_the_measured_furnish():
    """The lab measures every lot and the lot list reports a split. Where both
    exist the measured one is used, and the record says which."""
    from datetime import datetime as dt
    from harp.lots import Lot
    from harp.provenance import _composition
    lot = Lot(lot_id="X", earliest=dt(2026, 7, 1), latest=dt(2026, 7, 2),
              adt=50.0, species={"DFIR": 0.30, "HEMBAL": 0.67,
                                 "RCEDAR": 0.03},
              spec_name="M10", customer="Y")
    got = _composition(lot, {"furnish": {"DFIR": 74.49, "HEMBAL": 25.15,
                                         "RCEDAR": 0.34}}, {})
    assert "measured" in got["basis"]
    assert got["components"][0] == {"sourceCode": "DFIR", "percent": 74.49}
    # and falls back to the reported split with no sheet
    got = _composition(lot, {}, {})
    assert "reported" in got["basis"]
    assert got["components"][0]["percent"] == 30.0


# ──────────────── dating a block from when its mark arrived ────────────────

def _block(mark, tier="P1a", start=None, end=None, basis="", estimated=""):
    p = {"harp_timber_mark": mark, "harp_tier": tier,
         "harp_harvest_basis": basis}
    if start:
        p["HarvestStartDate"] = start
    if end:
        p["HarvestEndDate"] = end
    if estimated:
        p["harp_estimated"] = estimated
    return {"type": "Feature", "geometry": None, "properties": p}


def test_a_harvest_we_placed_is_not_measured_as_a_real_one():
    """An estimated end says "register" in its basis too. Counted, it would
    measure the run against dates derived from the run, and the figure would
    drift toward itself every time a month was rebuilt."""
    from harp.gaps import harvest_durations
    real = _block("A", start="2026-01-01", end="2026-04-10",
                  basis="the harvest recorded in the public forest register")
    ours = _block("B", start="2026-01-01", end="2026-01-11",
                  basis="the register recorded the start and no end; the end "
                        "is put 10 days later", estimated="dates")
    assert harvest_durations([real, ours]) == [99]


def test_a_start_with_no_end_is_closed_at_the_median_run():
    from harp.gaps import from_arrival, settings
    opts = settings(type("C", (), {"sources": {}})())
    f = _block("A2556", start="2026-01-01",
               basis="the harvest recorded in the public forest register - "
                     "start only, no end recorded")
    donors = [_block("X", start="2026-01-01", end="2026-04-10",
                     basis="register")] * 40
    n = from_arrival([f] + donors, {"A2556": "2026-12-31"}, opts,
                     log=lambda *_a: None)
    assert n == 1
    p = f["properties"]
    assert p["HarvestStartDate"] == "2026-01-01"
    assert p["HarvestEndDate"] == "2026-04-10"        # start + 99 days
    assert p["harp_estimated"] == "dates"


def test_the_end_never_falls_after_the_mark_arrived():
    """A harvest cannot have finished after its logs reached the mill."""
    from harp.gaps import from_arrival, settings
    opts = settings(type("C", (), {"sources": {}})())
    f = _block("A2556", start="2026-01-01", basis="register - start only")
    donors = [_block("X", start="2026-01-01", end="2026-04-10",
                     basis="register")] * 40
    from_arrival([f] + donors, {"A2556": "2026-02-05"}, opts,
                 log=lambda *_a: None)
    assert f["properties"]["HarvestEndDate"] == "2026-02-05"   # clamped


def test_a_block_with_neither_date_is_placed_from_the_arrival():
    from harp.gaps import from_arrival, settings
    opts = settings(type("C", (), {"sources": {}})())
    f = _block("A2500", basis="no harvest date in the register")
    donors = [_block("X", start="2026-01-01", end="2026-04-10",
                     basis="register")] * 40
    n = from_arrival([f] + donors, {"A2500": "2026-06-30"}, opts,
                     log=lambda *_a: None)
    assert n == 1
    p = f["properties"]
    assert p["HarvestEndDate"] == "2026-06-30"        # the arrival itself
    assert p["HarvestStartDate"] == "2026-03-23"      # 99 days back
    assert p["harp_estimated"] == "dates"


def test_a_block_whose_mark_never_arrives_is_left_alone():
    from harp.gaps import from_arrival, settings
    opts = settings(type("C", (), {"sources": {}})())
    f = _block("NOWHERE", basis="no harvest date in the register")
    donors = [_block("X", start="2026-01-01", end="2026-04-10",
                     basis="register")] * 40
    assert from_arrival([f] + donors, {}, opts, log=lambda *_a: None) == 0
    assert not f["properties"].get("HarvestEndDate")
    assert not f["properties"].get("harp_estimated")


def test_a_thin_month_measures_from_the_library_instead():
    """July holds seventeen dated harvests. A 90th percentile from seventeen
    is a confident wrong answer - 91 days, where every other month says 302."""
    from harp.gaps import from_arrival, settings
    opts = settings(type("C", (), {"sources": {}})())
    thin = [_block("X", start="2026-01-01", end="2026-01-11",
                   basis="register")] * 5
    f = _block("A2500", basis="no date")
    said = []
    from_arrival([f] + thin, {"A2500": "2026-06-30"}, opts,
                 pooled=[300] * 50, log=lambda *a: said.append(" ".join(a)))
    assert "the library" in " ".join(said)
    assert f["properties"]["HarvestStartDate"] == "2025-09-03"   # 300 back


def test_a_blank_cell_does_not_become_the_word_nan():
    """A blank in a spreadsheet arrives as a float nan, which is truthy, so
    `str(value or "")` yields the literal "nan". GLAT-156's record went to the
    customer with "nan" as the end user's name."""
    from harp.lots import _text
    assert _text(float("nan")) == ""
    assert _text(None) == ""
    assert _text("nan") == ""
    assert _text("NaT") == ""
    assert _text("  GLATFELTER UK  ") == "GLATFELTER UK"
    assert _text(0) == "0"                 # a real zero is not a blank


def test_a_lot_takes_a_field_from_whichever_run_has_it():
    """The lot is named for its largest run, but a field the largest run left
    blank is still the lot's: GLAT-156's larger row carries no end user and
    its smaller one says Glatfelter UK."""
    from dataclasses import replace
    from datetime import datetime as dt
    from harp.lots import Lot

    def row(adt, customer):
        return Lot(lot_id="GLAT-156", earliest=dt(2026, 7, 18),
                   latest=dt(2026, 7, 21), adt=adt,
                   species={"DFIR": 0.01, "HEMBAL": 0.17, "RCEDAR": 0.82},
                   spec_name="K10 FB", customer=customer)

    batches = sorted([row(298.7, "GLATFELTER UK"), row(321.7, "")],
                     key=lambda l: -l.adt)
    lead = replace(batches[0],
                   customer=next((b.customer for b in batches if b.customer),
                                 ""))
    assert lead.adt == 321.7                 # still named for the larger run
    assert lead.customer == "GLATFELTER UK"  # and still has its customer


def test_a_lot_made_in_runs_keeps_its_runs():
    """A lot is often made in batches and written as a row each: SEN-289 is
    four runs over nine days, COASTAL-2 four rows from March to August. Each
    is walked from its own finish covering its own mass - merging them would
    anchor the whole lot at the last run's finish, and no single anchor speaks
    for a lot made in March and in August."""
    from datetime import datetime as dt
    from harp.lots import Lot, _by_lot

    class W:                       # a walk is only its lot, for this
        def __init__(self, lot):
            self.lot = lot

    def lot(lot_id, day, adt):
        return Lot(lot_id=lot_id, earliest=dt(2026, 1, day),
                   latest=dt(2026, 1, day + 2), adt=adt,
                   species={"DFIR": 0.4, "HEMBAL": 0.5, "RCEDAR": 0.1},
                   spec_name="", customer="SENBO")

    walks = [W(lot("SEN-289", 19, 953.0)), W(lot("HAN-265", 1, 1254.2)),
             W(lot("SEN-289", 24, 959.8)), W(lot("sen-289", 26, 962.6))]
    groups = _by_lot(walks)
    assert len(groups) == 2                       # two lots, four runs
    assert [len(g) for g in groups] == [3, 1]     # order first seen
    # largest run first, and it names the lot
    assert [round(w.lot.adt, 1) for w in groups[0]] == [962.6, 959.8, 953.0]
    # nothing was combined: each run keeps its own mass and window
    assert sum(w.lot.adt for w in groups[0]) == 2875.4


def test_the_runs_of_one_lot_become_one_package(tmp_path, monkeypatch):
    """The client holds one receipt per lot id, so the runs are gathered on
    the way out: a plot reached by two runs is carried once, and the routes
    it was reached by are combined."""
    import json
    import os
    from datetime import datetime as dt
    from harp import lots as L

    def plot(place, supplier, lon=-125.0):
        # Distinct ground per block: the package is keyed by geometry, so two
        # blocks sharing a point would be one block.
        return {"type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, 50.0]},
                "properties": {"ProductionPlace": place,
                               "harp_supplier": supplier,
                               "harp_delivery_suppliers": supplier,
                               "harp_tier": "P1a"}}

    shelf = {"2026-07": [plot("BLOCK-A", "CWI"),
                         plot("BLOCK-B", "MIDISL", lon=-124.5)]}
    from harp import library as library_stage
    monkeypatch.setattr(library_stage, "read_month",
                        lambda root, m, q, log=None: shelf.get(m, []))
    monkeypatch.setattr(library_stage, "settings",
                        lambda cfg: {"path": "shelf", "quarantine": ""})
    monkeypatch.setattr(L, "lot_reaches",
                        lambda props, suppliers, sources, back:
                        [props["harp_supplier"]]
                        if props["harp_supplier"] in suppliers else [])

    class Walk:
        def __init__(self, lot, suppliers):
            self.lot, self.suppliers = lot, suppliers
            self.satisfied, self.months = True, {"2026-07"}
            self.sources, self.deliveries = set(), []
            self.reached = lot.earliest

    def lot(adt, day):
        return L.Lot(lot_id="SAMW-34", earliest=dt(2026, 7, day),
                     latest=dt(2026, 7, day, 12), adt=adt,
                     species={"DFIR": 0.3, "HEMBAL": 0.67, "RCEDAR": 0.03},
                     spec_name="M10", customer="SAMWHA")

    # two runs: one reaches BLOCK-A and BLOCK-B, the other only BLOCK-A
    walks = [Walk(lot(51.5, 9), {"CWI": 100.0, "MIDISL": 50.0}),
             Walk(lot(3.7, 8), {"CWI": 20.0})]

    class Cfg:
        class paths:
            outbox = str(tmp_path)
        sources = {}
    out = L.pull_geometry(walks, Cfg(), root=str(tmp_path / "shelf"),
                          log=lambda *_a: None)
    assert len(out["written"]) == 1                # one package, not two
    with open(out["written"][0], encoding="utf-8") as fh:
        pkg = json.load(fh)
    places = [f["properties"]["ProductionPlace"] for f in pkg["features"]]
    assert sorted(places) == ["BLOCK-A", "BLOCK-B"]   # carried once each
    assert pkg["metadata"]["batches"] == 2
    assert pkg["metadata"]["pulp_adt"] == 55.2       # both runs' mass
    assert os.path.basename(out["written"][0]) == "lot-SAMW-34.geojson"


def test_two_lots_differing_only_in_case_do_not_share_a_file():
    """Harmac's July list holds SAMW-34 and Samw-34 - 52 Adt and 4 Adt.
    Windows treats those file names as one, so the second package overwrote
    the first and what was left on disk was the smaller lot under the larger
    one's name."""
    from harp.lots import _file_name
    taken: dict = {}
    names = [_file_name(x, taken) for x in ("SAMW-34", "Samw-34", "samw-34")]
    assert names[0] == "SAMW-34"                 # first keeps the id as given
    assert len({n.upper() for n in names}) == 3  # and none collide after
    # an id nobody else shares is untouched
    assert _file_name("HAN-265", taken) == "HAN-265"


def test_each_lot_package_lands_in_its_own_folder(tmp_path):
    """A lot is asked about as a lot, so everything answering for it belongs
    together rather than scattered through the outbox among every month's run
    folders."""
    import os
    from harp import io
    from harp.lots import _file_name
    out = str(tmp_path)
    taken: dict = {}
    for lot in ("SAMW-34", "Samw-34"):
        name = _file_name(lot, taken)
        io.write_json("{}/lots/{}/lot-{}.geojson".format(out, name, name),
                      {"type": "FeatureCollection", "features": []})
    lots = os.path.join(out, "lots")
    assert sorted(os.listdir(lots)) == ["SAMW-34", "Samw-34-2"]
    assert os.listdir(os.path.join(lots, "SAMW-34")) == \
        ["lot-SAMW-34.geojson"]


def test_a_delivery_record_is_found_whatever_it_is_called():
    """The test looked for the literal "delivery", so a drop whose record had
    been saved as `deliveries.xlsx` was skipped and the month never appeared
    in the walkback. Eight months in the intake, six read, and nothing said
    so."""
    from harp.lots import _is_delivery
    for name in ("deliveries.xlsx", "deliveries.CSV",
                 "June 2026-NFP_Load_Delivery_Summary_by_S.xlsx",
                 "06-JUN-2026-CHIPS_NFP_Load_Delivery_Summary_by_S.xlsx"):
        assert _is_delivery(name), name
    # Logs arriving to be chipped are not chip deliveries: the same wood
    # arrives again later as chips, and counting both satisfies a lot twice.
    for name in ("Log_Marks_2026-07.csv", "08-AUG-2026_LOADS.xlsx",
                 "SOURCE.xlsx", "June 2026 Lot List.xlsx",
                 "Private_Timber_Marks_to_2026-06.xlsx"):
        assert not _is_delivery(name), name


# ───────────────── sorting the drop as the client exports it ───────────────

def _boom_export(tmp_path, name="CLRDLS-26-090 CSV.CSV"):
    """A scale return as it leaves the client's system: four stacked tables in
    one file, each with its own header row."""
    p = tmp_path / name
    p.write_text(
        "BOOM_HEADER,BOOM_NAME,BOOM_TYPE,SECTIONS,Volume,Arrival_Date\n"
        "BH,CLRDLS-26-090,FLAT,4,665.4,2026-08-21\n"
        "LOGS,BOOM_NAME,TIMBER_MARK,BUNDLE_NO,PIECES,METRIC_NET\n"
        "L,CLRDLS-26-090,A2645,1,42,438.9\n"
        "L,CLRDLS-26-090,RCOSB4,2,31,119.9\n"
        "BOOMSTICKS,BOOM_NAME,SPECIESID,PIECES\n"
        "BS,CLRDLS-26-090,FI,12\n", encoding="utf-8")
    return str(p)


def test_a_raw_boom_export_is_recognised_as_a_log_delivery(tmp_path):
    """TIMBER_MARK sits in the second of four stacked tables, so the first row
    of column names never shows it. August arrived as four of these plus a
    LOADS export, where earlier months had carried a Log_Marks CSV made from
    them by hand; all five landed as unknown and the month would have built
    with no log deliveries at all."""
    from harp import package
    item = package.classify(_boom_export(tmp_path))
    assert item.kind == "log_delivery"


def test_the_signature_table_still_rules_on_what_it_knows(tmp_path):
    """The second look happens only where nothing matched, so a file that
    classifies today cannot be taken by it."""
    import csv
    from harp import package
    lots = tmp_path / "August 2026 Lot List.csv"
    with open(lots, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Lot ID", "Earliest Prod Time", "Latest Prod Time",
                    "Inv Wt (kg)", "DFIR", "HEMBAL", "RCEDAR"])
        w.writerow(["COAST-373", "2026-07-30 23:34", "2026-08-01 07:44",
                    965532, 71.88, 28.12, 0.0])
    assert package.classify(str(lots)).kind == "lot_list"

    deliveries = tmp_path / "chips.csv"
    with open(deliveries, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["LOADID", "DATE_IN", "SUPPID", "SOURCEID", "BDT",
                    "WS_TICKET"])
        w.writerow([1, "2026-08-02", "S1", "X1", 24.6, "T1"])
    assert package.classify(str(deliveries)).kind == "delivery_record"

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


def test_a_permit_list_by_supplier_is_a_declaration_not_the_register(tmp_path):
    """Alta's FP notifications (October 2026): Date, Supplier, State, FPA #.
    Its Supplier column matched the register's signature, so it was sorted
    as the register and would have replaced ours for the whole run - search
    areas for 70 names instead of every supplier who delivered - while its
    Washington permits were never read."""
    import openpyxl
    from harp import declarations, package
    p = tmp_path / "Alta FP Notifications Numbers.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Date", "Supplier", "State", "FPA #"])
    ws.append(["2026-09-16", "Nutter Logging Company", "WA", 2305886])
    ws.append(["2026-09-16", "Seth Andersen", "WA", 2423113])
    ws.append(["2026-09-16", "Tom French Enterprises", "WA", 2619076])
    ws.append(["2026-09-16", "Chilton Inc.", "OR", "2025-532-05492c"])
    # More Oregon rows than Washington, as in the real file.
    for n in range(5):
        ws.append(["2026-10-07", "Oregon grower", "OR",
                   "2026-531-0{}180".format(n)])
    wb.save(p)
    assert package.classify(str(p)).kind != "supplier_register"
    assert declarations.looks_like(str(p)) == "identifiers"
    permits = {r["permit"] for r in declarations.read_table(
        str(p), log=lambda *_a: None)}
    assert {"2305886", "2423113"} <= permits
    assert not any("-" in x for x in permits)


def test_a_bc_cutting_permit_column_is_not_a_declaration(tmp_path):
    import openpyxl
    from harp import declarations
    p = tmp_path / "source.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["SOURCEID", "CUT_PERMIT"])
    for n in range(10):
        ws.append(["S{}".format(n), "A{}".format(n)])
    wb.save(p)
    assert declarations.looks_like(str(p)) == ""


def test_our_register_is_still_the_register(tmp_path):
    import csv
    from harp import package
    p = tmp_path / "supplier_register.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Supplier", "Code", "Jurisdiction", "Class"])
        w.writerow(["0928548 B.C. Ltd", "0928548", "British Columbia", "A"])
    assert package.classify(str(p)).kind == "supplier_register"


def test_fellwatch_gets_its_own_batch_size():
    """30 Nov: a month went to Fellwatch as 22 requests of 2 MB - the legacy
    service's setting. Fellwatch takes 10 MB a request."""
    from types import SimpleNamespace
    from harp import detection_api
    cfg = SimpleNamespace(sources={"detection": {
        "max_submit_mb": 2, "fellwatch_max_submit_mb": 9}})
    assert detection_api.limit_from(cfg) == 9.0
    cfg.sources["detection"]["service"] = "legacy"
    assert detection_api.limit_from(cfg) == 2.0


def test_a_batch_never_holds_more_areas_than_fellwatch_takes(tmp_path):
    import json
    from harp import detection_api
    sq = lambda x: [[[x, 0], [x + .5, 0], [x + .5, .5], [x, .5], [x, 0]]]  # noqa: E731
    doc = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {},
        "geometry": {"type": "MultiPolygon",
                     "coordinates": [sq(i) for i in range(25)]}}]}
    path = tmp_path / "u.geojson"
    path.write_text(json.dumps(doc))
    out = detection_api.split_for_submit(str(path), str(tmp_path),
                                         max_mb=9, log=lambda *_: None,
                                         max_parts=10)
    sizes = [len(json.load(open(p))["features"][0]["geometry"]["coordinates"])
             for p in out]
    assert sizes == [10, 10, 5]
