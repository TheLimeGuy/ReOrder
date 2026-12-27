from __future__ import annotations

import asyncio
import base64
import json
import logging
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest

import app.db as db_module
import app.main as main_module
from app.session_store import session_store
from app.supplier_connectors import (
    ConnectorConfigError,
    ConnectorUpstreamError,
    RestJsonSupplierConnector,
    SupplierConnectorConfig,
    SupplierConnectorManager,
    parse_rest_json_payload,
    sanitize_error_message,
)
from app.xml_feeds import XmlFeedRegistry, xml_registry
from tests.auth_helpers import make_authenticated_client


def _mock_public_dns(monkeypatch: pytest.MonkeyPatch, ip: str = "93.184.216.34") -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))],
    )


def _sample_stock_csv() -> bytes:
    return (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","PERIOD 3","IN STOCK","COST","SUPPLIER"\n'
        '"API-EXACT-1","1TB NVMe M.2 2280 SSD","SSD",5,5,5,0,1000,"RestSup"\n'
        '"API-OOS-1","2M CAT6 CABLE BLUE","CAB",8,8,8,1,50,"RestSup"\n'
        '"API-OOS-2","2M CAT6 CABLE BLACK","CAB",6,6,6,1,52,"RestSup"\n'
    ).encode("cp1252")


def _base_connector_payload(**overrides) -> dict:
    payload = {
        "name": "RestSup Live API",
        "supplierName": "RestSup",
        "connectorType": "rest_json",
        "enabled": True,
        "endpointUrl": "https://api.supplier.example/v1/products",
        "itemsPath": "data.items",
        "fieldMapping": {
            "sku": "code",
            "vendorCode": "mpn",
            "description": "title",
            "price": "pricing.wholesale",
            "stockQty": "inventory.total",
            "stockBreakdown": "inventory.warehouses",
            "eta": "restockEta",
            "url": "links.web",
            "imageUrl": "links.thumb",
        },
        "authMode": "none",
        "authEnvVar": None,
        "authHeaderName": None,
        "cacheTtlSeconds": 300,
    }
    payload.update(overrides)
    return payload


@pytest.fixture(autouse=True)
def _isolated_connector_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    feeds_dir = tmp_path / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    connectors_path = tmp_path / "supplier_connectors.json"
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", tmp_path / "STOCKLEVELINFO.TXT")
    monkeypatch.setattr(db_module, "SUPPLIER_CONNECTORS_PATH", connectors_path)
    orig_feeds = dict(xml_registry._feeds)
    orig_epoch = session_store.dataset_epoch
    orig_path = session_store.state_path
    xml_registry._feeds.clear()
    session_store.state_path = tmp_path / "device_state.json"
    session_store.dataset_epoch = 1
    main_module.supplier_connectors.connector_manager.reset()
    main_module.supplier_connectors.connector_manager.set_config_path(connectors_path)
    main_module._default_analyze_cache.clear()
    yield tmp_path
    main_module.supplier_connectors.connector_manager.reset()
    main_module.supplier_connectors.connector_manager.set_config_path(None)
    xml_registry._feeds.clear()
    xml_registry._feeds.update(orig_feeds)
    session_store.state_path = orig_path
    session_store.dataset_epoch = orig_epoch
    main_module._default_analyze_cache.clear()


