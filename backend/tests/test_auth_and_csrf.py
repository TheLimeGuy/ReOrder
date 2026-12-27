from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.requests import Request

import app.db as db_module
import app.main as main_module
from app import manage_users
from app.auth import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    create_user,
    ensure_initial_admin,
    extract_client_ip,
    hash_password,
    is_allowed_origin,
    login_rate_limiter,
    verify_password,
)
from app.main import app
from app.models import AuthSession, User
from tests.auth_helpers import ensure_test_user, make_authenticated_client
from tests.pdf_helpers import MINIMAL_PDF_BYTES

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sample_cart_item(sku: str = "AUTH-1", qty: int = 5, rec_qty: int = 2) -> dict:
    return {
        "itemNo": sku,
        "sku": sku,
        "sourceItemNo": None,
        "isAlternative": False,
        "groupId": None,
        "description": f"Auth Test Item {sku}",
        "supplierRaw": "Syntech",
        "cat": "NET",
        "unitPrice": 100.0,
        "inStock": 0.0,
        "averageSales": float(rec_qty),
        "monthlySales": [rec_qty, rec_qty],
        "outlierIndices": [],
        "margin": 20.0,
        "lastPurchased": "",
        "lastSold": "",
        "imageUrl": None,
        "orderedQty": qty,
        "calculatedRecommendedQty": rec_qty,
    }


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/auth/me"),
        ("GET", "/api/events"),
        ("GET", "/api/session"),
        ("PUT", "/api/session/position"),
        ("GET", "/api/dictionary"),
        ("PUT", "/api/dictionary"),
        ("POST", "/api/grouping/never-group"),
        ("POST", "/api/grouping/always-group"),
        ("GET", "/api/default"),
        ("POST", "/api/analyze"),
        ("POST", "/api/export"),
        ("GET", "/api/xml/status"),
        ("GET", "/api/xml/search"),
        ("POST", "/api/xml/upload"),
        ("POST", "/api/xml/url"),
        ("DELETE", "/api/xml/local:missing.xml"),
        ("GET", "/api/cart"),
        ("POST", "/api/cart/items"),
        ("POST", "/api/cart/undo"),
        ("PATCH", "/api/cart/items/1"),
        ("DELETE", "/api/cart/items/1"),
        ("POST", "/api/cart/clear"),
        ("GET", "/api/cart/export-all-po"),
        ("GET", "/api/cart/export-stock-import"),
        ("GET", "/api/cart/export-stock-import/syntech"),
        ("POST", "/api/cart/checkout/syntech"),
        ("POST", "/api/cart/add-to-order/syntech/1"),
        ("GET", "/api/stock-import/defaults"),
        ("PUT", "/api/stock-import/defaults"),
        ("GET", "/api/orders"),
        ("GET", "/api/orders/aggregate/all"),
        ("GET", "/api/orders/aggregate/supplier/syntech"),
        ("GET", "/api/orders/export-all-po"),
        ("GET", "/api/orders/1"),
        ("GET", "/api/orders/1/export-po"),
        ("GET", "/api/orders/1/export-stock-import"),
        ("POST", "/api/orders/extract-po-number"),
        ("POST", "/api/orders/1/documents/parse-preview"),
        ("POST", "/api/orders/1/documents"),
        ("GET", "/api/orders/1/documents/1"),
        ("POST", "/api/orders/1/cancel"),
        ("DELETE", "/api/orders/1"),
        ("POST", "/api/orders/1/resolve"),
        ("POST", "/api/orders/1/discrepancies/acknowledge"),
        ("POST", "/api/orders/1/discrepancies/escalate"),
        ("POST", "/api/orders/1/documents/rescan"),
        ("POST", "/api/orders/1/readd-to-cart"),
    ],
)
def test_unauthenticated_api_endpoints_return_401(method: str, path: str) -> None:
    client = TestClient(app)
    res = client.request(method, path)
    assert res.status_code == 401, f"{method} {path} returned {res.status_code}"


def test_public_routes_and_seam_remain_reachable_without_auth() -> None:
    client = TestClient(app)

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}

    public_seam = client.get("/api/public/status")
    assert public_seam.status_code == 200
    assert public_seam.json()["scope"] == "public"

    ensure_test_user("alice", "s3cr3t-password!")
    login_res = client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "s3cr3t-password!"},
    )
    assert login_res.status_code == 200
    assert login_res.json()["username"] == "alice"


