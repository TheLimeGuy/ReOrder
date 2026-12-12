from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.db import configure_database
from app.main import app


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_health_endpoint(tmp_path: Path) -> None:
    configure_database(f"sqlite:///{tmp_path / 'test.db'}", documents_dir=tmp_path / "documents")
    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_db_migration_uses_standard_boolean_default() -> None:
    db_src = (REPO_ROOT / "backend" / "app" / "db.py").read_text(encoding="utf-8")
    assert "BOOLEAN NOT NULL DEFAULT FALSE" in db_src
    assert "BOOLEAN NOT NULL DEFAULT 0" not in db_src


def test_dockerignore_excludes_local_data_and_secrets() -> None:
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in (
        "*.xml",
        "*.csv",
        "STOCKLEVELINFO.TXT",
        "Products",
        "backend/data/",
        "backend/app/device_state.json",
        ".venv/",
        "node_modules/",
        "dist/",
        ".git/",
    ):
        assert pattern in dockerignore, f"Missing {pattern!r} in .dockerignore"


def test_dockerfiles_and_nginx_meet_hardening_criteria() -> None:
    backend_df = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "AS builder" in backend_df
    assert "AS runtime" in backend_df
    assert "USER appuser" in backend_df
    assert "EXPOSE 8000" in backend_df
    assert "uvicorn" in backend_df

    frontend_df = (REPO_ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "AS builder" in frontend_df
    assert "nginxinc/nginx-unprivileged" in frontend_df
    assert "EXPOSE 8080" in frontend_df

    nginx_conf = (REPO_ROOT / "frontend" / "nginx.conf").read_text(encoding="utf-8")
    assert "try_files $uri $uri/ /index.html;" in nginx_conf
    assert "location /api/events" in nginx_conf
    assert "proxy_buffering off;" in nginx_conf
    assert "proxy_pass http://backend:8000;" in nginx_conf


def test_compose_defines_postgres_backend_frontend_and_volumes() -> None:
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for required in (
        "postgres:16-alpine",
        "pg_isready",
        "postgresql+psycopg://",
        "ADMIN_USERNAME",
        "ADMIN_PASSWORD",
        "COOKIE_SECURE",
        "CORS_ORIGINS",
        "/app/backend/data",
        "postgres_data",
        "backend_data",
    ):
        assert required in compose, f"Missing {required!r} in docker-compose.yml"
