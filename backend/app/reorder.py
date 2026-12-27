from __future__ import annotations

import csv
import io
import logging
import math
import re
import time
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from app.description_matcher import (
    SupplierMatchIndex,
    _FeatureTable,
    _prepare_config,
    assign_similarity_groups,
    load_dictionary,
    match_catalog_to_supplier_items,
    populate_alternatives_for_items,
)
from app.security import sanitize_csv_cell

logger = logging.getLogger(__name__)

_PERIOD_COL_RE = re.compile(r"^PERIOD\s+(\d+)$", re.IGNORECASE)

BASE_NUMERIC_COLS = ["IN STOCK", "COST", "MARGIN"]
STRING_COLS = ["ITEMNO", "DESCRIPTION", "CAT", "SUPPLIER", "LAST PURCHASED", "LAST SOLD"]


def _detect_period_columns(columns: Iterable[str]) -> list[str]:
    """Return ordered, deduplicated PERIOD <N> column names present in the table."""
    seen_periods: set[int] = set()
    detected: list[str] = []
    for raw_col in columns:
        cleaned = str(raw_col).strip()
        m = _PERIOD_COL_RE.match(cleaned)
        if not m:
            continue
        period_num = int(m.group(1))
        if period_num in seen_periods:
            continue
        seen_periods.add(period_num)
        detected.append(cleaned)
    return detected


def _format_period_label(col: str) -> str:
    """Format 'PERIOD 15' as 'P15' for compact UI chart labels."""
    m = _PERIOD_COL_RE.match(col.strip())
    return f"P{m.group(1)}" if m else col.strip()


def _parse_stock_number(raw: Any, col_name: str) -> float:
    """Parse a stock CSV numeric cell using stdlib float, rejecting NaN/Inf."""
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError(f"Non-finite numeric value in column '{col_name}'")
        return val
    s = str(raw).strip()
    if not s:
        return 0.0
    try:
        val = float(s)
    except ValueError:
        return 0.0
    if not math.isfinite(val):
        raise ValueError(f"Non-finite numeric value '{s}' in column '{col_name}'")
    return val


@dataclass
class StockTable:
    """Lightweight stdlib container replacing a pandas DataFrame for stock CSV data."""

    columns: list[str]
    rows: list[dict[str, Any]]


def _percentile(sorted_vals: list[float], pct: float) -> float:
    """Compute a linear-interpolated percentile matching numpy.percentile(..., method='linear')."""
    n = len(sorted_vals)
    if n == 0:
        raise ValueError("Cannot compute percentile of an empty sequence")
    if n == 1:
        return sorted_vals[0]
    pos = (pct / 100.0) * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def load_stock_dataframe(file_bytes: bytes) -> StockTable:
    """Decode a cp1252 or UTF-8 (with optional BOM) STOCKLEVELINFO CSV into a normalized StockTable."""
    if not file_bytes or not file_bytes.strip():
        raise ValueError("CSV file is empty")
    if b"\x00" in file_bytes[:4096]:
        raise ValueError("File appears to be binary rather than CSV text")

    if file_bytes.startswith(b"\xef\xbb\xbf"):
        try:
            text = file_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = file_bytes[3:].decode("cp1252", errors="replace")
    else:
        try:
            text = file_bytes.decode("cp1252")
        except UnicodeDecodeError:
            text = file_bytes.decode("cp1252", errors="replace")

    if not text.strip():
        raise ValueError("CSV file is empty")

    try:
        all_rows = list(csv.reader(io.StringIO(text), strict=True))
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV file: {exc}") from exc

    if not all_rows:
        raise ValueError("CSV file has no header row")

    raw_headers = all_rows[0]
    if not raw_headers or not any(str(h).strip() for h in raw_headers):
        raise ValueError("CSV file has no header row")

    kept_indices: list[tuple[int, str]] = []
    kept_names: list[str] = []
    seen_cols: set[str] = set()
    seen_periods: set[int] = set()

    for idx, raw_hdr in enumerate(raw_headers):
        cleaned = str(raw_hdr).strip()
        if not cleaned:
            continue
        period_match = _PERIOD_COL_RE.match(cleaned)
        if period_match:
            pnum = int(period_match.group(1))
            if pnum in seen_periods:
                continue
            seen_periods.add(pnum)
        elif cleaned in seen_cols:
            continue
        else:
            seen_cols.add(cleaned)
        kept_indices.append((idx, cleaned))
        kept_names.append(cleaned)

    if not kept_names:
        raise ValueError("CSV file has no usable columns")

    period_cols = _detect_period_columns(kept_names)
    kept_name_set = set(kept_names)
    numeric_cols = [*BASE_NUMERIC_COLS, *period_cols]
    numeric_col_set = set(numeric_cols)

    final_columns = list(kept_names)
    for col in [*STRING_COLS, *BASE_NUMERIC_COLS]:
        if col not in kept_name_set:
            final_columns.append(col)
            kept_name_set.add(col)

    rows: list[dict[str, Any]] = []
    for raw_row in all_rows[1:]:
        if not raw_row:
            continue
        record: dict[str, Any] = {}
        for idx, col_name in kept_indices:
            record[col_name] = raw_row[idx] if idx < len(raw_row) else ""

        for col in STRING_COLS:
            record[col] = str(record.get(col, "")).strip()

        for col in numeric_cols:
            if col in record:
                record[col] = _parse_stock_number(record[col], col)
            else:
                record[col] = 0.0

        # Ensure any remaining non-standard columns remain clean strings
        for col_name in kept_names:
            if col_name not in numeric_col_set and col_name not in STRING_COLS:
                record[col_name] = str(record.get(col_name, ""))

        rows.append(record)

    return StockTable(columns=final_columns, rows=rows)


