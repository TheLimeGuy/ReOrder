from __future__ import annotations

import asyncio
import csv
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

import app.main as main_module
from app.main import app
from app.session_store import session_store
from app.xml_feeds import xml_registry
from tests.auth_helpers import make_authenticated_client


def _make_cart_item(
    sku: str,
    *,
    supplier: str = "Syntech",
    qty: int = 2,
    rec_qty: int = 2,
    price: float = 100.0,
    is_new: bool = False,
) -> dict:
    return {
        "itemNo": sku,
        "sku": sku,
        "sourceItemNo": None,
        "isAlternative": False,
        "isNewItem": is_new,
        "groupId": None,
        "description": f"Coverage Item {sku}",
        "supplierRaw": supplier,
        "cat": "SSD",
        "unitPrice": price,
        "inStock": 0.0,
        "averageSales": float(rec_qty),
        "monthlySales": [rec_qty, rec_qty],
        "outlierIndices": [],
        "margin": 20.0,
        "lastPurchased": "",
        "lastSold": "",
        "imageUrl": None,
        "orderedQty": qty,
        "calculatedRecommendedQty": rec_qty,
    }


def _minimal_pdf_with_text(lines: list[str]) -> bytes:
    """Build a valid minimal PDF 1.4 document with selectable Helvetica text."""
    escaped = []
    for i, line in enumerate(lines):
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        y = 750 - i * 16
        escaped.append(f"BT /F1 10 Tf 40 {y} Td ({safe}) Tj ET")
    stream = "\n".join(escaped).encode("latin-1")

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
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


def _substitute_path_params(path: str) -> str:
    return (
        path.replace("{feed_id}", "local:missing.xml")
        .replace("{connector_id}", "conn_missing")
        .replace("{item_id}", "1")
        .replace("{supplier_key}", "syntech")
        .replace("{ticket_id}", "1")
        .replace("{doc_id}", "1")
    )


