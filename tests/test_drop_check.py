"""Tests for qualifying a monthly drop.

Every case is built as a folder of real files rather than a stub, because the
whole tool is recognition: a test that handed it a list of kinds would pass
while the thing that matters - a file being recognised from what is in it -
went untested.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))


def _csv(path, header, rows=1):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(",".join(header) + "\n")
        for i in range(rows):
            fh.write(",".join(str(i) for _ in header) + "\n")


def _supply(folder):
    _csv(os.path.join(folder, "sources.csv"), ["SOURCEID", "PRODUCT_TYPE"])


def _deliveries(folder):
    _csv(os.path.join(folder, "loads.csv"), ["SOURCEID", "LOADID", "BDT"])


def _lot_list(folder):
    _csv(os.path.join(folder, "lots.csv"), ["Lot ID", "Grade"])


def _declaration(folder, name):
    doc = {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "properties": {"Originator": "Mosaic", "Products": "sawlog"},
        "geometry": {"type": "Point", "coordinates": [-124.0, 49.0]}}]}
    with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


def test_a_complete_drop_is_green(tmp_path):
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _deliveries(d)
    _lot_list(d)
    _csv(os.path.join(d, "marks.csv"), ["TIMBER_MARK", "PID"])
    _csv(os.path.join(d, "booms.csv"), ["Timber Mark", "Volume"])
    _declaration(d, "contract.json")
    out = drop_check.check(d, ocr=False)
    assert out["overall"] == "green", [
        (c["label"], c["state"], c["note"]) for c in out["categories"]
        if c["state"] != "green"]


def test_a_missing_supply_list_is_red(tmp_path):
    """The one file without which there is nothing to run."""
    import drop_check
    d = str(tmp_path)
    _deliveries(d)
    _lot_list(d)
    out = drop_check.check(d, ocr=False)
    states = {c["key"]: c["state"] for c in out["categories"]}
    assert states["supply_list"] == "red"
    assert out["overall"] == "red"


def test_two_supply_lists_is_amber_not_green(tmp_path):
    """One file is the whole statement. A second is ambiguity: the run takes
    the first and ignores the rest, and that is worth a light."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _csv(os.path.join(d, "sources-2.csv"), ["SOURCEID", "PRODUCT_TYPE"])
    out = drop_check.check(d, ocr=False)
    row = next(c for c in out["categories"] if c["key"] == "supply_list")
    assert row["state"] == "amber"
    assert "ignores the rest" in row["note"]


def test_the_packaged_reference_files_are_grey_not_red(tmp_path):
    """HARP ships its own supplier register and mill locations. Marking their
    absence red would put a permanent red light on every complete drop."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    out = drop_check.check(d, ocr=False)
    states = {c["key"]: c["state"] for c in out["categories"]}
    assert states["register"] == "grey"
    assert states["mills"] == "grey"


def test_a_thin_category_is_amber_against_the_other_months(tmp_path):
    """Two boom contracts where every other month sent thirty is an export
    that did not run. There is no fixed number to test against, so the test
    is the other months."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _deliveries(d)
    _lot_list(d)
    _declaration(d, "one.json")
    _declaration(d, "two.json")
    peers = {"declarations": [30, 33, 26, 39]}
    out = drop_check.check(d, peers=peers, ocr=False)
    row = next(c for c in out["categories"] if c["key"] == "declarations")
    assert row["state"] == "amber"
    assert "should there be more" in row["note"]


