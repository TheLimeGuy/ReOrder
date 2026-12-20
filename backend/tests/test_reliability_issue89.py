from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import csv
import io
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from app import csv_feeds, db as db_module, main as main_module, order_service, stock_import
from app.doc_parser import parse_decimal, parse_document_lines
from app.main import app
from app.reorder import (
    analyze_stock,
    compute_outlier_adjusted_average,
    export_reorder_zip,
    load_stock_dataframe,
)
from app.session_store import (
    MAX_ENTRY_KEY_LENGTH,
    MAX_ITEM_NO_LENGTH,
    DeviceSessionStore,
    TooManySubscribersError,
    session_store,
)
from app.xml_feeds import XmlFeedRegistry, parse_xml_feed, xml_registry
from tests.auth_helpers import make_authenticated_client


@pytest.fixture(autouse=True)
def _isolated_reliability_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    feeds_dir = tmp_path / "feeds"
    docs_dir = tmp_path / "documents"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    docs_dir.mkdir(parents=True, exist_ok=True)

    db_url = f"sqlite:///{tmp_path / 'test_reliability.db'}"
    db_module.configure_database(db_url, docs_dir)

    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", tmp_path / "STOCKLEVELINFO.TXT")
    monkeypatch.setattr(stock_import, "_DEFAULT_STOCK_FILE", tmp_path / "STOCKLEVELINFO.TXT")

    main_module._catalog_ctx_cache = None
    main_module._default_analyze_cache.clear()
    stock_import._catalog_idx_cache = None

    orig_feeds = dict(xml_registry._feeds)
    orig_path = session_store.state_path
    orig_epoch = session_store.dataset_epoch
    orig_reason = session_store.last_reset_reason
    orig_devices = dict(session_store.devices)
    orig_bytes = session_store.active_stock_bytes
    orig_name = session_store.active_stock_filename
    orig_max_subs = session_store.max_subscribers
    orig_max_devs = session_store.max_devices

    with xml_registry._lock:
        xml_registry._feeds.clear()
    with session_store._lock:
        session_store._subscribers.clear()
        session_store.state_path = tmp_path / "device_state.json"
        session_store.dataset_epoch = 1
        session_store.last_reset_reason = None
        session_store.devices.clear()
        session_store.active_stock_bytes = None
        session_store.active_stock_filename = None

    yield tmp_path

    main_module._catalog_ctx_cache = None
    main_module._default_analyze_cache.clear()
    stock_import._catalog_idx_cache = None

    with xml_registry._lock:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)
    with session_store._lock:
        session_store._subscribers.clear()
        session_store.state_path = orig_path
        session_store.dataset_epoch = orig_epoch
        session_store.last_reset_reason = orig_reason
        session_store.devices = orig_devices
        session_store.active_stock_bytes = orig_bytes
        session_store.active_stock_filename = orig_name
        session_store.max_subscribers = orig_max_subs
        session_store.max_devices = orig_max_devs


def _syntech_xml(sku: str, name: str, qty: int = 5) -> bytes:
    return (
        f"<syntechstock><stock><product>"
        f"<sku>{sku}</sku><name>{name}</name><price>100</price>"
        f"<cptstock>{qty}</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        f"</product></stock></syntechstock>"
    ).encode("utf-8")


def _sample_cart_item(
    item_no: str = "SKU-1",
    supplier: str = "Syntech",
    qty: int = 2,
    unit_price: float = 100.0,
) -> dict[str, Any]:
    return {
        "itemNo": item_no,
        "sku": item_no,
        "description": f"Item {item_no}",
        "supplierRaw": supplier,
        "cat": "CAT1",
        "unitPrice": unit_price,
        "orderedQty": qty,
        "calculatedRecommendedQty": qty,
    }


# ---------------------------------------------------------------------------
# 1. SSE Thread Safety, Cleanup, Queue Overflow, Cap, LRU & Cache Races
# ---------------------------------------------------------------------------


