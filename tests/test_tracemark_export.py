"""The TraceMark exporter: three tables, each harvest area once.

The tables are TraceMark's own (`harp/reference/tracemark/`). The tests below
hold the exporter to the three things that went wrong before or would go
wrong silently: geometry repeated across months and suppliers, a lot naming
batches that do not exist, and dates sliced rather than parsed.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

_spec = importlib.util.spec_from_file_location(
    "tracemark_export", os.path.join(ROOT, "tools", "tracemark_export.py"))
tmx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmx)

from harp import tracemark_schema as tms                         # noqa: E402

ADDED = "2026-10-20 12:00:00"


def square(x0, y0, d=0.01):
    return {"type": "Polygon", "coordinates": [[
        [x0, y0], [x0 + d, y0], [x0 + d, y0 + d], [x0, y0 + d], [x0, y0]]]}


def item(month, geom, place="GR2108-0001_001", tier="P1a", area="10",
         suppliers=("MIDISL",), n=0):
    import json
    props = {"ProductionPlace": place, "harp_tier": tier, "Area": area,
             "harp_delivery_suppliers": json.dumps(list(suppliers)),
             "ProducerCountry": "CA", "harp_jurisdiction": "BC"}
    return {"month": month, "n": n, "props": props,
            "feature": {"type": "Feature", "geometry": geom,
                        "properties": props},
            "gkey": tmx.geom_key(geom)}


# ── dates ──────────────────────────────────────────────────────────────────

def test_dates_are_parsed_not_sliced():
    """`str(value)[:10]` turned "7/4/2026 14:32" into "7/4/2026 1" and
    "17-Jul-2026" into "17-Jul-202"."""
    from datetime import datetime
    assert tmx.iso_date("7/4/2026 14:32") == "2026-07-04"
    assert tmx.iso_date(datetime(2026, 8, 2)) == "2026-08-02"
    assert tmx.iso_date("17-Jul-2026") == "2026-07-17"
    assert tmx.iso_date("31-Aug-2026 onan STATES") == "2026-08-31"


def test_an_unreadable_date_is_empty_rather_than_a_guess():
    for bad in ("", None, "nan", "NaT", "not a date", "0, 2026 Na STATES"):
        assert tmx.iso_date(bad) == "", bad


# ── the schema ─────────────────────────────────────────────────────────────

def test_the_three_tables_are_traceMarks_own():
    for t in tms.TABLES:
        assert tms.columns(t), t
    assert "production_batch_keys" in tms.columns("production_batch")
    assert "sces" in tms.columns("production_batch")
    assert "custom_fields" in tms.columns("sce_base")


def test_the_check_finds_what_a_load_would_reject():
    good = {"batch_id": "L1", "supplier_code": "", "created_at": ADDED,
            "created_by": "harp"}
    assert tms.check("production_batch", good) == []
    assert tms.check("production_batch", {**good, "batch_id": None})
    assert tms.check("production_batch", {**good, "invented": 1})
    assert tms.check("production_batch", {**good, "start_date": "9/1/2026"})
    assert tms.check("production_batch", {**good, "sces": {"id": "x"}})


# ── one harvest area, one row ──────────────────────────────────────────────

def test_the_same_ground_in_two_months_and_two_suppliers_is_one_entity():
    g = square(-124, 49)
    items = [item("2026-07", g, suppliers=("MIDISL",)),
             item("2026-08", g, suppliers=("DCT", "MIDISL"))]
    ents, changes = tmx.build_entities(items, log=lambda *_: None)
    assert len(ents) == 1 and not changes
    assert items[0]["sce_id"] == items[1]["sce_id"]


def test_a_block_cleaned_differently_is_one_entity_with_its_latest_outline():
    a = square(-124, 49)
    b = {"type": "Polygon", "coordinates": [[
        [-124, 49], [-123.99, 49], [-123.99, 49.01], [-123.9999, 49.01],
        [-124, 49.01], [-124, 49]]]}
    items = [item("2026-06", a, area="10.0"), item("2026-07", b, area="9.9")]
    ents, changes = tmx.build_entities(items, log=lambda *_: None)
    assert len(ents) == 1
    (ent,) = ents.values()
    assert ent["latest"]["month"] == "2026-07"
    assert changes and changes[0]["kept"] == "2026-07"


def test_a_different_shape_under_the_same_name_is_a_different_entity():
    items = [item("2026-07", square(-124, 49)),
             item("2026-07", square(-120, 50), n=1)]
    ents, _ = tmx.build_entities(items, log=lambda *_: None)
    assert len(ents) == 2


def test_the_key_does_not_depend_on_read_order():
    g1, g2 = square(-124, 49), square(-120, 50)
    one = [item("2026-07", g1), item("2026-08", g2, place="X", n=1)]
    two = list(reversed([item("2026-07", g1), item("2026-08", g2, place="X",
                                                   n=1)]))
    k1, _ = tmx.build_entities(one, log=lambda *_: None)
    k2, _ = tmx.build_entities(two, log=lambda *_: None)
    assert sorted(k1) == sorted(k2)


# ── batches ────────────────────────────────────────────────────────────────

def test_inbound_batches_are_supplier_month_with_a_p1_subset():
    items = [item("2026-07", square(-124, 49), tier="P1a",
                  suppliers=("midisl",)),
             item("2026-07", square(-120, 50), place="D1", tier="P3b",
                  suppliers=("MIDISL",), n=1)]
    tmx.build_entities(items, log=lambda *_: None)
    b = tmx.inbound_batches(items)
    assert len(b[("MIDISL", "MIDISL:2026-07")]) == 2
    assert len(b[("MIDISL", "MIDISL:2026-07:P1")]) == 1


def test_a_month_behind_the_walk_contributes_its_p1_batch_only():
    batches = {("A", "A:2026-08"): {"x"}, ("A", "A:2026-07:P1"): {"y"},
               ("A", "A:2026-07"): {"y", "z"}}
    keys, missing = tmx.lot_keys([({"A"}, {"2026-08"})], batches,
                                 {"2026-07", "2026-08"})
    assert keys == {("A", "A:2026-08"), ("A", "A:2026-07:P1")}
    assert not missing


def test_a_month_walked_by_one_run_is_named_in_full():
    batches = {("A", "A:2026-08"): {"x"}, ("A", "A:2026-07:P1"): {"y"},
               ("A", "A:2026-07"): {"y", "z"}}
    keys, _ = tmx.lot_keys([({"A"}, {"2026-08"}), ({"A"}, {"2026-07"})],
                           batches, {"2026-07", "2026-08"})
    assert ("A", "A:2026-07") in keys and ("A", "A:2026-07:P1") not in keys


def test_a_supplier_with_no_areas_is_reported_not_invented():
    keys, missing = tmx.lot_keys([({"GHOST"}, {"2026-08"})], {}, {"2026-08"})
    assert not keys and missing == {"GHOST"}


# ── shipments ──────────────────────────────────────────────────────────────

LOT = {"batch_id": "HAN-267:2026-09", "lot": "HAN-267", "month": "2026-09",
       "start": "2026-09-01", "end": "2026-09-08", "grade": "M10C FB",
       "customer": "HANSOL", "dispositions": ["HP075233-001"],
       "keys": [("MIDISL", "MIDISL:2026-09")], "short": False}

ADVICE = {"lot": "HAN-267", "order_no": "HP075233-001",
          "ship_date": "9/20/2026", "admt": 1228.966, "pulp_spec": "M10C FB",
          "customer_po": "95231151", "voyage_code": "SWIFT ARROW V.2606",
          "ship_to": "HANSOL PAPER CO., LTD., SEOUL, KOREA, 100-192"}


def test_a_shipment_names_its_lot_and_fits_the_table():
    dest = tmx.destinations([ADVICE])
    rows, unmatched = tmx.shipment_rows([ADVICE], [LOT], dest, ADDED)
    assert not unmatched
    (row,) = rows
    assert row["production_batch_keys"] == [
        {"batch_id": "HAN-267:2026-09", "supplier_code": ""}]
    assert row["to_country_code"] == "KR"
    assert row["item_weight"] == 1228966.0
    assert tms.check("transaction", row) == []


def test_a_reused_lot_id_is_matched_by_its_mill_order():
    earlier = {**LOT, "batch_id": "HAN-267:2026-05", "month": "2026-05",
               "end": "2026-05-10", "dispositions": ["HP000001-001"]}
    rows, _ = tmx.shipment_rows([ADVICE], [earlier, LOT],
                                tmx.destinations([ADVICE]), ADDED)
    assert rows[0]["production_batch_keys"][0]["batch_id"] == \
        "HAN-267:2026-09"


def test_a_digital_advice_is_preferred_over_a_scan_for_the_destination():
    scan = {**ADVICE, "ship_to": "HANSOL PAPER CO,, LTD. Noe woo",
            "scanned": True}
    dest = tmx.destinations([scan, ADVICE])
    assert dest["HAN"]["name"].endswith("100-192")
    assert dest["HAN"]["key"] == "HARMAC:DEST:HAN"


# ── references ─────────────────────────────────────────────────────────────

def test_a_batch_naming_a_missing_entity_or_batch_is_caught():
    sce = [tmx.sce_row("A~1", "HARP", "HarvestArea", "A", None,
                       added=ADDED)]
    pb = [{"batch_id": "S:2026-09", "supplier_code": "S",
           "sces": [{"source": "HARP", "type": "HarvestArea", "id": "B~2"}],
           "production_batch_keys": []},
          {"batch_id": "L:2026-09", "supplier_code": "",
           "sces": [], "production_batch_keys": [
               {"batch_id": "T:2026-09", "supplier_code": "T"}]}]
    problems = tmx.check_references(sce, pb, [])
    assert len(problems) == 2


def test_there_is_no_digester_and_no_vestigial_table():
    assert not hasattr(tmx, "DIGESTER")
    assert not hasattr(tmx, "SCE_LINKAGES")
    assert not hasattr(tmx, "production_transactions")


# ── what TraceMark asked for, 23 October ───────────────────────────────────

def test_suppliers_are_the_supplier_type():
    """An entity type with Supplier in it is what TraceMark's Suppliers module
    lists."""
    assert tmx.SUPPLY_SOURCE == "Supplier"


def test_regions_are_left_to_the_geo_match_where_there_is_geometry():
    rows = [tmx.sce_row("A~1", "HARP", "HarvestArea", "A", square(-124, 49),
                        "CA", "BRITISH COLUMBIA", "a permit name", [], ADDED),
            tmx.sce_row("HARMAC:PILE:SPF", "", "ChipPile", "SPF", None,
                        "CA", "BRITISH COLUMBIA", "x", [], ADDED)]
    assert tmx.regions_for_tracemark(rows) == 1
    assert (rows[0]["country"], rows[0]["province"], rows[0]["district"]) \
        == (None, None, None)
    assert (rows[1]["country"], rows[1]["province"], rows[1]["district"]) \
        == ("CA", "BC", None)


def test_each_harvest_area_links_to_every_supplier_that_reaches_it():
    g = square(-124, 49)
    items = [item("2026-07", g, suppliers=("MIDISL",)),
             item("2026-08", g, suppliers=("DCT", "GHOST"))]
    ents, _ = tmx.build_entities(items, log=lambda *_: None)
    rows = tmx.harvest_area_rows(ents, ADDED)
    got = tmx.supplier_linkages(rows, ents, {"MIDISL", "DCT"})
    assert rows[0]["linkages"] == [
        {"dest_type": "Supplier", "dest_source": "DCT", "dest_id": "DCT"},
        {"dest_type": "Supplier", "dest_source": "MIDISL", "dest_id": "MIDISL"}]
    assert got["suppliers_without_entity"] == ["GHOST"]
    assert tms.check("sce_base", rows[0]) == []


def test_areas_and_suppliers_link_to_the_piles_their_loads_fed():
    g, h = square(-124, 49), square(-123, 49)
    items = [item("2026-07", g, suppliers=("MIDISL",)),
             item("2026-08", h, suppliers=("DCT",))]
    ents, _ = tmx.build_entities(items, log=lambda *_: None)
    rows = tmx.harvest_area_rows(ents, ADDED)
    sup = tmx.sce_row("MIDISL", "MIDISL", "Supplier", "Mid Island", None,
                      "CA", "BC", "", [], ADDED)
    rows.append(sup)
    tmx.supplier_linkages(rows, ents, {"MIDISL", "DCT"})
    fed = {("MIDISL", "2026-07"): {"HemBal", "DouglasFir"},
           ("MIDISL", "2026-08"): {"SPF"},
           ("DCT", "2026-07"): {"SPF"}}
    got = tmx.pile_linkages(rows, ents, fed)
    area_g = next(r for r in rows if r["sce_type"] == "HarvestArea"
                  and "MIDISL" in str(r["linkages"]))
    piles = [l["dest_id"] for l in area_g["linkages"]
             if l["dest_type"] == "ChipPile"]
    # July's MIDISL loads only - not August's SPF, and not DCT's July
    assert piles == ["HARMAC:PILE:DouglasFir", "HARMAC:PILE:HemBal"]
    assert area_g["linkages"][0]["dest_type"] == "Supplier"
    assert [l["dest_id"] for l in sup["linkages"]] == [
        "HARMAC:PILE:DouglasFir", "HARMAC:PILE:HemBal", "HARMAC:PILE:SPF"]
    assert got == {"harvest_areas_linked": 1, "suppliers_linked": 1}
    for r in rows:
        assert tms.check("sce_base", r) == []


# ───────────── ids survive a rerun (October 2026, 25 Nov) ───────────────

def test_an_outline_exported_before_keeps_its_id_when_its_place_is_renumbered():
    """Taking one detection out of a rerun renumbered the repeated place
    names after it - EU4371-0003 became -0002 - and 339 identical areas
    would have gone to TraceMark as new entities."""
    g = square(-124.0, 49.0)
    first, _ = tmx.build_entities([item("2026-10", g, place="EU4371-0003")])
    (old_id,) = first
    known = {tmx.geom_hash(tmx.geom_key(g)): old_id}
    again, _ = tmx.build_entities([item("2026-10", g, place="EU4371-0002")],
                                  known=known)
    assert list(again) == [old_id]


def test_a_new_outline_gets_a_new_id_and_is_recorded(tmp_path):
    g1, g2 = square(-124.0, 49.0), square(-125.0, 50.0)
    ents, _ = tmx.build_entities([item("2026-10", g1, place="A")])
    path = str(tmp_path / "ids.json")
    known = {}
    assert tmx.save_ids(path, known, ents) == 1
    known = tmx.load_ids(path)
    ents2, _ = tmx.build_entities([item("2026-10", g1, place="A-0002"),
                                   item("2026-10", g2, place="B", n=1)],
                                  known=known)
    assert list(ents)[0] in ents2
    assert len(ents2) == 2
    assert tmx.save_ids(path, known, ents2) == 1
    assert len(tmx.load_ids(path)) == 2


def test_no_record_builds_ids_as_before():
    g = square(-124.0, 49.0)
    a, _ = tmx.build_entities([item("2026-10", g, place="P")])
    b, _ = tmx.build_entities([item("2026-10", g, place="P")], known={})
    assert list(a) == list(b) == ["P~" + tmx.short_hash(tmx.geom_key(g))]


def test_a_new_scan_does_not_rename_where_old_shipments_went():
    """Two later Hankuk scans read 'MEG.' for 'MFG,' and, being a character
    longer, renamed the destination - changing two shipments already sent."""
    adv = [
        {"lot": "HANK-100", "ship_date": "2026-09-14", "scanned": True,
         "ship_to": "HANKUK PAPER MFG, CO., LTD."},
        {"lot": "HANK-101", "ship_date": "2026-09-20", "scanned": True,
         "ship_to": "HANKUK PAPER MFG, CO., LTD."},
        {"lot": "HANK-102", "ship_date": "2026-10-27", "scanned": True,
         "ship_to": "HANKUK PAPER MEG. CO., LTD."},
        {"lot": "HANK-103", "ship_date": "2026-10-27", "scanned": True,
         "ship_to": "HANKUK PAPER MEG. CO., LTD.."},
    ]
    d = tmx.destinations(adv)
    assert d[tmx.family("HANK-100")]["name"] == "HANKUK PAPER MFG, CO., LTD."


def test_a_typed_advice_still_beats_scans():
    adv = [{"lot": "HAN-1", "ship_date": "2026-01-01", "scanned": True,
            "ship_to": "HANS0L PAPER"},
           {"lot": "HAN-2", "ship_date": "2026-05-01", "scanned": False,
            "ship_to": "HANSOL PAPER CO., LTD."}]
    assert tmx.destinations(adv)[tmx.family("HAN-1")]["name"] == \
        "HANSOL PAPER CO., LTD."
