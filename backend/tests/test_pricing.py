from __future__ import annotations

import json
import math
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.db as db_module
import app.main as main_module
import app.paths as paths_module
import app.pricing as pricing_module
from app.main import app
from app.xml_feeds import xml_registry
from tests.auth_helpers import make_authenticated_client

FORBIDDEN_PUBLIC_KEYS = frozenset(
    {
        "cost",
        "price",
        "priceexcl",
        "price_excl",
        "margin",
        "marginpct",
        "categorymargins",
        "defaultmarginpct",
        "roundingmode",
        "supplier",
        "suppliername",
        "supplierkey",
        "supplierraw",
        "distributor",
        "stockqty",
        "instock",
        "stockbreakdown",
        "vendorcode",
        "url",
        "lastpurchased",
        "lastsold",
        "averagesales",
        "monthlysales",
        "outlierindices",
    }
)

ALLOWED_ITEM_KEYS = frozenset({"sku", "description", "category", "imageUrl", "availability", "priceInclVat"})
ALLOWED_TOP_KEYS = frozenset(
    {"items", "categories", "totalItems", "page", "pageSize", "totalPages", "vatPct", "currency"}
)


def _assert_no_forbidden_keys(obj: Any, path: str = "$") -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            lowered = str(key).lower().replace("-", "_")
            assert lowered not in FORBIDDEN_PUBLIC_KEYS, f"Forbidden key leaked at {path}.{key}"
            _assert_no_forbidden_keys(value, f"{path}.{key}")
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _assert_no_forbidden_keys(item, f"{path}[{idx}]")


def _sample_stock_csv_bytes() -> bytes:
    content = "\r\n".join(
        [
            '"ITEMNO","DESCRIPTION","CAT","PERIOD 15","MARGIN","IN STOCK","COST","SUPPLIER","LAST PURCHASED","LAST SOLD"',
            '"CAT-SSD-1","Crucial 1TB NVMe SSD","SSD",5,22.0,4,1000.00,"SecretDistributorAlpha","01/11/2026","10/12/2026"',
            '"CAT-MON-1","LG 24 inch FHD Monitor","MON",2,18.0,0,2000.00,"HiddenWholesalerBeta","01/10/2026","09/12/2026"',
            '"CAT-UNC-1","Generic Mystery Widget","",1,30.0,2,500.00,"SecretDistributorAlpha","05/10/2026","08/12/2026"',
            '"CAT-POR-1","Zero Priced Cable","CAB",3,25.0,0,0.00,"HiddenWholesalerBeta","05/10/2026","08/12/2026"',
        ]
    )
    return content.encode("cp1252")


def _sample_feed_xml_bytes() -> bytes:
    return (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b"<syntechstock><stock>"
        b"<product>"
        b"<sku>CAT-MON-1</sku>"
        b"<name>LG 24 inch FHD Monitor</name>"
        b"<price>1950.00</price>"
        b"<cptstock>3</cptstock><jhbstock>2</jhbstock><dbnstock>0</dbnstock>"
        b"<featured_image>https://cdn.example.com/images/lg-mon.jpg</featured_image>"
        b"<url>https://internal.secret-distributor-alpha.example/p/mon-1</url>"
        b"</product>"
        b"<product>"
        b"<sku>FEED-KB-1</sku>"
        b"<name>Keychron Mechanical Keyboard RGB</name>"
        b"<price>800.00</price>"
        b"<cptstock>7</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        b"<categories>Keyboards</categories>"
        b"<featured_image>javascript:alert(1)</featured_image>"
        b"<url>https://internal.secret-distributor-alpha.example/p/kb-1</url>"
        b"</product>"
        b"<product>"
        b"<sku>FEED-BAD-IMG</sku>"
        b"<name>Wireless Mouse Optical</name>"
        b"<price>200.00</price>"
        b"<cptstock>0</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        b"<featured_image>data:text/html;base64,PHNjcmlwdD4=</featured_image>"
        b"</product>"
        b"</stock></syntechstock>"
    )


