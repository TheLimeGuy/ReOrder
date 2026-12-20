from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db as db_module
from app import stock_import
from app.xml_feeds import xml_registry
from tests.auth_helpers import make_authenticated_client


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'test_reorder.db'}"
    docs_dir = tmp_path / "documents"
    db_module.configure_database(db_url, docs_dir)
    xml_registry.clear_uploaded()
    yield
    xml_registry.clear_uploaded()


def _upload_synthetic_catalog(client: TestClient) -> None:
    csv_data = (
        '"ITEMNO","DESCRIPTION","CAT","GROUP","PERIOD 16","IN STOCK","COST","SUPPLIER"\r\n'
        '"EXIST-1","KINGSTON 1TB M.2 NVME SSD","SSD","",2.00,0.00,1000.00,"SYNTECH"\r\n'
        '"LOGI-M171","LOGI M171 WIRELESS MOUSE BK","MSW","",2.00,0.00,150.00,"SYNTECH"\r\n'
    ).encode("cp1252")
    res = client.post(
        "/api/analyze",
        files={"file": ("STOCKLEVELINFO.TXT", csv_data, "text/plain")},
    )
    assert res.status_code == 200


def test_stock_import_csv_54_columns_cp1252_and_constraints() -> None:
    rows_input = [
        {
            "sku": "VERY-LONG-SKU-1234567890-EXTRA",
            "description": "Crucial P3 Plus 1TB M.2 NVMe PCIe Gen4 Internal Solid State Drive™",
            "cat": "SSD",
            "unitPrice": 1234.56789,
            "supplierKey": "syntech",
            "supplierDisplay": "Syntech",
        }
    ]
    defaults = stock_import.validate_stock_import_defaults(
        {
            "includeHeaderRow": True,
            "unit": "EA",
            "salacc": "001200",
            "cstacc": "002300",
            "retailMarkupPct": 25.0,
            "supplierCodes": {"syntech": {"supplierDisplay": "Syntech", "suppCode": "SYN01"}},
        }
    )
    xml_idx = {
        "by_pair": {
            "syntech::very-long-sku-1234567890-extra": {
                "brand": "CRUCIAL-BRAND-LONG",
                "vendorCode": "VND-123",
                "barcode": "0708056073916",
                "url": "https://example.com/ssd",
                "weight": 0.125,
                "boxWidth": 10.0,
                "boxLength": 15.0,
                "boxHeight": 2.0,
                "warranty": 36,
            }
        },
        "by_sku": {},
    }

    raw = stock_import.export_stock_import_csv(rows_input, defaults=defaults, xml_index=xml_idx)
    assert b"\r\n" in raw
    text = raw.decode("cp1252")
    parsed = list(csv.reader(io.StringIO(text)))
    assert len(parsed) == 2
    header, row = parsed[0], parsed[1]
    assert tuple(header) == stock_import.STOCK_IMPORT_COLUMNS
    assert len(header) == 54
    assert len(row) == 54

    col = dict(zip(header, row))
    assert len(col["STOCKNO"]) <= 25
    assert len(col["DESCRIP"]) <= 40
    assert "™" not in col["DESCRIP"]
    assert col["COST"] == "1234.5679"
    assert col["UNIT"] == "EA"
    assert col["CATEGORY"] == "SSD"
    assert col["SALACC"] == "001200"  # leading zeros preserved
    assert col["CSTACC"] == "002300"
    assert col["SUPPCODE"] == "SYN01"
    assert col["SUPSTOCKNO"] == "VND-123"
    assert col["STOCKBAR"] == "0708056073916"
    assert col["BRAND"] == "CRUCIAL-BRAND-L"  # truncated to 15
    assert col["WARANT"] == "36"
    assert col["WEIGHT"] == "0.1250"
    assert col["RETAILA"] == "1543.2099"
    assert col["RETAILF"] == "1543.2099"

    # Default includeHeaderRow=False emits raw data rows only (Fincon format)
    no_hdr_defaults = stock_import.validate_stock_import_defaults({"includeHeaderRow": False})
    raw_no_hdr = stock_import.export_stock_import_csv(rows_input, defaults=no_hdr_defaults, xml_index=xml_idx)
    parsed_no_hdr = list(csv.reader(io.StringIO(raw_no_hdr.decode("cp1252"))))
    assert len(parsed_no_hdr) == 1
    assert parsed_no_hdr[0][0] == "VERY-LONG-SKU-1234567890-"


