# Changelog

All notable changes to ReOrder are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Security scanning CI workflow (`.github/workflows/security.yml`) running `pip-audit`, `npm audit`, `bandit`, and `gitleaks` on PRs, pushes to `main`, and a weekly schedule.
- Automated Docker image build and GHCR publish workflow (`.github/workflows/docker.yml`) on PRs and pushes to `main`.
- Tagged release CD pipeline (`.github/workflows/release.yml`) on `v*.*.*` tags to publish multi-arch (`linux/amd64`, `linux/arm64`) GHCR images, standalone `.tar.gz`/`.zip` archives, `SHA256SUMS.txt`, and GitHub Releases.
- Standalone production mode (`SERVE_FRONTEND=true`) in FastAPI/Uvicorn to serve the prebuilt `frontend/dist` SPA and `/api/*` from a single process.