def test_the_thin_test_says_nothing_with_too_few_months(tmp_path):
    """Two months is not a typical month. Inventing a threshold from them
    would raise a light on whichever month happened to be smaller."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _deliveries(d)
    _lot_list(d)
    _declaration(d, "one.json")
    out = drop_check.check(d, peers={"declarations": [30, 33]}, ocr=False)
    row = next(c for c in out["categories"] if c["key"] == "declarations")
    assert row["state"] == "green"


def test_a_month_of_declarations_alone_is_a_backfill_not_a_red_month(tmp_path):
    """A boom contract names the production month it belongs to, so a 2026
    drop fills 2025-10. That month was never submitted and must not read as
    an incomplete one."""
    import drop_check
    d = str(tmp_path)
    _declaration(d, "one.json")
    out = drop_check.check(d, ocr=False)
    assert out["backfill"] is True
    assert out["overall"] == "grey"
    assert all(c["state"] == "grey" for c in out["categories"]
               if not c["count"])


def test_a_backfill_is_not_judged_thin_against_months_that_were_submitted(
        tmp_path):
    """Eight booms against a typical month's thirty-two is what a backfill
    looks like, not a short drop. Judging it sends somebody chasing Mosaic for
    files that were never due."""
    import drop_check
    d = str(tmp_path)
    _declaration(d, "one.json")
    out = drop_check.check(d, peers={"declarations": [30, 33, 26, 39]},
                           ocr=False)
    row = next(c for c in out["categories"] if c["key"] == "declarations")
    assert row["state"] == "green"
    assert "back-dated" in row["note"]
    assert out["blockers"] == []
    # Still not acceptable - there is nothing here to accept - but the reason
    # is the backfill, not a failure.
    assert out["acceptable"] is False
    assert "nothing to accept" in drop_check.report(out, colour=False)


def test_our_own_files_left_in_a_drop_are_not_findings(tmp_path):
    """A README we wrote when the month was filed, and a tree listing written
    by pack_source, are ours. Reporting them as unaccounted-for put a finding
    on seven otherwise clean months."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    for name in ("README.md", "tree_map_2026-08-001_2026-09-28.txt"):
        open(os.path.join(d, name), "w").close()
    out = drop_check.check(d, ocr=False)
    assert out["findings"] == []


def test_the_year_grid_carries_the_state_without_colour(tmp_path):
    """A grid of identical circles reads as a clean year the moment it is
    pasted anywhere that drops the colour."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    out = drop_check.check(d, ocr=False)
    out["month"] = "2026-09"
    grid = drop_check.year_report([out], colour=False)
    assert "✗" in grid          # the missing delivery record
    assert "●" in grid          # the supply list that is there


def test_the_latest_submission_is_the_one_checked(tmp_path):
    """A correction arrives as -002 with the original left as processed. The
    checker has to qualify the folder a run would read, not a different one."""
    import drop_check
    month = tmp_path / "2026-06"
    (month / "2026-06-001").mkdir(parents=True)
    (month / "2026-06-002").mkdir(parents=True)
    assert drop_check.submission(str(month)).endswith("2026-06-002")
    assert drop_check.month_of(
        str(month / "2026-06-002")) == "2026-06"


def test_every_file_comes_back_labelled_with_what_it_is(tmp_path):
    """The upload screen has to say what the client just sent, file by file,
    not only whether the month is complete."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _deliveries(d)
    _declaration(d, "contract.json")
    open(os.path.join(d, "blocks.kml"), "w").close()
    out = drop_check.check(d, ocr=False)
    seen = {f["file"]: f for f in out["files"]}
    assert set(seen) == {"sources.csv", "loads.csv", "contract.json",
                         "blocks.kml"}
    assert seen["sources.csv"]["label"] == "Supply list"
    assert seen["sources.csv"]["state"] == "green"
    # Not accounted for, and it says so on the file's own line rather than
    # only in a findings list somebody has to scroll to.
    assert seen["blocks.kml"]["label"] == "not accounted for"
    assert seen["blocks.kml"]["state"] == "amber"


