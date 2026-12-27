"""Customer-facing pricing settings, margin/VAT/rounding calculations, and public catalog projection."""

from __future__ import annotations

import copy
import csv
import hashlib
import json
import logging
import math
import threading
from collections import OrderedDict
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import HTTPException

import app.db as db_module
import app.description_matcher as description_matcher
from app.description_matcher import load_dictionary
from app.description_templates import infer_fincon_category, sanitize_fincon_ascii
from app.reorder import load_stock_dataframe
from app.security import _parse_http_url
from app.session_store import _atomic_write_bytes
from app.xml_feeds import xml_registry

logger = logging.getLogger(__name__)

ROUNDING_MODES: tuple[str, ...] = ("exact", "nearest_1", "nearest_5", "dot_99")
SORT_OPTIONS: tuple[str, ...] = ("description", "sku", "category", "price_asc", "price_desc")

DEFAULT_VAT_PCT = 15.0
DEFAULT_MARGIN_PCT = 25.0
DEFAULT_ROUNDING_MODE = "exact"

MIN_VAT_PCT = 0.0
MAX_VAT_PCT = 100.0
MIN_MARGIN_PCT = 0.0
MAX_MARGIN_PCT = 500.0
MAX_CATEGORY_KEY_LEN = 32
MAX_CATEGORY_MARGINS = 500

FALLBACK_CATEGORY = "OTHER"

DEFAULT_PRICING_SETTINGS: dict[str, Any] = {
    "vatPct": DEFAULT_VAT_PCT,
    "defaultMarginPct": DEFAULT_MARGIN_PCT,
    "categoryMargins": {},
    "roundingMode": DEFAULT_ROUNDING_MODE,
}

_pricing_lock = threading.RLock()
_pricing_catalog_lock = threading.RLock()
_pricing_catalog_cache: OrderedDict[tuple[Any, ...], tuple[list[dict[str, Any]], list[str], float]] = OrderedDict()
_pricing_catalog_generation = 0
_PRICING_CATALOG_CACHE_MAX = 4


def invalidate_pricing_catalog_cache() -> None:
    """Clear the cached public pricing catalog."""
    global _pricing_catalog_generation
    with _pricing_catalog_lock:
        _pricing_catalog_generation += 1
        _pricing_catalog_cache.clear()


def normalize_category_key(raw: Any) -> str:
    """Normalize a category code to uppercase ASCII for consistent margin lookups."""
    if not isinstance(raw, str):
        return ""
    cleaned = sanitize_fincon_ascii(raw).upper().strip()
    if cleaned in {"", "-", "—", "NONE", "N/A"}:
        return ""
    return cleaned


def _clean_pct(raw: Any, min_val: float, max_val: float, field: str) -> float:
    if isinstance(raw, bool) or raw is None:
        raise HTTPException(status_code=400, detail=f"{field} must be a finite number")
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(status_code=400, detail=f"{field} must be a finite number") from exc
    if not math.isfinite(value):
        raise HTTPException(status_code=400, detail=f"{field} must be a finite number")
    if value < min_val or value > max_val:
        raise HTTPException(
            status_code=400,
            detail=f"{field} must be between {min_val:g} and {max_val:g}",
        )
    rounded = round(value, 4)
    return 0.0 if rounded == 0 else rounded


