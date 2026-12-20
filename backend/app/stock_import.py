"""Fincon Accounting 54-column Stock Import CSV generator, catalog index, and defaults store."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import math
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import HTTPException

import app.db as db_module
from app.description_matcher import load_dictionary
from app.description_templates import (
    extract_normalized_brand,
    format_fincon_description,
    infer_fincon_category,
    sanitize_fincon_ascii,
)
from app.paths import get_default_stock_file
from app.reorder import _normalize_supplier_for_export, load_stock_dataframe
from app.security import _parse_http_url, sanitize_csv_cell
from app.session_store import _atomic_write_bytes, session_store
from app.xml_feeds import xml_registry

STOCK_IMPORT_COLUMNS: tuple[str, ...] = (
    "STOCKNO",
    "DESCRIP",
    "COST",
    "UNIT",
    "GROUP",
    "CATEGORY",
    "TAXCODE",
    "PSTRUC",
    "SERIALNO",
    "SALACC",
    "CSTACC",
    "WARANT",
    "ITEMTYPE",
    "SUPSTOCKNO",
    "STOCKBAR",
    "NEGATIVE",
    "BINLOC",
    "SUBTYPE",
    "DISC",
    "LINECOMMS",
    "NOTES",
    "INTREF",
    "PRICELIST",
    "SECLEVEL",
    "MINMARGIN",
    "SUPPCODE",
    "URL",
    "WEIGHT",
    "BOXWIDTH",
    "BOXLENGTH",
    "BOXHEIGHT",
    "BOXQTY",
    "VOLWEIGHT",
    "COMMENT",
    "SIZEFAC",
    "BRAND",
    "PARENT",
    "WEBLIST",
    "CLASS",
    "SORDERQTY",
    "MULTIPLES",
    "IMPDUTY",
    "DUTYREF",
    "PORDERQTY",
    "POMULTIPLE",
    "LEVY",
    "LEVYTYPE",
    "LEVYREF",
    "RETAILA",
    "RETAILB",
    "RETAILC",
    "RETAILD",
    "RETAILE",
    "RETAILF",
)

DEFAULT_STOCK_IMPORT_SETTINGS: dict[str, Any] = {
    "includeHeaderRow": False,
    "unit": "",
    "group": "",
    "defaultCategory": "",
    "salacc": "",
    "cstacc": "",
    "binloc": "",
    "warant": None,
    "minmargin": None,
    "retailMarkupPct": None,
    "taxcode": 1,
    "pstruc": 1,
    "serialno": "Y",
    "itemtype": "0",
    "negative": "N",
    "pricelist": "Y",
    "seclevel": "0",
    "weblist": "Y",
    "multiples": "N",
    "pomultiple": "N",
    "levytype": "A",
    "supplierCodes": {},
}

_DEFAULT_STOCK_FILE = get_default_stock_file()


@dataclass(frozen=True)
class CatalogIndex:
    known_skus: frozenset[str]
    categories: tuple[str, ...]
    suppliers: tuple[str, ...]
    items_by_sku: dict[str, dict[str, str]]


_catalog_idx_lock = threading.RLock()
_catalog_idx_cache: tuple[Any, CatalogIndex] | None = None


def _catalog_index_sig() -> tuple[Any, bytes | None]:
    raw, epoch, filename = session_store.stock_snapshot()
    if raw is not None:
        sig: Any = (
            "active",
            epoch,
            filename,
            hashlib.sha1(raw, usedforsecurity=False).hexdigest(),
        )
        return sig, raw
    if _DEFAULT_STOCK_FILE.exists():
        st = _DEFAULT_STOCK_FILE.stat()
        return ("default", st.st_mtime_ns, st.st_size), None
    return ("missing",), None


def get_active_catalog_index() -> CatalogIndex:
    """Return cached lowercased ITEMNO set, categories, and suppliers from active stock."""
    global _catalog_idx_cache
    sig, raw = _catalog_index_sig()

    with _catalog_idx_lock:
        if _catalog_idx_cache is not None and _catalog_idx_cache[0] == sig:
            return _catalog_idx_cache[1]

    stock_bytes = raw
    if stock_bytes is None and _DEFAULT_STOCK_FILE.exists():
        stock_bytes = _DEFAULT_STOCK_FILE.read_bytes()

    if not stock_bytes:
        idx = CatalogIndex(frozenset(), (), (), {})
    else:
        df = load_stock_dataframe(stock_bytes)
        items_by_sku: dict[str, dict[str, str]] = {}
        cat_set: set[str] = set()
        sup_set: set[str] = set()
        for row in df.rows:
            item_no = str(row.get("ITEMNO") or "").strip()
            if item_no:
                key = item_no.lower()
                if key not in items_by_sku:
                    items_by_sku[key] = {
                        "itemNo": item_no,
                        "description": str(row.get("DESCRIPTION") or "").strip(),
                        "cat": str(row.get("CAT") or "").strip(),
                    }
            cat_val = str(row.get("CAT") or "").strip()
            if cat_val and cat_val != "—":
                cat_set.add(cat_val.upper())
            sup_val = str(row.get("SUPPLIER") or "").strip()
            if sup_val and sup_val != "—":
                sup_set.add(sup_val)
        skus = frozenset(items_by_sku.keys())
        cats = tuple(sorted(cat_set))
        sups = tuple(sorted(sup_set))
        idx = CatalogIndex(skus, cats, sups, items_by_sku)

    with _catalog_idx_lock:
        latest_sig, _ = _catalog_index_sig()
        if latest_sig == sig:
            _catalog_idx_cache = (sig, idx)
        elif _catalog_idx_cache is not None and _catalog_idx_cache[0] == latest_sig:
            return _catalog_idx_cache[1]
    return idx


def is_item_missing_from_catalog(
    sku: str,
    is_new_item: bool,
    known_skus: frozenset[str] | None = None,
) -> bool:
    """Return True if SKU is absent from the active catalog (or is_new_item when no catalog)."""
    if known_skus:
        norm = sku.strip().lower()
        return bool(norm) and norm not in known_skus
    return bool(is_new_item)


def resolve_same_brand_duplicate(
    sku: str,
    is_alternative: bool,
    source_item_no: str | None,
    description: str,
    supplier_key: str,
    catalog_index: CatalogIndex | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
) -> str | None:
    """
    If an alternative item is the same brand as its existing catalog source_item_no
    (and its supplier SKU is not already in the catalog), return the existing catalog
    ITEMNO so PO exports reuse it and Fincon Stock Import skips creating a duplicate.
    """
    if not is_alternative or not source_item_no:
        return None
    cat_idx = catalog_index or get_active_catalog_index()
    sku_l = sku.strip().lower()
    src_l = source_item_no.strip().lower()
    if not sku_l or not src_l or sku_l in cat_idx.known_skus:
        return None
    src_entry = cat_idx.items_by_sku.get(src_l)
    if not src_entry:
        return None

    cfg = config if config is not None else load_dictionary()
    meta = _lookup_xml_meta(xml_index, supplier_key, sku)
    src_brand = extract_normalized_brand(src_entry.get("description", ""), None, cfg)
    alt_brand = extract_normalized_brand(description, meta.get("brand"), cfg)
    if src_brand and alt_brand and src_brand == alt_brand:
        return src_entry["itemNo"]
    return None


def _clean_str(val: Any, max_len: int, upper: bool = False) -> str:
    s = sanitize_fincon_ascii(str(val or ""))
    if upper:
        s = s.upper()
    return s[:max_len].strip()


def _clean_opt_int(val: Any, min_v: int, max_v: int, field: str) -> int | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        raise HTTPException(status_code=400, detail=f"{field} must be an integer")
    if isinstance(val, float):
        if not math.isfinite(val) or not val.is_integer():
            raise HTTPException(status_code=400, detail=f"{field} must be an integer")
        num = int(val)
    else:
        try:
            num = int(val)
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"{field} must be an integer") from exc
    if num < min_v or num > max_v:
        raise HTTPException(status_code=400, detail=f"{field} must be between {min_v} and {max_v}")
    return num


def _clean_opt_float(val: Any, min_v: float, field: str) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        raise HTTPException(status_code=400, detail=f"{field} must be numeric")
    try:
        num = float(val)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"{field} must be numeric") from exc
    if not math.isfinite(num):
        raise HTTPException(status_code=400, detail=f"{field} must be a finite number")
    if num < min_v:
        raise HTTPException(status_code=400, detail=f"{field} must be >= {min_v}")
    return round(num, 4)


def _clean_enum(val: Any, allowed: tuple[str, ...], default: str, field: str) -> str:
    s = str(val if val is not None else default).strip().upper()
    if s not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"{field} must be one of {', '.join(allowed)}",
        )
    return s


def validate_stock_import_defaults(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize StockImportDefaults payload."""
    merged = {**copy.deepcopy(DEFAULT_STOCK_IMPORT_SETTINGS), **(payload or {})}

    unit = _clean_str(merged.get("unit"), 10, upper=True)
    if len(unit) > 2:
        raise HTTPException(status_code=400, detail="UNIT must be at most 2 characters")
    group = _clean_str(merged.get("group"), 20, upper=True)
    if len(group) > 6:
        raise HTTPException(status_code=400, detail="GROUP must be at most 6 characters")
    default_cat = _clean_str(merged.get("defaultCategory"), 10, upper=True)
    if len(default_cat) > 3:
        raise HTTPException(status_code=400, detail="Default CATEGORY must be at most 3 characters")
    salacc = _clean_str(merged.get("salacc"), 20, upper=True)
    if len(salacc) > 6:
        raise HTTPException(status_code=400, detail="SALACC must be at most 6 characters")
    cstacc = _clean_str(merged.get("cstacc"), 20, upper=True)
    if len(cstacc) > 6:
        raise HTTPException(status_code=400, detail="CSTACC must be at most 6 characters")
    binloc = _clean_str(merged.get("binloc"), 50, upper=True)
    if len(binloc) > 25:
        raise HTTPException(status_code=400, detail="BINLOC must be at most 25 characters")

    taxcode = _clean_opt_int(merged.get("taxcode", 1), 0, 24, "TAXCODE")
    pstruc = _clean_opt_int(merged.get("pstruc", 1), 0, 50, "PSTRUC")
    warant = _clean_opt_int(merged.get("warant"), 0, 9999, "WARANT")
    minmargin = _clean_opt_float(merged.get("minmargin"), 0.0, "MINMARGIN")
    retail_markup = _clean_opt_float(merged.get("retailMarkupPct"), 0.0, "Retail Markup %")

    raw_sup_codes = merged.get("supplierCodes") or {}
    if not isinstance(raw_sup_codes, dict):
        raise HTTPException(status_code=400, detail="supplierCodes must be an object")

    cleaned_sup_codes: dict[str, dict[str, str]] = {}
    for raw_key, entry in raw_sup_codes.items():
        if not isinstance(entry, dict):
            continue
        display = _clean_str(entry.get("supplierDisplay") or raw_key, 128)
        supp_code = _clean_str(entry.get("suppCode"), 20, upper=True)
        if len(supp_code) > 6:
            raise HTTPException(
                status_code=400,
                detail=f"SUPPCODE for '{display or raw_key}' must be at most 6 characters",
            )
        norm_key, norm_display = _normalize_supplier_for_export(display or str(raw_key))
        if supp_code:
            cleaned_sup_codes[norm_key] = {
                "supplierDisplay": entry.get("supplierDisplay") or norm_display,
                "suppCode": supp_code,
            }

    return {
        "includeHeaderRow": bool(merged.get("includeHeaderRow", False)),
        "unit": unit,
        "group": group,
        "defaultCategory": default_cat,
        "salacc": salacc,
        "cstacc": cstacc,
        "binloc": binloc,
        "warant": warant,
        "minmargin": round(minmargin, 2) if minmargin is not None else None,
        "retailMarkupPct": round(retail_markup, 2) if retail_markup is not None else None,
        "taxcode": 1 if taxcode is None else taxcode,
        "pstruc": 1 if pstruc is None else pstruc,
        "serialno": _clean_enum(merged.get("serialno"), ("Y", "N"), "Y", "SERIALNO"),
        "itemtype": _clean_enum(merged.get("itemtype"), ("0", "1", "2", "3", "4", "5"), "0", "ITEMTYPE"),
        "negative": _clean_enum(merged.get("negative"), ("Y", "N"), "N", "NEGATIVE"),
        "pricelist": _clean_enum(merged.get("pricelist"), ("Y", "N"), "Y", "PRICELIST"),
        "seclevel": _clean_enum(merged.get("seclevel"), tuple(str(i) for i in range(10)), "0", "SECLEVEL"),
        "weblist": _clean_enum(merged.get("weblist"), ("Y", "N"), "Y", "WEBLIST"),
        "multiples": _clean_enum(merged.get("multiples"), ("Y", "N"), "N", "MULTIPLES"),
        "pomultiple": _clean_enum(merged.get("pomultiple"), ("Y", "N"), "N", "POMULTIPLE"),
        "levytype": _clean_enum(merged.get("levytype"), ("A", "P"), "A", "LEVYTYPE"),
        "supplierCodes": cleaned_sup_codes,
    }


