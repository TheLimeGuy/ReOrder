from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace

import pytest
from pypdf import PdfWriter

from app.doc_parser import (
    _read_xlsx_stdlib,
    evaluate_item_discrepancies,
    match_lines_to_ticket_items,
    parse_decimal,
    parse_document_lines,
)
from app.order_service import extract_po_number_from_pdf
from app.security import DocumentSecurityError


def test_parse_decimal_formats() -> None:
    assert parse_decimal("1,374.24") == 1374.24
    assert parse_decimal("1 813,40") == 1813.40
    assert parse_decimal("182,15") == 182.15
    assert parse_decimal("2,00") == 2.0
    assert parse_decimal("R 350.00") == 350.0
    assert parse_decimal("ZAR 120.50") == 120.5
    assert parse_decimal("") is None
    assert parse_decimal("abc") is None


def test_parse_csv_and_match_with_fuzzy_suggestion() -> None:
    csv_bytes = (
        "SKU,Description,Qty,Unit Price,Line Total\n"
        "WX-CO101,2.4GHZ KB MS COMBO WINX,4,295.50,1182.00\n"
        "UG-HDMI-10110,HDMI 10M V1.4 WITH ETHERNET CABLE,1,272.00,272.00\n"
        "FREIGHT10,COURIERCO ROAD 10KG 2-3 DAY,1,0.00,0.00\n"
    ).encode("utf-8")

    parsed = parse_document_lines(csv_bytes, "quote.csv", "text/csv")
    assert parsed["parseStatus"] == "parsed"
    assert parsed["detectedLayout"] == "csv"
    assert len(parsed["lines"]) == 3
    assert parsed["lines"][0]["parseConfidence"] >= 0.9
    assert parsed["lines"][2]["isFreight"] is True

    ticket_items = [
        SimpleNamespace(
            id=1,
            sku="WX-CO101",
            item_no="WX-CO101",
            source_item_no=None,
            description="2.4GHZ KB MS COMBO WINX",
        ),
        SimpleNamespace(
            id=2,
            sku="UG-HDMI-10170",
            item_no="UG-HDMI-10170",
            source_item_no=None,
            description="HDMI 10M V1.4 1080P M TO M UGREEN",
        ),
    ]
    matched, unmatched = match_lines_to_ticket_items(parsed["lines"], ticket_items)
    assert len(matched) == 1
    assert matched[0]["matchedItemId"] == 1
    assert len(unmatched) == 2
    # Substituted HDMI cable should suggest item 2 via fuzzy match
    hdmi_extra = next(u for u in unmatched if u["rawSku"] == "UG-HDMI-10110")
    assert hdmi_extra["suggestedItemId"] == 2
    assert (hdmi_extra["matchScore"] or 0) >= 65.0


def _build_minimal_xlsx(rows: list[list[str]]) -> bytes:
    """Create a minimal valid XLSX archive using stdlib zipfile."""
    sheet_rows = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            col = chr(ord("A") + c_idx)
            is_num = val.replace(".", "", 1).isdigit()
            if is_num:
                cells.append(f'<c r="{col}{r_idx}"><v>{val}</v></c>')
            else:
                cells.append(f'<c r="{col}{r_idx}" t="inlineStr"><is><t>{val}</t></is></c>')
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(sheet_rows)}</sheetData></worksheet>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def test_parse_xlsx_bytes() -> None:
    xlsx_bytes = _build_minimal_xlsx(
        [
            ["SKU", "Description", "Qty", "Unit Price", "Line Total"],
            ["ATOM V750", "ANTEC PSU ATOM 750W", "4", "629.00", "2516.00"],
        ]
    )
    parsed = parse_document_lines(xlsx_bytes, "so.xlsx")
    assert parsed["parseStatus"] == "parsed"
    assert len(parsed["lines"]) == 1
    assert parsed["lines"][0]["rawSku"] == "ATOM V750"
    assert parsed["lines"][0]["qty"] == 4
    assert parsed["lines"][0]["unitPrice"] == 629.0