def test_sse_worker_thread_broadcast_wakes_stream_and_cleans_up() -> None:
    client = make_authenticated_client()
    received: list[str] = []
    connected_ev = threading.Event()
    err_holder: list[BaseException] = []

    def _consume_sse() -> None:
        try:
            with client.stream("GET", "/api/events") as resp:
                assert resp.status_code == 200
                for line in resp.iter_lines():
                    if not line:
                        continue
                    received.append(line)
                    if '"datasetEpoch"' in line:
                        connected_ev.set()
                    if '"cart_updated"' in line:
                        break
        except BaseException as exc:  # pragma: no cover - diagnostic capture
            err_holder.append(exc)

    reader = threading.Thread(target=_consume_sse, daemon=True)
    reader.start()
    assert connected_ev.wait(timeout=2.0), "SSE client did not connect promptly"

    # Wait briefly until subscription is registered on event loop
    deadline = time.monotonic() + 2.0
    while session_store.subscriber_count == 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert session_store.subscriber_count == 1

    # Sync worker-thread broadcast must wake async stream immediately (<1s, well under 25s keepalive)
    t0 = time.monotonic()
    broadcaster = threading.Thread(
        target=lambda: session_store.broadcast({"type": "cart_updated"}),
        daemon=True,
    )
    broadcaster.start()
    broadcaster.join(timeout=2.0)
    reader.join(timeout=2.0)
    elapsed = time.monotonic() - t0

    assert not err_holder
    assert not reader.is_alive()
    assert elapsed < 2.0
    assert any("cart_updated" in ln for ln in received)

    # Disconnect / stream exit must remove subscriber cleanly
    deadline = time.monotonic() + 2.0
    while session_store.subscriber_count > 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(session_store._subscribers) == 0


def test_sse_early_disconnect_and_graceful_close_all_subscribers() -> None:
    client = make_authenticated_client()

    # Early disconnect after reading initial header/connected chunk must not leak subscriber
    with client.stream("GET", "/api/events") as resp:
        assert resp.status_code == 200
        it = resp.iter_lines()
        first = next(it)
        assert first.startswith("event: connected")
    deadline = time.monotonic() + 2.0
    while len(session_store._subscribers) > 0 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(session_store._subscribers) == 0

    # Active stream closes promptly when close_all_subscribers() is triggered on shutdown
    stream_exited = threading.Event()
    connected_ev = threading.Event()

    def _idle_stream() -> None:
        with client.stream("GET", "/api/events") as resp:
            for line in resp.iter_lines():
                if '"datasetEpoch"' in line:
                    connected_ev.set()
        stream_exited.set()

    t = threading.Thread(target=_idle_stream, daemon=True)
    t.start()
    assert connected_ev.wait(timeout=2.0)

    t0 = time.monotonic()
    session_store.close_all_subscribers()
    assert stream_exited.wait(timeout=1.5), "SSE stream did not close promptly on shutdown"
    assert (time.monotonic() - t0) < 1.5
    t.join(timeout=1.0)
    assert len(session_store._subscribers) == 0


def test_sse_dataset_reset_delivered_when_queue_full_and_cap_enforced(tmp_path: Path) -> None:
    store = DeviceSessionStore(state_path=tmp_path / "state.json", max_subscribers=2)

    async def _exercise() -> None:
        q = store.subscribe()
        # Fill subscriber queue completely (maxsize=32) with regular events
        for idx in range(32):
            store.broadcast({"type": "cart_updated", "seq": idx})
        await asyncio.sleep(0.02)
        assert q.full()

        # Worker-thread bump_dataset_epoch must deliver dataset_reset even though queue was full
        def _worker_reset() -> None:
            store.bump_dataset_epoch("Dataset replaced")

        wt = threading.Thread(target=_worker_reset)
        wt.start()
        wt.join(timeout=2.0)
        await asyncio.sleep(0.02)

        drained: list[dict[str, Any]] = []
        while not q.empty():
            ev = q.get_nowait()
            if ev is not None:
                drained.append(ev)
        assert any(ev["type"] == "dataset_reset" for ev in drained)

        # Enforce concurrent SSE subscriber cap
        _q2 = store.subscribe()
        with pytest.raises(TooManySubscribersError):
            store.subscribe()
        store.unsubscribe(q)
        store.unsubscribe(_q2)
        assert len(store._subscribers) == 0

    asyncio.run(_exercise())

    # HTTP /api/events returns 503 when global session_store is at subscriber cap
    session_store.max_subscribers = 1
    q_hold = session_store.subscribe()
    try:
        client = make_authenticated_client()
        res = client.get("/api/events")
        assert res.status_code == 503
    finally:
        session_store.unsubscribe(q_hold)


def test_session_store_device_lru_eviction_and_bounds(tmp_path: Path) -> None:
    store = DeviceSessionStore(state_path=tmp_path / "lru.json", max_devices=2)
    dev1 = "a" * 32
    dev2 = "b" * 32
    dev3 = "c" * 32

    long_key = "K" * 500
    long_item = "I" * 500
    assert store.set_device_position(dev1, long_key, long_item, 1) is True
    pos1 = store.get_device_position(dev1)
    assert pos1 is not None
    assert len(pos1["entryKey"]) == MAX_ENTRY_KEY_LENGTH
    assert len(pos1["itemNo"]) == MAX_ITEM_NO_LENGTH

    assert store.set_device_position(dev2, "k2", "i2", 1) is True
    # Touch dev1 so dev2 becomes LRU
    assert store.get_device_position(dev1) is not None
    assert store.set_device_position(dev3, "k3", "i3", 1) is True

    assert len(store.devices) == 2
    assert dev2 not in store.devices
    assert dev1 in store.devices and dev3 in store.devices


