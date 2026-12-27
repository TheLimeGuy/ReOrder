## Summary
<!-- Briefly describe what this PR changes and why. -->

Closes #<ISSUE_NUMBER>

## Prerequisite Merge Gate
- [ ] All prerequisite issues listed under `## Prerequisite Merge Gate` / `- **Depends on:**` in the linked issue are **closed and merged to `main`** (or the issue has no prerequisites).

## Engineering Standards Checklist
- [ ] **Frontend (Flowbite React):** UI changes follow official `flowbite-react` documentation and `frontend/src/theme/amoledTheme.ts` with zero competing UI libraries and ESLint passing (`--max-warnings 0`).
- [ ] **Backend (Minimal Dependencies):** Backend changes stay Python stdlib-first, do not add unapproved packages to `backend/requirements.txt`, and pass `backend/tests/test_dependency_policy.py`.
- [ ] **Security & Privacy:** No private data (`STOCKLEVELINFO.TXT`, real `*.xml`/`*.csv`, order documents, `.env`, `backend/data/`) or secrets are committed; `bandit`, `pip-audit`, `npm audit`, and `gitleaks` are clean.
- [ ] **Docs & `.env.example` Parity:** Any new environment variables, routes, or user-facing behavior are documented in `.env.example`, `README.md`, and/or `docs/USAGE.md`, and `backend/tests/test_docs_parity.py` passes.

## Verification
<!-- Check what you ran and paste concise results. -->
- [ ] `ruff check backend/` & `ruff format --check backend/`
- [ ] `pytest -v` (backend)
- [ ] `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm test`, `npm run build` (frontend)
- [ ] `npm run test:e2e` (Playwright E2E, when UI/API flows change)