def _setup_catalog_and_feeds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    stock_file = tmp_path / "STOCKLEVELINFO.TXT"
    stock_file.write_bytes(_sample_stock_csv_bytes())
    feeds_dir = tmp_path / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    (feeds_dir / "secret_alpha.xml").write_bytes(_sample_feed_xml_bytes())
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", stock_file)
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)
    xml_registry.clear_uploaded()
    return stock_file, feeds_dir


# --- 1. Unit tests: pricing math, margins, VAT, rounding, invalid base prices ---


def test_category_margin_lookup_and_default_fallback() -> None:
    settings = {
        "vatPct": 15.0,
        "defaultMarginPct": 25.0,
        "categoryMargins": {"SSD": 20.0, "MON": 10.0},
        "roundingMode": "exact",
    }
    # Category-specific margin (case-insensitive)
    assert pricing_module.resolve_margin_pct("ssd", settings) == 20.0
    assert pricing_module.resolve_margin_pct("MON", settings) == 10.0
    # 1000 * 1.20 * 1.15 = 1380.00
    assert pricing_module.calculate_customer_price(1000.0, "ssd", settings) == 1380.0
    # 2000 * 1.10 * 1.15 = 2530.00
    assert pricing_module.calculate_customer_price(2000.0, "MON", settings) == 2530.0
    # Fallback to default margin 25% when category has no rule or is missing
    assert pricing_module.resolve_margin_pct("CAB", settings) == 25.0
    assert pricing_module.resolve_margin_pct(None, settings) == 25.0
    assert pricing_module.resolve_margin_pct("", settings) == 25.0
    # 100 * 1.25 * 1.15 = 143.75
    assert pricing_module.calculate_customer_price(100.0, "CAB", settings) == 143.75


def test_vat_calculation_default_and_custom_rates() -> None:
    default_settings = dict(pricing_module.DEFAULT_PRICING_SETTINGS)
    assert default_settings["vatPct"] == 15.0
    # 100 * 1.25 * 1.15 = 143.75
    assert pricing_module.calculate_customer_price(100.0, "SSD", default_settings) == 143.75

    zero_vat = {**default_settings, "defaultMarginPct": 20.0, "vatPct": 0.0}
    assert pricing_module.calculate_customer_price(100.0, "SSD", zero_vat) == 120.0

    custom_vat = {**default_settings, "defaultMarginPct": 20.0, "vatPct": 20.0}
    assert pricing_module.calculate_customer_price(100.0, "SSD", custom_vat) == 144.0


@pytest.mark.parametrize(
    ("mode", "raw_value", "expected"),
    [
        ("exact", "143.754", "143.75"),
        ("exact", "143.755", "143.76"),
        ("nearest_1", "114.49", "114.00"),
        ("nearest_1", "114.50", "115.00"),
        ("nearest_5", "112.49", "110.00"),
        ("nearest_5", "112.50", "115.00"),
        ("nearest_5", "117.49", "115.00"),
        ("nearest_5", "117.50", "120.00"),
        ("dot_99", "0.00", "0.00"),
        ("dot_99", "0.25", "0.99"),
        ("dot_99", "0.50", "0.99"),
        ("dot_99", "0.99", "0.99"),
        ("dot_99", "1.00", "0.99"),
        ("dot_99", "1.01", "1.99"),
        ("dot_99", "99.99", "99.99"),
        ("dot_99", "100.00", "99.99"),
        ("dot_99", "100.01", "100.99"),
        ("dot_99", "114.10", "114.99"),
        ("dot_99", "114.99", "114.99"),
        ("dot_99", "115.00", "114.99"),
        ("dot_99", "115.01", "115.99"),
    ],
)
def test_apply_rounding_modes(mode: str, raw_value: str, expected: str) -> None:
    assert pricing_module.apply_rounding(Decimal(raw_value), mode) == Decimal(expected)


def test_apply_rounding_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError, match="Unsupported rounding mode"):
        pricing_module.apply_rounding(Decimal("100.00"), "invalid_mode")