def test_defaults_api_validation_and_persistence() -> None:
    client = make_authenticated_client()

    g1 = client.get("/api/stock-import/defaults")
    assert g1.status_code == 200
    assert g1.json()["defaults"]["includeHeaderRow"] is False

    # Reject invalid UNIT (>2 chars) and SUPPCODE (>6 chars)
    bad_unit = client.put("/api/stock-import/defaults", json={"unit": "EACH"})
    assert bad_unit.status_code == 400

    bad_supp = client.put(
        "/api/stock-import/defaults",
        json={"supplierCodes": {"syntech": {"supplierDisplay": "Syntech", "suppCode": "TOOLONG1"}}},
    )
    assert bad_supp.status_code == 400

    ok = client.put(
        "/api/stock-import/defaults",
        json={
            "includeHeaderRow": False,
            "unit": "EA",
            "salacc": "001100",
            "cstacc": "002100",
            "retailMarkupPct": 30,
            "supplierCodes": {"syntech": {"supplierDisplay": "Syntech", "suppCode": "SYN01"}},
        },
    )
    assert ok.status_code == 200
    assert ok.json()["defaults"]["salacc"] == "001100"

    g2 = client.get("/api/stock-import/defaults")
    assert g2.json()["defaults"]["supplierCodes"]["syntech"]["suppCode"] == "SYN01"


