from __future__ import annotations

import io
import json
import re
import shutil
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pypdf import PdfReader
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

import app.db as db_module
from app.description_matcher import load_dictionary
from app.models import (
    CartItem,
    OrderTicket,
    OrderTicketItem,
    TicketDocument,
    TicketEvent,
)
from app.reorder import _normalize_supplier_for_export, _sanitize_supplier_filename, export_reorder_csv
from app.stock_import import (
    CatalogIndex,
    build_xml_metadata_index,
    export_stock_import_csv,
    get_active_catalog_index,
    is_item_missing_from_catalog,
    load_stock_import_defaults,
    preview_item_fincon_fields,
    resolve_same_brand_duplicate,
)

ACTIVE_ON_ORDER_STATUSES = ("pending_po", "po_created", "quote_received", "dispatched")
STAGE_ORDER = {
    "pending_po": 0,
    "po_created": 1,
    "quote_received": 2,
    "dispatched": 3,
    "booked_in": 4,
}
DOC_TARGET_STATUS = {
    "po": "po_created",
    "quote": "quote_received",
    "sales_order": "dispatched",
    "grv": "booked_in",
}
VALID_DOC_TYPES = {"po", "quote", "sales_order", "grv"}

_PO_TEXT_PATTERNS = [
    re.compile(r"Purchase\s+Order\s*(?:No\.?|Number|#)?\s*[:#-]?\s*([A-Za-z0-9][A-Za-z0-9/_-]{1,31})", re.IGNORECASE),
    re.compile(r"P\.?\s*O\.?\s*(?:No\.?|Number|#)\s*[:#-]?\s*([A-Za-z0-9][A-Za-z0-9/_-]{1,31})", re.IGNORECASE),
    re.compile(r"\bP\.?\s*O\.?\s*:\s*([A-Za-z0-9][A-Za-z0-9/_-]{1,31})", re.IGNORECASE),
    re.compile(r"\bOrder\s*(?:No\.?|Number|#)\s*[:#-]?\s*([A-Za-z0-9][A-Za-z0-9/_-]{1,31})", re.IGNORECASE),
    re.compile(r"\bDocument\s*(?:No\.?|Number)\s*[:#-]?\s*([A-Za-z0-9][A-Za-z0-9/_-]{1,31})", re.IGNORECASE),
]
_PO_FILENAME_RE = re.compile(r"(?:PO|P\.O\.|ORDER)[-_#\s]?([A-Za-z0-9][A-Za-z0-9_-]{1,24})", re.IGNORECASE)
_PO_NOISE_WORDS = frozenset({"date", "number", "no", "total", "page", "order", "amount", "ref", "reference"})


def extract_po_number_from_pdf(raw_bytes: bytes, filename: str = "") -> str | None:
    """Best-effort extraction of a PO number from a PDF's text or filename."""
    text_chunks: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        for page in reader.pages[:3]:
            extracted = page.extract_text() or ""
            if extracted:
                text_chunks.append(extracted)
    except Exception:
        pass

    full_text = "\n".join(text_chunks)
    if full_text:
        candidates: list[str] = []
        for pattern in _PO_TEXT_PATTERNS:
            for m in pattern.finditer(full_text):
                cand = m.group(1).strip(" .,:;#-")
                if not cand or cand.lower() in _PO_NOISE_WORDS:
                    continue
                candidates.append(cand)
        for cand in candidates:
            if any(ch.isdigit() for ch in cand):
                return cand
        if candidates:
            return candidates[0]

    if filename:
        stem = Path(filename).stem
        m = _PO_FILENAME_RE.search(stem)
        if m:
            cand = m.group(1).strip(" .,:;#-")
            if cand and cand.lower() not in _PO_NOISE_WORDS and any(ch.isdigit() for ch in cand):
                return cand
    return None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _safe_json_loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except ValueError:
        return fallback


def _next_ticket_number(db: Session, prefix: str) -> str:
    existing = db.scalars(
        select(OrderTicket.ticket_number).where(OrderTicket.ticket_number.like(f"{prefix}-%"))
    ).all()
    max_num = 0
    for code in existing:
        parts = code.split("-", 1)
        if len(parts) == 2 and parts[1].isdigit():
            max_num = max(max_num, int(parts[1]))
    return f"{prefix}-{max_num + 1:04d}"


