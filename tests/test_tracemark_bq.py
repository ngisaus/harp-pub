"""Writing to TraceMark: only what is new or changed, and never a shipment twice.

BigQuery itself is replaced by a fake that records load jobs. What is tested
is the deciding - which rows go, which are held, what the ledger remembers,
and when the whole thing refuses to start.
"""

import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from harp import tracemark_bq as tbq                             # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "tracemark_export", os.path.join(ROOT, "tools", "tracemark_export.py"))
tmx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tmx)

ADDED = "2026-10-21 12:00:00"
SQUARE = {"type": "Polygon", "coordinates": [[
    [-124, 49], [-123.99, 49], [-123.99, 49.01], [-124, 49.01], [-124, 49]]]}


def sce(sid="A~1", geom=SQUARE):
    return tmx.sce_row(sid, "HARP", "HarvestArea", sid, geom, "CA", "BC", "",
                       [], ADDED)


def batch(bid="S:2026-09", sces=("A~1",)):
    return {"batch_id": bid, "supplier_code": "S", "created_at": ADDED,
            "created_by": "harp",
            "sces": [{"source": "HARP", "type": "HarvestArea", "id": s}
                     for s in sces]}


def txn(header="HP1-001", weight=1000.0):
    return {"transaction_header": header, "transaction_version": 1,
            "transaction_line_count": 1, "transaction_line": "01",
            "shipment_date": "2026-09-20", "item_weight": weight,
            "from_country_code": "CA", "to_country_code": "KR",
            "item_description": "pulp, M10C FB", "item_unit_of_measure": "KG",
            "created_at": ADDED, "created_by": "harp"}


def export_folder(sce_rows, pb_rows, tx_rows):
    d = tempfile.mkdtemp()
    for name, rows in (("sce_base", sce_rows), ("production_batch", pb_rows),
                       ("transaction", tx_rows)):
        with open(os.path.join(d, name + ".jsonl"), "w") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
    return d


class FakeJob:
    def __init__(self, n, i):
        self.output_rows, self.job_id = n, "job-{}".format(i)

    def result(self):
        return self


class FakeQuery:
    def __init__(self, n):
        self.n = n

    def result(self):
        return [{"n": self.n}]


class FakeClient:
    def __init__(self, existing=0, fail_on=None):
        self.loads, self.existing, self.fail_on = [], existing, fail_on

    def query(self, sql, job_config=None):
        return FakeQuery(self.existing)

    def load_table_from_file(self, fh, table_id, job_config=None):
        if self.fail_on and table_id.endswith(self.fail_on):
            raise RuntimeError("Provided Schema does not match Table")
        rows = [json.loads(x) for x in fh.read().decode().splitlines() if x]
        self.loads.append((table_id.split(".")[-1], rows))
        return FakeJob(len(rows), len(self.loads))


def run(folder, ledger, client, **kw):
    out = []
    code = tbq.load(folder, "p", "d", ledger, client=client,
                    log=out.append, **kw)
    return code, "\n".join(out)


def ledger_path():
    return os.path.join(tempfile.mkdtemp(), "ledger.json")


# ── the plan ───────────────────────────────────────────────────────────────

def test_nothing_is_written_without_go():
    folder = export_folder([sce()], [batch()], [txn()])
    client = FakeClient()
    code, text = run(folder, ledger_path(), client)
    assert code == 0 and not client.loads
    assert "nothing written" in text


def test_a_first_load_writes_everything_in_reference_order():
    folder = export_folder([sce()], [batch()], [txn()])
    client = FakeClient()
    code, _ = run(folder, ledger_path(), client, go=True)
    assert code == 0
    assert [t for t, _ in client.loads] == ["sce_base", "production_batch",
                                            "transaction"]


def test_a_second_run_of_the_same_export_writes_nothing():
    folder = export_folder([sce()], [batch()], [txn()])
    path = ledger_path()
    run(folder, path, FakeClient(), go=True)
    client = FakeClient(existing=3)
    code, text = run(folder, path, client, go=True)
    assert code == 0 and not client.loads
    assert "nothing new" in text


def test_the_export_stamp_alone_is_not_a_change():
    first = export_folder([sce()], [batch()], [txn()])
    path = ledger_path()
    run(first, path, FakeClient(), go=True)
    later = [dict(sce(), created_at="2026-11-01 09:00:00")]
    p = tbq.plan(tbq.read_export(export_folder(later, [batch()], [txn()])),
                 tbq.Ledger.open(path, "p.d"))
    assert not p["sce_base"]["write"]