def load_stock_import_defaults() -> dict[str, Any]:
    path: Path = db_module.STOCK_IMPORT_DEFAULTS_PATH
    if not path.exists():
        return copy.deepcopy(DEFAULT_STOCK_IMPORT_SETTINGS)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return copy.deepcopy(DEFAULT_STOCK_IMPORT_SETTINGS)
        return validate_stock_import_defaults(raw)
    except (OSError, ValueError, HTTPException):
        return copy.deepcopy(DEFAULT_STOCK_IMPORT_SETTINGS)


def save_stock_import_defaults(payload: dict[str, Any]) -> dict[str, Any]:
    validated = validate_stock_import_defaults(payload)
    path: Path = db_module.STOCK_IMPORT_DEFAULTS_PATH
    _atomic_write_bytes(path, (json.dumps(validated, indent=2) + "\n").encode("utf-8"))
    return validated


def build_xml_metadata_index() -> dict[str, dict[str, Any]]:
    """Index loaded supplier XML products by (supplierKey::skuLower) and skuLower."""
    by_pair: dict[str, dict[str, Any]] = {}
    by_sku: dict[str, dict[str, Any]] = {}
    for prod in xml_registry.all_items():
        sku = str(prod.get("sku") or "").strip().lower()
        if not sku:
            continue
        sup_key, _ = _normalize_supplier_for_export(str(prod.get("supplierName") or ""))
        pair_key = f"{sup_key}::{sku}"
        if pair_key not in by_pair:
            by_pair[pair_key] = prod
        if sku not in by_sku:
            by_sku[sku] = prod
    return {"by_pair": by_pair, "by_sku": by_sku}


