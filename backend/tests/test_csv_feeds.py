from __future__ import annotations

import io
import socket
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

import app.main as main_module
from app.csv_feeds import _detect_delimiter, _parse_csv_price, parse_csv_feed
from app.description_matcher import (
    CatalogMatchContext,
    assign_similarity_groups,
    load_dictionary,
    match_catalog_to_supplier_items,
    normalize_for_search,
    search_unmatched_supplier_items,
)
from app.description_templates import extract_normalized_brand
from app.session_store import session_store
from app.xml_feeds import XmlFeedRegistry, xml_registry
from tests.auth_helpers import make_authenticated_client


@pytest.fixture(autouse=True)
def _isolated_csv_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main_module, "FEEDS_DIR", tmp_path)
    orig_feeds = dict(xml_registry._feeds)
    orig_path = session_store.state_path
    orig_epoch = session_store.dataset_epoch
    orig_devices = dict(session_store.devices)

    xml_registry._feeds.clear()
    session_store.state_path = tmp_path / "device_state.json"
    session_store.dataset_epoch = 1
    session_store.devices.clear()

    yield tmp_path

    xml_registry._feeds.clear()
    xml_registry._feeds.update(orig_feeds)
    session_store.state_path = orig_path
    session_store.dataset_epoch = orig_epoch
    session_store.devices = orig_devices


def test_parse_vanguard_format_csv() -> None:
    raw = (
        "ItemId,Description,QtyAvailable,Price,SupplierItemId,ProductLine,Status,UPCBarcode,Primary Image,Thumbnail\n"
        "5E1200UI,Eaton 5E 1200 USB IEC G2 1200VA UPS,14,1855.00,5E1200UI,Eaton,Active,3553340704277,https://api.vanguard.example/customer/PartImage.ashx?partnum=5E1200UI,https://api.vanguard.example/customer/PartImage.ashx?partnum=5E1200UI&thumb=true\n"
        '300e 81MB0069SN,Lenovo 300e Gen2 11.6" Celeron 8GB 64GB,0,5550.00,81MB0069SN,Lenovo,Active,195891795828,,https://api.vanguard.example/customer/PartImage.ashx?partnum=300e&thumb=true\n'
    ).encode("utf-8")

    supplier, items, detected = parse_csv_feed(io.BytesIO(raw), filename="VanguardStock.csv")
    assert supplier == "Vanguard"
    assert len(items) == 2

    assert detected["sku"] == "ItemId"
    assert detected["vendorCode"] == "SupplierItemId"
    assert detected["description"] == "Description"
    assert detected["stockQty"] == "QtyAvailable"
    assert detected["price"] == "Price"
    assert detected["brand"] == "ProductLine"
    assert detected["barcode"] == "UPCBarcode"
    assert detected["imageUrl"] == "Primary Image"

    first = items[0]
    assert first["supplierName"] == "Vanguard"
    assert first["sku"] == "5E1200UI"
    assert first["vendorCode"] == "5E1200UI"
    assert first["description"] == "Eaton 5E 1200 USB IEC G2 1200VA UPS"
    assert first["stockQty"] == 14
    assert first["price"] == 1855.0
    assert first["brand"] == "Eaton"
    assert first["category"] is None
    assert first["barcode"] == "3553340704277"
    assert first["imageUrl"] == "https://api.vanguard.example/customer/PartImage.ashx?partnum=5E1200UI"

    # Thumbnail fallback when Primary Image is empty
    second = items[1]
    assert second["vendorCode"] == "81MB0069SN"
    assert second["stockQty"] == 0
    assert second["imageUrl"] == "https://api.vanguard.example/customer/PartImage.ashx?partnum=300e&thumb=true"