def test_catalog_match_context_prevents_stale_cache_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    csv_v1 = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","IN STOCK","COST","SUPPLIER"\n'
        '"V1-ITEM","OLD CATALOG ITEM","SSD",5,1,10.0,"SYN"\n'
    ).encode("cp1252")
    csv_v2 = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","IN STOCK","COST","SUPPLIER"\n'
        '"V2-ITEM","NEW CATALOG ITEM","SSD",5,1,20.0,"SYN"\n'
    ).encode("cp1252")

    session_store.set_active_stock(csv_v1, "v1.txt")
    orig_loader = main_module.load_stock_dataframe
    switched = False

    def _racy_loader(raw: bytes):
        nonlocal switched
        df = orig_loader(raw)
        if not switched and b"V1-ITEM" in raw:
            switched = True
            # Simulate concurrent upload bumping epoch & replacing active stock mid-build
            session_store.set_active_stock(csv_v2, "v2.txt")
            session_store.bump_dataset_epoch("Concurrent upload")
            # Populate cache with v2 before v1 builder finishes
            main_module._get_catalog_match_context()
        return df

    monkeypatch.setattr(main_module, "load_stock_dataframe", _racy_loader)
    _stale_ctx = main_module._get_catalog_match_context()
    # Stale v1 build must NOT overwrite cache with v1 key
    assert main_module._catalog_ctx_cache is not None
    cached_key, cached_ctx = main_module._catalog_ctx_cache
    assert cached_key[0][1] == 2
    assert "V2-ITEM" in cached_ctx.exact_codes
    assert "V1-ITEM" not in cached_ctx.exact_codes

    fresh_ctx = main_module._get_catalog_match_context()
    assert "V2-ITEM" in fresh_ctx.exact_codes
    assert "V1-ITEM" not in fresh_ctx.exact_codes


# ---------------------------------------------------------------------------
# 2. Feed Registry Concurrency & Fault Tolerance
# ---------------------------------------------------------------------------


def test_feed_registry_concurrent_stress(tmp_path: Path) -> None:
    feeds_dir = tmp_path / "stress_feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    (feeds_dir / "Initial.xml").write_bytes(_syntech_xml("INIT-1", "Initial Product"))

    registry = XmlFeedRegistry()
    errors: list[BaseException] = []

    def _sync_worker(idx: int) -> None:
        try:
            for j in range(15):
                registry.sync_local_directory(feeds_dir)
                _ = registry.all_items()
                _ = registry.summaries()
                _ = registry.version_key()
                if j % 3 == 0:
                    registry.save_local_bytes(
                        _syntech_xml(f"SKU-{idx}-{j}", f"Stress Item {idx}-{j}"),
                        filename=f"Supplier_{idx % 3}.xml",
                        directory=feeds_dir,
                    )
        except BaseException as exc:  # pragma: no cover - failure capture
            errors.append(exc)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_sync_worker, i) for i in range(8)]
        for f in futs:
            f.result(timeout=15.0)

    assert errors == []
    assert len(registry.summaries()) >= 1


def test_corrupt_local_xml_and_tsv_sync_do_not_500_endpoints(tmp_path: Path) -> None:
    feeds_dir = main_module.FEEDS_DIR
    (feeds_dir / "corrupt.xml").write_bytes(b"<syntechstock><broken><unclosed")
    (feeds_dir / "Syntech.xml").write_bytes(_syntech_xml("SYN-OK", "Syntech Valid Product"))
    (feeds_dir / "CableCo.tsv").write_text(
        "SKU\tName\tQty\tCost\nTSV-99\tCat6 Patch Cable 1m\t10\t25.00\n",
        encoding="utf-8",
    )
    (tmp_path / "STOCKLEVELINFO.TXT").write_bytes(
        (
            '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","IN STOCK","COST","SUPPLIER"\n'
            '"CAT-1","TEST ROUTER","NET",5,1,100.0,"Syntech"\n'
        ).encode("cp1252")
    )

    client = make_authenticated_client()

    status_res = client.get("/api/xml/status")
    assert status_res.status_code == 200
    feed_names = {f["name"] for f in status_res.json()["feeds"]}
    assert "Syntech.xml" in feed_names
    assert "CableCo.tsv" in feed_names
    assert "corrupt.xml" not in feed_names

    default_res = client.get("/api/default")
    assert default_res.status_code == 200

    defaults_res = client.get("/api/stock-import/defaults")
    assert defaults_res.status_code == 200