def test_unparseable_scanned_pdf_fallback() -> None:
    # Minimal PDF with empty text stream
    raw_pdf = (
        b"%PDF-1.4\n1 0 obj<<>>endobj\n"
        b"2 0 obj<< /Type /Catalog /Pages 3 0 R >>endobj\n"
        b"3 0 obj<< /Type /Pages /Kids [4 0 R] /Count 1 >>endobj\n"
        b"4 0 obj<< /Type /Page /Parent 3 0 R /MediaBox [0 0 612 792] >>endobj\n"
        b"xref\n0 5\n0000000000 65535 f \n"
        b"trailer<< /Size 5 /Root 2 0 R >>\nstartxref\n0\n%%EOF"
    )
    parsed = parse_document_lines(raw_pdf, "scanned_quote.pdf", "application/pdf")
    assert parsed["parseStatus"] == "unparseable"
    assert parsed["lines"] == []
    assert len(parsed["warnings"]) >= 1


def test_evaluate_item_discrepancies_tolerance() -> None:
    # Within 0.01 tolerance -> no price discrepancy
    assert (
        evaluate_item_discrepancies(
            po_qty=4,
            po_unit_price=100.00,
            doc_qty=4,
            doc_unit_price=100.01,
            is_partial=False,
        )
        == []
    )
    # Outside tolerance + overage
    descs = evaluate_item_discrepancies(
        po_qty=2,
        po_unit_price=100.00,
        doc_qty=4,
        doc_unit_price=110.00,
        is_partial=False,
    )
    types = {d["discrepancyType"] for d in descs}
    assert types == {"qty_overage", "price_increase"}
    # Partial mode suppresses missing/shortfall
    partial_descs = evaluate_item_discrepancies(
        po_qty=4,
        po_unit_price=100.00,
        doc_qty=0,
        doc_unit_price=None,
        is_partial=True,
    )
    assert partial_descs == []


def test_structural_pdf_layout_parsers() -> None:
    from app.doc_parser import (
        _parse_fincon_grv_lines,
        _parse_item_number_excl_lines,
        _parse_numbered_backorder_lines,
        _parse_numbered_units_lines,
        _parse_product_code_lines,
    )

    excl_lines = [
        "Item Number    Description                      Quantity    Unit Price    Total Excl",
        "ACM-PSU750     750W ATX Power Supply                   4        629.00      2,516.00",
        "Banking Details: Bank XYZ",
    ]
    parsed_excl, bo_note = _parse_item_number_excl_lines(excl_lines, "order.pdf")
    assert len(parsed_excl) == 1
    assert parsed_excl[0]["rawSku"] == "ACM-PSU750"
    assert parsed_excl[0]["qty"] == 4
    assert parsed_excl[0]["unitPrice"] == 629.0
    assert bo_note is None

    pc_lines = [
        "Product Code   Description                      Quantity    Unit Price    Total Excl",
        "NST-WN881ND    Wireless N PCIe Adapter                 3        185.00        555.00",
        "Sub-Total      555.00",
    ]
    parsed_pc = _parse_product_code_lines(pc_lines, "quote.pdf")
    assert len(parsed_pc) == 1
    assert parsed_pc[0]["rawSku"] == "NST-WN881ND"
    assert parsed_pc[0]["qty"] == 3

    bo_lines = [
        "Line   Code                Description                QReq   QBck   UnitPr      Nett",
        "1      MRD-WIN11-          OS Pro 64-bit                 5      2   200.00    600.00",
        "       PRO64               OEM License",
        "Total Excluding Tax",
    ]
    parsed_bo = _parse_numbered_backorder_lines(bo_lines, "so.pdf")
    assert len(parsed_bo) == 1
    assert parsed_bo[0]["rawSku"] == "MRD-WIN11-PRO64"
    assert parsed_bo[0]["qty"] == 3
    assert parsed_bo[0]["backorderQty"] == 2

    units_lines = [
        "Line   Code          Item Description                 Units   Unit Price    Total",
        "1      ORB-INK1      Black Ink Bottle                    10        99.00   990.00",
        "Total Excluding Tax",
    ]
    parsed_units = _parse_numbered_units_lines(units_lines, "inv.pdf")
    assert len(parsed_units) == 1
    assert parsed_units[0]["rawSku"] == "ORB-INK1"
    assert parsed_units[0]["qty"] == 10

    grv_lines = [
        "Item Number   Description              Unit   Quantity    Price   Total Excl     Tax   Total Incl",
        "GRV-SKU-1     USB-C Hub 6-in-1         EA            2   150.00       300.00   45.00       345.00",
        "Contact Person: Warehouse Team",
    ]
    parsed_grv = _parse_fincon_grv_lines(grv_lines, "grv.pdf")
    assert len(parsed_grv) == 1
    assert parsed_grv[0]["rawSku"] == "GRV-SKU-1"
    assert parsed_grv[0]["qty"] == 2


