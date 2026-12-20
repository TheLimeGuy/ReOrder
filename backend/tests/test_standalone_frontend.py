from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app


@pytest.fixture
def fake_dist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    dist_dir = tmp_path / "frontend" / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text(
        "<!doctype html><html><body><div id='root'>ReOrder SPA</div></body></html>",
        encoding="utf-8",
    )
    (assets_dir / "app.js").write_text("console.log('reorder');", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")
    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("FRONTEND_DIST_DIR", raising=False)
    return dist_dir


def test_spa_routes_return_404_when_serve_frontend_disabled(fake_dist: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERVE_FRONTEND", raising=False)
    with TestClient(app) as client:
        assert client.get("/").status_code == 404
        assert client.get("/login").status_code == 404
        health = client.get("/api/health")
    assert health.status_code == 200


def test_serve_frontend_true_serves_spa_assets_and_api_first(fake_dist: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVE_FRONTEND", "true")
    with TestClient(app) as client:
        root_res = client.get("/")
        assert root_res.status_code == 200
        assert "ReOrder SPA" in root_res.text

        login_res = client.get("/login")
        assert login_res.status_code == 200
        assert "ReOrder SPA" in login_res.text

        nested_res = client.get("/orders/42")
        assert nested_res.status_code == 200
        assert "ReOrder SPA" in nested_res.text

        asset_res = client.get("/assets/app.js")
        assert asset_res.status_code == 200
        assert "console.log('reorder');" in asset_res.text

        health_res = client.get("/api/health")
        assert health_res.status_code == 200
        assert health_res.json().get("status") == "ok"

        missing_api = client.get("/api/does-not-exist")
        assert missing_api.status_code == 404
        assert "ReOrder SPA" not in missing_api.text


def test_serve_frontend_blocks_path_traversal(fake_dist: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SERVE_FRONTEND", "true")
    with TestClient(app) as client:
        res = client.get("/../../secret.txt")
    assert "TOP_SECRET" not in res.text


def test_serve_frontend_returns_503_when_dist_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("FRONTEND_DIST_DIR", raising=False)
    monkeypatch.setenv("SERVE_FRONTEND", "true")
    with TestClient(app) as client:
        res = client.get("/")
    assert res.status_code == 503
