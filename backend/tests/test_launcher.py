from __future__ import annotations

import http.client
import json
import os
import secrets
import socket
import sqlite3
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from sqlalchemy import select

import app.db as db_module
import app.launcher as launcher_module
from app.auth import verify_password
from app.models import User


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_launcher_defaults_and_uvicorn_config(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("SERVE_FRONTEND", "CORS_ORIGINS", "COOKIE_SECURE", "REORDER_HOST", "REORDER_PORT"):
        monkeypatch.delenv(key, raising=False)

    parser = launcher_module.build_parser()
    args = parser.parse_args([])
    assert args.host == "127.0.0.1"
    assert launcher_module.parse_port(args.port) == 8000

    launcher_module.configure_environment("127.0.0.1", 8123)
    assert os.environ["SERVE_FRONTEND"] == "true"
    assert os.environ["COOKIE_SECURE"] == "false"
    assert os.environ["CORS_ORIGINS"] == "http://127.0.0.1:8123,http://localhost:8123"

    cfg = launcher_module.build_uvicorn_config(FastAPI(), "127.0.0.1", 8123)
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 8123
    assert cfg.timeout_graceful_shutdown == 1
    assert cfg.reload is False
    assert cfg.log_config is None


@pytest.mark.parametrize("bad_port", ["0", "-5", "65536", "not-a-port"])
def test_parse_port_rejects_invalid_values(bad_port: str) -> None:
    with pytest.raises(ValueError):
        launcher_module.parse_port(bad_port)


def test_configure_logging_writes_rotating_log(tmp_path: Path) -> None:
    logs_dir = tmp_path / "Jane Doe" / "logs"
    log_path = launcher_module.configure_logging(logs_dir)
    assert log_path == logs_dir / "reorder.log"
    launcher_module.logger.info("launcher log smoke message")
    for handler in launcher_module.logger.handlers:
        handler.flush()
    assert "launcher log smoke message" in log_path.read_text(encoding="utf-8")


def test_first_run_admin_bootstrap_no_defaults_and_scrypt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_module.configure_database(f"sqlite:///{tmp_path / 'auth.db'}", documents_dir=tmp_path / "docs")
    monkeypatch.delenv("ADMIN_USERNAME", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    # Headless without env vars creates zero accounts (never hardcoded defaults)
    assert launcher_module.ensure_first_run_admin(headless=True) is False
    with db_module.SessionLocal() as db:
        assert list(db.scalars(select(User)).all()) == []

    # Interactive mismatch rejected
    pw_values = iter(["first-pass", "mismatch-pass"])
    with pytest.raises(ValueError, match="do not match"):
        launcher_module.ensure_first_run_admin(
            headless=False,
            input_fn=lambda _prompt: "admin1",
            getpass_fn=lambda _prompt: next(pw_values),
        )

    # Env bootstrap creates scrypt-hashed admin with zero plaintext stored
    secret_pw = secrets.token_urlsafe(16)
    monkeypatch.setenv("ADMIN_USERNAME", "bootadmin")
    monkeypatch.setenv("ADMIN_PASSWORD", secret_pw)
    assert launcher_module.ensure_first_run_admin(headless=True) is True

    with db_module.SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == "bootadmin"))
        assert user is not None
        assert user.is_admin is True
        assert user.password_hash.startswith("scrypt$")
        assert secret_pw not in user.password_hash
        assert verify_password(secret_pw, user.password_hash) is True

    raw_db = (tmp_path / "auth.db").read_bytes()
    assert secret_pw.encode("utf-8") not in raw_db


