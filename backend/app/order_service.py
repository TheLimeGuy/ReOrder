from __future__ import annotations

import io
import json
import math
import re
import shutil
import uuid
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as ET
from defusedxml import DefusedXmlException
from fastapi import HTTPException
from pypdf import PdfReader
from pypdf.errors import DependencyError, DeprecationError, FileNotDecryptedError, PyPdfError
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, selectinload

import app.db as db_module
from app.description_matcher import load_dictionary
from app.doc_parser import (
    MAX_PDF_PAGES,
    _read_xlsx_stdlib,
    evaluate_item_discrepancies,
    match_lines_to_ticket_items,
    parse_document_lines,
)
from app.models import (
    CartItem,
    OrderTicket,
    OrderTicketItem,
    TicketDiscrepancy,
    TicketDocument,
    TicketDocumentLine,
    TicketEvent,
)
from app.reorder import _normalize_supplier_for_export, _sanitize_supplier_filename, export_reorder_csv
from app.security import (
    DocumentSecurityError,
    _parse_http_url,
    resolve_contained_path,
    resolve_safe_download_spec,
    validate_uploaded_document,
)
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

MAX_QTY = 1_000_000
MAX_UNIT_PRICE = 100_000_000.0
MAX_METRIC_ABS = 100_000_000.0
_MAX_DB_RETRIES = 6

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
        if len(reader.pages) > MAX_PDF_PAGES:
            raise HTTPException(
                status_code=400,
                detail=f"PDF exceeds maximum allowed page count ({MAX_PDF_PAGES})",
            )
        for page in reader.pages[:3]:
            extracted = page.extract_text() or ""
            if extracted:
                text_chunks.append(extracted)
    except HTTPException:
        raise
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


def _validate_int_field(
    raw: Any,
    field: str,
    *,
    min_val: int = 0,
    max_val: int = MAX_QTY,
    default: int | None = None,
) -> int:
    if raw is None or raw == "":
        if default is not None:
            return default
        raise HTTPException(status_code=400, detail=f"{field} is required")
    if isinstance(raw, bool):
        raise HTTPException(status_code=400, detail=f"{field} must be an integer")
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, float):
        if not math.isfinite(raw) or not raw.is_integer():
            raise HTTPException(status_code=400, detail=f"{field} must be a finite integer")
        val = int(raw)
    else:
        s = str(raw).strip()
        try:
            val = int(s)
        except ValueError:
            try:
                fval = float(s)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"{field} must be an integer") from exc
            if not math.isfinite(fval) or not fval.is_integer():
                raise HTTPException(status_code=400, detail=f"{field} must be a finite integer")
            val = int(fval)
    if val < min_val or val > max_val:
        raise HTTPException(
            status_code=400,
            detail=f"{field} must be between {min_val} and {max_val}",
        )
    return val


def _validate_float_field(
    raw: Any,
    field: str,
    *,
    min_val: float | None = 0.0,
    max_val: float = MAX_UNIT_PRICE,
    default: float | None = None,
) -> float:
    if raw is None or raw == "":
        if default is not None:
            return default
        raise HTTPException(status_code=400, detail=f"{field} is required")
    if isinstance(raw, bool):
        raise HTTPException(status_code=400, detail=f"{field} must be numeric")
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"{field} must be numeric") from exc
    if not math.isfinite(val):
        raise HTTPException(status_code=400, detail=f"{field} must be a finite number")
    if min_val is not None and val < min_val:
        raise HTTPException(status_code=400, detail=f"{field} must be >= {min_val}")
    if abs(val) > max_val:
        raise HTTPException(status_code=400, detail=f"{field} exceeds maximum allowed bound")
    return val


def _validate_finite_num_list(raw: Any, field: str) -> list[float | int]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise HTTPException(status_code=400, detail=f"{field} must be an array")
    cleaned: list[float | int] = []
    for elem in raw:
        if isinstance(elem, bool) or not isinstance(elem, (int, float)):
            try:
                num = float(elem)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail=f"{field} must contain numbers") from exc
        else:
            num = float(elem)
        if not math.isfinite(num) or abs(num) > MAX_METRIC_ABS:
            raise HTTPException(status_code=400, detail=f"{field} must contain finite numbers")
        cleaned.append(elem if isinstance(elem, int) and not isinstance(elem, bool) else num)
    return cleaned