def test_rest_connector_normalization_matching_and_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_public_dns(monkeypatch)
    (tmp_path / "STOCKLEVELINFO.TXT").write_bytes(_sample_stock_csv())

    api_payload = {
        "data": {
            "items": [
                {
                    "code": "API-EXACT-1",
                    "mpn": "NVME-1TB-001",
                    "title": "1TB NVMe M.2 2280 SSD",
                    "pricing": {"wholesale": 920.5},
                    "inventory": {"total": 14, "warehouses": {"CPT": 6, "JHB": 8}},
                    "restockEta": "2026-12-30",
                    "links": {
                        "web": "https://shop.supplier.example/p/nvme-1tb",
                        "thumb": "https://cdn.supplier.example/img/nvme-1tb.jpg",
                    },
                },
                {
                    "code": "ALT-SSD-1TB",
                    "mpn": "ALT-1TB",
                    "title": "BrandX 1TB NVMe M.2 2280 Solid State Drive",
                    "pricing": {"wholesale": 850.0},
                    "inventory": {"warehouses": {"CPT": 3, "JHB": 2}},
                    "links": {
                        "web": "javascript:alert(1)",
                        "thumb": "file:///etc/passwd",
                    },
                },
                {
                    "code": "NEW-MON-27",
                    "mpn": "MON27-QHD",
                    "title": "RestSup 27 inch QHD IPS Monitor 144Hz",
                    "pricing": {"wholesale": 4500.0},
                    "inventory": {"total": 5},
                    "links": {"web": "https://shop.supplier.example/p/mon27"},
                },
                {
                    "code": "FUZ-CABLE-2M",
                    "mpn": "C6-2M-BLU",
                    "title": "2M CAT6 CABLE BLUE PATCH CORD",
                    "pricing": {"wholesale": 48.0},
                    "inventory": {"total": 20},
                },
            ]
        }
    }

    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=api_payload, headers={"Content-Type": "application/json"})
    )
    main_module.supplier_connectors.connector_manager.set_default_transport(transport)

    client = make_authenticated_client()
    create = client.post("/api/connectors", json=_base_connector_payload())
    assert create.status_code == 201, create.text
    connector_id = create.json()["connector"]["id"]
    assert create.json()["connector"]["status"] == "idle"

    refresh = client.post(f"/api/connectors/{connector_id}/refresh")
    assert refresh.status_code == 200, refresh.text
    body = refresh.json()
    assert body["cached"] is False
    assert body["connector"]["status"] == "ok"
    assert body["connector"]["itemCount"] == 4
    assert body["connector"]["lastRefreshAt"] is not None

    # Normalized fields & sanitized URLs
    by_sku = {it["sku"]: it for it in xml_registry.all_items()}
    exact_item = by_sku["API-EXACT-1"]
    assert exact_item["supplierName"] == "RestSup"
    assert exact_item["price"] == 920.5
    assert exact_item["stockQty"] == 14
    assert exact_item["stockBreakdown"] == "CPT: 6, JHB: 8"
    assert exact_item["eta"] == "2026-12-30"
    assert exact_item["url"] == "https://shop.supplier.example/p/nvme-1tb"
    assert exact_item["imageUrl"] == "https://cdn.supplier.example/img/nvme-1tb.jpg"

    alt_item = by_sku["ALT-SSD-1TB"]
    assert alt_item["stockQty"] == 5  # summed from warehouses dict
    assert alt_item["url"] is None  # javascript: stripped
    assert alt_item["imageUrl"] is None  # file: stripped

    # Participates in exact, fuzzy, and alternative matching via /api/default
    res = client.get("/api/default")
    assert res.status_code == 200, res.text
    data = res.json()
    assert any(f["feedId"] == f"api:{connector_id}" and f["source"] == "api" for f in data["loadedFeeds"])
    items_by_no = {it["itemNo"]: it for it in data["items"]}
    ssd_matches = items_by_no["API-EXACT-1"]["supplierMatches"]
    match_types = {m["matchType"] for m in ssd_matches}
    assert "exact" in match_types
    assert "alternative" in match_types

    cable_matches = items_by_no["API-OOS-1"]["supplierMatches"]
    assert any(m["sku"] == "FUZ-CABLE-2M" for m in cable_matches)

    # Participates in /api/xml/search for unmatched new supplier products
    search_res = client.get("/api/xml/search?q=MON27")
    assert search_res.status_code == 200
    assert any(it["sku"] == "NEW-MON-27" for it in search_res.json()["items"])

    # Uploading a local XML feed for the same supplier must NOT remove active api:* connector feed
    xml_bytes = (
        b"<syntechstock><stock><product>"
        b"<sku>XML-1</sku><name>RestSup XML Product</name><price>10</price><cptstock>1</cptstock>"
        b"</product></stock></syntechstock>"
    )
    up = client.post(
        "/api/xml/upload?supplier_name=RestSup",
        files={"files": ("restsup.xml", xml_bytes, "application/xml")},
    )
    assert up.status_code == 200
    assert any(f["feedId"] == f"api:{connector_id}" for f in xml_registry.summaries())

    # DELETE /api/xml/api:<id> is rejected so connector metadata stays consistent
    del_xml = client.delete(f"/api/xml/api:{connector_id}")
    assert del_xml.status_code == 400