def test_login_session_logout_and_stdlib_scrypt_kdf(monkeypatch: pytest.MonkeyPatch) -> None:
    req_txt = (REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").lower()
    for banned in ("argon2", "bcrypt", "passlib"):
        assert banned not in req_txt

    pw = "CorrectHorseBatteryStaple!"
    h1 = hash_password(pw)
    h2 = hash_password(pw)
    assert h1.startswith("scrypt$")
    assert h2.startswith("scrypt$")
    assert h1 != h2
    assert pw not in h1
    assert verify_password(pw, h1) is True
    assert verify_password("wrong-password", h1) is False

    ensure_test_user("operator1", pw, is_admin=False)
    with db_module.SessionLocal() as db:
        row = db.scalar(select(User).where(User.username == "operator1"))
        assert row is not None
        assert row.password_hash.startswith("scrypt$")
        assert row.password_hash != pw

    client = TestClient(app)
    login_res = client.post(
        "/api/auth/login",
        json={"username": "operator1", "password": pw},
    )
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["username"] == "operator1"
    assert body["isAdmin"] is False
    assert "password_hash" not in body

    set_cookie = login_res.headers.get("set-cookie", "")
    assert SESSION_COOKIE_NAME in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()

    raw_cookie = client.cookies.get(SESSION_COOKIE_NAME)
    assert raw_cookie
    expected_token_hash = hashlib.sha256(raw_cookie.encode("utf-8")).hexdigest()
    with db_module.SessionLocal() as db:
        sess_row = db.scalar(select(AuthSession).where(AuthSession.token_hash == expected_token_hash))
        assert sess_row is not None
        assert sess_row.token_hash != raw_cookie
        assert sess_row.revoked_at is None

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["username"] == "operator1"

    # COOKIE_SECURE=true sets Secure flag on session cookie
    monkeypatch.setenv("COOKIE_SECURE", "true")
    secure_client = TestClient(app)
    sec_login = secure_client.post(
        "/api/auth/login",
        json={"username": "operator1", "password": pw},
    )
    assert sec_login.status_code == 200
    assert "secure" in sec_login.headers.get("set-cookie", "").lower()
    monkeypatch.delenv("COOKIE_SECURE", raising=False)

    # Logout requires CSRF header, revokes session, and clears cookie
    bad_logout = client.post("/api/auth/logout")
    assert bad_logout.status_code == 403

    logout_res = client.post(
        "/api/auth/logout",
        headers={CSRF_HEADER_NAME: "XMLHttpRequest"},
    )
    assert logout_res.status_code == 200
    assert logout_res.json() == {"ok": True}

    # Even if a client replays the revoked raw session cookie, server rejects with 401
    replay_client = TestClient(app)
    replay_client.cookies.set(SESSION_COOKIE_NAME, raw_cookie)
    assert replay_client.get("/api/auth/me").status_code == 401
    assert replay_client.get("/api/cart").status_code == 401
    assert replay_client.get("/api/events").status_code == 401

    # Expired session cookie also returns 401
    exp_client = make_authenticated_client("expuser", "ExpirePass123!")
    exp_token = exp_client.cookies.get(SESSION_COOKIE_NAME)
    assert exp_token
    exp_hash = hashlib.sha256(exp_token.encode("utf-8")).hexdigest()
    with db_module.SessionLocal() as db:
        s = db.scalar(select(AuthSession).where(AuthSession.token_hash == exp_hash))
        assert s is not None
        s.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    assert exp_client.get("/api/auth/me").status_code == 401


def test_bootstrap_and_cli_user_management(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    # Starting without ADMIN_USERNAME / ADMIN_PASSWORD creates NO default account
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
    with db_module.SessionLocal() as db:
        assert db.scalars(select(User)).all() == []

    # Setting only ADMIN_USERNAME without password creates nothing
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    assert ensure_initial_admin() is None
    with db_module.SessionLocal() as db:
        assert db.scalars(select(User)).all() == []

    # Setting both ADMIN_USERNAME and ADMIN_PASSWORD bootstraps idempotently
    monkeypatch.setenv("ADMIN_USERNAME", "bootstrap_admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "InitPass!987")
    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            json={"username": "bootstrap_admin", "password": "InitPass!987"},
        )
        assert login.status_code == 200
        assert login.json()["isAdmin"] is True

    # Calling ensure_initial_admin again is idempotent and does not duplicate
    second = ensure_initial_admin()
    assert second is not None
    assert second.username == "bootstrap_admin"

    # CLI create / duplicate / list / rotate / disable / enable
    assert manage_users.main(["create", "staff_cli", "--password", "StaffPass1!"]) == 0
    assert manage_users.main(["create", "staff_cli", "--password", "StaffPass1!"]) == 1

    assert manage_users.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "bootstrap_admin" in out
    assert "staff_cli" in out
    assert "scrypt$" not in out
    assert "StaffPass1!" not in out

    # Log in as staff_cli, then rotate password -> active session must be revoked
    staff_client = TestClient(app)
    assert (
        staff_client.post(
            "/api/auth/login",
            json={"username": "staff_cli", "password": "StaffPass1!"},
        ).status_code
        == 200
    )
    assert staff_client.get("/api/auth/me").status_code == 200

    assert manage_users.main(["rotate", "staff_cli", "--password", "RotatedPass2!"]) == 0
    assert staff_client.get("/api/auth/me").status_code == 401
    assert (
        staff_client.post(
            "/api/auth/login",
            json={"username": "staff_cli", "password": "StaffPass1!"},
        ).status_code
        == 401
    )
    assert (
        staff_client.post(
            "/api/auth/login",
            json={"username": "staff_cli", "password": "RotatedPass2!"},
        ).status_code
        == 200
    )

    # Disabling user immediately revokes session and blocks login until re-enabled
    assert manage_users.main(["disable", "staff_cli"]) == 0
    assert staff_client.get("/api/auth/me").status_code == 401
    assert (
        staff_client.post(
            "/api/auth/login",
            json={"username": "staff_cli", "password": "RotatedPass2!"},
        ).status_code
        == 401
    )

    assert manage_users.main(["enable", "staff_cli"]) == 0
    assert (
        staff_client.post(
            "/api/auth/login",
            json={"username": "staff_cli", "password": "RotatedPass2!"},
        ).status_code
        == 200
    )

    # Programmatic create_user creates user directly
    with db_module.SessionLocal() as db:
        u = create_user(db, "desktop_user", "DesktopPass!9", is_admin=True)
        assert u.username == "desktop_user"
        assert u.is_admin is True


def test_login_brute_force_rate_limiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300")
    login_rate_limiter.reset()

    ensure_test_user("ratelimited", "ValidPass!123")
    client = TestClient(app)

    for _ in range(5):
        res = client.post(
            "/api/auth/login",
            json={"username": "ratelimited", "password": "wrong-password"},
        )
        assert res.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        json={"username": "ratelimited", "password": "ValidPass!123"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) >= 1

    # Subsequent attempt for a different user from the same IP is also blocked
    other_blocked = client.post(
        "/api/auth/login",
        json={"username": "someone_else", "password": "x"},
    )
    assert other_blocked.status_code == 429


def _make_request(
    client_host: str,
    *,
    headers: dict[str, str] | None = None,
    scheme: str = "http",
    host: str = "reorder.lan",
) -> Request:
    raw_headers = [(b"host", host.encode("latin-1"))]
    if headers:
        for k, v in headers.items():
            raw_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": scheme,
        "path": "/api/auth/login",
        "raw_path": b"/api/auth/login",
        "query_string": b"",
        "headers": raw_headers,
        "client": (client_host, 54321),
        "server": (host, 443 if scheme == "https" else 80),
    }
    return Request(scope)


def test_untrusted_proxy_headers_cannot_bypass_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300")
    login_rate_limiter.reset()

    ensure_test_user("lan_target", "ValidPass!123")
    lan_client = TestClient(app, client=("192.168.1.50", 54321))

    # By default (TRUST_PROXY_HEADERS unset/false), spoofed X-Real-IP from a LAN peer is ignored
    for idx in range(5):
        res = lan_client.post(
            "/api/auth/login",
            json={"username": f"spray_user_{idx}", "password": "wrong-password"},
            headers={"X-Real-IP": f"203.0.113.{idx + 1}"},
        )
        assert res.status_code == 401

    blocked = lan_client.post(
        "/api/auth/login",
        json={"username": "lan_target", "password": "ValidPass!123"},
        headers={"X-Real-IP": "203.0.113.99"},
    )
    assert blocked.status_code == 429

    # Even when TRUST_PROXY_HEADERS=true, an unlisted peer cannot spoof X-Real-IP
    login_rate_limiter.reset()
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.1")
    for idx in range(5):
        res = lan_client.post(
            "/api/auth/login",
            json={"username": f"spray2_{idx}", "password": "wrong-password"},
            headers={"X-Real-IP": f"198.51.100.{idx + 1}"},
        )
        assert res.status_code == 401
    blocked_unlisted = lan_client.post(
        "/api/auth/login",
        json={"username": "lan_target", "password": "ValidPass!123"},
        headers={"X-Real-IP": "198.51.100.99"},
    )
    assert blocked_unlisted.status_code == 429


def test_trusted_proxy_ip_validation_and_rfc1918_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Default (TRUST_PROXY_HEADERS unset): never trust X-Real-IP from loopback or private peers
    for peer in ("127.0.0.1", "::1", "10.0.0.5", "172.16.0.1", "192.168.1.10"):
        req = _make_request(peer, headers={"X-Real-IP": "203.0.113.10"})
        assert extract_client_ip(req) == peer

    # With TRUST_PROXY_HEADERS=true and default RFC1918+loopback TRUSTED_PROXIES:
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")

    # Public IPv4 addresses outside 172.16.0.0/12 MUST NOT be treated as trusted proxies
    for public_peer in ("172.15.0.1", "172.32.0.1", "172.217.1.1", "198.51.100.5"):
        req = _make_request(public_peer, headers={"X-Real-IP": "203.0.113.10"})
        assert extract_client_ip(req) == public_peer

    # Valid trusted peers honor valid IPv4/IPv6 X-Real-IP (canonicalized)
    for trusted_peer in ("127.0.0.1", "::1", "10.0.0.2", "172.16.0.1", "172.31.255.254", "192.168.1.2"):
        req_v4 = _make_request(trusted_peer, headers={"X-Real-IP": "203.0.113.10"})
        assert extract_client_ip(req_v4) == "203.0.113.10"
        req_v6 = _make_request(trusted_peer, headers={"X-Real-IP": "2001:0db8::1"})
        assert extract_client_ip(req_v6) == "2001:db8::1"

    # Malformed or scoped X-Real-IP values fall back to socket peer
    for bad_ip in ("not-an-ip", "203.0.113.10, 1.2.3.4", "203.0.113.10:8080", "fe80::1%eth0"):
        req = _make_request("172.18.0.5", headers={"X-Real-IP": bad_ip})
        assert extract_client_ip(req) == "172.18.0.5"

    # Trusted proxy can forward separate real client IPs for rate limiting
    monkeypatch.setenv("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", "5")
    monkeypatch.setenv("LOGIN_RATE_LIMIT_WINDOW_SECONDS", "300")
    login_rate_limiter.reset()
    ensure_test_user("proxied_user", "ValidPass!123")
    proxy_client = TestClient(app, client=("172.18.0.5", 54321))
    for idx in range(5):
        res = proxy_client.post(
            "/api/auth/login",
            json={"username": f"other_{idx}", "password": "wrong-password"},
            headers={"X-Real-IP": "203.0.113.50"},
        )
        assert res.status_code == 401
    assert (
        proxy_client.post(
            "/api/auth/login",
            json={"username": "proxied_user", "password": "ValidPass!123"},
            headers={"X-Real-IP": "203.0.113.50"},
        ).status_code
        == 429
    )
    assert (
        proxy_client.post(
            "/api/auth/login",
            json={"username": "proxied_user", "password": "ValidPass!123"},
            headers={"X-Real-IP": "203.0.113.51"},
        ).status_code
        == 200
    )

    # Custom TRUSTED_PROXIES narrows allowlist and skips malformed entries
    monkeypatch.setenv("TRUSTED_PROXIES", "172.18.0.0/16,not-a-cidr")
    assert extract_client_ip(_make_request("172.18.0.9", headers={"X-Real-IP": "203.0.113.7"})) == "203.0.113.7"
    assert extract_client_ip(_make_request("192.168.1.1", headers={"X-Real-IP": "203.0.113.7"})) == "192.168.1.1"

    # Explicitly empty TRUSTED_PROXIES fails closed
    monkeypatch.setenv("TRUSTED_PROXIES", "")
    assert extract_client_ip(_make_request("127.0.0.1", headers={"X-Real-IP": "203.0.113.7"})) == "127.0.0.1"


def test_x_forwarded_proto_requires_trusted_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    # Untrusted by default: spoofed X-Forwarded-Proto: https is ignored
    req_default = _make_request(
        "192.168.1.50",
        headers={"X-Forwarded-Proto": "https"},
        scheme="http",
        host="reorder.lan",
    )
    assert is_allowed_origin("https://reorder.lan", req_default) is False
    assert is_allowed_origin("http://reorder.lan", req_default) is True

    # End-to-end CSRF rejects spoofed X-Forwarded-Proto when proxy headers are untrusted
    spoof_client = TestClient(app, base_url="http://reorder.lan:8443", client=("192.168.1.50", 54321))
    res = spoof_client.post(
        "/api/auth/login",
        json={"username": "nobody", "password": "wrong"},
        headers={"Origin": "https://reorder.lan:8443", "X-Forwarded-Proto": "https"},
    )
    assert res.status_code == 403

    # With TRUST_PROXY_HEADERS=true, peers outside 172.16.0.0/12 are still rejected
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    req_public_172 = _make_request(
        "172.15.0.1",
        headers={"X-Forwarded-Proto": "https"},
        scheme="http",
        host="reorder.lan",
    )
    assert is_allowed_origin("https://reorder.lan", req_public_172) is False

    # Trusted proxy honors valid http/https X-Forwarded-Proto and ignores invalid schemes
    req_trusted = _make_request(
        "172.18.0.5",
        headers={"X-Forwarded-Proto": "https"},
        scheme="http",
        host="reorder.lan",
    )
    assert is_allowed_origin("https://reorder.lan", req_trusted) is True

    req_bad_proto = _make_request(
        "172.18.0.5",
        headers={"X-Forwarded-Proto": "javascript"},
        scheme="http",
        host="reorder.lan",
    )
    assert is_allowed_origin("https://reorder.lan", req_bad_proto) is False
    assert is_allowed_origin("javascript://reorder.lan", req_bad_proto) is False


def test_csrf_protection_and_serve_frontend_same_origin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Build fake frontend dist for SERVE_FRONTEND=true test
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    monkeypatch.setenv("SERVE_FRONTEND", "true")
    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist_dir))

    # Authenticated client WITHOUT CSRF header must get 403 on all mutating methods
    no_csrf_client = make_authenticated_client(
        username="csrfuser",
        password="CsrfPassword!1",
        with_csrf=False,
        base_url="http://reorder.lan:8443",
    )
    assert no_csrf_client.get("/api/cart").status_code == 200
    assert no_csrf_client.post("/api/cart/items", json={"items": [_sample_cart_item()]}).status_code == 403
    assert no_csrf_client.put("/api/dictionary", json={"synonyms": {"blk": "black"}}).status_code == 403
    assert no_csrf_client.patch("/api/cart/items/1", json={"orderedQty": 2}).status_code == 403
    assert no_csrf_client.delete("/api/orders/1").status_code == 403

    # Cross-origin Origin / Referer / null Origin rejected with 403 even with X-Requested-With
    for bad_headers in (
        {CSRF_HEADER_NAME: "XMLHttpRequest", "Origin": "https://evil.example"},
        {CSRF_HEADER_NAME: "XMLHttpRequest", "Origin": "http://localhost:9999"},
        {CSRF_HEADER_NAME: "XMLHttpRequest", "Origin": "null"},
        {CSRF_HEADER_NAME: "XMLHttpRequest", "Referer": "https://evil.example/csrf.html"},
    ):
        res = no_csrf_client.post(
            "/api/cart/items",
            json={"items": [_sample_cart_item()]},
            headers=bad_headers,
        )
        assert res.status_code == 403

    # Cross-origin Origin on /api/auth/login is also rejected with 403
    login_csrf = TestClient(app, base_url="http://reorder.lan:8443").post(
        "/api/auth/login",
        json={"username": "csrfuser", "password": "CsrfPassword!1"},
        headers={"Origin": "https://evil.example"},
    )
    assert login_csrf.status_code == 403

    # Legitimate same-origin Host match under SERVE_FRONTEND=true (not in CORS_ORIGINS) succeeds
    spa_res = no_csrf_client.get("/")
    assert spa_res.status_code == 200

    same_origin_post = no_csrf_client.post(
        "/api/cart/items",
        json={"items": [_sample_cart_item("SPA-1", qty=1, rec_qty=2)]},
        headers={
            "Origin": "http://reorder.lan:8443",
            CSRF_HEADER_NAME: "XMLHttpRequest",
        },
    )
    assert same_origin_post.status_code == 200

    # Configured Vite dev CORS origin also succeeds
    vite_origin_post = no_csrf_client.post(
        "/api/cart/clear",
        headers={
            "Origin": "http://localhost:5173",
            CSRF_HEADER_NAME: "XMLHttpRequest",
        },
    )
    assert vite_origin_post.status_code == 200

    # CORS preflight allows X-Requested-With
    preflight = no_csrf_client.options(
        "/api/cart/items",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": f"Content-Type, {CSRF_HEADER_NAME}",
        },
    )
    assert preflight.status_code == 200
    assert "x-requested-with" in preflight.headers.get("access-control-allow-headers", "").lower()


