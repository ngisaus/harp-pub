"""The walk takes loads in a total order, so the file's order cannot change
a declaration.

Before 0.57.0 loads sharing a timestamp were taken in whatever order the
delivery file listed them. A third of the client's loads carry a date with no
time of day, and shuffling the file changed the declared supplier set for
about a quarter of all lots.
"""
import os
import random
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from harp import lots as L                                    # noqa: E402


def _loads():
    day = datetime(2026, 9, 1)               # every load at midnight: all tied
    return [{"when": day, "bdt": 10.0, "supplier": "S%02d" % i,
             "supplier_name": "", "source": "", "load": "%05d" % (50000 + i),
             "species": {"DFIR": 1.0, "HEMBAL": 0.0, "RCEDAR": 0.0},
             "unsplit": False, "unweighed": False, "derived": False}
            for i in range(40)]


def _lot():
    return L.Lot(lot_id="T-1", earliest=datetime(2026, 9, 1),
                 latest=datetime(2026, 9, 2), adt=30.0,
                 species={"DFIR": 1.0, "HEMBAL": 0.0, "RCEDAR": 0.0})


def test_tied_loads_are_taken_in_loadid_order_whatever_the_file_order():
    f = dict(L.DEFAULT_FACTORS)
    want = set(L.walk(_lot(), _loads(), f).suppliers)
    assert 0 < len(want) < 40                 # a partial walk, so order matters
    rng = random.Random(3)
    for _ in range(5):
        shuffled = _loads()
        rng.shuffle(shuffled)
        assert set(L.walk(_lot(), shuffled, f).suppliers) == want


def test_the_highest_loadid_is_taken_first_among_ties():
    """Newest first, and among equal timestamps the higher LOADID - which is
    the order a walk run from the exported tables has to use."""
    f = dict(L.DEFAULT_FACTORS)
    got = L.walk(_lot(), _loads(), f).suppliers
    assert "S39" in got and "S00" not in got
