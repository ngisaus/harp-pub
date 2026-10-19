"""The TraceMark exporter's two silent arithmetic failures, and the silo.

Both of these produced plausible numbers in every column, which is why
neither was caught by looking at the output. The first sliced dates and the
slice was correct for two months in three. The second wrote the lot's pulp
weight where chip mass belonged, understating every chip figure by about 40%
while still balancing against the lot - because it balanced against the wrong
quantity.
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


# ── dates ──────────────────────────────────────────────────────────────────

def test_a_csv_month_is_not_sliced_into_nonsense():
    """July's delivery record is a CSV, so pandas hands back a string.

    `str(value)[:10]` turned "7/4/2026 14:32" into "7/4/2026 1" on all 3,047
    of that month's rows, in a field the schema marks NOT NULL.
    """
    assert tmx.iso_date("7/4/2026 14:32") == "2026-07-04"
    assert tmx.iso_date("7/4/2026") == "2026-07-04"
    assert tmx.iso_date("12/31/2026 23:59") == "2026-12-31"


def test_an_xlsx_month_still_works():
    """The case the slice got right, which is why it survived so long."""
    from datetime import datetime
    assert tmx.iso_date(datetime(2026, 8, 2, 0, 0)) == "2026-08-02"
    assert tmx.iso_date("2026-08-02 00:00:00") == "2026-08-02"
    assert tmx.iso_date("2026-08-02") == "2026-08-02"


def test_an_advice_keeps_its_year():
    """`17-Jul-2026`[:10] is `17-Jul-202`. The year was being cut in half."""
    assert tmx.iso_date("17-Jul-2026") == "2026-07-17"
    assert tmx.iso_date("07-Aug-2026") == "2026-08-07"


def test_ocr_bleed_after_the_date_is_tolerated():
    """A scanned advice reads the column beside the date into it:
    `31-Aug-2026 onan STATES`. The date part is still a date."""
    assert tmx.iso_date("31-Aug-2026 onan STATES") == "2026-08-31"


def test_an_unreadable_date_is_empty_rather_than_a_guess():
    """A missing date is rejected at ingestion. A wrong one gets published."""
    for bad in ("", None, "nan", "NaT", "not a date", "0, 2026 Na STATES"):
        assert tmx.iso_date(bad) == "", bad


# ── chip mass ──────────────────────────────────────────────────────────────

def test_chips_weigh_more_than_the_pulp_they_make():
    """The bug, stated as the thing that should have been obvious.

    NAK-3 is 26.944 ADT of pulp, 73.6% D Fir and 26.4% Hembal by measured
    furnish. The exporter wrote 26,944 kg of chips for it - the lot's own
    weight, apportioned by furnish. A kraft mill runs nearer two to one.
    """
    shares = {"DFIR": 19831 / 26944, "HEMBAL": 7113 / 26944}
    got = tmx.chip_bdt(26.944, shares)
    total = sum(got.values())
    assert total > 26.944 * 1.5, total
    assert round(total, 1) == 44.6, total
    # Per species, because the factors differ by more than half and the sum
    # cannot be apportioned after the fact.
    assert round(got["DFIR"], 1) == 32.0
    assert round(got["HEMBAL"], 1) == 12.6


def test_cedar_takes_more_volume_than_fir_for_the_same_pulp():
    """7.75 m3 per ADT against 5.00. Apportioning a total would lose this."""
    fir = tmx.chip_bdt(100.0, {"DFIR": 1.0})["DFIR"]
    cedar = tmx.chip_bdt(100.0, {"RCEDAR": 1.0})["RCEDAR"]
    assert cedar > fir * 1.5, (fir, cedar)


def test_the_factors_are_harps_own_and_not_a_copy():
    """If these ever disagree, the exporter and the walkback have drifted and
    a lot's declared mass stops matching the ground declared behind it."""
    from harp.lots import DEFAULT_FACTORS, Lot, chips_required
    lot = Lot(lot_id="", earliest=None, latest=None, adt=500.0,
              species={"DFIR": 0.5, "HEMBAL": 0.3, "RCEDAR": 0.2})
    assert tmx.chip_bdt(500.0, dict(lot.species)) == \
        chips_required(lot, DEFAULT_FACTORS)


# ── the plant ──────────────────────────────────────────────────────────────

def test_there_is_no_silo_level():
    """Removed deliberately: a derived movement between two derived
    endpoints. If it comes back it should come back on purpose."""
    assert not hasattr(tmx, "CHIP_SILO")
    assert not hasattr(tmx, "SILO_OF_FURNISH")