@pytest.mark.parametrize(
    "bad_price",
    [None, 0, 0.0, -1, -99.5, math.nan, math.inf, -math.inf, "NaN", "inf", "abc", True, False, ""],
)
def test_calculate_customer_price_handles_invalid_or_zero_price_excl(bad_price: Any) -> None:
    settings = {
        "vatPct": 15.0,
        "defaultMarginPct": 25.0,
        "categoryMargins": {"SSD": 20.0},
        "roundingMode": "exact",
    }
    assert pricing_module.calculate_customer_price(bad_price, "SSD", settings) is None


# --- 2. Auth, CSRF, Validation & Data-Leakage API tests ---


def test_public_pricing_endpoint_unauthenticated_and_zero_leakage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_catalog_and_feeds(tmp_path, monkeypatch)
    orig_feeds = dict(xml_registry._feeds)
    try:
        unauth = TestClient(app)
        res = unauth.get("/api/public/pricing/items?page_size=50")
        assert res.status_code == 200
        body = res.json()

        assert set(body.keys()) == ALLOWED_TOP_KEYS
        assert body["currency"] == "ZAR"
        assert body["vatPct"] == 15.0
        assert body["totalItems"] == 6

        _assert_no_forbidden_keys(body)

        serialized = json.dumps(body)
        for secret in (
            "SecretDistributorAlpha",
            "HiddenWholesalerBeta",
            "secret_alpha",
            "secret-distributor-alpha",
            "CPT:",
            "JHB:",
            "DBN:",
            "1000.0",
            "1950.0",
            "2000.0",
            "800.0",
        ):
            assert secret not in serialized, f"Leaked internal value '{secret}' in public response"

        by_sku = {item["sku"]: item for item in body["items"]}
        for sku, item in by_sku.items():
            assert set(item.keys()) == ALLOWED_ITEM_KEYS, f"Unexpected keys on {sku}: {item.keys()}"

        # Catalog SSD: 1000 * 1.25 * 1.15 = 1437.50
        assert by_sku["CAT-SSD-1"]["category"] == "SSD"
        assert by_sku["CAT-SSD-1"]["availability"] == "in_stock"
        assert by_sku["CAT-SSD-1"]["priceInclVat"] == 1437.5
        assert by_sku["CAT-SSD-1"]["imageUrl"] is None

        # Catalog MON: local stock 0 + matched feed stock > 0 => available_to_order + valid https image
        assert by_sku["CAT-MON-1"]["category"] == "MON"
        assert by_sku["CAT-MON-1"]["availability"] == "available_to_order"
        assert by_sku["CAT-MON-1"]["imageUrl"] == "https://cdn.example.com/images/lg-mon.jpg"
        assert by_sku["CAT-MON-1"]["priceInclVat"] == 2875.0

        # Zero-priced item returns None (Price on request)
        assert by_sku["CAT-POR-1"]["priceInclVat"] is None
        assert by_sku["CAT-POR-1"]["availability"] == "out_of_stock"

        # Feed-only items with supplier stock use consistent available_to_order label and sanitized imageUrl
        assert by_sku["FEED-KB-1"]["category"] == "KB"
        assert by_sku["FEED-KB-1"]["availability"] == "available_to_order"
        assert by_sku["FEED-KB-1"]["availability"] == by_sku["CAT-MON-1"]["availability"]
        assert by_sku["FEED-KB-1"]["imageUrl"] is None  # javascript: rejected
        assert by_sku["FEED-KB-1"]["priceInclVat"] == 1150.0  # 800 * 1.25 * 1.15

        assert by_sku["FEED-BAD-IMG"]["imageUrl"] is None  # data: rejected
        assert by_sku["FEED-BAD-IMG"]["availability"] == "out_of_stock"

        # Unmapped category falls back to OTHER
        assert by_sku["CAT-UNC-1"]["category"] == "OTHER"

        # Searching by supplier name must NOT match anything
        assert unauth.get("/api/public/pricing/items?q=SecretDistributorAlpha").json()["totalItems"] == 0

        # Filters, sort, and pagination
        ssd_only = unauth.get("/api/public/pricing/items?category=ssd").json()
        assert [it["sku"] for it in ssd_only["items"]] == ["CAT-SSD-1"]

        in_stock = unauth.get("/api/public/pricing/items?in_stock_only=true").json()
        assert {it["sku"] for it in in_stock["items"]} == {"CAT-SSD-1", "CAT-UNC-1"}

        price_asc = unauth.get("/api/public/pricing/items?sort=price_asc").json()
        assert price_asc["items"][0]["sku"] == "FEED-BAD-IMG"
        assert price_asc["items"][-1]["sku"] == "CAT-POR-1"
        assert price_asc["items"][-1]["priceInclVat"] is None

        paged = unauth.get("/api/public/pricing/items?sort=sku&page=2&page_size=2").json()
        assert paged["totalPages"] == 3
        assert paged["page"] == 2
        assert len(paged["items"]) == 2
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)


