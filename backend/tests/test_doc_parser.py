from __future__ import annotations

import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.doc_parser import (
    _read_xlsx_stdlib,
    evaluate_item_discrepancies,
    match_lines_to_ticket_items,
    parse_decimal,
    parse_document_lines,
)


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
        "RHERDM10,RHENUS ROAD 10KG 2-3 DAY,1,0.00,0.00\n"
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
                cells.append(
                    f'<c r="{col}{r_idx}" t="inlineStr"><is><t>{val}</t></is></c>'
                )
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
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


def test_real_supplier_pdfs_when_present() -> None:
    docs_root = Path(__file__).resolve().parents[1] / "data" / "documents"
    if not docs_root.exists():
        pytest.skip("Local data/documents directory not present")

    syntech_so = docs_root / "8" / "0c3bc8f01cad410ab51daaad95b17ec2_SALESORDER_01111451-MAT012_1_1_.pdf"
    if syntech_so.exists():
        res = parse_document_lines(syntech_so.read_bytes(), syntech_so.name, "application/pdf")
        assert res["parseStatus"] == "parsed"
        assert res["detectedLayout"] == "syntech"
        skus = {ln["rawSku"] for ln in res["lines"]}
        assert "ATOM V750" in skus
        assert "AT-GPUH-ARGB-BK" in skus

    pinnacle_quote = docs_root / "4" / "1946285f663a44cb9a27fe3f99463e24_Z_PROFORMAXzuubb_80_.pdf"
    if pinnacle_quote.exists():
        res = parse_document_lines(pinnacle_quote.read_bytes(), pinnacle_quote.name, "application/pdf")
        assert res["parseStatus"] == "parsed"
        assert res["detectedLayout"] == "pinnacle"
        skus = {ln["rawSku"] for ln in res["lines"]}
        assert "TL-WN881ND" in skus
        assert "WDBYVG0020BBL-WESN" in skus

    rectron_so = docs_root / "5" / "c917460d41a84ccd84a8053d2c9ac54f_Open_12991769.pdf"
    if rectron_so.exists():
        res = parse_document_lines(rectron_so.read_bytes(), rectron_so.name, "application/pdf")
        assert res["parseStatus"] == "parsed"
        assert res["detectedLayout"] == "rectron"
        skus = {ln["rawSku"] for ln in res["lines"]}
        assert "DSP-WIN11-PRO64" in skus
        assert "TP ES224G" in skus

    grv_syntech = docs_root / "8" / "fce5924f54ac407097d4f1a588f4c510_GRVSUPP_00040636.pdf"
    if grv_syntech.exists():
        res = parse_document_lines(grv_syntech.read_bytes(), grv_syntech.name, "application/pdf")
        assert res["parseStatus"] == "parsed"
        assert res["detectedLayout"] == "fincon_grv"
        assert len(res["lines"]) == 19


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