def validate_pricing_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize pricing settings payload."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Pricing settings payload must be an object")

    unknown_keys = sorted(set(payload.keys()) - {"vatPct", "defaultMarginPct", "categoryMargins", "roundingMode"})
    if unknown_keys:
        raise HTTPException(
            status_code=400,
            detail=f"Unexpected pricing settings field(s): {', '.join(unknown_keys)}",
        )

    vat_pct = _clean_pct(
        payload.get("vatPct", DEFAULT_VAT_PCT),
        MIN_VAT_PCT,
        MAX_VAT_PCT,
        "vatPct",
    )
    default_margin_pct = _clean_pct(
        payload.get("defaultMarginPct", DEFAULT_MARGIN_PCT),
        MIN_MARGIN_PCT,
        MAX_MARGIN_PCT,
        "defaultMarginPct",
    )

    raw_rounding = payload.get("roundingMode", DEFAULT_ROUNDING_MODE)
    if not isinstance(raw_rounding, str):
        raise HTTPException(status_code=400, detail="roundingMode must be a string")
    rounding_mode = raw_rounding.strip()
    if rounding_mode not in ROUNDING_MODES:
        raise HTTPException(
            status_code=400,
            detail=f"roundingMode must be one of {', '.join(ROUNDING_MODES)}",
        )

    raw_cat_margins = payload.get("categoryMargins", {})
    if not isinstance(raw_cat_margins, dict):
        raise HTTPException(status_code=400, detail="categoryMargins must be an object")
    if len(raw_cat_margins) > MAX_CATEGORY_MARGINS:
        raise HTTPException(
            status_code=400,
            detail=f"categoryMargins cannot exceed {MAX_CATEGORY_MARGINS} entries",
        )

    cleaned_cat_margins: dict[str, float] = {}
    for raw_key, raw_val in raw_cat_margins.items():
        if not isinstance(raw_key, str):
            raise HTTPException(status_code=400, detail="Category margin keys must be strings")
        key = normalize_category_key(raw_key)
        if not key:
            raise HTTPException(status_code=400, detail="Category margin key must not be empty")
        if len(key) > MAX_CATEGORY_KEY_LEN:
            raise HTTPException(
                status_code=400,
                detail=f"Category margin key '{key}' exceeds {MAX_CATEGORY_KEY_LEN} characters",
            )
        if key in cleaned_cat_margins:
            raise HTTPException(
                status_code=400,
                detail=f"Duplicate category margin rule for '{key}'",
            )
        cleaned_cat_margins[key] = _clean_pct(
            raw_val,
            MIN_MARGIN_PCT,
            MAX_MARGIN_PCT,
            f"categoryMargins.{key}",
        )

    return {
        "vatPct": vat_pct,
        "defaultMarginPct": default_margin_pct,
        "categoryMargins": dict(sorted(cleaned_cat_margins.items())),
        "roundingMode": rounding_mode,
    }


def _reject_nonfinite_json_constant(token: str) -> Any:
    raise ValueError(f"Non-standard JSON constant '{token}' is not allowed")


def load_pricing_settings() -> dict[str, Any]:
    """Load persisted pricing settings from PRICING_SETTINGS_PATH, falling back to safe defaults."""
    path: Path = db_module.PRICING_SETTINGS_PATH
    if not path.exists():
        return copy.deepcopy(DEFAULT_PRICING_SETTINGS)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_nonfinite_json_constant)
        if not isinstance(raw, dict):
            return copy.deepcopy(DEFAULT_PRICING_SETTINGS)
        return validate_pricing_settings(raw)
    except (OSError, ValueError, HTTPException) as exc:
        logger.warning("Failed to load pricing settings from %s; using defaults: %s", path, exc)
        return copy.deepcopy(DEFAULT_PRICING_SETTINGS)


