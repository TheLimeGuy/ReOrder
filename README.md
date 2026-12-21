# ReOrder

[![CI](https://github.com/TheLimeGuy/ReOrder/actions/workflows/ci.yml/badge.svg)](https://github.com/TheLimeGuy/ReOrder/actions/workflows/ci.yml)
[![Security](https://github.com/TheLimeGuy/ReOrder/actions/workflows/security.yml/badge.svg)](https://github.com/TheLimeGuy/ReOrder/actions/workflows/security.yml)
[![Docker](https://github.com/TheLimeGuy/ReOrder/actions/workflows/docker.yml/badge.svg)](https://github.com/TheLimeGuy/ReOrder/actions/workflows/docker.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![React 18 + TypeScript](https://img.shields.io/badge/React_18-TypeScript-3178C6?logo=react&logoColor=white)
![Flowbite React](https://img.shields.io/badge/UI-Flowbite_React-1C64F2)

A self-hosted purchasing and stock-replenishment workspace that turns historical sales exports into outlier-adjusted reorder recommendations, groups equivalent catalog variants, matches supplier XML feeds and CSV stocklists for stock availability and cheaper cross-brand alternatives, coordinates a shared team cart, exports PO and Fincon Stock Import CSVs, and tracks orders from `PO -> Quote -> SO -> GRV`.

### Core Release Goals
- **Zero-prerequisite deployment paths:** Hardened Docker Compose stacks (PostgreSQL or lightweight SQLite) with prebuilt GHCR images, standalone single-process release archives (`SERVE_FRONTEND=true`, no Docker/Vite), and a planned zero-prerequisite Windows installer (`#102`, via GitHub Releases).
- **Standardized, lightweight engineering:** Frontend UI built strictly with official **Flowbite React** components and centralized [`amoledTheme.ts`](frontend/src/theme/amoledTheme.ts); backend built **Python stdlib-first** with just **8 core runtime packages**.
- **CI-enforced quality & safety:** Automated linting, formatting, typechecking, unit tests, Playwright E2E, dependency allowlist (`test_dependency_policy.py`), doc/env-var parity (`test_docs_parity.py`), security scanning (`pip-audit`, `npm audit`, `bandit`, `gitleaks`), and **Prerequisite Merge Gates** (`check_prerequisites.py`).

> **Supplier Feed File Policy:** All `.xml` and `.csv` files are gitignored by default except test fixtures under `backend/tests/` and the anonymized sample datasets under `examples/`.

---

## Screenshots

All screenshots below were captured from sanitized, synthetic data in both **AMOLED Dark** and **Light** modes:

| View | AMOLED Dark | Light |
| --- | --- | --- |
| **Login** | ![Login AMOLED Dark](docs/screenshots/login-dark-desktop.png) | ![Login Light](docs/screenshots/login-light-desktop.png) |
| **Reorder Table** | ![Reorder Table AMOLED Dark](docs/screenshots/reorder-table-dark-desktop.png) | ![Reorder Table Light](docs/screenshots/reorder-table-light-desktop.png) |
| **Reorder Card Deck** | ![Reorder Card Deck AMOLED Dark](docs/screenshots/reorder-cards-dark-desktop.png) | ![Reorder Card Deck Light](docs/screenshots/reorder-cards-light-desktop.png) |
| **Mobile Vertical Feed** | ![Mobile Feed AMOLED Dark](docs/screenshots/reorder-mobile-dark.png) | ![Mobile Feed Light](docs/screenshots/reorder-mobile-light.png) |
| **Shared Cart & Checkout** | ![Checkout AMOLED Dark](docs/screenshots/checkout-dark-desktop.png) | ![Checkout Light](docs/screenshots/checkout-light-desktop.png) |
| **Orders List** | ![Orders AMOLED Dark](docs/screenshots/orders-dark-desktop.png) | ![Orders Light](docs/screenshots/orders-light-desktop.png) |
| **Order Detail & Reconciliation** | ![Order Detail AMOLED Dark](docs/screenshots/order-detail-dark-desktop.png) | ![Order Detail Light](docs/screenshots/order-detail-light-desktop.png) |

---

## Try It Out-of-the-Box (Synthetic Sample Data)

New to ReOrder and don't have a `STOCKLEVELINFO.TXT` export yet? Use the 100% synthetic datasets in `examples/`:
- [`examples/STOCKLEVELINFO.sample.txt`](examples/STOCKLEVELINFO.sample.txt) — 11 catalog items covering outlier spikes, variant grouping, stocked vs. needs-order items, and OOS supplier fallback.
- [`examples/supplier-feed.sample.xml`](examples/supplier-feed.sample.xml) — Generic XML feed with exact, OOS (`0`), fuzzy, alternative, and new-product items.
- [`examples/distributor-stocklist.sample.csv`](examples/distributor-stocklist.sample.csv) — CSV stocklist exercising adaptive column inference, cheaper cross-brand alternatives, and a new monitor SKU.

Follow the step-by-step walkthrough in **[docs/USAGE.md](docs/USAGE.md)** to sign in, upload the sample files, explore variant overrides, build a shared cart, export CSVs, and reconcile an order ticket.

---

## Architecture & Engineering Standards

```mermaid
flowchart LR
    Browser["Browser / Mobile (React 18 + Flowbite React)"]
    Proxy["Reverse Proxy / Nginx (TLS in prod, SSE unbuffered)"]
    API["FastAPI + Uvicorn (protected_router + public_router #84)"]
    DB["SQLAlchemy (SQLite WAL or PostgreSQL 16)"]
    Data["backend/data/ (feeds, active_stock.bin, documents, state)"]
    Remote["Remote Supplier Feeds (SSRF-guarded httpx)"]

    Browser -->|"HTTPS / HTTP + Cookies + SSE"| Proxy
    Proxy -->|"/api/* & /api/events"| API
    API --> DB
    API --> Data
    API -->|"defusedxml / adaptive CSV"| Remote
```

- **Backend (Python 3.12, stdlib-first):** Only 8 core runtime dependencies in [`backend/requirements.txt`](backend/requirements.txt) (`fastapi`, `uvicorn[standard]`, `python-multipart`, `sqlalchemy`, `defusedxml`, `rapidfuzz`, `pypdf`, `httpx`), with optional PostgreSQL driver isolated in [`backend/requirements-postgres.txt`](backend/requirements-postgres.txt) and dev tools in [`backend/requirements-dev.txt`](backend/requirements-dev.txt). Enforced by [`backend/tests/test_dependency_policy.py`](backend/tests/test_dependency_policy.py) (blocks `pandas`, `numpy`, `openpyxl`, `polars`, `requests`, `bcrypt`, etc.).
- **Frontend (React 18, TypeScript, Vite, Tailwind):** Strictly follows official **Flowbite React** docs with centralized light/dark/AMOLED theme overrides in [`frontend/src/theme/amoledTheme.ts`](frontend/src/theme/amoledTheme.ts). Competing UI kits and raw HTML form/table elements are blocked in CI via [`frontend/eslint.config.js`](frontend/eslint.config.js) (`--max-warnings 0`).
- **CI/CD & Security Pipelines:**
  - [`.github/workflows/ci.yml`](.github/workflows/ci.yml) — Ruff lint/format, minimal-dep `pytest` (including dependency policy and doc/env-var parity), ESLint, Prettier, TypeScript typecheck, Vitest, Vite build, Playwright E2E against `SERVE_FRONTEND=true`, and **Prerequisite Merge Gate**.
  - [`.github/workflows/security.yml`](.github/workflows/security.yml) — `pip-audit`, `npm audit --omit=dev --audit-level=high`, `bandit -r backend/app -ll`, and `gitleaks` on PRs, pushes, and weekly schedule.
  - [`.github/workflows/docker.yml`](.github/workflows/docker.yml) — Multi-arch (`linux/amd64`, `linux/arm64`) non-root container builds published to GHCR on `main`.
  - [`.github/workflows/release.yml`](.github/workflows/release.yml) — Tagged (`v*.*.*`) releases producing GHCR images, standalone `.tar.gz`/`.zip` archives, and `SHA256SUMS.txt`.
- **Interactive OpenAPI Docs:** When the backend is running, inspect and test endpoints at `http://127.0.0.1:8000/docs` (Swagger UI), `/redoc`, or `/openapi.json`.

---

## Features Overview

- **Reorder Calculation (`backend/app/reorder.py`):** Outlier-adjusted monthly sales average (`1.5× IQR`) so one-off spikes or stockouts do not skew demand; flags items where `inStock < averageSales * cover_months`.
- **Catalog Variant Grouping & Overrides:** Two-tier structured hardware attribute extraction (`attribute_extractor.py`) + dictionary-normalized union-find fuzzy matching (`description_matcher.py`, `dictionary.json`), with UI-driven `Not the same` overrides persisted to `backend/data/dictionary_overrides.json`.
- **Unified Supplier Feed Matching (XML & CSV):** Streams supplier XML feeds safely via `defusedxml` (`xml_feeds.py`) and infers arbitrary distributor CSV/TSV layouts (`csv_feeds.py`). Supports `exact`, `fuzzy`, and price-sorted cross-brand `alternative` matches with strict safety guards (no conflicting capacities, connector directions, resolutions, or consumables).
- **Table, Card Deck & Mobile Vertical Feed + AMOLED Dark Mode:** Desktop **Table** and **Card Deck** views plus an automatic **Mobile Vertical Feed**, with true-black `#000000` AMOLED styling via `amoledTheme.ts`.
- **Real-Time Multi-Device Sync (SSE):** Shared active stock, supplier feeds, dataset epoch resets, cart changes, and device positions broadcast over `/api/events` Server-Sent Events.
- **Shared Cart & Supplier Checkout (`/checkout`):** Database-backed team cart grouped by supplier with double-order checks, undo toast, adding new supplier products not yet in the catalog, and one-click checkout into persistent Order Tickets.
- **Order Ticket Lifecycle (`PO -> Quote -> SO -> GRV`) & Reconciliation (`/orders`):** Attach `.pdf`, `.csv`, `.xlsx`, and image documents; extract PO numbers automatically from PDFs; preview parsed line items; detect quantity/price discrepancies (tolerance configurable via `PRICE_VARIANCE_TOLERANCE`); acknowledge, escalate, re-scan, or resolve mismatches.
- **Fincon 54-Column Stock Import CSV & Defaults (`backend/app/stock_import.py`):** Generate PO CSVs and Fincon-ready 54-column Stock Import CSVs (bulk or per supplier) with configurable accounting/tax/markup defaults and formula-injection neutralization.
- **In-App Feedback Reporting (`POST /api/feedback`):** Authenticated bug-report and feature-request modal with rate limiting, strict validation, optional safe UI context (`route`, `viewMode`, `datasetEpoch`), local SQLite persistence (`feedback_submissions`), and optional GitHub Issue forwarding to `https://api.github.com` when `GITHUB_FEEDBACK_TOKEN` and `GITHUB_FEEDBACK_REPO` are configured.
- **Mandatory Authentication & Public Route Seam (`#84`):** All main `/api/*` endpoints sit behind `protected_router` with `require_auth` (`HttpOnly`, `SameSite=Lax` cookie + stdlib `hashlib.scrypt` password hashing + login rate limiting) and `require_csrf` (`X-Requested-With` header + Origin validation). Only `/api/health`, `/api/auth/login`, CSRF-protected `/api/auth/logout`, and the explicit `#84` unauthenticated seam (`/api/public/status` under `public_router`) sit outside `protected_router`. See [SECURITY.md](SECURITY.md) for deployment hardening guidance.

---

## Deployment & Distribution Paths

| Mode | Best For | Prerequisites | Data Location |
| --- | --- | --- | --- |
| **Docker Compose (PostgreSQL)** | Multi-user office / LAN production | Docker Engine + Compose | `postgres_data` + `backend_data` (`/app/backend/data`) |
| **Docker Compose (SQLite)** | Lightweight single-host LAN | Docker Engine + Compose | `backend_data` (`/app/backend/data`) |
| **Standalone Archive (`SERVE_FRONTEND=true`)** | Single-process install (no Docker/Vite) | Python 3.12+ | `backend/data/` |
| **Windows Installer (`#102`)** | Zero-prerequisite desktop installs via GitHub Releases (`v*.*.*` or rolling `main-latest`) | None | `%LOCALAPPDATA%\ReOrder\data` (keeps app assets read-only) |
| **Local Dev (Uvicorn + Vite)** | Active development & debugging | Python 3.12+ & Node 22+ | `backend/data/` |

---

## Running Locally (Developer Quick-Start)

### First-time setup

1. **Backend:**
   ```bash
   cd backend
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
   .venv/bin/python -m app.manage_users create devadmin --admin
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
   - Place `STOCKLEVELINFO.TXT` in the repository root (default fallback) and supplier feeds in `backend/data/feeds/`, or upload both through the UI. To test quickly, upload the synthetic files from `examples/`.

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

> **Data Directory Across Deployment Modes (#93, #102):** Local source checkouts and standalone `SERVE_FRONTEND=true` archives use `backend/data/`, Docker Compose persists that same directory in the `backend_data` volume (`/app/backend/data`), and the planned zero-prerequisite desktop installer (#102) follows this same self-contained data-directory model (relocating writable state to an OS user-data directory for packaged desktop builds while keeping read-only app assets separate).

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

Open `http://localhost:5173/` in your browser (API at `http://127.0.0.1:8000`, interactive OpenAPI docs at `http://127.0.0.1:8000/docs`). Vite binds to `localhost` (which may resolve to IPv6 `::1`) by default; pass `npm run dev -- --host 127.0.0.1` if you specifically need IPv4 `http://127.0.0.1:5173/`. `--timeout-graceful-shutdown 1` prevents Uvicorn `--reload` from hanging on open `/api/events` SSE connections.

- **Verification Commands (mirroring CI):**
  ```bash
  backend/.venv/bin/ruff check backend/
  backend/.venv/bin/ruff format --check backend/
  backend/.venv/bin/pytest -v
  cd frontend && npm run lint && npm run format:check && npm run typecheck && npm test && npm run build
  ```
  For Playwright E2E tests (`SERVE_FRONTEND=true`), see [CONTRIBUTING.md](CONTRIBUTING.md).
- **Stopping local servers:** Press `Ctrl+C` in the running terminal(s).

### Exposing on LAN

> **Security Warning:** Do **not** expose `npm run dev -- --host` (the Vite development server) or unencrypted HTTP on untrusted networks or the public internet. Use Docker Compose or standalone `SERVE_FRONTEND=true` behind a TLS-terminating reverse proxy with `COOKIE_SECURE=true` outside a trusted private LAN. See [SECURITY.md](SECURITY.md).

On a trusted private development LAN only, passing `--host` to Vite binds it to all network interfaces and prints a `Network: http://<LAN-IP>:5173/` URL:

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

ReOrder ships with hardened, non-root multi-stage images for the FastAPI backend ([`backend/Dockerfile`](backend/Dockerfile)) and Nginx SPA frontend ([`frontend/Dockerfile`](frontend/Dockerfile)), backed by PostgreSQL 16 ([`docker-compose.yml`](docker-compose.yml)).

### Quick Start (PostgreSQL)

1. Copy the example environment file and set strong credentials:
   ```bash
   cp .env.example .env
   ```
   Update `POSTGRES_PASSWORD`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `CORS_ORIGINS` (add `http://<LAN-IP>:8080` if accessing from other LAN devices, plus `COOKIE_SECURE=true` if serving behind HTTPS). No default admin account is created if `ADMIN_USERNAME` and `ADMIN_PASSWORD` are left blank; create users later with `docker compose exec backend python -m app.manage_users create <username> --admin`. Set `FRONTEND_PORT` to change the exposed host port (defaults to `8080`). `TRUST_PROXY_HEADERS` defaults to `false` for direct/standalone runs and is enabled by default in `docker-compose.yml` because the bundled Nginx service proxies requests to `backend:8000` (customize trusted proxy CIDRs via `TRUSTED_PROXIES`).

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
  Open `http://localhost:8080/` (or `http://<LAN-IP>:8080/`) and upload `STOCKLEVELINFO.TXT` (or `examples/STOCKLEVELINFO.sample.txt`, persisted to `/app/backend/data/active_stock.bin` and `/app/backend/data/device_state.json`) and your `*.xml` / `*.csv` / `*.tsv` supplier feeds (persisted to `/app/backend/data/feeds/`).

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
- `backend_data` (`/app/backend/data`): uploaded `documents/`, `feeds/`, `dictionary_overrides.json` (if present), `stock_import_defaults.json`, `device_state.json`, uploaded `STOCKLEVELINFO.TXT` (`active_stock.bin`), and `reorder.db` (in SQLite mode).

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

## Releases, Standalone Archives & Windows Installer

Prebuilt release archives (`reorder-vX.Y.Z.tar.gz` / `.zip`), the zero-prerequisite Windows x64 installer (`ReOrder-Setup-vX.Y.Z-win-x64.exe`), checksums (`SHA256SUMS.txt`), and multi-arch container images (`ghcr.io/thelimeguy/reorder-backend`, `ghcr.io/thelimeguy/reorder-frontend`) are published on version tags (`v*.*.*`). In addition, every push to `main` builds, audits, smoke-tests, and updates a rolling **`main-latest`** GitHub Pre-Release (`ReOrder-Setup-main-win-x64.exe` + `SHA256SUMS.txt`) without displacing the latest stable `v*.*.*` release.

### Windows x64 Desktop Installer (Zero Prerequisites)

`ReOrder-Setup-*-win-x64.exe` bundles a self-contained Python 3.12 runtime, the minimal 8-package backend runtime, prebuilt Flowbite React `frontend/dist`, read-only `dictionary.json`, and synthetic `examples/`. No host Python, Node.js, Docker, PostgreSQL, administrator rights, or internet access are required.

1. **Download & verify checksum:**
   Download `ReOrder-Setup-vX.Y.Z-win-x64.exe` (stable) or `ReOrder-Setup-main-win-x64.exe` (rolling `main-latest` pre-release) together with `SHA256SUMS.txt` from [GitHub Releases](https://github.com/TheLimeGuy/ReOrder/releases):
   - **PowerShell:**
     ```powershell
     Get-FileHash .\ReOrder-Setup-vX.Y.Z-win-x64.exe -Algorithm SHA256
     ```
   - **Git Bash / Linux:**
     ```bash
     sha256sum -c SHA256SUMS.txt --ignore-missing
     ```
2. **Unsigned installer notice (Windows SmartScreen):**
   Builds are not Authenticode code-signed yet, so Windows Defender SmartScreen may display *"Windows protected your PC"*. After confirming the SHA-256 hash matches `SHA256SUMS.txt`, select **More info → Run anyway**.
3. **Install (per-user by default):**
   Run the setup executable. Binaries install to `%LOCALAPPDATA%\Programs\ReOrder` (`PrivilegesRequired=lowest`, with an optional dialog override for system-wide installs), while all writable state lives separately in `%LOCALAPPDATA%\ReOrder\data` (`reorder.db`, `feeds/`, `documents/`, `logs/reorder.log`, `dictionary_overrides.json`, `device_state.json`, `active_stock.bin`, `stock_import_defaults.json`).
4. **First launch & admin setup:**
   Launch **ReOrder — Stock Replenishment** from the Start Menu or optional Desktop shortcut. On first run with no users in the database, ReOrder prompts interactively in the console to create your administrator account (or accepts `ADMIN_USERNAME` / `ADMIN_PASSWORD` env vars). It then starts on `http://127.0.0.1:8000/` and opens your browser automatically. Manage accounts anytime with `ReOrder.exe --manage-users create <username> --admin`.
5. **Opt-in LAN mode (trusted private networks only):**
   Set `REORDER_HOST=0.0.0.0` (and optionally `REORDER_PORT`) plus `CORS_ORIGINS` containing `http://<LAN-IP>:<port>` before launching. Do **not** expose unencrypted HTTP on untrusted networks; see [SECURITY.md](SECURITY.md).
6. **Upgrade & uninstall safety:**
   - **Upgrade:** Re-run a newer `ReOrder-Setup-*.exe` directly over the existing installation. Inno Setup stops any running `ReOrder.exe` cleanly via `AppMutex` while preserving `%LOCALAPPDATA%\ReOrder\data` intact.
   - **Uninstall:** Removes installed binaries and shortcuts. Interactive uninstall asks before removing `%LOCALAPPDATA%\ReOrder\data` (defaulting to **No**); silent uninstall always preserves your data directory.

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
3. Bootstrap an admin user and start the combined backend + prebuilt frontend server on a single port:
   ```bash
   cd backend
   .venv/bin/python -m app.manage_users create admin --admin
   SERVE_FRONTEND=true .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
   (Use `--host 0.0.0.0` behind a TLS reverse proxy or on a trusted private LAN.) Open `http://127.0.0.1:8000/`. FastAPI serves `/api/*` first and falls back to `frontend/dist/index.html` for client routes. Set `FRONTEND_DIST_DIR` if `frontend/dist` is located elsewhere, and stop the server with `Ctrl+C` (or `SIGTERM`).
4. Data paths match local source runs: place supplier feeds in `backend/data/feeds/` and `STOCKLEVELINFO.TXT` in the extracted archive root (or upload both via the UI into `backend/data/active_stock.bin` and `backend/data/feeds/`).

### Updating Container Deployments

`docker-compose.yml` builds images from source by default (`docker compose up -d --build`). If you configure `image: ghcr.io/thelimeguy/reorder-backend:latest` and `image: ghcr.io/thelimeguy/reorder-frontend:latest` in a Compose override, update with:
```bash
docker compose pull && docker compose up -d
```

---

## Environment Variables Reference

Copy [`.env.example`](.env.example) to `.env` for Docker Compose, or export variables directly in your shell for local/standalone runs.

| Variable | Scope | Default | Description |
| --- | --- | --- | --- |
| `DATABASE_URL` | Backend | `sqlite:///backend/data/reorder.db` | SQLAlchemy database URL (`postgresql+psycopg://...` in `docker-compose.yml`, `sqlite:////app/backend/data/reorder.db` in `docker-compose.sqlite.yml`). |
| `ADMIN_USERNAME` | Backend | *(blank)* | Optional bootstrap admin username created on startup when paired with `ADMIN_PASSWORD`. |
| `ADMIN_PASSWORD` | Backend | *(blank)* | Optional bootstrap admin password created on startup when paired with `ADMIN_USERNAME`. |
| `COOKIE_SECURE` | Backend | `false` | Marks `reorder_session` cookie `Secure`. Set `true` behind HTTPS/TLS. |
| `CORS_ORIGINS` | Backend | `http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080` | Comma-separated allowed browser origins (no wildcards with credentials). |
| `SESSION_TTL_HOURS` | Backend | `24` | Session cookie lifetime in hours (clamped to `1..8760`). |
| `TRUST_PROXY_HEADERS` | Backend | `false` *(standalone)* / `true` *(Compose)* | Honors `X-Forwarded-For` from trusted peers for real client IP rate limiting. |
| `TRUSTED_PROXIES` | Backend | `127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16` | Comma-separated IP/CIDR list allowed to supply proxy forwarding headers. |
| `LOGIN_RATE_LIMIT_MAX_ATTEMPTS` | Backend | `5` | Maximum failed login attempts allowed per IP/account within the sliding window. |
| `LOGIN_RATE_LIMIT_WINDOW_SECONDS` | Backend | `300` | Sliding window duration (seconds) for login brute-force protection. |
| `PRICE_VARIANCE_TOLERANCE` | Backend | `0.01` | Allowed unit-price delta before order document reconciliation flags a price discrepancy. |
| `SUPPLIER_CONNECTOR_MAX_BYTES` | Backend | `10485760` | Maximum REST/JSON supplier connector response payload size in bytes (clamped `1024..52428800`). |
| `SUPPLIER_CONNECTOR_CONNECT_TIMEOUT` | Backend | `5.0` | Outbound connect timeout (seconds) for supplier REST API connectors (clamped `0.5..30.0`). |
| `SUPPLIER_CONNECTOR_READ_TIMEOUT` | Backend | `15.0` | Outbound read timeout (seconds) for supplier REST API connectors (clamped `0.5..60.0`). |
| `SUPPLIER_CONNECTOR_DEFAULT_TTL_SECONDS` | Backend | `300` | Default cache TTL (seconds) for supplier REST API connectors (clamped `10..86400`). Credentials live in `SUPPLIER_API_*` environment variables referenced by name only. |
| `GITHUB_FEEDBACK_TOKEN` | Backend | *(blank)* | Optional GitHub token used to forward `POST /api/feedback` submissions as issues when paired with `GITHUB_FEEDBACK_REPO`. Never returned or logged. |
| `GITHUB_FEEDBACK_REPO` | Backend | *(blank)* | Optional target repository (`owner/repo`) for forwarding `POST /api/feedback` submissions strictly via `https://api.github.com/repos/<owner>/<repo>/issues`. |
| `SERVE_FRONTEND` | Backend | `false` | When `true`, FastAPI serves prebuilt `frontend/dist` assets and SPA fallback on one port. |
| `FRONTEND_DIST_DIR` | Backend | `<repo>/frontend/dist` | Custom directory path for built frontend assets when `SERVE_FRONTEND=true`. |
| `REORDER_DATA_DIR` | Backend / Launcher | `backend/data` *(source/Docker)* / `%LOCALAPPDATA%\ReOrder\data` *(Windows packaged)* | Overrides the writable data directory for `reorder.db`, `feeds/`, `documents/`, `logs/`, `dictionary_overrides.json`, `device_state.json`, `active_stock.bin`, and `stock_import_defaults.json`. Explicit `DATABASE_URL` still takes precedence. |
| `REORDER_APP_DIR` | Backend / Launcher | `<repo>` *(source)* / bundle dir *(frozen)* | Overrides the read-only application directory containing `backend/app/dictionary.json`, `frontend/dist`, and `examples/`. |
| `REORDER_HOST` | Launcher | `127.0.0.1` | Bind interface for `ReOrder.exe` / `app.launcher` (`0.0.0.0` is opt-in for trusted LANs only; see [SECURITY.md](SECURITY.md)). |
| `REORDER_PORT` | Launcher | `8000` | TCP port bound by `ReOrder.exe` / `app.launcher`. |
| `REORDER_OPEN_BROWSER` | Launcher | `true` | Opens the system default browser once `GET /api/health` is ready (set `false` or pass `--headless` / `--no-browser` to disable). |
| `POSTGRES_DB` | Compose | `reorder` | PostgreSQL database name created by `db` service. |
| `POSTGRES_USER` | Compose | `reorder` | PostgreSQL username used by `db` and `backend`. |
| `POSTGRES_PASSWORD` | Compose | `reorder` *(override in `.env`)* | PostgreSQL password—always replace the example value in `.env`. |
| `FRONTEND_PORT` | Compose | `8080` | Host port mapped to Nginx container port `8080`. |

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
- **Manual overrides:** `alwaysGroup` and `neverGroup` pairs in `backend/data/dictionary_overrides.json` (updated via the **Not the same** button in the UI).

### What Never Gets Grouped
- **Different sizes, capacities, lengths, or wattages (`sizePattern`):** e.g. `8GB` vs `16GB`, `1M` vs `2M`, `65W` vs `90W`.
- **Different standalone numbers:** e.g. `5 port` vs `24 port` switches, `2230` vs `2280` M.2 SSDs.
- **Brand-specific hardware & consumables:** Laptop barrel power adapters (`90W Acer` vs `90W Dell` vs `universal`) and printer consumables (`ink`, `toner`, `cartridge`, `drum`, `maintenance-box`).
- **Different `exclusiveTypes`:** e.g. `flashdrive` vs `sdcard` vs `microsd` vs `compactflash` vs `ssd` vs `hdd`, `ddr3` vs `ddr4` vs `ddr5`, `monitor` vs `notebook`, `backpack` vs `sleeve` vs `toploader`, `ups` vs `ups-battery`.
- **Different `strictTypes`:** e.g. `wired` vs `wireless`/`2.4ghz` vs `bluetooth`, `sodimm` vs `udimm` vs `rdimm`, `ecc` vs `nonecc`, `poe` vs non-PoE, `gigabit` vs `10/100`, `curved` vs flat, `surveillance` vs `nas` vs `enterprise`, `online` vs `line-interactive` vs `offline` UPS, `gold` vs `platinum` vs `bronze` PSU.
- **Different model codes (when same-brand/untyped):** Non-spec alphanumeric model tokens (`alnum_sets`) must match.

---

## Supplier Feed Matching (XML & CSV) & Alternatives

- **Supported Formats:** Both supplier `.xml` feeds ([`backend/app/xml_feeds.py`](backend/app/xml_feeds.py)) and distributor `.csv` / `.tsv` stocklists ([`backend/app/csv_feeds.py`](backend/app/csv_feeds.py), with adaptive header/content column inference for arbitrary CSV layouts) are normalized into a unified supplier item schema.
- **Match Types:**
  - `exact`: Matches supplier `sku` or `vendorCode`.
  - `fuzzy`: High-confidence description match or catalog `itemNo` found in supplier description.
  - `alternative`: In-stock cross-brand equivalents sorted from lowest to highest price.
- **Alternative Safety Guards:**
  - Enforces compatible `exclusiveTypes`, `strictTypes`, sizes/capacities (no conflicting same-unit sizes), and `cat_nums <= sup_nums`.
  - Enforces cable/adapter connector-set and conversion-direction parity (e.g., `HDMI` never matches `DisplayPort to HDMI`; `HDMI to VGA` never matches `VGA to HDMI`; `"with ethernet"` on HDMI cables is normalized to `hec` so it isn't treated as an RJ45 port).
  - Enforces display resolution parity when specified (`fhd` vs `qhd` vs `4k`), internal vs external USB drive separation, and same-brand matching for brand-specific laptop barrel adapters.
- **UI & CSV Behavior:**
  - No pill is shown when a supplier is in stock; `Out of stock at supplier` appears only when the item's primary/listed supplier has `0` stock, and `Supplier alternatives (N)` combines all available alternatives sorted lowest-to-highest price.
  - Each pill expands only its own matching items.
  - When out of stock at the supplier, the main row's `Recommended Qty` box is replaced with `No stock`, the row is outlined in amber, and the lowest-priced in-stock alternative automatically receives the recommended quantity.
  - Only in-stock alternatives allow setting a recommended quantity; any positive alternative quantities are included in the CSV export while out-of-stock main items are exported with `0`.

---

## Community, Documentation & License

- [Usage Guide](docs/USAGE.md) — Step-by-step walkthrough with synthetic sample data
- [Contributing Guide](CONTRIBUTING.md) — Standards, Prerequisite Merge Gate, and full test commands
- [Security Policy](SECURITY.md) — Private vulnerability reporting, threat model, and CI security gates
- [Code of Conduct](CODE_OF_CONDUCT.md) — Contributor Covenant v2.1
- [Changelog](CHANGELOG.md) — Notable changes per release
- [MIT License](LICENSE) — Copyright (c) 2026 William Wayne Horne