def _serialize_cart_item(
    item: CartItem,
    duplicate_map: dict[str, list[dict[str, Any]]],
    status_index: dict[str, Any],
    known_catalog_skus: frozenset[str] | None = None,
    catalog_index: CatalogIndex | None = None,
    defaults: dict[str, Any] | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    dict_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sku_key = item.sku.strip().lower()
    item_key = item.item_no.strip().lower()
    on_order_entry = status_index["onOrderByKey"].get(sku_key) or status_index["onOrderByKey"].get(item_key)
    cat_idx = catalog_index or get_active_catalog_index()
    cat_skus = known_catalog_skus if known_catalog_skus is not None else cat_idx.known_skus
    existing_dup_item_no = resolve_same_brand_duplicate(
        sku=item.sku,
        is_alternative=item.is_alternative,
        source_item_no=item.source_item_no,
        description=item.description,
        supplier_key=item.supplier_key,
        catalog_index=cat_idx,
        xml_index=xml_index,
        config=dict_config,
    )
    is_same_brand_dup = existing_dup_item_no is not None
    needs_import = (not is_same_brand_dup) and is_item_missing_from_catalog(
        item.sku, item.is_new_item, cat_skus
    )
    export_item_no = existing_dup_item_no or item.sku
    fincon_cat = ""
    fincon_desc = ""
    if needs_import:
        fincon_cat, fincon_desc = preview_item_fincon_fields(
            sku=item.sku,
            description=item.description,
            cat=item.cat,
            supplier_key=item.supplier_key,
            defaults=defaults,
            xml_index=xml_index,
            config=dict_config,
        )
    return {
        "id": item.id,
        "itemNo": item.item_no,
        "sku": item.sku,
        "sourceItemNo": item.source_item_no,
        "isAlternative": item.is_alternative,
        "isNewItem": item.is_new_item,
        "isSameBrandDuplicate": is_same_brand_dup,
        "exportItemNo": export_item_no,
        "needsStockImport": needs_import,
        "skuTooLong": len(item.sku.strip()) > 25,
        "finconCategory": fincon_cat,
        "finconDescription": fincon_desc,
        "groupId": item.group_id,
        "description": item.description,
        "supplierRaw": item.supplier_raw,
        "supplierKey": item.supplier_key,
        "supplierDisplay": item.supplier_display,
        "cat": item.cat,
        "unitPrice": round(float(item.unit_price), 2),
        "inStock": round(float(item.in_stock), 2),
        "averageSales": round(float(item.average_sales), 2),
        "monthlySales": _safe_json_loads(item.monthly_sales_json, []),
        "outlierIndices": _safe_json_loads(item.outlier_indices_json, []),
        "margin": round(float(item.margin), 2),
        "lastPurchased": item.last_purchased,
        "lastSold": item.last_sold,
        "imageUrl": item.image_url,
        "orderedQty": item.ordered_qty,
        "calculatedRecommendedQty": item.calculated_recommended_qty,
        "isOverRecommended": (not item.is_new_item) and (item.ordered_qty > item.calculated_recommended_qty),
        "doubleOrderConfirmed": item.double_order_confirmed,
        "confirmedBy": item.confirmed_by,
        "isSpecialOrder": item.is_special_order,
        "confirmedAt": _iso(item.confirmed_at),
        "onOrderQty": on_order_entry["totalQty"] if on_order_entry else 0,
        "onOrderTickets": on_order_entry["tickets"] if on_order_entry else [],
        "duplicateRefs": duplicate_map.get(sku_key, []),
        "createdAt": _iso(item.created_at),
        "updatedAt": _iso(item.updated_at),
    }


def _serialize_document(doc: TicketDocument, sequence_number: int | None = None) -> dict[str, Any]:
    return {
        "id": doc.id,
        "ticketId": doc.ticket_id,
        "docType": doc.doc_type,
        "version": doc.version,
        "isRevision": doc.is_revision,
        "label": doc.label,
        "sequenceNumber": sequence_number,
        "originalFilename": doc.original_filename,
        "contentType": doc.content_type,
        "fileSize": doc.file_size,
        "notes": doc.notes,
        "uploadedBy": doc.uploaded_by,
        "uploadedAt": _iso(doc.uploaded_at),
        "downloadUrl": f"/api/orders/{doc.ticket_id}/documents/{doc.id}",
    }


def _serialize_event(ev: TicketEvent) -> dict[str, Any]:
    return {
        "id": ev.id,
        "ticketId": ev.ticket_id,
        "eventType": ev.event_type,
        "fromStatus": ev.from_status,
        "toStatus": ev.to_status,
        "summary": ev.summary,
        "actorName": ev.actor_name,
        "createdAt": _iso(ev.created_at),
    }


def _serialize_ticket_item(
    item: OrderTicketItem,
    ticket: OrderTicket,
    duplicate_map: dict[str, list[dict[str, Any]]],
    known_catalog_skus: frozenset[str] | None = None,
    catalog_index: CatalogIndex | None = None,
    defaults: dict[str, Any] | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    dict_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    sku_key = item.sku.strip().lower()
    refs = [r for r in duplicate_map.get(sku_key, []) if r.get("ticketId") != ticket.id]
    cat_idx = catalog_index or get_active_catalog_index()
    cat_skus = known_catalog_skus if known_catalog_skus is not None else cat_idx.known_skus
    existing_dup_item_no = resolve_same_brand_duplicate(
        sku=item.sku,
        is_alternative=item.is_alternative,
        source_item_no=item.source_item_no,
        description=item.description,
        supplier_key=ticket.supplier_key,
        catalog_index=cat_idx,
        xml_index=xml_index,
        config=dict_config,
    )
    is_same_brand_dup = existing_dup_item_no is not None
    needs_import = (not is_same_brand_dup) and is_item_missing_from_catalog(
        item.sku, item.is_new_item, cat_skus
    )
    export_item_no = existing_dup_item_no or item.sku
    fincon_cat = ""
    fincon_desc = ""
    if needs_import:
        fincon_cat, fincon_desc = preview_item_fincon_fields(
            sku=item.sku,
            description=item.description,
            cat=item.cat,
            supplier_key=ticket.supplier_key,
            defaults=defaults,
            xml_index=xml_index,
            config=dict_config,
        )
    return {
        "id": item.id,
        "ticketId": item.ticket_id,
        "ticketNumber": ticket.ticket_number,
        "ticketStatus": ticket.status,
        "supplierKey": ticket.supplier_key,
        "supplierDisplay": ticket.supplier_display,
        "itemNo": item.item_no,
        "sku": item.sku,
        "sourceItemNo": item.source_item_no,
        "isAlternative": item.is_alternative,
        "isNewItem": item.is_new_item,
        "isSameBrandDuplicate": is_same_brand_dup,
        "exportItemNo": export_item_no,
        "needsStockImport": needs_import,
        "skuTooLong": len(item.sku.strip()) > 25,
        "finconCategory": fincon_cat,
        "finconDescription": fincon_desc,
        "groupId": item.group_id,
        "description": item.description,
        "supplierRaw": item.supplier_raw,
        "cat": item.cat,
        "unitPrice": round(float(item.unit_price), 2),
        "inStock": round(float(item.in_stock), 2),
        "averageSales": round(float(item.average_sales), 2),
        "monthlySales": _safe_json_loads(item.monthly_sales_json, []),
        "outlierIndices": _safe_json_loads(item.outlier_indices_json, []),
        "margin": round(float(item.margin), 2),
        "lastPurchased": item.last_purchased,
        "lastSold": item.last_sold,
        "imageUrl": item.image_url,
        "originalOrderedQty": item.original_ordered_qty,
        "currentQty": item.current_qty,
        "quotedQty": item.quoted_qty,
        "receivedQty": item.received_qty,
        "qtyLoweredByQuote": item.qty_lowered_by_quote,
        "calculatedRecommendedQty": item.calculated_recommended_qty,
        "isOverRecommended": (not item.is_new_item) and (item.current_qty > item.calculated_recommended_qty),
        "doubleOrderConfirmed": item.double_order_confirmed,
        "confirmedBy": item.confirmed_by,
        "isSpecialOrder": item.is_special_order,
        "confirmedAt": _iso(item.confirmed_at),
        "shortfallReason": item.shortfall_reason,
        "shortfallQty": item.shortfall_qty,
        "duplicateTickets": refs,
    }


def _serialize_ticket(
    ticket: OrderTicket,
    duplicate_map: dict[str, list[dict[str, Any]]],
    include_details: bool = True,
    known_catalog_skus: frozenset[str] | None = None,
    defaults: dict[str, Any] | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    dict_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cat_idx = get_active_catalog_index()
    cat_skus = known_catalog_skus if known_catalog_skus is not None else cat_idx.known_skus
    dflts = defaults if defaults is not None else load_stock_import_defaults()
    x_idx = xml_index if xml_index is not None else build_xml_metadata_index()
    d_cfg = dict_config if dict_config is not None else load_dictionary()

    items = [
        _serialize_ticket_item(
            it,
            ticket,
            duplicate_map,
            known_catalog_skus=cat_skus,
            catalog_index=cat_idx,
            defaults=dflts,
            xml_index=x_idx,
            dict_config=d_cfg,
        )
        for it in ticket.items
    ]
    total_units = sum(it.current_qty for it in ticket.items)
    total_cost = round(sum(it.current_qty * it.unit_price for it in ticket.items), 2)
    total_shortfall = sum(it.shortfall_qty for it in ticket.items)
    has_duplicates = any(len(it["duplicateTickets"]) > 0 for it in items)
    has_lowered_qty = any(it.qty_lowered_by_quote for it in ticket.items)
    has_over_rec = any(it["isOverRecommended"] for it in items)
    new_item_count = sum(
        1 for it in items if it["currentQty"] > 0 and it["needsStockImport"]
    )
    supplier_link_count = sum(
        1 for it in items if it["currentQty"] > 0 and it["isSameBrandDuplicate"]
    )

    ordered_docs = sorted(
        ticket.documents,
        key=lambda d: (
            d.uploaded_at.replace(tzinfo=timezone.utc)
            if d.uploaded_at and d.uploaded_at.tzinfo is None
            else (d.uploaded_at or datetime.min.replace(tzinfo=timezone.utc)),
            d.id,
        ),
    )
    non_rev_counts: dict[str, int] = {}
    seq_by_id: dict[int, int | None] = {}
    for d in ordered_docs:
        if d.is_revision:
            seq_by_id[d.id] = None
        else:
            non_rev_counts[d.doc_type] = non_rev_counts.get(d.doc_type, 0) + 1
            seq_by_id[d.id] = non_rev_counts[d.doc_type]

    payload: dict[str, Any] = {
        "id": ticket.id,
        "ticketNumber": ticket.ticket_number,
        "poNumber": ticket.po_number,
        "supplierKey": ticket.supplier_key,
        "supplierDisplay": ticket.supplier_display,
        "status": ticket.status,
        "ticketKind": ticket.ticket_kind,
        "parentTicketId": ticket.parent_ticket_id,
        "actionReason": ticket.action_reason,
        "resolved": ticket.resolved,
        "resolvedNote": ticket.resolved_note,
        "resolvedAt": _iso(ticket.resolved_at),
        "itemCount": len(ticket.items),
        "totalUnits": total_units,
        "totalCost": total_cost,
        "totalShortfallUnits": total_shortfall,
        "hasDuplicateSkus": has_duplicates,
        "hasLoweredQty": has_lowered_qty,
        "hasOverRecommended": has_over_rec,
        "newItemCount": new_item_count,
        "hasNewItems": new_item_count > 0,
        "supplierLinkCount": supplier_link_count,
        "documents": [_serialize_document(d, seq_by_id.get(d.id)) for d in ticket.documents],
        "createdAt": _iso(ticket.created_at),
        "updatedAt": _iso(ticket.updated_at),
        "cancelledAt": _iso(ticket.cancelled_at),
    }
    if include_details:
        payload["items"] = items
        payload["events"] = [_serialize_event(ev) for ev in ticket.events]
    return payload


def build_status_index(db: Session) -> dict[str, Any]:
    cart_rows = db.scalars(select(CartItem)).all()
    active_tickets = db.scalars(
        select(OrderTicket)
        .options(selectinload(OrderTicket.items))
        .where(
            OrderTicket.ticket_kind == "standard",
            OrderTicket.status.in_(ACTIVE_ON_ORDER_STATUSES),
        )
    ).all()

    in_cart_by_key: dict[str, dict[str, Any]] = {}
    on_order_by_key: dict[str, dict[str, Any]] = {}
    sku_occurrences: dict[str, list[dict[str, Any]]] = {}

    def _add_cart_key(key: str, row: CartItem) -> None:
        norm = key.strip().lower()
        if not norm:
            return
        entry = in_cart_by_key.setdefault(norm, {"totalQty": 0, "lines": []})
        entry["totalQty"] += row.ordered_qty
        entry["lines"].append(
            {
                "cartItemId": row.id,
                "sku": row.sku,
                "itemNo": row.item_no,
                "supplierKey": row.supplier_key,
                "supplierDisplay": row.supplier_display,
                "qty": row.ordered_qty,
            }
        )

    for row in cart_rows:
        keys = {row.sku, row.item_no}
        if row.source_item_no:
            keys.add(row.source_item_no)
        for k in keys:
            _add_cart_key(k, row)

        sku_norm = row.sku.strip().lower()
        if sku_norm:
            sku_occurrences.setdefault(sku_norm, []).append(
                {
                    "source": "cart",
                    "cartItemId": row.id,
                    "supplierDisplay": row.supplier_display,
                    "qty": row.ordered_qty,
                }
            )

    def _add_order_key(key: str, ticket: OrderTicket, item: OrderTicketItem) -> None:
        norm = key.strip().lower()
        if not norm:
            return
        entry = on_order_by_key.setdefault(norm, {"totalQty": 0, "tickets": []})
        entry["totalQty"] += item.current_qty
        entry["tickets"].append(
            {
                "ticketId": ticket.id,
                "ticketNumber": ticket.ticket_number,
                "supplierKey": ticket.supplier_key,
                "supplierDisplay": ticket.supplier_display,
                "status": ticket.status,
                "sku": item.sku,
                "qty": item.current_qty,
            }
        )

    for ticket in active_tickets:
        for item in ticket.items:
            if item.current_qty <= 0:
                continue
            keys = {item.sku, item.item_no}
            if item.source_item_no:
                keys.add(item.source_item_no)
            for k in keys:
                _add_order_key(k, ticket, item)

            sku_norm = item.sku.strip().lower()
            if sku_norm:
                sku_occurrences.setdefault(sku_norm, []).append(
                    {
                        "source": "ticket",
                        "ticketId": ticket.id,
                        "ticketNumber": ticket.ticket_number,
                        "supplierDisplay": ticket.supplier_display,
                        "status": ticket.status,
                        "qty": item.current_qty,
                    }
                )

    duplicate_skus: dict[str, list[dict[str, Any]]] = {}
    for sku_norm, refs in sku_occurrences.items():
        ticket_ids = {r["ticketId"] for r in refs if r["source"] == "ticket"}
        has_cart = any(r["source"] == "cart" for r in refs)
        if len(ticket_ids) >= 2 or (len(ticket_ids) >= 1 and has_cart):
            duplicate_skus[sku_norm] = refs

    return {
        "inCartByKey": in_cart_by_key,
        "onOrderByKey": on_order_by_key,
        "duplicateSkus": duplicate_skus,
    }


def get_cart_response(
    db: Session,
    known_catalog_skus: frozenset[str] | None = None,
) -> dict[str, Any]:
    status_index = build_status_index(db)
    duplicate_map = status_index["duplicateSkus"]
    rows = db.scalars(select(CartItem).order_by(CartItem.supplier_display, CartItem.id)).all()

    cat_idx = get_active_catalog_index()
    cat_skus = known_catalog_skus if known_catalog_skus is not None else cat_idx.known_skus
    dflts = load_stock_import_defaults()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()

    serialized = [
        _serialize_cart_item(
            r,
            duplicate_map,
            status_index,
            known_catalog_skus=cat_skus,
            catalog_index=cat_idx,
            defaults=dflts,
            xml_index=x_idx,
            dict_config=d_cfg,
        )
        for r in rows
    ]
    grouped: dict[str, dict[str, Any]] = {}
    on_order_conflicts: list[dict[str, Any]] = []

    for item in serialized:
        skey = item["supplierKey"]
        grp = grouped.get(skey)
        if not grp:
            grp = {
                "supplierKey": skey,
                "supplierDisplay": item["supplierDisplay"],
                "itemCount": 0,
                "totalUnits": 0,
                "totalCost": 0.0,
                "overRecommendedCount": 0,
                "onOrderConflictCount": 0,
                "newItemCount": 0,
                "supplierLinkCount": 0,
                "items": [],
            }
            grouped[skey] = grp
        grp["items"].append(item)
        grp["itemCount"] += 1
        grp["totalUnits"] += item["orderedQty"]
        grp["totalCost"] = round(grp["totalCost"] + item["orderedQty"] * item["unitPrice"], 2)
        if item["isOverRecommended"]:
            grp["overRecommendedCount"] += 1
        if item["onOrderQty"] > 0:
            grp["onOrderConflictCount"] += 1
            on_order_conflicts.append(item)
        if item["needsStockImport"]:
            grp["newItemCount"] += 1
        if item["isSameBrandDuplicate"]:
            grp["supplierLinkCount"] += 1

    suppliers_list = sorted(grouped.values(), key=lambda g: g["supplierDisplay"].lower())
    return {
        "suppliers": suppliers_list,
        "items": serialized,
        "totalItems": len(serialized),
        "totalUnits": sum(i["orderedQty"] for i in serialized),
        "totalCost": round(sum(i["orderedQty"] * i["unitPrice"] for i in serialized), 2),
        "newItemCount": sum(1 for i in serialized if i["needsStockImport"]),
        "supplierLinkCount": sum(1 for i in serialized if i["isSameBrandDuplicate"]),
        "onOrderConflicts": on_order_conflicts,
        "statusIndex": status_index,
    }


def add_cart_items(db: Session, payload_items: list[dict[str, Any]], confirmation: dict[str, Any] | None = None) -> dict[str, Any]:
    if not payload_items:
        raise HTTPException(status_code=400, detail="At least one item is required")

    confirmed_by: str | None = None
    is_special_order = False
    is_confirmed = False
    if confirmation:
        name = str(confirmation.get("confirmedBy") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Your name is required to confirm a double order")
        confirmed_by = name
        is_special_order = bool(confirmation.get("isSpecialOrder", False))
        is_confirmed = True

    deltas: list[dict[str, Any]] = []
    now = _utcnow()

    for raw in payload_items:
        qty = int(raw.get("orderedQty") or 0)
        if qty < 1:
            raise HTTPException(status_code=400, detail="Order quantity must be at least 1")

        item_no = str(raw.get("itemNo") or "").strip()
        sku = str(raw.get("sku") or item_no).strip()
        if not sku:
            raise HTTPException(status_code=400, detail="Item SKU is required")

        is_alt = bool(raw.get("isAlternative", False))
        is_new_item = bool(raw.get("isNewItem", False))
        supplier_raw = str(raw.get("supplierRaw") or raw.get("supplier") or "").strip()
        supplier_key, supplier_display = _normalize_supplier_for_export(supplier_raw)

        existing = db.scalar(
            select(CartItem).where(
                CartItem.supplier_key == supplier_key,
                CartItem.sku == sku,
                CartItem.is_alternative == is_alt,
            )
        )

        if existing:
            prev_qty = existing.ordered_qty
            existing.ordered_qty = prev_qty + qty
            existing.unit_price = float(raw.get("unitPrice") if raw.get("unitPrice") is not None else existing.unit_price)
            existing.is_new_item = existing.is_new_item or is_new_item
            existing.updated_at = now
            if is_confirmed:
                existing.double_order_confirmed = True
                existing.confirmed_by = confirmed_by
                existing.is_special_order = existing.is_special_order or is_special_order
                existing.confirmed_at = now
            db.flush()
            deltas.append({"cartItemId": existing.id, "addedQty": qty, "wasCreated": False})
        else:
            row = CartItem(
                item_no=item_no or sku,
                sku=sku,
                source_item_no=raw.get("sourceItemNo"),
                is_alternative=is_alt,
                is_new_item=is_new_item,
                group_id=raw.get("groupId"),
                description=str(raw.get("description") or ""),
                supplier_raw=supplier_raw or supplier_display,
                supplier_key=supplier_key,
                supplier_display=supplier_display,
                cat=str(raw.get("cat") or "—"),
                unit_price=float(raw.get("unitPrice") or 0.0),
                in_stock=float(raw.get("inStock") or 0.0),
                average_sales=float(raw.get("averageSales") or 0.0),
                monthly_sales_json=json.dumps(raw.get("monthlySales") or []),
                outlier_indices_json=json.dumps(raw.get("outlierIndices") or []),
                margin=float(raw.get("margin") or 0.0),
                last_purchased=str(raw.get("lastPurchased") or ""),
                last_sold=str(raw.get("lastSold") or ""),
                image_url=raw.get("imageUrl"),
                ordered_qty=qty,
                calculated_recommended_qty=int(raw.get("calculatedRecommendedQty") or 0),
                double_order_confirmed=is_confirmed,
                confirmed_by=confirmed_by if is_confirmed else None,
                is_special_order=is_special_order if is_confirmed else False,
                confirmed_at=now if is_confirmed else None,
            )
            db.add(row)
            db.flush()
            deltas.append({"cartItemId": row.id, "addedQty": qty, "wasCreated": True})

    db.commit()
    return {"cart": get_cart_response(db), "undoDeltas": deltas}


def undo_cart_add(db: Session, deltas: list[dict[str, Any]]) -> dict[str, Any]:
    for d in deltas:
        cart_id = int(d.get("cartItemId", 0))
        added_qty = int(d.get("addedQty", 0))
        was_created = bool(d.get("wasCreated", False))
        row = db.get(CartItem, cart_id)
        if not row:
            continue
        if was_created or row.ordered_qty <= added_qty:
            db.delete(row)
        else:
            row.ordered_qty -= added_qty
    db.commit()
    return get_cart_response(db)


def update_cart_item_qty(db: Session, item_id: int, qty: int) -> dict[str, Any]:
    if qty < 1:
        raise HTTPException(status_code=400, detail="Quantity must be at least 1")
    row = db.get(CartItem, item_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cart item not found")
    row.ordered_qty = qty
    row.updated_at = _utcnow()
    db.commit()
    return get_cart_response(db)


def remove_cart_item(db: Session, item_id: int) -> dict[str, Any]:
    row = db.get(CartItem, item_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cart item not found")
    db.delete(row)
    db.commit()
    return get_cart_response(db)


def clear_cart(db: Session) -> dict[str, Any]:
    db.query(CartItem).delete()
    db.commit()
    return get_cart_response(db)


def checkout_supplier(db: Session, supplier_key: str) -> dict[str, Any]:
    rows = db.scalars(
        select(CartItem)
        .where(CartItem.supplier_key == supplier_key)
        .order_by(CartItem.id)
    ).all()
    if not rows:
        raise HTTPException(status_code=404, detail="No cart items found for this supplier")

    supplier_display = rows[0].supplier_display
    ticket_number = _next_ticket_number(db, "DRAFT")

    ticket = OrderTicket(
        ticket_number=ticket_number,
        po_number=None,
        supplier_key=supplier_key,
        supplier_display=supplier_display,
        status="pending_po",
        ticket_kind="standard",
    )
    db.add(ticket)
    db.flush()

    for row in rows:
        ticket_item = OrderTicketItem(
            ticket_id=ticket.id,
            item_no=row.item_no,
            sku=row.sku,
            source_item_no=row.source_item_no,
            is_alternative=row.is_alternative,
            is_new_item=row.is_new_item,
            group_id=row.group_id,
            description=row.description,
            supplier_raw=row.supplier_raw,
            cat=row.cat,
            unit_price=row.unit_price,
            in_stock=row.in_stock,
            average_sales=row.average_sales,
            monthly_sales_json=row.monthly_sales_json,
            outlier_indices_json=row.outlier_indices_json,
            margin=row.margin,
            last_purchased=row.last_purchased,
            last_sold=row.last_sold,
            image_url=row.image_url,
            original_ordered_qty=row.ordered_qty,
            current_qty=row.ordered_qty,
            calculated_recommended_qty=row.calculated_recommended_qty,
            double_order_confirmed=row.double_order_confirmed,
            confirmed_by=row.confirmed_by,
            is_special_order=row.is_special_order,
            confirmed_at=row.confirmed_at,
        )
        db.add(ticket_item)
        db.delete(row)

    total_units = sum(r.ordered_qty for r in rows)
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="checkout",
            from_status=None,
            to_status="pending_po",
            summary=f"Checked out {ticket_number} for {supplier_display} ({len(rows)} items, {total_units} units) — awaiting PO PDF upload",
        )
    )
    db.commit()

    return get_ticket_detail(db, ticket.id)


def _resolve_item_export_routing(
    sku: str,
    is_alternative: bool,
    source_item_no: str | None,
    is_new_item: bool,
    description: str,
    supplier_key: str,
    catalog_index: CatalogIndex,
    xml_index: dict[str, dict[str, Any]],
    dict_config: dict[str, Any],
    known_catalog_skus: frozenset[str] | None = None,
) -> tuple[str, bool]:
    """Return (po_export_item_no, needs_stock_import) for a cart or ticket item."""
    dup_item_no = resolve_same_brand_duplicate(
        sku=sku,
        is_alternative=is_alternative,
        source_item_no=source_item_no,
        description=description,
        supplier_key=supplier_key,
        catalog_index=catalog_index,
        xml_index=xml_index,
        config=dict_config,
    )
    if dup_item_no:
        return dup_item_no, False
    cat_skus = known_catalog_skus if known_catalog_skus is not None else catalog_index.known_skus
    needs_import = is_item_missing_from_catalog(sku, is_new_item, cat_skus)
    return sku, needs_import


def export_ticket_po_csv(db: Session, ticket_id: int) -> tuple[str, str]:
    ticket = db.scalar(
        select(OrderTicket)
        .options(selectinload(OrderTicket.items))
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")

    cat_idx = get_active_catalog_index()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()

    export_rows = []
    for item in ticket.items:
        if item.current_qty <= 0:
            continue
        po_item_no, _ = _resolve_item_export_routing(
            sku=item.sku,
            is_alternative=item.is_alternative,
            source_item_no=item.source_item_no,
            is_new_item=item.is_new_item,
            description=item.description,
            supplier_key=ticket.supplier_key,
            catalog_index=cat_idx,
            xml_index=x_idx,
            dict_config=d_cfg,
        )
        export_rows.append(
            {
                "itemNo": po_item_no,
                "recommendedQty": item.current_qty,
                "cost": item.unit_price,
            }
        )
    csv_text = export_reorder_csv(export_rows)
    stem = _sanitize_supplier_filename(ticket.supplier_display)
    label = ticket.po_number or ticket.ticket_number
    filename = f"{stem}-{label}.csv"
    return filename, csv_text


def _cart_item_to_import_dict(item: CartItem) -> dict[str, Any]:
    return {
        "sku": item.sku,
        "itemNo": item.item_no,
        "description": item.description,
        "cat": item.cat,
        "unitPrice": item.unit_price,
        "supplierKey": item.supplier_key,
        "supplierDisplay": item.supplier_display,
        "supplierRaw": item.supplier_raw,
    }


def _ticket_item_to_import_dict(item: OrderTicketItem, ticket: OrderTicket) -> dict[str, Any]:
    return {
        "sku": item.sku,
        "itemNo": item.item_no,
        "description": item.description,
        "cat": item.cat,
        "unitPrice": item.unit_price,
        "supplierKey": ticket.supplier_key,
        "supplierDisplay": ticket.supplier_display,
        "supplierRaw": item.supplier_raw,
    }


def export_ticket_stock_import_csv(
    db: Session,
    ticket_id: int,
    known_catalog_skus: frozenset[str] | None = None,
) -> tuple[str, bytes]:
    ticket = db.scalar(
        select(OrderTicket)
        .options(selectinload(OrderTicket.items))
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")

    cat_idx = get_active_catalog_index()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()
    new_items = []
    for item in ticket.items:
        if item.current_qty <= 0:
            continue
        _, needs_import = _resolve_item_export_routing(
            sku=item.sku,
            is_alternative=item.is_alternative,
            source_item_no=item.source_item_no,
            is_new_item=item.is_new_item,
            description=item.description,
            supplier_key=ticket.supplier_key,
            catalog_index=cat_idx,
            xml_index=x_idx,
            dict_config=d_cfg,
            known_catalog_skus=known_catalog_skus,
        )
        if needs_import:
            new_items.append(_ticket_item_to_import_dict(item, ticket))
    if not new_items:
        raise HTTPException(status_code=400, detail="No new item codes found on this ticket")

    csv_bytes = export_stock_import_csv(new_items)
    stem = _sanitize_supplier_filename(ticket.supplier_display)
    label = ticket.po_number or ticket.ticket_number
    return f"StockImport-{stem}-{label}.csv", csv_bytes


def export_cart_stock_import_csv(
    db: Session,
    supplier_key: str | None = None,
    known_catalog_skus: frozenset[str] | None = None,
) -> tuple[str, bytes]:
    stmt = select(CartItem).order_by(CartItem.supplier_display, CartItem.id)
    if supplier_key:
        stmt = stmt.where(CartItem.supplier_key == supplier_key)
    rows = db.scalars(stmt).all()

    cat_idx = get_active_catalog_index()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()
    new_items = []
    for r in rows:
        if r.ordered_qty <= 0:
            continue
        _, needs_import = _resolve_item_export_routing(
            sku=r.sku,
            is_alternative=r.is_alternative,
            source_item_no=r.source_item_no,
            is_new_item=r.is_new_item,
            description=r.description,
            supplier_key=r.supplier_key,
            catalog_index=cat_idx,
            xml_index=x_idx,
            dict_config=d_cfg,
            known_catalog_skus=known_catalog_skus,
        )
        if needs_import:
            new_items.append(_cart_item_to_import_dict(r))
    if not new_items:
        raise HTTPException(status_code=400, detail="No new item codes found in cart")

    csv_bytes = export_stock_import_csv(new_items)
    if supplier_key and rows:
        stem = _sanitize_supplier_filename(rows[0].supplier_display)
        return f"StockImport-{stem}-Cart.csv", csv_bytes
    return "StockImport-All-Cart.csv", csv_bytes


def export_cart_all_po_zip(
    db: Session,
    known_catalog_skus: frozenset[str] | None = None,
) -> tuple[str, bytes]:
    rows = db.scalars(
        select(CartItem)
        .where(CartItem.ordered_qty > 0)
        .order_by(CartItem.supplier_display, CartItem.id)
    ).all()
    if not rows:
        raise HTTPException(status_code=400, detail="Cart has no orderable items to export")

    cat_idx = get_active_catalog_index()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()
    grouped: dict[str, list[CartItem]] = {}
    for r in rows:
        grouped.setdefault(r.supplier_key, []).append(r)

    buf = io.BytesIO()
    used_stems: dict[str, int] = {}
    new_import_items: list[dict[str, Any]] = []

    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for _skey, supplier_rows in grouped.items():
            po_rows = []
            for it in supplier_rows:
                po_item_no, needs_import = _resolve_item_export_routing(
                    sku=it.sku,
                    is_alternative=it.is_alternative,
                    source_item_no=it.source_item_no,
                    is_new_item=it.is_new_item,
                    description=it.description,
                    supplier_key=it.supplier_key,
                    catalog_index=cat_idx,
                    xml_index=x_idx,
                    dict_config=d_cfg,
                    known_catalog_skus=known_catalog_skus,
                )
                po_rows.append(
                    {
                        "itemNo": po_item_no,
                        "recommendedQty": it.ordered_qty,
                        "cost": it.unit_price,
                    }
                )
                if needs_import:
                    new_import_items.append(_cart_item_to_import_dict(it))
            stem = _sanitize_supplier_filename(supplier_rows[0].supplier_display)
            stem_l = stem.lower()
            count = used_stems.get(stem_l, 0) + 1
            used_stems[stem_l] = count
            filename = f"{stem}.csv" if count == 1 else f"{stem}_{count}.csv"
            zf.writestr(filename, export_reorder_csv(po_rows))

        if new_import_items:
            zf.writestr("StockImport-NewItems.csv", export_stock_import_csv(new_import_items))

    return "cart-all-po-csvs.zip", buf.getvalue()


def export_orders_all_po_zip(
    db: Session,
    scope: str = "active",
    ticket_ids: list[int] | None = None,
    known_catalog_skus: frozenset[str] | None = None,
) -> tuple[str, bytes]:
    stmt = (
        select(OrderTicket)
        .options(selectinload(OrderTicket.items))
        .where(OrderTicket.ticket_kind == "standard")
        .order_by(OrderTicket.created_at.desc(), OrderTicket.id.desc())
    )
    if ticket_ids:
        stmt = stmt.where(OrderTicket.id.in_(ticket_ids))
    elif scope == "pending_po":
        stmt = stmt.where(OrderTicket.status == "pending_po")
    elif scope == "active":
        stmt = stmt.where(OrderTicket.status.in_(ACTIVE_ON_ORDER_STATUSES))
    else:
        raise HTTPException(status_code=400, detail=f"Invalid export scope '{scope}'")

    tickets = db.scalars(stmt).all()
    orderable_tickets = [
        t for t in tickets if any(it.current_qty > 0 for it in t.items)
    ]
    if not orderable_tickets:
        raise HTTPException(status_code=400, detail="No orderable tickets found to export")

    cat_idx = get_active_catalog_index()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()
    buf = io.BytesIO()
    used_names: dict[str, int] = {}
    new_import_items: list[dict[str, Any]] = []

    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for t in orderable_tickets:
            po_rows = []
            for it in t.items:
                if it.current_qty <= 0:
                    continue
                po_item_no, needs_import = _resolve_item_export_routing(
                    sku=it.sku,
                    is_alternative=it.is_alternative,
                    source_item_no=it.source_item_no,
                    is_new_item=it.is_new_item,
                    description=it.description,
                    supplier_key=t.supplier_key,
                    catalog_index=cat_idx,
                    xml_index=x_idx,
                    dict_config=d_cfg,
                    known_catalog_skus=known_catalog_skus,
                )
                po_rows.append(
                    {
                        "itemNo": po_item_no,
                        "recommendedQty": it.current_qty,
                        "cost": it.unit_price,
                    }
                )
                if needs_import:
                    new_import_items.append(_ticket_item_to_import_dict(it, t))
            stem = _sanitize_supplier_filename(t.supplier_display)
            label = _sanitize_supplier_filename(t.po_number or t.ticket_number)
            base = f"{stem}-{label}"
            base_l = base.lower()
            count = used_names.get(base_l, 0) + 1
            used_names[base_l] = count
            filename = f"{base}.csv" if count == 1 else f"{base}_{count}.csv"
            zf.writestr(filename, export_reorder_csv(po_rows))

        if new_import_items:
            zf.writestr("StockImport-NewItems.csv", export_stock_import_csv(new_import_items))

    zip_name = "pending-po-csvs.zip" if scope == "pending_po" else "orders-all-po-csvs.zip"
    return zip_name, buf.getvalue()


def _sanitize_upload_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._")
    return cleaned or "document.bin"


def upload_ticket_document(
    db: Session,
    ticket_id: int,
    filename: str,
    content_type: str | None,
    raw_bytes: bytes,
    doc_type: str,
    is_revision: bool = False,
    label: str | None = None,
    notes: str | None = None,
    uploaded_by: str | None = None,
    po_number: str | None = None,
    reconciliation: list[dict[str, Any]] | None = None,
    reconciliation_mode: str = "replace",
) -> dict[str, Any]:
    return upload_ticket_documents(
        db=db,
        ticket_id=ticket_id,
        uploads=[(filename, content_type, raw_bytes, label)],
        doc_type=doc_type,
        is_revision=is_revision,
        notes=notes,
        uploaded_by=uploaded_by,
        po_number=po_number,
        reconciliation=reconciliation,
        reconciliation_mode=reconciliation_mode,
    )


def upload_ticket_documents(
    db: Session,
    ticket_id: int,
    uploads: list[tuple[str, str | None, bytes, str | None]],
    doc_type: str,
    is_revision: bool = False,
    notes: str | None = None,
    uploaded_by: str | None = None,
    po_number: str | None = None,
    reconciliation: list[dict[str, Any]] | None = None,
    reconciliation_mode: str = "replace",
) -> dict[str, Any]:
    if doc_type not in VALID_DOC_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid document type '{doc_type}'")
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one document file is required")
    for _fname, _ctype, raw_bytes, _lbl in uploads:
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="Uploaded document is empty")
    if len(uploads) > 1 and (is_revision or doc_type not in ("quote", "sales_order")):
        raise HTTPException(
            status_code=400,
            detail="Multiple files can only be uploaded together for non-revision Quotes or Sales Orders",
        )
    mode = (reconciliation_mode or "replace").strip().lower()
    if mode not in ("replace", "accumulate", "finalize"):
        raise HTTPException(status_code=400, detail=f"Invalid reconciliation_mode '{reconciliation_mode}'")

    ticket = db.scalar(
        select(OrderTicket)
        .options(
            selectinload(OrderTicket.items),
            selectinload(OrderTicket.documents),
        )
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")
    if ticket.ticket_kind != "standard":
        raise HTTPException(status_code=400, detail="Documents can only be uploaded to standard order tickets")
    if ticket.status == "cancelled":
        raise HTTPException(status_code=400, detail="Cannot upload documents to a cancelled ticket")

    prev_status = ticket.status
    target_status = DOC_TARGET_STATUS.get(doc_type, prev_status)

    if not is_revision:
        if doc_type == "po" and prev_status != "pending_po":
            raise HTTPException(
                status_code=400,
                detail="PO PDF is already uploaded (mark as a revised document to upload a new PO version)",
            )
        if doc_type == "quote" and prev_status not in ("po_created", "quote_received", "dispatched"):
            if prev_status == "pending_po":
                raise HTTPException(
                    status_code=400,
                    detail="Supplier Quote can only be uploaded after the PO PDF is uploaded",
                )
            raise HTTPException(
                status_code=400,
                detail="Ticket is already booked in (mark as a revised document to upload a revised quote)",
            )
        if doc_type == "sales_order" and prev_status not in ("po_created", "quote_received", "dispatched"):
            if prev_status == "pending_po":
                raise HTTPException(
                    status_code=400,
                    detail="Sales Order can only be uploaded after the PO PDF is uploaded",
                )
            raise HTTPException(
                status_code=400,
                detail="Ticket is already booked in (mark as a revised document to upload a revised sales order)",
            )
        if doc_type == "grv" and prev_status != "dispatched":
            raise HTTPException(
                status_code=400,
                detail="GRV can only be uploaded from Dispatched for Delivery (or mark as revised)",
            )
    else:
        if doc_type in DOC_TARGET_STATUS:
            has_existing_doc = any(d.doc_type == doc_type for d in ticket.documents)
            current_rank = STAGE_ORDER.get(prev_status, 0)
            target_rank = STAGE_ORDER.get(target_status, 0)
            if current_rank < target_rank and not has_existing_doc:
                raise HTTPException(
                    status_code=400,
                    detail="Revised document rollback is only allowed for a stage the ticket has reached",
                )

    resolved_po: str | None = None
    if doc_type == "po":
        first_fname, _first_ctype, first_bytes, _first_lbl = uploads[0]
        resolved_po = (po_number or "").strip() or extract_po_number_from_pdf(first_bytes, first_fname)
        if not resolved_po:
            raise HTTPException(
                status_code=400,
                detail="PO number is required (could not auto-detect from PDF; please enter it manually)",
            )
        conflict = db.scalar(
            select(OrderTicket).where(
                OrderTicket.id != ticket.id,
                OrderTicket.status != "cancelled",
                or_(
                    OrderTicket.po_number == resolved_po,
                    OrderTicket.ticket_number == resolved_po,
                ),
            )
        )
        if conflict:
            raise HTTPException(
                status_code=400,
                detail=f"PO number '{resolved_po}' is already used by another active ticket",
            )
        ticket.po_number = resolved_po
        ticket_num_taken = db.scalar(
            select(OrderTicket).where(
                OrderTicket.id != ticket.id,
                OrderTicket.ticket_number == resolved_po,
            )
        )
        if not ticket_num_taken:
            ticket.ticket_number = resolved_po

    # Validate reconciliation before writing files to disk
    items_by_id = {it.id: it for it in ticket.items}
    shortfall_entries: list[tuple[OrderTicketItem, int, str]] = []

    if doc_type == "quote" and reconciliation:
        for entry in reconciliation:
            item_id = int(entry.get("itemId", 0))
            item = items_by_id.get(item_id)
            if not item:
                continue
            if mode == "replace":
                quoted_qty = int(entry.get("quotedQty", item.current_qty))
                if quoted_qty < 0:
                    raise HTTPException(status_code=400, detail="Quoted quantity cannot be negative")
                if quoted_qty > item.current_qty:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Quote quantity for {item.sku} ({quoted_qty}) cannot exceed current quantity ({item.current_qty})",
                    )
                if quoted_qty < item.current_qty:
                    diff = item.current_qty - quoted_qty
                    reason = str(entry.get("reason") or "Lower quantity on supplier quote").strip()
                    item.quoted_qty = quoted_qty
                    item.current_qty = quoted_qty
                    item.qty_lowered_by_quote = True
                    item.shortfall_qty = (item.shortfall_qty or 0) + diff
                    item.shortfall_reason = reason
                    shortfall_entries.append((item, diff, reason))
                else:
                    item.quoted_qty = quoted_qty
            else:
                added_qty = int(entry.get("quotedQty", 0))
                if added_qty < 0:
                    raise HTTPException(status_code=400, detail="Quoted quantity cannot be negative")
                new_total = (item.quoted_qty or 0) + added_qty
                if new_total > item.current_qty:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Combined quoted quantity for {item.sku} ({new_total}) cannot exceed current quantity ({item.current_qty})",
                    )
                item.quoted_qty = new_total
                if mode == "finalize" and new_total < item.current_qty:
                    diff = item.current_qty - new_total
                    reason = str(entry.get("reason") or "Lower quantity on supplier quote").strip()
                    item.current_qty = new_total
                    item.qty_lowered_by_quote = True
                    item.shortfall_qty = (item.shortfall_qty or 0) + diff
                    item.shortfall_reason = reason
                    shortfall_entries.append((item, diff, reason))

    elif doc_type == "grv":
        rec_map = {int(e.get("itemId", 0)): e for e in (reconciliation or [])}
        for item in ticket.items:
            if item.id in rec_map:
                entry = rec_map[item.id]
                received_qty = int(entry.get("receivedQty", item.current_qty))
                if received_qty < 0 or received_qty > item.current_qty:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Received quantity for {item.sku} must be between 0 and {item.current_qty}",
                    )
                item.received_qty = received_qty
                if received_qty < item.current_qty:
                    diff = item.current_qty - received_qty
                    default_reason = "Not received on GRV" if received_qty == 0 else "Short-shipped on GRV"
                    reason = str(entry.get("reason") or default_reason).strip()
                    item.shortfall_qty = diff
                    item.shortfall_reason = reason
                    shortfall_entries.append((item, diff, reason))
            else:
                item.received_qty = item.current_qty

    existing_non_rev_count = sum(
        1 for d in ticket.documents if d.doc_type == doc_type and not d.is_revision
    )
    max_ver = max((d.version for d in ticket.documents if d.doc_type == doc_type), default=0)

    ticket_dir = db_module.DOCUMENTS_DIR / str(ticket.id)
    ticket_dir.mkdir(parents=True, exist_ok=True)
    clean_notes = notes.strip() if notes else None
    clean_uploader = uploaded_by.strip() if uploaded_by else None

    uploaded_meta: list[tuple[int, int, str | None, str]] = []
    for idx, (fname, ctype, raw_bytes, item_label) in enumerate(uploads):
        ver = max_ver + idx + 1
        clean_label = (item_label or "").strip()[:128] or None
        safe_name = _sanitize_upload_filename(fname)
        stored_filename = f"{uuid.uuid4().hex}_{safe_name}"
        (ticket_dir / stored_filename).write_bytes(raw_bytes)

        doc = TicketDocument(
            ticket_id=ticket.id,
            doc_type=doc_type,
            version=ver,
            is_revision=is_revision,
            label=clean_label,
            original_filename=fname or safe_name,
            stored_filename=stored_filename,
            content_type=ctype or "application/octet-stream",
            file_size=len(raw_bytes),
            notes=clean_notes,
            uploaded_by=clean_uploader,
        )
        db.add(doc)
        db.flush()
        seq_num = existing_non_rev_count + idx + 1
        uploaded_meta.append((ver, seq_num, clean_label, fname or safe_name))

    # Update stage (non-revisions only advance forward; revisions can roll back)
    if doc_type in DOC_TARGET_STATUS:
        if is_revision:
            ticket.status = target_status
        elif STAGE_ORDER.get(target_status, 0) > STAGE_ORDER.get(prev_status, 0):
            ticket.status = target_status
    ticket.updated_at = _utcnow()

    created_action_ticket_id: int | None = None
    if shortfall_entries:
        action_reason = "quote_shortfall" if doc_type == "quote" else "grv_shortfall"
        ar_number = _next_ticket_number(db, "AR")
        ar_ticket = OrderTicket(
            ticket_number=ar_number,
            supplier_key=ticket.supplier_key,
            supplier_display=ticket.supplier_display,
            status="po_created" if doc_type == "quote" else "booked_in",
            ticket_kind="action_required",
            parent_ticket_id=ticket.id,
            action_reason=action_reason,
            resolved=False,
        )
        db.add(ar_ticket)
        db.flush()
        for src_item, diff, reason in shortfall_entries:
            db.add(
                OrderTicketItem(
                    ticket_id=ar_ticket.id,
                    item_no=src_item.item_no,
                    sku=src_item.sku,
                    source_item_no=src_item.source_item_no,
                    is_alternative=src_item.is_alternative,
                    group_id=src_item.group_id,
                    description=src_item.description,
                    supplier_raw=src_item.supplier_raw,
                    cat=src_item.cat,
                    unit_price=src_item.unit_price,
                    in_stock=src_item.in_stock,
                    average_sales=src_item.average_sales,
                    monthly_sales_json=src_item.monthly_sales_json,
                    outlier_indices_json=src_item.outlier_indices_json,
                    margin=src_item.margin,
                    last_purchased=src_item.last_purchased,
                    last_sold=src_item.last_sold,
                    image_url=src_item.image_url,
                    original_ordered_qty=src_item.original_ordered_qty,
                    current_qty=diff,
                    calculated_recommended_qty=src_item.calculated_recommended_qty,
                    shortfall_qty=diff,
                    shortfall_reason=reason,
                )
            )
        db.add(
            TicketEvent(
                ticket_id=ar_ticket.id,
                event_type="action_created",
                from_status=None,
                to_status=ar_ticket.status,
                summary=f"Auto-created from {ticket.ticket_number} ({action_reason}): {len(shortfall_entries)} shortfall line(s)",
                actor_name=uploaded_by,
            )
        )
        created_action_ticket_id = ar_ticket.id

    label_map = {
        "po": "PO Document",
        "quote": "Supplier Quote",
        "sales_order": "Sales Order",
        "grv": "GRV",
    }
    plural_map = {
        "quote": "Supplier Quotes",
        "sales_order": "Sales Orders",
    }
    if len(uploaded_meta) == 1:
        next_ver, seq_num, item_label, fname = uploaded_meta[0]
        label_suffix = f" [{item_label}]" if item_label else ""
        if is_revision:
            summary = f"Uploaded Revised {label_map[doc_type]} v{next_ver}{label_suffix} ({fname})"
        elif doc_type in ("quote", "sales_order"):
            add_prefix = "additional " if existing_non_rev_count > 0 else ""
            summary = f"Uploaded {add_prefix}{label_map[doc_type]} #{seq_num}{label_suffix} ({fname})"
        else:
            summary = f"Uploaded {label_map[doc_type]} v{next_ver}{label_suffix} ({fname})"
    else:
        add_prefix = "additional " if existing_non_rev_count > 0 else ""
        parts = [
            f"#{seq_num}{f' [{lbl}]' if lbl else ''} {fname}"
            for _ver, seq_num, lbl, fname in uploaded_meta
        ]
        summary = f"Uploaded {len(uploaded_meta)} {add_prefix}{plural_map[doc_type]} ({', '.join(parts)})"
    if resolved_po:
        summary += f" — PO #{resolved_po}"
    if doc_type == "quote" and reconciliation and mode == "accumulate":
        summary += " — partial quote quantities recorded"
    if shortfall_entries:
        summary += f" — {len(shortfall_entries)} shortfall item(s) flagged"

    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="document_revision" if is_revision else "document_uploaded",
            from_status=prev_status,
            to_status=ticket.status,
            summary=summary,
            actor_name=uploaded_by,
        )
    )
    db.commit()
    db.expire_all()

    detail = get_ticket_detail(db, ticket.id)
    if created_action_ticket_id is not None:
        detail["createdActionTicketId"] = created_action_ticket_id
    return detail


def get_document_file(db: Session, ticket_id: int, doc_id: int) -> tuple[TicketDocument, Path]:
    doc = db.scalar(
        select(TicketDocument).where(
            TicketDocument.id == doc_id,
            TicketDocument.ticket_id == ticket_id,
        )
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    file_path = db_module.DOCUMENTS_DIR / str(ticket_id) / doc.stored_filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Stored document file missing on disk")
    return doc, file_path


def cancel_ticket(db: Session, ticket_id: int, reason: str | None = None) -> dict[str, Any]:
    ticket = db.get(OrderTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")
    if ticket.status == "cancelled":
        return get_ticket_detail(db, ticket_id)

    prev_status = ticket.status
    ticket.status = "cancelled"
    ticket.cancelled_at = _utcnow()
    ticket.updated_at = _utcnow()
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="cancelled",
            from_status=prev_status,
            to_status="cancelled",
            summary=f"Ticket cancelled{f': {reason}' if reason else ''}",
        )
    )
    db.commit()
    db.expire_all()
    return get_ticket_detail(db, ticket_id)


def delete_cancelled_ticket(db: Session, ticket_id: int) -> None:
    ticket = db.get(OrderTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")
    if ticket.status != "cancelled":
        raise HTTPException(
            status_code=400,
            detail="Only cancelled tickets can be permanently deleted",
        )
    ticket_dir = db_module.DOCUMENTS_DIR / str(ticket_id)
    db.delete(ticket)
    db.commit()
    if ticket_dir.exists():
        shutil.rmtree(ticket_dir, ignore_errors=True)


def resolve_action_ticket(db: Session, ticket_id: int, note: str | None = None) -> dict[str, Any]:
    ticket = db.get(OrderTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.ticket_kind != "action_required":
        raise HTTPException(status_code=400, detail="Only Action Required tickets can be resolved")
    ticket.resolved = True
    ticket.resolved_note = note.strip() if note else "Marked resolved"
    ticket.resolved_at = _utcnow()
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="action_resolved",
            from_status=ticket.status,
            to_status=ticket.status,
            summary=ticket.resolved_note,
        )
    )
    db.commit()
    db.expire_all()
    return get_ticket_detail(db, ticket_id)


def readd_shortfall_to_cart(db: Session, ticket_id: int) -> dict[str, Any]:
    ticket = db.scalar(
        select(OrderTicket)
        .options(selectinload(OrderTicket.items))
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.ticket_kind != "action_required":
        raise HTTPException(status_code=400, detail="Only Action Required tickets can re-add shortfalls")

    payload_items = [
        {
            "itemNo": it.item_no,
            "sku": it.sku,
            "sourceItemNo": it.source_item_no,
            "isAlternative": it.is_alternative,
            "groupId": it.group_id,
            "description": it.description,
            "supplierRaw": it.supplier_raw or ticket.supplier_display,
            "cat": it.cat,
            "unitPrice": it.unit_price,
            "inStock": it.in_stock,
            "averageSales": it.average_sales,
            "monthlySales": _safe_json_loads(it.monthly_sales_json, []),
            "outlierIndices": _safe_json_loads(it.outlier_indices_json, []),
            "margin": it.margin,
            "lastPurchased": it.last_purchased,
            "lastSold": it.last_sold,
            "imageUrl": it.image_url,
            "orderedQty": it.shortfall_qty or it.current_qty,
            "calculatedRecommendedQty": it.calculated_recommended_qty,
        }
        for it in ticket.items
        if (it.shortfall_qty or it.current_qty) > 0
    ]
    if not payload_items:
        raise HTTPException(status_code=400, detail="No shortfall quantities to re-add")

    add_res = add_cart_items(db, payload_items)
    ticket.resolved = True
    ticket.resolved_note = "Re-added shortfall items to shared cart"
    ticket.resolved_at = _utcnow()
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="action_readded",
            from_status=ticket.status,
            to_status=ticket.status,
            summary="Shortfall items re-added to shared cart",
        )
    )
    db.commit()
    return {"cart": add_res["cart"], "ticket": get_ticket_detail(db, ticket.id)}