def test_server_bound_actor_identity_ignores_spoofed_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main_module.xml_registry, "sync_local_directory", lambda _d: [])
    client = make_authenticated_client(username="Sarah", password="SarahPass!123")

    # 1. Spoofed confirmedBy in cart double-order confirmation is ignored
    add_res = client.post(
        "/api/cart/items",
        json={
            "items": [_sample_cart_item("ACT-1", qty=5, rec_qty=2)],
            "confirmation": {"confirmedBy": "SpoofedBoss", "isSpecialOrder": True},
        },
    )
    assert add_res.status_code == 200
    cart_item = add_res.json()["cart"]["items"][0]
    assert cart_item["confirmedBy"] == "Sarah"

    # Also succeeds when confirmedBy is omitted by client
    add_omitted = client.post(
        "/api/cart/items",
        json={
            "items": [_sample_cart_item("ACT-2", qty=4, rec_qty=2)],
            "confirmation": {"isSpecialOrder": False},
        },
    )
    assert add_omitted.status_code == 200
    by_sku_cart = {it["sku"]: it for it in add_omitted.json()["cart"]["items"]}
    assert by_sku_cart["ACT-2"]["confirmedBy"] == "Sarah"

    # 2. Checkout records authenticated user on ticket item & checkout event
    co_res = client.post("/api/cart/checkout/syntech")
    assert co_res.status_code == 200
    ticket = co_res.json()["ticket"]
    tid = ticket["id"]
    item_id = ticket["items"][0]["id"]
    assert ticket["items"][0]["confirmedBy"] == "Sarah"
    assert ticket["events"][0]["actorName"] == "Sarah"

    # 3. Spoofed uploaded_by in document upload is ignored on both PO and Quote + events
    po_res = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "po",
            "po_number": "PO-ACTOR-1",
            "uploaded_by": "MallorySpoof",
        },
        files={"file": ("po.pdf", MINIMAL_PDF_BYTES, "application/pdf")},
    )
    assert po_res.status_code == 200
    po_doc = next(d for d in po_res.json()["documents"] if d["docType"] == "po")
    assert po_doc["uploadedBy"] == "Sarah"
    assert po_res.json()["events"][0]["actorName"] == "Sarah"

    quote_res = client.post(
        f"/api/orders/{tid}/documents",
        data={
            "doc_type": "quote",
            "uploaded_by": "EvilUploader",
            "reconciliation_json": json.dumps([{"itemId": item_id, "quotedQty": 3}]),
            "unexpected_lines_json": json.dumps(
                [{"rawSku": "EXTRA-1", "description": "Extra", "qty": 1, "unitPrice": 25.0}]
            ),
        },
        files={"file": ("quote.pdf", MINIMAL_PDF_BYTES, "application/pdf")},
    )
    assert quote_res.status_code == 200
    q_data = quote_res.json()
    q_doc = next(d for d in q_data["documents"] if d["docType"] == "quote")
    assert q_doc["uploadedBy"] == "Sarah"
    assert q_data["events"][0]["actorName"] == "Sarah"

    # 4. Spoofed actorName in discrepancy acknowledge & escalate is ignored
    disc_id = q_data["discrepancies"][0]["id"]
    ack_res = client.post(
        f"/api/orders/{tid}/discrepancies/acknowledge",
        json={"discrepancyId": disc_id, "actorName": "FakeReviewer", "note": "Checked"},
    )
    assert ack_res.status_code == 200
    ack_disc = next(d for d in ack_res.json()["discrepancies"] if d["id"] == disc_id)
    assert ack_disc["acknowledgedBy"] == "Sarah"
    assert ack_res.json()["events"][0]["actorName"] == "Sarah"

    esc_res = client.post(
        f"/api/orders/{tid}/discrepancies/escalate",
        json={"actorName": "FakeEscalator", "note": "Escalate"},
    )
    assert esc_res.status_code == 200
    esc_data = esc_res.json()
    assert esc_data["events"][0]["actorName"] == "Sarah"
    ar_ticket = client.get(f"/api/orders/{esc_data['createdActionTicketId']}").json()
    assert ar_ticket["events"][0]["actorName"] == "Sarah"


