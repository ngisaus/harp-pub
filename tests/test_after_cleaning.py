"""What the cleaner leaves behind, tidied before a month is staged.

Both of these shipped in January's pending file and neither was caught by
validation: a stale area field is not a finding, and the duplicate
ProductionPlace was only Recommended.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harp import library                                       # noqa: E402


def _f(place, area_ha, area):
    return {"type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-124.0, 49.0]},
            "properties": {"ProductionPlace": place,
                           "harp_area_ha": area_ha, "Area": area}}


def test_harp_area_ha_follows_area():
    """A multipolygon the cleaner explodes gives every part the parent's total
    area while Area holds the part's own. 427 of January's 872 features
    carried a figure that disagreed with the field EUDR actually reads."""
    feats = library._after_cleaning(
        [_f("A-0001_001", 27.8128, 0.0181),
         _f("A-0001_002", 27.8128, 19.4062)], log=lambda *_a: None)
    assert [f["properties"]["harp_area_ha"] for f in feats] == [0.0181, 19.4062]


def test_a_feature_with_no_area_keeps_what_it_had():
    """One of January's features is a producer's point with no area to
    measure. Nothing to follow, so nothing is changed."""
    f = _f("B-0001", 12.5, None)
    library._after_cleaning([f], log=lambda *_a: None)
    assert f["properties"]["harp_area_ha"] == 12.5


def test_a_duplicate_production_place_is_renumbered():
    """January shipped 'AA545; F-0001_001' on both a polygon and a point - the
    cleaner's suffixing strips the existing _NNN and renumbers from _001
    within each operation, so a second round collides with the first."""
    feats = library._after_cleaning(
        [_f("AA545; F-0001_001", 1.0, 1.0),
         _f("AA545; F-0001_001", 1.0, 2.0),
         _f("AA545; F-0001_002", 1.0, 3.0)], log=lambda *_a: None)
    names = [f["properties"]["ProductionPlace"] for f in feats]
    assert len(set(names)) == 3, names
    # The first keeps the name; the duplicate takes the next free number,
    # never one already in use.
    assert names[0] == "AA545; F-0001_001"
    assert names[2] == "AA545; F-0001_002"
    assert names[1] == "AA545; F-0001_003"


def test_the_next_free_number_is_found_not_assumed():
    """Three in a row, where _002 and _003 are already taken."""
    feats = library._after_cleaning(
        [_f("X-0001_001", 1.0, 1.0), _f("X-0001_002", 1.0, 1.0),
         _f("X-0001_003", 1.0, 1.0), _f("X-0001_001", 1.0, 1.0)],
        log=lambda *_a: None)
    assert feats[3]["properties"]["ProductionPlace"] == "X-0001_004"


def test_a_feature_with_no_name_is_left_alone():
    f = _f("", 1.0, 1.0)
    library._after_cleaning([f], log=lambda *_a: None)
    assert f["properties"]["ProductionPlace"] == ""


def test_the_service_outage_warning_does_not_crash_the_run():
    """run.py held `outcome["service_failures"] = len(svc)` 340 lines before
    `outcome` existed. It only fires when a register outage has ruined more
    than a tenth of a month - so the one path whose job is to say so raised
    NameError and killed the run instead. The register went down mid-run on
    8 October and that is how it was found.

    Checked by reading the source rather than by running a month: reproducing
    it needs a live outage."""
    import re
    import harp.run as run
    src = open(run.__file__, encoding="utf-8").read()
    body = src[src.index("def run("):]
    assign = body.index("service_failures = 0")
    use = body.index('outcome["service_failures"]')
    outcome_created = body.index('outcome = {"stopped_at"')
    # The counter exists before it is set, and `outcome` is written to only
    # after it has been created.
    assert assign < use
    assert outcome_created < use
    assert not re.search(r'^\s+outcome\["service_failures"\] = len\(svc\)',
                         body, re.M)
