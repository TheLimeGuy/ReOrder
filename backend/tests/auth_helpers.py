from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import func, select

import app.db as db_module
from app.auth import CSRF_HEADER_NAME, create_user
from app.main import app
from app.models import User


def ensure_test_user(
    username: str = "testadmin",
    password: str = "test-pass-1234",
    *,
    is_admin: bool = True,
) -> User:
    db_module.init_db()
    with db_module.SessionLocal() as db:
        existing = db.scalar(
            select(User).where(func.lower(User.username) == username.strip().lower())
        )
        if existing is not None:
            db.expunge(existing)
            return existing
        user = create_user(db, username, password, is_admin=is_admin, is_active=True)
        db.expunge(user)
        return user


def make_authenticated_client(
    username: str = "testadmin",
    password: str = "test-pass-1234",
    *,
    is_admin: bool = True,
    with_csrf: bool = True,
    base_url: str = "http://testserver",
) -> TestClient:
    ensure_test_user(username=username, password=password, is_admin=is_admin)
    client = TestClient(app, base_url=base_url)
    res = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert res.status_code == 200, f"Test login failed: {res.status_code} {res.text}"
    if with_csrf:
        client.headers[CSRF_HEADER_NAME] = "XMLHttpRequest"
    return client
