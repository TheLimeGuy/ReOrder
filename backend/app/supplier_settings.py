"""Per-supplier configuration helpers (free-delivery minimums) backed by SQLAlchemy."""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SupplierSetting
from app.reorder import _normalize_supplier_for_export

MAX_FREE_DELIVERY_MIN = 100_000_000.0
_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def validate_and_normalize_supplier_key(raw_supplier: str) -> tuple[str, str]:
    """Validate raw supplier identifier and normalize with checkout grouping parity."""
    if not isinstance(raw_supplier, str):
        raise HTTPException(status_code=400, detail="Supplier key must be a string")
    cleaned = raw_supplier.strip()
    if not cleaned or cleaned == "—":
        raise HTTPException(status_code=400, detail="Supplier key must not be empty")
    key, display = _normalize_supplier_for_export(cleaned)
    if not _ALNUM_RE.sub("", display.lower()):
        raise HTTPException(
            status_code=400,
            detail="Supplier key must contain alphanumeric characters",
        )
    return key, display


def validate_free_delivery_min(value: Any) -> float | None:
    """Validate free-delivery minimum amount (non-negative finite float or None)."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise HTTPException(status_code=422, detail="freeDeliveryMin must be a finite number or null")
    num = float(value)
    if not math.isfinite(num):
        raise HTTPException(status_code=422, detail="freeDeliveryMin must be a finite number")
    if num < 0:
        raise HTTPException(status_code=422, detail="freeDeliveryMin must be non-negative")
    if num > MAX_FREE_DELIVERY_MIN:
        raise HTTPException(
            status_code=422,
            detail=f"freeDeliveryMin must not exceed {MAX_FREE_DELIVERY_MIN:g}",
        )
    return round(num, 2)


def _serialize_setting(row: SupplierSetting) -> dict[str, Any]:
    return {
        "supplierKey": row.supplier_key,
        "supplierDisplay": row.supplier_display,
        "freeDeliveryMin": round(float(row.free_delivery_min), 2) if row.free_delivery_min is not None else None,
        "updatedAt": _iso(row.updated_at),
    }


def list_free_delivery_minimums(db: Session) -> dict[str, dict[str, Any]]:
    """Return mapping of normalized supplierKey -> free-delivery minimum setting."""
    rows = db.scalars(
        select(SupplierSetting)
        .where(SupplierSetting.free_delivery_min.is_not(None))
        .order_by(SupplierSetting.supplier_display.asc())
    ).all()
    return {row.supplier_key: _serialize_setting(row) for row in rows}


def upsert_free_delivery_minimum(
    db: Session,
    raw_supplier_key: str,
    free_delivery_min: float | None,
    supplier_display: str | None = None,
) -> tuple[str, dict[str, Any] | None, dict[str, dict[str, Any]]]:
    """Create, update, or clear (when None) a supplier's free-delivery minimum."""
    supplier_key, normalized_display = validate_and_normalize_supplier_key(raw_supplier_key)
    validated_min = validate_free_delivery_min(free_delivery_min)

    existing = db.scalar(select(SupplierSetting).where(SupplierSetting.supplier_key == supplier_key))

    if validated_min is None:
        if existing is not None:
            db.delete(existing)
            db.commit()
        return supplier_key, None, list_free_delivery_minimums(db)

    cleaned_display = (supplier_display or "").strip()[:256]
    if existing is None:
        row = SupplierSetting(
            supplier_key=supplier_key,
            supplier_display=cleaned_display or normalized_display,
            free_delivery_min=validated_min,
        )
        db.add(row)
    else:
        row = existing
        row.free_delivery_min = validated_min
        if cleaned_display:
            row.supplier_display = cleaned_display

    db.commit()
    db.refresh(row)
    return supplier_key, _serialize_setting(row), list_free_delivery_minimums(db)


def delete_free_delivery_minimum(
    db: Session,
    raw_supplier_key: str,
) -> tuple[str, bool, dict[str, dict[str, Any]]]:
    """Delete a supplier's free-delivery minimum if configured."""
    supplier_key, _ = validate_and_normalize_supplier_key(raw_supplier_key)
    existing = db.scalar(select(SupplierSetting).where(SupplierSetting.supplier_key == supplier_key))
    deleted = False
    if existing is not None:
        db.delete(existing)
        db.commit()
        deleted = True
    return supplier_key, deleted, list_free_delivery_minimums(db)