def save_pricing_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically persist pricing settings to PRICING_SETTINGS_PATH."""
    validated = validate_pricing_settings(payload)
    encoded = (json.dumps(validated, indent=2, allow_nan=False) + "\n").encode("utf-8")
    with _pricing_lock:
        _atomic_write_bytes(db_module.PRICING_SETTINGS_PATH, encoded)
    invalidate_pricing_catalog_cache()
    return validated


def resolve_margin_pct(category: str | None, settings: dict[str, Any]) -> float:
    """Resolve the margin percentage for a category, falling back to defaultMarginPct."""
    cat_key = normalize_category_key(category)
    cat_margins = settings.get("categoryMargins") or {}
    if cat_key and cat_key in cat_margins:
        return float(cat_margins[cat_key])
    return float(settings.get("defaultMarginPct", DEFAULT_MARGIN_PCT))


def apply_rounding(price: Decimal, rounding_mode: str) -> Decimal:
    """Apply the configured customer-facing rounding mode to a positive Decimal price.

    ``dot_99`` uses retail psychological pricing via ``ROUND_CEILING - 0.01``:
    values in ``(0, 1.00]`` round to ``0.99``, exact integers ``n >= 1`` round
    to ``(n - 1).99`` (e.g. ``100.00 -> 99.99``), and fractional values above
    an integer round to ``n.99`` (e.g. ``100.01 -> 100.99``). This matches the
    frontend preview in ``frontend/src/lib/pricingFormat.ts``.
    """
    if rounding_mode == "exact":
        return price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rounding_mode == "nearest_1":
        return price.quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))
    if rounding_mode == "nearest_5":
        fives = (price / Decimal("5")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return (fives * Decimal("5")).quantize(Decimal("0.01"))
    if rounding_mode == "dot_99":
        cents = price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if cents <= Decimal("0"):
            return Decimal("0.00")
        if cents <= Decimal("1.00"):
            return Decimal("0.99")
        whole = cents.to_integral_value(rounding=ROUND_CEILING)
        return (whole - Decimal("0.01")).quantize(Decimal("0.01"))
    raise ValueError(f"Unsupported rounding mode: {rounding_mode}")


def _parse_positive_price(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        num = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(num) or num <= 0:
        return None
    try:
        dec = Decimal(str(num))
    except InvalidOperation:
        return None
    if not dec.is_finite() or dec <= Decimal("0"):
        return None
    return dec


def calculate_customer_price(
    price_excl: Any,
    category: str | None,
    settings: dict[str, Any],
) -> float | None:
    """
    Calculate customer-facing incl-VAT price from base excl-VAT price:
      price_with_margin_excl = price_excl * (1 + category_margin_pct / 100)
      customer_price_incl = price_with_margin_excl * (1 + vat_pct / 100)
    Returns None when price_excl is missing, zero, negative, or non-finite.
    """
    base = _parse_positive_price(price_excl)
    if base is None:
        return None

    margin_pct = Decimal(str(resolve_margin_pct(category, settings)))
    vat_pct = Decimal(str(settings.get("vatPct", DEFAULT_VAT_PCT)))
    rounding_mode = str(settings.get("roundingMode", DEFAULT_ROUNDING_MODE))

    price_with_margin_excl = base * (Decimal("1") + margin_pct / Decimal("100"))
    customer_price_incl = price_with_margin_excl * (Decimal("1") + vat_pct / Decimal("100"))
    rounded = apply_rounding(customer_price_incl, rounding_mode)
    return float(rounded)


def _offer_rank(price: float | None, stock_qty: int | None) -> tuple[int, float, int]:
    """Rank supplier offers so an in-stock offer always beats OOS/unknown offers.

    Tier order (lower is better):
      0: in-stock with a positive price
      1: in-stock without a price (avoids pairing an OOS price with in-stock qty)
      2: unknown stock (``None``) with a positive price
      3: out-of-stock (``0``) with a positive price
      4: unknown stock without a price
      5: out-of-stock without a price
    Within the same tier, prefer the lowest price, then highest stock quantity.
    """
    in_stock = stock_qty is not None and stock_qty > 0
    has_price = price is not None
    if in_stock:
        tier = 0 if has_price else 1
    elif stock_qty is None:
        tier = 2 if has_price else 4
    else:
        tier = 3 if has_price else 5
    return (tier, price if price is not None else math.inf, -(stock_qty if stock_qty is not None else 0))


def _merge_feed_item(target: dict[str, Any] | None, prod: dict[str, Any]) -> dict[str, Any]:
    raw_sku = str(prod.get("sku") or "").strip()
    raw_desc = str(prod.get("description") or "").strip()
    raw_cat = str(prod.get("category") or "").strip()
    image_url = _parse_http_url(prod.get("imageUrl"))

    raw_price = prod.get("price")
    price_val: float | None = None
    if raw_price is not None and not isinstance(raw_price, bool):
        try:
            pf = float(raw_price)
            if math.isfinite(pf) and pf > 0:
                price_val = pf
        except (TypeError, ValueError, OverflowError):
            price_val = None

    raw_qty = prod.get("stockQty")
    qty_val: int | None = None
    if raw_qty is not None and not isinstance(raw_qty, bool):
        try:
            qf = float(raw_qty)
            if math.isfinite(qf):
                qty_val = max(0, int(qf))
        except (TypeError, ValueError, OverflowError):
            qty_val = None

    if target is None:
        return {
            "sku": raw_sku,
            "description": raw_desc or raw_sku,
            "category": raw_cat,
            "imageUrl": image_url,
            "price": price_val,
            "stockQty": qty_val,
        }

    if not target["description"] and raw_desc:
        target["description"] = raw_desc
    if not target["category"] and raw_cat:
        target["category"] = raw_cat
    if not target["imageUrl"] and image_url:
        target["imageUrl"] = image_url
    # Keep (price, stockQty) paired from the winning offer instead of mixing min(price) and max(stockQty).
    if _offer_rank(price_val, qty_val) < _offer_rank(target["price"], target["stockQty"]):
        target["price"] = price_val
        target["stockQty"] = qty_val
    return target


def _resolve_raw_catalog_items(
    *,
    stock_bytes: bytes | None = None,
    default_stock_file: Path | None = None,
    feeds_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Combine internal catalog rows and loaded XML/CSV supplier feed rows into
    internal unpriced records deduplicated by lowercased SKU (never returned directly).
    """
    if feeds_dir is not None:
        xml_registry.sync_local_directory(feeds_dir)

    cfg = load_dictionary()
    feed_by_sku: dict[str, dict[str, Any]] = {}
    for prod in xml_registry.all_items():
        sku = str(prod.get("sku") or "").strip()
        if not sku:
            continue
        key = sku.lower()
        feed_by_sku[key] = _merge_feed_item(feed_by_sku.get(key), prod)

    effective_stock_bytes = stock_bytes
    if effective_stock_bytes is None and default_stock_file is not None and default_stock_file.exists():
        try:
            effective_stock_bytes = default_stock_file.read_bytes()
        except OSError as exc:
            logger.warning("Unable to read default stock file for pricing catalog: %s", exc)
            effective_stock_bytes = None

    records: list[dict[str, Any]] = []
    seen_skus: set[str] = set()

    if effective_stock_bytes:
        try:
            df = load_stock_dataframe(effective_stock_bytes)
        except (ValueError, csv.Error) as exc:
            logger.warning("Unable to parse stock file for pricing catalog: %s", exc)
            df = None
        if df is not None:
            for row in df.rows:
                sku = str(row.get("ITEMNO") or "").strip()
                if not sku:
                    continue
                key = sku.lower()
                if key in seen_skus:
                    continue
                seen_skus.add(key)

                description = str(row.get("DESCRIPTION") or "").strip() or sku
                feed_meta = feed_by_sku.get(key)
                resolved_cat = (
                    infer_fincon_category(
                        item_cat=row.get("CAT"),
                        raw_desc=description,
                        xml_category=feed_meta["category"] if feed_meta else None,
                        config=cfg,
                    )
                    or FALLBACK_CATEGORY
                )

                raw_cost = row.get("COST")
                base_price = raw_cost if _parse_positive_price(raw_cost) is not None else None
                if base_price is None and feed_meta is not None:
                    base_price = feed_meta["price"]

                raw_in_stock = row.get("IN STOCK")
                in_stock_num = 0.0
                if raw_in_stock is not None and not isinstance(raw_in_stock, bool):
                    try:
                        parsed = float(raw_in_stock)
                        if math.isfinite(parsed):
                            in_stock_num = parsed
                    except (TypeError, ValueError, OverflowError):
                        in_stock_num = 0.0

                if in_stock_num > 0:
                    availability = "in_stock"
                elif feed_meta is not None and feed_meta["stockQty"] is not None and feed_meta["stockQty"] > 0:
                    availability = "available_to_order"
                else:
                    availability = "out_of_stock"

                image_url = _parse_http_url(feed_meta["imageUrl"]) if feed_meta else None
                records.append(
                    {
                        "sku": sku,
                        "description": description,
                        "category": resolved_cat,
                        "imageUrl": image_url,
                        "availability": availability,
                        "priceExcl": base_price,
                    }
                )

    for key, feed_meta in feed_by_sku.items():
        if key in seen_skus:
            continue
        seen_skus.add(key)
        sku = feed_meta["sku"]
        description = feed_meta["description"] or sku
        resolved_cat = (
            infer_fincon_category(
                item_cat=None,
                raw_desc=description,
                xml_category=feed_meta["category"],
                config=cfg,
            )
            or FALLBACK_CATEGORY
        )
        stock_qty = feed_meta["stockQty"]
        if stock_qty is not None and stock_qty > 0:
            availability = "available_to_order"
        elif stock_qty is not None:
            availability = "out_of_stock"
        else:
            availability = "on_request"
        records.append(
            {
                "sku": sku,
                "description": description,
                "category": resolved_cat,
                "imageUrl": _parse_http_url(feed_meta["imageUrl"]),
                "availability": availability,
                "priceExcl": feed_meta["price"],
            }
        )

    return records


