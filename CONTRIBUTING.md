# Contributing to ReOrder

Thanks for contributing to ReOrder! Every pull request is checked against our release goals:

1. **Easy, zero-prerequisite deployment** — Docker Compose (PostgreSQL or SQLite), standalone `SERVE_FRONTEND=true` archives, and the upcoming packaged desktop installer (`#102`).
2. **Standardized codebase** — official **Flowbite React** components/theming on the frontend and **minimal, Python stdlib-first** dependencies on the backend.
3. **Pipeline-enforced quality, security, doc parity, and prerequisite merge gates.**

Please review our [Code of Conduct](CODE_OF_CONDUCT.md) and [Security Policy](SECURITY.md) before opening issues or pull requests.

---

## Local Development Setup

### 1. Backend (Python 3.12+)

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
```

Optionally install PostgreSQL driver support only if developing against PostgreSQL:

```bash
.venv/bin/pip install -r requirements-postgres.txt
```

### 2. Frontend (Node.js 22+)

```bash
cd frontend
npm install
```

### 3. Sample Data

Never commit private `STOCKLEVELINFO.TXT`, `*.xml`, `*.csv`, `.env`, or `backend/data/` files. Use the 100% synthetic datasets in `examples/` to run and test ReOrder locally:

- [examples/STOCKLEVELINFO.sample.txt](examples/STOCKLEVELINFO.sample.txt)
- [examples/supplier-feed.sample.xml](examples/supplier-feed.sample.xml)
- [examples/distributor-stocklist.sample.csv](examples/distributor-stocklist.sample.csv)

See [docs/USAGE.md](docs/USAGE.md) for the step-by-step walkthrough.

---

## Branch & Pull Request Workflow

1. Create a branch from the latest `main` named `issue-<N>` (or `<type>/<short-slug>` for small maintenance PRs without an issue).
2. Keep changes focused on the assigned scope. Do not refactor unrelated code or leave unused files behind.
3. Follow the issue's **Acceptance Criteria** and **Required Test Cases**, keeping all tests isolated under `tmp_path` so `git status` stays clean after running tests.
4. Open a pull request against `main` using the PR template ([.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md)) with `Closes #<N>` in the body and concise titles (`feat: ... (#N)`, `fix: ... (#N)`, `docs: ... (#N)`).
5. Ensure all workflows pass: **CI**, **Security**, **Docker**, and **Installer** (`ci.yml`, `security.yml`, `docker.yml`, `installer.yml`).

### Branch Protection (`main`)

The `main` branch (`refs/heads/main`) is protected by an active GitHub repository ruleset enforced for **all actors, including repository admins** (`bypass_actors: []`):

- **No direct commits or pushes** — every change must land via a pull request targeting `main`.
- **No force pushes** — non-fast-forward updates to `main` are blocked.
- **No branch deletion** — deleting `main` is blocked.
- **Required status checks** — all 11 checks below must pass before a pull request can merge:
  - `Backend lint, format & tests (minimal deps)` ([.github/workflows/ci.yml](.github/workflows/ci.yml))
  - `Frontend lint, format, typecheck, test & build` ([.github/workflows/ci.yml](.github/workflows/ci.yml))
  - `Playwright E2E (SERVE_FRONTEND=true)` ([.github/workflows/ci.yml](.github/workflows/ci.yml))
  - `Prerequisite Merge Gate` ([.github/workflows/ci.yml](.github/workflows/ci.yml))
  - `Backend dependency audit (pip-audit)` ([.github/workflows/security.yml](.github/workflows/security.yml))
  - `Frontend dependency audit (npm audit)` ([.github/workflows/security.yml](.github/workflows/security.yml))
  - `Python SAST (bandit)` ([.github/workflows/security.yml](.github/workflows/security.yml))
  - `Secret scanning (gitleaks)` ([.github/workflows/security.yml](.github/workflows/security.yml))
  - `Build backend image` ([.github/workflows/docker.yml](.github/workflows/docker.yml))
  - `Build frontend image` ([.github/workflows/docker.yml](.github/workflows/docker.yml))
  - `Build & smoke-test Windows x64 installer` ([.github/workflows/installer.yml](.github/workflows/installer.yml))

> Note: Protection targets `refs/heads/main` only, so the rolling `main-latest` pre-release tag (`refs/tags/main-latest`) updated by [.github/workflows/installer.yml](.github/workflows/installer.yml) remains unaffected.

### Prerequisite Merge Gate

Multi-issue releases use an automated **Prerequisite Merge Gate** enforced in [.github/workflows/ci.yml](.github/workflows/ci.yml) by [.github/scripts/check_prerequisites.py](.github/scripts/check_prerequisites.py).

- Issues with upstream dependencies declare them under a `## Prerequisite Merge Gate` section:
  ```markdown
  ## Prerequisite Merge Gate
  - **Depends on:** #86, #87
  ```
- When a PR links an issue (via `Closes #<N>` / `Fixes #<N>`, `(#<N>)` in the PR title, or `issue-<N>` in the branch name), CI queries every issue listed under `- **Depends on:**`.
- The gate **fails** if any prerequisite issue is still open, preventing out-of-order merges.

---

## Engineering Standards

### Frontend Standard: Official Flowbite React + `amoledTheme.ts`