def test_suffix_and_prefix_sku_matching() -> None:
    ticket_items = [
        SimpleNamespace(
            id=1,
            sku="UG-USB3-20256",
            item_no="UG-USB3-20256",
            source_item_no=None,
            description="USB TO ETHERNET GIGABIT UGREEN",
        ),
        SimpleNamespace(
            id=2,
            sku="PCB_HOME_R516G-V1",
            item_no="PCB_HOME_R516G-V1",
            source_item_no=None,
            description="PCBUILDER R5-3400G 16GB 500GB SSD WIN11H",
        ),
        SimpleNamespace(
            id=3,
            sku="UG-HDMI-10170",
            item_no="UG-HDMI-10170",
            source_item_no=None,
            description="HDMI 10M V1.4 1080P @60 M TO M UGREEN",
        ),
    ]
    extracted = [
        {
            "rawSku": "CR111-20256",
            "description": "UGREEN USB 3.0 GIGABIT ETHERNET ADPT",
            "qty": 4,
            "unitPrice": 191.0,
            "lineTotal": 764.0,
            "sourceFilename": "so.pdf",
            "parseConfidence": 0.95,
            "isFreight": False,
        },
        {
            "rawSku": "PCB_HOME_R516G-",
            "description": "PCBUILDER R5-3400G 16GB 500GB",
            "qty": 8,
            "unitPrice": 7273.0,
            "lineTotal": 58184.0,
            "sourceFilename": "grv.pdf",
            "parseConfidence": 0.95,
            "isFreight": False,
        },
        {
            "rawSku": "HD104-10110",
            "description": "UGREEN HDMI M TO M 4K CBL 10M BLK",
            "qty": 1,
            "unitPrice": 272.0,
            "lineTotal": 272.0,
            "sourceFilename": "so.pdf",
            "parseConfidence": 0.95,
            "isFreight": False,
        },
    ]
    matched, unmatched = match_lines_to_ticket_items(extracted, ticket_items)
    assert {m["matchedItemId"] for m in matched} == {1, 2}
    assert len(unmatched) == 1
    assert unmatched[0]["rawSku"] == "HD104-10110"


def test_tabular_ignores_valid_until_width_and_preserves_ragged_rows() -> None:
    csv_bytes = (
        "Valid Until,Width,SKU,Description,Qty,Unit Price,Line Total\n"
        "2026-12-31,150mm,SKU-FULL,Full Row Item,2,100.00,200.00\n"
        "2026-12-31,120mm,SKU-RAGGED-1,Missing Total Row,3,50.00\n"
        "2026-12-31,80mm,SKU-RAGGED-2,Missing Price And Total,4\n"
    ).encode("utf-8")

    csv_parsed = parse_document_lines(csv_bytes, "quote.csv", "text/csv")
    assert csv_parsed["parseStatus"] == "parsed"
    assert [ln["rawSku"] for ln in csv_parsed["lines"]] == [
        "SKU-FULL",
        "SKU-RAGGED-1",
        "SKU-RAGGED-2",
    ]
    assert csv_parsed["lines"][1]["qty"] == 3
    assert csv_parsed["lines"][1]["unitPrice"] == 50.0
    assert csv_parsed["lines"][1]["lineTotal"] is None
    assert csv_parsed["lines"][2]["qty"] == 4
    assert csv_parsed["lines"][2]["unitPrice"] is None
    assert csv_parsed["lines"][2]["lineTotal"] is None

    xlsx_rows = [
        ["Valid Until", "Width", "SKU", "Description", "Qty", "Unit Price", "Line Total"],
        ["2026-12-31", "150mm", "SKU-FULL", "Full Row Item", "2", "100.00", "200.00"],
        ["2026-12-31", "120mm", "SKU-RAGGED-1", "Missing Total Row", "3", "50.00"],
    ]
    xlsx_bytes = _build_minimal_xlsx(xlsx_rows)
    stdlib_rows = _read_xlsx_stdlib(xlsx_bytes)
    assert len(stdlib_rows) == 3
    assert len(stdlib_rows[2]) == 6

    xlsx_parsed = parse_document_lines(xlsx_bytes, "quote.xlsx")
    assert xlsx_parsed["parseStatus"] == "parsed"
    assert [ln["rawSku"] for ln in xlsx_parsed["lines"]] == ["SKU-FULL", "SKU-RAGGED-1"]
    assert xlsx_parsed["lines"][1]["qty"] == 3
    assert xlsx_parsed["lines"][1]["unitPrice"] == 50.0
    assert xlsx_parsed["lines"][1]["lineTotal"] is None


