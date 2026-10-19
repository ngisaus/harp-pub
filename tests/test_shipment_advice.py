"""Tests for reading a Mill Shipment Advice."""


def test_the_order_number_is_found_by_its_shape_not_its_label():
    """The label is printed "Order No." and arrives from OCR as "Order No,"
    with the number prefixed by a dash or an underscore. On an export sheet
    the banner "Invoice is Posted!" follows it after a single space."""
    from harp.shipment_advice import ORDER_NO
    for line in ("Order No.        HP075106-001   Invoice is Posted!",
                 "Order No. \u2014HP075234-001          Company: HARMAC",
                 "Order No,  _HP075321-001               Company: HARMAC",
                 "Order No. _ HP075320-001"):
        assert ORDER_NO.search(line), line
    assert ORDER_NO.search(
        "Order No. _HP075321-001").group(0) == "HP075321-001"


def test_ocr_reads_a_decimal_point_as_a_comma():
    """An air-dry percentage of 93.7092 comes back from a scan as 93,7092.
    A comma with no point in a decimal field is the point; anywhere else it
    separates thousands."""
    from harp.shipment_advice import _number
    assert _number("93,7092", decimal=True) == 93.7092
    assert _number("95.6500", decimal=True) == 95.65
    assert _number("217,906") == 217906
    assert _number("") is None


def test_the_item_row_is_read_with_or_without_clean_spacing():
    from harp.shipment_advice import ITEM
    clean = ("   GLAT-156       3035007     8/21/2026     1,248     156"
             "     96.0132     311,123    298.719")
    scanned = "HANK-100    3035235 9/20/2026 880 110   93,7092       217,906 204.198"
    for line in (clean, scanned):
        hit = ITEM.match(line)
        assert hit, line
        assert hit.group("ship_date").count("/") == 2
    assert ITEM.match(clean).group("lot") == "GLAT-156"
    assert ITEM.match(scanned).group("bales") == "880"


def test_a_line_splits_into_its_label_and_value_pairs():
    """A value contains spaces - COASTAL PULP & PAPER LTD - and the
    right-hand address column shares the line."""
    from harp.shipment_advice import _pairs
    got = dict(_pairs("   Customer                   COASTAL PULP & PAPER LTD."))
    assert got["customer"] == "COASTAL PULP & PAPER LTD."
    got = dict(_pairs("   Pulp Spec       K10 FB-GLATFELTER"))
    assert got["pulp_spec"] == "K10 FB-GLATFELTER"


def test_the_address_is_taken_from_the_right_of_the_page():
    """It begins at the Ship To label and runs down the right, sharing lines
    with the left column's labels."""
    from harp.shipment_advice import _ship_to
    lines = [
        "   Customer P.O.      95231100-1                    Ship To",
        "   Customer Mark      HARMAC GLAT-156",
        "                                                    GLATFELTER LYDNEY LTD.",
        "   Order Date         17-Jul-2026                   CHURCH ROAD",
        "   Order Status       Complete                      LYDNEY, GLOS",
        "        ORDER ITEM(S)",
        "   GLAT-156   3035007   8/21/2026   1,248   156   96.0132   311,123   298.719"]
    got = _ship_to(lines)
    assert "GLATFELTER LYDNEY LTD." in got
    assert "CHURCH ROAD" in got
    assert "17-Jul-2026" not in got          # the left column is not the address
    assert "3035007" not in got              # nor is the item row


def test_an_advice_is_recognised_even_where_ocr_mangles_the_title():
    """OCR read one scan's heading as "Milli Shipment Advice". Two of the
    three words plus the order block is enough to tell this sheet from a lot
    details sheet or an invoice."""
    from harp.shipment_advice import is_advice
    assert is_advice("Milli Shipment Advice   Order No, _HP075321-001")
    assert is_advice("Mill Shipment Advice   Voyage No. 3019132")
    # a lot details sheet is not one
    assert not is_advice("Lot Details   K-312   Gross Wt. (kg) 85,791")
    assert not is_advice("")


def test_a_sheet_that_cannot_be_read_returns_nothing(tmp_path):
    """Never raises: a provenance record is better short a field than a run is
    stopped by a PDF."""
    from harp.shipment_advice import read
    bad = tmp_path / "not-a-pdf.pdf"
    bad.write_text("this is not a pdf", encoding="utf-8")
    assert read(str(bad), log=lambda *_a: None) == {}


def test_the_record_carries_what_the_advice_says():
    """The six references the record could not carry until now: invoice,
    customer order, vessel, destination, ship date and customer mark."""
    from harp.provenance import _shipment
    got = _shipment({
        "ship_date": "8/21/2026", "invoice_no": "HP086558",
        "customer_po": "95231100-1", "customer_mark": "HARMAC GLAT-156",
        "voyage_code": "MONTREAL EXPRESS V.382E", "voyage_no": "3019132",
        "ship_to": "GLATFELTER LYDNEY LTD., CHURCH ROAD",
        "admt": 298.719, "gross_kg": 311123})
    assert got["shippedOn"] == "8/21/2026"
    assert got["invoiceNumber"] == "HP086558"
    assert got["customerOrder"] == "95231100-1"
    assert got["vessel"] == "MONTREAL EXPRESS V.382E"
    assert got["shippedQuantity"] == {"value": 298.719, "unit": "ADMT"}