def _safe_json_loads(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except ValueError:
        return fallback


def _next_ticket_number(db: Session, prefix: str, offset: int = 0) -> str:
    existing = db.scalars(select(OrderTicket.ticket_number).where(OrderTicket.ticket_number.like(f"{prefix}-%"))).all()
    max_num = 0
    for code in existing:
        parts = code.split("-", 1)
        if len(parts) == 2 and parts[1].isdigit():
            max_num = max(max_num, int(parts[1]))
    return f"{prefix}-{max_num + 1 + offset:04d}"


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
    cat_idx = catalog_index if catalog_index is not None else get_active_catalog_index()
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
    needs_import = (not is_same_brand_dup) and is_item_missing_from_catalog(item.sku, item.is_new_item, cat_skus)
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
        "imageUrl": _parse_http_url(item.image_url),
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


def _serialize_document_line(line: TicketDocumentLine) -> dict[str, Any]:
    return {
        "id": line.id,
        "ticketId": line.ticket_id,
        "documentId": line.document_id,
        "ticketItemId": line.ticket_item_id,
        "docType": line.doc_type,
        "rawSku": line.raw_sku,
        "description": line.description,
        "qty": line.qty,
        "unitPrice": round(float(line.unit_price), 2) if line.unit_price is not None else None,
        "lineTotal": round(float(line.line_total), 2) if line.line_total is not None else None,
        "isUnexpected": line.is_unexpected,
        "matchMethod": line.match_method,
        "parseConfidence": line.parse_confidence,
        "createdAt": _iso(line.created_at),
    }


def _serialize_discrepancy(d: TicketDiscrepancy) -> dict[str, Any]:
    return {
        "id": d.id,
        "ticketId": d.ticket_id,
        "ticketItemId": d.ticket_item_id,
        "documentId": d.document_id,
        "docType": d.doc_type,
        "discrepancyType": d.discrepancy_type,
        "rawSku": d.raw_sku,
        "description": d.description,
        "expectedQty": d.expected_qty,
        "actualQty": d.actual_qty,
        "expectedUnitPrice": (round(float(d.expected_unit_price), 2) if d.expected_unit_price is not None else None),
        "actualUnitPrice": (round(float(d.actual_unit_price), 2) if d.actual_unit_price is not None else None),
        "priceDiff": round(float(d.price_diff), 2) if d.price_diff is not None else None,
        "priceDiffPct": round(float(d.price_diff_pct), 2) if d.price_diff_pct is not None else None,
        "note": d.note,
        "acknowledged": d.acknowledged,
        "acknowledgedBy": d.acknowledged_by,
        "acknowledgedNote": d.acknowledged_note,
        "acknowledgedAt": _iso(d.acknowledged_at),
        "createdAt": _iso(d.created_at),
        "updatedAt": _iso(d.updated_at),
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
    delivery_ctx: dict[str, Any] | None = None,
    item_discrepancies: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    sku_key = item.sku.strip().lower()
    refs = [r for r in duplicate_map.get(sku_key, []) if r.get("ticketId") != ticket.id]
    cat_idx = catalog_index if catalog_index is not None else get_active_catalog_index()
    cat_skus = known_catalog_skus if known_catalog_skus is not None else cat_idx.known_skus
    dflts = defaults if defaults is not None else load_stock_import_defaults()
    x_idx = xml_index if xml_index is not None else build_xml_metadata_index()
    d_cfg = dict_config if dict_config is not None else load_dictionary()
    existing_dup_item_no = resolve_same_brand_duplicate(
        sku=item.sku,
        is_alternative=item.is_alternative,
        source_item_no=item.source_item_no,
        description=item.description,
        supplier_key=ticket.supplier_key,
        catalog_index=cat_idx,
        xml_index=x_idx,
        config=d_cfg,
    )
    is_same_brand_dup = existing_dup_item_no is not None
    needs_import = (not is_same_brand_dup) and is_item_missing_from_catalog(item.sku, item.is_new_item, cat_skus)
    export_item_no = existing_dup_item_no or item.sku
    fincon_cat = ""
    fincon_desc = ""
    if needs_import:
        fincon_cat, fincon_desc = preview_item_fincon_fields(
            sku=item.sku,
            description=item.description,
            cat=item.cat,
            supplier_key=ticket.supplier_key,
            defaults=dflts,
            xml_index=x_idx,
            config=d_cfg,
        )
    discrepancies_out = (
        item_discrepancies
        if item_discrepancies is not None
        else [
            _serialize_discrepancy(d)
            for d in (getattr(ticket, "discrepancies", None) or [])
            if d.ticket_item_id == item.id
        ]
    )
    delivery_info = _compute_item_delivery_info(item, ticket, delivery_ctx=delivery_ctx)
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
        "imageUrl": _parse_http_url(item.image_url),
        "originalOrderedQty": item.original_ordered_qty,
        "currentQty": item.current_qty,
        "quotedQty": item.quoted_qty,
        "salesOrderQty": item.sales_order_qty,
        "receivedQty": item.received_qty,
        "quotedUnitPrice": (round(float(item.quoted_unit_price), 2) if item.quoted_unit_price is not None else None),
        "salesOrderUnitPrice": (
            round(float(item.sales_order_unit_price), 2) if item.sales_order_unit_price is not None else None
        ),
        "qtyLoweredByQuote": item.qty_lowered_by_quote,
        "discrepancies": discrepancies_out,
        **delivery_info,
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


def _extract_doc_short_ref(filename: str) -> str | None:
    m = re.search(r"(\d{6,10})", filename or "")
    return m.group(1) if m else None


def _doc_order_key(d: TicketDocument) -> tuple[datetime, int]:
    dt = (
        d.uploaded_at.replace(tzinfo=timezone.utc)
        if d.uploaded_at and d.uploaded_at.tzinfo is None
        else (d.uploaded_at or datetime.min.replace(tzinfo=timezone.utc))
    )
    return (dt, d.id)


def _latest_upstream_revision_key(documents: list[TicketDocument]) -> tuple[datetime, int] | None:
    return max(
        (_doc_order_key(d) for d in documents if d.is_revision and d.doc_type in ("po", "quote", "sales_order")),
        default=None,
    )


def _build_ticket_delivery_context(ticket: OrderTicket) -> dict[str, Any]:
    docs = list(getattr(ticket, "documents", None) or [])
    doc_lines = list(getattr(ticket, "document_lines", None) or [])

    active_so_docs = _active_docs_for_type(docs, "sales_order")
    active_so_by_id = {d.id: d for d in active_so_docs}
    so_seq_by_id: dict[int, int] = {d.id: idx + 1 for idx, d in enumerate(active_so_docs)}

    active_grv_docs = _active_docs_for_type(docs, "grv")
    latest_rev_key = _latest_upstream_revision_key(docs)
    if latest_rev_key is not None:
        active_grv_docs = [d for d in active_grv_docs if _doc_order_key(d) > latest_rev_key]
    active_grv_ids = {d.id for d in active_grv_docs}
    has_grv_doc = len(active_grv_docs) > 0

    so_sources_by_item: dict[int, list[dict[str, Any]]] = {}
    grv_qty_by_item: dict[int, int] = {}
    so_lines_exist = False
    grv_lines_exist = False

    for ln in doc_lines:
        if ln.doc_type == "sales_order" and ln.document_id in active_so_by_id:
            so_lines_exist = True
            if ln.ticket_item_id is not None and ln.qty > 0:
                d = active_so_by_id[ln.document_id]
                bo_note = d.notes if (d.notes and "backorder" in d.notes.lower()) else None
                so_sources_by_item.setdefault(ln.ticket_item_id, []).append(
                    {
                        "documentId": d.id,
                        "sequenceNumber": so_seq_by_id.get(d.id),
                        "label": d.label or _extract_doc_short_ref(d.original_filename),
                        "filename": d.original_filename,
                        "qty": ln.qty,
                        "backorderNote": bo_note,
                    }
                )
        elif ln.doc_type == "grv" and ln.document_id in active_grv_ids:
            grv_lines_exist = True
            if ln.ticket_item_id is not None:
                grv_qty_by_item[ln.ticket_item_id] = grv_qty_by_item.get(ln.ticket_item_id, 0) + max(0, ln.qty)

    return {
        "has_grv_doc": has_grv_doc,
        "so_lines_exist": so_lines_exist,
        "grv_lines_exist": grv_lines_exist,
        "so_sources_by_item": so_sources_by_item,
        "grv_qty_by_item": grv_qty_by_item,
    }


def _compute_item_delivery_info(
    item: OrderTicketItem,
    ticket: OrderTicket,
    delivery_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ctx = delivery_ctx if delivery_ctx is not None else _build_ticket_delivery_context(ticket)
    has_grv_doc = ctx["has_grv_doc"]
    so_lines_exist = ctx["so_lines_exist"]
    grv_lines_exist = ctx["grv_lines_exist"]
    so_sources = list(ctx["so_sources_by_item"].get(item.id, []))
    grv_line_qty = ctx["grv_qty_by_item"].get(item.id, 0)

    effective_grv_qty = (
        grv_line_qty
        if grv_lines_exist
        else (item.received_qty if (has_grv_doc and item.received_qty is not None) else 0)
    )
    so_qty = item.sales_order_qty
    pending_delivery_qty = max(0, (so_qty or 0) - effective_grv_qty) if so_qty is not None else 0

    delivery_status: str | None = None
    if so_qty is not None or grv_lines_exist:
        if grv_lines_exist and effective_grv_qty >= item.original_ordered_qty:
            delivery_status = "booked_in"
        elif (so_qty or 0) > 0:
            if any(s.get("backorderNote") for s in so_sources) and effective_grv_qty < (so_qty or 0):
                delivery_status = "backordered"
            elif has_grv_doc and effective_grv_qty < (so_qty or 0):
                delivery_status = "on_so_not_booked_in"
            elif not has_grv_doc:
                delivery_status = "dispatched_awaiting_delivery"
            else:
                delivery_status = "booked_in"
        elif so_lines_exist and (so_qty or 0) == 0:
            delivery_status = "missing_from_so"

    return {
        "salesOrderSources": so_sources,
        "grvQty": effective_grv_qty if (grv_lines_exist or has_grv_doc) else None,
        "pendingDeliveryQty": pending_delivery_qty,
        "deliveryStatus": delivery_status,
    }


def _serialize_ticket(
    ticket: OrderTicket,
    duplicate_map: dict[str, list[dict[str, Any]]],
    include_details: bool = True,
    known_catalog_skus: frozenset[str] | None = None,
    catalog_index: CatalogIndex | None = None,
    defaults: dict[str, Any] | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    dict_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cat_idx = catalog_index if catalog_index is not None else get_active_catalog_index()
    cat_skus = known_catalog_skus if known_catalog_skus is not None else cat_idx.known_skus
    dflts = defaults if defaults is not None else load_stock_import_defaults()
    x_idx = xml_index if xml_index is not None else build_xml_metadata_index()
    d_cfg = dict_config if dict_config is not None else load_dictionary()

    delivery_ctx = _build_ticket_delivery_context(ticket)
    discrepancies_list = [_serialize_discrepancy(d) for d in (getattr(ticket, "discrepancies", None) or [])]
    discrepancies_by_item: dict[int, list[dict[str, Any]]] = {}
    for d_ser in discrepancies_list:
        tid = d_ser.get("ticketItemId")
        if tid is not None:
            discrepancies_by_item.setdefault(tid, []).append(d_ser)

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
            delivery_ctx=delivery_ctx,
            item_discrepancies=discrepancies_by_item.get(it.id, []),
        )
        for it in ticket.items
    ]
    total_units = sum(it.current_qty for it in ticket.items)
    total_cost = round(sum(it.current_qty * it.unit_price for it in ticket.items), 2)
    total_shortfall = sum(it.shortfall_qty for it in ticket.items)
    has_duplicates = any(len(it["duplicateTickets"]) > 0 for it in items)
    has_lowered_qty = any(it.qty_lowered_by_quote for it in ticket.items)
    has_over_rec = any(it["isOverRecommended"] for it in items)
    new_item_count = sum(1 for it in items if it["currentQty"] > 0 and it["needsStockImport"])
    supplier_link_count = sum(1 for it in items if it["currentQty"] > 0 and it["isSameBrandDuplicate"])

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

    unacked_count = sum(1 for d in discrepancies_list if not d["acknowledged"])

    active_doc_ids: set[int] = set()
    for dt in ("quote", "sales_order"):
        for d in _active_docs_for_type(ticket.documents, dt):
            active_doc_ids.add(d.id)
    unexpected_lines = (
        [
            _serialize_document_line(ln)
            for ln in (getattr(ticket, "document_lines", None) or [])
            if ln.is_unexpected and (not active_doc_ids or ln.document_id in active_doc_ids)
        ]
        if include_details
        else []
    )

    undelivered_statuses = {
        "on_so_not_booked_in",
        "dispatched_awaiting_delivery",
        "backordered",
        "missing_from_so",
    }
    undelivered_items = [it for it in items if it.get("deliveryStatus") in undelivered_statuses]
    delivery_summary = {
        "bookedInCount": sum(1 for it in items if it.get("deliveryStatus") == "booked_in"),
        "onSoNotBookedInCount": sum(1 for it in items if it.get("deliveryStatus") == "on_so_not_booked_in"),
        "dispatchedAwaitingCount": sum(1 for it in items if it.get("deliveryStatus") == "dispatched_awaiting_delivery"),
        "backorderedCount": sum(1 for it in items if it.get("deliveryStatus") == "backordered"),
        "missingFromSoCount": sum(1 for it in items if it.get("deliveryStatus") == "missing_from_so"),
        "undeliveredItemCount": len(undelivered_items),
        "undeliveredUnitCount": sum(
            max(0, int(it.get("originalOrderedQty") or 0) - int(it.get("grvQty") or 0)) for it in undelivered_items
        ),
    }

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
        "hasDiscrepancies": len(discrepancies_list) > 0,
        "unacknowledgedDiscrepancyCount": unacked_count,
        "deliverySummary": delivery_summary,
        "documents": [_serialize_document(d, seq_by_id.get(d.id)) for d in ticket.documents],
        "createdAt": _iso(ticket.created_at),
        "updatedAt": _iso(ticket.updated_at),
        "cancelledAt": _iso(ticket.cancelled_at),
    }
    if include_details:
        payload["items"] = items
        payload["events"] = [_serialize_event(ev) for ev in ticket.events]
        payload["discrepancies"] = discrepancies_list
        payload["unexpectedLines"] = unexpected_lines
    return payload


def build_status_index(
    db: Session,
    preloaded_active_tickets: list[OrderTicket] | None = None,
) -> dict[str, Any]:
    cart_rows = db.scalars(select(CartItem)).all()
    if preloaded_active_tickets is not None:
        active_tickets = preloaded_active_tickets
    else:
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


def _validate_cart_payload_items(payload_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    validated: list[dict[str, Any]] = []
    for raw in payload_items:
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail="Each cart item must be an object")
        qty = _validate_int_field(raw.get("orderedQty"), "orderedQty", min_val=1, max_val=MAX_QTY)
        item_no = str(raw.get("itemNo") or "").strip()
        sku = str(raw.get("sku") or item_no).strip()
        if not sku:
            raise HTTPException(status_code=400, detail="Item SKU is required")

        unit_price_present = raw.get("unitPrice") is not None and raw.get("unitPrice") != ""
        unit_price = (
            _validate_float_field(raw.get("unitPrice"), "unitPrice", min_val=0.0, max_val=MAX_UNIT_PRICE)
            if unit_price_present
            else None
        )
        in_stock = _validate_float_field(
            raw.get("inStock"), "inStock", min_val=None, max_val=MAX_METRIC_ABS, default=0.0
        )
        average_sales = _validate_float_field(
            raw.get("averageSales"), "averageSales", min_val=0.0, max_val=MAX_METRIC_ABS, default=0.0
        )
        margin = _validate_float_field(raw.get("margin"), "margin", min_val=None, max_val=MAX_METRIC_ABS, default=0.0)
        calc_rec = _validate_int_field(
            raw.get("calculatedRecommendedQty"),
            "calculatedRecommendedQty",
            min_val=0,
            max_val=MAX_QTY,
            default=0,
        )
        monthly_sales = _validate_finite_num_list(raw.get("monthlySales"), "monthlySales")
        outlier_indices = _validate_finite_num_list(raw.get("outlierIndices"), "outlierIndices")

        supplier_raw = str(raw.get("supplierRaw") or raw.get("supplier") or "").strip()
        supplier_key, supplier_display = _normalize_supplier_for_export(supplier_raw)
        validated.append(
            {
                "qty": qty,
                "item_no": item_no or sku,
                "sku": sku,
                "source_item_no": raw.get("sourceItemNo"),
                "is_alt": bool(raw.get("isAlternative", False)),
                "is_new_item": bool(raw.get("isNewItem", False)),
                "group_id": raw.get("groupId"),
                "description": str(raw.get("description") or ""),
                "supplier_raw": supplier_raw or supplier_display,
                "supplier_key": supplier_key,
                "supplier_display": supplier_display,
                "cat": str(raw.get("cat") or "—"),
                "unit_price_present": unit_price_present,
                "unit_price": unit_price if unit_price is not None else 0.0,
                "in_stock": in_stock,
                "average_sales": average_sales,
                "monthly_sales_json": json.dumps(monthly_sales),
                "outlier_indices_json": json.dumps(outlier_indices),
                "margin": margin,
                "last_purchased": str(raw.get("lastPurchased") or ""),
                "last_sold": str(raw.get("lastSold") or ""),
                "image_url": _parse_http_url(raw.get("imageUrl")),
                "calc_rec": calc_rec,
            }
        )
    return validated


def _upsert_cart_items(
    db: Session,
    validated_items: list[dict[str, Any]],
    *,
    confirmed_by: str | None = None,
    is_special_order: bool = False,
    is_confirmed: bool = False,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    ts = now or _utcnow()
    deltas: list[dict[str, Any]] = []

    def _merge_existing(existing_row: CartItem, item_data: dict[str, Any]) -> None:
        update_values: dict[str, Any] = {
            "ordered_qty": CartItem.ordered_qty + item_data["qty"],
            "updated_at": ts,
        }
        if item_data["unit_price_present"]:
            update_values["unit_price"] = item_data["unit_price"]
        if item_data["is_new_item"]:
            update_values["is_new_item"] = True
        if item_data["image_url"] and not existing_row.image_url:
            update_values["image_url"] = item_data["image_url"]
        if is_confirmed:
            update_values["double_order_confirmed"] = True
            update_values["confirmed_by"] = confirmed_by
            update_values["confirmed_at"] = ts
            if is_special_order:
                update_values["is_special_order"] = True

        existing_id = existing_row.id
        res = db.execute(
            update(CartItem)
            .where(
                CartItem.id == existing_id,
                CartItem.ordered_qty + item_data["qty"] <= MAX_QTY,
            )
            .values(**update_values)
        )
        db.expire(existing_row)
        if res.rowcount != 1:
            current = db.get(CartItem, existing_id)
            if current is not None:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cart quantity for {item_data['sku']} exceeds maximum ({MAX_QTY})",
                )
            raise OperationalError("Concurrent cart item removal", params=None, orig=Exception("retry"))
        deltas.append({"cartItemId": existing_id, "addedQty": item_data["qty"], "wasCreated": False})

    for item_data in validated_items:
        existing = db.scalar(
            select(CartItem).where(
                CartItem.supplier_key == item_data["supplier_key"],
                CartItem.sku == item_data["sku"],
                CartItem.is_alternative == item_data["is_alt"],
            )
        )
        if existing:
            _merge_existing(existing, item_data)
            continue

        row = CartItem(
            item_no=item_data["item_no"],
            sku=item_data["sku"],
            source_item_no=item_data["source_item_no"],
            is_alternative=item_data["is_alt"],
            is_new_item=item_data["is_new_item"],
            group_id=item_data["group_id"],
            description=item_data["description"],
            supplier_raw=item_data["supplier_raw"],
            supplier_key=item_data["supplier_key"],
            supplier_display=item_data["supplier_display"],
            cat=item_data["cat"],
            unit_price=item_data["unit_price"],
            in_stock=item_data["in_stock"],
            average_sales=item_data["average_sales"],
            monthly_sales_json=item_data["monthly_sales_json"],
            outlier_indices_json=item_data["outlier_indices_json"],
            margin=item_data["margin"],
            last_purchased=item_data["last_purchased"],
            last_sold=item_data["last_sold"],
            image_url=item_data["image_url"],
            ordered_qty=item_data["qty"],
            calculated_recommended_qty=item_data["calc_rec"],
            double_order_confirmed=is_confirmed,
            confirmed_by=confirmed_by if is_confirmed else None,
            is_special_order=is_special_order if is_confirmed else False,
            confirmed_at=ts if is_confirmed else None,
        )
        try:
            with db.begin_nested():
                db.add(row)
                db.flush()
            deltas.append({"cartItemId": row.id, "addedQty": item_data["qty"], "wasCreated": True})
        except IntegrityError:
            existing_after_race = db.scalar(
                select(CartItem).where(
                    CartItem.supplier_key == item_data["supplier_key"],
                    CartItem.sku == item_data["sku"],
                    CartItem.is_alternative == item_data["is_alt"],
                )
            )
            if not existing_after_race:
                raise
            _merge_existing(existing_after_race, item_data)

    return deltas


def add_cart_items(
    db: Session, payload_items: list[dict[str, Any]], confirmation: dict[str, Any] | None = None
) -> dict[str, Any]:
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

    validated_items = _validate_cart_payload_items(payload_items)
    deltas: list[dict[str, Any]] = []
    for attempt in range(_MAX_DB_RETRIES):
        try:
            deltas = _upsert_cart_items(
                db,
                validated_items,
                confirmed_by=confirmed_by,
                is_special_order=is_special_order,
                is_confirmed=is_confirmed,
                now=_utcnow(),
            )
            db.commit()
            break
        except (IntegrityError, OperationalError):
            db.rollback()
            if attempt == _MAX_DB_RETRIES - 1:
                raise

    return {"cart": get_cart_response(db), "undoDeltas": deltas}


def undo_cart_add(db: Session, deltas: list[dict[str, Any]]) -> dict[str, Any]:
    validated_deltas: list[tuple[int, int, bool]] = []
    for d in deltas:
        if not isinstance(d, dict):
            raise HTTPException(status_code=400, detail="Each undo delta must be an object")
        cart_id = _validate_int_field(d.get("cartItemId"), "cartItemId", min_val=1, max_val=2_147_483_647)
        added_qty = _validate_int_field(d.get("addedQty"), "addedQty", min_val=0, max_val=MAX_QTY)
        was_created = bool(d.get("wasCreated", False))
        validated_deltas.append((cart_id, added_qty, was_created))

    for cart_id, added_qty, was_created in validated_deltas:
        if added_qty == 0:
            continue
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
    clean_qty = _validate_int_field(qty, "orderedQty", min_val=1, max_val=MAX_QTY)
    row = db.get(CartItem, item_id)
    if not row:
        raise HTTPException(status_code=404, detail="Cart item not found")
    row.ordered_qty = clean_qty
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
    db.execute(delete(CartItem))
    db.commit()
    return get_cart_response(db)


def _ticket_accepts_additions(ticket: OrderTicket) -> tuple[bool, str | None]:
    """Return (True, None) if a ticket can receive additional cart items."""
    if ticket.ticket_kind != "standard":
        return False, "Only standard order tickets can receive added items"
    if ticket.status != "pending_po" or len(ticket.documents or []) > 0:
        return False, "Cannot add items: a PO has already been uploaded for this ticket"
    return True, None


def _cart_row_to_ticket_item(row: CartItem, ticket_id: int) -> OrderTicketItem:
    return OrderTicketItem(
        ticket_id=ticket_id,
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
        image_url=_parse_http_url(row.image_url),
        original_ordered_qty=row.ordered_qty,
        current_qty=row.ordered_qty,
        calculated_recommended_qty=row.calculated_recommended_qty,
        double_order_confirmed=row.double_order_confirmed,
        confirmed_by=row.confirmed_by,
        is_special_order=row.is_special_order,
        confirmed_at=row.confirmed_at,
    )


def checkout_supplier(db: Session, supplier_key: str, *, actor_name: str | None = None) -> dict[str, Any]:
    created_ticket_id: int | None = None
    for attempt in range(_MAX_DB_RETRIES):
        rows = db.scalars(select(CartItem).where(CartItem.supplier_key == supplier_key).order_by(CartItem.id)).all()
        if not rows:
            raise HTTPException(status_code=404, detail="No cart items found for this supplier")

        supplier_display = rows[0].supplier_display
        ticket_number = _next_ticket_number(db, "DRAFT", offset=attempt)

        try:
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
                db.add(_cart_row_to_ticket_item(row, ticket.id))
                db.delete(row)

            total_units = sum(r.ordered_qty for r in rows)
            clean_actor = actor_name.strip() if actor_name else None
            db.add(
                TicketEvent(
                    ticket_id=ticket.id,
                    event_type="checkout",
                    from_status=None,
                    to_status="pending_po",
                    summary=f"Checked out {ticket_number} for {supplier_display} ({len(rows)} items, {total_units} units) — awaiting PO PDF upload",
                    actor_name=clean_actor,
                )
            )
            db.commit()
            created_ticket_id = ticket.id
            break
        except (IntegrityError, OperationalError):
            db.rollback()
            if attempt == _MAX_DB_RETRIES - 1:
                raise

    assert created_ticket_id is not None
    return get_ticket_detail(db, created_ticket_id)


def add_cart_to_ticket(
    db: Session,
    supplier_key: str,
    ticket_id: int,
    *,
    actor_name: str | None = None,
) -> dict[str, Any]:
    """Merge a supplier's cart lines into an existing pending_po order ticket."""
    ticket = db.scalar(
        select(OrderTicket)
        .options(selectinload(OrderTicket.items), selectinload(OrderTicket.documents))
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")

    if ticket.supplier_key != supplier_key:
        raise HTTPException(status_code=400, detail="Ticket belongs to a different supplier")

    ok, reason = _ticket_accepts_additions(ticket)
    if not ok:
        raise HTTPException(status_code=400, detail=reason)

    rows = db.scalars(select(CartItem).where(CartItem.supplier_key == supplier_key).order_by(CartItem.id)).all()
    if not rows:
        raise HTTPException(status_code=404, detail="No cart items found for this supplier")

    existing_by_key: dict[tuple[str, bool], OrderTicketItem] = {
        (it.sku.strip().upper(), bool(it.is_alternative)): it for it in ticket.items
    }

    added_line_count = 0
    merged_line_count = 0
    added_units = 0

    for row in rows:
        key = (row.sku.strip().upper(), bool(row.is_alternative))
        added_line_count += 1
        added_units += row.ordered_qty

        if key in existing_by_key:
            existing = existing_by_key[key]
            if (
                existing.original_ordered_qty + row.ordered_qty > MAX_QTY
                or existing.current_qty + row.ordered_qty > MAX_QTY
            ):
                raise HTTPException(
                    status_code=400,
                    detail=f"Combined quantity for {row.sku} exceeds maximum ({MAX_QTY})",
                )
            merged_line_count += 1
            existing.original_ordered_qty += row.ordered_qty
            existing.current_qty += row.ordered_qty
            existing.calculated_recommended_qty = max(
                existing.calculated_recommended_qty, row.calculated_recommended_qty
            )
            existing.is_new_item = existing.is_new_item or row.is_new_item
            existing.double_order_confirmed = existing.double_order_confirmed or row.double_order_confirmed
            existing.is_special_order = existing.is_special_order or row.is_special_order
            existing.confirmed_by = existing.confirmed_by or row.confirmed_by
            existing.confirmed_at = existing.confirmed_at or row.confirmed_at
            existing.in_stock = row.in_stock
            existing.average_sales = row.average_sales
            existing.monthly_sales_json = row.monthly_sales_json
            existing.outlier_indices_json = row.outlier_indices_json
            existing.margin = row.margin
            existing.last_purchased = row.last_purchased
            existing.last_sold = row.last_sold
            existing.image_url = _parse_http_url(existing.image_url) or _parse_http_url(row.image_url)
            if existing.unit_price == 0 and row.unit_price > 0:
                existing.unit_price = row.unit_price
        else:
            new_item = _cart_row_to_ticket_item(row, ticket.id)
            ticket.items.append(new_item)
            existing_by_key[key] = new_item

        db.delete(row)

    ticket.updated_at = _utcnow()
    clean_actor = actor_name.strip() if actor_name else None
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="items_added",
            from_status="pending_po",
            to_status="pending_po",
            summary=(
                f"Added {added_line_count} line(s), {added_units} unit(s) from cart "
                f"({merged_line_count} merged into existing lines)"
            ),
            actor_name=clean_actor,
        )
    )
    db.commit()

    return {
        "ticket": get_ticket_detail(db, ticket.id),
        "addedLineCount": added_line_count,
        "mergedLineCount": merged_line_count,
        "addedUnits": added_units,
    }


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
    ticket = db.scalar(select(OrderTicket).options(selectinload(OrderTicket.items)).where(OrderTicket.id == ticket_id))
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
    ticket = db.scalar(select(OrderTicket).options(selectinload(OrderTicket.items)).where(OrderTicket.id == ticket_id))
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
        select(CartItem).where(CartItem.ordered_qty > 0).order_by(CartItem.supplier_display, CartItem.id)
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
    orderable_tickets = [t for t in tickets if any(it.current_qty > 0 for it in t.items)]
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