def test_parse_different_wording_and_prefers_dealer_excl_price() -> None:
    raw = (
        "Part #,Product Title,SOH,Dealer Excl VAT,RRP Incl VAT,MPN,Make,EAN-13,Photo URL\n"
        "ACME-100,TP-Link Archer AX55 WiFi 6 Gigabit Router,8,R 1 499.00,R 2 199.00,ARCHER-AX55,TP-Link,6935364071233,https://cdn.acme.co.za/img/ax55.jpg\n"
    ).encode("utf-8")

    supplier, items, detected = parse_csv_feed(io.BytesIO(raw), filename="acme_pricelist_2026-12-11.csv")
    assert supplier == "Acme"
    assert detected["sku"] == "Part #"
    assert detected["description"] == "Product Title"
    assert detected["stockQty"] == "SOH"
    assert detected["price"] == "Dealer Excl VAT"
    assert detected["vendorCode"] == "MPN"
    assert detected["brand"] == "Make"
    assert detected["barcode"] == "EAN-13"
    assert detected["imageUrl"] == "Photo URL"

    item = items[0]
    assert item["sku"] == "ACME-100"
    assert item["vendorCode"] == "ARCHER-AX55"
    assert item["price"] == 1499.0
    assert item["stockQty"] == 8
    assert item["brand"] == "TP-Link"
    assert item["barcode"] == "6935364071233"


def test_parse_cryptic_headers_via_content_profiling() -> None:
    raw = (
        "Col1,Col2,Col3,Col4,Col5,Col6\n"
        'SKU-001,Kingston 512GB NVMe M.2 2280 Internal SSD,12,"R 1,299.50",0740617324561,https://cdn.example.com/images/ssd1.png\n'
        'SKU-002,Kingston 1TB NVMe M.2 2280 Internal SSD,4,"R 2,199.00",0740617324578,https://cdn.example.com/images/ssd2.png\n'
        "SKU-003,SanDisk 128GB USB 3.2 Flash Drive Black,30,R 199.00,0619659187651,https://cdn.example.com/images/usb.png\n"
    ).encode("utf-8")

    supplier, items, _detected = parse_csv_feed(io.BytesIO(raw), filename="Contoso_Feed.csv")
    assert supplier == "Contoso"
    assert len(items) == 3
    assert items[0]["sku"] == "SKU-001"
    assert "Kingston 512GB" in items[0]["description"]
    assert items[0]["stockQty"] == 12
    assert items[0]["price"] == 1299.5
    assert items[0]["barcode"] == "0740617324561"
    assert items[0]["imageUrl"] == "https://cdn.example.com/images/ssd1.png"


def test_parse_multi_warehouse_stock_columns() -> None:
    raw = ("Code,Title,Excl,CPT,JHB,DBN\nWH-1,Logitech MX Master 3S Wireless Mouse,1899.00,5,12,0\n").encode("utf-8")

    supplier, items, detected = parse_csv_feed(io.BytesIO(raw), filename="Distro.csv")
    assert supplier == "Distro"
    assert detected["stockQty"] == "CPT + JHB + DBN"
    assert items[0]["stockQty"] == 17
    assert items[0]["stockBreakdown"] == "CPT: 5, JHB: 12, DBN: 0"