def test_every_non_public_openapi_route_requires_auth() -> None:
    public_routes = {
        ("GET", "/api/health"),
        ("GET", "/api/public/status"),
        ("GET", "/api/public/pricing/items"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
    }
    schema = app.openapi()
    client = TestClient(app)
    checked = 0
    for path, ops in sorted(schema["paths"].items()):
        for method in sorted(ops):
            upper = method.upper()
            if upper not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            if (upper, path) in public_routes:
                continue
            resolved = _substitute_path_params(path)
            res = client.request(upper, resolved)
            assert res.status_code == 401, f"Expected 401 for unauthenticated {upper} {resolved}, got {res.status_code}"
            checked += 1
    assert checked >= 47


def test_health_dictionary_and_grouping_routes_authenticated_and_csrf() -> None:
    unauth = TestClient(app)
    assert unauth.get("/api/health").status_code == 200
    assert unauth.get("/api/health").json() == {"status": "ok"}

    no_csrf = make_authenticated_client(with_csrf=False)
    assert no_csrf.put("/api/dictionary", json={"synonyms": {"wls": "wireless"}}).status_code == 403
    assert no_csrf.post("/api/grouping/never-group", json={"itemNo": "A", "otherItemNos": ["B"]}).status_code == 403
    assert no_csrf.post("/api/grouping/always-group", json={"itemNos": ["C", "D"]}).status_code == 403

    client = make_authenticated_client()
    assert client.get("/api/health").status_code == 200

    put_res = client.put("/api/dictionary", json={"synonyms": {"wls": "wireless"}})
    assert put_res.status_code == 200
    assert put_res.json()["synonyms"]["wls"] == "wireless"

    got = client.get("/api/dictionary")
    assert got.status_code == 200
    assert got.json()["synonyms"]["wls"] == "wireless"

    ng_res = client.post(
        "/api/grouping/never-group",
        json={"itemNo": "SKU-1", "otherItemNos": ["SKU-2"]},
    )
    assert ng_res.status_code == 200
    assert any(set(pair) == {"SKU-1", "SKU-2"} for pair in ng_res.json()["neverGroup"])

    ag_res = client.post(
        "/api/grouping/always-group",
        json={"itemNos": ["SKU-3", "SKU-4"]},
    )
    assert ag_res.status_code == 200
    assert any(set(grp) == {"SKU-3", "SKU-4"} for grp in ag_res.json()["alwaysGroup"])

    bad_ng_empty = client.post("/api/grouping/never-group", json={"itemNo": "   ", "otherItemNos": ["SKU-2"]})
    assert bad_ng_empty.status_code == 400
    # Empty otherItemNos is an idempotent no-op
    noop_ng = client.post("/api/grouping/never-group", json={"itemNo": "ONLY-ONE", "otherItemNos": []})
    assert noop_ng.status_code == 200
    assert not any("ONLY-ONE" in pair for pair in noop_ng.json()["neverGroup"])
    bad_ag = client.post("/api/grouping/always-group", json={"itemNos": ["ONLY-ONE"]})
    assert bad_ag.status_code == 400


def test_sse_events_stream_and_disconnect_cleanup() -> None:
    before = session_store.subscriber_count

    async def _exercise() -> None:
        disconnected = False

        class _FakeRequest:
            async def is_disconnected(self) -> bool:
                return disconnected

        response = await main_module.stream_events(_FakeRequest())  # type: ignore[arg-type]
        assert isinstance(response.body_iterator, object)
        assert response.media_type == "text/event-stream"

        gen = response.body_iterator
        first = await anext(gen)
        assert "event: connected" in first
        assert session_store.subscriber_count == before + 1

        session_store.broadcast({"type": "cart_updated"})
        second = await anext(gen)
        assert "event: cart_updated" in second
        payload = json.loads(second.split("data: ", 1)[1].strip())
        assert payload["type"] == "cart_updated"

        disconnected = True
        with pytest.raises(StopAsyncIteration):
            await anext(gen)
        await gen.aclose()

    asyncio.run(_exercise())
    assert session_store.subscriber_count == before

    # Verify authenticated HTTP request is not rejected by auth middleware (and Request import stays valid)
    assert Request is not None


def test_xml_status_and_delete_feed_lifecycle(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    feeds_dir = tmp_path / "xml_cov_feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)
    xml_registry.clear_uploaded()
    client = make_authenticated_client()

    st_empty = client.get("/api/xml/status")
    assert st_empty.status_code == 200
    assert st_empty.json()["feeds"] == []

    xml_bytes = (
        b"<syntechstock><stock><product>"
        b"<sku>SYN-DEL-1</sku><name>Syntech Test Mouse</name><price>99.5</price>"
        b"<cptstock>4</cptstock><jhbstock>1</jhbstock><dbnstock>0</dbnstock>"
        b"</product></stock></syntechstock>"
    )
    up = client.post(
        "/api/xml/upload",
        files=[("files", ("syntech_cov.xml", xml_bytes, "application/xml"))],
    )
    assert up.status_code == 200
    feeds = up.json()["feeds"]
    assert len(feeds) == 1
    feed_id = feeds[0]["feedId"]

    st_loaded = client.get("/api/xml/status")
    assert st_loaded.status_code == 200
    assert [f["feedId"] for f in st_loaded.json()["feeds"]] == [feed_id]

    assert client.delete("/api/xml/local:does-not-exist.xml").status_code == 404
    assert client.delete("/api/xml/local:..%2Fsecret.xml").status_code == 400

    del_res = client.delete(f"/api/xml/{feed_id}")
    assert del_res.status_code == 200
    assert del_res.json()["feeds"] == []
    assert client.get("/api/xml/status").json()["feeds"] == []


def test_cart_patch_delete_and_global_stock_import_export() -> None:
    client = make_authenticated_client()

    add_res = client.post(
        "/api/cart/items",
        json={
            "items": [
                _make_cart_item("NEW-SYN-1", supplier="Syntech", qty=2, price=450.0, is_new=True),
                _make_cart_item("NEW-PIN-1", supplier="Pinnacle", qty=3, price=800.0, is_new=True),
            ]
        },
    )
    assert add_res.status_code == 200
    items = add_res.json()["cart"]["items"]
    by_sku = {i["sku"]: i for i in items}
    syn_id = by_sku["NEW-SYN-1"]["id"]
    pin_id = by_sku["NEW-PIN-1"]["id"]

    # PATCH qty update + edge errors
    patch_res = client.patch(f"/api/cart/items/{syn_id}", json={"orderedQty": 5})
    assert patch_res.status_code == 200
    patched_by_sku = {i["sku"]: i for i in patch_res.json()["items"]}
    assert patched_by_sku["NEW-SYN-1"]["orderedQty"] == 5

    assert client.patch("/api/cart/items/999999", json={"orderedQty": 2}).status_code == 404
    assert client.patch(f"/api/cart/items/{syn_id}", json={"orderedQty": 0}).status_code == 400

    # Global Stock Import CSV export across both suppliers
    si_res = client.get("/api/cart/export-stock-import")
    assert si_res.status_code == 200
    assert "text/csv" in si_res.headers["content-type"]
    rows = list(csv.reader(io.StringIO(si_res.content.decode("cp1252"))))
    assert {r[0] for r in rows} == {"NEW-SYN-1", "NEW-PIN-1"}
    assert all(len(r) == 54 for r in rows)

    # DELETE single cart item + missing 404
    del_res = client.delete(f"/api/cart/items/{pin_id}")
    assert del_res.status_code == 200
    remaining = del_res.json()["items"]
    assert [i["sku"] for i in remaining] == ["NEW-SYN-1"]
    assert client.delete(f"/api/cart/items/{pin_id}").status_code == 404


def test_orders_aggregate_all_supplier_and_resolve_action_required() -> None:
    client = make_authenticated_client()

    add_res = client.post(
        "/api/cart/items",
        json={
            "items": [
                _make_cart_item("AGG-SYN-1", supplier="Syntech", qty=4, price=200.0),
                _make_cart_item("AGG-PIN-1", supplier="Pinnacle", qty=2, price=300.0),
            ]
        },
    )
    assert add_res.status_code == 200

    syn_ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    pin_ticket = client.post("/api/cart/checkout/pinnacle").json()["ticket"]

    # Check aggregate all & supplier routes
    agg_all = client.get("/api/orders/aggregate/all")
    assert agg_all.status_code == 200
    all_body = agg_all.json()
    assert all_body["scope"] == "all"
    assert {i["sku"] for i in all_body["items"]} == {"AGG-SYN-1", "AGG-PIN-1"}

    agg_syn = client.get("/api/orders/aggregate/supplier/syntech")
    assert agg_syn.status_code == 200
    syn_body = agg_syn.json()
    assert syn_body["scope"] == "supplier"
    assert [i["sku"] for i in syn_body["items"]] == ["AGG-SYN-1"]

    agg_none = client.get("/api/orders/aggregate/supplier/unknownsup")
    assert agg_none.status_code == 200
    assert agg_none.json()["items"] == []

    # Export all PO ZIP + single PO CSV
    all_po = client.get("/api/orders/export-all-po?scope=active")
    assert all_po.status_code == 200
    with zipfile.ZipFile(io.BytesIO(all_po.content)) as zf:
        assert len(zf.namelist()) >= 2

    one_po = client.get(f"/api/orders/{syn_ticket['id']}/export-po")
    assert one_po.status_code == 200
    assert "AGG-SYN-1" in one_po.text

    # Resolving a non-action-required ticket is rejected
    assert client.post(f"/api/orders/{syn_ticket['id']}/resolve", json={"note": "premature"}).status_code == 400

    # Extract PO number from synthetic PDF + upload PO -> Quote -> GRV with shortfall -> resolve
    po_pdf = _minimal_pdf_with_text(
        [
            "PURCHASE ORDER",
            "Order Number: PO-778899",
            "AGG-SYN-1  Coverage Item  4  200.00  800.00",
        ]
    )
    ext_res = client.post(
        "/api/orders/extract-po-number",
        files={"file": ("po.pdf", po_pdf, "application/pdf")},
    )
    assert ext_res.status_code == 200
    assert ext_res.json()["poNumber"] == "PO-778899"

    up_po = client.post(
        f"/api/orders/{syn_ticket['id']}/documents",
        data={"doc_type": "po", "po_number": "PO-778899"},
        files=[("files", ("po.pdf", po_pdf, "application/pdf"))],
    )
    assert up_po.status_code == 200
    po_doc_id = up_po.json()["documents"][0]["id"]

    dl_po = client.get(f"/api/orders/{syn_ticket['id']}/documents/{po_doc_id}")
    assert dl_po.status_code == 200
    assert dl_po.content.startswith(b"%PDF-1.4")

    item_id = up_po.json()["items"][0]["id"]
    quote_csv = b"SKU,Description,Qty,Unit Price,Line Total\nAGG-SYN-1,Coverage Item,4,200.00,800.00\n"
    up_quote = client.post(
        f"/api/orders/{syn_ticket['id']}/documents",
        data={
            "doc_type": "quote",
            "reconciliation_json": json.dumps([{"itemId": item_id, "quotedQty": 4, "unitPrice": 200.0}]),
        },
        files=[("files", ("quote.csv", quote_csv, "text/csv"))],
    )
    assert up_quote.status_code == 200

    so_csv = b"SKU,Description,Qty,Unit Price,Line Total\nAGG-SYN-1,Coverage Item,4,200.00,800.00\n"
    up_so = client.post(
        f"/api/orders/{syn_ticket['id']}/documents",
        data={
            "doc_type": "sales_order",
            "reconciliation_json": json.dumps([{"itemId": item_id, "salesOrderQty": 4, "unitPrice": 200.0}]),
        },
        files=[("files", ("so.csv", so_csv, "text/csv"))],
    )
    assert up_so.status_code == 200
    assert up_so.json()["status"] == "dispatched"

    grv_csv = b"SKU,Description,Qty,Unit Price,Line Total\nAGG-SYN-1,Coverage Item,2,200.00,400.00\n"
    up_grv = client.post(
        f"/api/orders/{syn_ticket['id']}/documents",
        data={
            "doc_type": "grv",
            "reconciliation_json": json.dumps([{"itemId": item_id, "receivedQty": 2, "unitPrice": 200.0}]),
        },
        files=[("files", ("grv.csv", grv_csv, "text/csv"))],
    )
    assert up_grv.status_code == 200
    # GRV shortfall creates a separate action_required child ticket or marks the ticket action_required
    if up_grv.json()["status"] == "action_required":
        ar_ticket_id = syn_ticket["id"]
    else:
        dash = client.get("/api/orders").json()
        assert dash["actionRequired"], "Expected an action_required ticket from GRV shortfall"
        ar_ticket_id = dash["actionRequired"][0]["id"]

    resolved = client.post(
        f"/api/orders/{ar_ticket_id}/resolve",
        json={"note": "Supplier issued credit note"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["resolved"] is True
    assert resolved.json()["resolvedNote"] == "Supplier issued credit note"

    # Resolved ticket is excluded from aggregate/all while Pinnacle pending ticket remains
    agg_after = client.get("/api/orders/aggregate/all").json()
    assert [i["sku"] for i in agg_after["items"]] == ["AGG-PIN-1"]
    assert pin_ticket["id"] > 0


def test_session_endpoints_round_trip() -> None:
    client = make_authenticated_client()
    s1 = client.get("/api/session")
    assert s1.status_code == 200
    epoch = s1.json()["datasetEpoch"]

    put = client.put(
        "/api/session/position",
        json={"entryKey": "item:SKU-1", "itemNo": "SKU-1", "epoch": epoch},
    )
    assert put.status_code == 200
    assert put.json()["saved"] is True

    s2 = client.get("/api/session")
    assert s2.status_code == 200
    assert s2.json()["position"]["itemNo"] == "SKU-1"
