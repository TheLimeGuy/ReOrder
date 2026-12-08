from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db as db_module
from app.main import app


@pytest.fixture(autouse=True)
def _isolated_order_db(tmp_path: Path):
    db_url = f"sqlite:///{tmp_path / 'test_reorder.db'}"
    docs_dir = tmp_path / "documents"
    db_module.configure_database(db_url, docs_dir)
    yield


def _sample_item(
    item_no: str = "SKU-100",
    supplier: str = "Syntech",
    qty: int = 4,
    rec_qty: int = 4,
    unit_price: float = 250.0,
) -> dict:
    return {
        "itemNo": item_no,
        "sku": item_no,
        "sourceItemNo": None,
        "isAlternative": False,
        "groupId": None,
        "description": f"Test Item {item_no}",
        "supplierRaw": supplier,
        "cat": "CAT1",
        "unitPrice": unit_price,
        "inStock": 1.0,
        "averageSales": 5.0,
        "monthlySales": [5, 5, 5],
        "outlierIndices": [],
        "margin": 25.0,
        "lastPurchased": "01/01/2026",
        "lastSold": "02/01/2026",
        "imageUrl": None,
        "orderedQty": qty,
        "calculatedRecommendedQty": rec_qty,
    }


def test_shared_cart_merge_undo_and_manual_clear() -> None:
    client = TestClient(app)

    # Reject qty < 1
    bad = client.post("/api/cart/items", json={"items": [_sample_item(qty=0)]})
    assert bad.status_code == 400

    # Add item
    res1 = client.post("/api/cart/items", json={"items": [_sample_item(qty=3, rec_qty=3)]})
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["cart"]["totalItems"] == 1
    assert body1["cart"]["totalUnits"] == 3
    cart_id = body1["cart"]["items"][0]["id"]

    # Second user adds same SKU with double-order confirmation -> merges into 1 line
    res2 = client.post(
        "/api/cart/items",
        json={
            "items": [_sample_item(qty=2, rec_qty=3)],
            "confirmation": {"confirmedBy": "Alice", "isSpecialOrder": True},
        },
    )
    assert res2.status_code == 200
    cart2 = res2.json()["cart"]
    assert cart2["totalItems"] == 1
    assert cart2["totalUnits"] == 5
    line = cart2["items"][0]
    assert line["id"] == cart_id
    assert line["isOverRecommended"] is True
    assert line["doubleOrderConfirmed"] is True
    assert line["confirmedBy"] == "Alice"
    assert line["isSpecialOrder"] is True

    # Undo reverts only the 2 units added by res2
    undo_res = client.post("/api/cart/undo", json={"deltas": res2.json()["undoDeltas"]})
    assert undo_res.status_code == 200
    assert undo_res.json()["totalUnits"] == 3

    # Manual clear empties cart
    clr = client.post("/api/cart/clear")
    assert clr.status_code == 200
    assert clr.json()["totalItems"] == 0