def _lookup_xml_meta(
    xml_index: dict[str, dict[str, Any]] | None,
    supplier_key: str,
    sku: str,
) -> dict[str, Any]:
    if not xml_index:
        return {}
    sku_l = sku.strip().lower()
    return xml_index.get("by_pair", {}).get(f"{supplier_key}::{sku_l}") or xml_index.get("by_sku", {}).get(sku_l) or {}


def preview_item_fincon_fields(
    sku: str,
    description: str,
    cat: str | None,
    supplier_key: str,
    defaults: dict[str, Any] | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Return (finconCategory, finconDescription) preview for a cart/ticket item."""
    cfg = config if config is not None else load_dictionary()
    dflts = defaults if defaults is not None else load_stock_import_defaults()
    meta = _lookup_xml_meta(xml_index, supplier_key, sku)
    resolved_cat = infer_fincon_category(
        item_cat=cat,
        raw_desc=description,
        xml_category=meta.get("category"),
        config=cfg,
        default_category=dflts.get("defaultCategory", ""),
    )
    resolved_desc = format_fincon_description(
        raw_desc=description,
        cat=resolved_cat,
        brand=meta.get("brand"),
        config=cfg,
        max_len=40,
    )
    return resolved_cat, resolved_desc


def _fmt_num4(val: Any) -> str:
    if val is None or val == "" or isinstance(val, bool):
        return ""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(num) or num <= 0:
        return ""
    return f"{num:.4f}"


def _clean_warranty_str(raw: Any) -> str:
    if raw is None or isinstance(raw, bool):
        return ""
    if isinstance(raw, int):
        return str(raw) if raw >= 0 else ""
    if isinstance(raw, float):
        if not math.isfinite(raw) or raw < 0 or not raw.is_integer():
            return ""
        return str(int(raw))
    text = str(raw).strip()
    if not text:
        return ""
    try:
        num = float(text)
    except ValueError:
        return ""
    if not math.isfinite(num) or num < 0 or not num.is_integer():
        return ""
    return str(int(num))


def _disambiguate_stockno(
    clean_full: str,
    base: str,
    seen_stocknos: set[str],
) -> str:
    """Return a deterministic <=25-char STOCKNO avoiding collisions with seen_stocknos."""
    digest = hashlib.sha256(clean_full.upper().encode("ascii", errors="ignore")).hexdigest()[:5].upper()
    stem = base[:19].rstrip(" -") or base[:19].strip() or "SKU"
    cand = f"{stem[:19]}-{digest}"[:25].strip()
    if cand and cand.lower() not in seen_stocknos:
        return cand
    for suffix_idx in range(1, 10_000):
        suffix = f"-{suffix_idx}"
        prefix_len = max(1, 25 - len(suffix))
        fallback_stem = base[:prefix_len].rstrip(" -") or base[:prefix_len].strip() or "SKU"
        alt = f"{fallback_stem[:prefix_len]}{suffix}"[:25].strip()
        if alt and alt.lower() not in seen_stocknos:
            return alt
    return cand


def build_stock_import_rows(
    items: list[dict[str, Any]],
    defaults: dict[str, Any] | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Build deduplicated 54-column Fincon StockImport rows for new item codes."""
    dflts = defaults if defaults is not None else load_stock_import_defaults()
    idx = xml_index if xml_index is not None else build_xml_metadata_index()
    cfg = config if config is not None else load_dictionary()

    # Pre-scan distinct SKUs sharing the same 25-char truncated prefix
    base_to_distinct_fulls: dict[str, set[str]] = {}
    for item in items:
        raw_sku = str(item.get("sku") or item.get("itemNo") or "").strip()
        clean_full = sanitize_fincon_ascii(raw_sku)
        base = clean_full[:25].strip()
        if not base:
            continue
        base_to_distinct_fulls.setdefault(base.lower(), set()).add(clean_full.lower())

    seen_full_skus: set[str] = set()
    seen_stocknos: set[str] = set()
    rows: list[dict[str, str]] = []
    supplier_codes: dict[str, dict[str, str]] = dflts.get("supplierCodes") or {}

    for item in items:
        raw_sku = str(item.get("sku") or item.get("itemNo") or "").strip()
        clean_full = sanitize_fincon_ascii(raw_sku)
        base = clean_full[:25].strip()
        if not base:
            continue
        full_key = clean_full.lower()
        if full_key in seen_full_skus:
            continue
        seen_full_skus.add(full_key)

        colliding_skus = base_to_distinct_fulls.get(base.lower(), set())
        if len(colliding_skus) <= 1 and base.lower() not in seen_stocknos:
            stockno = base
        elif len(clean_full) <= 25 and clean_full.lower() not in seen_stocknos:
            stockno = clean_full
        else:
            stockno = _disambiguate_stockno(clean_full, base, seen_stocknos)
        seen_stocknos.add(stockno.lower())

        supplier_key = str(item.get("supplierKey") or "").strip()
        if not supplier_key:
            supplier_key, _ = _normalize_supplier_for_export(
                str(item.get("supplierRaw") or item.get("supplierDisplay") or "")
            )

        meta = _lookup_xml_meta(idx, supplier_key, raw_sku)
        raw_desc = str(item.get("description") or raw_sku)
        cat_val = infer_fincon_category(
            item_cat=item.get("cat"),
            raw_desc=raw_desc,
            xml_category=meta.get("category"),
            config=cfg,
            default_category=dflts.get("defaultCategory", ""),
        )[:3]
        descrip = format_fincon_description(
            raw_desc=raw_desc,
            cat=cat_val,
            brand=meta.get("brand"),
            config=cfg,
            max_len=40,
        )

        try:
            cost_num = float(item.get("unitPrice") or 0.0)
        except (TypeError, ValueError):
            cost_num = 0.0
        if not math.isfinite(cost_num) or cost_num < 0:
            cost_num = 0.0
        cost_str = f"{cost_num:.4f}"

        retail_str = ""
        markup_pct = dflts.get("retailMarkupPct")
        if markup_pct is not None and cost_num > 0:
            try:
                markup_val = float(markup_pct)
            except (TypeError, ValueError):
                markup_val = None
            if markup_val is not None and math.isfinite(markup_val):
                retail_str = f"{cost_num * (1.0 + markup_val / 100.0):.4f}"

        sup_entry = supplier_codes.get(supplier_key) or {}
        supp_code = _clean_str(sup_entry.get("suppCode"), 6, upper=True)

        sup_stock_no = _clean_str(meta.get("vendorCode") or raw_sku, 25)
        raw_barcode = re.sub(r"\s+", "", sanitize_fincon_ascii(str(meta.get("barcode") or "")))
        stockbar = raw_barcode[:20]
        brand = _clean_str(meta.get("brand"), 15, upper=True)
        safe_url = _parse_http_url(meta.get("url"))
        url = _clean_str(safe_url, 200) if safe_url else ""
        warant = meta.get("warranty") if meta.get("warranty") is not None else dflts.get("warant")
        warant_str = _clean_warranty_str(warant)
        minmargin_val = dflts.get("minmargin")
        minmargin_str = ""
        if minmargin_val is not None:
            try:
                mm = float(minmargin_val)
                if math.isfinite(mm):
                    minmargin_str = f"{mm:.2f}"
            except (TypeError, ValueError):
                pass

        row: dict[str, str] = {col: "" for col in STOCK_IMPORT_COLUMNS}
        row.update(
            {
                "STOCKNO": stockno,
                "DESCRIP": descrip,
                "COST": cost_str,
                "UNIT": _clean_str(dflts.get("unit"), 2, upper=True),
                "GROUP": _clean_str(dflts.get("group"), 6, upper=True),
                "CATEGORY": cat_val,
                "TAXCODE": str(dflts.get("taxcode", 1)),
                "PSTRUC": str(dflts.get("pstruc", 1)),
                "SERIALNO": str(dflts.get("serialno", "Y")),
                "SALACC": _clean_str(dflts.get("salacc"), 6, upper=True),
                "CSTACC": _clean_str(dflts.get("cstacc"), 6, upper=True),
                "WARANT": warant_str,
                "ITEMTYPE": str(dflts.get("itemtype", "0")),
                "SUPSTOCKNO": sup_stock_no,
                "STOCKBAR": stockbar,
                "NEGATIVE": str(dflts.get("negative", "N")),
                "BINLOC": _clean_str(dflts.get("binloc"), 25, upper=True),
                "PRICELIST": str(dflts.get("pricelist", "Y")),
                "SECLEVEL": str(dflts.get("seclevel", "0")),
                "MINMARGIN": minmargin_str,
                "SUPPCODE": supp_code,
                "URL": url,
                "WEIGHT": _fmt_num4(meta.get("weight")),
                "BOXWIDTH": _fmt_num4(meta.get("boxWidth")),
                "BOXLENGTH": _fmt_num4(meta.get("boxLength")),
                "BOXHEIGHT": _fmt_num4(meta.get("boxHeight")),
                "BRAND": brand,
                "WEBLIST": str(dflts.get("weblist", "Y")),
                "MULTIPLES": str(dflts.get("multiples", "N")),
                "POMULTIPLE": str(dflts.get("pomultiple", "N")),
                "LEVYTYPE": str(dflts.get("levytype", "A")),
                "RETAILA": retail_str,
                "RETAILB": retail_str,
                "RETAILC": retail_str,
                "RETAILD": retail_str,
                "RETAILE": retail_str,
                "RETAILF": retail_str,
            }
        )
        rows.append(row)

    return rows


def export_stock_import_csv(
    items: list[dict[str, Any]],
    defaults: dict[str, Any] | None = None,
    xml_index: dict[str, dict[str, Any]] | None = None,
    config: dict[str, Any] | None = None,
) -> bytes:
    """Serialize Stock Import rows to Fincon cp1252 CRLF CSV bytes."""
    dflts = defaults if defaults is not None else load_stock_import_defaults()
    rows = build_stock_import_rows(items, defaults=dflts, xml_index=xml_index, config=config)

    buf = io.StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=list(STOCK_IMPORT_COLUMNS),
        extrasaction="ignore",
        lineterminator="\r\n",
    )
    if dflts.get("includeHeaderRow", False):
        writer.writeheader()
    for r in rows:
        safe_row = {k: sanitize_csv_cell(v) for k, v in r.items()}
        writer.writerow(safe_row)

    return buf.getvalue().encode("cp1252", errors="replace")
