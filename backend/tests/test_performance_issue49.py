from __future__ import annotations

import copy
import io
import json
import logging
import random
import time
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

import app.main as main_mod
import app.reorder as reorder_mod
from app.description_matcher import (
    _SUPPLIER_INDEX_CACHE,
    _SUPPLIER_INDEX_CACHE_MAX,
    _prepare_config,
    get_or_build_supplier_match_index,
    invalidate_supplier_index_cache,
    load_dictionary,
    match_catalog_to_supplier_items,
)
from app.reorder import analyze_stock, load_stock_dataframe
from app.session_store import DEVICE_COOKIE_NAME
from app.xml_feeds import parse_xml_feed, xml_registry
from tests.auth_helpers import make_authenticated_client


def _syntech_feed(products: list[tuple[str, str, float, int]]) -> bytes:
    rows = "".join(
        f"<product><sku>{sku}</sku><name>{desc}</name><price>{price:.2f}</price>"
        f"<cptstock>{qty}</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        f"<categories>Components</categories></product>"
        for sku, desc, price, qty in products
    )
    return f"<syntechstock>{rows}</syntechstock>".encode("utf-8")


def _stock_csv(rows: list[tuple[str, str, str, str, float, float, list[int]]]) -> bytes:
    max_periods = max((len(r[6]) for r in rows), default=3)
    headers = [
        "ITEMNO",
        "DESCRIPTION",
        "CAT",
        "SUPPLIER",
        "IN STOCK",
        "COST",
        "MARGIN",
        "LAST PURCHASED",
        "LAST SOLD",
        *[f"PERIOD {p}" for p in range(1, max_periods + 1)],
    ]
    buf = io.StringIO()
    buf.write(",".join(headers) + "\n")
    for item_no, desc, cat, sup, in_stock, cost, periods in rows:
        safe_desc = '"' + desc.replace('"', '""') + '"'
        padded = [*periods, *([0] * (max_periods - len(periods)))]
        buf.write(
            ",".join(
                [
                    item_no,
                    safe_desc,
                    cat,
                    sup,
                    str(in_stock),
                    f"{cost:.2f}",
                    "25.0",
                    "2026-10-01",
                    "2026-11-15",
                    *[str(p) for p in padded],
                ]
            )
            + "\n"
        )
    return buf.getvalue().encode("cp1252")


