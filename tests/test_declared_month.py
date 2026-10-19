"""The month a producer's declaration belongs to.

The month it ARRIVED in, not the month its wood was produced. A boom cut in
July 2025, produced in December 2025 and handed to us in the September 2026
drop is September's evidence: Mosaic sending it with that drop is the
statement that this reached the mill then.

These exist because the old behaviour had no test either way. It keyed off
production dates and silently discarded anything outside the month being run,
which cost 574 declared features across the intake - a third of all declared
ground - and the logs only ever said "outside it".
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harp.sources import producer_geodata                      # noqa: E402


def _boom(tmp_path, produced, harvest=("2025-07-16", "2025-12-04")):
    doc = {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "geometry": {"type": "Polygon", "coordinates":
                     [[[-125.0, 49.50], [-125.0, 49.52], [-124.97, 49.52],
                       [-124.97, 49.50], [-125.0, 49.50]]]},
        "properties": {
            "Originator": "mosaicforests.com",
            "SourceID": "441301A",
            "BoomName": "NWB26-729-001S",
            "CountryOfProduction": "CA",
            "HarvestStartDate": harvest[0],
            "HarvestEndDate": harvest[1],
            "Products": [{"Timbermark": "RCOSB4", "CommonName": "Cypress",
                          "NetVolume_m3": 3.281,
                          "ProductionFromDate": produced,
                          "ProductionToDate": produced}]}}]}
    p = tmp_path / "Contract-1 Boom-NWB26-729-001S.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return [str(p)]


def test_wood_that_sat_in_a_yard_is_declared_in_the_month_it_arrived(tmp_path):
    """The case that was being thrown away: production nine months before the
    drop. A log sitting in a yard for a year is ordinary, and the lot walkback
    reaches two months - so a feature filed under its production month is
    beyond recovery downstream."""
    feats, _rep = producer_geodata.read(_boom(tmp_path, "2025-12-19"),
                                        month="2026-09",
                                        log=lambda *_a: None)
    assert len(feats) == 1
    props = feats[0]["properties"]
    assert props["harp_declared_in"] == "2026-09"
    # The production dates stay on the feature. An auditor asking why a 2025
    # cut sits in a 2026 month needs both halves of the answer.
    assert props["harp_production_months"] == "2025-12"


def test_production_in_the_month_is_unchanged(tmp_path):
    """The ordinary case has to behave exactly as it did."""
    feats, _rep = producer_geodata.read(_boom(tmp_path, "2026-09-19"),
                                        month="2026-09",
                                        log=lambda *_a: None)
    assert len(feats) == 1
    props = feats[0]["properties"]
    assert props["harp_declared_in"] == "2026-09"
    assert props["harp_production_months"] == "2026-09"


def test_the_month_is_recorded_and_never_filters(tmp_path):
    """Whatever month is asked for, the feature comes back. This is the whole
    change, stated as plainly as it can be: `month` stamps, it does not
    select."""
    paths = _boom(tmp_path, "2025-12-19")
    for month in ("2026-09", "2025-12", "2026-01", ""):
        feats, _rep = producer_geodata.read(paths, month=month,
                                            log=lambda *_a: None)
        assert len(feats) == 1, month
        assert feats[0]["properties"]["harp_declared_in"] == month


def test_the_count_of_older_production_is_reported(tmp_path):
    """Not dropped, but not silent either. A month's log should say how much
    of what arrived was cut before it, because that is a real thing about the
    supply and somebody will ask."""
    said = []
    producer_geodata.read(_boom(tmp_path, "2025-12-19"), month="2026-09",
                          log=said.append)
    text = " ".join(str(s) for s in said)
    assert "1 declared in 2026-09" in text
    assert "produced before 2026-09" in text


def test_production_entirely_after_the_month_is_skipped(tmp_path):
    """The one thing the old filter was right about. Mosaic sends booms in
    advance: a boom handed over in January whose chips were not produced until
    April cannot have fed a January lot, and declaring it there puts ground in
    a month that could not have consumed it. 15 of January's 40 recovered
    features were in this position."""
    feats, _rep = producer_geodata.read(_boom(tmp_path, "2026-04-19"),
                                        month="2026-01",
                                        log=lambda *_a: None)
    assert feats == []


def test_a_boom_spanning_the_month_is_kept(tmp_path):
    """Production either side of the month is production in it."""
    paths = _boom(tmp_path, "2026-01-19")
    doc = json.loads(open(paths[0], encoding="utf-8").read())
    doc["features"][0]["properties"]["Products"] = [
        {"CommonName": "Cypress", "NetVolume_m3": 1.0,
         "ProductionFromDate": "2025-12-20", "ProductionToDate": "2026-02-02"}]
    open(paths[0], "w", encoding="utf-8").write(json.dumps(doc))
    feats, _rep = producer_geodata.read(paths, month="2026-01",
                                        log=lambda *_a: None)
    assert len(feats) == 1
    assert feats[0]["properties"]["harp_declared_in"] == "2026-01"


def test_the_skip_is_reported_rather_than_silent(tmp_path):
    """The old filter said only "outside it", which is how 574 features went
    missing without anyone noticing."""
    said = []
    producer_geodata.read(_boom(tmp_path, "2026-04-19"), month="2026-01",
                          log=said.append)
    text = " ".join(str(s) for s in said)
    assert "produced after 2026-01" in text


def test_no_month_asked_for_keeps_everything(tmp_path):
    """A caller that names no month wants the files as they are."""
    for produced in ("2025-12-19", "2026-04-19", "2026-01-19"):
        feats, _rep = producer_geodata.read(_boom(tmp_path, produced),
                                            month="", log=lambda *_a: None)
        assert len(feats) == 1, produced