def test_catalog_detection_and_bulk_zip_exports_with_new_and_alt_items() -> None:
    client = make_authenticated_client()
    _upload_synthetic_catalog(client)

    # Load a Pinnacle XML feed with barcode + brand metadata for XML enrichment
    pinnacle_xml = b"""<?xml version="1.0"?>
    <Pinnacle>
      <PTH_XaltPL_Feed_SPMRH001>
        <StockCode>PIN-NEW-1</StockCode>
        <Brand>Port</Brand>
        <BarcodeEAN>3567041605191</BarcodeEAN>
        <ProdName>Port Courchevel Black 15.6" Backpack</ProdName>
        <ProdPriceExclVAT>450.00</ProdPriceExclVAT>
        <ProdQty>5</ProdQty>
        <ProdExternalURL>https://www.pinnacle.co.za/bag</ProdExternalURL>
        <TopCat>computing/bags-sleeves/backpacks</TopCat>
      </PTH_XaltPL_Feed_SPMRH001>
    </Pinnacle>"""
    xml_registry.add_bytes(pinnacle_xml, "pinnacle.xml", source="upload")

    # Add 1 existing catalog item (Syntech), 1 unseen cross-brand alternative (Syntech), and 1 new XML item (Pinnacle)
    add_res = client.post(
        "/api/cart/items",
        json={
            "items": [
                {
                    "itemNo": "EXIST-1",
                    "sku": "EXIST-1",
                    "isAlternative": False,
                    "isNewItem": False,
                    "description": "EXISTING 1TB SSD",
                    "supplierRaw": "Syntech",
                    "cat": "SSD",
                    "unitPrice": 1000.0,
                    "orderedQty": 2,
                    "calculatedRecommendedQty": 2,
                },
                {
                    "itemNo": "ALT-NEW-99",
                    "sku": "ALT-NEW-99",
                    "sourceItemNo": "EXIST-1",
                    "isAlternative": True,
                    "isNewItem": False,
                    "description": "Crucial P3 1TB M.2 NVMe SSD",
                    "supplierRaw": "Syntech",
                    "cat": "SSD",
                    "unitPrice": 950.0,
                    "orderedQty": 3,
                    "calculatedRecommendedQty": 3,
                },
                {
                    "itemNo": "PIN-NEW-1",
                    "sku": "PIN-NEW-1",
                    "isAlternative": False,
                    "isNewItem": True,
                    "description": 'Port Courchevel Black 15.6" Backpack',
                    "supplierRaw": "Pinnacle",
                    "cat": "—",
                    "unitPrice": 450.0,
                    "orderedQty": 4,
                    "calculatedRecommendedQty": 4,
                },
            ]
        },
    )
    assert add_res.status_code == 200
    cart = add_res.json()["cart"]
    assert cart["newItemCount"] == 2
    by_sku = {it["sku"]: it for it in cart["items"]}
    assert by_sku["EXIST-1"]["needsStockImport"] is False
    assert by_sku["ALT-NEW-99"]["needsStockImport"] is True
    assert by_sku["PIN-NEW-1"]["needsStockImport"] is True
    assert by_sku["PIN-NEW-1"]["finconCategory"] == "BAG"

    # Cart bulk ZIP (#63 + #64) contains both supplier PO CSVs + StockImport-NewItems.csv
    cart_zip_res = client.get("/api/cart/export-all-po")
    assert cart_zip_res.status_code == 200
    with zipfile.ZipFile(io.BytesIO(cart_zip_res.content)) as zf:
        names = set(zf.namelist())
        assert "Syntech.csv" in names
        assert "Pinnacle.csv" in names
        assert "StockImport-NewItems.csv" in names
        si_rows = list(csv.reader(io.StringIO(zf.read("StockImport-NewItems.csv").decode("cp1252"))))
        assert [r[0] for r in si_rows] == ["PIN-NEW-1", "ALT-NEW-99"]
        # Pinnacle row enriched with XML barcode & brand
        pin_row = si_rows[0]
        assert pin_row[14] == "3567041605191"  # STOCKBAR
        assert pin_row[35] == "PORT"  # BRAND

    # Checkout both suppliers
    co_syn = client.post("/api/cart/checkout/syntech").json()["ticket"]
    co_pin = client.post("/api/cart/checkout/pinnacle").json()["ticket"]
    assert co_syn["newItemCount"] == 1
    assert co_pin["newItemCount"] == 1

    # Ticket Stock Import CSV
    t_si = client.get(f"/api/orders/{co_syn['id']}/export-stock-import")
    assert t_si.status_code == 200
    t_rows = list(csv.reader(io.StringIO(t_si.content.decode("cp1252"))))
    assert len(t_rows) == 1
    assert t_rows[0][0] == "ALT-NEW-99"

    # Orders bulk ZIP (#63 + #64)
    orders_zip = client.get("/api/orders/export-all-po?scope=pending_po")
    assert orders_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(orders_zip.content)) as zf:
        names = set(zf.namelist())
        assert f"Syntech-{co_syn['ticketNumber']}.csv" in names
        assert f"Pinnacle-{co_pin['ticketNumber']}.csv" in names
        assert "StockImport-NewItems.csv" in names