def test_parse_messy_csv_edge_cases() -> None:
    # Semicolon + European decimal + UTF-8 BOM + preamble banner + text stock + Discontinued status
    bom_semicolon = (
        '\ufeff"Distributor Stocklist - Generated 2026-12-11"\n'
        "\n"
        "Stock Code;Item Description;Stock;Price;Status;Image\n"
        "MOD-1;Samsung 27-inch QHD IPS Monitor;10+;1.299,50;Active;https://api.vanguard.example/img/1.jpg\n"
        "MOD-2;Samsung 24-inch FHD Monitor;In Stock;899,00;Discontinued;https://api.vanguard.example/img/2.jpg\n"
        "MOD-3;LG 32-inch 4K Monitor;Out of Stock;4.500,00;Active;https://api.vanguard.example/img/3.jpg\n"
        "MOD-4;Dell 24-inch Monitor;>25;POA;Active;https://api.vanguard.example/img/4.jpg\n"
    ).encode("utf-8")

    # Generic filename -> infers supplier from image URL host (api.vanguard.example -> Vanguard)
    supplier, items, _ = parse_csv_feed(io.BytesIO(bom_semicolon), filename="stocklist.csv")
    assert supplier == "Vanguard"
    assert len(items) == 4
    assert items[0]["stockQty"] == 10
    assert items[0]["price"] == 1299.5
    # Discontinued forces stockQty = 0
    assert items[1]["stockQty"] == 0
    assert items[1]["price"] == 899.0
    assert items[2]["stockQty"] == 0
    assert items[2]["price"] == 4500.0
    assert items[3]["stockQty"] == 25
    assert items[3]["price"] is None

    # Tab-delimited TSV
    tsv = "SKU\tName\tQty\tCost\nTSV-1\tCat6 Patch Cable 2m Blue\t15\t45.50\n".encode("utf-8")
    sup_tsv, items_tsv, _ = parse_csv_feed(io.BytesIO(tsv), filename="CableCo.tsv")
    assert sup_tsv == "Cable Co"
    assert items_tsv[0]["sku"] == "TSV-1"
    assert items_tsv[0]["stockQty"] == 15
    assert items_tsv[0]["price"] == 45.5

    # Invalid inputs raise ValueError
    with pytest.raises(ValueError):
        parse_csv_feed(io.BytesIO(b""), filename="empty.csv")
    with pytest.raises(ValueError):
        parse_csv_feed(io.BytesIO(b"\x00\x01\x02\x03"), filename="bin.csv")
    with pytest.raises(ValueError):
        parse_csv_feed(io.BytesIO(b"OnlyOneColumn\nValue1\n"), filename="bad.csv")


