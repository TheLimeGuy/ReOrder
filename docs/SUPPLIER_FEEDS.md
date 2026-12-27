# Supplier Feeds, Connectors & Matching Guide

This guide covers all supplier feed formats supported by ReOrder, REST/JSON API connector configuration, upload/parser limits, two-tier catalog variant grouping, and supplier matching safety guardrails.

---

## 1. Supported Supplier Feed Formats

All local and UI-uploaded supplier feeds live in `backend/data/feeds/` (`FEEDS_DIR`) and are normalized into a single internal supplier product schema.

### Built-In XML Schemas ([`backend/app/xml_feeds.py`](../backend/app/xml_feeds.py))

XML feeds are stream-parsed with `defusedxml` (`forbid_dtd=True`, `forbid_entities=True`, `forbid_external=True`). ReOrder auto-detects the following schemas from the XML root tag:

| Feed Schema | Root Tag | Record Element | Notes |
| --- | --- | --- | --- |
| **Multi-warehouse XML** | *(any supplier root)* | `<product>` | Sums multi-warehouse stock (`cptstock + jhbstock + dbnstock`) into `stockQty` + `stockBreakdown`; extracts images and nested `<attributes>` (`brand`, `ean`, `upc`, `barcode`, `warranty`). |
| **StockCode / ProdName XML** | *(any supplier root)* | Any child element containing `<StockCode>`/`<ProdName>` | Extracts `StockCode`, `ProdName`, `Brand`, `BarcodeEAN`/`BarcodeUPC`, `ProdPriceExclVAT`, `ProdQty`, `ProdImg`, `ProdExternalURL`, and category tree. |
| **ProductDto XML** | `<CollectionOfProductDto>` | `<ProductDto>` | Extracts `Code`, `VendorCode`, `ProductLine`, `UpcBarcode`, `Title`/`Description`, `SellingPrice`, `OnHand`, and `Eta`. |
| **ProductCatalog XML** | `<ProductCatalog>` | `<Product>` | Rich metadata/image catalog (`ProductCode`, `Vendor`, `ProductDescription`, `ProductType`, `Images`, `ProductCard`). Price/stock fields are optional and typically absent in catalog-only exports. |
| **Content / PriceAvail XML** | `<Content>` + `<PRICES>` | `<PRICE>` | Extracts `WIC`, `DESCRIPTION`, `VENDOR_NAME`, `EAN`, `MY_PRICE`/`RETAIL_PRICE`, `AVAIL`, `PRODUCT_CARD`, `SMALL_IMAGE`, `GROUP_NAME`, and `WARRANTYTERM`. |
| **Generic XML** | *(any other root)* | `<product>`, `<productdto>`, or `<item>` | Matches common SKU, description, price, stock, barcode, image, URL, category, weight, dimension, and warranty child tags case-insensitively. |

### Adaptive CSV / TSV Stocklists ([`backend/app/csv_feeds.py`](../backend/app/csv_feeds.py))

- **Encoding cascade:** `utf-8-sig` → `utf-8` → `cp1252` → `latin-1` (rejects binary files with NUL bytes in the first 4 KB).
- **Delimiter detection:** Sniffs `,`, `;`, `\t`, and `|` across the first 20 non-empty lines.
- **Header & column inference:** Scans the first 20 rows for the header row, scores header tokens validated against the first 100 data rows, and falls back to content profiling (URLs, barcodes, decimal/currency prices, integer stock, SKUs, description length).
- **Multi-warehouse summation:** Detects branch/warehouse stock columns (`CPT`, `JHB`, `DBN`, `PTA`, `BFN`, `PE`, `KZN`, `Gauteng`, `WC`, `EC`, `CT`) and sums them into `stockQty` + `stockBreakdown`.
- **Flexible tokens:** Handles South African, US, and European decimal formats, text stock values (`In Stock` → `1`, `Out of Stock`/`OOS`/`No` → `0`, `10+` → `10`), and inactive statuses (`discontinued`, `eol`, `obsolete`, etc. → `stockQty = 0`).

---

## 2. REST / JSON Supplier API Connectors ([`backend/app/supplier_connectors.py`](../backend/app/supplier_connectors.py))

Manage live JSON API feeds from **Menu & Options → Supplier Feeds → REST API Connectors**. Connector definitions are persisted in `backend/data/supplier_connectors.json` without storing any secret values.

### Configuration Fields