def test_public_pricing_handles_missing_catalog_and_feeds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty_feeds = tmp_path / "empty_feeds"
    empty_feeds.mkdir()
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", tmp_path / "missing_stock.txt")
    monkeypatch.setattr(main_module, "FEEDS_DIR", empty_feeds)
    orig_feeds = dict(xml_registry._feeds)
    try:
        xml_registry._feeds.clear()
        res = TestClient(app).get("/api/public/pricing/items")
        assert res.status_code == 200
        body = res.json()
        assert body["items"] == []
        assert body["totalItems"] == 0
        assert body["totalPages"] == 1
        assert body["categories"] == []
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)


def test_pricing_settings_auth_and_csrf_protection() -> None:
    unauth = TestClient(app)
    assert unauth.get("/api/pricing/settings").status_code == 401
    assert (
        unauth.put(
            "/api/pricing/settings",
            json={
                "vatPct": 15.0,
                "defaultMarginPct": 25.0,
                "categoryMargins": {},
                "roundingMode": "exact",
            },
        ).status_code
        == 401
    )

    no_csrf = make_authenticated_client(with_csrf=False)
    assert (
        no_csrf.put(
            "/api/pricing/settings",
            json={
                "vatPct": 15.0,
                "defaultMarginPct": 25.0,
                "categoryMargins": {},
                "roundingMode": "exact",
            },
        ).status_code
        == 403
    )

    cross_origin = make_authenticated_client()
    assert (
        cross_origin.put(
            "/api/pricing/settings",
            headers={"Origin": "https://evil.example"},
            json={
                "vatPct": 15.0,
                "defaultMarginPct": 25.0,
                "categoryMargins": {},
                "roundingMode": "exact",
            },
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    "raw_body",
    [
        '{"vatPct": NaN, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": Infinity, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": -Infinity, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": NaN, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": Infinity, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": -1, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": 100.01, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": -5, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": 501, "categoryMargins": {}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {"SSD": -1}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {"SSD": 501}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {"SSD": NaN}, "roundingMode": "exact"}',
        f'{{"vatPct": {10**400}, "defaultMarginPct": 25, "categoryMargins": {{}}, "roundingMode": "exact"}}',
        f'{{"vatPct": 15, "defaultMarginPct": {10**400}, "categoryMargins": {{}}, "roundingMode": "exact"}}',
        f'{{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {{"SSD": {10**400}}}, "roundingMode": "exact"}}',
        '{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {"ssd": 20, "SSD": 30}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {"": 20}, "roundingMode": "exact"}',
        '{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "round_up_magic"}',
        '{"vatPct": 15, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "exact", "extra": 1}',
        '{"vatPct": true, "defaultMarginPct": 25, "categoryMargins": {}, "roundingMode": "exact"}',
    ],
)
def test_pricing_settings_rejects_invalid_and_nonfinite_payloads(raw_body: str) -> None:
    client = make_authenticated_client()
    res = client.put(
        "/api/pricing/settings",
        content=raw_body.encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code in (400, 422), f"Expected 400/422 for {raw_body}, got {res.status_code}: {res.text}"


def test_validate_pricing_settings_direct_rejects_invalid_values() -> None:
    with pytest.raises(HTTPException) as exc:
        pricing_module.validate_pricing_settings(
            {"vatPct": math.nan, "defaultMarginPct": 20.0, "categoryMargins": {}, "roundingMode": "exact"}
        )
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc_overflow:
        pricing_module._clean_pct(10**400, 0.0, 500.0, "categoryMargins.SSD")
    assert exc_overflow.value.status_code == 400

    neg_zero = pricing_module._clean_pct(-0.0, 0.0, 500.0, "vatPct")
    assert neg_zero == 0.0
    assert math.copysign(1.0, neg_zero) > 0

    assert pricing_module._parse_positive_price(10**400) is None
    assert pricing_module.calculate_customer_price(10**400, "SSD", pricing_module.DEFAULT_PRICING_SETTINGS) is None

    merged = pricing_module._merge_feed_item(
        None,
        {"sku": "OVF-1", "description": "Overflow item", "price": 10**400, "stockQty": 10**400},
    )
    assert merged["price"] is None
    assert merged["stockQty"] is None


# --- 3. Persistence & paths.py isolation tests ---


def test_pricing_settings_persist_across_reload_and_update_public_prices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _setup_catalog_and_feeds(tmp_path, monkeypatch)
    orig_feeds = dict(xml_registry._feeds)
    try:
        client = make_authenticated_client()
        settings_path = db_module.PRICING_SETTINGS_PATH
        assert settings_path.resolve().is_relative_to(tmp_path.resolve())

        initial = client.get("/api/pricing/settings")
        assert initial.status_code == 200
        assert initial.json()["settings"]["vatPct"] == 15.0
        assert initial.json()["settings"]["roundingMode"] == "exact"
        assert "SSD" in initial.json()["categories"]
        assert "KB" in initial.json()["categories"]

        updated_payload = {
            "vatPct": 16.0,
            "defaultMarginPct": 30.0,
            "categoryMargins": {"ssd": 20.0, "mon": 10.0},
            "roundingMode": "dot_99",
        }
        put_res = client.put("/api/pricing/settings", json=updated_payload)
        assert put_res.status_code == 200
        assert put_res.json()["settings"] == {
            "vatPct": 16.0,
            "defaultMarginPct": 30.0,
            "categoryMargins": {"MON": 10.0, "SSD": 20.0},
            "roundingMode": "dot_99",
        }
        assert settings_path.is_file()

        # Simulate reload from disk
        reloaded = pricing_module.load_pricing_settings()
        assert reloaded == put_res.json()["settings"]

        # Public endpoint immediately reflects persisted margin, VAT, and dot_99 rounding
        pub = TestClient(app).get("/api/public/pricing/items?page_size=50").json()
        assert pub["vatPct"] == 16.0
        by_sku = {it["sku"]: it for it in pub["items"]}
        # CAT-SSD-1: 1000 * 1.20 * 1.16 = 1392.00 -> dot_99 => 1391.99
        assert by_sku["CAT-SSD-1"]["priceInclVat"] == 1391.99
        # CAT-MON-1: 2000 * 1.10 * 1.16 = 2552.00 -> dot_99 => 2551.99
        assert by_sku["CAT-MON-1"]["priceInclVat"] == 2551.99
        # CAT-UNC-1 (default 30%): 500 * 1.30 * 1.16 = 754.00 -> dot_99 => 753.99
        assert by_sku["CAT-UNC-1"]["priceInclVat"] == 753.99

        # Corrupt JSON on disk falls back safely without crashing
        settings_path.write_text("{not valid json", encoding="utf-8")
        assert pricing_module.load_pricing_settings() == pricing_module.DEFAULT_PRICING_SETTINGS
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)


def test_pricing_settings_path_respects_reorder_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom_dir = tmp_path / "Jane Doe" / "ReOrder Data"
    monkeypatch.setenv("REORDER_DATA_DIR", str(custom_dir))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert paths_module.get_pricing_settings_path() == custom_dir.resolve() / "pricing_settings.json"


# --- 4. Regression tests: SKU collision offer pairing & catalog caching (#172) ---


def test_merge_feed_item_prefers_cheapest_in_stock_offer_without_mixing() -> None:
    oos_cheaper = {
        "sku": "ST4000VN006",
        "description": "Seagate IronWolf 4TB NAS",
        "category": "HDD",
        "price": 2170.10,
        "stockQty": 0,
        "imageUrl": "https://cdn.example.com/ironwolf.jpg",
    }
    in_stock_costlier = {
        "sku": "ST4000VN006",
        "description": "Seagate IronWolf 4TB NAS",
        "category": "HDD",
        "price": 3398.00,
        "stockQty": 3,
        "imageUrl": None,
    }
    in_stock_mid = {
        "sku": "ST4000VN006",
        "description": "Seagate IronWolf 4TB NAS",
        "category": "HDD",
        "price": 3100.00,
        "stockQty": 1,
        "imageUrl": None,
    }

    # OOS cheaper followed by in-stock costlier => keeps in-stock pair (never mixes price/qty)
    merged = pricing_module._merge_feed_item(None, oos_cheaper)
    merged = pricing_module._merge_feed_item(merged, in_stock_costlier)
    assert merged["price"] == 3398.00
    assert merged["stockQty"] == 3
    assert merged["imageUrl"] == "https://cdn.example.com/ironwolf.jpg"

    # Reverse order yields the same winning offer pair
    merged_rev = pricing_module._merge_feed_item(None, in_stock_costlier)
    merged_rev = pricing_module._merge_feed_item(merged_rev, oos_cheaper)
    assert merged_rev["price"] == 3398.00
    assert merged_rev["stockQty"] == 3

    # Multiple in-stock offers pick the cheapest in-stock offer (paired with its own qty)
    merged_multi = pricing_module._merge_feed_item(merged_rev, in_stock_mid)
    assert merged_multi["price"] == 3100.00
    assert merged_multi["stockQty"] == 1

    # Multiple OOS offers pick the lowest OOS price
    oos_higher = {**oos_cheaper, "price": 2500.00, "stockQty": 0}
    merged_oos = pricing_module._merge_feed_item(None, oos_higher)
    merged_oos = pricing_module._merge_feed_item(merged_oos, oos_cheaper)
    assert merged_oos["price"] == 2170.10
    assert merged_oos["stockQty"] == 0

    # Unpriced in-stock offer still beats OOS priced offer (never pairs OOS price with in-stock qty)
    unpriced_in_stock = {**in_stock_costlier, "price": None, "stockQty": 4}
    merged_unpriced = pricing_module._merge_feed_item(None, oos_cheaper)
    merged_unpriced = pricing_module._merge_feed_item(merged_unpriced, unpriced_in_stock)
    assert merged_unpriced["price"] is None
    assert merged_unpriced["stockQty"] == 4


def test_pricing_catalog_sku_collision_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty_stock = tmp_path / "STOCKLEVELINFO.TXT"
    empty_stock.write_bytes(
        b'"ITEMNO","DESCRIPTION","CAT","PERIOD 15","MARGIN","IN STOCK","COST","SUPPLIER","LAST PURCHASED","LAST SOLD"\r\n'
    )
    feeds_dir = tmp_path / "feeds_collision"
    feeds_dir.mkdir()
    (feeds_dir / "pinnacle.xml").write_bytes(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b"<syntechstock><stock><product>"
        b"<sku>ST4000VN006</sku><name>Seagate 4TB IronWolf</name>"
        b"<price>2170.10</price><cptstock>0</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        b"</product></stock></syntechstock>"
    )
    (feeds_dir / "syntech.xml").write_bytes(
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b"<syntechstock><stock><product>"
        b"<sku>ST4000VN006</sku><name>Seagate 4TB IronWolf</name>"
        b"<price>3398.00</price><cptstock>3</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        b"</product></stock></syntechstock>"
    )
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", empty_stock)
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)
    orig_feeds = dict(xml_registry._feeds)
    try:
        xml_registry._feeds.clear()
        pricing_module.invalidate_pricing_catalog_cache()
        res = TestClient(app).get("/api/public/pricing/items")
        assert res.status_code == 200
        items = res.json()["items"]
        assert len(items) == 1
        item = items[0]
        assert item["sku"] == "ST4000VN006"
        assert item["availability"] == "available_to_order"
        # 3398.00 * 1.25 * 1.15 = 4884.625 -> 4884.63 (NOT 2170.10 * 1.25 * 1.15 = 3119.52)
        assert item["priceInclVat"] == 4884.63
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)
        pricing_module.invalidate_pricing_catalog_cache()