def list_known_pricing_categories(
    *,
    stock_bytes: bytes | None = None,
    default_stock_file: Path | None = None,
    feeds_dir: Path | None = None,
    settings: dict[str, Any] | None = None,
) -> list[str]:
    """Return sorted category codes across active catalog, supplier feeds, and configured rules."""
    raw_items = _resolve_raw_catalog_items(
        stock_bytes=stock_bytes,
        default_stock_file=default_stock_file,
        feeds_dir=feeds_dir,
    )
    cats = {item["category"] for item in raw_items if item.get("category")}
    active_settings = settings if settings is not None else load_pricing_settings()
    for key in (active_settings.get("categoryMargins") or {}).keys():
        norm = normalize_category_key(key)
        if norm:
            cats.add(norm)
    return sorted(cats)


def _stock_signature(stock_bytes: bytes | None, default_stock_file: Path | None) -> tuple[Any, ...]:
    if stock_bytes is not None:
        return ("bytes", len(stock_bytes), hashlib.sha1(stock_bytes, usedforsecurity=False).hexdigest())
    if default_stock_file is not None:
        try:
            stat = default_stock_file.stat()
            return ("file", str(default_stock_file.resolve()), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return ("missing", str(default_stock_file))
    return ("none",)


def _dictionary_signature() -> str:
    h = hashlib.sha1(usedforsecurity=False)
    for path in (description_matcher.DICTIONARY_PATH, description_matcher.DICTIONARY_OVERRIDES_PATH):
        try:
            if path.exists():
                h.update(path.read_bytes())
            else:
                h.update(b"none")
        except OSError:
            h.update(b"error")
    return h.hexdigest()


def _settings_signature(settings: dict[str, Any] | None) -> tuple[Any, ...]:
    if settings is not None:
        try:
            return ("inline", json.dumps(settings, sort_keys=True, separators=(",", ":"), allow_nan=False))
        except (TypeError, ValueError):
            return ("inline_repr", repr(settings))
    path: Path = db_module.PRICING_SETTINGS_PATH
    try:
        if path.exists():
            raw = path.read_bytes()
            return ("file", str(path.resolve()), hashlib.sha1(raw, usedforsecurity=False).hexdigest())
    except OSError:
        return ("error", str(path))
    return ("default", str(path.resolve()))


def _build_public_pricing_catalog_cached(
    *,
    stock_bytes: bytes | None = None,
    default_stock_file: Path | None = None,
    feeds_dir: Path | None = None,
    settings: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str], float]:
    """Return a cached (public_items, categories, vat_pct) tuple keyed on all input signatures."""
    if feeds_dir is not None:
        _, feeds_sig = xml_registry.sync_local_directory_with_version(feeds_dir)
    else:
        feeds_sig = xml_registry.version_key()

    stock_sig = _stock_signature(stock_bytes, default_stock_file)
    dict_sig = _dictionary_signature()
    settings_sig = _settings_signature(settings)
    cache_key = (stock_sig, feeds_sig, dict_sig, settings_sig)

    with _pricing_catalog_lock:
        cached = _pricing_catalog_cache.get(cache_key)
        if cached is not None:
            _pricing_catalog_cache.move_to_end(cache_key)
            return cached
        gen = _pricing_catalog_generation

    active_settings = settings if settings is not None else load_pricing_settings()
    raw_items = _resolve_raw_catalog_items(
        stock_bytes=stock_bytes,
        default_stock_file=default_stock_file,
        feeds_dir=None,
    )

    public_items: list[dict[str, Any]] = []
    categories: set[str] = set()
    for item in raw_items:
        category = str(item["category"])
        categories.add(category)
        public_items.append(
            {
                "sku": str(item["sku"]),
                "description": str(item["description"]),
                "category": category,
                "imageUrl": _parse_http_url(item["imageUrl"]),
                "availability": str(item["availability"]),
                "priceInclVat": calculate_customer_price(item["priceExcl"], category, active_settings),
            }
        )

    result = (public_items, sorted(categories), float(active_settings.get("vatPct", DEFAULT_VAT_PCT)))
    with _pricing_catalog_lock:
        if _pricing_catalog_generation == gen:
            _pricing_catalog_cache[cache_key] = result
            _pricing_catalog_cache.move_to_end(cache_key)
            while len(_pricing_catalog_cache) > _PRICING_CATALOG_CACHE_MAX:
                _pricing_catalog_cache.popitem(last=False)
    return result