| Field | Description |
| --- | --- |
| `name` | Display name for the connector (1–120 chars). |
| `supplierName` | Supplier name used for matching and checkout grouping (1–120 chars). |
| `endpointUrl` | Public `http://` or `https://` endpoint URL (strictly SSRF-guarded). |
| `itemsPath` | Optional dot-separated path to the JSON array of items (e.g., `data.products`). Leave blank if the response root is already an array. |
| `fieldMapping` | Up to 20 dot-paths (max 12 segments / 128 chars) mapping response fields onto `sku`, `vendorCode`, `description`, `price`, `stockQty`, `stockBreakdown`, `eta`, `url`, `imageUrl`, `brand`, `barcode`, and `category`. |
| `authMode` | `none`, `bearer`, `api_key_header`, or `basic`. |
| `authEnvVar` | Name of an environment variable prefixed with `SUPPLIER_API_` (e.g., `SUPPLIER_API_ACME_KEY`). ReOrder stores only the env var name, never the secret value. |
| `authHeaderName` | Header name used when `authMode` is `api_key_header` (defaults to `X-API-Key`). |
| `cacheTtlSeconds` | Cache TTL in seconds (`10..86400`; default `SUPPLIER_CONNECTOR_DEFAULT_TTL_SECONDS`, `300`). |
| `enabled` | Enables or disables automatic background refresh on stale cache reads. |

Example connector payload:

```json
{
  "name": "Acme Live Stock",
  "supplierName": "Acme Distribution",
  "connectorType": "rest_json",
  "enabled": true,
  "endpointUrl": "https://api.example.com/v1/catalog",
  "itemsPath": "data.items",
  "fieldMapping": {
    "sku": "partNumber",
    "description": "name",
    "price": "pricing.exclVat",
    "stockQty": "stock.total",
    "imageUrl": "media.thumb"
  },
  "authMode": "bearer",
  "authEnvVar": "SUPPLIER_API_ACME_TOKEN",
  "cacheTtlSeconds": 300
}
```

### Background Refresh & Failure Isolation

When cached connector data becomes stale, `GET /api/default` triggers a single-flight non-blocking background refresh. If an upstream API fails or times out, ReOrder retains the last known good cached items and records a scrubbed error summary (`lastError`).

---

## 3. Upload, Remote Fetch & Parser Limits

| Area | Limit | Notes |
| --- | --- | --- |
| Single feed HTTP upload (`POST /api/xml/upload`) | `100 MiB` (`104,857,600 B`) | Aligned with `MAX_FEED_REQUEST_BYTES` and Nginx `client_max_body_size 100m` so large catalog exports (such as full `itemList.xml` feeds) upload via WebUI. Larger local files can be seeded directly into `backend/data/feeds/` (or via `docker compose cp` in Docker), where `sync_local_directory()` has no file-size cap. |
| Feed upload batch | `10` files / `100 MiB` total | All files are validated in memory before any atomic disk write. |
| Remote URL feed fetch (`POST /api/xml/url`) | `100 MiB`, max `3` redirects | SSRF-guarded (`10s` connect / `30s` read timeout). |
| XML parser | Depth `64`, `100,000` records | Rejects `<!DOCTYPE>`, entities, and external references. |
| CSV/TSV feed parser | `100,000` rows, `256` cols, `2,000,000` cells | Enforced during adaptive parsing. |
| REST API connector | `10 MiB` default (`1 KiB..50 MiB`), `100,000` items | Tunable via `SUPPLIER_CONNECTOR_MAX_BYTES`, `SUPPLIER_CONNECTOR_CONNECT_TIMEOUT`, and `SUPPLIER_CONNECTOR_READ_TIMEOUT`. |

---

## 4. Item Grouping Logic ([`attribute_extractor.py`](../backend/app/attribute_extractor.py), [`description_matcher.py`](../backend/app/description_matcher.py), [`dictionary.json`](../backend/app/dictionary.json))

Grouping uses a two-tier strategy combining **structured attribute extraction** with **dictionary-normalized fuzzy matching** via union-find. When grouped, the group's total recommended order quantity is assigned to the highest-selling available member.

### Structured Attribute Grouping (`extract_attribute_key`)

For well-defined hardware categories, items are normalized into canonical attribute tuples so terse catalog descriptions and verbose supplier XML descriptions group accurately without marketing-word dilution. When both items produce an attribute key, matching keys group directly and differing keys are blocked from fuzzy fallback:

- **Flash drives & memory cards:** Capacity tier, dual-drive vs standard, USB-C-only vs USB-A; `microsd` vs `sdcard` (excluding `compactflash` and `microsd express`).
- **SSDs, HDDs & enclosures:** Internal vs external (`2.5"` vs `3.5"`), form factor/interface (`2.5-sata`, `msata`, `m2-sata`, `m2-2230`, `m2-2242`, `m2-2280`, `m2-gen5`), capacity tier (`240/250GB → 256GB`, `480/500GB → 512GB`, `960GB → 1TB`), HDD workload (`desktop`, `surveillance`, `nas`, `enterprise`), and `2.5-sata` / `m2` / `3.5-sata` enclosures.
- **RAM:** DDR generation (`ddr3`/`ddr4`/`ddr5`), form factor (`sodimm`, `udimm`, `ecc-rdimm`), capacity, speed (`MHz`), and kit vs single module.
- **Monitors:** Normalized screen size (`23.8"→24"`, `21.5"→22"`, `31.5"→32"`), resolution (`fhd`, `qhd`, `4k`, `5k`, `uwqhd`), curved vs flat, OLED vs standard, and refresh tier (`>=144Hz` vs `<144Hz`).
- **Networking, power, cooling & bags:** Switches (port count, `gigabit` vs `10/100`, PoE, managed vs unmanaged), routers (`AX`/`AC`/`BE` class), cables (`hdmi` length + `4k`/`8k`, `cat6`/`cat5e` length, `usb-c to usb-c` length + wattage), directional `DP to HDMI` / `HDMI to VGA` adapters, chargers (`usb-c`, `universal`, or laptop-brand barrel + wattage), power banks (`mAh`), AIO liquid coolers (`120mm`–`420mm`), ATX PSUs (wattage + `bronze`/`gold`/`platinum` + modularity), and laptop `backpack`/`sleeve`/`toploader` size tiers.

