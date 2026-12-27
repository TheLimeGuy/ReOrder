# ReOrder Usage Guide

This walkthrough takes you from a fresh ReOrder instance through first-run login, loading the synthetic sample data under `examples/`, reviewing grouped reorder recommendations, building a shared cart, exporting PO and Fincon Stock Import CSVs, and tracking order tickets from `PO -> Quote -> SO -> GRV`.

> **Tip:** All sample datasets under `examples/` are 100% synthetic and anonymized so you can explore every workflow safely without private stock exports or supplier feeds.

---

## 1. First-Run Admin Bootstrap & Sign-In

ReOrder requires authentication for all main `/api/*` endpoints and **never creates a default admin account** if credentials are left blank.

Choose either bootstrap method before signing in at `/login`:

- **Option A — Environment variables (before first startup):**
  Set strong values for `ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env` (Docker Compose) or your shell (local/standalone). On startup, `ensure_initial_admin()` creates the account only if it does not already exist.
- **Option B — Interactive CLI (recommended for ongoing user management):**
  - **Windows Desktop Installer:**
    On first launch, `ReOrder.exe` prompts interactively in the console to create your admin account (or reads `ADMIN_USERNAME` / `ADMIN_PASSWORD` from the environment). For ongoing user management, run `ReOrder.exe --manage-users create <username> --admin`.
  - **Docker Compose:**
    ```bash
    docker compose exec backend python -m app.manage_users create <username> --admin
    ```
  - **Local / Standalone:**
    ```bash
    cd backend
    .venv/bin/python -m app.manage_users create <username> --admin
    ```
  Other supported subcommands: `rotate <username>` (rotates password and revokes active sessions), `disable <username>`, `enable <username>`, and `list`.

Open the app (`http://localhost:8080/` for Docker Compose, `http://127.0.0.1:8000/` for standalone `SERVE_FRONTEND=true` or the Windows installer, or `http://localhost:5173/` in local dev) and sign in on `/login`.

---

## 2. Load the Sample Data

Start with the three synthetic files in the repository:

| File | Purpose |
| --- | --- |
| [examples/STOCKLEVELINFO.sample.txt](../examples/STOCKLEVELINFO.sample.txt) | 11-row catalog export demonstrating outlier sales spikes, variant grouping, stocked vs. needs-order items, and primary supplier links |
| [examples/supplier-feed.sample.xml](../examples/supplier-feed.sample.xml) | Generic XML supplier feed demonstrating exact SKU match, out-of-stock (`qty=0`) primary item, fuzzy match, in-stock alternative, and a brand-new keyboard product |
| [examples/distributor-stocklist.sample.csv](../examples/distributor-stocklist.sample.csv) | CSV distributor stocklist exercising adaptive header detection, cheaper in-stock SSD/flash alternatives, fuzzy matches, and a brand-new monitor product |

### Option A — Upload via the UI (Works in Every Deployment Mode)

1. Open the **Menu & Options** drawer (hamburger button in the top-left header).
2. Click **Upload Stock File** and select `examples/STOCKLEVELINFO.sample.txt`.
   - ReOrder saves it as `backend/data/active_stock.bin`, updates `activeStockName` in `backend/data/device_state.json`, and bumps `datasetEpoch` so all open browsers stay in sync.
3. Click **Supplier Feeds** in the drawer and upload both `examples/supplier-feed.sample.xml` and `examples/distributor-stocklist.sample.csv`.
   - Both files are stored under `backend/data/feeds/` and automatically parsed into the unified supplier item schema.
4. *(Optional)* **REST/JSON Supplier API Connectors:** Open the **REST API Connectors** tab inside **Supplier Feeds** to configure live JSON endpoints using `SUPPLIER_API_*` environment variables for credentials. See [SUPPLIER_FEEDS.md](SUPPLIER_FEEDS.md) for schema, mapping, and file-size limit details.

### Option B — Place Files Directly on Disk (Local / Standalone)

```bash
cp examples/STOCKLEVELINFO.sample.txt STOCKLEVELINFO.TXT
mkdir -p backend/data/feeds
cp examples/supplier-feed.sample.xml backend/data/feeds/
cp examples/distributor-stocklist.sample.csv backend/data/feeds/
```

