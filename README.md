# ReOrder
A tool that uses the history of sold items to calculate how many items should be ordered to meet demand, group catalog variants, and match against supplier XML feeds and CSV stocklists for stock availability and cross-brand alternatives.

> **Supplier Feed File Policy:** All `.xml` and `.csv` files are gitignored by default except test fixtures inside `backend/tests/`.

---

## Running Locally

### First-time setup

1. **Backend:**
   ```bash
   cd backend
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```
2. **Frontend:**
   ```bash
   cd frontend
   npm install
   ```
3. **Data & Database:**
   - All writable runtime state is stored in `backend/data/` (gitignored):
     - `backend/data/reorder.db`: SQLite database (overridable via `DATABASE_URL`), created automatically on startup.
     - `backend/data/feeds/`: local and UI-uploaded/fetched supplier feeds (`*.xml`, `*.csv`, `*.tsv`) scanned automatically (`FEEDS_DIR`).
     - `backend/data/active_stock.bin` & `backend/data/device_state.json`: UI-uploaded stock file bytes and persisted `activeStockName` / device positions / `datasetEpoch`.
     - `backend/data/documents/`, `backend/data/dictionary_overrides.json`, `backend/data/stock_import_defaults.json`: uploaded order documents, manual grouping overrides, and Fincon stock-import defaults.
   - Place `STOCKLEVELINFO.TXT` in the repository root (default fallback) and supplier feeds in `backend/data/feeds/`, or upload both through the UI.

> **Upgrading from Older Checkouts (Feed Migration):** Local `*.xml` and `*.csv` files in the repository root are **no longer scanned** and are ignored. Move or copy existing supplier feeds into `backend/data/feeds/` while keeping `STOCKLEVELINFO.TXT` in the repository root:
> ```bash
> mkdir -p backend/data/feeds
> for f in *.xml *.csv; do [ -e "$f" ] && mv "$f" backend/data/feeds/; done
> ```

> **`active_stock.bin` Precedence & Reverting to `STOCKLEVELINFO.TXT`:** Uploading a stock file via the UI (`POST /api/analyze`)—or running non-isolated backend tests—creates `backend/data/active_stock.bin` and sets `"activeStockName"` in `backend/data/device_state.json`. When both exist, **`backend/data/active_stock.bin` takes precedence over `STOCKLEVELINFO.TXT`** in the repository root (so replacing `STOCKLEVELINFO.TXT` on disk has no effect while `active_stock.bin` is active). To revert to `STOCKLEVELINFO.TXT`:
> 1. Stop the backend server (the running process caches the active stock bytes in memory).
> 2. Delete `backend/data/active_stock.bin` (and optionally clear `"activeStockName"` in or remove `backend/data/device_state.json` if you also want to reset saved device positions):
>    ```bash
>    rm -f backend/data/active_stock.bin
>    ```
> 3. Restart the backend so `GET /api/default` falls back to `STOCKLEVELINFO.TXT` in the repository root (or upload a new stock file via the UI at any time to replace `active_stock.bin`).