def test_pricing_catalog_cache_hits_and_invalidates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stock_file, feeds_dir = _setup_catalog_and_feeds(tmp_path, monkeypatch)
    orig_feeds = dict(xml_registry._feeds)
    orig_resolve = pricing_module._resolve_raw_catalog_items
    call_count = 0

    def counting_resolve(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        nonlocal call_count
        call_count += 1
        return orig_resolve(*args, **kwargs)

    monkeypatch.setattr(pricing_module, "_resolve_raw_catalog_items", counting_resolve)
    try:
        pricing_module.invalidate_pricing_catalog_cache()
        client = TestClient(app)

        first = client.get("/api/public/pricing/items?page_size=50")
        assert first.status_code == 200
        assert call_count == 1

        # Second call with identical inputs hits cache without re-parsing
        second = client.get("/api/public/pricing/items?page_size=50&sort=sku")
        assert second.status_code == 200
        assert call_count == 1
        assert {it["sku"]: it for it in second.json()["items"]} == {it["sku"]: it for it in first.json()["items"]}

        # Changing pricing_settings.json invalidates cache and updates prices
        pricing_module.save_pricing_settings(
            {
                "vatPct": 15.0,
                "defaultMarginPct": 50.0,
                "categoryMargins": {},
                "roundingMode": "exact",
            }
        )
        third = client.get("/api/public/pricing/items?page_size=50")
        assert third.status_code == 200
        assert call_count == 2
        ssd_after_settings = {it["sku"]: it for it in third.json()["items"]}["CAT-SSD-1"]
        assert ssd_after_settings["priceInclVat"] == 1725.0  # 1000 * 1.50 * 1.15

        # Changing stock file invalidates cache
        stock_file.write_bytes(
            _sample_stock_csv_bytes()
            + b'\r\n"CAT-NEW-1","New SSD Drive","SSD",1,20.0,5,1000.00,"Secret","01/12/2026","10/12/2026"'
        )
        fourth = client.get("/api/public/pricing/items?page_size=50")
        assert fourth.status_code == 200
        assert call_count == 3
        assert fourth.json()["totalItems"] == 7

        # Adding a feed file invalidates cache
        (feeds_dir / "extra_feed.xml").write_bytes(
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b"<syntechstock><stock><product>"
            b"<sku>FEED-NEW-9</sku><name>Extra Feed Webcam</name>"
            b"<price>400.00</price><cptstock>2</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
            b"</product></stock></syntechstock>"
        )
        fifth = client.get("/api/public/pricing/items?page_size=50")
        assert fifth.status_code == 200
        assert call_count == 4
        assert fifth.json()["totalItems"] == 8
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)
        pricing_module.invalidate_pricing_catalog_cache()