def _build_synthetic_1000x5000(seed: int = 49) -> tuple[bytes, dict[str, bytes]]:
    rng = random.Random(seed)
    brands = [
        "Dell",
        "HP",
        "Lenovo",
        "Samsung",
        "Kingston",
        "Seagate",
        "WD",
        "TP-Link",
        "Asus",
        "Acer",
        "LG",
        "AOC",
        "Ugreen",
        "Logitech",
        "Epson",
        "Canon",
        "Corsair",
        "MSI",
        "Gigabyte",
        "Targus",
    ]
    suppliers = ["Syntech", "Pinnacle", "Rectron"]
    templates = [
        (
            "SSD",
            lambda i, b: (
                f"{b} {rng.choice(['256GB', '512GB', '1TB', '2TB'])} "
                f"{rng.choice(['M.2 NVMe PCIe Gen4', '2.5 inch SATA III', 'External Portable'])} "
                f"SSD {b[:2].upper()}{1000 + i}"
            ),
        ),
        (
            "HDD",
            lambda i, b: (
                f"{b} {rng.choice(['1TB', '2TB', '4TB', '8TB'])} "
                f"{rng.choice(['Surveillance SkyHawk', 'NAS IronWolf', 'Desktop SATA', 'External 2.5'])} "
                f"HDD {b[:2].upper()}{2000 + i}"
            ),
        ),
        (
            "RAM",
            lambda i, b: (
                f"{b} {rng.choice(['8GB', '16GB', '32GB'])} {rng.choice(['DDR4', 'DDR5'])} "
                f"{rng.choice(['3200MHz', '4800MHz', '5600MHz'])} "
                f"{rng.choice(['SODIMM', 'UDIMM'])} Memory {b[:2].upper()}{3000 + i}"
            ),
        ),
        (
            "MON",
            lambda i, b: (
                f"{b} {rng.choice(['24"', '27"', '32"'])} {rng.choice(['FHD 1080p', 'QHD 1440p', '4K UHD'])} "
                f"{rng.choice(['IPS 75Hz', 'VA Curved 165Hz', 'IPS 144Hz'])} Monitor {b[:2].upper()}{4000 + i}"
            ),
        ),
        (
            "NCS",
            lambda i, b: (
                f"{b} {rng.choice(['5', '8', '16', '24'])}-Port Gigabit "
                f"{rng.choice(['Unmanaged', 'Smart Managed', 'PoE+'])} Desktop Switch TL-SG{100 + i}"
            ),
        ),
        (
            "CAB",
            lambda i, b: (
                f"{b} {rng.choice(['1m', '2m', '3m', '5m', '10m'])} "
                f"{rng.choice(['HDMI 4K', 'HDMI 8K 2.1', 'Cat6 Ethernet Patch', 'USB-C to USB-C 100W'])} "
                f"Cable {b[:2].upper()}{5000 + i}"
            ),
        ),
        (
            "NCR",
            lambda i, b: (
                f"{b} {rng.choice(['AX1800', 'AX3000', 'AC1200', 'BE3600'])} Dual-Band Wi-Fi Router Archer-{i}"
            ),
        ),
        (
            "ADA",
            lambda i, b: (
                f"{b} {rng.choice(['45W', '65W', '90W', '100W'])} "
                f"{rng.choice(['USB-C GaN', 'Universal', 'Laptop'])} Power Adapter Charger {b[:2].upper()}{6000 + i}"
            ),
        ),
        (
            "BAG",
            lambda i, b: (
                f"{b} {rng.choice(['14 inch', '15.6 inch', '17.3 inch'])} Laptop "
                f"{rng.choice(['Backpack', 'Sleeve', 'Toploader'])} Black {b[:2].upper()}{7000 + i}"
            ),
        ),
        (
            "PB",
            lambda i, b: f"{b} {rng.choice(['10000mAh', '20000mAh', '30000mAh'])} Fast Charge Power Bank Black PB{i}",
        ),
        ("MOU", lambda i, b: f"{b} Wireless Ergonomic {rng.choice(['Black', 'White', 'Grey'])} Mouse M{100 + i}"),
        ("KEY", lambda i, b: f"{b} Mechanical RGB USB Wired Gaming Keyboard K{100 + i}"),
        (
            "INK",
            lambda i, b: (
                f"{b} Original {rng.choice(['Black', 'Cyan', 'Magenta', 'Yellow'])} Ink Cartridge {100 + (i % 40)}"
            ),
        ),
        (
            "PSU",
            lambda i, b: (
                f"{b} {rng.choice(['550W', '650W', '750W', '850W'])} 80+ "
                f"{rng.choice(['Bronze', 'Gold', 'Platinum'])} {rng.choice(['Modular', 'Non-Modular'])} PSU"
            ),
        ),
    ]

    headers = ["ITEMNO", "DESCRIPTION", "CAT", "SUPPLIER", "IN STOCK", "COST", "MARGIN", "LAST PURCHASED", "LAST SOLD"]
    headers.extend([f"PERIOD {p}" for p in range(1, 13)])
    buf = io.StringIO()
    buf.write(",".join(headers) + "\n")
    cat_recs: list[tuple[str, str, str, str, float]] = []
    for i in range(1000):
        cat, fn = templates[i % len(templates)]
        b = brands[i % len(brands)]
        sup = suppliers[i % len(suppliers)]
        desc = fn(i, b)
        item_no = f"{b[:2].upper()}-{cat}-{i:04d}"
        base = rng.randint(6, 15) if i % 4 == 0 else rng.randint(0, 4)
        periods = [max(0, base + rng.randint(-1, 1)) for _ in range(12)]
        in_stock = 0 if i % 2 == 0 else max(base + 5, 2)
        cost = round(rng.uniform(50.0, 9500.0), 2)
        safe_desc = '"' + desc.replace('"', '""') + '"'
        buf.write(
            ",".join(
                [
                    item_no,
                    safe_desc,
                    cat,
                    sup,
                    str(in_stock),
                    f"{cost:.2f}",
                    "25.0",
                    "2026-10-01",
                    "2026-11-15",
                    *[str(p) for p in periods],
                ]
            )
            + "\n"
        )
        cat_recs.append((item_no, desc, cat, sup, cost))

    s_xml: list[str] = []
    p_xml: list[str] = []
    r_xml: list[str] = []
    for j in range(5000):
        target = j % 3
        if j < 300:
            item_no, desc, _cat, _sup, cost = cat_recs[j]
            sku = item_no
            price = round(cost * rng.uniform(0.92, 1.08), 2)
            qty = 0 if j % 3 == 0 else rng.randint(1, 50)
        elif j < 600:
            _item_no, desc, _cat, _sup, cost = cat_recs[j]
            sku = f"ALT-{j:05d}"
            desc = desc.replace('"', " inch").replace("Black", "Blk") + " Warranty"
            price = round(cost * rng.uniform(0.90, 1.12), 2)
            qty = rng.randint(0, 40)
            target = (j + 1) % 3
        else:
            cat, fn = templates[j % len(templates)]
            b = brands[(j * 7) % len(brands)]
            desc = fn(j + 10000, b)
            sku = f"SUP-{cat}-{j:05d}"
            price = round(rng.uniform(45.0, 12000.0), 2)
            qty = rng.randint(0, 80)

        ed = desc.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        es = sku.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        if target == 0:
            c = 0 if qty == 0 else qty
            s_xml.append(
                f"<product><sku>{es}</sku><name>{ed}</name><price>{price:.2f}</price>"
                f"<cptstock>{c}</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
                f"<categories>Components</categories><featured_image>https://example.com/{j}.jpg</featured_image></product>"
            )
        elif target == 1:
            p_xml.append(
                f"<PTH_XaltPL_Feed_SPMRH001><StockCode>{es}</StockCode><ProdName>{ed}</ProdName>"
                f"<ProdPriceExclVAT>{price:.2f}</ProdPriceExclVAT><ProdQty>{qty}</ProdQty>"
                f"<Brand>Generic</Brand><TopCat>IT</TopCat></PTH_XaltPL_Feed_SPMRH001>"
            )
        else:
            r_xml.append(
                f"<ProductDto><Code>{es}</Code><Title>{ed}</Title>"
                f"<SellingPrice>{price:.2f}</SellingPrice><OnHand>{qty}</OnHand>"
                f"<VendorCode>{es}</VendorCode><ProductLine>IT</ProductLine></ProductDto>"
            )

    xml_files = {
        "syntech.xml": f"<syntechstock>{''.join(s_xml)}</syntechstock>".encode("utf-8"),
        "pinnacle.xml": f"<pinnacle>{''.join(p_xml)}</pinnacle>".encode("utf-8"),
        "rectron.xml": f"<collectionofproductdto>{''.join(r_xml)}</collectionofproductdto>".encode("utf-8"),
    }
    return buf.getvalue().encode("cp1252"), xml_files


