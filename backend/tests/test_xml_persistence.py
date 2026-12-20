from __future__ import annotations

import socket
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

import app.main as main_module
from app.session_store import session_store
from app.xml_feeds import XmlFeedRegistry, xml_registry
from tests.auth_helpers import make_authenticated_client


def _syntech_xml(sku: str, name: str, qty: int = 5) -> bytes:
    return (
        f"<syntechstock><stock><product>"
        f"<sku>{sku}</sku><name>{name}</name><price>100</price>"
        f"<cptstock>{qty}</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        f"</product></stock></syntechstock>"
    ).encode("utf-8")


def _pinnacle_xml(sku: str, name: str) -> bytes:
    return (
        f"<Pinnacle><PTH_XaltPL_Feed_SPMRH001>"
        f"<StockCode>{sku}</StockCode><ProdName>{name}</ProdName><Price>50</Price><Qty>3</Qty>"
        f"</PTH_XaltPL_Feed_SPMRH001></Pinnacle>"
    ).encode("utf-8")


@pytest.fixture(autouse=True)
def _isolated_xml_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main_module, "FEEDS_DIR", tmp_path)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", tmp_path / "STOCKLEVELINFO.TXT")
    orig_feeds = dict(xml_registry._feeds)
    orig_path = session_store.state_path
    orig_epoch = session_store.dataset_epoch
    orig_devices = dict(session_store.devices)

    xml_registry._feeds.clear()
    main_module._default_analyze_cache.clear()
    session_store.state_path = tmp_path / "device_state.json"
    session_store.dataset_epoch = 1
    session_store.devices.clear()

    yield tmp_path

    xml_registry._feeds.clear()
    xml_registry._feeds.update(orig_feeds)
    main_module._default_analyze_cache.clear()
    session_store.state_path = orig_path
    session_store.dataset_epoch = orig_epoch
    session_store.devices = orig_devices


