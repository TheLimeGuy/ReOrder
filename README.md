# ReOrder
A tool that uses the history of sold items to calculate how many items should be ordered to meet demand, group catalog variants, and match against supplier XML feeds for stock availability and cross-brand alternatives.

> **XML File Policy:** All `.xml` files are gitignored by default except test fixtures inside `backend/tests/`.

---

## Running Locally

- **Backend (FastAPI / Uvicorn):**
  ```bash
  cd backend
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
  ```
- **Frontend (Vite + React, proxies `/api` to `http://127.0.0.1:8000`):**
  ```bash
  cd frontend
  npm run dev
  ```
- **Tests & Build:**
  ```bash
  cd backend && .venv/bin/pytest -v
  cd frontend && npm run build
  ```

---

## Reorder Calculation (`backend/app/reorder.py`)
- Computes an outlier-adjusted monthly sales average using `1.5× IQR` so one-off spikes or zero-stock dips don't skew demand.
- Items need ordering when `inStock < averageSales * cover_months`.

---

## Item Grouping Logic (`backend/app/description_matcher.py` & `backend/app/dictionary.json`)

`assign_similarity_groups` normalizes descriptions using `phraseReplacements`, `typos`, and `synonyms` from `dictionary.json`, then groups true variants via union-find while enforcing strict guardrails. When grouped, the group's total recommended order quantity is assigned to the highest-selling member.

### What Gets Grouped
- **Color & finish variants:** Colors listed in `ignoredForGrouping` (e.g., `black`, `white`, `blue`, `red`, `grey`, `olive`, `azura`, `saphir`, etc.) and trailing color suffixes (`-BK`, `-C`, `-M`, `-Y`) are stripped before comparison.
- **Equivalent wording & typos:** Normalized via `dictionary.json` (e.g., `kb`/`keyboard`, `keyboard combo`/`keyboard and mouse`, `pci-e`/`pcie`, `cat 6`/`cat6`, `type-c`/`usb-c`, `27 inch`/`27''`/`27"`).
- **Leading-zero numeric differences:** `05` and `5` normalize to `5` (while preserving decimal values like `.05m` vs `.5m`).
- **Referenced `itemNo` in description:** If item A's `itemNo` (≥4 chars with a digit) appears in item B's description and their product types are compatible, they group together.
- **Manual overrides:** Any pairs listed in `alwaysGroup` in `dictionary.json`.

### What Never Gets Grouped
- **Different sizes, capacities, lengths, or wattages (`sizePattern`):** e.g. `8GB` vs `16GB`, `1M` vs `2M`, `.05M` vs `.5M`, `65W` vs `90W`.
- **Different standalone numbers:** e.g. `24 port` vs `5 port` switches.
- **Different brands (`brandTokens`):** e.g. `90W Acer` vs `90W Dell` power adapters.
- **Different `exclusiveTypes`:** e.g. `flashdrive` vs `sdcard` vs `microsd` vs `ssd` vs `hdd`, `ddr3` vs `ddr4` vs `ddr5`, `monitor` vs `notebook`, `lock` vs `stylus`, `pcie` vs `access-point`.
- **Different `strictTypes`:** e.g. `wired` vs `wireless`/`2.4ghz` vs `bluetooth`, `smart` vs `unmanaged`, `external`/`pocket`/`portable` vs internal, `nvme`/`m.2` vs standard `2.5"`, `xl` vs standard cartridges.
- **Different model codes:** Non-spec alphanumeric model tokens (`alnum_sets`) must match (with limited subset matching only for ≥5-char model codes).
- **Manual splits:** Any pairs listed in `neverGroup` in `dictionary.json` (updated via the **Not the same** button in the UI).

---

## Supplier XML Matching & Alternatives (`backend/app/xml_feeds.py`, `backend/app/description_matcher.py`, `frontend/src/components/StockTable.tsx`)

- **Match Types:**
  - `exact`: Matches supplier `sku` or `vendorCode`.
  - `fuzzy`: High-confidence description match or catalog `itemNo` found in supplier description.
  - `alternative`: In-stock cross-brand equivalents sorted from lowest to highest price.
- **Alternative Safety Guards:**
  - Enforces compatible `exclusiveTypes`, `strictTypes`, sizes/capacities (no conflicting same-unit sizes), and `cat_nums <= sup_nums`.
  - Enforces cable/adapter connector-set and conversion-direction parity (e.g., `HDMI` never matches `DisplayPort to HDMI`; `HDMI to VGA` never matches `VGA to HDMI`; `"with ethernet"` on HDMI cables is normalized to `hec` so it isn't treated as an RJ45 port).
  - Enforces display resolution parity when specified (`fhd` vs `qhd` vs `4k`), internal vs external USB drive separation, and same-brand matching for brand-specific laptop barrel adapters.
- **UI & CSV Behavior:**
  - No pill is shown when a supplier is in stock; `Out of stock at supplier` appears when exact/primary (or all) matches have `0` stock, and `Alternatives available (N)` combines all available alternatives sorted lowest-to-highest price.
  - Each pill expands only its own matching items.
  - When out of stock at the supplier, the main row's `Recommended Qty` box is replaced with `No stock`, the row is outlined in amber, and the lowest-priced in-stock (or Asbis) alternative automatically receives the recommended quantity.
  - Only in-stock alternatives or **Asbis** items (flagged to check live stock & pricing) allow setting a recommended quantity; any positive alternative quantities are included in the CSV export while out-of-stock main items are exported with `0`.