def test_zero_item_upload_multifile_rollback_and_delete_across_sync() -> None:
    feeds_dir = main_module.FEEDS_DIR
    client = make_authenticated_client()

    # Seed valid live feed
    ok = client.post(
        "/api/xml/upload",
        files={"files": ("Syntech.xml", _syntech_xml("SYN-LIVE", "Live Item"), "application/xml")},
    )
    assert ok.status_code == 200

    # 0-item XML upload must return 400 and not overwrite existing feed
    zero_res = client.post(
        "/api/xml/upload",
        files={"files": ("Syntech.xml", b"<syntechstock><stock></stock></syntechstock>", "application/xml")},
    )
    assert zero_res.status_code == 400
    assert any(it["sku"] == "SYN-LIVE" for it in xml_registry.all_items())
    assert b"SYN-LIVE" in (feeds_dir / "Syntech.xml").read_bytes()

    # Multi-file upload where second file is invalid must write NOTHING to disk
    multi_bad = client.post(
        "/api/xml/upload",
        files=[
            (
                "files",
                ("Pinnacle_New.xml", b"<Pinnacle><PTH_XaltPL_Feed_SPMRH001><StockCode>PIN-1</StockCode><ProdName>P1</ProdName></PTH_XaltPL_Feed_SPMRH001></Pinnacle>", "application/xml"),
            ),
            ("files", ("Broken.xml", b"<Pinnacle><broken", "application/xml")),
        ],
    )
    assert multi_bad.status_code == 400
    assert not (feeds_dir / "Pinnacle_New.xml").exists()
    assert not (feeds_dir / "Broken.xml").exists()

    # DELETE /api/xml/local:... removes file and stays deleted across subsequent sync
    del_res = client.delete("/api/xml/local:Syntech.xml")
    assert del_res.status_code == 200
    assert del_res.json()["feeds"] == []
    assert not (feeds_dir / "Syntech.xml").exists()

    status_after = client.get("/api/xml/status")
    assert status_after.status_code == 200
    assert status_after.json()["feeds"] == []


# ---------------------------------------------------------------------------
# 3. SQLite WAL/busy_timeout & DB Atomicity
# ---------------------------------------------------------------------------


def test_sqlite_wal_and_busy_timeout_pragmas() -> None:
    with db_module.engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar_one()
        busy_timeout = conn.execute(text("PRAGMA busy_timeout")).scalar_one()
        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar_one()

    assert str(journal_mode).lower() == "wal"
    assert int(busy_timeout) == 5000
    assert int(foreign_keys) == 1


def test_concurrent_cart_adds_and_ticket_creation_do_not_500() -> None:
    def _add_same_item(idx: int) -> None:
        db = db_module.SessionLocal()
        try:
            order_service.add_cart_items(
                db,
                [_sample_cart_item(item_no="RACE-SKU", supplier="Syntech", qty=1, unit_price=50.0)],
            )
        finally:
            db.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_add_same_item, i) for i in range(8)]
        for f in futs:
            f.result(timeout=10.0)

    db_check = db_module.SessionLocal()
    try:
        cart = order_service.get_cart_response(db_check)
        assert cart["totalItems"] == 1
        assert cart["totalUnits"] == 8

        # Seed 6 distinct suppliers and check them out concurrently
        for i in range(6):
            order_service.add_cart_items(
                db_check,
                [_sample_cart_item(item_no=f"S-{i}", supplier=f"Supplier{i}", qty=2)],
            )
    finally:
        db_check.close()

    def _checkout(skey: str) -> str:
        db = db_module.SessionLocal()
        try:
            ticket = order_service.checkout_supplier(db, skey)
            return str(ticket["ticketNumber"])
        finally:
            db.close()

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_checkout, f"supplier{i}") for i in range(6)]
        ticket_numbers = [f.result(timeout=10.0) for f in futs]

    assert len(set(ticket_numbers)) == 6


def test_document_upload_commit_failure_cleans_up_orphaned_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = make_authenticated_client()
    client.post("/api/cart/items", json={"items": [_sample_cart_item("DOC-1", "Syntech", qty=4)]})
    ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    tid = ticket["id"]

    # First upload succeeds
    po_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "po", "is_revision": "false", "po_number": "PO-CLEAN-1"},
        files={"file": ("po.pdf", b"%PDF-1.4 valid po", "application/pdf")},
    )
    assert po_res.status_code == 200
    ticket_dir = db_module.DOCUMENTS_DIR / str(tid)
    before_files = {p.name for p in ticket_dir.iterdir()}
    assert len(before_files) == 1

    # Simulate commit failure during subsequent quote upload
    db = db_module.SessionLocal()
    try:
        orig_commit = db.commit

        def _boom_commit() -> None:
            raise RuntimeError("Simulated commit failure")

        monkeypatch.setattr(db, "commit", _boom_commit)
        with pytest.raises(RuntimeError, match="Simulated commit failure"):
            order_service.upload_ticket_document(
                db=db,
                ticket_id=tid,
                filename="quote_fail.pdf",
                content_type="application/pdf",
                raw_bytes=b"%PDF-1.4 quote bytes",
                doc_type="quote",
            )
        monkeypatch.setattr(db, "commit", orig_commit)
    finally:
        db.close()

    after_files = {p.name for p in ticket_dir.iterdir()}
    assert after_files == before_files