def test_per_supplier_checkout_document_gates_revisions_and_shortfalls() -> None:
    client = TestClient(app)

    # Add items for two suppliers
    client.post(
        "/api/cart/items",
        json={
            "items": [
                _sample_item("SYN-1", "Syntech", qty=5, rec_qty=5, unit_price=100.0),
                _sample_item("SYN-2", "SYNTECH DISTRIBUTION", qty=2, rec_qty=2, unit_price=50.0),
                _sample_item("PIN-1", "Pinnacle", qty=3, rec_qty=3, unit_price=200.0),
            ]
        },
    )

    cart = client.get("/api/cart").json()
    assert len(cart["suppliers"]) == 2

    # Checkout only Syntech; Pinnacle stays in cart -> starts as pending_po (DRAFT-0001)
    co = client.post("/api/cart/checkout/syntech")
    assert co.status_code == 200
    ticket = co.json()["ticket"]
    assert ticket["ticketNumber"] == "DRAFT-0001"
    assert ticket["poNumber"] is None
    assert ticket["status"] == "pending_po"
    assert ticket["itemCount"] == 2
    assert co.json()["cart"]["totalItems"] == 1
    assert co.json()["cart"]["suppliers"][0]["supplierDisplay"] == "Pinnacle"

    # Re-download PO CSV
    po_csv = client.get(f"/api/orders/{ticket['id']}/export-po")
    assert po_csv.status_code == 200
    assert "Item Number,Quantity,Unit Price" in po_csv.text
    assert "SYN-1,5,100.0" in po_csv.text

    # Cannot upload Quote, Sales Order, or GRV before PO PDF is uploaded
    for blocked_type in ("quote", "sales_order", "grv"):
        bad_doc = client.post(
            f"/api/orders/{ticket['id']}/documents",
            data={"doc_type": blocked_type, "is_revision": "false"},
            files={"file": (f"{blocked_type}.pdf", b"%PDF-1.4 test", "application/pdf")},
        )
        assert bad_doc.status_code == 400

    # PO extraction endpoint works on filename fallback & PDF upload without PO number fails
    ext = client.post(
        "/api/orders/extract-po-number",
        files={"file": ("PO-98765.pdf", b"%PDF-1.4 dummy", "application/pdf")},
    )
    assert ext.status_code == 200
    assert ext.json()["poNumber"] == "98765"

    bad_po = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={"doc_type": "po", "is_revision": "false"},
        files={"file": ("blank.pdf", b"%PDF-1.4 dummy", "application/pdf")},
    )
    assert bad_po.status_code == 400

    # Upload PO PDF with explicit PO number -> advances to po_created and updates ticketNumber
    po_up = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={"doc_type": "po", "is_revision": "false", "po_number": "PO-98765"},
        files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
    )
    assert po_up.status_code == 200
    assert po_up.json()["status"] == "po_created"
    assert po_up.json()["poNumber"] == "PO-98765"
    assert po_up.json()["ticketNumber"] == "PO-98765"

    # Upload optional Supplier Quote and lower SYN-1 from 5 -> 3 (rejects raising)
    syn1_id = ticket["items"][0]["id"]
    bad_quote = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "reconciliation_json": json.dumps([{"itemId": syn1_id, "quotedQty": 8}]),
        },
        files={"file": ("quote.pdf", b"%PDF-1.4 quote", "application/pdf")},
    )
    assert bad_quote.status_code == 400

    good_quote = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "uploaded_by": "Bob",
            "reconciliation_json": json.dumps(
                [{"itemId": syn1_id, "quotedQty": 3, "reason": "Supplier short stock"}]
            ),
        },
        files={"file": ("quote.pdf", b"%PDF-1.4 quote", "application/pdf")},
    )
    assert good_quote.status_code == 200
    t_quoted = good_quote.json()
    assert t_quoted["status"] == "quote_received"
    assert t_quoted["items"][0]["currentQty"] == 3
    assert t_quoted["items"][0]["qtyLoweredByQuote"] is True
    assert "createdActionTicketId" in t_quoted

    # Upload Sales Order -> moves to dispatched
    so_res = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={"doc_type": "sales_order", "is_revision": "false"},
        files={"file": ("so.pdf", b"%PDF-1.4 so", "application/pdf")},
    )
    assert so_res.status_code == 200
    assert so_res.json()["status"] == "dispatched"

    # Upload GRV with short-ship on SYN-2 (2 ordered, 1 received) -> booked_in + new AR ticket
    syn2_id = ticket["items"][1]["id"]
    grv_res = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={
            "doc_type": "grv",
            "is_revision": "false",
            "reconciliation_json": json.dumps(
                [{"itemId": syn2_id, "receivedQty": 1, "reason": "Short-shipped"}]
            ),
        },
        files={"file": ("grv.pdf", b"%PDF-1.4 grv", "application/pdf")},
    )
    assert grv_res.status_code == 200
    t_booked = grv_res.json()
    assert t_booked["status"] == "booked_in"
    assert "createdActionTicketId" in t_booked

    # Booked In clears On Order status for PO-0001
    dash = client.get("/api/orders").json()
    assert len(dash["actionRequired"]) == 2
    assert len(dash["bookedIn"]) == 1
    assert dash["statusIndex"]["onOrderByKey"] == {}

    # Revised Quote rolls back from booked_in -> quote_received with v2 document
    rev_res = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={"doc_type": "quote", "is_revision": "true"},
        files={"file": ("quote_v2.pdf", b"%PDF-1.4 quote v2", "application/pdf")},
    )
    assert rev_res.status_code == 200
    t_rev = rev_res.json()
    assert t_rev["status"] == "quote_received"
    quote_docs = [d for d in t_rev["documents"] if d["docType"] == "quote"]
    assert len(quote_docs) == 2
    assert quote_docs[0]["version"] == 2
    assert quote_docs[0]["isRevision"] is True

    # Document download works
    doc_dl = client.get(quote_docs[0]["downloadUrl"])
    assert doc_dl.status_code == 200
    assert doc_dl.content == b"%PDF-1.4 quote v2"