> **Data Directory Across Deployment Modes (#93, #102):** Local source checkouts and standalone `SERVE_FRONTEND=true` archives use `backend/data/`, Docker Compose persists that same directory in the `backend_data` volume (`/app/backend/data`), and the planned public-release documentation overhaul (#93) and zero-prerequisite desktop installer (#102) follow this same self-contained data-directory model (relocating writable state to an OS user-data directory for packaged desktop builds while keeping read-only app assets separate).

### Starting the app

Vite proxies `/api` requests to `http://127.0.0.1:8000`, so the backend and frontend **must share the same `127.0.0.1` loopback network** (if they are launched in separate isolated sandboxes/containers, `/api/*` requests fail with HTTP 500 `ECONNREFUSED 127.0.0.1:8000`).

- **Recommended (single command, shared network namespace):**
  ```bash
  ( trap 'kill 0' INT TERM EXIT; (cd backend && .venv/bin/uvicorn app.main:app --reload --reload-dir app --reload-exclude device_state.json --timeout-graceful-shutdown 1 --host 127.0.0.1 --port 8000) & (cd frontend && npm run dev) & wait )
  ```
- **Or in two terminals on the same host:**
  - **Backend (FastAPI / Uvicorn):**
    ```bash
    cd backend
    .venv/bin/uvicorn app.main:app --reload --reload-dir app --reload-exclude device_state.json --timeout-graceful-shutdown 1 --host 127.0.0.1 --port 8000
    ```
  - **Frontend (Vite + React, proxies `/api` to `http://127.0.0.1:8000`):**
    ```bash
    cd frontend
    npm run dev
    ```

Open `http://localhost:5173/` in your browser (the backend API runs at `http://127.0.0.1:8000`). Vite binds to `localhost` (which may resolve to IPv6 `::1`) by default; pass `npm run dev -- --host 127.0.0.1` if you specifically need IPv4 `http://127.0.0.1:5173/`. `--timeout-graceful-shutdown 1` prevents Uvicorn `--reload` from hanging on open `/api/events` SSE connections.

- **Tests & Build:**
  ```bash
  cd backend && .venv/bin/pytest -v
  cd frontend && npm test
  cd frontend && npm run build
  ```
- **Stopping local servers:** Press `Ctrl+C` in the running terminal(s). Passing `--timeout-graceful-shutdown 1` ensures Uvicorn exits promptly even when browser tabs hold open `/api/events` SSE connections.

### Exposing on LAN

To allow other devices on your local network to access the app, pass `--host` to Vite so it binds to all network interfaces and prints a `Network: http://<LAN-IP>:5173/` URL:

- **Single command:**
  ```bash
  ( trap 'kill 0' INT TERM EXIT; (cd backend && .venv/bin/uvicorn app.main:app --reload --reload-dir app --reload-exclude device_state.json --timeout-graceful-shutdown 1 --host 127.0.0.1 --port 8000) & (cd frontend && npm run dev -- --host) & wait )
  ```
- **Or in the frontend terminal:**
  ```bash
  cd frontend
  npm run dev -- --host
  ```

The backend can remain bound to `127.0.0.1:8000` because Vite proxies `/api` requests server-side to it.

- **Where LAN data is read from & saved:** All LAN devices share the host backend's files—local supplier feeds (`*.xml`, `*.csv`, `*.tsv`) are read from `backend/data/feeds/` (files in the repository root are ignored), and the catalog is read from `STOCKLEVELINFO.TXT` in the repository root unless overridden by `backend/data/active_stock.bin` (with `"activeStockName"` in `backend/data/device_state.json`). Files uploaded from any LAN browser save directly to `backend/data/feeds/` and `backend/data/active_stock.bin` on the host and sync to connected clients via `/api/events` SSE. If any client calls the backend API directly cross-origin (outside Vite's `/api` proxy), add that client's origin to `CORS_ORIGINS`.

---

## Running with Docker Compose (Recommended for Production / LAN)

ReOrder ships with hardened, non-root multi-stage images for the FastAPI backend (`backend/Dockerfile`) and Nginx SPA frontend (`frontend/Dockerfile`), backed by PostgreSQL 16 (`docker-compose.yml`).

### Quick Start (PostgreSQL)

1. Copy the example environment file and set strong credentials:
   ```bash
   cp .env.example .env
   ```
   Update `POSTGRES_PASSWORD`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `CORS_ORIGINS` (add `http://<LAN-IP>:8080` if accessing from other LAN devices, plus `COOKIE_SECURE=true` if serving behind HTTPS). No default admin account is created if `ADMIN_USERNAME` and `ADMIN_PASSWORD` are left blank; create users later with `docker compose exec backend python -m app.manage_users create <username>`. Set `FRONTEND_PORT` to change the exposed host port (defaults to `8080`). `TRUST_PROXY_HEADERS` defaults to `false` for direct/standalone runs and is enabled by default in `docker-compose.yml` because the bundled Nginx service proxies requests to `backend:8000` (customize trusted proxy CIDRs via `TRUSTED_PROXIES`).