def test_admin_role_enforced_on_config_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    monkeypatch.setattr(main_module.xml_registry, "sync_local_directory", lambda _d: [])

    admin_client = make_authenticated_client(
        username="admin_cfg",
        password="AdminPassword!123",
        is_admin=True,
    )
    viewer_client = make_authenticated_client(
        username="viewer_cfg",
        password="ViewerPassword!123",
        is_admin=False,
    )

    connector_payload = {
        "name": "Viewer Test API",
        "supplierName": "TestSup",
        "connectorType": "rest_json",
        "enabled": True,
        "endpointUrl": "https://api.supplier.example/v1/products",
        "itemsPath": "items",
        "fieldMapping": {"sku": "code", "description": "title"},
    }

    # Admin can create a connector (201) and mutate global config (200)
    dict_ok = admin_client.put("/api/dictionary", json={"synonyms": {"blk": "black"}})
    assert dict_ok.status_code == 200

    pricing_ok = admin_client.put(
        "/api/pricing/settings",
        json={"vatPct": 15.0, "defaultMarginPct": 20.0, "categoryMargins": {}, "roundingMode": "exact"},
    )
    assert pricing_ok.status_code == 200

    stock_ok = admin_client.put(
        "/api/stock-import/defaults",
        json={"taxcode": 1, "pstruc": 1},
    )
    assert stock_ok.status_code == 200

    conn_create = admin_client.post("/api/connectors", json=connector_payload)
    assert conn_create.status_code == 201, conn_create.text
    connector_id = conn_create.json()["connector"]["id"]

    conn_update = admin_client.put(
        f"/api/connectors/{connector_id}",
        json={**connector_payload, "name": "Updated Admin API"},
    )
    assert conn_update.status_code == 200

    # Non-admin receives HTTP 403 on all privileged global config & connector mutations
    assert viewer_client.put("/api/dictionary", json={"synonyms": {"wht": "white"}}).status_code == 403
    assert (
        viewer_client.put(
            "/api/pricing/settings",
            json={"vatPct": 10.0, "defaultMarginPct": 5.0, "categoryMargins": {}, "roundingMode": "exact"},
        ).status_code
        == 403
    )
    assert (
        viewer_client.put(
            "/api/stock-import/defaults",
            json={"taxcode": 2, "pstruc": 2},
        ).status_code
        == 403
    )
    assert viewer_client.post("/api/connectors", json=connector_payload).status_code == 403
    assert viewer_client.put(f"/api/connectors/{connector_id}", json=connector_payload).status_code == 403
    assert viewer_client.post(f"/api/connectors/{connector_id}/refresh").status_code == 403
    assert viewer_client.delete(f"/api/connectors/{connector_id}").status_code == 403

    # Non-admin still retains read access to GET endpoints
    assert viewer_client.get("/api/dictionary").status_code == 200
    assert viewer_client.get("/api/pricing/settings").status_code == 200
    assert viewer_client.get("/api/stock-import/defaults").status_code == 200
    assert viewer_client.get("/api/connectors").status_code == 200

    # Admin can delete the connector (200)
    assert admin_client.delete(f"/api/connectors/{connector_id}").status_code == 200