def _active_docs_for_type(documents: list[TicketDocument], doc_type: str) -> list[TicketDocument]:
    """Return active documents for doc_type (from latest revision onward, or all non-revision docs)."""
    docs = [d for d in documents if d.doc_type == doc_type]
    if not docs:
        return []
    ordered = sorted(docs, key=_doc_order_key)
    last_rev_idx = -1
    for idx, d in enumerate(ordered):
        if d.is_revision:
            last_rev_idx = idx
    if last_rev_idx >= 0:
        return ordered[last_rev_idx:]
    return [d for d in ordered if not d.is_revision]


def _recompute_doc_type_aggregates_and_discrepancies(
    db: Session,
    ticket: OrderTicket,
    doc_type: str,
    mode: str,
    allow_omitted_zero: bool = True,
) -> None:
    """Aggregate active TicketDocumentLines for doc_type and rebuild TicketDiscrepancy rows."""
    if doc_type not in ("quote", "sales_order"):
        return

    active_docs = _active_docs_for_type(ticket.documents, doc_type)
    active_doc_ids = {d.id for d in active_docs}
    latest_doc_id = active_docs[-1].id if active_docs else None

    active_lines = [
        ln for ln in (ticket.document_lines or []) if ln.doc_type == doc_type and ln.document_id in active_doc_ids
    ]

    # Aggregate qty and weighted-average unit price per ticket_item_id
    item_qty_sum: dict[int, int] = {}
    item_price_num: dict[int, float] = {}
    item_price_den: dict[int, int] = {}
    unexpected_lines: list[TicketDocumentLine] = []

    for ln in active_lines:
        if ln.is_unexpected or ln.ticket_item_id is None:
            unexpected_lines.append(ln)
            continue
        tid = ln.ticket_item_id
        item_qty_sum[tid] = item_qty_sum.get(tid, 0) + max(0, ln.qty)
        if ln.unit_price is not None and ln.qty > 0:
            item_price_num[tid] = item_price_num.get(tid, 0.0) + (float(ln.unit_price) * ln.qty)
            item_price_den[tid] = item_price_den.get(tid, 0) + ln.qty
        elif ln.unit_price is not None and tid not in item_price_num:
            item_price_num[tid] = float(ln.unit_price)
            item_price_den[tid] = 1

    # Update item-level aggregated fields when lines exist
    if active_lines:
        for item in ticket.items:
            if item.id not in item_qty_sum and not allow_omitted_zero:
                continue
            agg_qty = item_qty_sum.get(item.id, 0)
            agg_price = (
                round(item_price_num[item.id] / item_price_den[item.id], 2)
                if item.id in item_price_den and item_price_den[item.id] > 0
                else None
            )
            if doc_type == "quote":
                item.quoted_qty = agg_qty
                item.quoted_unit_price = agg_price
            else:
                item.sales_order_qty = agg_qty
                item.sales_order_unit_price = agg_price

    # Snapshot existing acknowledgement state keyed by (discrepancy_type, ticket_item_id, raw_sku, actual_qty, actual_unit_price)
    prev_ack_map: dict[tuple[Any, ...], tuple[str | None, str | None, datetime | None]] = {}
    for d in list(ticket.discrepancies or []):
        if d.doc_type == doc_type:
            if d.acknowledged:
                key = (
                    d.discrepancy_type,
                    d.ticket_item_id,
                    d.raw_sku,
                    d.actual_qty,
                    round(d.actual_unit_price, 2) if d.actual_unit_price is not None else None,
                )
                prev_ack_map[key] = (d.acknowledged_by, d.acknowledged_note, d.acknowledged_at)
            db.delete(d)
    db.flush()

    is_partial = mode == "accumulate"

    for item in ticket.items:
        if not allow_omitted_zero and item.id not in item_qty_sum:
            continue
        doc_qty = item.quoted_qty if doc_type == "quote" else item.sales_order_qty
        doc_price = item.quoted_unit_price if doc_type == "quote" else item.sales_order_unit_price
        if doc_qty is None and doc_price is None:
            continue
        po_qty = item.original_ordered_qty
        descs = evaluate_item_discrepancies(
            po_qty=po_qty,
            po_unit_price=float(item.unit_price),
            doc_qty=doc_qty,
            doc_unit_price=doc_price,
            is_partial=is_partial,
        )
        for desc in descs:
            ack_key = (
                desc["discrepancyType"],
                item.id,
                item.sku,
                desc["actualQty"],
                desc["actualUnitPrice"],
            )
            ack_info = prev_ack_map.get(ack_key)
            db.add(
                TicketDiscrepancy(
                    ticket_id=ticket.id,
                    ticket_item_id=item.id,
                    document_id=latest_doc_id,
                    doc_type=doc_type,
                    discrepancy_type=desc["discrepancyType"],
                    raw_sku=item.sku,
                    description=item.description,
                    expected_qty=desc["expectedQty"],
                    actual_qty=desc["actualQty"],
                    expected_unit_price=desc["expectedUnitPrice"],
                    actual_unit_price=desc["actualUnitPrice"],
                    price_diff=desc["priceDiff"],
                    price_diff_pct=desc["priceDiffPct"],
                    note=item.shortfall_reason
                    if desc["discrepancyType"] in ("qty_shortfall", "missing_item")
                    else None,
                    acknowledged=ack_info is not None,
                    acknowledged_by=ack_info[0] if ack_info else None,
                    acknowledged_note=ack_info[1] if ack_info else None,
                    acknowledged_at=ack_info[2] if ack_info else None,
                )
            )

    for uline in unexpected_lines:
        u_price = round(float(uline.unit_price), 2) if uline.unit_price is not None else None
        ack_key = (
            "unexpected_item",
            None,
            uline.raw_sku,
            uline.qty,
            u_price,
        )
        ack_info = prev_ack_map.get(ack_key)
        db.add(
            TicketDiscrepancy(
                ticket_id=ticket.id,
                ticket_item_id=None,
                document_id=uline.document_id,
                doc_type=doc_type,
                discrepancy_type="unexpected_item",
                raw_sku=uline.raw_sku,
                description=uline.description,
                expected_qty=0,
                actual_qty=uline.qty,
                expected_unit_price=None,
                actual_unit_price=u_price,
                price_diff=None,
                price_diff_pct=None,
                acknowledged=ack_info is not None,
                acknowledged_by=ack_info[0] if ack_info else None,
                acknowledged_note=ack_info[1] if ack_info else None,
                acknowledged_at=ack_info[2] if ack_info else None,
            )
        )