> Remember: if `backend/data/active_stock.bin` already exists from a previous UI upload, it takes precedence over `STOCKLEVELINFO.TXT`. Delete `backend/data/active_stock.bin` and restart the backend to revert to `STOCKLEVELINFO.TXT`. On the packaged Windows installer, all writable files (`active_stock.bin`, `feeds/`, `documents/`, `dictionary_overrides.json`, `device_state.json`, `reorder.db`, and `logs/reorder.log`) live under `%LOCALAPPDATA%\ReOrder\data` (overridable via `REORDER_DATA_DIR`), and read-only sample datasets are bundled under `<install_dir>\_internal\examples\`.

---

## 3. Review Recommendations, Variant Groups & Alternatives

On the main **Reorder** page (`/`):

1. **Outlier-adjusted average (`1.5× IQR`):**
   Look at `CAT-SW8G-UN` (*TP-Link 8-Port Gigabit Unmanaged Desktop Switch*). Its `PERIOD 18` spike (`45`) is flagged as an outlier so the monthly average remains `4` instead of inflating demand.
2. **Stock cover & filters (Menu & Options drawer):**
   - Adjust **Stock Cover Threshold** (`1 Week`, `2 Weeks`, `3 Weeks`, or `1 Month Cover`).
   - Toggle **Stock Needed Only** off to see `CAT-BP156` (*Targus 15.6 inch Laptop Backpack Black*, `15` in stock vs. `2/mo` average).
   - Filter by supplier, category, or **In stock at supplier**, or use the live fuzzy search bar in the header.
3. **Variant grouping & manual overrides:**
   - With **Group Variants** enabled, `SMP-MON24-LG` and `SMP-MON24-DL` are grouped together because both represent 24" FHD monitors.
   - Choose **Keep sort order** or **Grouped rows first** to adjust group placement.
   - Click **Not the same** on a grouped item if two SKUs should never be grouped together; ReOrder persists manual `neverGroup` / `alwaysGroup` overrides in `backend/data/dictionary_overrides.json`.
4. **Supplier matching & OOS alternatives:**
   - Exact in-stock matches (`SMP-FD64-BK`, `SMP-MOU-WL1`, `SMP-HDMI2M`) show clean pricing and stock counts with no warning pill.
   - `SMP-SSD1TB-A` (*Crucial 1TB M.2 2280 NVMe SSD*) is out of stock (`0`) at its primary XML feed, so the row highlights in amber, shows **`Out of stock at supplier`** and **`Supplier alternatives (2)`**, replaces its own `Recommended Qty` box with `No stock`, and automatically allocates the recommended quantity to the lowest-priced in-stock alternative (`DST-SSD1TB-X1`).
   - Expand any pill to inspect individual matches and adjust positive quantities on in-stock alternatives.
5. **Views & AMOLED Dark Mode:**
   - Switch between **Table** view (dense desktop comparison), **Cards** view (visual card deck), and the automatic **Mobile Vertical Feed** on narrow screens.
   - Toggle **AMOLED Dark Mode** (`#000000` true-black background) from the header or drawer.

---

## 4. Build the Shared Cart & Import New Supplier Products