def test_a_file_carries_the_colour_of_its_own_category(tmp_path):
    """Two supply lists is a problem with both copies. A screen that coloured
    only the category would leave a reader guessing which file to remove."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _csv(os.path.join(d, "sources-2.csv"), ["SOURCEID", "PRODUCT_TYPE"])
    out = drop_check.check(d, ocr=False)
    states = {f["file"]: f["state"] for f in out["files"]}
    assert states == {"sources.csv": "amber", "sources-2.csv": "amber"}


def test_acceptance_is_an_answer_and_the_reasons_come_with_it(tmp_path):
    """A screen offering an Accept button needs a verdict, not ten colours to
    work it out from - and "cannot accept" with nothing named is useless."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _deliveries(d)
    _lot_list(d)
    _csv(os.path.join(d, "marks.csv"), ["TIMBER_MARK", "PID"])
    _csv(os.path.join(d, "booms.csv"), ["Timber Mark", "Volume"])
    _declaration(d, "contract.json")
    assert drop_check.check(d, ocr=False)["acceptable"] is True

    os.remove(os.path.join(d, "lots.csv"))
    out = drop_check.check(d, ocr=False)
    assert out["acceptable"] is False
    assert [b["category"] for b in out["blockers"]] == ["lot_list"]
    assert out["blockers"][0]["why"]


def test_a_backfill_month_is_never_acceptable(tmp_path):
    """Grey is "nothing to chase", not "ready to declare"."""
    import drop_check
    d = str(tmp_path)
    _declaration(d, "one.json")
    out = drop_check.check(d, ocr=False)
    assert out["overall"] == "grey"
    assert out["acceptable"] is False


def test_our_own_reference_files_are_not_the_clients_business(tmp_path):
    """The supplier register and the mill locations ship with HARP. New mills
    or suppliers reach us as a back-end change, not as a file somebody drops
    in a folder, so a row for them on an upload screen asks for something
    that was never theirs to send - and can never block a month."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    out = drop_check.check(d, ocr=False)
    by_key = {c["key"]: c for c in out["categories"]}
    assert by_key["register"]["audience"] == "ours"
    assert by_key["mills"]["audience"] == "ours"
    assert by_key["lot_details"]["audience"] == "lot"
    assert by_key["advices"]["audience"] == "lot"
    assert by_key["supply_list"]["audience"] == "month"
    # The client-facing report shows the monthly rows and nothing else.
    text = drop_check.report(out, colour=False)
    assert "Supplier register" not in text
    assert "Mill locations" not in text
    assert "Lot details" not in text
    assert "Supply list" in text
    assert "Supplier register" in drop_check.report(out, colour=False,
                                                    show_all=True)


def test_only_the_monthly_categories_can_block_a_month(tmp_path):
    import drop_check
    d = str(tmp_path)
    _supply(d)
    out = drop_check.check(d, ocr=False)
    assert all(b["category"] not in ("register", "mills", "lot_details",
                                     "advices") for b in out["blockers"])


def test_a_file_type_harp_never_opens_is_named(tmp_path):
    """A shapefile or a KML in a drop is not unrecognised, it is unseen - the
    sorter opens six extensions. A completeness check that reproduced that
    blind spot would pass a drop with a whole supplier in it."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    open(os.path.join(d, "blocks.kml"), "w").close()
    os.mkdir(os.path.join(d, "nested"))
    out = drop_check.check(d, ocr=False)
    notes = {f["file"]: f["note"] for f in out["findings"]}
    assert "never opened" in notes["blocks.kml"]
    assert any(k.startswith("nested") for k in notes)


def test_a_kind_no_category_claims_is_still_counted(tmp_path):
    """`harp.package` recognises kinds this dashboard has no row for. Bare
    geometry with no originator is one, and it must not vanish between the
    sorter knowing what it is and no category asking for it."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    doc = {"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"BLOCK": "A"},
        "geometry": {"type": "Point", "coordinates": [-124.0, 49.0]}}]}
    with open(os.path.join(d, "bare.geojson"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    out = drop_check.check(d, ocr=False)
    note = next(f["note"] for f in out["findings"]
                if f["file"] == "bare.geojson")
    assert "no category covers it" in note


def test_an_unrecognised_file_is_a_finding_and_not_a_category(tmp_path):
    """A file nothing matched may be the client sending something new. It is
    listed so it is noticed, and it does not colour any category."""
    import drop_check
    d = str(tmp_path)
    _supply(d)
    _csv(os.path.join(d, "mystery.csv"), ["WIDGET", "SPROCKET"])
    out = drop_check.check(d, ocr=False)
    assert [f["file"] for f in out["findings"]] == ["mystery.csv"]