def _clear_stale_grv_state(db: Session, ticket: OrderTicket) -> None:
    """Clear stale GRV quantities and GRV-only shortfalls when a revision rolls back before booked_in."""
    for item in ticket.items:
        item.received_qty = None
        if item.qty_lowered_by_quote:
            item.shortfall_qty = max(0, item.original_ordered_qty - item.current_qty)
            if item.shortfall_qty == 0:
                item.qty_lowered_by_quote = False
                item.shortfall_reason = None
        else:
            item.shortfall_qty = 0
            item.shortfall_reason = None
    for ln in list(ticket.document_lines or []):
        if ln.doc_type == "grv":
            ticket.document_lines.remove(ln)
            db.delete(ln)
    for d in list(ticket.discrepancies or []):
        if d.doc_type == "grv":
            ticket.discrepancies.remove(d)
            db.delete(d)


def _apply_quote_revision_qty(
    item: OrderTicketItem,
    doc_qty: int,
    entry: dict[str, Any],
    shortfall_entries: list[tuple[OrderTicketItem, int, str]],
) -> None:
    """Update item current_qty and shortfall state for a revised quote (upward or downward)."""
    target_qty = min(doc_qty, item.original_ordered_qty)
    if target_qty < item.current_qty:
        diff = item.current_qty - target_qty
        reason = str(entry.get("reason") or "Lower quantity on supplier quote").strip()
        item.current_qty = target_qty
        item.qty_lowered_by_quote = True
        item.shortfall_qty = item.original_ordered_qty - target_qty
        item.shortfall_reason = reason
        shortfall_entries.append((item, diff, reason))
    else:
        item.current_qty = target_qty
        remaining_shortfall = max(0, item.original_ordered_qty - target_qty)
        item.shortfall_qty = remaining_shortfall
        if remaining_shortfall == 0:
            item.qty_lowered_by_quote = False
            item.shortfall_reason = None
        else:
            item.qty_lowered_by_quote = True
            if entry.get("reason"):
                item.shortfall_reason = str(entry.get("reason")).strip()


def _resolve_doc_type_rescan_mode(
    ticket: OrderTicket,
    active_docs: list[TicketDocument],
    doc_type: str,
) -> str:
    """Infer effective reconciliation mode ('accumulate', 'finalize', or 'replace') for active docs."""
    mode = "replace"
    saw_explicit_mode = False
    for d in active_docs:
        if d.reconciliation_mode in ("accumulate", "finalize", "replace"):
            mode = d.reconciliation_mode
            saw_explicit_mode = True
    if saw_explicit_mode:
        return mode
    doc_word = "quote" if doc_type == "quote" else "sales order"
    partial_marker = f"partial {doc_word} quantities recorded"
    events_chrono = sorted(
        getattr(ticket, "events", None) or [],
        key=lambda ev: (
            ev.created_at.replace(tzinfo=timezone.utc)
            if ev.created_at and ev.created_at.tzinfo is None
            else (ev.created_at or datetime.min.replace(tzinfo=timezone.utc)),
            ev.id,
        ),
    )
    for ev in events_chrono:
        if ev.event_type == "document_revision" and doc_word in (ev.summary or "").lower():
            mode = "replace"
        elif ev.event_type == "document_uploaded" and partial_marker in (ev.summary or "").lower():
            mode = "accumulate"
    return mode


def _validate_and_inspect_upload(
    filename: str | None,
    content_type: str | None,
    raw_bytes: bytes,
) -> tuple[str, str]:
    """Validate upload extension/MIME/magic bytes and enforce XLSX/PDF structural safety."""
    ext, canonical_mime = validate_uploaded_document(filename, content_type, raw_bytes)
    if ext == ".xlsx":
        try:
            _read_xlsx_stdlib(raw_bytes)
        except DocumentSecurityError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
        except (ET.ParseError, DefusedXmlException) as exc:
            raise HTTPException(status_code=400, detail="Invalid or corrupt XLSX XML content") from exc
    elif ext == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(raw_bytes))
            page_count = len(reader.pages)
        except (FileNotDecryptedError, DependencyError, NotImplementedError):
            # Encrypted/DRM PDFs or PDFs requiring optional codecs (e.g., AES-256
            # without cryptography) cannot be inspected server-side; allow upload
            # and let parsing fall back to manual entry without crashing.
            return ext, canonical_mime
        except (
            PyPdfError,
            DeprecationError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            RecursionError,
            zlib.error,
        ) as exc:
            raise HTTPException(
                status_code=400,
                detail="Invalid or corrupt PDF content",
            ) from exc
        if page_count > MAX_PDF_PAGES:
            raise HTTPException(
                status_code=400,
                detail=f"PDF exceeds maximum allowed page count ({MAX_PDF_PAGES})",
            )
    return ext, canonical_mime


