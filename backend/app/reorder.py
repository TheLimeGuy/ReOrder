from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable
from typing import Any

import numpy as np
import pandas as pd

from app.description_matcher import assign_similarity_groups, load_dictionary
from app.security import sanitize_csv_cell

_PERIOD_COL_RE = re.compile(r"^PERIOD\s+(\d+)$", re.IGNORECASE)

BASE_NUMERIC_COLS = ["IN STOCK", "COST", "MARGIN"]
STRING_COLS = ["ITEMNO", "DESCRIPTION", "CAT", "SUPPLIER", "LAST PURCHASED", "LAST SOLD"]


def _detect_period_columns(columns: Iterable[str]) -> list[str]:
    """Return ordered PERIOD <N> column names present in the DataFrame."""
    return [str(col) for col in columns if _PERIOD_COL_RE.match(str(col).strip())]


def _format_period_label(col: str) -> str:
    """Format 'PERIOD 15' as 'P15' for compact UI chart labels."""
    m = _PERIOD_COL_RE.match(col.strip())
    return f"P{m.group(1)}" if m else col.strip()


def load_stock_dataframe(file_bytes: bytes) -> pd.DataFrame:
    """Decode a cp1252-encoded STOCKLEVELINFO CSV into a normalized DataFrame."""
    try:
        text = file_bytes.decode("cp1252")
    except UnicodeDecodeError:
        text = file_bytes.decode("cp1252", errors="replace")

    df = pd.read_csv(io.StringIO(text), dtype=str).fillna("")

    for col in STRING_COLS:
        if col in df.columns:
            df[col] = df[col].astype(str).str.strip()
        else:
            df[col] = ""

    period_cols = _detect_period_columns(df.columns)
    for col in [*BASE_NUMERIC_COLS, *period_cols]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
        else:
            df[col] = 0.0

    return df


def compute_outlier_adjusted_average(periods: list[float]) -> tuple[int, list[int]]:
    """
    Compute an equal-weighted average across monthly periods after excluding
    high and low outliers via the 1.5 * IQR rule, rounded to the nearest integer.
    """
    arr = np.asarray(periods, dtype=float)
    if arr.size == 0:
        return 0, []

    q1, q3 = np.percentile(arr, [25, 75])
    iqr = q3 - q1
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr

    outlier_mask = (arr < lower) | (arr > upper)
    kept = arr[~outlier_mask]
    if kept.size == 0:
        kept = arr

    avg = int(round(float(np.mean(kept))))
    outlier_indices = [int(i) for i in np.where(outlier_mask)[0]]
    return avg, outlier_indices


def analyze_stock(
    df: pd.DataFrame,
    needs_order_only: bool = True,
    cover_months: float = 1.0,
) -> dict[str, Any]:
    """Build reorder analysis records and filter metadata from a stock DataFrame."""
    period_cols = _detect_period_columns(df.columns)
    period_labels = [_format_period_label(col) for col in period_cols]
    all_items: list[dict[str, Any]] = []
    suppliers_set: set[str] = set()
    categories_set: set[str] = set()
    reorder_count = 0

    for row in df.to_dict(orient="records"):
        monthly_sales = [round(float(row[col]), 2) for col in period_cols]
        avg_sales, outlier_indices = compute_outlier_adjusted_average(monthly_sales)
        in_stock = round(float(row["IN STOCK"]), 2)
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
                "cost": round(float(row["COST"]), 2),
                "margin": round(float(row["MARGIN"]), 2),
                "lastPurchased": row["LAST PURCHASED"],
                "lastSold": row["LAST SOLD"],
                "needsOrder": needs_order,
            }
        )

    config = load_dictionary()
    assign_similarity_groups(all_items, config)

    if needs_order_only:
        # Keep any item that needs ordering OR belongs to a group with an item needing ordering
        groups_needing_order = {
            item["groupId"]
            for item in all_items
            if item["needsOrder"] and item.get("groupId")
        }
        items = [
            item
            for item in all_items
            if item["needsOrder"]
            or (item.get("groupId") and item["groupId"] in groups_needing_order)
        ]
    else:
        items = all_items

    return {
        "items": items,
        "allItemNos": [item["itemNo"] for item in all_items],
        "totalCount": len(all_items),
        "reorderCount": reorder_count,
        "suppliers": sorted(suppliers_set),
        "categories": sorted(categories_set),
        "dictionary": config,
        "periodLabels": period_labels,
    }


def _resolve_recommended_qty(item: dict[str, Any]) -> int:
    """Return integer recommended quantity for an export item."""
    raw_qty = item.get("recommendedQty")
    if raw_qty is None or raw_qty == "":
        avg = float(item.get("averageSales", 0) or 0)
        stock = float(item.get("inStock", 0) or 0)
        return max(0, round(avg - stock))
    return max(0, round(float(raw_qty)))


def _resolve_unit_price(item: dict[str, Any]) -> float | int:
    """Return positive unit price rounded to 2 decimals, or 0 when unavailable."""
    raw_cost = item.get("cost")
    if raw_cost is None or raw_cost == "":
        return 0
    try:
        val = float(raw_cost)
    except (TypeError, ValueError):
        return 0
    if not np.isfinite(val) or val <= 0:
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
    rows: list[dict[str, Any]] = []
    for item in items:
        qty = _resolve_recommended_qty(item)
        if qty < 1:
            continue
        rows.append(
            {
                "Item Number": sanitize_csv_cell(str(item.get("itemNo", "") or "")),
                "Quantity": qty,
                "Unit Price": _resolve_unit_price(item),
            }
        )
    export_df = pd.DataFrame(rows, columns=columns)
    return export_df.to_csv(index=False)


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