@pytest.fixture
def isolated_perf_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    feeds_dir = tmp_path / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    stock_file = tmp_path / "STOCKLEVELINFO.TXT"
    monkeypatch.setattr(main_mod, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main_mod, "FEEDS_DIR", feeds_dir)
    monkeypatch.setattr(main_mod, "DEFAULT_STOCK_FILE", stock_file)
    orig_feeds = dict(xml_registry._feeds)
    with xml_registry._lock:
        xml_registry._feeds.clear()
    main_mod._invalidate_default_analyze_cache(clear_supplier_index=True)
    try:
        yield stock_file, feeds_dir
    finally:
        with xml_registry._lock:
            xml_registry._feeds.clear()
            xml_registry._feeds.update(orig_feeds)
        main_mod._invalidate_default_analyze_cache(clear_supplier_index=True)


def test_default_cache_hit_and_invalidation_on_all_mutations(
    isolated_perf_env: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stock_file, feeds_dir = isolated_perf_env
    stock_file.write_bytes(
        _stock_csv(
            [
                ("CAB-2M-B", "UGREEN 2M CAT6 CABLE BLUE", "CAB", "Syntech", 0.0, 50.0, [5, 5, 5]),
                ("CAB-2M-K", "UGREEN 2M CAT6 CABLE BLACK", "CAB", "Syntech", 0.0, 52.0, [5, 5, 5]),
            ]
        )
    )
    (feeds_dir / "syntech.xml").write_bytes(_syntech_feed([("CAB-2M-B", "UGREEN 2M CAT6 CABLE BLUE", 48.0, 12)]))

    calls = {"load": 0, "analyze": 0, "match": 0}
    orig_load = main_mod.load_stock_dataframe
    orig_analyze = main_mod.analyze_stock
    orig_match = reorder_mod.match_catalog_to_supplier_items

    def spy_load(data: bytes):
        calls["load"] += 1
        return orig_load(data)

    def spy_analyze(*args: Any, **kwargs: Any):
        calls["analyze"] += 1
        return orig_analyze(*args, **kwargs)

    def spy_match(*args: Any, **kwargs: Any):
        calls["match"] += 1
        return orig_match(*args, **kwargs)

    monkeypatch.setattr(main_mod, "load_stock_dataframe", spy_load)
    monkeypatch.setattr(main_mod, "analyze_stock", spy_analyze)
    monkeypatch.setattr(reorder_mod, "match_catalog_to_supplier_items", spy_match)

    client = make_authenticated_client()

    # 1) Cold miss runs load + analyze + match ONCE (no Pass 2 duplicate call!)
    r1 = client.get("/api/default")
    assert r1.status_code == 200
    assert r1.cookies.get(DEVICE_COOKIE_NAME)
    assert calls == {"load": 1, "analyze": 1, "match": 1}

    # 2) Warm hit skips load + analyze + match completely AND preserves cookie when missing
    r2 = client.get("/api/default")
    assert r2.status_code == 200
    assert r2.content == r1.content
    assert calls == {"load": 1, "analyze": 1, "match": 1}

    client.cookies.delete(DEVICE_COOKIE_NAME)
    r2_cookie = client.get("/api/default")
    assert r2_cookie.status_code == 200
    assert r2_cookie.cookies.get(DEVICE_COOKIE_NAME)
    assert calls == {"load": 1, "analyze": 1, "match": 1}

    # 3) Dictionary override invalidates both analyze cache and supplier index cache immediately
    cur_dict = client.get("/api/dictionary").json()
    cur_dict["neverGroup"] = [["CAB-2M-B", "CAB-2M-K"]]
    upd = client.put("/api/dictionary", json=cur_dict)
    assert upd.status_code == 200
    assert len(main_mod._default_analyze_cache) == 0
    assert len(_SUPPLIER_INDEX_CACHE) == 0
    r3 = client.get("/api/default")
    assert r3.status_code == 200
    assert calls["analyze"] == 2
    by_id = {it["itemNo"]: it for it in r3.json()["items"]}
    assert by_id["CAB-2M-B"]["groupId"] is None
    assert by_id["CAB-2M-K"]["groupId"] is None

    # 4) always-group override invalidates immediately
    ag = client.post("/api/grouping/always-group", json={"itemNos": ["CAB-2M-B", "CAB-2M-K"]})
    assert ag.status_code == 200
    assert len(main_mod._default_analyze_cache) == 0
    assert len(_SUPPLIER_INDEX_CACHE) == 0
    r4 = client.get("/api/default")
    assert r4.status_code == 200
    assert calls["analyze"] == 3
    by_id4 = {it["itemNo"]: it for it in r4.json()["items"]}
    assert by_id4["CAB-2M-B"]["groupId"] is not None
    assert by_id4["CAB-2M-B"]["groupId"] == by_id4["CAB-2M-K"]["groupId"]

    # 5) XML feed upload (add/update) invalidates immediately
    up_xml = client.post(
        "/api/xml/upload",
        files={
            "files": (
                "syntech_new.xml",
                _syntech_feed([("CAB-2M-B", "UGREEN 2M CAT6 CABLE BLUE", 41.0, 0)]),
                "application/xml",
            )
        },
    )
    assert up_xml.status_code == 200
    assert len(main_mod._default_analyze_cache) == 0
    assert len(_SUPPLIER_INDEX_CACHE) == 0
    r5 = client.get("/api/default")
    assert r5.status_code == 200
    assert calls["analyze"] == 4
    by_id5 = {it["itemNo"]: it for it in r5.json()["items"]}
    assert by_id5["CAB-2M-B"]["supplierMatches"][0]["stockQty"] == 0

    # 6) Feed deletion invalidates immediately
    feed_id = up_xml.json()["feeds"][0]["feedId"]
    del_res = client.delete(f"/api/xml/{feed_id}")
    assert del_res.status_code == 200
    assert len(main_mod._default_analyze_cache) == 0
    assert len(_SUPPLIER_INDEX_CACHE) == 0
    r6 = client.get("/api/default")
    assert r6.status_code == 200
    assert calls["analyze"] == 5
    assert r6.json()["loadedFeeds"] == []

    # 7) Stock upload invalidates analyze cache immediately (POST /api/analyze runs #6; GET /api/default runs #7)
    new_csv = _stock_csv([("NEW-1", "KINGSTON 1TB NVME SSD", "SSD", "Syntech", 0.0, 800.0, [4, 4, 4])])
    up_stock = client.post("/api/analyze", files={"file": ("new.txt", new_csv, "text/plain")})
    assert up_stock.status_code == 200
    assert len(main_mod._default_analyze_cache) == 0
    assert calls["analyze"] == 6
    r7 = client.get("/api/default")
    assert r7.status_code == 200
    assert calls["analyze"] == 7
    assert [it["itemNo"] for it in r7.json()["items"]] == ["NEW-1"]
    r7_warm = client.get("/api/default")
    assert r7_warm.status_code == 200
    assert calls["analyze"] == 7


def test_default_cache_include_xml_false_reflects_feed_changes_and_lru_bound(
    isolated_perf_env: tuple[Path, Path],
) -> None:
    stock_file, feeds_dir = isolated_perf_env
    stock_file.write_bytes(_stock_csv([("SSD-1", "KINGSTON 1TB NVME SSD", "SSD", "Syntech", 0.0, 800.0, [3, 3, 3])]))
    client = make_authenticated_client()

    # include_xml=False still refreshes loadedFeeds when a CSV feed appears in FEEDS_DIR
    r_before = client.get("/api/default?include_xml=false")
    assert r_before.status_code == 200
    assert r_before.json()["loadedFeeds"] == []

    (feeds_dir / "acme.csv").write_bytes(b"SKU,Description,Price,Stock\nSSD-1,Kingston 1TB NVMe SSD,750,5\n")
    r_after = client.get("/api/default?include_xml=false")
    assert r_after.status_code == 200
    assert len(r_after.json()["loadedFeeds"]) == 1
    assert r_after.json()["loadedFeeds"][0]["format"] == "csv"

    # LRU eviction keeps max 8 entries and retains most recently used entry
    main_mod._invalidate_default_analyze_cache(clear_supplier_index=True)
    covers = [0.25 + 0.25 * idx for idx in range(10)]
    for cm in covers:
        assert client.get(f"/api/default?cover_months={cm}").status_code == 200
    assert len(main_mod._default_analyze_cache) == main_mod._DEFAULT_ANALYZE_CACHE_MAX
    # Oldest 2 keys (0.25, 0.50) evicted; newest 8 retained
    retained_covers = [k[7] for k in main_mod._default_analyze_cache.keys()]
    assert retained_covers == covers[2:]


def test_default_debug_profiling_logs_opt_in(
    isolated_perf_env: tuple[Path, Path],
    caplog: pytest.LogCaptureFixture,
) -> None:
    stock_file, feeds_dir = isolated_perf_env
    stock_file.write_bytes(_stock_csv([("SSD-1", "KINGSTON 1TB NVME SSD", "SSD", "Syntech", 0.0, 800.0, [3, 3, 3])]))
    (feeds_dir / "syntech.xml").write_bytes(_syntech_feed([("SSD-1", "KINGSTON 1TB NVME SSD", 790.0, 4)]))
    client = make_authenticated_client()

    with caplog.at_level(logging.INFO, logger="app.main"):
        assert client.get("/api/default").status_code == 200
        assert client.get("/api/default").status_code == 200
    assert not any("GET /api/default cache=" in rec.message for rec in caplog.records)

    caplog.clear()
    main_mod._invalidate_default_analyze_cache(clear_supplier_index=True)
    with caplog.at_level(logging.DEBUG, logger="app.main"):
        assert client.get("/api/default").status_code == 200
        assert client.get("/api/default").status_code == 200
    messages = [rec.message for rec in caplog.records if "GET /api/default cache=" in rec.message]
    assert len(messages) == 2
    assert "cache=miss" in messages[0] and "supplier_index_ms=" in messages[0] and "json_serialize_ms=" in messages[0]
    assert "cache=hit" in messages[1] and "cache_lookup_ms=" in messages[1]


def test_cold_vs_warm_supplier_index_and_single_pass_equivalence() -> None:
    cfg = load_dictionary()
    catalog_rows = [
        ("HV-OOS", "UGREEN 2M CAT6 CABLE BLUE", "CAB", "Syntech", 0.0, 50.0, [8, 8, 8]),
        ("HV-OK", "UGREEN 2M CAT6 CABLE BLACK", "CAB", "Syntech", 10.0, 52.0, [6, 6, 6]),
        ("MON-27", 'DELL 27" FHD 100HZ IPS MONITOR', "MON", "Pinnacle", 0.0, 2100.0, [2, 2, 2]),
        ("UG-HD101-10115", "UGREEN HDMI 4K CABLE 1M", "CAB", "Syntech", 0.0, 99.0, [3, 3, 3]),
        ("SSD-1TB", "KINGSTON 1TB M.2 NVME SSD", "SSD", "Rectron", 0.0, 1100.0, [2, 2, 2]),
    ]
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "HV-OOS",
            "vendorCode": "HV-OOS",
            "description": "UGREEN 2M CAT6 CABLE BLUE",
            "price": 50.0,
            "stockQty": 0,
        },
        {
            "supplierName": "Syntech",
            "sku": "HV-OK",
            "vendorCode": "HV-OK",
            "description": "UGREEN 2M CAT6 CABLE BLACK",
            "price": 52.0,
            "stockQty": 12,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "ALT-CAT6-2M",
            "vendorCode": "ALT-CAT6-2M",
            "description": "GIZZU 2M CAT6 CABLE GREY",
            "price": 45.0,
            "stockQty": 20,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "ALT-MON-27",
            "vendorCode": "ALT-MON-27",
            "description": 'AOC 27" FHD 144Hz IPS Monitor',
            "price": 2050.0,
            "stockQty": 6,
            "imageUrl": "https://example.com/mon.jpg",
        },
        {
            "supplierName": "Syntech",
            "sku": "HD101-10115",
            "vendorCode": "HD101-10115",
            "description": "UGREEN HDMI 4K Cable 1m Black",
            "price": 95.0,
            "stockQty": 15,
            "imageUrl": "https://example.com/hdmi.jpg",
        },
        {
            "supplierName": "Rectron",
            "sku": "SAM-SSD-1TB",
            "vendorCode": "SAM-SSD-1TB",
            "description": "Samsung 1TB M.2 NVMe SSD",
            "price": 1250.0,
            "stockQty": 4,
        },
    ]

    # Cold uncached index vs warm cached index produce identical match outputs
    base_cat = [
        {"itemNo": r[0], "description": r[1], "cat": r[2], "supplier": r[3], "cost": r[5]} for r in catalog_rows
    ]
    cat_cold = copy.deepcopy(base_cat)
    cat_warm1 = copy.deepcopy(base_cat)
    cat_warm2 = copy.deepcopy(base_cat)

    match_catalog_to_supplier_items(cat_cold, supplier_items, cfg)
    invalidate_supplier_index_cache()
    key = ("test-feed-v1", "dict-v1")
    idx1 = get_or_build_supplier_match_index(supplier_items, cfg, cache_key=key)
    idx2 = get_or_build_supplier_match_index(supplier_items, cfg, cache_key=key)
    assert idx1 is idx2
    prepared = _prepare_config(cfg)
    match_catalog_to_supplier_items(cat_warm1, supplier_items, cfg, _supplier_index=idx1, _prepared=prepared)
    match_catalog_to_supplier_items(cat_warm2, supplier_items, cfg, _supplier_index=idx2, _prepared=prepared)
    assert cat_cold == cat_warm1 == cat_warm2

    # needs_order_only=True (reusing Pass 1 match_states + populate_alternatives_for_items)
    # matches needs_order_only=False identically for every retained item
    df = load_stock_dataframe(_stock_csv(catalog_rows))
    res_filtered = analyze_stock(df, needs_order_only=True, cover_months=1.0, supplier_items=supplier_items, config=cfg)
    res_full = analyze_stock(df, needs_order_only=False, cover_months=1.0, supplier_items=supplier_items, config=cfg)
    full_by_id = {it["itemNo"]: it for it in res_full["items"]}
    for item in res_filtered["items"]:
        assert item == full_by_id[item["itemNo"]]