def test_connector_ttl_caching_and_persistence_and_revision_invalidation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_public_dns(monkeypatch)
    (tmp_path / "STOCKLEVELINFO.TXT").write_bytes(_sample_stock_csv())

    call_count = 0
    stock_a = 5

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(
            200,
            json={
                "items": [
                    {"sku": "API-OOS-1", "description": "2M CAT6 CABLE BLUE", "price": 50.0, "stockQty": stock_a},
                    {"sku": "API-OOS-2", "description": "2M CAT6 CABLE BLACK", "price": 52.0, "stockQty": 5},
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    config_file = tmp_path / "persisted_connectors.json"
    registry = XmlFeedRegistry()
    manager = SupplierConnectorManager(registry=registry)
    manager.set_config_path(config_file)
    manager.set_default_transport(transport)

    created = manager.create_connector(_base_connector_payload(itemsPath="items", fieldMapping={}, cacheTtlSeconds=120))
    cid = created["id"]
    assert config_file.exists()

    # Fresh manager reloads persisted connector metadata
    reloaded_mgr = SupplierConnectorManager(registry=XmlFeedRegistry())
    reloaded_mgr.set_config_path(config_file)
    reloaded_list = reloaded_mgr.list_connectors()
    assert [c["id"] for c in reloaded_list] == [cid]

    # First fetch hits upstream; repeated force=False call serves from TTL cache
    _, cached_1, count_1 = asyncio.run(manager.refresh_connector(cid, force=False))
    assert cached_1 is False
    assert count_1 == 2
    assert call_count == 1
    vk1 = registry.version_key()

    _, cached_2, count_2 = asyncio.run(manager.refresh_connector(cid, force=False))
    assert cached_2 is True
    assert count_2 == 2
    assert call_count == 1
    assert registry.version_key() == vk1

    # Simulate TTL expiration -> re-fetches and bumps registry revision
    stock_a = 0
    manager._states[cid].last_attempt_monotonic = time.monotonic() - 125
    _, cached_3, _ = asyncio.run(manager.refresh_connector(cid, force=False))
    assert cached_3 is False
    assert call_count == 2
    assert registry.version_key() != vk1

    # Also verify #57 OOS high-volume grouping flips on /api/default when API stock changes 5 -> 0
    main_module.supplier_connectors.connector_manager.set_default_transport(transport)
    client = make_authenticated_client()
    stock_a = 5
    api_cid = client.post(
        "/api/connectors",
        json=_base_connector_payload(itemsPath="items", fieldMapping={}, cacheTtlSeconds=300),
    ).json()["connector"]["id"]
    assert client.post(f"/api/connectors/{api_cid}/refresh").status_code == 200
    d1 = {it["itemNo"]: it for it in client.get("/api/default").json()["items"]}
    assert d1["API-OOS-1"]["groupId"] is None

    stock_a = 0
    assert client.post(f"/api/connectors/{api_cid}/refresh").status_code == 200
    d2 = {it["itemNo"]: it for it in client.get("/api/default").json()["items"]}
    assert d2["API-OOS-1"]["groupId"] is not None
    assert d2["API-OOS-1"]["groupId"] == d2["API-OOS-2"]["groupId"]


def test_connector_auth_modes_and_secret_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _mock_public_dns(monkeypatch)
    bearer_secret = "unit-test-bearer-placeholder"
    apikey_secret = "unit-test-apikey-placeholder"
    basic_secret = "unituser:unit-test-basic-placeholder"
    monkeypatch.setenv("SUPPLIER_API_TEST_BEARER", bearer_secret)
    monkeypatch.setenv("SUPPLIER_API_TEST_KEY", apikey_secret)
    monkeypatch.setenv("SUPPLIER_API_TEST_BASIC", basic_secret)

    seen_headers: list[dict[str, str]] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append({k.lower(): v for k, v in request.headers.items()})
        return httpx.Response(200, json=[{"sku": "S1", "description": "Item 1", "price": 10.0, "stockQty": 2}])

    main_module.supplier_connectors.connector_manager.set_default_transport(httpx.MockTransport(ok_handler))
    client = make_authenticated_client()

    # Reject non-prefixed env vars, forbidden header names, and embedded URL credentials
    assert (
        client.post(
            "/api/connectors",
            json=_base_connector_payload(authMode="bearer", authEnvVar="ADMIN_PASSWORD"),
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/connectors",
            json=_base_connector_payload(
                authMode="api_key_header",
                authEnvVar="SUPPLIER_API_TEST_KEY",
                authHeaderName="Cookie",
            ),
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/connectors",
            json=_base_connector_payload(endpointUrl="https://user:pass@api.supplier.example/v1/items"),
        ).status_code
        == 400
    )
    # Reject unknown secret-like fields without echoing them in 422 response
    forbidden_field = client.post(
        "/api/connectors",
        json={**_base_connector_payload(), "apiKey": "must-not-echo-secret"},
    )
    assert forbidden_field.status_code == 422
    assert "must-not-echo-secret" not in forbidden_field.text

    # Bearer, API key header, and Basic auth modes all work and never leak secrets
    c_bearer = client.post(
        "/api/connectors",
        json=_base_connector_payload(
            name="Bearer Conn",
            itemsPath="",
            fieldMapping={},
            authMode="bearer",
            authEnvVar="SUPPLIER_API_TEST_BEARER",
        ),
    ).json()["connector"]
    c_key = client.post(
        "/api/connectors",
        json=_base_connector_payload(
            name="Key Conn",
            itemsPath="",
            fieldMapping={},
            authMode="api_key_header",
            authEnvVar="SUPPLIER_API_TEST_KEY",
            authHeaderName="X-Custom-Supplier-Key",
        ),
    ).json()["connector"]
    c_basic = client.post(
        "/api/connectors",
        json=_base_connector_payload(
            name="Basic Conn",
            itemsPath="",
            fieldMapping={},
            authMode="basic",
            authEnvVar="SUPPLIER_API_TEST_BASIC",
        ),
    ).json()["connector"]

    with caplog.at_level(logging.DEBUG):
        assert client.post(f"/api/connectors/{c_bearer['id']}/refresh").status_code == 200
        assert client.post(f"/api/connectors/{c_key['id']}/refresh").status_code == 200
        assert client.post(f"/api/connectors/{c_basic['id']}/refresh").status_code == 200

    assert seen_headers[0]["authorization"] == f"Bearer {bearer_secret}"
    assert seen_headers[1]["x-custom-supplier-key"] == apikey_secret
    expected_basic = base64.b64encode(basic_secret.encode("utf-8")).decode("ascii")
    assert seen_headers[2]["authorization"] == f"Basic {expected_basic}"

    raw_config = (tmp_path / "supplier_connectors.json").read_text(encoding="utf-8")
    list_text = client.get("/api/connectors").text
    status_text = client.get("/api/xml/status").text
    for secret in (bearer_secret, apikey_secret, basic_secret, "unit-test-basic-placeholder", expected_basic):
        assert secret not in raw_config
        assert secret not in list_text
        assert secret not in status_text
        assert secret not in caplog.text

    # Error sanitizer scrubs secrets and URL query tokens
    scrubbed = sanitize_error_message(
        f"GET https://api.supplier.example/v1?token=secretquery failed with {bearer_secret}",
        (bearer_secret,),
    )
    assert bearer_secret not in scrubbed
    assert "secretquery" not in scrubbed
    assert "[REDACTED]" in scrubbed


@pytest.mark.parametrize(
    "bad_url,resolved_ip",
    [
        ("file:///etc/passwd", None),
        ("ftp://api.supplier.example/items.json", None),
        ("http://127.0.0.1:8000/api/health", "127.0.0.1"),
        ("http://localhost/items", "127.0.0.1"),
        ("http://10.0.0.5/items", "10.0.0.5"),
        ("http://172.16.0.1/items", "172.16.0.1"),
        ("http://192.168.1.10/items", "192.168.1.10"),
        ("http://169.254.169.254/latest/meta-data/", "169.254.169.254"),
    ],
)
def test_connector_ssrf_rejected_at_save_time(
    bad_url: str, resolved_ip: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    if resolved_ip is not None:
        _mock_public_dns(monkeypatch, ip=resolved_ip)
    client = make_authenticated_client()
    res = client.post("/api/connectors", json=_base_connector_payload(endpointUrl=bad_url))
    assert res.status_code == 400, f"Expected 400 for {bad_url}, got {res.status_code}: {res.text}"


def test_connector_ssrf_redirect_rebinding_and_oversized_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_public_dns(monkeypatch, ip="93.184.216.34")
    client = make_authenticated_client()
    created = client.post(
        "/api/connectors",
        json=_base_connector_payload(itemsPath="", fieldMapping={}),
    )
    assert created.status_code == 201
    cid = created.json()["connector"]["id"]

    # Seed valid cache first to verify stale-while-error preservation
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json=[{"sku": "KEEP-1", "description": "Cached Item", "stockQty": 4}])
    )
    main_module.supplier_connectors.connector_manager.set_default_transport(ok_transport)
    assert client.post(f"/api/connectors/{cid}/refresh").status_code == 200

    # Redirect to metadata IP blocked at fetch time -> 400, cached item preserved
    redirect_transport = httpx.MockTransport(
        lambda _req: httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})
    )
    main_module.supplier_connectors.connector_manager.set_default_transport(redirect_transport)
    redir_res = client.post(f"/api/connectors/{cid}/refresh")
    assert redir_res.status_code == 400
    assert any(it["sku"] == "KEEP-1" for it in xml_registry.all_items())

    # DNS rebinding to loopback blocked at fetch time -> 400
    _mock_public_dns(monkeypatch, ip="127.0.0.1")
    main_module.supplier_connectors.connector_manager.set_default_transport(ok_transport)
    rebind_res = client.post(f"/api/connectors/{cid}/refresh")
    assert rebind_res.status_code == 400

    # Oversized payload rejected with 413
    _mock_public_dns(monkeypatch, ip="93.184.216.34")
    monkeypatch.setenv("SUPPLIER_CONNECTOR_MAX_BYTES", "1024")
    big_transport = httpx.MockTransport(lambda _req: httpx.Response(200, content=b"[" + b'{"sku":"X"},' * 300 + b"{}]"))
    main_module.supplier_connectors.connector_manager.set_default_transport(big_transport)
    big_res = client.post(f"/api/connectors/{cid}/refresh")
    assert big_res.status_code == 413
    assert any(it["sku"] == "KEEP-1" for it in xml_registry.all_items())