def test_a_changed_outline_and_a_grown_batch_are_sent_again():
    path = ledger_path()
    run(export_folder([sce()], [batch()], [txn()]), path, FakeClient(),
        go=True)
    moved = {"type": "Polygon", "coordinates": [[
        [-124, 49], [-123.98, 49], [-123.98, 49.01], [-124, 49.01],
        [-124, 49]]]}
    folder = export_folder([sce(geom=moved), sce("B~2")],
                           [batch(sces=("A~1", "B~2"))], [txn()])
    client = FakeClient(existing=3)
    run(folder, path, client, go=True)
    sent = dict(client.loads)
    assert {r["sce_id"] for r in sent["sce_base"]} == {"A~1", "B~2"}
    assert len(sent["production_batch"]) == 1
    assert "transaction" not in sent


# ── shipments ──────────────────────────────────────────────────────────────

def test_a_changed_shipment_is_held_not_versioned():
    path = ledger_path()
    run(export_folder([sce()], [batch()], [txn()]), path, FakeClient(),
        go=True)
    client = FakeClient(existing=3)
    code, text = run(export_folder([sce()], [batch()], [txn(weight=999.0)]),
                     path, client, go=True)
    assert code == 0 and not client.loads
    assert "held" in text and "HP1-001" in text


def test_a_changed_shipment_is_sent_as_the_next_version_when_asked():
    path = ledger_path()
    run(export_folder([sce()], [batch()], [txn()]), path, FakeClient(),
        go=True)
    client = FakeClient(existing=3)
    run(export_folder([sce()], [batch()], [txn(weight=999.0)]), path, client,
        go=True, resend_changed_shipments=True)
    (table, rows), = client.loads
    assert table == "transaction" and rows[0]["transaction_version"] == 2


# ── refusing to start ──────────────────────────────────────────────────────

def test_an_empty_ledger_and_a_full_target_is_a_stop():
    folder = export_folder([sce()], [batch()], [txn()])
    client = FakeClient(existing=50)
    code, text = run(folder, ledger_path(), client, go=True)
    assert code == 1 and not client.loads and "Stopped" in text


def test_a_row_that_breaks_the_schema_stops_everything():
    bad = dict(sce(), invented_column=1)
    client = FakeClient()
    code, text = run(export_folder([bad], [batch()], [txn()]), ledger_path(),
                     client, go=True)
    assert code == 1 and not client.loads
    assert "not a column" in text


def test_invalid_geometry_stops_everything():
    bow = {"type": "Polygon", "coordinates": [[
        [0, 0], [1, 1], [1, 0], [0, 1], [0, 0]]]}
    client = FakeClient()
    code, text = run(export_folder([sce(geom=bow)], [batch()], [txn()]),
                     ledger_path(), client, go=True)
    assert code == 1 and "invalid geometry" in text


def test_a_failed_table_stops_the_run_and_keeps_what_succeeded():
    path = ledger_path()
    client = FakeClient(fail_on="production_batch")
    code, _ = run(export_folder([sce()], [batch()], [txn()]), path, client,
                  go=True)
    assert code == 1
    led = tbq.Ledger.open(path, "p.d")
    assert led.data["tables"]["sce_base"]
    assert not led.data["tables"]["production_batch"]
    assert not led.data["tables"]["transaction"]


def test_a_ledger_for_another_target_is_refused():
    path = ledger_path()
    run(export_folder([sce()], [batch()], [txn()]), path, FakeClient(),
        go=True)
    try:
        tbq.Ledger.open(path, "prod.d")
    except ValueError:
        return
    raise AssertionError("opened another target's ledger")


def test_a_row_gone_from_the_export_is_reported_never_deleted():
    path = ledger_path()
    run(export_folder([sce(), sce("B~2")], [batch()], [txn()]), path,
        FakeClient(), go=True)
    p = tbq.plan(tbq.read_export(export_folder([sce()], [batch()], [txn()])),
                 tbq.Ledger.open(path, "p.d"))
    assert p["sce_base"]["gone"] == ["HarvestArea|HARP|B~2"]
    assert not p["sce_base"]["write"]


# ── the display circle ─────────────────────────────────────────────────────

def test_a_point_gets_a_closed_circle_of_its_own_area():
    from pyproj import Geod
    from shapely.geometry import shape
    circle = json.loads(tmx.display_circle(
        {"type": "Point", "coordinates": [-124.5, 49.2]}, 2.0))
    ring = circle["coordinates"][0]
    assert ring[0] == ring[-1]
    area, _ = Geod(ellps="WGS84").geometry_area_perimeter(shape(circle))
    assert abs(abs(area) / 10_000 - 2.0) < 0.05
    assert area > 0                                     # counter-clockwise


def test_a_polygon_gets_no_display_geometry():
    assert tmx.display_circle(SQUARE, 10) is None
    assert tmx.display_circle({"type": "Point", "coordinates": [0, 0]},
                              0) is None


def test_created_at_is_stamped_when_loaded_not_when_exported():
    """TraceMark picks rows up by a recent created_at. An export loaded a day
    later must not carry the day-old stamp."""
    client = FakeClient()
    run(export_folder([sce()], [batch()], [txn()]), ledger_path(), client,
        go=True)
    for _table, rows in client.loads:
        assert all(r["created_at"] != ADDED for r in rows)