def get_orders_dashboard(db: Session) -> dict[str, Any]:
    status_index = build_status_index(db)
    duplicate_map = status_index["duplicateSkus"]

    all_tickets = db.scalars(
        select(OrderTicket)
        .options(
            selectinload(OrderTicket.items),
            selectinload(OrderTicket.documents),
            selectinload(OrderTicket.events),
        )
        .order_by(OrderTicket.created_at.desc(), OrderTicket.id.desc())
    ).all()

    action_required: list[dict[str, Any]] = []
    active_by_stage: dict[str, list[dict[str, Any]]] = {
        "pending_po": [],
        "po_created": [],
        "quote_received": [],
        "dispatched": [],
    }
    booked_in: list[dict[str, Any]] = []
    cancelled: list[dict[str, Any]] = []

    supplier_agg: dict[str, dict[str, Any]] = {}
    all_on_order_items = 0
    all_on_order_units = 0
    all_on_order_cost = 0.0
    all_on_order_ticket_count = 0

    for t in all_tickets:
        ser = _serialize_ticket(t, duplicate_map, include_details=False)
        if t.ticket_kind == "action_required":
            if not t.resolved and t.status != "cancelled":
                action_required.append(ser)
            elif t.status == "cancelled":
                cancelled.append(ser)
            continue

        if t.status == "cancelled":
            cancelled.append(ser)
        elif t.status == "booked_in":
            booked_in.append(ser)
        elif t.status in active_by_stage:
            active_by_stage[t.status].append(ser)

            all_on_order_ticket_count += 1
            all_on_order_items += ser["itemCount"]
            all_on_order_units += ser["totalUnits"]
            all_on_order_cost = round(all_on_order_cost + ser["totalCost"], 2)

            sup = supplier_agg.setdefault(
                t.supplier_key,
                {
                    "supplierKey": t.supplier_key,
                    "supplierDisplay": t.supplier_display,
                    "ticketCount": 0,
                    "itemCount": 0,
                    "totalUnits": 0,
                    "totalCost": 0.0,
                    "hasDuplicateSkus": False,
                },
            )
            sup["ticketCount"] += 1
            sup["itemCount"] += ser["itemCount"]
            sup["totalUnits"] += ser["totalUnits"]
            sup["totalCost"] = round(sup["totalCost"] + ser["totalCost"], 2)
            if ser["hasDuplicateSkus"]:
                sup["hasDuplicateSkus"] = True

    return {
        "actionRequired": action_required,
        "activeByStage": active_by_stage,
        "bookedIn": booked_in,
        "cancelled": cancelled,
        "allOnOrderSummary": {
            "ticketCount": all_on_order_ticket_count,
            "itemCount": all_on_order_items,
            "totalUnits": all_on_order_units,
            "totalCost": all_on_order_cost,
        },
        "supplierOnOrderSummaries": sorted(
            supplier_agg.values(), key=lambda s: s["supplierDisplay"].lower()
        ),
        "statusIndex": status_index,
    }