def build_public_pricing_catalog(
    *,
    stock_bytes: bytes | None = None,
    default_stock_file: Path | None = None,
    feeds_dir: Path | None = None,
    settings: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[str], float]:
    """
    Build the strictly customer-safe priced catalog list, category list, and active VAT %.
    Every item contains ONLY: sku, description, category, imageUrl, availability, priceInclVat.
    """
    items, categories, vat_pct = _build_public_pricing_catalog_cached(
        stock_bytes=stock_bytes,
        default_stock_file=default_stock_file,
        feeds_dir=feeds_dir,
        settings=settings,
    )
    return list(items), list(categories), vat_pct


def query_public_pricing_items(
    *,
    q: str = "",
    category: str | None = None,
    in_stock_only: bool = False,
    sort: str = "description",
    page: int = 1,
    page_size: int = 24,
    stock_bytes: bytes | None = None,
    default_stock_file: Path | None = None,
    feeds_dir: Path | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Filter, sort, and paginate the customer-safe public pricing catalog."""
    items, categories, vat_pct = _build_public_pricing_catalog_cached(
        stock_bytes=stock_bytes,
        default_stock_file=default_stock_file,
        feeds_dir=feeds_dir,
        settings=settings,
    )

    filtered = items
    norm_category = normalize_category_key(category) if category else ""
    if norm_category:
        filtered = [it for it in filtered if it["category"].upper() == norm_category]

    if in_stock_only:
        filtered = [it for it in filtered if it["availability"] == "in_stock"]

    q_tokens = [tok for tok in q.strip().lower().split() if tok]
    if q_tokens:
        filtered = [
            it
            for it in filtered
            if all(tok in f"{it['sku']} {it['description']} {it['category']}".lower() for tok in q_tokens)
        ]

    if sort == "sku":
        filtered.sort(key=lambda it: (it["sku"].lower(), it["description"].lower()))
    elif sort == "category":
        filtered.sort(key=lambda it: (it["category"].lower(), it["description"].lower(), it["sku"].lower()))
    elif sort == "price_asc":
        filtered.sort(
            key=lambda it: (
                it["priceInclVat"] is None,
                it["priceInclVat"] if it["priceInclVat"] is not None else 0.0,
                it["description"].lower(),
            )
        )
    elif sort == "price_desc":
        filtered.sort(
            key=lambda it: (
                it["priceInclVat"] is None,
                -(it["priceInclVat"] if it["priceInclVat"] is not None else 0.0),
                it["description"].lower(),
            )
        )
    else:
        filtered.sort(key=lambda it: (it["description"].lower(), it["sku"].lower()))

    total_items = len(filtered)
    total_pages = max(1, math.ceil(total_items / page_size)) if total_items > 0 else 1
    safe_page = min(max(1, page), total_pages)
    start = (safe_page - 1) * page_size
    page_items = filtered[start : start + page_size]

    return {
        "items": page_items,
        "categories": categories,
        "totalItems": total_items,
        "page": safe_page,
        "pageSize": page_size,
        "totalPages": total_pages,
        "vatPct": vat_pct,
        "currency": "ZAR",
    }