def test_cancel_and_delete_lifecycle_and_duplicate_detection() -> None:
    client = TestClient(app)

    # Create two tickets with the same SKU
    client.post("/api/cart/items", json={"items": [_sample_item("DUP-1", "Syntech", qty=2)]})
    t1 = client.post("/api/cart/checkout/syntech").json()["ticket"]

    client.post(
        "/api/cart/items",
        json={
            "items": [_sample_item("DUP-1", "Syntech", qty=3)],
            "confirmation": {"confirmedBy": "Alex", "isSpecialOrder": False},
        },
    )
    t2 = client.post("/api/cart/checkout/syntech").json()["ticket"]

    dash = client.get("/api/orders").json()
    assert "dup-1" in dash["statusIndex"]["duplicateSkus"]
    assert len(dash["activeByStage"]["pending_po"]) == 2

    # Cannot delete active ticket before cancelling
    bad_del = client.delete(f"/api/orders/{t1['id']}")
    assert bad_del.status_code == 400

    # Cancel then delete
    canc = client.post(f"/api/orders/{t1['id']}/cancel", json={"reason": "Test cancel"})
    assert canc.status_code == 200
    assert canc.json()["status"] == "cancelled"

    good_del = client.delete(f"/api/orders/{t1['id']}")
    assert good_del.status_code == 200
    assert client.get(f"/api/orders/{t1['id']}").status_code == 404
    assert client.get(f"/api/orders/{t2['id']}").status_code == 200


def test_cart_survives_dataset_reset_action_readd_and_sse_broadcast() -> None:
    from app.session_store import session_store

    client = TestClient(app)
    queue = session_store.subscribe()
    try:
        client.post("/api/cart/items", json={"items": [_sample_item("KEEP-1", "Syntech", qty=4)]})
        ev1 = queue.get_nowait()
        assert ev1["type"] == "cart_updated"

        # Upload new stock file -> bumps datasetEpoch, cart must remain intact
        csv_bytes = (
            '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","MARGIN","IN STOCK","COST","SUPPLIER"\n'
            '"NEW-1","NEW ITEM","CAT1",5,5,20.0,1,50.0,"Syntech"\n'
        ).encode("cp1252")
        up_res = client.post(
            "/api/analyze?include_xml=false",
            files={"file": ("NEWSTOCK.TXT", csv_bytes, "text/plain")},
        )
        assert up_res.status_code == 200
        assert client.get("/api/cart").json()["totalUnits"] == 4

        # Checkout -> upload PO PDF -> upload quote lowering qty -> Action Required ticket -> readd-to-cart
        ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
        po_res = client.post(
            f"/api/orders/{ticket['id']}/documents",
            data={"doc_type": "po", "is_revision": "false", "po_number": "PO-555"},
            files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
        )
        assert po_res.status_code == 200
        item_id = ticket["items"][0]["id"]
        q_res = client.post(
            f"/api/orders/{ticket['id']}/documents",
            data={
                "doc_type": "quote",
                "is_revision": "false",
                "reconciliation_json": json.dumps([{"itemId": item_id, "quotedQty": 1}]),
            },
            files={"file": ("q.pdf", b"%PDF-1.4 q", "application/pdf")},
        ).json()
        ar_id = q_res["createdActionTicketId"]

        readd = client.post(f"/api/orders/{ar_id}/readd-to-cart")
        assert readd.status_code == 200
        assert readd.json()["cart"]["totalUnits"] == 3
        assert readd.json()["ticket"]["resolved"] is True
        assert len(client.get("/api/orders").json()["actionRequired"]) == 0
    finally:
        session_store.unsubscribe(queue)