def get_ticket_detail(db: Session, ticket_id: int) -> dict[str, Any]:
    status_index = build_status_index(db)
    duplicate_map = status_index["duplicateSkus"]
    ticket = db.scalar(
        select(OrderTicket)
        .options(
            selectinload(OrderTicket.items),
            selectinload(OrderTicket.documents),
            selectinload(OrderTicket.events),
        )
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")
    return _serialize_ticket(ticket, duplicate_map, include_details=True)


def get_all_on_order_detail(db: Session, supplier_key: str | None = None) -> dict[str, Any]:
    status_index = build_status_index(db)
    duplicate_map = status_index["duplicateSkus"]

    stmt = (
        select(OrderTicket)
        .options(selectinload(OrderTicket.items))
        .where(
            OrderTicket.ticket_kind == "standard",
            OrderTicket.status.in_(ACTIVE_ON_ORDER_STATUSES),
        )
        .order_by(OrderTicket.created_at.desc(), OrderTicket.id.desc())
    )
    if supplier_key:
        stmt = stmt.where(OrderTicket.supplier_key == supplier_key)

    tickets = db.scalars(stmt).all()
    items: list[dict[str, Any]] = []
    for t in tickets:
        for it in t.items:
            if it.current_qty > 0:
                items.append(_serialize_ticket_item(it, t, duplicate_map))

    supplier_display = tickets[0].supplier_display if (supplier_key and tickets) else None
    return {
        "scope": "supplier" if supplier_key else "all",
        "supplierKey": supplier_key,
        "supplierDisplay": supplier_display,
        "ticketCount": len(tickets),
        "totalUnits": sum(i["currentQty"] for i in items),
        "totalCost": round(sum(i["currentQty"] * i["unitPrice"] for i in items), 2),
        "items": items,
    }