### Dictionary Normalization, Category Fallback & Overrides

- `assign_similarity_groups` normalizes descriptions using `phraseReplacements`, `typos`, `synonyms`, `ignoredForGrouping`, and `brandTokens` from `dictionary.json`, allowing cross-brand alternative grouping across compatible items.
- **Category fallback (`categoryTypes` & `supplierCategoryTypes`):** Infers canonical types from `STOCKLEVELINFO.TXT` `CAT` codes (e.g., `FD` → `flashdrive`, `SSD`, `HDD`, `MON`, `NCS`) and parsed supplier categories when descriptions omit explicit keywords.
- **Referenced `itemNo` in description:** If item A's `itemNo` (≥4 chars with a digit) appears in item B's description and their product types are compatible, they group together.
- **Manual overrides:** `alwaysGroup` and `neverGroup` pairs persist in `backend/data/dictionary_overrides.json` (updated via the **Not the same** button in the UI).

### What Never Gets Grouped

- **Different sizes, capacities, lengths, or wattages (`sizePattern`):** e.g., `8GB` vs `16GB`, `1M` vs `2M`, `65W` vs `90W`.
- **Different standalone numbers:** e.g., `5 port` vs `24 port` switches, `2230` vs `2280` M.2 SSDs.
- **Brand-specific hardware & consumables:** Laptop barrel power adapters (`90W Acer` vs `90W Dell` vs `universal`) and printer consumables (`ink`, `toner`, `cartridge`, `drum`, `maintenance-box`).
- **Different `exclusiveTypes`:** e.g., `flashdrive` vs `sdcard` vs `microsd` vs `compactflash` vs `ssd` vs `hdd`, `ddr3` vs `ddr4` vs `ddr5`, `monitor` vs `notebook`, `backpack` vs `sleeve` vs `toploader`, `ups` vs `ups-battery`.
- **Different `strictTypes`:** e.g., `wired` vs `wireless`/`2.4ghz` vs `bluetooth`, `sodimm` vs `udimm` vs `rdimm`, `ecc` vs `nonecc`, `poe` vs non-PoE, `gigabit` vs `10/100`, `curved` vs flat, `surveillance` vs `nas` vs `enterprise`, `online` vs `line-interactive` vs `offline` UPS, `gold` vs `platinum` vs `bronze` PSU.
- **Different model codes (when same-brand/untyped):** Non-spec alphanumeric model tokens must match.

---

## 5. Supplier Matching & Alternative Safety Guards

- **Match Types:**
  - `exact`: Matches supplier `sku` or `vendorCode` (including normalized SKU variants).
  - `fuzzy`: High-confidence description match or catalog `itemNo` found in supplier description.
  - `alternative`: In-stock cross-brand equivalents sorted lowest to highest price (up to 25 per item).
- **Alternative Safety Guards:**
  - Enforces compatible `exclusiveTypes`, `strictTypes`, sizes/capacities (no conflicting same-unit sizes), and `cat_nums <= sup_nums`.
  - Enforces cable/adapter connector-set and conversion-direction parity (e.g., `HDMI` never matches `DisplayPort to HDMI`; `HDMI to VGA` never matches `VGA to HDMI`; `"with ethernet"` on HDMI cables is normalized to `hec`).
  - Enforces display resolution parity when specified (`fhd` vs `qhd` vs `4k`), internal vs external USB drive separation, and same-brand matching for brand-specific laptop barrel adapters.
- **UI & Export Behavior:**
  - No pill is shown when a supplier is in stock; `Out of stock at supplier` appears only when the item's primary/listed supplier has `0` stock, and `Supplier alternatives (N)` combines available alternatives sorted lowest-to-highest price.
  - When out of stock at the primary supplier, the main row's `Recommended Qty` box is replaced with `No stock`, the row is outlined in amber, and the lowest-priced in-stock alternative automatically receives the recommended quantity.
  - Only in-stock alternatives allow setting a recommended quantity; positive alternative quantities are included in CSV exports while out-of-stock main items export with `0`.