2. Build and start all services:
   ```bash
   docker compose up -d --build
   ```

3. Verify service health and open the app:
   ```bash
   docker compose ps
   curl -f http://localhost:8080/api/health
   ```
   Open `http://localhost:8080/` (or `http://<LAN-IP>:8080/` from other devices on your network—make sure `http://<LAN-IP>:8080` matching your `FRONTEND_PORT` is listed in `CORS_ORIGINS` in `.env` and apply env changes with `docker compose up -d`). Then upload or seed your stock file and supplier feeds as described below.

### Lightweight SQLite Mode (Single-Host LAN)

To run without the PostgreSQL container and store the SQLite database inside the `backend_data` volume (`/app/backend/data/reorder.db`):
```bash
docker compose -f docker-compose.yml -f docker-compose.sqlite.yml up -d --build
```

### Seeding Local Stock & Supplier Feeds

Because `.dockerignore` excludes `STOCKLEVELINFO.TXT`, `*.xml`, `*.csv`, and `backend/data/`, a fresh Docker Compose stack starts with no stock file (`GET /api/default` returns HTTP 404) and no supplier feeds. Populate the `backend_data` volume (`/app/backend/data`) using either approach:

- **Option 1 — Upload via the UI (recommended):**
  Open `http://localhost:8080/` (or `http://<LAN-IP>:8080/`) and upload `STOCKLEVELINFO.TXT` (persisted to `/app/backend/data/active_stock.bin` and `/app/backend/data/device_state.json`) and your `*.xml` / `*.csv` / `*.tsv` supplier feeds (persisted to `/app/backend/data/feeds/`).

- **Option 2 — Seed existing local files into `backend_data` via CLI (`docker compose cp`):**
  - **Supplier feeds (`*.xml`, `*.csv`, `*.tsv`):** Copy feeds from `backend/data/feeds/` into `/app/backend/data/feeds/` inside the running `backend` container (automatically detected on the next request; `chown` ensures readability by the non-root `appuser`):
    ```bash
    for f in backend/data/feeds/*.xml backend/data/feeds/*.csv backend/data/feeds/*.tsv; do
      [ -e "$f" ] && docker compose cp "$f" backend:/app/backend/data/feeds/
    done
    docker compose exec -u 0 backend chown -R appuser:appuser /app/backend/data/feeds
    ```
  - **`STOCKLEVELINFO.TXT` / `active_stock.bin`:** Upload `STOCKLEVELINFO.TXT` through the UI so it persists inside `backend_data` as `/app/backend/data/active_stock.bin`, **or** migrate an existing local `backend/data/active_stock.bin` + `backend/data/device_state.json` pair and restart `backend`:
    ```bash
    docker compose cp backend/data/active_stock.bin backend:/app/backend/data/active_stock.bin
    docker compose cp backend/data/device_state.json backend:/app/backend/data/device_state.json
    docker compose exec -u 0 backend chown appuser:appuser /app/backend/data/active_stock.bin /app/backend/data/device_state.json
    docker compose restart backend
    ```
    (Alternatively, bind-mount `./STOCKLEVELINFO.TXT:/app/STOCKLEVELINFO.TXT:ro` on the `backend` service in a Compose override if you want a host `STOCKLEVELINFO.TXT` fallback when `active_stock.bin` is absent. To clear an uploaded `active_stock.bin` inside Docker and revert to a mounted `/app/STOCKLEVELINFO.TXT`, run `docker compose exec backend rm -f /app/backend/data/active_stock.bin && docker compose restart backend`.)
  - **Cross-origin / LAN access:** Add `http://<LAN-IP>:8080` (matching `FRONTEND_PORT`) to `CORS_ORIGINS` in `.env` and run `docker compose up -d` so browser requests from LAN devices are permitted.