def test_apple_za_and_lowercase_tp_link_sku_variants_match() -> None:
    ticket_items = [
        SimpleNamespace(
            id=1,
            sku="ZAMHFF4ZEA",
            item_no="ZAMHFF4ZEA",
            source_item_no=None,
            description="APPLE MACBOOK NEO 8GB 256GB",
        ),
        SimpleNamespace(
            id=2,
            sku="WN881ND",
            item_no="WN881ND",
            source_item_no=None,
            description="TP-LINK 300MBPS PCIE ADAPTER",
        ),
        SimpleNamespace(
            id=3,
            sku="tl-sg105",
            item_no="tl-sg105",
            source_item_no=None,
            description="TP-LINK 5 PORT GIGABIT SWITCH",
        ),
        SimpleNamespace(
            id=4,
            sku="MXK33ZE/A",
            item_no="MXK33ZE/A",
            source_item_no=None,
            description="APPLE MACBOOK AIR M3",
        ),
    ]
    extracted = [
        {
            "rawSku": "mhff4ze/a",
            "description": "Apple MacBook Neo",
            "qty": 1,
            "unitPrice": 15000.0,
            "lineTotal": 15000.0,
            "sourceFilename": "quote.csv",
            "parseConfidence": 0.9,
            "isFreight": False,
        },
        {
            "rawSku": "tl-wn881nd",
            "description": "TP-Link TL-WN881ND",
            "qty": 2,
            "unitPrice": 200.0,
            "lineTotal": 400.0,
            "sourceFilename": "quote.csv",
            "parseConfidence": 0.9,
            "isFreight": False,
        },
        {
            "rawSku": "SG105",
            "description": "TP-Link SG105 Switch",
            "qty": 3,
            "unitPrice": 300.0,
            "lineTotal": 900.0,
            "sourceFilename": "quote.csv",
            "parseConfidence": 0.9,
            "isFreight": False,
        },
        {
            "rawSku": "zamxk33zea",
            "description": "Apple MacBook Air M3",
            "qty": 1,
            "unitPrice": 20000.0,
            "lineTotal": 20000.0,
            "sourceFilename": "grv.csv",
            "parseConfidence": 0.9,
            "isFreight": False,
        },
    ]
    matched, unmatched = match_lines_to_ticket_items(extracted, ticket_items)
    assert unmatched == []
    assert {m["matchedItemId"] for m in matched} == {1, 2, 3, 4}


def _build_text_pdf(lines: list[str]) -> bytes:
    """Build a valid minimal PDF 1.4 with selectable Helvetica text."""
    ops = []
    for idx, line in enumerate(lines):
        escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        ops.append(f"BT /F1 10 Tf 40 {760 - idx * 14} Td ({escaped}) Tj ET")
    stream = "\n".join(ops).encode("latin-1")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n"
        ),
        b"4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
        f"5 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(buf)