def test_a_domestic_advice_names_a_sales_order_instead():
    """An export order carries Customer P.O.; a domestic one carries Sales
    Order. Both are the customer's reference."""
    from harp.provenance import _shipment
    got = _shipment({"sales_order": "9526768", "ship_date": "9/1/2026"})
    assert got["customerOrder"] == "9526768"


def test_no_advice_means_no_shipment_block():
    """A field nobody supplied is left out rather than written empty."""
    from harp.provenance import _shipment, _clean
    assert _shipment({}) == {}
    assert _clean({"lot": {"id": "X", "shipment": _shipment({})}}) == {
        "lot": {"id": "X"}}


def test_address_lines_join_without_a_doubled_comma():
    """A line that already ends in a comma takes no second one."""
    from harp.shipment_advice import join_lines
    assert join_lines(["40, WONSAN-RO, ONSAN-EUP,", "ULJU-GUN", "", "KOREA"]) \
        == "40, WONSAN-RO, ONSAN-EUP, ULJU-GUN, KOREA"


def test_a_doubled_comma_on_a_scan_is_the_full_stop_misread():
    from harp.shipment_advice import tidy
    assert tidy("HANSOL PAPER CO,, LTD.", scanned=True) == "HANSOL PAPER CO., LTD."
    assert tidy("  HARMAC   HAN-267  ") == "HARMAC HAN-267"


# The left and right columns of HAN-267's September 2026 scan, as read
# separately at 400 dpi.
LEFT = """Invoice No
Customer COASTAL PULP & PAPER LTD.
Customer P.O. 95231151
Customer Mark HARMAC HAN-267
M10C GUN
Order Date 31-Aug-2026
Order Status Approved
"""
RIGHT = """Ship To

HANSOL PAPER CO,, LTD.

24TH, FL., B-PINE AVENUE BLDG,,
EULJI STREET 100 (EULJIRO 2-GA) JUNG-
SEOUL

KOREA

100-192
"""


def test_the_mark_takes_every_line_under_its_label():
    """Printed over two lines; the second has no label of its own."""
    from harp.shipment_advice import _mark_from_column
    assert _mark_from_column(LEFT) == "HARMAC HAN-267 M10C GUN"


def test_the_address_is_every_line_of_the_right_column():
    from harp.shipment_advice import _ship_to_from_column
    assert _ship_to_from_column(RIGHT) == (
        "HANSOL PAPER CO., LTD., 24TH, FL., B-PINE AVENUE BLDG., "
        "EULJI STREET 100 (EULJIRO 2-GA) JUNG-, SEOUL, KOREA, 100-192")


def test_the_page_is_cut_at_ship_to_and_the_voyage_line():
    from harp.shipment_advice import _header_box
    data = {"text": ["Mill", "Order", "No.", "Customer", "Ship", "To",
                     "Voyage", "No."],
            "left": [100, 120, 300, 100, 1700, 1800, 100, 300],
            "top": [80, 150, 150, 300, 350, 350, 900, 900],
            "height": [40, 30, 30, 30, 30, 30, 30, 30]}
    assert _header_box(data) == (180, 1700, 900)
    assert _header_box({"text": ["Order"], "left": [0], "top": [0],
                        "height": [0]}) is None


def test_a_mark_that_does_not_name_the_lot_is_left_out(tmp_path, monkeypatch):
    """HAN-267's scanner layer read the mark as "Noe    anal"."""
    from harp import shipment_advice as sa
    text = ("Mill Shipment Advice\n"
            "Order No. HP075233-001   Company: HARMAC PACIFIC\n"
            "Customer Mark   Noe    anal\n"
            "Voyage No. 3019182   Voyage Code : SWIFT ARROW V.2606\n"
            "ORDER ITEM(S)\n"
            "HAN-267    3035214 9/20/2026 5,280 660  93.9975"
            "      1,307,445 1,228.966\n")
    monkeypatch.setattr(sa, "read_text", lambda path, ocr=True: text)
    monkeypatch.setattr(sa, "_text_layer", lambda path: text)
    monkeypatch.setattr(sa, "_scanner_layer", lambda path: False)
    said = []
    got = sa.read(str(tmp_path / "x.pdf"), log=said.append)
    assert got["lot"] == "HAN-267"
    assert "customer_mark" not in got
    assert got["customer_mark_unread"] == "Noe    anal"
    assert said and "does not name HAN-267" in said[0]


def test_a_scan_takes_its_mark_and_address_from_the_columns(tmp_path, monkeypatch):
    from harp import shipment_advice as sa
    text = ("Mill Shipment Advice\n"
            "Order No. HP075233-001   Company: HARMAC PACIFIC\n"
            "Customer Mark   Noe    anal     Ship To\n"
            "ORDER ITEM(S)\n"
            "HAN-267    3035214 9/20/2026 5,280 660  93.9975"
            "      1,307,445 1,228.966\n")
    monkeypatch.setattr(sa, "read_text", lambda path, ocr=True: text)
    monkeypatch.setattr(sa, "_text_layer", lambda path: text)
    monkeypatch.setattr(sa, "_scanner_layer", lambda path: True)
    monkeypatch.setattr(sa, "_columns", lambda path: {"left": LEFT, "right": RIGHT})
    got = sa.read(str(tmp_path / "x.pdf"), log=lambda *_: None)
    assert got["scanned"] is True and got["read_by"] == "ocr-columns"
    assert got["customer_mark"] == "HARMAC HAN-267 M10C GUN"
    assert got["ship_to"].endswith("SEOUL, KOREA, 100-192")
    assert got["bales"] == 5280 and got["units"] == 660
