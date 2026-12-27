from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.db as db_module
import app.main as main_module
import app.session_store as session_store_module
from app.db import configure_database
from app.main import app
from app.session_store import DeviceSessionStore, session_store
from app.xml_feeds import XmlFeedRegistry, xml_registry
from tests.auth_helpers import make_authenticated_client

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_health_endpoint(tmp_path: Path) -> None:
    configure_database(f"sqlite:///{tmp_path / 'test.db'}", documents_dir=tmp_path / "documents")
    with TestClient(app) as client:
        resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_db_migration_uses_standard_boolean_default() -> None:
    db_src = (REPO_ROOT / "backend" / "app" / "db.py").read_text(encoding="utf-8")
    assert "BOOLEAN NOT NULL DEFAULT FALSE" in db_src
    assert "BOOLEAN NOT NULL DEFAULT 0" not in db_src


def test_data_paths_reside_under_backend_data_volume() -> None:
    expected_data_dir = db_module.PROJECT_ROOT / "backend" / "data"
    assert db_module.DEFAULT_DATA_DIR == expected_data_dir
    assert main_module.DEFAULT_FEEDS_DIR == expected_data_dir / "feeds"
    assert main_module.FEEDS_DIR == expected_data_dir / "feeds"
    assert session_store_module.DEFAULT_STATE_PATH == expected_data_dir / "device_state.json"
    main_src = (REPO_ROOT / "backend" / "app" / "main.py").read_text(encoding="utf-8")
    assert "xml_registry.sync_local_directory(PROJECT_ROOT)" not in main_src
    assert "directory=PROJECT_ROOT" not in main_src


