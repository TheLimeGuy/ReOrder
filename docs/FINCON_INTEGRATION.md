# Fincon Integration Guide

This document describes ReOrder's input catalog export (`STOCKLEVELINFO.TXT`), the 54-column Fincon Accounting Stock Import CSV export ([`backend/app/stock_import.py`](../backend/app/stock_import.py)), PO CSV/ZIP exports, and accounting defaults.

---

## 1. Input Catalog Export (`STOCKLEVELINFO.TXT`)

ReOrder consumes a Fincon-style `cp1252`-encoded CSV export (max `50 MiB` via HTTP upload).

### Expected Columns

| Column(s) | Purpose |
| --- | --- |
| `ITEMNO` | Catalog SKU / item number (trimmed string). |
| `DESCRIPTION` | Product description used for search, grouping, and supplier matching. |
| `CAT` | Short Fincon category code (e.g., `FD`, `SSD`, `HDD`, `MON`, `NCS`). |
| `SUPPLIER` | Primary supplier name. ReOrder uses `SUPPLIER` strictly with no fallback to `IMPORT SUPPLIER`. |
| `IN STOCK` | Current quantity on hand (numeric; blank/unparseable defaults to `0.0`). |
| `COST` | Current unit cost excl. VAT. |
| `MARGIN` | Existing catalog margin %. |
| `LAST PURCHASED`, `LAST SOLD` | Dates displayed in the workbench and carried into cart/order records. |
| `PERIOD <N>` | Any number of historical monthly sales columns (e.g., `PERIOD 16`..`PERIOD 21`), automatically detected and deduplicated. |

### Reorder Calculation (`backend/app/reorder.py`)

- **Outlier-adjusted average:** Computes linear-interpolated `Q1`/`Q3` across `PERIOD <N>` values, excludes values outside `[Q1 - 1.5 × IQR, Q3 + 1.5 × IQR]`, and rounds the remaining mean to the nearest integer.
- **Reorder flag:** Marks an item `needsOrder` when `inStock < averageSales * cover_months` (`cover_months` range `0.25..12.0`).
- **Active file precedence:** Uploading a stock file via the UI saves it to `backend/data/active_stock.bin` and updates `activeStockName` in `backend/data/device_state.json`. When both exist, `backend/data/active_stock.bin` takes precedence over `STOCKLEVELINFO.TXT` in the repository root.

---

## 2. Fincon 54-Column Stock Import CSV

When cart or order items are missing from the active catalog (and are not same-brand duplicates of an existing catalog SKU), ReOrder generates a Fincon-ready **54-column** Stock Import CSV encoded as `cp1252` with `CRLF` (`\r\n`) line endings.

### Column Order (`STOCK_IMPORT_COLUMNS`)

```text
STOCKNO, DESCRIP, COST, UNIT, GROUP, CATEGORY, TAXCODE, PSTRUC, SERIALNO, SALACC,
CSTACC, WARANT, ITEMTYPE, SUPSTOCKNO, STOCKBAR, NEGATIVE, BINLOC, SUBTYPE, DISC,
LINECOMMS, NOTES, INTREF, PRICELIST, SECLEVEL, MINMARGIN, SUPPCODE, URL, WEIGHT,
BOXWIDTH, BOXLENGTH, BOXHEIGHT, BOXQTY, VOLWEIGHT, COMMENT, SIZEFAC, BRAND,
PARENT, WEBLIST, CLASS, SORDERQTY, MULTIPLES, IMPDUTY, DUTYREF, PORDERQTY,
POMULTIPLE, LEVY, LEVYTYPE, LEVYREF, RETAILA, RETAILB, RETAILC, RETAILD,
RETAILE, RETAILF
```

### Field-Width & Formatting Rules

| Field | Max Width / Rule |
| --- | --- |
| `STOCKNO` | `25` chars uppercase ASCII. Truncation collisions are disambiguated deterministically with a SHA-256 suffix (`-XXXXX`). |
| `DESCRIP` | `40` chars uppercase ASCII. Formatted via per-category templates and abbreviations from [`backend/app/dictionary.json`](../backend/app/dictionary.json) in [`backend/app/description_templates.py`](../backend/app/description_templates.py), dropping color/trailing model words before word-boundary truncation. |
| `CATEGORY` | `3` chars. Resolved from existing item `CAT` → `supplierCategoryTypes` → description keyword heuristics → `defaultCategory` fallback. |
| `UNIT` | `2` chars uppercase ASCII (from defaults). |
| `GROUP`, `SALACC`, `CSTACC`, `SUPPCODE` | `6` chars uppercase ASCII each. |
| `BINLOC`, `SUPSTOCKNO` | `25` chars each. |
| `STOCKBAR` | `20` chars. |
| `BRAND` | `15` chars. |
| `URL` | `200` chars (validated `http://` or `https://`). |
| `TAXCODE` / `PSTRUC` / `WARANT` | Integer ranges: `0..24` / `0..50` / `0..9999`. |
| `RETAILA..RETAILF` | Calculated as `cost * (1 + retailMarkupPct / 100)` when `retailMarkupPct` is configured. |

All exported CSV cells are neutralized against spreadsheet formula injection via `sanitize_csv_cell()`.

### Same-Brand Duplicate Routing

If an alternative supplier item matches the **same brand** as its existing catalog `sourceItemNo` (and the supplier SKU is not already in the catalog), ReOrder treats it as a same-brand duplicate:
- **PO CSV exports** reuse the existing catalog `ITEMNO`.
- **Fincon Stock Import CSV exports** skip creating a duplicate SKU row.

### Stock Import Defaults (`backend/data/stock_import_defaults.json`)

Configure defaults via **Menu & Options → Stock Import Defaults** (or on `/checkout` via **Import Defaults**):
- Header row toggle (`includeHeaderRow`, defaults to `false` for Fincon import).
- Accounting & pricing defaults (`unit`, `group`, `defaultCategory`, `salacc`, `cstacc`, `binloc`, `warant`, `minmargin`, `retailMarkupPct`, `taxcode`, `pstruc`).
- Enum flags (`serialno`, `itemtype`, `negative`, `pricelist`, `seclevel`, `weblist`, `multiples`, `pomultiple`, `levytype`).
- Per-supplier Fincon `SUPPCODE` mappings (`supplierCodes`).

---

## 3. PO CSV & Bulk ZIP Exports

- **Single-supplier PO CSV:** 3-column UTF-8 CSV (`Item Number`, `Quantity`, `Unit Price`) containing orderable lines (`Quantity >= 1`), with formula-injection neutralization.
- **Supplier name normalization:** Variants like `ACME DISTRIBUTION (PTY) LTD` and `ACME CONSIGNMENT` normalize to the same supplier key (`acme`) for cart grouping, checkout, and ZIP exports (stripping common legal/account suffixes such as `(PTY) LTD`, `PTY/PTD LTD`, `CONSIGNMENT [ACCOUNT]`, `DISTRIBUTION`, `LIMITED`, `CC`, and trailing `AFRICA`/`MICRO` when preceded by ≥4 characters).
- **Bulk ZIP exports (`Export All CSVs (ZIP)`, `Export Pending POs (ZIP)`, `Export All Active POs (ZIP)`):** Bundles one `<supplier>.csv` per normalized supplier. When new SKUs are present in the cart export, `StockImport-NewItems.csv` is included automatically.

For sample files you can import immediately, see [`examples/STOCKLEVELINFO.sample.txt`](../examples/STOCKLEVELINFO.sample.txt) and the walkthrough in [USAGE.md](USAGE.md).