1. Adjust recommended quantities inline using the steppers; edits stay synced across tabs/devices via `/api/events` SSE (an undo toast lets you revert quick changes).
2. Add selected items to the shared cart—items are persisted in the database (`SQLite` or `PostgreSQL`), not just browser storage.
3. **Optional — Add brand-new products from feeds:**
   Use the supplier search / **Import Supplier Products** flow to locate items that are not in `STOCKLEVELINFO.sample.txt` yet—such as `SMP-KB-MECH87` (mechanical keyboard from XML) or `DST-MON27Q` (27" QHD monitor from CSV)—and add them to the cart.
4. **Optional — Configure Fincon Stock Import Defaults:**
   Open **Stock Import Defaults** from the **Menu & Options** drawer to set default accounting codes, tax code, markup percentage, category fallback, unit, bin location, and header-row behavior for Fincon 54-column Stock Import CSV exports.

---

## 5. Checkout & Export PO / Fincon CSVs

Navigate to **Cart** (`/checkout`):

- Items are grouped automatically by supplier so you can review quantities, costs, warnings, and double-order checks per vendor.
- Download exports directly from the cart (or from an existing order ticket):
  - **PO CSV** (bulk or per supplier) for creating purchase orders.
  - **Fincon Stock Import CSV** (54-column schema, all-supplier or per supplier) for importing new SKUs into Fincon Accounting—cell values are neutralized against CSV formula injection.
- **Free-Delivery Minimums & Urgent Top-Up Suggestions:** Expand the delivery panel on a supplier card to set or clear that supplier's free-delivery threshold (`PUT /api/suppliers/delivery-minimums/{supplierKey}`). ReOrder tracks progress toward the threshold and suggests low-cover items from the full catalog to top up the order.
- Click **Checkout** for a supplier to create a persistent **Order Ticket** (or append items to an open ticket for the same supplier).
- For details on `STOCKLEVELINFO.TXT` columns, the 54-column Fincon Stock Import CSV schema, and same-brand duplicate routing, see [FINCON_INTEGRATION.md](FINCON_INTEGRATION.md).

---

## 6. Track Order Tickets (`PO -> Quote -> SO -> GRV`)

Navigate to **Orders** (`/orders`) to view active tickets, aggregated supplier/all-order summaries (`/orders/all`, `/orders/supplier/:supplierKey`), and action-required badges.

Open any ticket (`/orders/:ticketId`) to move it through the full purchasing lifecycle:

| Document Upload | Target Ticket Status |
| --- | --- |
| Purchase Order (`po`) | `po_created` |
| Supplier Quote (`quote`) | `quote_received` |
| Sales Order (`sales_order`) | `dispatched` |
| Goods Received Voucher (`grv`) | `booked_in` |

1. **Upload & parse documents:** Upload `.pdf`, `.csv`, `.xlsx`, `.png`, `.jpg`, `.jpeg`, or `.webp` files. PDF PO numbers can be extracted automatically (`POST /api/orders/extract-po-number`), and supported tabular/PDF documents are previewed and matched against ticket lines.
2. **Reconcile discrepancies:** ReOrder compares quantities and unit prices (tolerance configurable via `PRICE_VARIANCE_TOLERANCE`, default `0.01`) and flags mismatches or freight/missing lines. You can **acknowledge**, **escalate**, **re-scan**, or **resolve** discrepancies directly from the ticket detail page.
3. **Cancel, delete, or re-add:** Cancelled or completed tickets preserve history; items can also be re-added to the cart if you need to re-order.

---

## 7. Public Customer Price List (`/pricing`) & Pricing Settings

ReOrder exposes an unauthenticated customer-safe price list at `/pricing` backed by `GET /api/public/pricing/items`:

- **Customer browsing (no login required):** Displays only public fields (`sku`, `description`, `category`, `imageUrl`, `availability`, and `priceInclVat` in `ZAR`). Internal `cost`, `margin`, `supplier`, and sales history are never exposed. Supports search, category filtering, sorting (`description`, `sku`, `category`, `price_asc`, `price_desc`), `In stock only`, Cards/Table views, and pagination (`12`/`24`/`48`/`96`).
- **Staff Pricing Settings:** While signed in, click **Pricing Settings** on `/pricing` to configure `VAT %`, `Default Margin %`, per-category margin overrides, and rounding mode (`exact`, `nearest_1`, `nearest_5`, or `dot_99`). Settings persist in `backend/data/pricing_settings.json`.

---

## 8. In-App Feedback Reporting

Signed-in users can click the **Send Feedback** button (header on desktop, or **Menu & Options** drawer on mobile) to submit a bug report or feature request (`POST /api/feedback`):

- Optionally attach safe UI context (`route`, `viewMode`, and `datasetEpoch`).
- Submissions persist in the configured database (`feedback_submissions` in SQLite or PostgreSQL) and are rate-limited to `5` requests per `300` seconds per IP/user.
- When both `GITHUB_FEEDBACK_TOKEN` and `GITHUB_FEEDBACK_REPO` are configured on the backend, ReOrder also forwards submissions to GitHub Issues.

---

## 9. Cleaning Up Sample Data

When you are ready to switch to real files:

- **UI:** Upload your real `STOCKLEVELINFO.TXT` via **Upload Stock File**, upload your real feeds via **Supplier Feeds**, and delete the sample feeds from the modal.
- **Local disk reset:**
  ```bash
  rm -f backend/data/active_stock.bin
  rm -f backend/data/feeds/supplier-feed.sample.xml backend/data/feeds/distributor-stocklist.sample.csv
  ```
  Restart the backend so it reloads from your repository-root `STOCKLEVELINFO.TXT` (or waits cleanly for your next UI upload).

For deployment options, environment variables, and architecture notes, return to [README.md](../README.md).