def test_new_supplier_item_cart_checkout_and_po_export() -> None:
    client = TestClient(app)

    new_item = {
        "itemNo": "NEW-SKU-42",
        "sku": "NEW-SKU-42",
        "sourceItemNo": None,
        "isAlternative": False,
        "isNewItem": True,
        "groupId": None,
        "description": "Brand New Supplier Product",
        "supplierRaw": "Syntech",
        "cat": "Networking",
        "unitPrice": 499.5,
        "inStock": 0.0,
        "averageSales": 0.0,
        "monthlySales": [],
        "outlierIndices": [],
        "margin": 0.0,
        "lastPurchased": "",
        "lastSold": "",
        "imageUrl": "https://example.com/new42.jpg",
        "orderedQty": 6,
        "calculatedRecommendedQty": 0,
    }
    res = client.post(
        "/api/cart/items",
        json={"items": [_sample_item("REG-1", "SYNTECH DISTRIBUTION", qty=2, rec_qty=2, unit_price=100.0), new_item]},
    )
    assert res.status_code == 200
    cart = res.json()["cart"]
    assert len(cart["suppliers"]) == 1
    assert cart["suppliers"][0]["supplierKey"] == "syntech"
    assert cart["suppliers"][0]["overRecommendedCount"] == 0
    new_cart_line = next(it for it in cart["items"] if it["sku"] == "NEW-SKU-42")
    assert new_cart_line["isNewItem"] is True
    assert new_cart_line["isOverRecommended"] is False

    co = client.post("/api/cart/checkout/syntech")
    assert co.status_code == 200
    ticket = co.json()["ticket"]
    assert ticket["hasOverRecommended"] is False
    new_ticket_line = next(it for it in ticket["items"] if it["sku"] == "NEW-SKU-42")
    assert new_ticket_line["isNewItem"] is True
    assert new_ticket_line["isOverRecommended"] is False

    po_csv = client.get(f"/api/orders/{ticket['id']}/export-po")
    assert po_csv.status_code == 200
    assert "NEW-SKU-42,6,499.5" in po_csv.text