def test_readd_shortfall_atomic_and_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    client = make_authenticated_client()
    client.post("/api/cart/items", json={"items": [_sample_cart_item("SHORT-1", "Syntech", qty=5)]})
    ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    tid = ticket["id"]
    item_id = ticket["items"][0]["id"]

    client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "po", "is_revision": "false", "po_number": "PO-SHORT-1"},
        files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
    )
    q_res = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "reconciliation_json": json.dumps([{"itemId": item_id, "quotedQty": 2}]),
        },
        files={"file": ("quote.pdf", b"%PDF-1.4 q", "application/pdf")},
    )
    assert q_res.status_code == 200
    ar_id = q_res.json()["createdActionTicketId"]

    # Simulated DB commit failure in readd_shortfall_to_cart must roll back both resolved flag & cart
    db = db_module.SessionLocal()
    try:
        monkeypatch.setattr(db, "commit", lambda: (_ for _ in ()).throw(RuntimeError("commit boom")))
        with pytest.raises(RuntimeError, match="commit boom"):
            order_service.readd_shortfall_to_cart(db, ar_id)
    finally:
        db.close()
    assert client.get("/api/cart").json()["totalUnits"] == 0
    assert client.get(f"/api/orders/{ar_id}").json()["resolved"] is False

    # First real readd succeeds
    r1 = client.post(f"/api/orders/{ar_id}/readd-to-cart")
    assert r1.status_code == 200
    assert r1.json()["cart"]["totalUnits"] == 3
    assert r1.json()["ticket"]["resolved"] is True

    # Second readd returns 400 and does NOT duplicate cart items
    r2 = client.post(f"/api/orders/{ar_id}/readd-to-cart")
    assert r2.status_code == 400
    assert client.get("/api/cart").json()["totalUnits"] == 3

    # Cancelled action ticket cannot be readded
    client.post("/api/cart/clear")
    client.post("/api/cart/items", json={"items": [_sample_cart_item("SHORT-2", "Syntech", qty=4)]})
    t2 = client.post("/api/cart/checkout/syntech").json()["ticket"]
    t2_id = t2["id"]
    t2_item_id = t2["items"][0]["id"]
    client.post(
        f"/api/orders/{t2_id}/documents",
        data={"doc_type": "po", "is_revision": "false", "po_number": "PO-SHORT-2"},
        files={"file": ("po.pdf", b"%PDF-1.4 po2", "application/pdf")},
    )
    q2 = client.post(
        f"/api/orders/{t2_id}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "reconciliation_json": json.dumps([{"itemId": t2_item_id, "quotedQty": 1}]),
        },
        files={"file": ("quote.pdf", b"%PDF-1.4 q2", "application/pdf")},
    ).json()
    ar2_id = q2["createdActionTicketId"]
    client.post(f"/api/orders/{ar2_id}/cancel")
    r_cancel = client.post(f"/api/orders/{ar2_id}/readd-to-cart")
    assert r_cancel.status_code == 400
    assert client.get("/api/cart").json()["totalUnits"] == 0


# ---------------------------------------------------------------------------
# 4. Malformed / NaN / Inf Input Guards
# ---------------------------------------------------------------------------