def test_corrupt_and_encrypted_pdf_return_unparseable() -> None:
    corrupt = parse_document_lines(b"%PDF-1.4\ngarbage-not-a-real-pdf-trailer", "corrupt.pdf", "application/pdf")
    assert corrupt["parseStatus"] == "unparseable"
    assert corrupt["lines"] == []
    assert corrupt["warnings"]

    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret-pw")
    enc_buf = io.BytesIO()
    writer.write(enc_buf)
    encrypted = parse_document_lines(enc_buf.getvalue(), "encrypted.pdf", "application/pdf")
    assert encrypted["parseStatus"] == "unparseable"
    assert encrypted["lines"] == []
    assert encrypted["warnings"]


def test_pdf_po_text_extraction_and_po_number() -> None:
    pdf_bytes = _build_text_pdf(
        [
            "ACME SALES ORDER",
            "Order Number: SO-445566",
            "Item Number   Description   Quantity   Unit Price   Total Excl",
            "SKU-ALPHA   Widget Alpha 1TB   3   400.00   1200.00",
            "Total Excluding Tax   1200.00",
        ]
    )
    parsed = parse_document_lines(pdf_bytes, "acme_po.pdf", "application/pdf")
    assert parsed["parseStatus"] == "parsed"
    assert parsed["documentRef"] == "SO-445566"
    assert len(parsed["lines"]) == 1
    assert parsed["lines"][0]["rawSku"] == "SKU-ALPHA"
    assert parsed["lines"][0]["qty"] == 3
    assert parsed["lines"][0]["unitPrice"] == 400.0
    assert extract_po_number_from_pdf(pdf_bytes, "acme_po.pdf") == "SO-445566"


def test_stdlib_xlsx_shared_strings_and_security_rejections() -> None:
    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>SKU</t></si><si><t>Description</t></si><si><t>Qty</t></si>"
        "<si><t>Unit Price</t></si><si><t>SS-100</t></si><si><t>Shared String SSD</t></si>"
        "</sst>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1">'
        '<c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c>'
        '<c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c>'
        "</row>"
        '<row r="2">'
        '<c r="A2" t="s"><v>4</v></c><c r="B2" t="s"><v>5</v></c>'
        '<c r="C2"><v>5</v></c><c r="D2"><v>249.50</v></c>'
        "</row>"
        "</sheetData></worksheet>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/sharedStrings.xml", shared_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    parsed = parse_document_lines(buf.getvalue(), "shared.xlsx")
    assert parsed["parseStatus"] == "parsed"
    assert parsed["lines"][0]["rawSku"] == "SS-100"
    assert parsed["lines"][0]["description"] == "Shared String SSD"
    assert parsed["lines"][0]["qty"] == 5
    assert parsed["lines"][0]["unitPrice"] == 249.5

    # Corrupt zip raises DocumentSecurityError
    with pytest.raises(DocumentSecurityError):
        _read_xlsx_stdlib(b"not-a-zip-archive")

    # Non-XLSX zip lacking xl/ directory raises DocumentSecurityError
    non_xlsx = io.BytesIO()
    with zipfile.ZipFile(non_xlsx, "w") as zf:
        zf.writestr("hello.txt", "world")
    with pytest.raises(DocumentSecurityError):
        _read_xlsx_stdlib(non_xlsx.getvalue())

    # XXE / DOCTYPE inside worksheet XML is rejected by defusedxml
    xxe_buf = io.BytesIO()
    with zipfile.ZipFile(xxe_buf, "w") as zf:
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><worksheet><sheetData/></worksheet>',
        )
    with pytest.raises(DocumentSecurityError):
        _read_xlsx_stdlib(xxe_buf.getvalue())


def test_evaluate_item_discrepancies_zero_po_unit_price() -> None:
    descs = evaluate_item_discrepancies(po_qty=5, po_unit_price=0.0, doc_qty=5, doc_unit_price=125.0)
    assert len(descs) == 1
    assert descs[0]["discrepancyType"] == "price_increase"
    assert descs[0]["expectedUnitPrice"] == 0.0
    assert descs[0]["actualUnitPrice"] == 125.0
    assert descs[0]["priceDiff"] == 125.0
    assert descs[0]["priceDiffPct"] is None

    assert evaluate_item_discrepancies(po_qty=5, po_unit_price=0.0, doc_qty=5, doc_unit_price=0.0) == []