def test_multiple_quotes_and_sales_orders_with_labels_and_mixed_branches() -> None:
    client = TestClient(app)

    client.post(
        "/api/cart/items",
        json={"items": [_sample_item("MULTI-1", "Syntech", qty=4, rec_qty=4, unit_price=100.0)]},
    )
    ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    tid = ticket["id"]

    # Upload PO PDF -> po_created
    po_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "po", "is_revision": "false", "po_number": "PO-MULTI-1"},
        files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
    )
    assert po_res.status_code == 200
    assert po_res.json()["status"] == "po_created"

    # Quote #1 (JHB) -> quote_received
    q1 = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false", "label": "JHB"},
        files={"file": ("quote_jhb.pdf", b"%PDF-1.4 q1", "application/pdf")},
    )
    assert q1.status_code == 200
    q1_data = q1.json()
    assert q1_data["status"] == "quote_received"
    q1_doc = next(d for d in q1_data["documents"] if d["docType"] == "quote")
    assert q1_doc["sequenceNumber"] == 1
    assert q1_doc["isRevision"] is False
    assert q1_doc["label"] == "JHB"

    # Quote #2 (CPT, non-revision) -> stays quote_received, numbered #2
    q2 = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false", "label": "CPT"},
        files={"file": ("quote_cpt.pdf", b"%PDF-1.4 q2", "application/pdf")},
    )
    assert q2.status_code == 200
    q2_data = q2.json()
    assert q2_data["status"] == "quote_received"
    q_docs = [d for d in q2_data["documents"] if d["docType"] == "quote" and not d["isRevision"]]
    assert sorted(d["sequenceNumber"] for d in q_docs) == [1, 2]
    assert any("additional" in ev["summary"] and "[CPT]" in ev["summary"] for ev in q2_data["events"])

    # Sales Order #1 (JHB) -> dispatched
    so1 = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "sales_order", "is_revision": "false", "label": "JHB"},
        files={"file": ("so_jhb.pdf", b"%PDF-1.4 so1", "application/pdf")},
    )
    assert so1.status_code == 200
    assert so1.json()["status"] == "dispatched"

    # Sales Order #2 (CPT, non-revision) -> stays dispatched, numbered #2
    so2 = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "sales_order", "is_revision": "false", "label": "CPT"},
        files={"file": ("so_cpt.pdf", b"%PDF-1.4 so2", "application/pdf")},
    )
    assert so2.status_code == 200
    so2_data = so2.json()
    assert so2_data["status"] == "dispatched"
    so_docs = [d for d in so2_data["documents"] if d["docType"] == "sales_order" and not d["isRevision"]]
    assert sorted(d["sequenceNumber"] for d in so_docs) == [1, 2]

    # Quote #3 (DBN, non-revision) uploaded AFTER dispatched -> succeeds and does NOT roll back status
    q3 = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false", "label": "DBN"},
        files={"file": ("quote_dbn.pdf", b"%PDF-1.4 q3", "application/pdf")},
    )
    assert q3.status_code == 200
    q3_data = q3.json()
    assert q3_data["status"] == "dispatched"
    q_docs3 = [d for d in q3_data["documents"] if d["docType"] == "quote" and not d["isRevision"]]
    assert sorted(d["sequenceNumber"] for d in q_docs3) == [1, 2, 3]

    # GRV -> booked_in; non-revision quote and sales order are rejected once booked_in
    grv = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "grv", "is_revision": "false"},
        files={"file": ("grv.pdf", b"%PDF-1.4 grv", "application/pdf")},
    )
    assert grv.status_code == 200
    assert grv.json()["status"] == "booked_in"

    for blocked in ("quote", "sales_order"):
        bad = client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": blocked, "is_revision": "false"},
            files={"file": (f"{blocked}.pdf", b"%PDF-1.4 x", "application/pdf")},
        )
        assert bad.status_code == 400

    # True revision rolls back status and has sequenceNumber=None while preserving #1..#3
    rev = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "true", "label": "Revised"},
        files={"file": ("quote_rev.pdf", b"%PDF-1.4 rev", "application/pdf")},
    )
    assert rev.status_code == 200
    rev_data = rev.json()
    assert rev_data["status"] == "quote_received"
    rev_doc = next(d for d in rev_data["documents"] if d["docType"] == "quote" and d["isRevision"])
    assert rev_doc["sequenceNumber"] is None
    assert rev_doc["label"] == "Revised"
    non_rev_quotes = [d for d in rev_data["documents"] if d["docType"] == "quote" and not d["isRevision"]]
    assert sorted(d["sequenceNumber"] for d in non_rev_quotes) == [1, 2, 3]