def test_reorder_nan_inf_whitespace_malformed_and_duplicate_period_cols() -> None:
    client = make_authenticated_client()

    # Whitespace-only CSV -> 400
    ws_res = client.post(
        "/api/analyze",
        files={"file": ("ws.txt", b"   \r\n\t  ", "text/plain")},
    )
    assert ws_res.status_code == 400

    # Malformed CSV (unclosed quote) -> 400
    bad_csv_res = client.post(
        "/api/analyze",
        files={"file": ("bad.txt", b'"ITEMNO","DESCRIPTION"\n"A1","unclosed', "text/plain")},
    )
    assert bad_csv_res.status_code == 400

    # NaN / Inf in numeric columns -> 400
    for bad_val in ("inf", "-inf", "Infinity", "nan", "NaN"):
        csv_bytes = (
            '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","IN STOCK","COST","SUPPLIER"\n'
            f'"A1","ITEM","CAT1",{bad_val},1,10.0,"SYN"\n'
        ).encode("cp1252")
        res = client.post(
            "/api/analyze?include_xml=false",
            files={"file": ("nan_inf.txt", csv_bytes, "text/plain")},
        )
        assert res.status_code == 400
        with pytest.raises(ValueError):
            load_stock_dataframe(csv_bytes)

    with pytest.raises(ValueError):
        compute_outlier_adjusted_average([1.0, float("inf")])
    with pytest.raises(ValueError):
        compute_outlier_adjusted_average([1.0, float("nan")])

    # Header whitespace + duplicate PERIOD columns handled deterministically (200, no 500)
    dup_csv = (
        '" ITEMNO "," DESCRIPTION "," CAT "," PERIOD 1 ","PERIOD 1","period 2"," IN STOCK "," COST "," SUPPLIER "\n'
        '"A1","TEST ITEM","NET",6,99,4,1,50.0,"SYN"\n'
    ).encode("cp1252")
    dup_res = client.post(
        "/api/analyze?include_xml=false",
        files={"file": ("dup.txt", dup_csv, "text/plain")},
    )
    assert dup_res.status_code == 200
    dup_body = dup_res.json()
    assert dup_body["periodLabels"] == ["P1", "P2"]
    assert dup_body["items"][0]["itemNo"] == "A1"
    assert dup_body["items"][0]["monthlySales"] == [6.0, 4.0]
    assert dup_body["items"][0]["averageSales"] == 5

    # Direct function check without pandas internals
    analyzed = analyze_stock(load_stock_dataframe(dup_csv), needs_order_only=True)
    assert analyzed["periodLabels"] == ["P1", "P2"]
    assert analyzed["items"][0]["monthlySales"] == [6.0, 4.0]

    # POST /api/export rejects inf/nan in recommendedQty / averageSales / inStock
    for bad_export in (
        {"itemNo": "A1", "recommendedQty": "inf", "supplier": "SYN"},
        {"itemNo": "A1", "recommendedQty": "nan", "supplier": "SYN"},
        {"itemNo": "A1", "averageSales": "inf", "inStock": 0, "supplier": "SYN"},
    ):
        exp_res = client.post("/api/export", json={"items": [bad_export]})
        assert exp_res.status_code == 400
        with pytest.raises(ValueError):
            export_reorder_zip([bad_export])


