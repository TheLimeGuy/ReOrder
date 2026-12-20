from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.db as db_module
import app.description_matcher as desc_matcher_module
import app.main as main_module
from app.auth import login_rate_limiter
from app.feedback import feedback_rate_limiter
from app.session_store import session_store
from app.supplier_connectors import connector_manager
from tests.auth_helpers import make_authenticated_client


@pytest.fixture(autouse=True)
def _isolated_auth_and_db_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    monkeypatch.delenv("TRUSTED_PROXIES", raising=False)
    monkeypatch.delenv("GITHUB_FEEDBACK_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_FEEDBACK_REPO", raising=False)
    login_rate_limiter.reset()
    feedback_rate_limiter.reset()
    overrides_path = tmp_path / "conftest_dictionary_overrides.json"
    monkeypatch.setattr(desc_matcher_module, "DICTIONARY_OVERRIDES_PATH", overrides_path)
    monkeypatch.setattr(main_module, "DICTIONARY_OVERRIDES_PATH", overrides_path)
    db_module.configure_database(
        f"sqlite:///{tmp_path / 'conftest_reorder.db'}",
        documents_dir=tmp_path / "conftest_documents",
    )
    orig_state_path = session_store.state_path
    orig_epoch = session_store.dataset_epoch
    orig_reason = session_store.last_reset_reason
    orig_devices = dict(session_store.devices)
    orig_bytes = session_store.active_stock_bytes
    orig_name = session_store.active_stock_filename
    session_store.state_path = tmp_path / "conftest_device_state.json"
    session_store.dataset_epoch = 1
    session_store.last_reset_reason = None
    session_store.devices.clear()
    session_store.active_stock_bytes = None
    session_store.active_stock_filename = None
    connector_manager.reset()
    main_module._default_analyze_cache.clear()
    desc_matcher_module.invalidate_supplier_index_cache()
    yield
    connector_manager.reset()
    main_module._default_analyze_cache.clear()
    desc_matcher_module.invalidate_supplier_index_cache()
    session_store.state_path = orig_state_path
    session_store.dataset_epoch = orig_epoch
    session_store.last_reset_reason = orig_reason
    session_store.devices = orig_devices
    session_store.active_stock_bytes = orig_bytes
    session_store.active_stock_filename = orig_name
    login_rate_limiter.reset()
    feedback_rate_limiter.reset()


@pytest.fixture
def auth_client() -> TestClient:
    return make_authenticated_client()