def test_split_quote_reconciliation_accumulate_and_finalize() -> None:
    client = TestClient(app)

    client.post(
        "/api/cart/items",
        json={
            "items": [
                _sample_item("SPLIT-A", "Syntech", qty=5, rec_qty=5, unit_price=100.0),
                _sample_item("SPLIT-B", "Syntech", qty=4, rec_qty=4, unit_price=100.0),
                _sample_item("SPLIT-C", "Syntech", qty=3, rec_qty=3, unit_price=100.0),
            ]
        },
    )
    ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    tid = ticket["id"]
    id_a, id_b, id_c = [it["id"] for it in ticket["items"]]

    po_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "po", "is_revision": "false", "po_number": "PO-SPLIT-1"},
        files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
    )
    assert po_res.status_code == 200

    # Partial Quote #1 (JHB): A=5, B=2, C=0 -> no shortfalls, no AR ticket, currentQty stays 5/4/3
    q1 = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "label": "JHB",
            "reconciliation_mode": "accumulate",
            "reconciliation_json": json.dumps(
                [
                    {"itemId": id_a, "quotedQty": 5},
                    {"itemId": id_b, "quotedQty": 2},
                    {"itemId": id_c, "quotedQty": 0},
                ]
            ),
        },
        files={"file": ("q_jhb.pdf", b"%PDF-1.4 q1", "application/pdf")},
    )
    assert q1.status_code == 200
    q1_data = q1.json()
    assert "createdActionTicketId" not in q1_data
    assert [it["currentQty"] for it in q1_data["items"]] == [5, 4, 3]
    assert [it["quotedQty"] for it in q1_data["items"]] == [5, 2, 0]
    assert all(not it["qtyLoweredByQuote"] for it in q1_data["items"])

    # Over-ordering across partial quotes is rejected (B already has 2/4, adding 3 -> 5 > 4)
    bad_over = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "label": "ERR",
            "reconciliation_mode": "accumulate",
            "reconciliation_json": json.dumps([{"itemId": id_b, "quotedQty": 3}]),
        },
        files={"file": ("q_err.pdf", b"%PDF-1.4 err", "application/pdf")},
    )
    assert bad_over.status_code == 400

    # Partial Quote #2 (DBN) without reconciliation_json leaves quantities untouched
    q2 = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false", "label": "DBN"},
        files={"file": ("q_dbn.pdf", b"%PDF-1.4 q2", "application/pdf")},
    )
    assert q2.status_code == 200
    q2_data = q2.json()
    assert "createdActionTicketId" not in q2_data
    assert [it["quotedQty"] for it in q2_data["items"]] == [5, 2, 0]

    # Final Quote #3 (CPT): A=0, B=2, C=2 -> totals 5/4/2 -> only C lowers to 2 with 1 shortfall AR
    q3 = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "label": "CPT",
            "reconciliation_mode": "finalize",
            "reconciliation_json": json.dumps(
                [
                    {"itemId": id_a, "quotedQty": 0},
                    {"itemId": id_b, "quotedQty": 2},
                    {"itemId": id_c, "quotedQty": 2, "reason": "CPT short 1 unit"},
                ]
            ),
        },
        files={"file": ("q_cpt.pdf", b"%PDF-1.4 q3", "application/pdf")},
    )
    assert q3.status_code == 200
    q3_data = q3.json()
    assert [it["quotedQty"] for it in q3_data["items"]] == [5, 4, 2]
    assert [it["currentQty"] for it in q3_data["items"]] == [5, 4, 2]
    assert [it["qtyLoweredByQuote"] for it in q3_data["items"]] == [False, False, True]
    assert "createdActionTicketId" in q3_data

    ar_ticket = client.get(f"/api/orders/{q3_data['createdActionTicketId']}").json()
    assert len(ar_ticket["items"]) == 1
    assert ar_ticket["items"][0]["sku"] == "SPLIT-C"
    assert ar_ticket["items"][0]["shortfallQty"] == 1