def test_connector_fault_tolerance_numeric_guards_and_nonblocking_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _mock_public_dns(monkeypatch)
    (tmp_path / "STOCKLEVELINFO.TXT").write_bytes(_sample_stock_csv())
    client = make_authenticated_client()

    cid = client.post(
        "/api/connectors",
        json=_base_connector_payload(itemsPath="items", fieldMapping={}),
    ).json()["connector"]["id"]

    # Upstream 500, timeout, and invalid JSON return 502 without 500-ing /api/default
    for transport in (
        httpx.MockTransport(lambda _req: httpx.Response(500, text="internal boom")),
        httpx.MockTransport(lambda _req: (_ for _ in ()).throw(httpx.ReadTimeout("timed out"))),
        httpx.MockTransport(lambda _req: httpx.Response(200, text="{not valid json")),
    ):
        main_module.supplier_connectors.connector_manager.set_default_transport(transport)
        rf = client.post(f"/api/connectors/{cid}/refresh")
        assert rf.status_code == 502
        default_res = client.get("/api/default")
        assert default_res.status_code == 200

    # Non-finite prices (NaN, Infinity) and giant integer (10**400) normalize safely to None
    raw_json = (
        '{"items": ['
        '{"sku": "NAN-1", "description": "NaN Price Item", "price": NaN, "stockQty": 2},'
        '{"sku": "INF-1", "description": "Inf Price Item", "price": Infinity, "stockQty": 3},'
        f'{{"sku": "BIG-1", "description": "Overflow Price Item", "price": {10**400}, "stockQty": 4}}'
        "]}"
    ).encode("utf-8")
    items = parse_rest_json_payload(raw_json, supplier_name="RestSup", items_path="items")
    assert len(items) == 3
    for item in items:
        assert item["price"] is None

    # Verify strict JSON serialization over /api/default succeeds with those items
    main_module.supplier_connectors.connector_manager.set_default_transport(
        httpx.MockTransport(lambda _req: httpx.Response(200, content=raw_json))
    )
    ok_rf = client.post(f"/api/connectors/{cid}/refresh")
    assert ok_rf.status_code == 200
    default_after = client.get("/api/default")
    assert default_after.status_code == 200
    json.loads(default_after.text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))

    # Slow upstream does NOT block GET /api/default
    started = threading.Event()
    release = threading.Event()

    async def slow_handler(_request: httpx.Request) -> httpx.Response:
        started.set()
        release.wait(timeout=2.0)
        return httpx.Response(200, json={"items": []})

    main_module.supplier_connectors.connector_manager.set_default_transport(httpx.MockTransport(slow_handler))
    main_module.supplier_connectors.connector_manager._states[cid].last_attempt_monotonic = None
    t0 = time.monotonic()
    nonblocking = client.get("/api/default")
    elapsed = time.monotonic() - t0
    assert nonblocking.status_code == 200
    assert elapsed < 1.0
    release.set()

    # Unit check: disabled connector refresh raises ConnectorConfigError and invalid JSON raises ConnectorUpstreamError
    cfg = SupplierConnectorConfig.from_storage_dict({**_base_connector_payload(), "id": "conn_unit01"})
    bad_conn = RestJsonSupplierConnector(
        cfg,
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json={"wrong": "shape"})),
    )
    with pytest.raises(ConnectorUpstreamError):
        asyncio.run(bad_conn.fetch_items())

    client.put(f"/api/connectors/{cid}", json=_base_connector_payload(enabled=False))
    disabled_rf = client.post(f"/api/connectors/{cid}/refresh")
    assert disabled_rf.status_code == 400
    assert isinstance(ConnectorConfigError("x"), ValueError)