def test_xml_csv_doc_parser_and_stock_import_nan_inf_and_edge_cases(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # xml_feeds.py rejects inf / nan without OverflowError or Inf floats
    xml_nan_inf = (
        b"<syntechstock><stock><product>"
        b"<sku>XML-INF</sku><name>Inf Test</name>"
        b"<price>inf</price><weight>nan</weight><warranty>inf</warranty>"
        b"<cptstock>inf</cptstock><jhbstock>nan</jhbstock><dbnstock>2</dbnstock>"
        b"</product></stock></syntechstock>"
    )
    _sup, xml_items = parse_xml_feed(io.BytesIO(xml_nan_inf), "syntech.xml")
    assert len(xml_items) == 1
    assert xml_items[0]["price"] is None
    assert xml_items[0]["weight"] is None
    assert xml_items[0]["warranty"] is None
    assert xml_items[0]["stockQty"] == 2
    json.dumps(xml_items, allow_nan=False)

    # csv_feeds.py rejects inf / nan and catches csv.Error cleanly
    csv_nan_inf = (
        "SKU,Description,Qty,Price,Weight,Warranty\n"
        "CSV-1,Test Router,inf,nan,inf,nan\n"
        "CSV-2,Test Switch,5,100.00,1.5,24\n"
    ).encode("utf-8")
    _csup, csv_items, _det = csv_feeds.parse_csv_feed(io.BytesIO(csv_nan_inf), "Acme.csv")
    assert csv_items[0]["stockQty"] is None
    assert csv_items[0]["price"] is None
    assert csv_items[0]["weight"] is None
    assert csv_items[0]["warranty"] is None
    json.dumps(csv_items, allow_nan=False)

    # Real csv.Error triggered in parse_csv_feed after delimiter detection
    short_rows = "\n".join(f"S{i},Desc {i},{i},10.00" for i in range(18))
    long_row = "S99," + ("X" * 60) + ",1,10.00\n"
    big_csv = ("SKU,Description,Qty,Price\n" + short_rows + "\n" + long_row).encode("utf-8")
    orig_limit = csv.field_size_limit(30)
    try:
        with pytest.raises(ValueError, match="Malformed CSV feed"):
            csv_feeds.parse_csv_feed(io.BytesIO(big_csv), "Acme.csv")
        parsed_doc = parse_document_lines(big_csv, "bad.csv", "text/csv")
        assert parsed_doc["parseStatus"] == "unparseable"
    finally:
        csv.field_size_limit(orig_limit)

    # doc_parser.py parse_decimal rejects NaN / Inf cleanly
    assert parse_decimal(float("inf")) is None
    assert parse_decimal(float("nan")) is None
    assert parse_decimal("1e500") is None
    assert parse_decimal("inf") is None
    assert parse_decimal("nan") is None

    # stock_import.py deep-copy, non-integer warranty, atomic write, NaN/Inf rejection
    base_snapshot = copy.deepcopy(stock_import.DEFAULT_STOCK_IMPORT_SETTINGS)
    d1 = stock_import.load_stock_import_defaults()
    d1["supplierCodes"]["mutated"] = {"supplierDisplay": "Mutated", "suppCode": "MUT1"}
    assert stock_import.DEFAULT_STOCK_IMPORT_SETTINGS == base_snapshot

    client = make_authenticated_client()
    for bad_field in ("minmargin", "retailMarkupPct"):
        for bad_val in ("inf", "nan"):
            r = client.put("/api/stock-import/defaults", json={bad_field: bad_val})
            assert r.status_code in (400, 422)

    saved = stock_import.save_stock_import_defaults({"unit": "EA"})
    assert saved["unit"] == "EA"
    assert list(db_module.STOCK_IMPORT_DEFAULTS_PATH.parent.glob("*.tmp")) == []

    rows = stock_import.build_stock_import_rows(
        [
            {"sku": "NEW-WAR-1", "description": "Widget", "unitPrice": 100.0, "supplierKey": "syn"},
            {"sku": "NEW-WAR-2", "description": "Widget 2", "unitPrice": 100.0, "supplierKey": "syn"},
            {"sku": "NEW-WAR-3", "description": "Widget 3", "unitPrice": 100.0, "supplierKey": "syn"},
        ],
        xml_index={
            "by_pair": {
                "syn::new-war-1": {"warranty": "12 months"},
                "syn::new-war-2": {"warranty": "N/A"},
                "syn::new-war-3": {"warranty": "inf"},
            },
            "by_sku": {},
        },
    )
    assert all(r["WARANT"] == "" for r in rows)


def test_order_and_cart_malformed_nan_inf_negative_undo_and_nonlist_json() -> None:
    client = make_authenticated_client()

    # Cart NaN / Inf / out-of-bounds quantities and prices -> 400/422
    for bad_payload in (
        {"items": [{**_sample_cart_item(), "orderedQty": "inf"}]},
        {"items": [{**_sample_cart_item(), "orderedQty": "nan"}]},
        {"items": [{**_sample_cart_item(), "orderedQty": 10_000_000}]},
        {"items": [{**_sample_cart_item(), "unitPrice": "inf"}]},
        {"items": [{**_sample_cart_item(), "unitPrice": "nan"}]},
        {"items": [{**_sample_cart_item(), "unitPrice": -5}]},
    ):
        res = client.post("/api/cart/items", json=bad_payload)
        assert res.status_code in (400, 422)

    # Add a valid item for undo, patch, and document tests
    add_res = client.post("/api/cart/items", json={"items": [_sample_cart_item("VAL-1", "Syntech", qty=3)]})
    assert add_res.status_code == 200
    cart_item_id = add_res.json()["cart"]["items"][0]["id"]

    # Negative / NaN / Inf addedQty in /api/cart/undo -> 400/422
    for bad_undo in (
        {"deltas": [{"cartItemId": cart_item_id, "addedQty": -5, "wasCreated": False}]},
        {"deltas": [{"cartItemId": cart_item_id, "addedQty": "inf", "wasCreated": False}]},
        {"deltas": [{"cartItemId": cart_item_id, "addedQty": "nan", "wasCreated": False}]},
    ):
        undo_res = client.post("/api/cart/undo", json=bad_undo)
        assert undo_res.status_code in (400, 422)
    assert client.get("/api/cart").json()["totalUnits"] == 3

    # Bounds on PATCH /api/cart/items/{id}
    assert client.patch(f"/api/cart/items/{cart_item_id}", json={"orderedQty": 0}).status_code in (400, 422)
    assert client.patch(f"/api/cart/items/{cart_item_id}", json={"orderedQty": 10_000_000}).status_code in (400, 422)

    # Checkout and test document JSON validation
    ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    tid = ticket["id"]
    t_item_id = ticket["items"][0]["id"]
    assert (
        client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": "po", "is_revision": "false", "po_number": "PO-VAL-1"},
            files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
        ).status_code
        == 200
    )

    # Non-list valid JSON (`{}`) for reconciliation_json / unexpected_lines_json -> 400
    bad_rec = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false", "reconciliation_json": "{}"},
        files={"file": ("q.pdf", b"%PDF-1.4 q", "application/pdf")},
    )
    assert bad_rec.status_code == 400

    bad_unexp = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false", "unexpected_lines_json": "{}"},
        files={"file": ("q.pdf", b"%PDF-1.4 q", "application/pdf")},
    )
    assert bad_unexp.status_code == 400

    # Inf / NaN inside reconciliation_json -> 400
    bad_rec_inf = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "reconciliation_json": json.dumps([{"itemId": t_item_id, "quotedQty": "inf"}]),
        },
        files={"file": ("q.pdf", b"%PDF-1.4 q", "application/pdf")},
    )
    assert bad_rec_inf.status_code == 400

    bad_rec_nan_lit = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "reconciliation_json": f'[{{"itemId": {t_item_id}, "unitPrice": NaN}}]',
        },
        files={"file": ("q.pdf", b"%PDF-1.4 q", "application/pdf")},
    )
    assert bad_rec_nan_lit.status_code == 400