def test_query_public_pricing_items_does_not_mutate_cached_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stock_file, feeds_dir = _setup_catalog_and_feeds(tmp_path, monkeypatch)
    orig_feeds = dict(xml_registry._feeds)
    try:
        pricing_module.invalidate_pricing_catalog_cache()
        xml_registry._feeds.clear()

        pricing_module.query_public_pricing_items(
            sort="description",
            page_size=50,
            default_stock_file=stock_file,
            feeds_dir=feeds_dir,
        )
        assert len(pricing_module._pricing_catalog_cache) == 1
        cached_items, _cached_cats, _vat = next(iter(pricing_module._pricing_catalog_cache.values()))
        original_order = [it["sku"] for it in cached_items]
        original_ids = [id(it) for it in cached_items]

        for sort_mode in ("sku", "category", "price_asc", "price_desc", "description"):
            res = pricing_module.query_public_pricing_items(
                sort=sort_mode,
                page_size=50,
                default_stock_file=stock_file,
                feeds_dir=feeds_dir,
            )
            assert len(res["items"]) == len(original_order)
            after_items, _after_cats, _after_vat = next(iter(pricing_module._pricing_catalog_cache.values()))
            assert after_items is cached_items
            assert [it["sku"] for it in after_items] == original_order
            assert [id(it) for it in after_items] == original_ids
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)
        pricing_module.invalidate_pricing_catalog_cache()