def test_upload_writes_local_file_and_survives_reload(tmp_path: Path) -> None:
    client = make_authenticated_client()
    res = client.post(
        "/api/xml/upload",
        files={"files": ("Syntech_Feed.xml", _syntech_xml("SYN-1", "Syntech Widget"), "application/xml")},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["savedFiles"] == [
        {
            "filename": "Syntech_Feed.xml",
            "overwritten": False,
            "supplierName": "Syntech",
            "feedId": "local:Syntech_Feed.xml",
        }
    ]
    assert (tmp_path / "Syntech_Feed.xml").exists()
    assert [f["feedId"] for f in body["feeds"]] == ["local:Syntech_Feed.xml"]
    assert all(f["source"] == "local" for f in body["feeds"])

    # Simulate backend restart with a fresh registry
    fresh_registry = XmlFeedRegistry()
    reloaded = fresh_registry.sync_local_directory(tmp_path)
    assert len(reloaded) == 1
    assert reloaded[0]["feedId"] == "local:Syntech_Feed.xml"
    assert reloaded[0]["supplierName"] == "Syntech"
    assert fresh_registry.all_items()[0]["sku"] == "SYN-1"


def test_upload_overwrites_matching_supplier_and_clears_stale_nonlocal(tmp_path: Path) -> None:
    existing_path = tmp_path / "Syntech_Stock.xml"
    existing_path.write_bytes(_syntech_xml("OLD-1", "Old Syntech Item", qty=1))
    xml_registry.sync_local_directory(tmp_path)

    # Seed a stale in-memory upload feed for the same supplier
    xml_registry.add_bytes(_syntech_xml("STALE-1", "Stale Upload"), "stale_syntech.xml", source="upload")
    assert any(fid.startswith("upload:") for fid in xml_registry._feeds)

    client = make_authenticated_client()
    # Upload with a different filename but same detected supplier ("Syntech")
    res = client.post(
        "/api/xml/upload",
        files={
            "files": ("syntech-2026-12-09.xml", _syntech_xml("NEW-1", "New Syntech Item", qty=9), "application/xml")
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["savedFiles"] == [
        {
            "filename": "Syntech_Stock.xml",
            "overwritten": True,
            "supplierName": "Syntech",
            "feedId": "local:Syntech_Stock.xml",
        }
    ]
    assert not (tmp_path / "syntech-2026-12-09.xml").exists()
    assert [f["feedId"] for f in body["feeds"]] == ["local:Syntech_Stock.xml"]
    items = xml_registry.all_items()
    assert len(items) == 1
    assert items[0]["sku"] == "NEW-1"
    assert items[0]["stockQty"] == 9


def test_upload_sanitizes_path_traversal_and_rejects_invalid_xml(tmp_path: Path) -> None:
    existing = tmp_path / "pinnacle.xml"
    existing.write_bytes(_pinnacle_xml("PIN-OLD", "Old Pinnacle"))
    xml_registry.sync_local_directory(tmp_path)

    client = make_authenticated_client()
    # Invalid XML must fail with 400 and not overwrite existing file
    bad_res = client.post(
        "/api/xml/upload",
        files={"files": ("pinnacle.xml", b"<Pinnacle><broken>", "application/xml")},
    )
    assert bad_res.status_code == 400
    assert b"PIN-OLD" in existing.read_bytes()

    # Path traversal filename is sanitized to basename inside PROJECT_ROOT
    ok_res = client.post(
        "/api/xml/upload",
        files={"files": ("../../etc/pinnacle.xml", _pinnacle_xml("PIN-NEW", "New Pinnacle"), "application/xml")},
    )
    assert ok_res.status_code == 200
    assert ok_res.json()["savedFiles"][0]["filename"] == "pinnacle.xml"
    assert ok_res.json()["savedFiles"][0]["overwritten"] is True
    assert b"PIN-NEW" in existing.read_bytes()


def test_url_import_writes_local_overwrites_and_survives_reload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    existing = tmp_path / "Syntech_Local.xml"
    existing.write_bytes(_syntech_xml("OLD-URL", "Old Local Syntech"))
    xml_registry.sync_local_directory(tmp_path)

    # Seed stale url:* entry for Syntech
    xml_registry.add_bytes(_syntech_xml("STALE-URL", "Stale URL"), "remote.xml", source="url")

    new_bytes = _syntech_xml("URL-NEW-1", "Fresh URL Syntech", qty=12)
    mock_resp = httpx.Response(
        status_code=200,
        content=new_bytes,
        request=httpx.Request("GET", "https://example.com/feeds/syntech.xml?token=abc"),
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

    client = make_authenticated_client()
    res = client.post(
        "/api/xml/url",
        json={"url": "https://example.com/feeds/syntech.xml?token=abc"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["savedFiles"] == [
        {
            "filename": "Syntech_Local.xml",
            "overwritten": True,
            "supplierName": "Syntech",
            "feedId": "local:Syntech_Local.xml",
        }
    ]
    assert [f["feedId"] for f in body["feeds"]] == ["local:Syntech_Local.xml"]
    assert not any(f["source"] != "local" for f in body["feeds"])

    fresh_registry = XmlFeedRegistry()
    reloaded = fresh_registry.sync_local_directory(tmp_path)
    assert [f["feedId"] for f in reloaded] == ["local:Syntech_Local.xml"]
    assert fresh_registry.all_items()[0]["sku"] == "URL-NEW-1"


def test_default_and_analyze_feed_updates_invalidate_oos_high_volume_grouping_cache(tmp_path: Path) -> None:
    stock_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","PERIOD 3","IN STOCK","COST","SUPPLIER"\n'
        '"HV-A","2M CAT6 CABLE BLUE","CAB",8,8,8,1,50,"Syntech"\n'
        '"HV-B","2M CAT6 CABLE BLACK","CAB",6,6,6,1,52,"Syntech"\n'
    ).encode("cp1252")
    (tmp_path / "STOCKLEVELINFO.TXT").write_bytes(stock_csv)

    def _pair_xml(qty_a: int, qty_b: int) -> bytes:
        return (
            f"<syntechstock><stock>"
            f"<product><sku>HV-A</sku><name>2M CAT6 CABLE BLUE</name><price>50</price>"
            f"<cptstock>{qty_a}</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock></product>"
            f"<product><sku>HV-B</sku><name>2M CAT6 CABLE BLACK</name><price>52</price>"
            f"<cptstock>{qty_b}</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock></product>"
            f"</stock></syntechstock>"
        ).encode("utf-8")

    client = make_authenticated_client()

    # 1) Both high-volume items in stock -> ungrouped (and remains ungrouped on cached read)
    in_stock_xml = _pair_xml(5, 5)
    up1 = client.post(
        "/api/xml/upload",
        files={"files": ("Syntech.xml", in_stock_xml, "application/xml")},
    )
    assert up1.status_code == 200
    res1 = client.get("/api/default")
    assert res1.status_code == 200
    by_id_1 = {it["itemNo"]: it for it in res1.json()["items"]}
    assert by_id_1["HV-A"]["groupId"] is None
    assert by_id_1["HV-B"]["groupId"] is None
    assert by_id_1["HV-A"]["groupSize"] == 1

    res1_cached = client.get("/api/default")
    assert res1_cached.status_code == 200
    by_id_1c = {it["itemNo"]: it for it in res1_cached.json()["items"]}
    assert by_id_1c["HV-A"]["groupId"] is None
    assert by_id_1c["HV-B"]["groupId"] is None

    # 2) Same filename and exact same byte length, HV-A flips 5 -> 0 (OOS) -> immediately grouped
    oos_xml = _pair_xml(0, 5)
    assert len(oos_xml) == len(in_stock_xml)
    up2 = client.post(
        "/api/xml/upload",
        files={"files": ("Syntech.xml", oos_xml, "application/xml")},
    )
    assert up2.status_code == 200
    res2 = client.get("/api/default")
    assert res2.status_code == 200
    by_id_2 = {it["itemNo"]: it for it in res2.json()["items"]}
    assert by_id_2["HV-A"]["groupId"] is not None
    assert by_id_2["HV-A"]["groupId"] == by_id_2["HV-B"]["groupId"]
    assert by_id_2["HV-A"]["groupSize"] == 2

    # POST /api/analyze also applies OOS high-volume grouping
    analyze_res = client.post(
        "/api/analyze",
        files={"file": ("STOCKLEVELINFO.TXT", stock_csv, "text/plain")},
    )
    assert analyze_res.status_code == 200
    a_by_id = {it["itemNo"]: it for it in analyze_res.json()["items"]}
    assert a_by_id["HV-A"]["groupId"] is not None
    assert a_by_id["HV-A"]["groupId"] == a_by_id["HV-B"]["groupId"]

    # 3) Flip HV-A back 0 -> 5 (in stock) -> immediately ungrouped again
    up3 = client.post(
        "/api/xml/upload",
        files={"files": ("Syntech.xml", in_stock_xml, "application/xml")},
    )
    assert up3.status_code == 200
    res3 = client.get("/api/default")
    assert res3.status_code == 200
    by_id_3 = {it["itemNo"]: it for it in res3.json()["items"]}
    assert by_id_3["HV-A"]["groupId"] is None
    assert by_id_3["HV-B"]["groupId"] is None

    # 4) Delete XML feed, upload CSV feed with OOS text -> grouped; delete CSV feed -> ungrouped (unknown != OOS)
    del_xml = client.delete("/api/xml/local:Syntech.xml")
    assert del_xml.status_code == 200
    csv_oos = (
        b"SKU,Description,Price,Stock\nHV-A,2M CAT6 CABLE BLUE,50.00,Out of Stock\nHV-B,2M CAT6 CABLE BLACK,52.00,9\n"
    )
    up_csv = client.post(
        "/api/xml/upload?supplier_name=Syntech",
        files={"files": ("syntech_feed.csv", csv_oos, "text/csv")},
    )
    assert up_csv.status_code == 200
    res4 = client.get("/api/default")
    assert res4.status_code == 200
    by_id_4 = {it["itemNo"]: it for it in res4.json()["items"]}
    assert by_id_4["HV-A"]["groupId"] is not None
    assert by_id_4["HV-A"]["groupId"] == by_id_4["HV-B"]["groupId"]

    del_csv = client.delete("/api/xml/local:syntech_feed.csv")
    assert del_csv.status_code == 200
    res5 = client.get("/api/default")
    assert res5.status_code == 200
    by_id_5 = {it["itemNo"]: it for it in res5.json()["items"]}
    assert by_id_5["HV-A"]["groupId"] is None
    assert by_id_5["HV-B"]["groupId"] is None

    # 5) add_bytes replacement with identical byte length & item count changes version_key()
    reg = XmlFeedRegistry()
    reg.add_bytes(_pair_xml(5, 5), "mem.xml", source="upload")
    vk1 = reg.version_key()
    reg.add_bytes(_pair_xml(0, 5), "mem.xml", source="upload")
    vk2 = reg.version_key()
    assert vk1 != vk2
