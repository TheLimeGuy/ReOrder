from __future__ import annotations

import io
from typing import Any

import numpy as np
import pandas as pd

from app.description_matcher import assign_similarity_groups, load_dictionary

PERIOD_COLS = [
    "PERIOD 15",
    "PERIOD 16",
    "PERIOD 17",
    "PERIOD 18",
    "PERIOD 19",
    "PERIOD 20",
]

NUMERIC_COLS = ["IN STOCK", "COST", "MARGIN", *PERIOD_COLS]
STRING_COLS = ["ITEMNO", "DESCRIPTION", "CAT", "SUPPLIER", "LAST PURCHASED", "LAST SOLD"]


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

    for col in NUMERIC_COLS:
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
    all_items: list[dict[str, Any]] = []
    suppliers_set: set[str] = set()
    categories_set: set[str] = set()
    reorder_count = 0

    for row in df.to_dict(orient="records"):
        monthly_sales = [round(float(row[col]), 2) for col in PERIOD_COLS]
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

    items = [item for item in all_items if item["needsOrder"]] if needs_order_only else all_items

    if needs_order_only:
        group_counts: dict[str, int] = {}
        for item in items:
            gid = item.get("groupId")
            if gid:
                group_counts[gid] = group_counts.get(gid, 0) + 1
        for item in items:
            gid = item.get("groupId")
            if gid:
                cnt = group_counts.get(gid, 1)
                if cnt <= 1:
                    item["groupId"] = None
                    item["groupLabel"] = None
                    item["groupSize"] = 1
                else:
                    item["groupSize"] = cnt

    return {
        "items": items,
        "totalCount": len(all_items),
        "reorderCount": reorder_count,
        "suppliers": sorted(suppliers_set),
        "categories": sorted(categories_set),
        "dictionary": config,
    }


def export_reorder_csv(items: list[dict[str, Any]]) -> str:
    """Export filtered stock items to CSV with only the requested tabular columns."""
    columns = [
        ("itemNo", "Itemno"),
        ("description", "Desc"),
        ("recommendedQty", "Recommended Qty"),
        ("inStock", "In Stock"),
        ("averageSales", "Average Sales"),
        ("supplier", "Supplier"),
        ("cat", "Cat"),
        ("cost", "Cost"),
        ("margin", "Margin"),
        ("lastPurchased", "Last Purchased"),
        ("lastSold", "Last Sold"),
    ]
    rows = []
    for item in items:
        row_data = {label: item.get(key, "") for key, label in columns}
        if row_data["Recommended Qty"] == "":
            avg = float(item.get("averageSales", 0) or 0)
            stock = float(item.get("inStock", 0) or 0)
            row_data["Recommended Qty"] = max(0, round(avg - stock))
        rows.append(row_data)
    export_df = pd.DataFrame(rows, columns=[label for _, label in columns])
    return export_df.to_csv(index=False)