### Stopping & Inspecting Services

- **Check status and logs:**
  ```bash
  docker compose ps
  docker compose logs -f
  ```
- **Take down containers (preserves persistent data volumes):**
  - PostgreSQL mode:
    ```bash
    docker compose down
    ```
  - SQLite mode:
    ```bash
    docker compose -f docker-compose.yml -f docker-compose.sqlite.yml down
    ```
- **Stop/restart containers without removing them:**
  ```bash
  docker compose stop
  docker compose start
  ```

> **Data Safety:** `docker compose down` stops and removes containers/networks while keeping the `postgres_data` and `backend_data` volumes intact. **Do not pass `-v` / `--volumes`** unless you intend to permanently erase the database, uploaded `STOCKLEVELINFO.TXT`, supplier feeds, and order documents.

### Persistent Data, Backup & Restore

All persistent runtime state is stored in two named Docker volumes:
- `postgres_data` (`/var/lib/postgresql/data`): PostgreSQL database.
- `backend_data` (`/app/backend/data`): uploaded `documents/`, `feeds/`, `dictionary_overrides.json` (if present), `device_state.json`, uploaded `STOCKLEVELINFO.TXT` (`active_stock.bin`), and `reorder.db` (in SQLite mode).

- **Backup PostgreSQL:**
  ```bash
  docker compose exec -T db pg_dump -U "${POSTGRES_USER:-reorder}" "${POSTGRES_DB:-reorder}" > reorder_backup_$(date +%Y%m%d_%H%M%S).sql
  ```
- **Restore PostgreSQL:**
  ```bash
  docker compose exec -T db psql -U "${POSTGRES_USER:-reorder}" -d "${POSTGRES_DB:-reorder}" < reorder_backup_YYYYMMDD_HHMMSS.sql
  ```
- **Backup `/app/backend/data` (documents & feeds):**
  ```bash
  docker run --rm -v reorder_backend_data:/data -v "$PWD":/backup alpine tar czf /backup/backend_data_$(date +%Y%m%d_%H%M%S).tar.gz -C /data .
  ```
- **Restore `/app/backend/data`:**
  ```bash
  docker run --rm -v reorder_backend_data:/data -v "$PWD":/backup alpine tar xzf /backup/backend_data_YYYYMMDD_HHMMSS.tar.gz -C /data
  ```

---

## Releases & Standalone Packaging

Prebuilt release archives (`reorder-vX.Y.Z.tar.gz` / `.zip`), checksums (`SHA256SUMS.txt`), and multi-arch container images (`ghcr.io/thelimeguy/reorder-backend`, `ghcr.io/thelimeguy/reorder-frontend`) are published on version tags (`v*.*.*`), with `main` images updated automatically on merge.

### Running a Standalone Release Archive (No Docker / No Vite)