- Closely follow official **Flowbite React** documentation using `flowbite-react` components (`Table`, `Select`, `Textarea`, `TextInput`, `Checkbox`, `Radio`, `FileInput`, `Button`, `Modal`, `Drawer`, `Badge`, `Alert`, etc.).
- Centralize all light/dark/AMOLED theme overrides in [frontend/src/theme/amoledTheme.ts](frontend/src/theme/amoledTheme.ts) using `createTheme` and `CustomFlowbiteTheme` from `flowbite-react/types` rather than scattering ad-hoc color overrides across components.
- **Zero competing UI kits:** `@mui/*`, `@chakra-ui/*`, `antd`, `@headlessui/*`, and `@radix-ui/*` are banned.
- **CI enforcement:** [frontend/eslint.config.js](frontend/eslint.config.js) enforces `no-restricted-imports` and `no-restricted-syntax` rules flagging raw `<table>`, `<select>`, `<textarea>`, `<input>`, and `<button>` elements (rare semantic/ARIA exceptions require a justified inline disable comment). `jsx-a11y` and `react-hooks` rules also run with `--max-warnings 0`.

### Backend Standard: Python Stdlib-First & Minimal Dependencies

- Prefer Python standard library modules (`csv`, `hashlib`, `zipfile`, `xml.etree` only where never parsing untrusted XML—use `defusedxml` for untrusted XML, `sqlite3`/SQLAlchemy, `urllib`, `ipaddress`, `tempfile`, etc.) before considering any new package.
- Keep dependencies cleanly split across three files:
  - [backend/requirements.txt](backend/requirements.txt) — strict minimal runtime core (**8 packages only**).
  - [backend/requirements-postgres.txt](backend/requirements-postgres.txt) — optional `psycopg` driver for PostgreSQL deployments (excluded from SQLite/minimal CI installs).
  - [backend/requirements-dev.txt](backend/requirements-dev.txt) — development/test tooling only (`pytest`, `ruff`).
- **Core runtime dependencies rationale:**

| Package | Why It Is Needed |
| --- | --- |
| `fastapi` | Web API framework, request validation (Pydantic), and OpenAPI `/docs` generation. |
| `uvicorn[standard]` | Production ASGI server (including PyYAML/uvloop/httptools extras). |
| `python-multipart` | Streaming `multipart/form-data` parsing for stock, feed, and order document uploads. |
| `sqlalchemy` | Unified ORM & schema layer supporting both SQLite and PostgreSQL backends. |
| `defusedxml` | Hardened XML parser blocking DTD/XXE/entity-expansion attacks on supplier feeds and XLSX XML. |
| `rapidfuzz` | High-speed fuzzy string matching for supplier catalog alignment and description search. |
| `pypdf` | Stdlib-free pure-Python PDF text extraction for PO/Quote/SO/GRV document parsing. |
| `httpx` | Safe HTTP client with timeouts and redirect control for SSRF-guarded remote feed fetches. |

- **CI enforcement:** [backend/tests/test_dependency_policy.py](backend/tests/test_dependency_policy.py) AST-scans every module in `backend/app/` and verifies `backend/requirements.txt` contains **only** the approved allowlist (explicitly blocking `pandas`, `numpy`, `openpyxl`, `polars`, `requests`, `bcrypt`, `argon2-cffi`, and similar heavy/redundant packages). [.github/workflows/ci.yml](.github/workflows/ci.yml) also verifies `pandas`, `numpy`, `openpyxl`, and `psycopg` are absent from the minimal CI virtualenv.

### Documentation & `.env.example` Parity

[backend/tests/test_docs_parity.py](backend/tests/test_docs_parity.py) runs in CI and asserts:
- Every relative file link and screenshot path in `README.md`, `docs/USAGE.md`, `CONTRIBUTING.md`, and `SECURITY.md` resolves to a git-tracked file.
- Every environment variable read in `backend/app/` is documented in both `.env.example` and `README.md`.
- `.github/ISSUE_TEMPLATE/*.yml` parse cleanly as valid YAML matching GitHub's issue form schema, and `.github/PULL_REQUEST_TEMPLATE.md` contains the engineering/gate checklists.
- The synthetic sample files in `examples/` load cleanly through the authenticated API.

---

## Verification Commands

Run these checks locally before pushing (they mirror `.github/workflows/ci.yml` and `.github/workflows/security.yml`):

### Backend
```bash
# Lint & format
backend/.venv/bin/ruff check backend/
backend/.venv/bin/ruff format --check backend/

# Test suite (includes test_dependency_policy.py, test_docs_parity.py, test_docker_config.py, etc.)
backend/.venv/bin/pytest -v

# Optional security scans (if installed in your dev venv)
bandit -r backend/app -ll
pip-audit -r backend/requirements.txt
pip-audit -r backend/requirements-postgres.txt
pip-audit -r backend/requirements-dev.txt
```

### Frontend
```bash
cd frontend
npm run lint
npm run format:check
npm run typecheck
npm test
npm run build
npm audit --omit=dev --audit-level=high
```

### End-to-End (Playwright, `SERVE_FRONTEND=true`)
```bash
cd frontend
npm run build
npx playwright install chromium   # first run only
E2E_PYTHON=../backend/.venv/bin/python npm run test:e2e
```
The E2E runner ([frontend/e2e/run_e2e_server.py](frontend/e2e/run_e2e_server.py)) uses an isolated temporary database and synthetic data, so it never reads or modifies `backend/data/`.

---

## Issue Conventions

- Bug reports and feature requests use the structured templates under `.github/ISSUE_TEMPLATE/`.
- Label PRs and issues accurately; never include private supplier catalogs, real invoice PDFs, or credentials in issues, screenshots, or tests.
- Update [CHANGELOG.md](CHANGELOG.md) under `## [Unreleased]` for notable user-facing changes when appropriate.