def test_connector_crud_auth_and_csrf(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_public_dns(monkeypatch)
    no_csrf = make_authenticated_client(with_csrf=False)
    payload = _base_connector_payload()
    assert no_csrf.post("/api/connectors", json=payload).status_code == 403
    assert no_csrf.put("/api/connectors/conn_abc123", json=payload).status_code == 403
    assert no_csrf.delete("/api/connectors/conn_abc123").status_code == 403
    assert no_csrf.post("/api/connectors/conn_abc123/refresh").status_code == 403

    # Unauthenticated returns 401
    from fastapi.testclient import TestClient

    unauth = TestClient(main_module.app)
    assert unauth.get("/api/connectors").status_code == 401
    assert unauth.post("/api/connectors", json=payload).status_code == 401
    assert unauth.put("/api/connectors/conn_abc123", json=payload).status_code == 401
    assert unauth.delete("/api/connectors/conn_abc123").status_code == 401
    assert unauth.post("/api/connectors/conn_abc123/refresh").status_code == 401

    # Full CRUD lifecycle with valid auth + CSRF
    client = make_authenticated_client()
    assert client.get("/api/connectors").json()["connectors"] == []
    assert client.delete("/api/connectors/conn_missing").status_code == 404
    assert client.delete("/api/connectors/BAD!ID").status_code == 400
    assert client.delete("/api/connectors/..bad").status_code == 400
    assert client.delete("/api/connectors/..%2Fbad").status_code in (400, 404, 405)

    created = client.post("/api/connectors", json=payload)
    assert created.status_code == 201
    cid = created.json()["connector"]["id"]

    updated = client.put(f"/api/connectors/{cid}", json={**payload, "name": "Updated API"})
    assert updated.status_code == 200
    assert updated.json()["connector"]["name"] == "Updated API"

    deleted = client.delete(f"/api/connectors/{cid}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get("/api/connectors").json()["connectors"] == []


def test_redirect_strips_auth_headers_blocks_downgrade_and_rejects_userinfo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.security import UnsafeRemoteUrlError, fetch_public_url_bytes

    _mock_public_dns(monkeypatch, ip="93.184.216.34")
    bearer_secret = "unit-redirect-bearer-placeholder"
    apikey_secret = "unit-redirect-apikey-placeholder"

    # 1) Cross-origin redirect drops Authorization & custom API key headers while preserving Accept
    seen_requests: list[tuple[str, dict[str, str]]] = []

    def cross_origin_handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((str(request.url), {k.lower(): v for k, v in request.headers.items()}))
        if request.url.host == "api.supplier.example":
            return httpx.Response(302, headers={"Location": "https://cdn.other-public.example/items.json"})
        return httpx.Response(200, json=[{"sku": "OK-1", "description": "Redirected Item"}])

    res = asyncio.run(
        fetch_public_url_bytes(
            "https://api.supplier.example/v1/items",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {bearer_secret}",
                "X-Custom-Supplier-Key": apikey_secret,
            },
            transport=httpx.MockTransport(cross_origin_handler),
        )
    )
    assert res.status_code == 200
    assert len(seen_requests) == 2
    assert seen_requests[0][1]["authorization"] == f"Bearer {bearer_secret}"
    assert seen_requests[0][1]["x-custom-supplier-key"] == apikey_secret
    assert "authorization" not in seen_requests[1][1]
    assert "x-custom-supplier-key" not in seen_requests[1][1]
    assert seen_requests[1][1]["accept"] == "application/json"

    # 2) https:// -> http:// downgrade redirect with auth headers is refused without contacting http://
    downgrade_hits: list[str] = []

    def downgrade_handler(request: httpx.Request) -> httpx.Response:
        downgrade_hits.append(str(request.url))
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"Location": "http://api.supplier.example/v1/items"})
        return httpx.Response(200, json=[])

    with pytest.raises(UnsafeRemoteUrlError):
        asyncio.run(
            fetch_public_url_bytes(
                "https://api.supplier.example/v1/items",
                headers={"Authorization": f"Bearer {bearer_secret}"},
                transport=httpx.MockTransport(downgrade_handler),
            )
        )
    assert downgrade_hits == ["https://api.supplier.example/v1/items"]

    # 3) Redirect target containing embedded user:pass@host is rejected without following
    userinfo_hits: list[str] = []

    def userinfo_handler(request: httpx.Request) -> httpx.Response:
        userinfo_hits.append(str(request.url))
        return httpx.Response(
            302,
            headers={"Location": "https://user:embed-pass-placeholder@api.supplier.example/v1/items"},
        )

    with pytest.raises(UnsafeRemoteUrlError):
        asyncio.run(
            fetch_public_url_bytes(
                "https://api.supplier.example/v1/items",
                headers={"X-API-Key": apikey_secret},
                transport=httpx.MockTransport(userinfo_handler),
            )
        )
    assert userinfo_hits == ["https://api.supplier.example/v1/items"]