def preview_ticket_document_parse(
    db: Session,
    ticket_id: int,
    uploads: list[tuple[str, str | None, bytes]],
    doc_type: str,
    is_revision: bool = False,
    reconciliation_mode: str = "replace",
) -> dict[str, Any]:
    if doc_type not in ("quote", "sales_order"):
        raise HTTPException(
            status_code=400,
            detail="Document line preview is only supported for Quotes and Sales Orders",
        )
    mode = (reconciliation_mode or "replace").strip().lower()
    if mode not in ("replace", "accumulate", "finalize"):
        raise HTTPException(status_code=400, detail=f"Invalid reconciliation_mode '{reconciliation_mode}'")

    ticket = db.scalar(
        select(OrderTicket)
        .options(
            selectinload(OrderTicket.items),
            selectinload(OrderTicket.documents),
            selectinload(OrderTicket.document_lines),
        )
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")

    dict_cfg = load_dictionary()
    file_summaries: list[dict[str, Any]] = []
    all_extracted: list[dict[str, Any]] = []

    for fname, ctype, raw_bytes in uploads:
        _validate_and_inspect_upload(fname, ctype, raw_bytes)
        try:
            res = parse_document_lines(raw_bytes, fname, ctype)
        except DocumentSecurityError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
        file_summaries.append(
            {
                "filename": res["filename"],
                "parseStatus": res["parseStatus"],
                "detectedLayout": res["detectedLayout"],
                "lineCount": len(res["lines"]),
                "warnings": res["warnings"],
            }
        )
        all_extracted.extend(res["lines"])

    matched_lines, unmatched_lines = match_lines_to_ticket_items(all_extracted, ticket.items, dict_config=dict_cfg)

    # Aggregate matched lines per ticket item across all uploaded files
    batch_qty: dict[int, int] = {}
    batch_price_num: dict[int, float] = {}
    batch_price_den: dict[int, int] = {}
    batch_sources: dict[int, list[str]] = {}
    for ml in matched_lines:
        mid = int(ml["matchedItemId"])
        q = max(0, int(ml.get("qty") or 0))
        batch_qty[mid] = batch_qty.get(mid, 0) + q
        up = ml.get("unitPrice")
        if up is not None:
            if q > 0:
                batch_price_num[mid] = batch_price_num.get(mid, 0.0) + (float(up) * q)
                batch_price_den[mid] = batch_price_den.get(mid, 0) + q
            elif mid not in batch_price_num:
                batch_price_num[mid] = float(up)
                batch_price_den[mid] = 1
        src = str(ml.get("sourceFilename") or "")
        if src and src not in batch_sources.setdefault(mid, []):
            batch_sources[mid].append(src)

    any_parsed = any(fs["parseStatus"] == "parsed" for fs in file_summaries)
    is_partial = mode == "accumulate" and not is_revision

    matched_items_out: list[dict[str, Any]] = []
    summary_counts = {
        "qtyShortfall": 0,
        "qtyOverage": 0,
        "priceIncrease": 0,
        "priceDecrease": 0,
        "missingItem": 0,
        "unexpectedItem": sum(1 for u in unmatched_lines if not u.get("isFreight")),
    }

    for item in ticket.items:
        prior_qty = 0
        if not is_revision and mode in ("accumulate", "finalize"):
            prior_qty = (item.quoted_qty if doc_type == "quote" else item.sales_order_qty) or 0

        if item.id in batch_qty:
            parsed_qty: int | None = batch_qty[item.id]
        elif any_parsed:
            parsed_qty = 0
        else:
            parsed_qty = None

        parsed_unit_price = (
            round(batch_price_num[item.id] / batch_price_den[item.id], 2)
            if item.id in batch_price_den and batch_price_den[item.id] > 0
            else None
        )

        effective_total_qty = (prior_qty + parsed_qty) if parsed_qty is not None else None
        descs = evaluate_item_discrepancies(
            po_qty=item.original_ordered_qty,
            po_unit_price=float(item.unit_price),
            doc_qty=effective_total_qty,
            doc_unit_price=parsed_unit_price,
            is_partial=is_partial,
        )
        for d in descs:
            dt = d["discrepancyType"]
            if dt == "qty_shortfall":
                summary_counts["qtyShortfall"] += 1
            elif dt == "qty_overage":
                summary_counts["qtyOverage"] += 1
            elif dt == "price_increase":
                summary_counts["priceIncrease"] += 1
            elif dt == "price_decrease":
                summary_counts["priceDecrease"] += 1
            elif dt == "missing_item":
                summary_counts["missingItem"] += 1

        matched_items_out.append(
            {
                "itemId": item.id,
                "sku": item.sku,
                "description": item.description,
                "poQty": item.original_ordered_qty,
                "currentQty": item.current_qty,
                "priorDocQty": prior_qty,
                "poUnitPrice": round(float(item.unit_price), 2),
                "parsedQty": parsed_qty,
                "parsedUnitPrice": parsed_unit_price,
                "sourceFilenames": batch_sources.get(item.id, []),
                "discrepancies": descs,
            }
        )

    summary_counts["totalDiscrepancies"] = sum(summary_counts.values())
    return {
        "ticketId": ticket.id,
        "docType": doc_type,
        "reconciliationMode": mode,
        "files": file_summaries,
        "matchedItems": matched_items_out,
        "unmatchedLines": unmatched_lines,
        "summary": summary_counts,
    }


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
    unexpected_lines: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if doc_type not in VALID_DOC_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid document type '{doc_type}'")
    if not uploads:
        raise HTTPException(status_code=400, detail="At least one document file is required")
    validated_mimes: list[str] = []
    for fname, ctype, raw_bytes, _lbl in uploads:
        _ext, canonical_mime = _validate_and_inspect_upload(fname, ctype, raw_bytes)
        validated_mimes.append(canonical_mime)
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
            selectinload(OrderTicket.events),
            selectinload(OrderTicket.document_lines),
            selectinload(OrderTicket.discrepancies),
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
    grv_overage_entries: list[tuple[OrderTicketItem, int]] = []
    pending_doc_lines: list[dict[str, Any]] = []
    reconciled_item_ids: set[int] = set()

    is_upstream_rollback = (
        is_revision
        and doc_type in ("po", "quote", "sales_order")
        and STAGE_ORDER.get(target_status, 0) < STAGE_ORDER["booked_in"]
        and (prev_status == "booked_in" or any(it.received_qty is not None for it in ticket.items))
    )
    if is_upstream_rollback:
        _clear_stale_grv_state(db, ticket)

    if doc_type in ("quote", "sales_order") and reconciliation:
        qty_field = "quotedQty" if doc_type == "quote" else "salesOrderQty"
        for entry in reconciliation:
            if not isinstance(entry, dict):
                raise HTTPException(status_code=400, detail="Each reconciliation entry must be an object")
            item_id = _validate_int_field(entry.get("itemId", 0), "itemId", min_val=0, max_val=2_147_483_647)
            item = items_by_id.get(item_id)
            if not item:
                continue
            reconciled_item_ids.add(item.id)

            raw_qty = entry.get(qty_field)
            if raw_qty is None:
                raw_qty = entry.get("docQty")
            if raw_qty is None:
                raw_qty = item.current_qty if mode == "replace" else 0
            doc_qty = _validate_int_field(
                raw_qty,
                "Quoted quantity" if doc_type == "quote" else "Sales Order quantity",
                min_val=0,
                max_val=MAX_QTY,
            )

            raw_price = entry.get("unitPrice")
            doc_unit_price = (
                round(
                    _validate_float_field(raw_price, "unitPrice", min_val=0.0, max_val=MAX_UNIT_PRICE),
                    2,
                )
                if raw_price is not None and raw_price != ""
                else None
            )
            raw_total = entry.get("lineTotal")
            doc_line_total = (
                round(
                    _validate_float_field(
                        raw_total,
                        "lineTotal",
                        min_val=0.0,
                        max_val=MAX_UNIT_PRICE * MAX_QTY,
                    ),
                    2,
                )
                if raw_total is not None and raw_total != ""
                else (round(doc_qty * doc_unit_price, 2) if doc_unit_price is not None else None)
            )
            raw_conf = entry.get("parseConfidence")
            parse_confidence = (
                _validate_float_field(raw_conf, "parseConfidence", min_val=0.0, max_val=1.0)
                if raw_conf is not None and raw_conf != ""
                else None
            )
            pending_doc_lines.append(
                {
                    "ticket_item_id": item.id,
                    "raw_sku": item.sku,
                    "description": item.description,
                    "qty": doc_qty,
                    "unit_price": doc_unit_price,
                    "line_total": doc_line_total,
                    "is_unexpected": False,
                    "match_method": str(entry.get("matchMethod") or "exact"),
                    "parse_confidence": parse_confidence,
                    "source_filename": entry.get("sourceFilename"),
                }
            )

            if doc_type == "quote":
                if mode == "replace":
                    item.quoted_qty = doc_qty
                    if is_revision:
                        _apply_quote_revision_qty(item, doc_qty, entry, shortfall_entries)
                    elif doc_qty < item.current_qty:
                        diff = item.current_qty - doc_qty
                        reason = str(entry.get("reason") or "Lower quantity on supplier quote").strip()
                        item.current_qty = doc_qty
                        item.qty_lowered_by_quote = True
                        item.shortfall_qty = (item.shortfall_qty or 0) + diff
                        item.shortfall_reason = reason
                        shortfall_entries.append((item, diff, reason))
                    if doc_unit_price is not None:
                        item.quoted_unit_price = doc_unit_price
                else:
                    prior = 0 if is_revision else (item.quoted_qty or 0)
                    new_total = prior + doc_qty
                    item.quoted_qty = new_total
                    if doc_unit_price is not None:
                        item.quoted_unit_price = doc_unit_price
                    if mode == "finalize":
                        if is_revision:
                            _apply_quote_revision_qty(item, new_total, entry, shortfall_entries)
                        elif new_total < item.current_qty:
                            diff = item.current_qty - new_total
                            reason = str(entry.get("reason") or "Lower quantity on supplier quote").strip()
                            item.current_qty = new_total
                            item.qty_lowered_by_quote = True
                            item.shortfall_qty = (item.shortfall_qty or 0) + diff
                            item.shortfall_reason = reason
                            shortfall_entries.append((item, diff, reason))
            else:
                # sales_order
                if mode == "replace":
                    item.sales_order_qty = doc_qty
                    if doc_unit_price is not None:
                        item.sales_order_unit_price = doc_unit_price
                    if doc_qty < item.current_qty:
                        diff = item.current_qty - doc_qty
                        reason = str(entry.get("reason") or "Lower quantity on sales order").strip()
                        shortfall_entries.append((item, diff, reason))
                else:
                    prior = 0 if is_revision else (item.sales_order_qty or 0)
                    new_total = prior + doc_qty
                    item.sales_order_qty = new_total
                    if doc_unit_price is not None:
                        item.sales_order_unit_price = doc_unit_price
                    if mode == "finalize" and new_total < item.current_qty:
                        diff = item.current_qty - new_total
                        reason = str(entry.get("reason") or "Lower quantity on sales order").strip()
                        shortfall_entries.append((item, diff, reason))

    if doc_type in ("quote", "sales_order") and unexpected_lines:
        for uline in unexpected_lines:
            if not isinstance(uline, dict):
                raise HTTPException(status_code=400, detail="Each unexpected line must be an object")
            u_sku = str(uline.get("rawSku") or "").strip()
            u_desc = str(uline.get("description") or "").strip()
            if not u_sku and not u_desc:
                continue
            u_qty = _validate_int_field(
                uline.get("qty"), "Unexpected line quantity", min_val=0, max_val=MAX_QTY, default=0
            )
            raw_up = uline.get("unitPrice")
            u_price = (
                round(
                    _validate_float_field(raw_up, "unitPrice", min_val=0.0, max_val=MAX_UNIT_PRICE),
                    2,
                )
                if raw_up is not None and raw_up != ""
                else None
            )
            raw_lt = uline.get("lineTotal")
            u_total = (
                round(
                    _validate_float_field(raw_lt, "lineTotal", min_val=0.0, max_val=MAX_UNIT_PRICE * MAX_QTY),
                    2,
                )
                if raw_lt is not None and raw_lt != ""
                else (round(u_qty * u_price, 2) if u_price is not None else None)
            )
            raw_uconf = uline.get("parseConfidence")
            u_conf = (
                _validate_float_field(raw_uconf, "parseConfidence", min_val=0.0, max_val=1.0)
                if raw_uconf is not None and raw_uconf != ""
                else None
            )
            pending_doc_lines.append(
                {
                    "ticket_item_id": None,
                    "raw_sku": u_sku or "EXTRA",
                    "description": u_desc,
                    "qty": u_qty,
                    "unit_price": u_price,
                    "line_total": u_total,
                    "is_unexpected": True,
                    "match_method": "unmatched",
                    "parse_confidence": u_conf,
                    "source_filename": uline.get("sourceFilename"),
                }
            )

    elif doc_type == "grv":
        rec_map: dict[int, dict[str, Any]] = {}
        for e in reconciliation or []:
            if not isinstance(e, dict):
                raise HTTPException(status_code=400, detail="Each reconciliation entry must be an object")
            eid = _validate_int_field(e.get("itemId", 0), "itemId", min_val=0, max_val=2_147_483_647)
            rec_map[eid] = e
        for item in ticket.items:
            if item.id in rec_map:
                entry = rec_map[item.id]
                received_qty = _validate_int_field(
                    entry.get("receivedQty", item.current_qty),
                    f"Received quantity for {item.sku}",
                    min_val=0,
                    max_val=MAX_QTY,
                )
                item.received_qty = received_qty
                if received_qty < item.current_qty:
                    diff = item.current_qty - received_qty
                    default_reason = "Not received on GRV" if received_qty == 0 else "Short-shipped on GRV"
                    reason = str(entry.get("reason") or default_reason).strip()
                    item.shortfall_qty = (item.shortfall_qty or 0) + diff
                    item.shortfall_reason = reason
                    shortfall_entries.append((item, diff, reason))
                elif received_qty > item.current_qty:
                    grv_overage_entries.append((item, received_qty))
            else:
                item.received_qty = item.current_qty

    existing_non_rev_count = sum(1 for d in ticket.documents if d.doc_type == doc_type and not d.is_revision)
    max_ver = max((d.version for d in ticket.documents if d.doc_type == doc_type), default=0)

    try:
        ticket_dir = resolve_contained_path(db_module.DOCUMENTS_DIR, str(ticket.id), allow_subdirs=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid ticket document directory") from exc
    ticket_dir_existed = ticket_dir.exists()
    ticket_dir.mkdir(parents=True, exist_ok=True)
    clean_notes = notes.strip() if notes else None
    clean_uploader = uploaded_by.strip() if uploaded_by else None

    uploaded_meta: list[tuple[int, int, str | None, str]] = []
    uploaded_docs_by_name: dict[str, TicketDocument] = {}
    first_uploaded_doc: TicketDocument | None = None
    written_paths: list[Path] = []
    created_action_ticket_id: int | None = None

    try:
        for idx, (fname, _ctype, raw_bytes, item_label) in enumerate(uploads):
            ver = max_ver + idx + 1
            clean_label = (item_label or "").strip()[:128] or None
            safe_name = _sanitize_upload_filename(fname)
            stored_filename = f"{uuid.uuid4().hex}_{safe_name}"
            try:
                target_path = resolve_contained_path(ticket_dir, stored_filename, allow_subdirs=False)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Invalid document storage path") from exc
            written_paths.append(target_path)
            target_path.write_bytes(raw_bytes)

            stored_mode = (
                mode
                if (
                    doc_type in ("quote", "sales_order")
                    and (reconciliation or unexpected_lines or mode != "replace" or is_revision)
                )
                else None
            )
            clean_orig_name = Path(fname.replace("\\", "/")).name or safe_name
            doc = TicketDocument(
                ticket_id=ticket.id,
                doc_type=doc_type,
                version=ver,
                is_revision=is_revision,
                label=clean_label,
                reconciliation_mode=stored_mode,
                original_filename=clean_orig_name,
                stored_filename=stored_filename,
                content_type=validated_mimes[idx],
                file_size=len(raw_bytes),
                notes=clean_notes,
                uploaded_by=clean_uploader,
            )
            db.add(doc)
            db.flush()
            ticket.documents.append(doc)
            if first_uploaded_doc is None:
                first_uploaded_doc = doc
            uploaded_docs_by_name[(fname or safe_name).lower()] = doc
            uploaded_docs_by_name[clean_orig_name.lower()] = doc
            seq_num = existing_non_rev_count + idx + 1
            uploaded_meta.append((ver, seq_num, clean_label, clean_orig_name))

        if pending_doc_lines and first_uploaded_doc is not None:
            for ln_data in pending_doc_lines:
                src_name = str(ln_data.get("source_filename") or "").lower()
                target_doc = uploaded_docs_by_name.get(src_name, first_uploaded_doc)
                line_row = TicketDocumentLine(
                    ticket_id=ticket.id,
                    document_id=target_doc.id,
                    ticket_item_id=ln_data["ticket_item_id"],
                    doc_type=doc_type,
                    raw_sku=ln_data["raw_sku"],
                    description=ln_data["description"],
                    qty=ln_data["qty"],
                    unit_price=ln_data["unit_price"],
                    line_total=ln_data["line_total"],
                    is_unexpected=ln_data["is_unexpected"],
                    match_method=ln_data["match_method"],
                    parse_confidence=ln_data["parse_confidence"],
                )
                db.add(line_row)
                ticket.document_lines.append(line_row)
            db.flush()

        if doc_type in ("quote", "sales_order") and (reconciliation or unexpected_lines):
            allow_omitted_zero = bool(reconciliation) and ({it.id for it in ticket.items} <= reconciled_item_ids)
            _recompute_doc_type_aggregates_and_discrepancies(
                db,
                ticket,
                doc_type,
                mode,
                allow_omitted_zero=allow_omitted_zero,
            )

        if grv_overage_entries:
            grv_doc_id = first_uploaded_doc.id if first_uploaded_doc is not None else None
            for ov_item, ov_qty in grv_overage_entries:
                db.add(
                    TicketDiscrepancy(
                        ticket_id=ticket.id,
                        ticket_item_id=ov_item.id,
                        document_id=grv_doc_id,
                        doc_type="grv",
                        discrepancy_type="qty_overage",
                        raw_sku=ov_item.sku,
                        description=ov_item.description,
                        expected_qty=ov_item.current_qty,
                        actual_qty=ov_qty,
                        expected_unit_price=round(float(ov_item.unit_price), 2),
                        actual_unit_price=None,
                        price_diff=None,
                        price_diff_pct=None,
                        note=f"Over-delivered on GRV (+{ov_qty - ov_item.current_qty})",
                    )
                )

        # Update stage (non-revisions only advance forward; revisions can roll back)
        if doc_type in DOC_TARGET_STATUS:
            if is_revision:
                ticket.status = target_status
            elif STAGE_ORDER.get(target_status, 0) > STAGE_ORDER.get(prev_status, 0):
                ticket.status = target_status
        ticket.updated_at = _utcnow()

        if shortfall_entries:
            if doc_type == "quote":
                action_reason = "quote_shortfall"
                ar_status = "quote_received"
            elif doc_type == "sales_order":
                action_reason = "sales_order_shortfall"
                ar_status = "dispatched"
            else:
                action_reason = "grv_shortfall"
                ar_status = "booked_in"
            ar_ticket: OrderTicket | None = None
            for ar_attempt in range(_MAX_DB_RETRIES):
                ar_number = _next_ticket_number(db, "AR", offset=ar_attempt)
                cand_ar = OrderTicket(
                    ticket_number=ar_number,
                    supplier_key=ticket.supplier_key,
                    supplier_display=ticket.supplier_display,
                    status=ar_status,
                    ticket_kind="action_required",
                    parent_ticket_id=ticket.id,
                    action_reason=action_reason,
                    resolved=False,
                )
                try:
                    with db.begin_nested():
                        db.add(cand_ar)
                        db.flush()
                    ar_ticket = cand_ar
                    break
                except IntegrityError:
                    if ar_attempt == _MAX_DB_RETRIES - 1:
                        raise
            assert ar_ticket is not None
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
                        is_new_item=src_item.is_new_item,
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
                    actor_name=clean_uploader,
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
            parts = [f"#{seq_num}{f' [{lbl}]' if lbl else ''} {fname}" for _ver, seq_num, lbl, fname in uploaded_meta]
            summary = f"Uploaded {len(uploaded_meta)} {add_prefix}{plural_map[doc_type]} ({', '.join(parts)})"
        if resolved_po:
            summary += f" — PO #{resolved_po}"
        if doc_type in ("quote", "sales_order") and reconciliation and mode == "accumulate":
            doc_word = "quote" if doc_type == "quote" else "sales order"
            summary += f" — partial {doc_word} quantities recorded"
        if shortfall_entries:
            summary += f" — {len(shortfall_entries)} shortfall item(s) flagged"

        db.add(
            TicketEvent(
                ticket_id=ticket.id,
                event_type="document_revision" if is_revision else "document_uploaded",
                from_status=prev_status,
                to_status=ticket.status,
                summary=summary,
                actor_name=clean_uploader,
            )
        )
        db.commit()
    except BaseException as exc:
        db.rollback()
        for written_path in written_paths:
            try:
                written_path.unlink(missing_ok=True)
            except OSError:
                pass
        if not ticket_dir_existed and ticket_dir.exists():
            try:
                if not any(ticket_dir.iterdir()):
                    ticket_dir.rmdir()
            except OSError:
                pass
        if isinstance(exc, IntegrityError) and doc_type == "po" and resolved_po:
            raise HTTPException(
                status_code=400,
                detail=f"PO number '{resolved_po}' is already used by another ticket",
            ) from exc
        raise

    db.expire_all()
    detail = get_ticket_detail(db, ticket.id)
    if created_action_ticket_id is not None:
        detail["createdActionTicketId"] = created_action_ticket_id
    return detail


def acknowledge_ticket_discrepancies(
    db: Session,
    ticket_id: int,
    discrepancy_id: int | None = None,
    acknowledge_all: bool = False,
    actor_name: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    ticket = db.scalar(
        select(OrderTicket).options(selectinload(OrderTicket.discrepancies)).where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")

    if discrepancy_id is None and not acknowledge_all:
        raise HTTPException(status_code=400, detail="Provide discrepancyId or set acknowledgeAll=true")

    now = _utcnow()
    clean_actor = actor_name.strip() if actor_name else None
    clean_note = note.strip() if note else None

    targets: list[TicketDiscrepancy] = []
    for d in ticket.discrepancies:
        if acknowledge_all and not d.acknowledged:
            targets.append(d)
        elif discrepancy_id is not None and d.id == discrepancy_id:
            targets.append(d)

    if not targets:
        if discrepancy_id is not None:
            raise HTTPException(status_code=404, detail="Discrepancy not found on this ticket")
        return get_ticket_detail(db, ticket.id)

    for d in targets:
        d.acknowledged = True
        d.acknowledged_by = clean_actor
        d.acknowledged_note = clean_note
        d.acknowledged_at = now

    summary = (
        f"Acknowledged {len(targets)} discrepancy(ies)"
        if len(targets) > 1 or acknowledge_all
        else f"Acknowledged {targets[0].discrepancy_type} discrepancy for {targets[0].raw_sku or 'item'}"
    )
    if clean_note:
        summary += f": {clean_note}"

    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="discrepancy_acknowledged",
            from_status=ticket.status,
            to_status=ticket.status,
            summary=summary,
            actor_name=clean_actor,
        )
    )
    ticket.updated_at = now
    db.commit()
    db.expire_all()
    return get_ticket_detail(db, ticket.id)


def escalate_ticket_discrepancies(
    db: Session,
    ticket_id: int,
    discrepancy_ids: list[int] | None = None,
    actor_name: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    created_ar_id: int | None = None
    for attempt in range(_MAX_DB_RETRIES):
        ticket = db.scalar(
            select(OrderTicket)
            .options(
                selectinload(OrderTicket.items),
                selectinload(OrderTicket.discrepancies),
            )
            .where(OrderTicket.id == ticket_id)
        )
        if not ticket:
            raise HTTPException(status_code=404, detail="Order ticket not found")

        if discrepancy_ids:
            id_set = set(discrepancy_ids)
            targets = [d for d in ticket.discrepancies if d.id in id_set]
        else:
            targets = [d for d in ticket.discrepancies if not d.acknowledged]

        if not targets:
            raise HTTPException(status_code=400, detail="No discrepancies selected or pending to escalate")

        types_present = {d.discrepancy_type for d in targets}
        doc_types_present = {d.doc_type for d in targets}
        if types_present & {"qty_shortfall", "missing_item"}:
            action_reason = "sales_order_shortfall" if "sales_order" in doc_types_present else "quote_shortfall"
        elif types_present & {"price_increase", "price_decrease"}:
            action_reason = "price_variance"
        else:
            action_reason = "unexpected_item"

        ar_number = _next_ticket_number(db, "AR", offset=attempt)
        try:
            ar_ticket = OrderTicket(
                ticket_number=ar_number,
                supplier_key=ticket.supplier_key,
                supplier_display=ticket.supplier_display,
                status=ticket.status,
                ticket_kind="action_required",
                parent_ticket_id=ticket.id,
                action_reason=action_reason,
                resolved=False,
            )
            db.add(ar_ticket)
            db.flush()

            items_by_id = {it.id: it for it in ticket.items}
            clean_note = note.strip() if note else None
            clean_actor = actor_name.strip() if actor_name else None

            for d in targets:
                src = items_by_id.get(d.ticket_item_id) if d.ticket_item_id else None
                short_qty = (
                    max(0, (d.expected_qty or 0) - (d.actual_qty or 0))
                    if d.discrepancy_type in ("qty_shortfall", "missing_item")
                    else (d.actual_qty or 1)
                )
                reason_text = clean_note or d.note or f"{d.doc_type}: {d.discrepancy_type}"
                if src is not None:
                    db.add(
                        OrderTicketItem(
                            ticket_id=ar_ticket.id,
                            item_no=src.item_no,
                            sku=src.sku,
                            source_item_no=src.source_item_no,
                            is_alternative=src.is_alternative,
                            group_id=src.group_id,
                            description=src.description,
                            supplier_raw=src.supplier_raw,
                            cat=src.cat,
                            unit_price=d.actual_unit_price if d.actual_unit_price is not None else src.unit_price,
                            in_stock=src.in_stock,
                            average_sales=src.average_sales,
                            monthly_sales_json=src.monthly_sales_json,
                            outlier_indices_json=src.outlier_indices_json,
                            margin=src.margin,
                            last_purchased=src.last_purchased,
                            last_sold=src.last_sold,
                            image_url=src.image_url,
                            original_ordered_qty=src.original_ordered_qty,
                            current_qty=short_qty,
                            calculated_recommended_qty=src.calculated_recommended_qty,
                            is_new_item=src.is_new_item,
                            shortfall_qty=short_qty if d.discrepancy_type in ("qty_shortfall", "missing_item") else 0,
                            shortfall_reason=reason_text,
                        )
                    )
                else:
                    db.add(
                        OrderTicketItem(
                            ticket_id=ar_ticket.id,
                            item_no=d.raw_sku or "EXTRA",
                            sku=d.raw_sku or "EXTRA",
                            description=d.description or "Unexpected supplier line",
                            supplier_raw=ticket.supplier_display,
                            cat="—",
                            unit_price=d.actual_unit_price or 0.0,
                            original_ordered_qty=0,
                            current_qty=d.actual_qty or 1,
                            shortfall_qty=0,
                            shortfall_reason=reason_text,
                        )
                    )

            db.add(
                TicketEvent(
                    ticket_id=ar_ticket.id,
                    event_type="action_created",
                    from_status=None,
                    to_status=ar_ticket.status,
                    summary=f"Escalated from {ticket.ticket_number} ({action_reason}): {len(targets)} discrepancy(ies)",
                    actor_name=clean_actor,
                )
            )
            db.add(
                TicketEvent(
                    ticket_id=ticket.id,
                    event_type="discrepancy_escalated",
                    from_status=ticket.status,
                    to_status=ticket.status,
                    summary=f"Escalated {len(targets)} discrepancy(ies) to Action Required ticket {ar_number}",
                    actor_name=clean_actor,
                )
            )
            db.commit()
            created_ar_id = ar_ticket.id
            break
        except (IntegrityError, OperationalError):
            db.rollback()
            if attempt == _MAX_DB_RETRIES - 1:
                raise

    db.expire_all()
    detail = get_ticket_detail(db, ticket_id)
    detail["createdActionTicketId"] = created_ar_id
    return detail


def rescan_ticket_documents(db: Session, ticket_id: int, *, actor_name: str | None = None) -> dict[str, Any]:
    ticket = db.scalar(
        select(OrderTicket)
        .options(
            selectinload(OrderTicket.items),
            selectinload(OrderTicket.documents),
            selectinload(OrderTicket.events),
            selectinload(OrderTicket.document_lines),
            selectinload(OrderTicket.discrepancies),
        )
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")
    if ticket.ticket_kind != "standard":
        raise HTTPException(status_code=400, detail="Only standard order tickets can be re-scanned")

    has_scannable = any(d.doc_type in ("quote", "sales_order", "grv") for d in ticket.documents)
    if not has_scannable:
        raise HTTPException(
            status_code=400,
            detail="No Quote, Sales Order, or GRV documents found on this ticket to scan",
        )

    dict_cfg = load_dictionary()
    scanned_docs = 0
    parsed_docs = 0

    latest_rev_key = _latest_upstream_revision_key(ticket.documents)

    for doc_type in ("quote", "sales_order", "grv"):
        active_docs = _active_docs_for_type(ticket.documents, doc_type)
        if doc_type == "grv" and latest_rev_key is not None:
            active_docs = [d for d in active_docs if _doc_order_key(d) > latest_rev_key]
        if not active_docs:
            continue
        active_doc_ids = {d.id for d in active_docs}

        parsed_results: list[tuple[TicketDocument, dict[str, Any]]] = []
        try:
            ticket_dir = resolve_contained_path(db_module.DOCUMENTS_DIR, str(ticket.id), allow_subdirs=False)
        except ValueError:
            ticket_dir = None
        for doc in active_docs:
            if ticket_dir is None:
                continue
            try:
                file_path = resolve_contained_path(ticket_dir, doc.stored_filename, allow_subdirs=False)
            except ValueError:
                continue
            if file_path.is_symlink() or not file_path.is_file():
                continue
            scanned_docs += 1
            try:
                res = parse_document_lines(
                    file_path.read_bytes(),
                    doc.original_filename,
                    doc.content_type,
                )
            except DocumentSecurityError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
            if res["parseStatus"] == "parsed":
                parsed_docs += 1
                if res.get("backorderNote") and not doc.notes:
                    doc.notes = str(res["backorderNote"])
            parsed_results.append((doc, res))

        parsed_doc_ids = {d.id for d, r in parsed_results if r["parseStatus"] == "parsed"}
        if parsed_doc_ids:
            for existing_ln in list(ticket.document_lines or []):
                if existing_ln.doc_type == doc_type and existing_ln.document_id in parsed_doc_ids:
                    ticket.document_lines.remove(existing_ln)
                    db.delete(existing_ln)
            db.flush()

            for doc, res in parsed_results:
                if res["parseStatus"] != "parsed":
                    continue
                matched_lines, unmatched_lines = match_lines_to_ticket_items(
                    res["lines"], ticket.items, dict_config=dict_cfg
                )
                for ml in matched_lines:
                    mid = int(ml["matchedItemId"])
                    mqty = max(0, int(ml.get("qty") or 0))
                    ln_row = TicketDocumentLine(
                        ticket_id=ticket.id,
                        document_id=doc.id,
                        ticket_item_id=mid,
                        doc_type=doc_type,
                        raw_sku=str(ml.get("rawSku") or ""),
                        description=str(ml.get("description") or ""),
                        qty=mqty,
                        unit_price=ml.get("unitPrice"),
                        line_total=ml.get("lineTotal"),
                        is_unexpected=False,
                        match_method=str(ml.get("matchMethod") or "exact"),
                        parse_confidence=ml.get("parseConfidence"),
                    )
                    db.add(ln_row)
                    ticket.document_lines.append(ln_row)
                for ul in unmatched_lines:
                    if ul.get("isFreight"):
                        continue
                    ln_row = TicketDocumentLine(
                        ticket_id=ticket.id,
                        document_id=doc.id,
                        ticket_item_id=None,
                        doc_type=doc_type,
                        raw_sku=str(ul.get("rawSku") or "EXTRA"),
                        description=str(ul.get("description") or ""),
                        qty=max(0, int(ul.get("qty") or 0)),
                        unit_price=ul.get("unitPrice"),
                        line_total=ul.get("lineTotal"),
                        is_unexpected=True,
                        match_method="unmatched",
                        parse_confidence=ul.get("parseConfidence"),
                    )
                    db.add(ln_row)
                    ticket.document_lines.append(ln_row)

            db.flush()
            if doc_type == "grv":
                grv_qty_by_item: dict[int, int] = {}
                for ln in ticket.document_lines or []:
                    if (
                        ln.doc_type == "grv"
                        and ln.document_id in active_doc_ids
                        and not ln.is_unexpected
                        and ln.ticket_item_id is not None
                    ):
                        grv_qty_by_item[ln.ticket_item_id] = grv_qty_by_item.get(ln.ticket_item_id, 0) + max(0, ln.qty)
                if grv_qty_by_item:
                    for it in ticket.items:
                        it.received_qty = grv_qty_by_item.get(it.id, 0)
            else:
                effective_mode = _resolve_doc_type_rescan_mode(ticket, active_docs, doc_type)
                _recompute_doc_type_aggregates_and_discrepancies(
                    db,
                    ticket,
                    doc_type,
                    mode=effective_mode,
                    allow_omitted_zero=(effective_mode != "accumulate"),
                )

    clean_actor = actor_name.strip() if actor_name else None
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="documents_rescanned",
            from_status=ticket.status,
            to_status=ticket.status,
            summary=f"Re-scanned {scanned_docs} Quote/Sales Order/GRV document(s) ({parsed_docs} parsed)",
            actor_name=clean_actor,
        )
    )
    ticket.updated_at = _utcnow()
    db.commit()
    db.expire_all()
    return get_ticket_detail(db, ticket.id)


def get_document_file(db: Session, ticket_id: int, doc_id: int) -> tuple[TicketDocument, Path]:
    doc = db.scalar(
        select(TicketDocument).where(
            TicketDocument.id == doc_id,
            TicketDocument.ticket_id == ticket_id,
        )
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    try:
        ticket_dir = resolve_contained_path(db_module.DOCUMENTS_DIR, str(ticket_id), allow_subdirs=False)
        file_path = resolve_contained_path(ticket_dir, doc.stored_filename, allow_subdirs=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid document path") from exc
    if file_path.is_symlink() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Stored document file missing on disk")
    return doc, file_path


def get_document_download(db: Session, ticket_id: int, doc_id: int) -> tuple[TicketDocument, Path, str, str]:
    doc, file_path = get_document_file(db, ticket_id, doc_id)
    media_type, disposition = resolve_safe_download_spec(doc.original_filename, file_path)
    return doc, file_path, media_type, disposition


def cancel_ticket(
    db: Session,
    ticket_id: int,
    reason: str | None = None,
    *,
    actor_name: str | None = None,
) -> dict[str, Any]:
    ticket = db.get(OrderTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")
    if ticket.status == "cancelled":
        return get_ticket_detail(db, ticket_id)
    if ticket.ticket_kind == "standard" and ticket.status == "booked_in":
        raise HTTPException(
            status_code=400,
            detail="Cannot cancel a ticket that is already booked in",
        )

    prev_status = ticket.status
    ticket.status = "cancelled"
    ticket.cancelled_at = _utcnow()
    ticket.updated_at = _utcnow()
    clean_actor = actor_name.strip() if actor_name else None
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="cancelled",
            from_status=prev_status,
            to_status="cancelled",
            summary=f"Ticket cancelled{f': {reason}' if reason else ''}",
            actor_name=clean_actor,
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
    try:
        ticket_dir = resolve_contained_path(db_module.DOCUMENTS_DIR, str(ticket_id), allow_subdirs=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid ticket document directory") from exc
    db.delete(ticket)
    db.commit()
    if ticket_dir.exists() and not ticket_dir.is_symlink():
        shutil.rmtree(ticket_dir, ignore_errors=True)


def resolve_action_ticket(
    db: Session,
    ticket_id: int,
    note: str | None = None,
    *,
    actor_name: str | None = None,
) -> dict[str, Any]:
    ticket = db.get(OrderTicket, ticket_id)
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.ticket_kind != "action_required":
        raise HTTPException(status_code=400, detail="Only Action Required tickets can be resolved")
    if ticket.status == "cancelled":
        raise HTTPException(status_code=400, detail="Cannot resolve a cancelled Action Required ticket")
    if ticket.resolved:
        raise HTTPException(status_code=400, detail="Action Required ticket is already resolved")

    clean_note = note.strip() if note else "Marked resolved"
    clean_actor = actor_name.strip() if actor_name else None
    now = _utcnow()
    claim = db.execute(
        update(OrderTicket)
        .where(
            OrderTicket.id == ticket_id,
            OrderTicket.ticket_kind == "action_required",
            OrderTicket.resolved.is_(False),
            OrderTicket.status != "cancelled",
        )
        .values(
            resolved=True,
            resolved_note=clean_note,
            resolved_at=now,
            updated_at=now,
        )
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Action Required ticket is already resolved or cancelled",
        )
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            event_type="action_resolved",
            from_status=ticket.status,
            to_status=ticket.status,
            summary=clean_note,
            actor_name=clean_actor,
        )
    )
    db.commit()
    db.expire_all()
    return get_ticket_detail(db, ticket_id)


def readd_shortfall_to_cart(db: Session, ticket_id: int, *, actor_name: str | None = None) -> dict[str, Any]:
    ticket = db.scalar(select(OrderTicket).options(selectinload(OrderTicket.items)).where(OrderTicket.id == ticket_id))
    if not ticket:
        raise HTTPException(status_code=404, detail="Ticket not found")
    if ticket.ticket_kind != "action_required":
        raise HTTPException(status_code=400, detail="Only Action Required tickets can re-add shortfalls")
    if ticket.status == "cancelled":
        raise HTTPException(status_code=400, detail="Cannot re-add shortfall from a cancelled ticket")
    if ticket.resolved:
        raise HTTPException(status_code=400, detail="Action Required ticket is already resolved")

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
            "imageUrl": _parse_http_url(it.image_url),
            "orderedQty": it.shortfall_qty or it.current_qty,
            "calculatedRecommendedQty": it.calculated_recommended_qty,
            "isNewItem": it.is_new_item,
        }
        for it in ticket.items
        if (it.shortfall_qty or it.current_qty) > 0
    ]
    if not payload_items:
        raise HTTPException(status_code=400, detail="No shortfall quantities to re-add")

    validated_items = _validate_cart_payload_items(payload_items)
    ticket_status = ticket.status

    for attempt in range(_MAX_DB_RETRIES):
        now = _utcnow()
        try:
            claim = db.execute(
                update(OrderTicket)
                .where(
                    OrderTicket.id == ticket_id,
                    OrderTicket.ticket_kind == "action_required",
                    OrderTicket.resolved.is_(False),
                    OrderTicket.status != "cancelled",
                )
                .values(
                    resolved=True,
                    resolved_note="Re-added shortfall items to shared cart",
                    resolved_at=now,
                    updated_at=now,
                )
            )
            if claim.rowcount != 1:
                db.rollback()
                raise HTTPException(
                    status_code=400,
                    detail="Action Required ticket is already resolved or cancelled",
                )
            _upsert_cart_items(db, validated_items, now=now)
            clean_actor = actor_name.strip() if actor_name else None
            db.add(
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type="action_readded",
                    from_status=ticket_status,
                    to_status=ticket_status,
                    summary="Shortfall items re-added to shared cart",
                    actor_name=clean_actor,
                )
            )
            db.commit()
            break
        except HTTPException:
            raise
        except (IntegrityError, OperationalError):
            db.rollback()
            if attempt == _MAX_DB_RETRIES - 1:
                raise

    db.expire_all()
    return {"cart": get_cart_response(db), "ticket": get_ticket_detail(db, ticket_id)}


def get_orders_dashboard(db: Session) -> dict[str, Any]:
    all_tickets = db.scalars(
        select(OrderTicket)
        .options(
            selectinload(OrderTicket.items),
            selectinload(OrderTicket.documents),
            selectinload(OrderTicket.document_lines),
            selectinload(OrderTicket.discrepancies),
        )
        .order_by(OrderTicket.created_at.desc(), OrderTicket.id.desc())
    ).all()

    active_standard_tickets = [
        t for t in all_tickets if t.ticket_kind == "standard" and t.status in ACTIVE_ON_ORDER_STATUSES
    ]
    status_index = build_status_index(db, preloaded_active_tickets=active_standard_tickets)
    duplicate_map = status_index["duplicateSkus"]

    cat_idx = get_active_catalog_index()
    dflts = load_stock_import_defaults()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()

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
        ser = _serialize_ticket(
            t,
            duplicate_map,
            include_details=False,
            known_catalog_skus=cat_idx.known_skus,
            catalog_index=cat_idx,
            defaults=dflts,
            xml_index=x_idx,
            dict_config=d_cfg,
        )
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
        "supplierOnOrderSummaries": sorted(supplier_agg.values(), key=lambda s: s["supplierDisplay"].lower()),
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
            selectinload(OrderTicket.document_lines),
            selectinload(OrderTicket.discrepancies),
        )
        .where(OrderTicket.id == ticket_id)
    )
    if not ticket:
        raise HTTPException(status_code=404, detail="Order ticket not found")
    cat_idx = get_active_catalog_index()
    dflts = load_stock_import_defaults()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()
    return _serialize_ticket(
        ticket,
        duplicate_map,
        include_details=True,
        known_catalog_skus=cat_idx.known_skus,
        catalog_index=cat_idx,
        defaults=dflts,
        xml_index=x_idx,
        dict_config=d_cfg,
    )