def test_same_brand_duplicate_uses_existing_itemno_in_po_and_skips_stock_import() -> None:
    client = make_authenticated_client()
    _upload_synthetic_catalog(client)

    # Same-brand alternative (LOGI-M171 in catalog vs Logitech M171 from Pinnacle with different SKU)
    # Plus a cross-brand alternative (Crucial SSD for Kingston EXIST-1)
    add_res = client.post(
        "/api/cart/items",
        json={
            "items": [
                {
                    "itemNo": "PIN-M171-ALT",
                    "sku": "PIN-M171-ALT",
                    "sourceItemNo": "LOGI-M171",
                    "isAlternative": True,
                    "isNewItem": False,
                    "description": "Logitech M171 Wireless Mouse Black",
                    "supplierRaw": "Pinnacle",
                    "cat": "MSW",
                    "unitPrice": 140.0,
                    "orderedQty": 5,
                    "calculatedRecommendedQty": 5,
                },
                {
                    "itemNo": "CRU-SSD-1TB",
                    "sku": "CRU-SSD-1TB",
                    "sourceItemNo": "EXIST-1",
                    "isAlternative": True,
                    "isNewItem": False,
                    "description": "Crucial P3 1TB M.2 NVMe SSD",
                    "supplierRaw": "Pinnacle",
                    "cat": "SSD",
                    "unitPrice": 900.0,
                    "orderedQty": 2,
                    "calculatedRecommendedQty": 2,
                },
            ]
        },
    )
    assert add_res.status_code == 200
    cart = add_res.json()["cart"]
    assert cart["supplierLinkCount"] == 1
    assert cart["newItemCount"] == 1
    by_sku = {it["sku"]: it for it in cart["items"]}

    dup = by_sku["PIN-M171-ALT"]
    assert dup["isSameBrandDuplicate"] is True
    assert dup["exportItemNo"] == "LOGI-M171"
    assert dup["needsStockImport"] is False

    cross = by_sku["CRU-SSD-1TB"]
    assert cross["isSameBrandDuplicate"] is False
    assert cross["exportItemNo"] == "CRU-SSD-1TB"
    assert cross["needsStockImport"] is True

    # Cart Stock Import CSV only includes CRU-SSD-1TB, NOT PIN-M171-ALT
    si_res = client.get("/api/cart/export-stock-import/pinnacle")
    assert si_res.status_code == 200
    si_rows = list(csv.reader(io.StringIO(si_res.content.decode("cp1252"))))
    assert [r[0] for r in si_rows] == ["CRU-SSD-1TB"]

    # Checkout Pinnacle -> PO CSV uses existing LOGI-M171 for the same-brand dup, CRU-SSD-1TB for cross-brand
    ticket = client.post("/api/cart/checkout/pinnacle").json()["ticket"]
    assert ticket["supplierLinkCount"] == 1
    assert ticket["newItemCount"] == 1

    po_res = client.get(f"/api/orders/{ticket['id']}/export-po")
    assert po_res.status_code == 200
    po_rows = list(csv.reader(io.StringIO(po_res.text)))
    assert po_rows[0] == ["Item Number", "Quantity", "Unit Price"]
    assert [r[0] for r in po_rows[1:]] == ["LOGI-M171", "CRU-SSD-1TB"]

    # Ticket Stock Import CSV also excludes PIN-M171-ALT
    t_si = client.get(f"/api/orders/{ticket['id']}/export-stock-import")
    assert t_si.status_code == 200
    t_si_rows = list(csv.reader(io.StringIO(t_si.content.decode("cp1252"))))
    assert [r[0] for r in t_si_rows] == ["CRU-SSD-1TB"]


