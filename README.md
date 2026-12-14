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
   - The SQLite database (`backend/data/reorder.db`, overridable via `DATABASE_URL`) is created automatically on startup.
   - `STOCKLEVELINFO.TXT`, supplier `*.xml` feeds, and distributor `*.csv` stocklists are gitignored; place supplier feeds in `backend/data/feeds/` (and `STOCKLEVELINFO.TXT` in the repository root) or upload them through the UI.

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

---

## Running with Docker Compose (Recommended for Production / LAN)

ReOrder ships with hardened, non-root multi-stage images for the FastAPI backend (`backend/Dockerfile`) and Nginx SPA frontend (`frontend/Dockerfile`), backed by PostgreSQL 16 (`docker-compose.yml`).

### Quick Start (PostgreSQL)

1. Copy the example environment file and set strong credentials:
   ```bash
   cp .env.example .env
   ```
   Update `POSTGRES_PASSWORD`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `CORS_ORIGINS` (add `http://<LAN-IP>:8080` if accessing from other LAN devices, plus `COOKIE_SECURE=true` if serving behind HTTPS). Set `FRONTEND_PORT` to change the exposed host port (defaults to `8080`).

2. Build and start all services:
   ```bash
   docker compose up -d --build
   ```

3. Verify service health and open the app:
   ```bash
   docker compose ps
   curl -f http://localhost:8080/api/health
   ```
   Open `http://localhost:8080/` (or `http://<LAN-IP>:8080/` from other devices on your network).

### Lightweight SQLite Mode (Single-Host LAN)

To run without the PostgreSQL container and store the SQLite database inside the `backend_data` volume (`/app/backend/data/reorder.db`):
```bash
docker compose -f docker-compose.yml -f docker-compose.sqlite.yml up -d --build
```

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