def test_fetch_error_logs_strip_query_strings_and_userinfo(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.security import RemoteFetchError, fetch_public_url_bytes

    _mock_public_dns(monkeypatch, ip="93.184.216.34")
    query_secret = "query-secret-placeholder"
    frag_secret = "frag-secret-placeholder"
    target_url = f"https://api.supplier.example/v1/items?api_key={query_secret}#{frag_secret}"

    def _raise_timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(f"timeout reaching {target_url}")

    def _raise_connect(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed reaching {target_url}")

    with caplog.at_level(logging.DEBUG):
        for transport in (
            httpx.MockTransport(lambda _req: httpx.Response(500, text="boom")),
            httpx.MockTransport(_raise_timeout),
            httpx.MockTransport(_raise_connect),
        ):
            with pytest.raises(RemoteFetchError):
                asyncio.run(fetch_public_url_bytes(target_url, transport=transport))

    app_logs = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("app."))
    assert query_secret not in app_logs
    assert frag_secret not in app_logs
    assert "?api_key=" not in app_logs
    assert "api.supplier.example/v1/items" in app_logs


def test_regex_rejects_trailing_newlines_and_control_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.supplier_connectors import (
        AUTH_ENV_VAR_RE,
        CONNECTOR_ID_RE,
        DOT_PATH_SEGMENT_RE,
        HEADER_NAME_RE,
        build_auth_headers,
    )

    assert CONNECTOR_ID_RE.match("conn_ok\n") is None
    assert AUTH_ENV_VAR_RE.match("SUPPLIER_API_OK\n") is None
    assert HEADER_NAME_RE.match("X-API-Key\n") is None
    assert DOT_PATH_SEGMENT_RE.match("items\n") is None

    for bad_secret in ("bad\x0bvalue", "bad\x7fvalue", "bad\r\nvalue"):
        monkeypatch.setenv("SUPPLIER_API_CTRL_TEST", bad_secret)
        cfg = SupplierConnectorConfig.from_storage_dict(
            {
                **_base_connector_payload(authMode="bearer", authEnvVar="SUPPLIER_API_CTRL_TEST"),
                "id": "conn_ctrl01",
            }
        )
        with pytest.raises(ConnectorConfigError):
            build_auth_headers(cfg)


def test_connector_mutations_clear_supplier_match_index(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.description_matcher as desc_matcher

    _mock_public_dns(monkeypatch)
    (tmp_path / "STOCKLEVELINFO.TXT").write_bytes(_sample_stock_csv())
    clear_calls = 0
    orig_invalidate = desc_matcher.invalidate_supplier_index_cache

    def _spy_invalidate() -> None:
        nonlocal clear_calls
        clear_calls += 1
        orig_invalidate()

    monkeypatch.setattr(main_module, "invalidate_supplier_index_cache", _spy_invalidate)
    main_module.supplier_connectors.connector_manager.set_default_transport(
        httpx.MockTransport(
            lambda _req: httpx.Response(
                200, json={"items": [{"sku": "API-EXACT-1", "description": "SSD", "stockQty": 2}]}
            )
        )
    )

    client = make_authenticated_client()
    cid = client.post("/api/connectors", json=_base_connector_payload(itemsPath="items", fieldMapping={})).json()[
        "connector"
    ]["id"]

    # Refresh clears supplier match index
    before = clear_calls
    assert client.post(f"/api/connectors/{cid}/refresh").status_code == 200
    assert clear_calls > before

    # Update invalidating endpoint clears supplier match index
    before = clear_calls
    assert (
        client.put(
            f"/api/connectors/{cid}",
            json=_base_connector_payload(
                itemsPath="items",
                fieldMapping={},
                endpointUrl="https://api.supplier.example/v2/products",
            ),
        ).status_code
        == 200
    )
    assert clear_calls > before

    # Delete clears supplier match index
    before = clear_calls
    assert client.delete(f"/api/connectors/{cid}").status_code == 200
    assert clear_calls > before


def test_delete_disabled_empty_connector_does_not_bump_dataset_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_public_dns(monkeypatch)
    client = make_authenticated_client()

    # Create a disabled connector with zero cached items
    create_disabled = client.post(
        "/api/connectors",
        json=_base_connector_payload(name="Disabled Empty", enabled=False),
    )
    assert create_disabled.status_code == 201
    disabled_id = create_disabled.json()["connector"]["id"]

    epoch_before = session_store.current_epoch()
    del_disabled = client.delete(f"/api/connectors/{disabled_id}")
    assert del_disabled.status_code == 200
    assert del_disabled.json()["deleted"] is True
    assert del_disabled.json()["datasetEpoch"] == epoch_before
    assert session_store.current_epoch() == epoch_before

    # Deleting an enabled connector still bumps datasetEpoch
    create_enabled = client.post(
        "/api/connectors",
        json=_base_connector_payload(name="Enabled Empty", enabled=True),
    )
    assert create_enabled.status_code == 201
    enabled_id = create_enabled.json()["connector"]["id"]

    del_enabled = client.delete(f"/api/connectors/{enabled_id}")
    assert del_enabled.status_code == 200
    assert del_enabled.json()["deleted"] is True
    assert del_enabled.json()["datasetEpoch"] == epoch_before + 1
    assert session_store.current_epoch() == epoch_before + 1