1. Download `reorder-vX.Y.Z.tar.gz` (or `.zip`) and `SHA256SUMS.txt` from [GitHub Releases](https://github.com/TheLimeGuy/ReOrder/releases) and verify the checksum:
   ```bash
   sha256sum -c SHA256SUMS.txt --ignore-missing
   ```
2. Extract the archive and install backend dependencies:
   ```bash
   tar -xzf reorder-vX.Y.Z.tar.gz
   cd reorder-vX.Y.Z
   python3 -m venv backend/.venv
   backend/.venv/bin/pip install -r backend/requirements.txt
   ```
3. Start the combined backend + prebuilt frontend server on a single port:
   ```bash
   cd backend
   SERVE_FRONTEND=true .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
   Open `http://127.0.0.1:8000/` (or `http://<LAN-IP>:8000/` from another device on the LAN). FastAPI serves `/api/*` first and falls back to `frontend/dist/index.html` for client routes. Set `FRONTEND_DIST_DIR` if `frontend/dist` is located elsewhere, and stop the server with `Ctrl+C` (or `SIGTERM`).
4. Data paths match local source runs: place supplier feeds in `backend/data/feeds/` and `STOCKLEVELINFO.TXT` in the extracted archive root (or upload both via the UI into `backend/data/active_stock.bin` and `backend/data/feeds/`). For upcoming packaged desktop installer data-directory alignment and expanded docs, see #93 and #102.

### Updating Container Deployments

`docker-compose.yml` builds images from source by default (`docker compose up -d --build`). If you configure `image: ghcr.io/thelimeguy/reorder-backend:latest` and `image: ghcr.io/thelimeguy/reorder-frontend:latest` in a Compose override, update with:
```bash
docker compose pull && docker compose up -d
```

---

## Reorder Calculation (`backend/app/reorder.py`)
- Computes an outlier-adjusted monthly sales average using `1.5× IQR` so one-off spikes or zero-stock dips don't skew demand.
- Items need ordering when `inStock < averageSales * cover_months`.

---

## Item Grouping Logic (`backend/app/attribute_extractor.py`, `backend/app/description_matcher.py` & `backend/app/dictionary.json`)

Grouping uses a two-tier strategy combining **structured attribute extraction** with **dictionary-normalized fuzzy matching** via union-find. When grouped, the group's total recommended order quantity is assigned to the highest-selling member.

### 1. Structured Attribute Grouping (`extract_attribute_key`)
For well-defined hardware categories, items are normalized into canonical attribute tuples so terse catalog descriptions and verbose supplier XML descriptions group accurately without marketing-word dilution. When both items produce an attribute key, matching keys group directly and differing keys are blocked from fuzzy fallback:
- **Flash drives & memory cards:** Capacity tier, dual-drive vs standard, USB-C-only vs USB-A; `microsd` vs `sdcard` (excluding `compactflash` and `microsd express`).
- **SSDs, HDDs & enclosures:** Internal vs external (`2.5"` vs `3.5"`), form factor/interface (`2.5-sata`, `msata`, `m2-sata`, `m2-2230`, `m2-2242`, `m2-2280`, `m2-gen5`), capacity tier (`240/250GB → 256GB`, `480/500GB → 512GB`, `960GB → 1TB`), HDD workload (`desktop`, `surveillance`, `nas`, `enterprise`), and `2.5-sata` / `m2` / `3.5-sata` enclosures.
- **RAM:** DDR generation (`ddr3`/`ddr4`/`ddr5`), form factor (`sodimm`, `udimm`, `ecc-rdimm`), capacity, speed (`MHz`), and kit vs single module.
- **Monitors:** Normalized screen size (`23.8"→24"`, `21.5"→22"`, `31.5"→32"`), resolution (`fhd`, `qhd`, `4k`, `5k`, `uwqhd`), curved vs flat, OLED vs standard, and refresh tier (`>=144Hz` vs `<144Hz`).
- **Networking, power, cooling & bags:** Switches (port count, `gigabit` vs `10/100`, PoE, managed vs unmanaged), routers (`AX`/`AC`/`BE` class), cables (`hdmi` length + `4k`/`8k`, `cat6`/`cat5e` length, `usb-c to usb-c` length + wattage), directional `DP to HDMI` / `HDMI to VGA` adapters, chargers (`usb-c`, `universal`, or laptop-brand barrel + wattage), power banks (`mAh`), AIO liquid coolers (`120mm`–`420mm`), ATX PSUs (wattage + `bronze`/`gold`/`platinum` + modularity), and laptop `backpack`/`sleeve`/`toploader` size tiers.

### 2. Dictionary Normalization, Category Fallback & Guardrails
For items without structured attribute keys (and as pre-processing for all items), `assign_similarity_groups` normalizes descriptions using `phraseReplacements`, `typos`, `synonyms`, `ignoredForGrouping`, and `brandTokens` from `dictionary.json`, and allows cross-brand alternative grouping across compatible items.
- **Category fallback (`categoryTypes` & `supplierCategoryTypes`):** Infers canonical types from `STOCKLEVELINFO.TXT` `CAT` codes (e.g. `FD` → `flashdrive`, `SSD`, `HDD`, `MON`, `NCS`) and parsed supplier XML categories when descriptions omit explicit type keywords.
- **Referenced `itemNo` in description:** If item A's `itemNo` (≥4 chars with a digit) appears in item B's description and their product types are compatible, they group together.
- **Manual overrides:** `alwaysGroup` and `neverGroup` pairs in `dictionary.json` (updated via the **Not the same** button in the UI).

### What Never Gets Grouped
- **Different sizes, capacities, lengths, or wattages (`sizePattern`):** e.g. `8GB` vs `16GB`, `1M` vs `2M`, `65W` vs `90W`.
- **Different standalone numbers:** e.g. `5 port` vs `24 port` switches, `2230` vs `2280` M.2 SSDs.
- **Brand-specific hardware & consumables:** Laptop barrel power adapters (`90W Acer` vs `90W Dell` vs `universal`) and printer consumables (`ink`, `toner`, `cartridge`, `drum`, `maintenance-box`).
- **Different `exclusiveTypes`:** e.g. `flashdrive` vs `sdcard` vs `microsd` vs `compactflash` vs `ssd` vs `hdd`, `ddr3` vs `ddr4` vs `ddr5`, `monitor` vs `notebook`, `backpack` vs `sleeve` vs `toploader`, `ups` vs `ups-battery`.
- **Different `strictTypes`:** e.g. `wired` vs `wireless`/`2.4ghz` vs `bluetooth`, `sodimm` vs `udimm` vs `rdimm`, `ecc` vs `nonecc`, `poe` vs non-PoE, `gigabit` vs `10/100`, `curved` vs flat, `surveillance` vs `nas` vs `enterprise`, `online` vs `line-interactive` vs `offline` UPS, `gold` vs `platinum` vs `bronze` PSU.
- **Different model codes (when same-brand/untyped):** Non-spec alphanumeric model tokens (`alnum_sets`) must match.

---

## Supplier Feed Matching (XML & CSV) & Alternatives (`backend/app/xml_feeds.py`, `backend/app/csv_feeds.py`, `backend/app/description_matcher.py`, `frontend/src/components/StockTable.tsx`)

- **Supported Formats:** Both supplier `.xml` feeds and distributor `.csv` stocklists (with adaptive header/content column inference for arbitrary CSV layouts) are normalized into a unified supplier item schema.

- **Match Types:**
  - `exact`: Matches supplier `sku` or `vendorCode`.
  - `fuzzy`: High-confidence description match or catalog `itemNo` found in supplier description.
  - `alternative`: In-stock cross-brand equivalents sorted from lowest to highest price.
- **Alternative Safety Guards:**
  - Enforces compatible `exclusiveTypes`, `strictTypes`, sizes/capacities (no conflicting same-unit sizes), and `cat_nums <= sup_nums`.
  - Enforces cable/adapter connector-set and conversion-direction parity (e.g., `HDMI` never matches `DisplayPort to HDMI`; `HDMI to VGA` never matches `VGA to HDMI`; `"with ethernet"` on HDMI cables is normalized to `hec` so it isn't treated as an RJ45 port).
  - Enforces display resolution parity when specified (`fhd` vs `qhd` vs `4k`), internal vs external USB drive separation, and same-brand matching for brand-specific laptop barrel adapters.
- **UI & CSV Behavior:**
  - No pill is shown when a supplier is in stock; `Out of stock at supplier` appears only when the item's primary/listed supplier has `0` stock, and `Alternatives available (N)` combines all available alternatives sorted lowest-to-highest price.
  - Each pill expands only its own matching items.
  - When out of stock at the supplier, the main row's `Recommended Qty` box is replaced with `No stock`, the row is outlined in amber, and the lowest-priced in-stock alternative automatically receives the recommended quantity.
  - Only in-stock alternatives allow setting a recommended quantity; any positive alternative quantities are included in the CSV export while out-of-stock main items are exported with `0`.