def test_single_instance_guard_prevents_duplicate_launch(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    first = launcher_module.SingleInstanceGuard(data_dir)
    second = launcher_module.SingleInstanceGuard(data_dir)
    assert first.acquire() is True
    try:
        assert second.acquire() is False
    finally:
        first.release()
    assert second.acquire() is True
    second.release()


def test_port_collision_handles_existing_reorder_and_foreign_service(tmp_path: Path) -> None:
    # 1. Existing ReOrder instance responds healthy -> returns 0 and opens existing URL
    data_dir = tmp_path / "existing"
    with (
        patch.object(launcher_module, "is_port_listening", return_value=True),
        patch.object(launcher_module, "check_existing_health", return_value=True),
        patch.object(launcher_module.webbrowser, "open") as mock_open,
    ):
        rc = launcher_module.run_server("127.0.0.1", 8999, headless=False, open_browser=True, data_dir=str(data_dir))
    assert rc == 0
    mock_open.assert_called_once_with("http://127.0.0.1:8999/")

    # 2. Unrelated service occupies port -> returns 1 cleanly instead of raising OSError
    data_dir2 = tmp_path / "foreign"
    with (
        patch.object(launcher_module, "is_port_listening", return_value=True),
        patch.object(launcher_module, "check_existing_health", return_value=False),
    ):
        rc2 = launcher_module.run_server("127.0.0.1", 8998, headless=True, open_browser=False, data_dir=str(data_dir2))
    assert rc2 == 1


def test_graceful_shutdown_closes_active_sse_within_3s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "Jane Doe" / "ReOrder Data"
    stop_event = threading.Event()
    port = _pick_free_port()
    admin_user = "sseadmin"
    admin_pass = secrets.token_urlsafe(16)

    db_module.configure_database(
        f"sqlite:///{(data_dir / 'reorder.db').as_posix()}",
        documents_dir=data_dir / "documents",
    )
    monkeypatch.setenv("ADMIN_USERNAME", admin_user)
    monkeypatch.setenv("ADMIN_PASSWORD", admin_pass)
    monkeypatch.setenv("REORDER_DATA_DIR", str(data_dir))
    monkeypatch.setenv("SERVE_FRONTEND", "true")
    monkeypatch.setenv("CORS_ORIGINS", launcher_module.build_local_cors_origins(port))

    result_box: list[int] = []
    server_thread = threading.Thread(
        target=lambda: result_box.append(
            launcher_module.run_server(
                "127.0.0.1",
                port,
                headless=True,
                open_browser=False,
                data_dir=str(data_dir),
                stop_event=stop_event,
            )
        ),
        daemon=True,
    )
    server_thread.start()

    try:
        assert launcher_module.wait_for_health("127.0.0.1", port, timeout=10.0) is True

        # Login to receive HttpOnly session cookie
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)
        conn.request(
            "POST",
            "/api/auth/login",
            body=json.dumps({"username": admin_user, "password": admin_pass}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Requested-With": "ReOrder"},
        )
        login_resp = conn.getresponse()
        login_resp.read()
        set_cookies = [v for k, v in login_resp.getheaders() if k.lower() == "set-cookie"]
        conn.close()
        assert login_resp.status == 200
        session_hdr = next(c for c in set_cookies if "reorder_session=" in c)
        assert "httponly" in session_hdr.lower()
        cookie_val = session_hdr.split(";", 1)[0]

        # Open active SSE stream
        connected = threading.Event()
        sse_closed = threading.Event()

        def _read_sse() -> None:
            sse_conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
            try:
                sse_conn.request("GET", "/api/events", headers={"Cookie": cookie_val})
                resp = sse_conn.getresponse()
                while True:
                    line = resp.readline()
                    if not line:
                        break
                    if b"event: connected" in line:
                        connected.set()
            except OSError:
                pass
            finally:
                sse_conn.close()
                sse_closed.set()

        sse_thread = threading.Thread(target=_read_sse, daemon=True)
        sse_thread.start()
        assert connected.wait(timeout=5.0) is True

        # Trigger graceful stop with SSE stream still open
        t0 = time.monotonic()
        stop_event.set()
        server_thread.join(timeout=3.0)
        elapsed = time.monotonic() - t0

        assert not server_thread.is_alive(), "Launcher server hung on active SSE connection"
        assert elapsed <= 3.0, f"Shutdown took too long: {elapsed:.2f}s"
        assert result_box == [0]
        assert sse_closed.wait(timeout=2.0) is True

        # Confirm SQLite WAL mode and no plaintext password in logs
        sq = sqlite3.connect(str(data_dir / "reorder.db"))
        try:
            mode = sq.execute("PRAGMA journal_mode;").fetchone()[0]
        finally:
            sq.close()
        assert str(mode).lower() == "wal"
        log_text = (data_dir / "logs" / "reorder.log").read_text(encoding="utf-8")
        assert admin_pass not in log_text
    finally:
        stop_event.set()
        server_thread.join(timeout=3.0)