def get_all_on_order_detail(db: Session, supplier_key: str | None = None) -> dict[str, Any]:
    stmt = (
        select(OrderTicket)
        .options(
            selectinload(OrderTicket.items),
            selectinload(OrderTicket.documents),
            selectinload(OrderTicket.document_lines),
            selectinload(OrderTicket.discrepancies),
        )
        .where(
            OrderTicket.ticket_kind == "standard",
            OrderTicket.status.in_(ACTIVE_ON_ORDER_STATUSES),
        )
        .order_by(OrderTicket.created_at.desc(), OrderTicket.id.desc())
    )
    if supplier_key:
        stmt = stmt.where(OrderTicket.supplier_key == supplier_key)

    tickets = db.scalars(stmt).all()
    status_index = build_status_index(
        db,
        preloaded_active_tickets=tickets if not supplier_key else None,
    )
    duplicate_map = status_index["duplicateSkus"]

    cat_idx = get_active_catalog_index()
    dflts = load_stock_import_defaults()
    x_idx = build_xml_metadata_index()
    d_cfg = load_dictionary()

    items: list[dict[str, Any]] = []
    for t in tickets:
        delivery_ctx = _build_ticket_delivery_context(t)
        discrepancies_by_item: dict[int, list[dict[str, Any]]] = {}
        for d in getattr(t, "discrepancies", None) or []:
            if d.ticket_item_id is not None:
                discrepancies_by_item.setdefault(d.ticket_item_id, []).append(_serialize_discrepancy(d))
        for it in t.items:
            if it.current_qty > 0:
                items.append(
                    _serialize_ticket_item(
                        it,
                        t,
                        duplicate_map,
                        known_catalog_skus=cat_idx.known_skus,
                        catalog_index=cat_idx,
                        defaults=dflts,
                        xml_index=x_idx,
                        dict_config=d_cfg,
                        delivery_ctx=delivery_ctx,
                        item_discrepancies=discrepancies_by_item.get(it.id, []),
                    )
                )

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