# ---------------------------------------------------------------------------
# 5. Bounded Query Count & Zero Per-Ticket / Per-Item XML/JSON Reloads
# ---------------------------------------------------------------------------


def test_orders_dashboard_and_on_order_detail_bounded_queries_and_no_reloads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = make_authenticated_client()

    def _seed_ticket(idx: int) -> None:
        items = [
            _sample_cart_item(f"Q-{idx}-{j}", f"Supplier{idx % 3}", qty=3, unit_price=100.0)
            for j in range(3)
        ]
        client.post("/api/cart/items", json={"items": items})
        ticket = client.post(f"/api/cart/checkout/supplier{idx % 3}").json()["ticket"]
        tid = ticket["id"]
        first_item_id = ticket["items"][0]["id"]
        client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": "po", "is_revision": "false", "po_number": f"PO-Q-{idx}"},
            files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
        )
        client.post(
            f"/api/orders/{tid}/documents",
            data={
                "doc_type": "quote",
                "is_revision": "false",
                "reconciliation_json": json.dumps(
                    [{"itemId": first_item_id, "quotedQty": 2, "unitPrice": 110.0}]
                ),
            },
            files={"file": ("quote.pdf", b"%PDF-1.4 q", "application/pdf")},
        )

    def _measure_calls() -> tuple[int, int, dict[str, int]]:
        counts = {"dict": 0, "defaults": 0, "xml_idx": 0, "cat_idx": 0}
        orig_dict = order_service.load_dictionary
        orig_defaults = order_service.load_stock_import_defaults
        orig_xml = order_service.build_xml_metadata_index
        orig_cat = order_service.get_active_catalog_index

        def _spy_dict():
            counts["dict"] += 1
            return orig_dict()

        def _spy_defaults():
            counts["defaults"] += 1
            return orig_defaults()

        def _spy_xml():
            counts["xml_idx"] += 1
            return orig_xml()

        def _spy_cat():
            counts["cat_idx"] += 1
            return orig_cat()

        monkeypatch.setattr(order_service, "load_dictionary", _spy_dict)
        monkeypatch.setattr(order_service, "load_stock_import_defaults", _spy_defaults)
        monkeypatch.setattr(order_service, "build_xml_metadata_index", _spy_xml)
        monkeypatch.setattr(order_service, "get_active_catalog_index", _spy_cat)

        sql_count = 0

        def _count_sql(*_args) -> None:
            nonlocal sql_count
            sql_count += 1

        event.listen(db_module.engine, "before_cursor_execute", _count_sql)
        try:
            db = db_module.SessionLocal()
            try:
                sql_count = 0
                order_service.get_orders_dashboard(db)
                dash_queries = sql_count

                sql_count = 0
                order_service.get_all_on_order_detail(db)
                agg_queries = sql_count
            finally:
                db.close()
        finally:
            event.remove(db_module.engine, "before_cursor_execute", _count_sql)
        return dash_queries, agg_queries, counts

    _seed_ticket(0)
    dash_1, agg_1, counts_1 = _measure_calls()
    assert counts_1 == {"dict": 2, "defaults": 2, "xml_idx": 2, "cat_idx": 2}
    assert dash_1 <= 10
    assert agg_1 <= 10

    for i in range(1, 9):
        _seed_ticket(i)

    dash_9, agg_9, counts_9 = _measure_calls()
    # Query count and XML/JSON/dictionary loads remain constant across 1 vs 9 tickets (27 items)
    assert dash_9 == dash_1
    assert agg_9 == agg_1
    assert counts_9 == {"dict": 2, "defaults": 2, "xml_idx": 2, "cat_idx": 2}
