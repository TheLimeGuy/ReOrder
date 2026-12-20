# Security Policy

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues, discussions, or pull requests.

To report a vulnerability privately:

1. Use GitHub's **Private Vulnerability Reporting** (**Security** tab -> **Report a vulnerability**) on `TheLimeGuy/ReOrder`.
2. Include a clear description of the issue, affected commit/tag, reproduction steps or proof-of-concept, and potential impact.
3. Do **not** include real supplier feeds, customer data, or live credentials in the report.

Maintainers will acknowledge reports promptly and coordinate remediation and disclosure once a fix is ready.

## Supported Versions

| Version | Supported |
| --- | --- |
| Latest `v*.*.*` release tag | Yes |
| `main` branch | Yes |
| Older tags / unmaintained forks | No |

## Deployment Threat Model & Hardening Guidance

ReOrder is designed primarily for **trusted single-office / LAN deployments** and supports PostgreSQL or SQLite behind Docker Compose or standalone `SERVE_FRONTEND=true` execution.

### Authentication, Sessions & CSRF
- **Mandatory authentication:** All main `/api/*` endpoints are mounted behind `protected_router` with `require_auth` and `require_csrf` dependencies (`backend/app/main.py`). Only `/api/health`, `/api/auth/login`, `/api/auth/logout` (CSRF-protected), and the reserved `#84` unauthenticated seam (`/api/public/status`) sit outside `protected_router`.
- **No default admin credentials:** If `ADMIN_USERNAME` and `ADMIN_PASSWORD` are left blank, no account is created automatically. Always set strong credentials before first startup or create accounts interactively using:
  ```bash
  python -m app.manage_users create <username> --admin
  ```
- **Password hashing:** Passwords use Python stdlib `hashlib.scrypt` with random per-user salts (no weak hashes, no unnecessary native auth dependencies).
- **Session cookies & CSRF:** Sessions are stored in the database and transmitted via the `HttpOnly`, `SameSite=Lax` `reorder_session` cookie. State-changing requests require the `X-Requested-With` CSRF header and Origin validation.
- **Brute-force protection:** Login attempts are protected by an in-memory sliding-window per-IP and per-account rate limiter (`LOGIN_RATE_LIMIT_MAX_ATTEMPTS`, `LOGIN_RATE_LIMIT_WINDOW_SECONDS`).

### Network Exposure, TLS & Reverse Proxies
- **Do not expose Vite dev server:** Never expose `npm run dev -- --host` to untrusted networks or the public internet.
- **Terminate TLS at a reverse proxy:** If ReOrder is reachable outside a strictly isolated local network, put it behind a TLS-terminating reverse proxy (e.g., Caddy, Nginx, or Traefik) and set `COOKIE_SECURE=true`.
- **Configure `CORS_ORIGINS` strictly:** List only the exact origins allowed to access the API (avoid wildcards).
- **Proxy headers (`TRUST_PROXY_HEADERS` / `TRUSTED_PROXIES`):**
  - Keep `TRUST_PROXY_HEADERS=false` (the backend default) when clients connect directly to Uvicorn so `X-Forwarded-For` cannot be spoofed to bypass login rate limiting.
  - Enable `TRUST_PROXY_HEADERS=true` only when a trusted reverse proxy sits in front of the backend (this is enabled by default in [docker-compose.yml](docker-compose.yml) for the bundled Nginx service) and restrict `TRUSTED_PROXIES` to the proxy IP/CIDR ranges.

### Built-In Application Protections
- **HTTP security headers:** `SecurityHeadersMiddleware` in [backend/app/main.py](backend/app/main.py) sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and a strict Content Security Policy on all responses without buffering `/api/events` SSE streams.
- **SSRF protection:** Remote supplier feed fetches (`POST /api/xml/url`) validate URLs and block private, loopback, link-local, multicast, and reserved IP targets via `fetch_public_url_bytes` in [backend/app/security.py](backend/app/security.py).
- **Safe parsing & upload bounds:** XML feeds are parsed with `defusedxml` (DTD, entities, and external references forbidden). Uploaded stock files, feeds, and order documents enforce allowlisted extensions/MIME types, streaming byte caps, batch count caps, and PDF/XLSX/CSV row/depth/decompression-ratio limits.
- **Path containment & CSV injection safety:** File downloads and standalone static serving verify containment via `resolve_contained_path`. Exported CSV cells neutralize leading formula characters (`=`, `+`, `-`, `@`, etc.).
- **Hardened containers:** Both [backend/Dockerfile](backend/Dockerfile) and [frontend/Dockerfile](frontend/Dockerfile) use multi-stage builds and run as non-root users (`appuser` and `nginx-unprivileged`).

## Automated Security CI Gates

The repository runs automated security checks on every pull request, push to `main`, release tag (`v*.*.*`), and weekly cron schedule via [.github/workflows/security.yml](.github/workflows/security.yml) and [.github/workflows/release.yml](.github/workflows/release.yml):

| Check | Tool | Scope |
| --- | --- | --- |
| Backend dependency audit | `pip-audit` | `backend/requirements.txt`, `backend/requirements-postgres.txt`, `backend/requirements-dev.txt` |
| Frontend dependency audit | `npm audit --omit=dev --audit-level=high` | Production dependencies in `frontend/package-lock.json` |
| Python SAST | `bandit -r backend/app -ll` | Medium/high-severity static security issues in `backend/app/` |
| Secret scanning | `gitleaks` | Full git history and incoming pull requests |

Dependency updates are also monitored automatically via [.github/dependabot.yml](.github/dependabot.yml).

## Local Data Hygiene

Never commit private stock exports (`STOCKLEVELINFO.TXT`), supplier feeds (`*.xml`, `*.csv`), order documents, `.env` files, or `backend/data/`. Use the synthetic datasets under [examples/STOCKLEVELINFO.sample.txt](examples/STOCKLEVELINFO.sample.txt), [examples/supplier-feed.sample.xml](examples/supplier-feed.sample.xml), and [examples/distributor-stocklist.sample.csv](examples/distributor-stocklist.sample.csv) for testing, documentation, and issue reports.