def test_xml_single_pass_child_text_precedence() -> None:
    xml_bytes = b"""<CollectionOfProductDto xmlns:ns="urn:test">
      <Value>
        <ProductDto>
          <Code>SKU-1</Code>
          <title>Lowercase First</title>
          <Title>Exact Tag Wins</Title>
          <Description>Fallback Ignored</Description>
          <SellingPrice>123.45</SellingPrice>
          <OnHand>7</OnHand>
          <ns:Eta>2026-12-30T00:00:00</ns:Eta>
        </ProductDto>
        <ProductDto>
          <Code>SKU-2</Code>
          <Description></Description>
          <Title>Second Non-Empty</Title>
          <SellingPrice>10.00</SellingPrice>
          <OnHand>0</OnHand>
        </ProductDto>
      </Value>
    </CollectionOfProductDto>"""
    supplier, items = parse_xml_feed(io.BytesIO(xml_bytes), "Products.xml")
    assert supplier == "Rectron"
    assert len(items) == 2
    assert items[0]["description"] == "Exact Tag Wins"
    assert items[0]["eta"] == "2026-12-30"
    assert items[1]["description"] == "Second Non-Empty"


def test_synthetic_1000x5000_warm_latency_and_bounded_memory(isolated_perf_env: tuple[Path, Path]) -> None:
    stock_file, feeds_dir = isolated_perf_env
    stock_bytes, xml_files = _build_synthetic_1000x5000(seed=49)
    stock_file.write_bytes(stock_bytes)
    for name, data in xml_files.items():
        (feeds_dir / name).write_bytes(data)

    client = make_authenticated_client()

    cold = client.get("/api/default")
    assert cold.status_code == 200
    cold_payload = json.loads(cold.content)
    assert cold_payload["totalCount"] == 1000
    assert len(cold_payload["items"]) > 0

    tracemalloc.start()
    warm_ms: list[float] = []
    for _ in range(20):
        t0 = time.perf_counter()
        res = client.get("/api/default")
        warm_ms.append((time.perf_counter() - t0) * 1000.0)
        assert res.status_code == 200
        assert len(res.content) == len(cold.content)
    cur_bytes, _peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    warm_ms.sort()
    median_ms = warm_ms[len(warm_ms) // 2]
    assert median_ms < 100.0, f"Warm /api/default median too slow: {median_ms:.2f}ms (all={warm_ms})"
    assert warm_ms[-1] < 250.0, f"Warm /api/default max too slow: {warm_ms[-1]:.2f}ms"
    assert cur_bytes < 5 * 1024 * 1024, f"Unexpected retained memory growth across 20 warm calls: {cur_bytes} bytes"
    assert len(main_mod._default_analyze_cache) == 1
    assert len(_SUPPLIER_INDEX_CACHE) <= _SUPPLIER_INDEX_CACHE_MAX
