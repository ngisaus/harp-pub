"""The provenance record without a lot details sheet, with an advice."""
from datetime import datetime


def _record(details, advice, said):
    from harp import provenance
    from harp.lots import Lot, Walk
    lot = Lot(lot_id="HAN-267", earliest=datetime(2026, 9, 1, 15, 46),
              latest=datetime(2026, 9, 8, 23, 38), adt=1229.0,
              species={"DFIR": 0.03, "HEMBAL": 0.58, "RCEDAR": 0.39},
              spec_name="M10C FB", customer="HANSOL")
    walk = Walk(lot=lot, reached=datetime(2026, 8, 31, 7))
    return provenance.build(lot, [walk], [], details, {}, ["2026-09"], {},
                            advice=advice, log=said.append)


ADVICE = {"order_no": "HP075233-001", "bales": 5280, "units": 660,
          "air_dry_pct": 93.9975, "admt": 1228.966, "gross_kg": 1307445,
          "ship_date": "9/20/2026"}


def test_the_advice_stands_in_for_what_it_prints():
    said: list = []
    rec = _record({}, ADVICE, said)
    assert rec["lot"]["dispositionReference"] == "HP075233-001"
    assert rec["lot"]["airDryPercent"] == 93.9975
    assert rec["product"]["unitCount"] == {"bales": 5280, "units": 660}
    assert "warehouse, bay" in said[0] and "bales" not in said[0]


def test_the_details_sheet_wins_where_both_say():
    rec = _record({"bales": 5000, "units": 600, "air_dry_pct": 90.0,
                   "loaded_to_dispo": "HP000000-001"}, ADVICE, [])
    assert rec["lot"]["dispositionReference"] == "HP000000-001"
    assert rec["product"]["unitCount"] == {"bales": 5000, "units": 600}
    assert rec["lot"]["airDryPercent"] == 90.0