def test_csv_upload_url_persistence_and_local_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    csv_v1 = (
        "ItemId,Description,QtyAvailable,Price,SupplierItemId,ProductLine\n"
        "MUS-1,Vanguard UPS 1000VA,3,1500.00,MUS-1,Mecer\n"
    ).encode("utf-8")
    csv_v2 = (
        "ItemId,Description,QtyAvailable,Price,SupplierItemId,ProductLine\n"
        "MUS-2,Vanguard UPS 2000VA,9,2500.00,MUS-2,Mecer\n"
    ).encode("utf-8")

    # Unrelated non-product CSV in project root should be safely skipped by sync
    (tmp_path / "notes.csv").write_text("colA\nhello\n", encoding="utf-8")

    client = make_authenticated_client()
    res = client.post(
        "/api/xml/upload",
        files={"files": ("VanguardStock.csv", csv_v1, "text/csv")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["savedFiles"] == [
        {
            "filename": "VanguardStock.csv",
            "overwritten": False,
            "supplierName": "Vanguard",
            "feedId": "local:VanguardStock.csv",
        }
    ]
    assert len(body["feeds"]) == 1
    assert body["feeds"][0]["format"] == "csv"
    assert body["feeds"][0]["detectedColumns"]["sku"] == "ItemId"

    # Re-upload with different filename for same supplier overwrites local CSV
    res2 = client.post(
        "/api/xml/upload",
        files={"files": ("vanguard-2026-12-11.csv", csv_v2, "text/csv")},
    )
    assert res2.status_code == 200
    assert res2.json()["savedFiles"][0]["filename"] == "VanguardStock.csv"
    assert res2.json()["savedFiles"][0]["overwritten"] is True

    # Invalid CSV upload fails with 400 and does not clobber existing file
    bad = client.post(
        "/api/xml/upload",
        files={"files": ("VanguardStock.csv", b"not_a_csv", "text/csv")},
    )
    assert bad.status_code == 400
    assert b"MUS-2" in (tmp_path / "VanguardStock.csv").read_bytes()

    # Extensionless URL returning text/csv saves as .csv and survives reload
    mock_resp = httpx.Response(
        status_code=200,
        content=csv_v1,
        headers={"content-type": "text/csv; charset=utf-8"},
        request=httpx.Request("GET", "https://example.com/export?supplier=acme"),
    )

    @asynccontextmanager
    async def _mock_stream(self, method, url, **kwargs):
        yield mock_resp

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    monkeypatch.setattr(httpx.AsyncClient, "stream", _mock_stream)

    url_res = client.post(
        "/api/xml/url",
        json={"url": "https://example.com/export?supplier=acme", "supplierName": "AcmeCSV"},
    )
    assert url_res.status_code == 200
    saved_url = url_res.json()["savedFiles"][0]
    assert saved_url["filename"].endswith(".csv")
    assert saved_url["supplierName"] == "AcmeCSV"

    fresh = XmlFeedRegistry()
    reloaded = fresh.sync_local_directory(tmp_path)
    assert len(reloaded) == 2
    assert all(f["format"] == "csv" for f in reloaded)


def test_csv_matching_and_search(tmp_path: Path) -> None:
    csv_bytes = (
        "ItemId,Description,QtyAvailable,Price,SupplierItemId,ProductLine,UPCBarcode\n"
        "5E1200UI,Eaton 5E 1200VA Line Interactive UPS,14,1855.00,5E1200UI,Eaton,3553340704277\n"
        "ALT-1200,Mecer 1200VA Line Interactive UPS,5,1499.00,ALT-1200,Mecer,6009800353999\n"
        "UNMATCHED-99,Huawei IdeaHub 65-inch Display,2,39500.00,UNMATCHED-99,Huawei,\n"
    ).encode("utf-8")
    (tmp_path / "VanguardStock.csv").write_bytes(csv_bytes)
    xml_registry.sync_local_directory(tmp_path)

    catalog = [
        {
            "itemNo": "5E1200UI",
            "description": "Eaton 5E 1200VA UPS",
            "supplier": "VANGUARD",
            "cat": "UPS",
            "cost": 1900.0,
        }
    ]
    matched_catalog = match_catalog_to_supplier_items(catalog, xml_registry.all_items(), load_dictionary())
    matches = matched_catalog[0]["supplierMatches"]
    exact = [m for m in matches if m["matchType"] == "exact"]
    assert len(exact) == 1
    assert exact[0]["supplierName"] == "Vanguard"
    assert exact[0]["isPrimarySupplier"] is True
    assert exact[0]["stockQty"] == 14

    client = make_authenticated_client()
    search_res = client.get("/api/xml/search", params={"q": "IdeaHub"})
    assert search_res.status_code == 200
    items = search_res.json()["items"]
    assert len(items) == 1
    assert items[0]["sku"] == "UNMATCHED-99"
    assert items[0]["supplierName"] == "Vanguard"


def test_mecer_brand_dictionary_and_guardrails() -> None:
    cfg = load_dictionary()
    brands = {b.lower() for b in cfg.get("brandTokens", [])}
    for expected in ("mecer", "honor", "dynabook", "zebra", "sunsynk"):
        assert expected in brands

    assert extract_normalized_brand("MECER 23.8'' FULL HD 1920X1080 LED MONITOR", config=cfg) == "MECER"
    assert "online" in normalize_for_search("MECER WINNER PRO 10000VA ON-LINE RACKMOUNT UPS", cfg).split()
    assert "fhd" in normalize_for_search("MECER 23.8'' FULL HD 1920X1080 LED MONITOR", cfg).split()
    assert "vga" in normalize_for_search("MECER 21.5'' D-SUB + HDMI MONITOR", cfg).split()

    # ON-LINE UPS triggers strictTypes guard against an untagged UPS
    ups_catalog = [
        {
            "itemNo": "UPS-ON",
            "description": "Mecer 1000VA On-Line UPS",
            "supplier": "VANGUARD",
            "cat": "UPS",
            "cost": 3500.0,
        }
    ]
    ups_sup = [
        {
            "supplierName": "Vanguard",
            "sku": "UPS-PLAIN",
            "vendorCode": "UPS-PLAIN",
            "description": "Eaton 1000VA UPS",
            "price": 1500.0,
            "stockQty": 5,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": None,
            "category": "UPS",
        }
    ]
    matched = match_catalog_to_supplier_items(ups_catalog, ups_sup, cfg)
    assert matched[0]["supplierMatches"] == []

    # Mecer 65W barrel laptop adapter must not group with HP 65W barrel laptop adapter
    adapter_items = [
        {
            "itemNo": "MEC-65W",
            "description": "Mecer 65W Laptop Power Adapter",
            "cat": "ADA",
            "averageSales": 1.0,
        },
        {
            "itemNo": "HP-65W",
            "description": "HP 65W Laptop Power Adapter",
            "cat": "ADA",
            "averageSales": 1.0,
        },
    ]
    assign_similarity_groups(adapter_items, cfg)
    assert adapter_items[0].get("groupId") is None
    assert adapter_items[1].get("groupId") is None


def test_brand_query_does_not_fuzzy_match_unrelated_words() -> None:
    cfg = load_dictionary()
    ctx = CatalogMatchContext([], cfg)
    supplier_items = [
        {
            "supplierName": "Acme",
            "sku": "UG-HDMI-2M",
            "vendorCode": "UG-HDMI-2M",
            "brand": "Ugreen",
            "description": "UGREEN 4K HDMI Cable 2 Meter Black",
            "price": 199.0,
            "stockQty": 10,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": None,
            "category": "Cables",
        },
        {
            "supplierName": "Vanguard",
            "sku": "A2457N",
            "vendorCode": "A2457N",
            "brand": "Mecer",
            "description": "MECER 23.8'' FULL HD 1920X1080 LED MONITOR",
            "price": 1620.0,
            "stockQty": 4,
            "stockBreakdown": None,
            "eta": None,
            "url": None,
            "imageUrl": None,
            "category": "Mecer",
        },
    ]

    res = search_unmatched_supplier_items("mecer", supplier_items, ctx)
    assert [it["sku"] for it in res["items"]] == ["A2457N"]

    # Unlisted typo still uses Levenshtein fallback
    typo_res = search_unmatched_supplier_items("mecerx", supplier_items, ctx)
    assert [it["sku"] for it in typo_res["items"]] == ["A2457N"]


def test_csv_price_currency_anchoring_and_multiline_delimiter() -> None:
    assert _parse_csv_price("3R4") is None
    assert _parse_csv_price("12R") is None
    assert _parse_csv_price("1R25") is None
    assert _parse_csv_price("12r99") is None
    assert _parse_csv_price("R 199.95") == 199.95
    assert _parse_csv_price("R120.00") == 120.0
    assert _parse_csv_price("ZAR 1,200.50") == 1200.5

    multiline_semi_csv = 'SKU;Description;Price;Stock\nSKU1;"a,b\nc,d\ne,f";100;5\nSKU2;"plain,desc";200;3\n'
    assert _detect_delimiter(multiline_semi_csv) == ";"


def test_productline_is_brand_does_not_pollute_category() -> None:
    csv_bytes = (
        "ItemId,Description,QtyAvailable,Price,SupplierItemId,ProductLine,UPCBarcode\n"
        "5E1200UI,Eaton 5E 1200VA Line Interactive UPS,14,1855.00,5E1200UI,Eaton,3553340704277\n"
    ).encode("utf-8")
    supplier_name, items, _ = parse_csv_feed(io.BytesIO(csv_bytes), filename="VanguardStock.csv")
    assert supplier_name == "Vanguard"
    assert len(items) == 1
    assert items[0]["brand"] == "Eaton"
    assert items[0]["category"] is None