def test_one_digester_carries_the_transactions_and_three_do_not():
    """Harmac do not record which vessel made a lot, so attributing one
    would be a guess in a traceability record. The three real vessels are
    still described."""
    base, custom = tmx.storage_entities("2026-10-09")
    assert len(base) == 4
    carrying = [r for r in custom if r["carries_transactions"] == "yes"]
    assert len(carrying) == 1
    assert carrying[0]["sce_id"] == tmx.digester_key()


def test_static_entities_carry_no_month_in_their_key():
    """The master list is the entity list. A month in the key made it a
    stack of monthly copies, which is what the client asked us to stop."""
    assert tmx.own_key("PILE", "DouglasFir") == "HARMAC:PILE:DouglasFir"
    assert "2026" not in tmx.digester_key()


# ── destinations ───────────────────────────────────────────────────────────

def test_a_scanned_advice_does_not_become_its_own_destination():
    """Six of eleven advices are scans whose Ship To block comes out
    interleaved with the columns beside it. Keyed per document, one
    consignee became two destinations - one of them not a place name."""
    advices = [
        {"lot": "K-319", "ship_to": "MARINETTE, WI, UNITED STATES, 54143"},
        {"lot": "K-317", "ship_to": "7, 2026 onan STATES, ved, THILMANY",
         "scanned": "True"},
        {"lot": "K-321", "ship_to": "MARINETTE, WI, UNITED STATES, 54143"},
    ]
    got = tmx.resolve_destinations(advices)
    assert list(got) == ["K"]
    assert got["K"]["name"] == "MARINETTE, WI, UNITED STATES, 54143"
    assert got["K"]["from_scan"] == "no"
    # The set-aside spelling is kept, so the client can see what was merged.
    assert any("THILMANY" in s for s in got["K"]["spellings"])


def test_a_consignee_known_only_from_a_scan_is_flagged():
    """That flag is the list Harmac need in order to re-send those
    documents as exports rather than photographs."""
    got = tmx.resolve_destinations([
        {"lot": "HANK-100", "ship_to": "e HANKUK PAPER MEG, CO., LTD.",
         "scanned": "True"}])
    assert got["HANK"]["from_scan"] == "yes"


def test_the_consignee_comes_from_harmacs_own_lot_numbering():
    """Not an inference about who a customer is - the mill numbers its lots
    by customer and the prefix is theirs."""
    assert tmx.family("HAN-266") == "HAN"
    assert tmx.family("HANK-101") == "HANK"
    assert tmx.family("GLAT-156") == "GLAT"
    assert tmx.family("K-317") == "K"


# ── NaN, which is truthy ───────────────────────────────────────────────────

def test_a_blank_cell_does_not_poison_a_sum():
    """`float(value or 0)` returns NaN here, because NaN is truthy: it
    survives the `or` and then every total it touches reads `nan`."""
    assert tmx.number(float("nan")) == 0.0
    assert tmx.number("") == 0.0
    assert tmx.number(None) == 0.0
    assert tmx.number("1,234.5") == 1234.5


# ── 0.57.0: Nathan's review of 12 October ──────────────────────────────────

def test_a_missing_coordinate_is_no_geometry_rather_than_nan():
    """The register's coordinate columns are empty on every row and pandas
    reads them as NaN, which float() accepts. All 756 supply sources were
    written as Point [NaN, NaN] - not valid JSON, rejected by GEOGRAPHY."""
    nan = float("nan")
    assert tmx.point(nan, nan) is None
    assert tmx.point("", "") is None
    assert tmx.point(None, None) is None
    assert tmx.point(95.0, -123.0) is None          # latitude out of range
    assert tmx.point(49.1, -123.9) == {"type": "Point",
                                       "coordinates": [-123.9, 49.1]}


def test_country_comes_from_the_state_not_its_first_two_letters():
    """STATEID was truncated and written as the country: British Columbia
    became "BC" and California became "CA", which reads as Canada."""
    assert tmx.country_of("BC") == "CA"
    assert tmx.country_of("WA") == "US"
    assert tmx.country_of("CA") == "US"
    assert tmx.country_of("") == ""


def test_supply_sources_are_keyed_by_supplier_with_no_month():
    """The supplier ID is the inbound batch and the entity key both."""
    assert tmx.supply_key("ALTA-MORTON") == "ALTA-MORTON"
    assert "2026" not in tmx.supply_key("ALTA-MORTON")


