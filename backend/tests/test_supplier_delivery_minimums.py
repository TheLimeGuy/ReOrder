from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.db as db_module
from app.main import app
from app.reorder import _normalize_supplier_for_export
from app.session_store import session_store
from app.supplier_settings import validate_and_normalize_supplier_key
from tests.auth_helpers import make_authenticated_client


def test_delivery_minimums_require_auth_and_csrf() -> None:
    unauth = TestClient(app)
    assert unauth.get("/api/suppliers/delivery-minimums").status_code == 401
    assert unauth.put("/api/suppliers/delivery-minimums/acme", json={"freeDeliveryMin": 1500}).status_code == 401
    assert unauth.delete("/api/suppliers/delivery-minimums/acme").status_code == 401

    no_csrf = make_authenticated_client(with_csrf=False)
    assert no_csrf.put("/api/suppliers/delivery-minimums/acme", json={"freeDeliveryMin": 1500}).status_code == 403
    assert no_csrf.delete("/api/suppliers/delivery-minimums/acme").status_code == 403


def test_delivery_minimums_crud_normalization_and_persistence(tmp_path: Path) -> None:
    db_path = tmp_path / "persist_delivery.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    docs_dir = tmp_path / "persist_docs"
    db_module.configure_database(db_url, documents_dir=docs_dir)

    client = make_authenticated_client()

    initial = client.get("/api/suppliers/delivery-minimums")
    assert initial.status_code == 200
    assert initial.json() == {"minimums": {}}

    # Save with raw supplier name containing suffixes
    put1 = client.put(
        "/api/suppliers/delivery-minimums/Acme%20(Pty)%20Ltd",
        json={"freeDeliveryMin": 2500.556},
    )
    assert put1.status_code == 200
    body1 = put1.json()
    assert body1["supplierKey"] == "acme"
    assert body1["setting"]["supplierDisplay"] == "Acme"
    assert body1["setting"]["freeDeliveryMin"] == 2500.56
    assert "acme" in body1["minimums"]

    # Update via variant name matching the same normalized key
    put2 = client.put(
        "/api/suppliers/delivery-minimums/ACME%20DISTRIBUTION",
        json={"freeDeliveryMin": 3000},
    )
    assert put2.status_code == 200
    assert put2.json()["supplierKey"] == "acme"
    assert put2.json()["setting"]["freeDeliveryMin"] == 3000.0
    assert put2.json()["setting"]["supplierDisplay"] == "Acme"
    assert list(put2.json()["minimums"].keys()) == ["acme"]

    # Save a second supplier with custom display name and preserve it on subsequent update
    put_meridian = client.put(
        "/api/suppliers/delivery-minimums/meridian",
        json={"freeDeliveryMin": 1200, "supplierDisplay": "Meridian SA"},
    )
    assert put_meridian.status_code == 200
    assert put_meridian.json()["setting"]["supplierDisplay"] == "Meridian SA"

    put_meridian_2 = client.put(
        "/api/suppliers/delivery-minimums/Meridian%20(Pty)%20Ltd.",
        json={"freeDeliveryMin": 1800},
    )
    assert put_meridian_2.status_code == 200
    assert put_meridian_2.json()["setting"]["supplierDisplay"] == "Meridian SA"
    assert put_meridian_2.json()["setting"]["freeDeliveryMin"] == 1800.0

    # Zero minimum is allowed (explicitly configured as 0.0)
    put_zero = client.put(
        "/api/suppliers/delivery-minimums/Northstar%20Micro",
        json={"freeDeliveryMin": 0},
    )
    assert put_zero.status_code == 200
    assert put_zero.json()["supplierKey"] == "northstar"
    assert put_zero.json()["setting"]["freeDeliveryMin"] == 0.0

    # Reload SQLAlchemy engine against the same SQLite file to verify persistence
    db_module.configure_database(db_url, documents_dir=docs_dir)
    reloaded = client.get("/api/suppliers/delivery-minimums")
    assert reloaded.status_code == 200
    minimums = reloaded.json()["minimums"]
    assert minimums["acme"]["freeDeliveryMin"] == 3000.0
    assert minimums["meridian"]["freeDeliveryMin"] == 1800.0
    assert minimums["meridian"]["supplierDisplay"] == "Meridian SA"
    assert minimums["northstar"]["freeDeliveryMin"] == 0.0

    # Clear via null
    clear_res = client.put(
        "/api/suppliers/delivery-minimums/Northstar%20Africa",
        json={"freeDeliveryMin": None},
    )
    assert clear_res.status_code == 200
    assert clear_res.json()["setting"] is None
    assert "northstar" not in clear_res.json()["minimums"]

    # Delete via DELETE endpoint (and verify idempotency)
    del_res = client.delete("/api/suppliers/delivery-minimums/Meridian%20Distribution")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert del_res.json()["supplierKey"] == "meridian"
    assert "meridian" not in del_res.json()["minimums"]

    del_again = client.delete("/api/suppliers/delivery-minimums/meridian")
    assert del_again.status_code == 200
    assert del_again.json()["deleted"] is False