def test_multi_file_batch_upload_for_quotes_and_sales_orders() -> None:
    client = TestClient(app)

    client.post(
        "/api/cart/items",
        json={"items": [_sample_item("BATCH-1", "Syntech", qty=4, rec_qty=4, unit_price=100.0)]},
    )
    ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    tid = ticket["id"]
    item_id = ticket["items"][0]["id"]

    po_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "po", "is_revision": "false", "po_number": "PO-BATCH-1"},
        files={"file": ("po.pdf", b"%PDF-1.4 po", "application/pdf")},
    )
    assert po_res.status_code == 200

    # Batch upload 2 Quotes in one request with per-file labels
    q_batch = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "labels_json": json.dumps(["JHB", "CPT"]),
        },
        files=[
            ("files", ("quote_jhb.pdf", b"%PDF-1.4 q_jhb", "application/pdf")),
            ("files", ("quote_cpt.pdf", b"%PDF-1.4 q_cpt", "application/pdf")),
        ],
    )
    assert q_batch.status_code == 200
    q_data = q_batch.json()
    assert q_data["status"] == "quote_received"
    q_docs = sorted(
        (d for d in q_data["documents"] if d["docType"] == "quote" and not d["isRevision"]),
        key=lambda d: d["sequenceNumber"],
    )
    assert [(d["sequenceNumber"], d["label"], d["originalFilename"]) for d in q_docs] == [
        (1, "JHB", "quote_jhb.pdf"),
        (2, "CPT", "quote_cpt.pdf"),
    ]
    assert any("2 Supplier Quotes" in ev["summary"] for ev in q_data["events"])

    # Batch upload 2 Sales Orders in one request
    so_batch = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "sales_order",
            "is_revision": "false",
            "labels_json": json.dumps(["JHB", "CPT"]),
        },
        files=[
            ("files", ("so_jhb.pdf", b"%PDF-1.4 so_jhb", "application/pdf")),
            ("files", ("so_cpt.pdf", b"%PDF-1.4 so_cpt", "application/pdf")),
        ],
    )
    assert so_batch.status_code == 200
    so_data = so_batch.json()
    assert so_data["status"] == "dispatched"
    so_docs = sorted(
        (d for d in so_data["documents"] if d["docType"] == "sales_order" and not d["isRevision"]),
        key=lambda d: d["sequenceNumber"],
    )
    assert [(d["sequenceNumber"], d["label"], d["originalFilename"]) for d in so_docs] == [
        (1, "JHB", "so_jhb.pdf"),
        (2, "CPT", "so_cpt.pdf"),
    ]

    # Batch upload 2 additional Quotes while dispatched -> stays dispatched, reconciliation runs once
    q_batch2 = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "is_revision": "false",
            "labels_json": json.dumps(["DBN", "PE"]),
            "reconciliation_mode": "replace",
            "reconciliation_json": json.dumps([{"itemId": item_id, "quotedQty": 3, "reason": "Short 1"}]),
        },
        files=[
            ("files", ("q_dbn.pdf", b"%PDF-1.4 q_dbn", "application/pdf")),
            ("files", ("q_pe.pdf", b"%PDF-1.4 q_pe", "application/pdf")),
        ],
    )
    assert q_batch2.status_code == 200
    q_data2 = q_batch2.json()
    assert q_data2["status"] == "dispatched"
    q_docs2 = sorted(
        (d for d in q_data2["documents"] if d["docType"] == "quote" and not d["isRevision"]),
        key=lambda d: d["sequenceNumber"],
    )
    assert [d["sequenceNumber"] for d in q_docs2] == [1, 2, 3, 4]
    assert q_data2["items"][0]["currentQty"] == 3
    assert q_data2["items"][0]["shortfallQty"] == 1

    # Multi-file upload rejected for grv and for revisions
    for doc_type, is_rev in [("grv", "false"), ("quote", "true")]:
        bad = client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": doc_type, "is_revision": is_rev},
            files=[
                ("files", ("a.pdf", b"%PDF-1.4 a", "application/pdf")),
                ("files", ("b.pdf", b"%PDF-1.4 b", "application/pdf")),
            ],
        )
        assert bad.status_code == 400