def test_destinations_are_keyed_by_consignee_code():
    got = tmx.resolve_destinations([
        {"lot": "HAN-266", "ship_to": "HANSOL PAPER CO., LTD., 24TH FL."}])
    assert got["HAN"]["key"] == "HARMAC:DEST:HAN"


def _lot_list(tmp_path):
    import pandas as pd
    p = tmp_path / "Lot List.xlsx"
    pd.DataFrame([{
        "Lot ID": "HAN-267", "Inv Wt (kg)": 1000000,
        # Timestamps, as a real lot list carries them.
        "Earliest Prod Time": pd.Timestamp("2026-09-01 00:00:00"),
        "Latest Prod Time": pd.Timestamp("2026-09-08 12:00:00"),
        "Spec Name": "REG FB", "End User Name": "HANSOL",
        "In Dispo": "HP075233-001", "Warehouse": "",
        "DFIR": 60.0, "HEMBAL": 40.0, "RCEDAR": 0.0}]).to_excel(p, index=False)
    return str(p)


def test_one_production_batch_carries_its_recipe(tmp_path):
    """One header per lot: line 01 the product, then one recipe line per
    pile. There is no separate Reclaim transaction."""
    rows = tmx.production_transactions(_lot_list(tmp_path), "2026-09", "x")
    headers = {r["transaction_header"] for r in rows}
    assert headers == {"PRD-2026-09-HAN-267"}
    assert len(rows) == 3
    product, *recipe = sorted(rows, key=lambda r: r["transaction_line"])
    assert product["transaction_line"] == "01"
    assert product["from_sce_type"] == "Digester"
    assert product["to_sce_type"] == "BaledStorage"
    assert product["workflow_code"] == "mill-record"
    assert product["item_weight"] == "1000000"
    assert {r["from_sce_id"] for r in recipe} == {
        "HARMAC:PILE:DouglasFir", "HARMAC:PILE:HemBal"}
    for r in recipe:
        assert r["to_sce_type"] == "Digester"
        assert r["workflow_code"] == "derived-apportionment"
        assert r["transaction_line_count"] == 3
    # chip mass at 100%, which exceeds the pulp it made
    assert sum(float(r["item_weight"]) for r in recipe) > 1500000


def test_production_and_shipment_join_on_the_mill_order(tmp_path):
    """The Production row carried the mill order and the Shipment row the
    customer's PO in the same field, so they matched nothing."""
    prd = tmx.production_transactions(_lot_list(tmp_path), "2026-09", "x")
    advice = {"lot": "HAN-267", "order_no": "HP075233-001",
              "customer_po": "95231151", "ship_date": "9/20/2026",
              "order_date": "31-Aug-2026", "gross_kg": "1307445"}
    picked = tmx.resolve_destinations([dict(advice, ship_to="HANSOL")])
    shp = tmx.shipment_transactions([advice], "2026-09", "x", picked)[0]
    assert shp["transaction_header"] == "HP075233-001"
    assert shp["purchase_order_id"] == prd[0]["purchase_order_id"]
    assert shp["purchase_order_line"] == "95231151"
    # the ship date, not the order date, which preceded production
    assert shp["shipment_date"] == "2026-09-20"
    assert shp["to_sce_id"] == "HARMAC:DEST:HAN"


def test_pile_and_pulp_group_follow_the_21_september_ruling():
    """SPF is tipped on its own pile and counts as fir; cypress and the
    January 'MIXED CE' code are cedar. One table - harp.pulp_groups - for
    the walkback and the export alike."""
    assert tmx.pile_of("SPF") == "SPF"
    assert tmx.group_of("SPF") == "DFIR"
    assert tmx.pile_of("MIXED CE") == "WesternRedCedar"
    assert tmx.group_of("MIXED CE") == "RCEDAR"
    assert tmx.pile_of("CY") == "WesternRedCedar"
    assert tmx.group_of("CY") == "RCEDAR"
    assert tmx.pile_of("FI") == "DouglasFir"
    assert tmx.group_of("HE") == "HEMBAL"



def test_recipe_lines_carry_the_run_anchor(tmp_path):
    """event_time on a recipe line is the end of the run it describes, to
    the second, which is what a walk from the tables orders against."""
    rows = tmx.production_transactions(_lot_list(tmp_path), "2026-09", "x")
    for r in rows:
        assert r["event_time"] == "2026-09-08 12:00:00", r["event_time"]