def compute_outlier_adjusted_average(periods: list[float]) -> tuple[int, list[int]]:
    """
    Compute an equal-weighted average across monthly periods after excluding
    high and low outliers via the 1.5 * IQR rule, rounded to the nearest integer.
    """
    clean_periods = [float(p) for p in periods]
    if not all(math.isfinite(p) for p in clean_periods):
        raise ValueError("Period sales values must be finite numbers")
    if not clean_periods:
        return 0, []

    sorted_vals = sorted(clean_periods)
    q1 = _percentile(sorted_vals, 25.0)
    q3 = _percentile(sorted_vals, 75.0)
    iqr = q3 - q1
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr

    outlier_indices = [i for i, val in enumerate(clean_periods) if val < lower or val > upper]
    outlier_set = set(outlier_indices)
    kept = [val for i, val in enumerate(clean_periods) if i not in outlier_set]
    if not kept:
        kept = clean_periods

    avg = int(round(sum(kept) / len(kept)))
    return avg, outlier_indices


def analyze_stock(
    df: StockTable,
    needs_order_only: bool = True,
    cover_months: float = 1.0,
    supplier_items: list[dict[str, Any]] | None = None,
    *,
    config: dict[str, Any] | None = None,
    supplier_index: SupplierMatchIndex | None = None,
    timing_out: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Build reorder analysis records and filter metadata from a parsed StockTable.

    When ``supplier_items`` is supplied (from loaded XML/CSV feeds), exact and
    fuzzy supplier matches are evaluated on all catalog items *before*
    ``assign_similarity_groups()`` so confirmed primary-supplier out-of-stock
    items can bypass the ``averageSales > 4`` grouping exclusion (#57). When
    ``needs_order_only=True``, cross-brand alternatives are only computed on the
    filtered result set after grouping, reusing the Pass 1 feature table,
    supplier index, and match state.
    """
    if not math.isfinite(cover_months) or cover_months <= 0:
        raise ValueError("cover_months must be a positive finite number")
    collect_timing = timing_out is not None or logger.isEnabledFor(logging.DEBUG)
    t_stage_start = time.perf_counter() if collect_timing else 0.0
    timings: dict[str, float] = timing_out if timing_out is not None else {}

    period_cols = _detect_period_columns(df.columns)
    period_labels = [_format_period_label(col) for col in period_cols]
    all_items: list[dict[str, Any]] = []
    suppliers_set: set[str] = set()
    categories_set: set[str] = set()
    reorder_count = 0

    for row in df.rows:
        monthly_sales = [round(_parse_stock_number(row.get(col), col), 2) for col in period_cols]
        avg_sales, outlier_indices = compute_outlier_adjusted_average(monthly_sales)
        in_stock = round(_parse_stock_number(row.get("IN STOCK"), "IN STOCK"), 2)
        needs_order = in_stock < (avg_sales * cover_months)

        if needs_order:
            reorder_count += 1

        # Strictly use SUPPLIER with no fallback to IMPORT SUPPLIER
        supplier = str(row["SUPPLIER"]).strip() or "—"
        cat = str(row["CAT"]).strip() or "—"

        if supplier != "—":
            suppliers_set.add(supplier)
        if cat != "—":
            categories_set.add(cat)

        all_items.append(
            {
                "itemNo": row["ITEMNO"],
                "description": row["DESCRIPTION"],
                "inStock": in_stock,
                "averageSales": avg_sales,
                "monthlySales": monthly_sales,
                "outlierIndices": outlier_indices,
                "supplier": supplier,
                "cat": cat,
                "cost": round(_parse_stock_number(row.get("COST"), "COST"), 2),
                "margin": round(_parse_stock_number(row.get("MARGIN"), "MARGIN"), 2),
                "lastPurchased": row["LAST PURCHASED"],
                "lastSold": row["LAST SOLD"],
                "needsOrder": needs_order,
            }
        )

    if collect_timing:
        timings["row_stats_ms"] = (time.perf_counter() - t_stage_start) * 1000.0

    resolved_config = config if config is not None else load_dictionary()
    prepared = supplier_index.prepared if supplier_index is not None else _prepare_config(resolved_config)
    ft_cat: _FeatureTable | None = None
    sup_idx: SupplierMatchIndex | None = supplier_index
    match_states: list[tuple[dict[int, tuple[str, int]], set[int], set[int]]] | None = None

    if supplier_items:
        ft_cat = _FeatureTable(all_items, resolved_config, code_key="itemNo", _prepared=prepared)
        if sup_idx is None:
            t_idx = time.perf_counter() if collect_timing else 0.0
            sup_idx = SupplierMatchIndex(supplier_items, resolved_config, _prepared=prepared)
            if collect_timing:
                timings["supplier_index_build_ms"] = (time.perf_counter() - t_idx) * 1000.0
        # Match supplier stock status before grouping so confirmed primary-supplier OOS
        # items are eligible to group even when averageSales > 4 (#57).
        t_match = time.perf_counter() if collect_timing else 0.0
        match_states = [] if needs_order_only else None
        match_catalog_to_supplier_items(
            all_items,
            supplier_items,
            resolved_config,
            include_alternatives=not needs_order_only,
            _ft_cat=ft_cat,
            _supplier_index=sup_idx,
            _prepared=prepared,
            _match_state_out=match_states,
        )
        if collect_timing:
            timings["match_ms"] = (time.perf_counter() - t_match) * 1000.0

    t_group = time.perf_counter() if collect_timing else 0.0
    assign_similarity_groups(all_items, resolved_config, _ft=ft_cat, _prepared=prepared)
    if collect_timing:
        timings["group_ms"] = (time.perf_counter() - t_group) * 1000.0

    if needs_order_only:
        # Keep any item that needs ordering OR belongs to a group with an item needing ordering
        groups_needing_order = {item["groupId"] for item in all_items if item["needsOrder"] and item.get("groupId")}
        filtered_indices = [
            idx
            for idx, item in enumerate(all_items)
            if item["needsOrder"] or (item.get("groupId") and item["groupId"] in groups_needing_order)
        ]
        items = [all_items[idx] for idx in filtered_indices]
        if supplier_items and ft_cat is not None and sup_idx is not None and match_states is not None:
            t_alt = time.perf_counter() if collect_timing else 0.0
            populate_alternatives_for_items(all_items, filtered_indices, ft_cat, sup_idx, match_states)
            if collect_timing:
                timings["alt_ms"] = (time.perf_counter() - t_alt) * 1000.0
    else:
        items = all_items

    if supplier_items is not None and not supplier_items:
        # Feeds enabled but none loaded: attach empty supplierMatches/imageUrl cleanly.
        match_catalog_to_supplier_items(items, supplier_items, resolved_config)

    if logger.isEnabledFor(logging.DEBUG):
        logger.debug(
            "analyze_stock items=%d total=%d reorder=%d row_stats_ms=%.2f index_ms=%.2f match_ms=%.2f group_ms=%.2f alt_ms=%.2f",
            len(items),
            len(all_items),
            reorder_count,
            timings.get("row_stats_ms", 0.0),
            timings.get("supplier_index_build_ms", 0.0),
            timings.get("match_ms", 0.0),
            timings.get("group_ms", 0.0),
            timings.get("alt_ms", 0.0),
        )

    return {
        "items": items,
        "allItemNos": [item["itemNo"] for item in all_items],
        "totalCount": len(all_items),
        "reorderCount": reorder_count,
        "suppliers": sorted(suppliers_set),
        "categories": sorted(categories_set),
        "dictionary": resolved_config,
        "periodLabels": period_labels,
    }


def _resolve_recommended_qty(item: dict[str, Any], cover_months: float = 1.0) -> int:
    """Return integer recommended quantity for an export item."""
    raw_qty = item.get("recommendedQty")
    if raw_qty is None or raw_qty == "":
        if isinstance(cover_months, bool) or not math.isfinite(cover_months) or cover_months <= 0:
            raise ValueError("cover_months must be a positive finite number")
        avg_raw = item.get("averageSales", 0)
        stock_raw = item.get("inStock", 0)
        if isinstance(avg_raw, bool) or isinstance(stock_raw, bool):
            raise ValueError("averageSales and inStock must be numeric")
        avg = float(0 if avg_raw is None or avg_raw == "" else avg_raw)
        stock = float(0 if stock_raw is None or stock_raw == "" else stock_raw)
        if not math.isfinite(avg) or not math.isfinite(stock):
            raise ValueError("averageSales and inStock must be finite numbers")
        return max(0, round(avg * cover_months - stock))
    if isinstance(raw_qty, bool):
        raise ValueError("recommendedQty must be numeric")
    val = float(raw_qty)
    if not math.isfinite(val):
        raise ValueError("recommendedQty must be a finite number")
    return max(0, round(val))


def _resolve_unit_price(item: dict[str, Any]) -> float | int:
    """Return positive unit price rounded to 2 decimals, or 0 when unavailable."""
    raw_cost = item.get("cost")
    if raw_cost is None or raw_cost == "" or isinstance(raw_cost, bool):
        return 0
    try:
        val = float(raw_cost)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(val) or val <= 0:
        return 0
    return round(val, 2)


_SUPPLIER_SUFFIX_RE = re.compile(
    r"(?i)(?:\(\s*pty\s*\)\s*ltd\.?|\b(?:pty|ptd)\s*ltd\.?|\bconsignment\s+account\b|\bconsignment\b|\brage\s+stock\b|\bdistribution\b|\blimited\b|\bcc\b)"
)
_SUPPLIER_QUALIFIER_RE = re.compile(r"(?i)^(.{4,}?)\s+\b(?:africa|micro)\b(.*)$")


def _normalize_supplier_for_export(raw_supplier: str) -> tuple[str, str]:
    """Return (group_key, display_name) for grouping like suppliers in zip export."""
    cleaned = raw_supplier.strip()
    if not cleaned or cleaned == "—":
        return "unknownsupplier", "Unknown Supplier"

    name = _SUPPLIER_SUFFIX_RE.sub(" ", cleaned)
    name = re.sub(r"\s+", " ", name).strip(" ,.-")

    # Strip trailing/qualifying regional or division words when preceded by a >=4-char name
    while True:
        m = _SUPPLIER_QUALIFIER_RE.match(name)
        if not m:
            break
        name = f"{m.group(1)} {m.group(2)}".strip(" ,.-")
        name = re.sub(r"\s+", " ", name)

    display = name or cleaned
    key = re.sub(r"[^a-z0-9]+", "", display.lower()) or "unknownsupplier"
    return key, display


def _sanitize_supplier_filename(supplier: str) -> str:
    """Convert a supplier name into a safe CSV filename stem."""
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", supplier.strip()).strip(" .")
    return cleaned or "Unknown Supplier"


def export_reorder_csv(items: list[dict[str, Any]]) -> str:
    """Export orderable items (Quantity >= 1) to inventory-software CSV format."""
    columns = ["Item Number", "Quantity", "Unit Price"]
    rows: list[tuple[str, int, float | int]] = []
    has_float_price = False
    for item in items:
        qty = _resolve_recommended_qty(item)
        if qty < 1:
            continue
        unit_price = _resolve_unit_price(item)
        if isinstance(unit_price, float):
            has_float_price = True
        rows.append((sanitize_csv_cell(str(item.get("itemNo", "") or "")), qty, unit_price))

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for item_no, qty, unit_price in rows:
        formatted_price: float | int = float(unit_price) if has_float_price else unit_price
        writer.writerow([item_no, qty, formatted_price])
    return buf.getvalue()


def export_reorder_zip(items: list[dict[str, Any]]) -> bytes:
    """Group orderable items (Quantity >= 1) by normalized supplier into <supplier>.csv files."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    display_names: dict[str, str] = {}
    for item in items:
        if _resolve_recommended_qty(item) < 1:
            continue
        key, display = _normalize_supplier_for_export(str(item.get("supplier") or ""))
        if key not in grouped:
            grouped[key] = []
            display_names[key] = display
        elif len(display) < len(display_names[key]):
            # Prefer shorter/cleaner canonical name (e.g. "Syntech" over "SYNTECH DISTRIBUTION")
            display_names[key] = display
        grouped[key].append(item)

    buf = io.BytesIO()
    used_stems: dict[str, int] = {}
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for key, supplier_items in grouped.items():
            stem = _sanitize_supplier_filename(display_names[key])
            stem_lower = stem.lower()
            count = used_stems.get(stem_lower, 0) + 1
            used_stems[stem_lower] = count
            filename = f"{stem}.csv" if count == 1 else f"{stem}_{count}.csv"
            zf.writestr(filename, export_reorder_csv(supplier_items))
    return buf.getvalue()