def test_stock_import_disambiguates_25_char_prefix_collisions() -> None:
    sku_a = "SHARED-PREFIX-12345678901-AAA1"  # 30 chars, shares 25-char prefix
    sku_b = "SHARED-PREFIX-12345678901-BBB2"  # 30 chars, shares 25-char prefix
    assert len(sku_a) == 30
    assert len(sku_b) == 30
    assert sku_a[:25] == sku_b[:25]

    items = [
        {"sku": sku_a, "description": "Widget Alpha", "cat": "UNI", "unitPrice": 100.0},
        {"sku": sku_b, "description": "Widget Beta", "cat": "UNI", "unitPrice": 200.0},
        {"sku": sku_a, "description": "Widget Alpha Duplicate", "cat": "UNI", "unitPrice": 100.0},
    ]
    defaults = stock_import.validate_stock_import_defaults({"includeHeaderRow": True})
    rows = stock_import.build_stock_import_rows(items, defaults=defaults, xml_index={})
    assert len(rows) == 2
    stocknos = [r["STOCKNO"] for r in rows]
    assert stocknos[0] != stocknos[1]
    assert all(1 <= len(sn) <= 25 for sn in stocknos)

    # Order-independent deterministic STOCKNO generation
    rows_rev = stock_import.build_stock_import_rows([items[1], items[0]], defaults=defaults, xml_index={})
    assert [r["STOCKNO"] for r in rows_rev] == [stocknos[1], stocknos[0]]

    # Exact 25-char SKU + colliding 30-char SKU keeps exact 25-char SKU untouched
    exact_25 = sku_a[:25]
    mixed_rows = stock_import.build_stock_import_rows(
        [
            {"sku": sku_a, "description": "Longer SKU", "cat": "UNI", "unitPrice": 100.0},
            {"sku": exact_25, "description": "Exact 25 SKU", "cat": "UNI", "unitPrice": 150.0},
        ],
        defaults=defaults,
        xml_index={},
    )
    assert len(mixed_rows) == 2
    assert mixed_rows[1]["STOCKNO"] == exact_25
    assert mixed_rows[0]["STOCKNO"] != exact_25
    assert len(mixed_rows[0]["STOCKNO"]) <= 25

    # Fincon CSV export emits both rows distinctly
    csv_bytes = stock_import.export_stock_import_csv(items, defaults=defaults, xml_index={})
    parsed = list(csv.reader(io.StringIO(csv_bytes.decode("cp1252"))))
    assert len(parsed) == 3  # header + 2 items
    assert parsed[1][0] != parsed[2][0]


def test_stock_import_missing_supplier_defaults_and_header_toggle() -> None:
    items = [
        {"sku": "NOSUP-1", "description": "No Supplier Item", "supplierRaw": "", "cat": "", "unitPrice": 50.0},
        {"sku": "DASHSUP-2", "description": "Dash Supplier Item", "supplierRaw": "—", "cat": "NET", "unitPrice": 75.0},
        {
            "sku": "UNMAPPED-3",
            "description": "Unmapped Supplier Item",
            "supplierRaw": "Mystery Corp",
            "cat": "SSD",
            "unitPrice": 120.0,
        },
    ]
    with_hdr = stock_import.validate_stock_import_defaults(
        {
            "includeHeaderRow": True,
            "defaultCategory": "GEN",
            "supplierCodes": {"syntech": {"supplierDisplay": "Syntech", "suppCode": "SYN01"}},
        }
    )
    rows_hdr = list(
        csv.reader(
            io.StringIO(stock_import.export_stock_import_csv(items, defaults=with_hdr, xml_index={}).decode("cp1252"))
        )
    )
    assert len(rows_hdr) == 4
    assert tuple(rows_hdr[0]) == stock_import.STOCK_IMPORT_COLUMNS
    header = rows_hdr[0]
    for data_row in rows_hdr[1:]:
        col = dict(zip(header, data_row))
        assert col["SUPPCODE"] == ""
    assert dict(zip(header, rows_hdr[1]))["CATEGORY"] == "GEN"

    no_hdr = stock_import.validate_stock_import_defaults({"includeHeaderRow": False, "defaultCategory": "GEN"})
    rows_no_hdr = list(
        csv.reader(
            io.StringIO(stock_import.export_stock_import_csv(items, defaults=no_hdr, xml_index={}).decode("cp1252"))
        )
    )
    assert len(rows_no_hdr) == 3
    assert [r[0] for r in rows_no_hdr] == ["NOSUP-1", "DASHSUP-2", "UNMAPPED-3"]

    # Force fallback numeric suffix path inside _disambiguate_stockno
    base = "SHARED-PREFIX-12345678901"
    full = f"{base}-EXTRA"
    primary = stock_import._disambiguate_stockno(full, base, set())
    fallback = stock_import._disambiguate_stockno(full, base, {primary.lower()})
    assert fallback != primary
    assert len(fallback) <= 25
    assert fallback.endswith("-1")