@pytest.mark.parametrize(
    "raw_body",
    [
        b'{"freeDeliveryMin": -1}',
        b'{"freeDeliveryMin": -0.01}',
        b'{"freeDeliveryMin": "abc"}',
        b'{"freeDeliveryMin": "100"}',
        b'{"freeDeliveryMin": true}',
        b'{"freeDeliveryMin": []}',
        b'{"freeDeliveryMin": {}}',
        b'{"freeDeliveryMin": 1000000000}',
        b"{}",
        b'{"freeDeliveryMin": 100, "extraField": 1}',
        b"[]",
    ],
)
def test_delivery_minimums_reject_invalid_values(raw_body: bytes) -> None:
    client = make_authenticated_client()
    res = client.put(
        "/api/suppliers/delivery-minimums/acme",
        content=raw_body,
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 422


@pytest.mark.parametrize(
    "raw_body",
    [
        b'{"freeDeliveryMin": NaN}',
        b'{"freeDeliveryMin": Infinity}',
        b'{"freeDeliveryMin": -Infinity}',
        b"",
        b"{not-json",
    ],
)
def test_delivery_minimums_reject_nonfinite_and_malformed_json(raw_body: bytes) -> None:
    client = make_authenticated_client()
    res = client.put(
        "/api/suppliers/delivery-minimums/acme",
        content=raw_body,
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 400


@pytest.mark.parametrize(
    "bad_supplier",
    ["%20", "%20%20%20", "%E2%80%94", "---", "!!!"],
)
def test_delivery_minimums_reject_empty_or_punctuation_supplier(bad_supplier: str) -> None:
    client = make_authenticated_client()
    put_res = client.put(
        f"/api/suppliers/delivery-minimums/{bad_supplier}",
        json={"freeDeliveryMin": 500},
    )
    assert put_res.status_code == 400

    del_res = client.delete(f"/api/suppliers/delivery-minimums/{bad_supplier}")
    assert del_res.status_code == 400


def test_supplier_key_matches_checkout_cart_grouping() -> None:
    client = make_authenticated_client()
    samples = [
        "Acme (Pty) Ltd",
        "ACME DISTRIBUTION",
        "Northstar Micro",
        "Apex Africa CC",
        "Meridian Limited",
        "Tech Africa Micro",
    ]
    for raw in samples:
        assert validate_and_normalize_supplier_key(raw) == _normalize_supplier_for_export(raw)

    # Confirm cart grouping produces the same supplierKey
    add_res = client.post(
        "/api/cart/items",
        json={
            "items": [
                {
                    "itemNo": "ACM-1",
                    "sku": "ACM-1",
                    "description": "Acme SSD",
                    "supplierRaw": "Acme (Pty) Ltd.",
                    "cat": "SSD",
                    "unitPrice": 500.0,
                    "inStock": 0,
                    "averageSales": 4,
                    "monthlySales": [4, 4],
                    "outlierIndices": [],
                    "margin": 20,
                    "lastPurchased": "",
                    "lastSold": "",
                    "orderedQty": 2,
                    "calculatedRecommendedQty": 4,
                }
            ]
        },
    )
    assert add_res.status_code == 200
    cart_key = add_res.json()["cart"]["suppliers"][0]["supplierKey"]

    put_res = client.put(
        "/api/suppliers/delivery-minimums/ACME%20DISTRIBUTION",
        json={"freeDeliveryMin": 2500},
    )
    assert put_res.status_code == 200
    assert put_res.json()["supplierKey"] == cart_key


def test_delivery_minimum_mutations_broadcast_sse_event() -> None:
    client = make_authenticated_client()

    async def _exercise() -> list[str]:
        q = session_store.subscribe()
        try:
            put_res = client.put(
                "/api/suppliers/delivery-minimums/acme",
                json={"freeDeliveryMin": 1500},
            )
            assert put_res.status_code == 200
            ev1 = await asyncio.wait_for(q.get(), timeout=1.0)

            del_res = client.delete("/api/suppliers/delivery-minimums/acme")
            assert del_res.status_code == 200
            ev2 = await asyncio.wait_for(q.get(), timeout=1.0)
            return [ev1["type"], ev2["type"]]
        finally:
            session_store.unsubscribe(q)

    events = asyncio.run(_exercise())
    assert events == ["supplier_settings_updated", "supplier_settings_updated"]