def test_dockerignore_excludes_local_data_and_secrets() -> None:
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in (
        "*.xml",
        "*.csv",
        "STOCKLEVELINFO.TXT",
        "Products",
        "backend/data/",
        "backend/app/device_state.json",
        "**/.venv/",
        "**/__pycache__/",
        "**/*.py[cod]",
        "**/.pytest_cache/",
        "**/node_modules/",
        "**/dist/",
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
    assert "chunked_transfer_encoding off" not in nginx_conf
    assert 'add_header X-Content-Type-Options "nosniff" always;' in nginx_conf
    assert 'add_header X-Frame-Options "DENY" always;' in nginx_conf
    assert 'add_header Referrer-Policy "no-referrer" always;' in nginx_conf
    assert f'add_header Content-Security-Policy "{main_module._CSP_POLICY}" always;' in nginx_conf


def test_compose_defines_postgres_backend_frontend_and_volumes() -> None:
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for required in (
        "postgres:16-alpine",
        "pg_isready",
        "postgresql+psycopg://",
        "ADMIN_USERNAME: ${ADMIN_USERNAME:-}",
        "ADMIN_PASSWORD: ${ADMIN_PASSWORD:-}",
        "COOKIE_SECURE",
        "CORS_ORIGINS",
        "TRUST_PROXY_HEADERS: ${TRUST_PROXY_HEADERS:-true}",
        "TRUSTED_PROXIES",
        "/app/backend/data",
        "postgres_data",
        "backend_data",
    ):
        assert required in compose, f"Missing {required!r} in docker-compose.yml"
    assert ":-admin" not in compose
    assert ":-changeme" not in compose

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for line in env_example.splitlines():
        stripped = line.strip()
        if stripped.startswith("ADMIN_USERNAME=") or stripped.startswith("ADMIN_PASSWORD="):
            assert stripped.split("=", 1)[1] == "", f"Unexpected default in .env.example: {line!r}"


def test_device_state_and_uploaded_stock_persist_across_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    state_path = data_dir / "device_state.json"
    feeds_dir = data_dir / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", tmp_path / "MISSING_STOCK.TXT")
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)

    orig_feeds = dict(xml_registry._feeds)
    orig_path = session_store.state_path
    orig_epoch = session_store.dataset_epoch
    orig_reason = session_store.last_reset_reason
    orig_devices = dict(session_store.devices)
    orig_bytes = session_store.active_stock_bytes
    orig_name = session_store.active_stock_filename

    try:
        xml_registry._feeds.clear()
        session_store.state_path = state_path
        session_store.dataset_epoch = 1
        session_store.last_reset_reason = None
        session_store.devices.clear()
        session_store.clear_active_stock()

        client = make_authenticated_client()
        # Fresh container with no STOCKLEVELINFO.TXT returns 404
        assert client.get("/api/default?include_xml=false").status_code == 404

        csv_bytes = (
            '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","MARGIN","IN STOCK","COST","SUPPLIER"\n'
            '"PERSIST-1","PERSISTED ITEM","CAT1",5,5,20.0,1,50.0,"SUP A"\n'
        ).encode("cp1252")
        up_res = client.post(
            "/api/analyze?include_xml=false",
            files={"file": ("STOCKLEVELINFO.TXT", csv_bytes, "text/plain")},
        )
        assert up_res.status_code == 200
        epoch_after_upload = up_res.json()["datasetEpoch"]

        sess_res = client.get("/api/session")
        dev_id = sess_res.json()["deviceId"]
        put_res = client.put(
            "/api/session/position",
            json={"entryKey": "PERSIST-1", "itemNo": "PERSIST-1", "epoch": epoch_after_upload},
        )
        assert put_res.json()["saved"] is True

        # Upload a feed and ensure it lands in feeds_dir
        xml_bytes = (
            b"<Pinnacle><PTH_XaltPL_Feed_SPMRH001>"
            b"<StockCode>P1</StockCode><ProdName>Persisted Feed Item</ProdName>"
            b"</PTH_XaltPL_Feed_SPMRH001></Pinnacle>"
        )
        xml_res = client.post(
            "/api/xml/upload",
            files={"files": ("pinnacle.xml", xml_bytes, "application/xml")},
        )
        assert xml_res.status_code == 200
        assert (feeds_dir / "pinnacle.xml").exists()
        epoch_after_xml = xml_res.json()["datasetEpoch"]

        put_res2 = client.put(
            "/api/session/position",
            json={"entryKey": "PERSIST-1", "itemNo": "PERSIST-1", "epoch": epoch_after_xml},
        )
        assert put_res2.json()["saved"] is True

        # Simulate container restart: reload DeviceSessionStore & XmlFeedRegistry from disk
        reloaded_store = DeviceSessionStore(state_path=state_path)
        assert reloaded_store.dataset_epoch == epoch_after_xml
        assert reloaded_store.active_stock_filename == "STOCKLEVELINFO.TXT"
        assert reloaded_store.active_stock_bytes == csv_bytes
        pos = reloaded_store.get_device_position(dev_id)
        assert pos is not None
        assert pos["entryKey"] == "PERSIST-1"

        # Rebind live singleton to reloaded values and verify /api/default serves without DEFAULT_STOCK_FILE
        session_store.dataset_epoch = reloaded_store.dataset_epoch
        session_store.last_reset_reason = reloaded_store.last_reset_reason
        session_store.devices = dict(reloaded_store.devices)
        session_store.active_stock_bytes = reloaded_store.active_stock_bytes
        session_store.active_stock_filename = reloaded_store.active_stock_filename
        xml_registry._feeds.clear()

        def_res = client.get("/api/default")
        assert def_res.status_code == 200
        body = def_res.json()
        assert body["datasetEpoch"] == epoch_after_xml
        assert body["activeStockName"] == "STOCKLEVELINFO.TXT"
        assert body["items"][0]["itemNo"] == "PERSIST-1"
        assert [f["feedId"] for f in body["loadedFeeds"]] == ["local:pinnacle.xml"]

        # Deleting the local feed removes it from feeds_dir so it stays deleted on reload
        del_res = client.delete("/api/xml/local:pinnacle.xml")
        assert del_res.status_code == 200
        assert not (feeds_dir / "pinnacle.xml").exists()
        fresh_registry = XmlFeedRegistry()
        assert fresh_registry.sync_local_directory(feeds_dir) == []
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)
        session_store.state_path = orig_path
        session_store.dataset_epoch = orig_epoch
        session_store.last_reset_reason = orig_reason
        session_store.devices = orig_devices
        session_store.active_stock_bytes = orig_bytes
        session_store.active_stock_filename = orig_name
