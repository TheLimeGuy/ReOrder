"""Authentication, stdlib scrypt password hashing, session cookies, rate limiting, and CSRF helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

import app.db as db_module
from app.models import AuthSession, User

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "reorder_session"
CSRF_HEADER_NAME = "X-Requested-With"

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 64
_SCRYPT_SALT_BYTES = 16
_MAX_SCRYPT_N = 1 << 20
_MAX_SCRYPT_R = 64
_MAX_SCRYPT_P = 16

DEFAULT_SESSION_TTL_HOURS = 24
DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8080,http://127.0.0.1:8080"
DEFAULT_TRUSTED_PROXIES = "127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"

_DUMMY_SALT = secrets.token_bytes(_SCRYPT_SALT_BYTES)
_DUMMY_DIGEST = hashlib.scrypt(
    secrets.token_bytes(16),
    salt=_DUMMY_SALT,
    n=SCRYPT_N,
    r=SCRYPT_R,
    p=SCRYPT_P,
    maxmem=max(32 * 1024 * 1024, 128 * SCRYPT_R * SCRYPT_N * 2),
    dklen=SCRYPT_DKLEN,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def is_cookie_secure() -> bool:
    return os.environ.get("COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes", "on")


def trust_proxy_headers() -> bool:
    return os.environ.get("TRUST_PROXY_HEADERS", "false").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def _get_trusted_proxy_networks() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    raw = os.environ.get("TRUSTED_PROXIES")
    if raw is None:
        raw = DEFAULT_TRUSTED_PROXIES
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for entry in raw.split(","):
        candidate = entry.strip()
        if not candidate:
            continue
        try:
            networks.append(ipaddress.ip_network(candidate, strict=False))
        except ValueError:
            logger.warning("Ignoring invalid TRUSTED_PROXIES entry: %r", candidate)
    return networks


def _is_trusted_proxy(request: Request) -> bool:
    """Return True only when proxy headers are opted in and the socket peer is trusted."""
    if not trust_proxy_headers():
        return False
    direct_host = (request.client.host if request.client else "").strip()
    if not direct_host:
        return False
    try:
        peer_ip = ipaddress.ip_address(direct_host)
    except ValueError:
        return False
    return any(peer_ip in network for network in _get_trusted_proxy_networks())


def get_cors_origins() -> list[str]:
    raw = os.environ.get("CORS_ORIGINS", DEFAULT_CORS_ORIGINS)
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


def session_ttl_seconds() -> int:
    raw = os.environ.get("SESSION_TTL_HOURS", str(DEFAULT_SESSION_TTL_HOURS)).strip()
    try:
        hours = int(raw)
    except ValueError:
        hours = DEFAULT_SESSION_TTL_HOURS
    hours = max(1, min(hours, 24 * 365))
    return hours * 3600


def normalize_username(username: str) -> str:
    if not isinstance(username, str):
        raise ValueError("Username must be a string")
    clean = username.strip()
    if not clean or len(clean) > 128:
        raise ValueError("Username must be between 1 and 128 characters")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in clean):
        raise ValueError("Username contains invalid control characters")
    return clean


def validate_password(password: str) -> str:
    if not isinstance(password, str):
        raise ValueError("Password must be a string")
    if not password or not password.strip():
        raise ValueError("Password must not be empty")
    if "\x00" in password or len(password) > 1024:
        raise ValueError("Password must be at most 1024 characters without null bytes")
    return password


def hash_password(password: str) -> str:
    """Hash a password using Python stdlib hashlib.scrypt with a random 16-byte salt."""
    valid_pw = validate_password(password)
    salt = secrets.token_bytes(_SCRYPT_SALT_BYTES)
    derived = hashlib.scrypt(
        valid_pw.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=max(32 * 1024 * 1024, 128 * SCRYPT_R * SCRYPT_N * 2),
        dklen=SCRYPT_DKLEN,
    )
    salt_b64 = base64.b64encode(salt).decode("ascii")
    hash_b64 = base64.b64encode(derived).decode("ascii")
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt_b64}${hash_b64}"


def _dummy_scrypt_check(candidate: str) -> None:
    """Execute a scrypt derivation to normalize timing when a user does not exist."""
    hashlib.scrypt(
        candidate.encode("utf-8", errors="ignore"),
        salt=_DUMMY_SALT,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=max(32 * 1024 * 1024, 128 * SCRYPT_R * SCRYPT_N * 2),
        dklen=SCRYPT_DKLEN,
    )


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a candidate password against a stored scrypt hash using hmac.compare_digest."""
    if not isinstance(password, str) or not password or not isinstance(stored_hash, str):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        if n < 2 or (n & (n - 1)) != 0 or n > _MAX_SCRYPT_N or r < 1 or r > _MAX_SCRYPT_R or p < 1 or p > _MAX_SCRYPT_P:
            return False
        salt = base64.b64decode(parts[4].encode("ascii"), validate=True)
        expected = base64.b64decode(parts[5].encode("ascii"), validate=True)
    except (ValueError, TypeError):
        return False

    if len(salt) < 8 or len(expected) < 16 or len(expected) > 128:
        return False

    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        maxmem=max(32 * 1024 * 1024, 128 * r * n * 2),
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_user(
    db: Session,
    username: str,
    password: str,
    *,
    is_admin: bool = False,
    is_active: bool = True,
) -> User:
    """Create a new user with a scrypt-hashed password."""
    clean_username = normalize_username(username)
    existing = db.scalar(select(User).where(func.lower(User.username) == clean_username.lower()))
    if existing is not None:
        raise ValueError(f"User '{clean_username}' already exists")

    pw_hash = hash_password(password)
    user = User(
        username=clean_username,
        password_hash=pw_hash,
        is_active=bool(is_active),
        is_admin=bool(is_admin),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def revoke_user_sessions(db: Session, user_id: int) -> int:
    """Revoke all active auth sessions belonging to user_id."""
    now = _utcnow()
    res = db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    return int(res.rowcount or 0)


def rotate_user_password(db: Session, username: str, new_password: str) -> User:
    """Rotate a user's password and revoke any active sessions."""
    clean_username = normalize_username(username)
    user = db.scalar(select(User).where(func.lower(User.username) == clean_username.lower()))
    if user is None:
        raise ValueError(f"User '{clean_username}' not found")
    user.password_hash = hash_password(new_password)
    user.updated_at = _utcnow()
    revoke_user_sessions(db, user.id)
    db.commit()
    db.refresh(user)
    return user


def set_user_active(db: Session, username: str, active: bool) -> User:
    """Enable or disable a user account, revoking sessions when disabled."""
    clean_username = normalize_username(username)
    user = db.scalar(select(User).where(func.lower(User.username) == clean_username.lower()))
    if user is None:
        raise ValueError(f"User '{clean_username}' not found")
    user.is_active = bool(active)
    user.updated_at = _utcnow()
    if not active:
        revoke_user_sessions(db, user.id)
    db.commit()
    db.refresh(user)
    return user


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.id)).all())


def ensure_initial_admin(
    db: Session | None = None,
    *,
    username: str | None = None,
    password: str | None = None,
) -> User | None:
    """
    Idempotently create an initial admin user from explicit arguments or
    ADMIN_USERNAME / ADMIN_PASSWORD environment variables.

    Never creates any hardcoded default credentials when credentials are unset.
    """
    from_env = username is None and password is None
    raw_user = os.environ.get("ADMIN_USERNAME", "") if username is None else username
    raw_pass = os.environ.get("ADMIN_PASSWORD", "") if password is None else password
    clean_user = raw_user.strip()

    if not clean_user and not raw_pass:
        return None
    if not clean_user or not raw_pass:
        if from_env:
            logger.warning("ADMIN_USERNAME and ADMIN_PASSWORD must both be set to bootstrap an admin user; skipping.")
            return None
        raise ValueError("Both username and password are required to bootstrap an admin user")

    if db is not None:
        existing = db.scalar(select(User).where(func.lower(User.username) == clean_user.lower()))
        if existing is not None:
            return existing
        return create_user(db, clean_user, raw_pass, is_admin=True, is_active=True)

    if not db_module._initialized:
        db_module.init_db()
    with db_module.SessionLocal() as own_db:
        return ensure_initial_admin(own_db, username=clean_user, password=raw_pass)


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    """Verify credentials and active status, performing dummy work when missing."""
    clean_username = username.strip() if isinstance(username, str) else ""
    if not clean_username or not isinstance(password, str) or not password:
        _dummy_scrypt_check(password if isinstance(password, str) else "")
        return None

    user = db.scalar(select(User).where(func.lower(User.username) == clean_username.lower()))
    if user is None:
        _dummy_scrypt_check(password)
        return None

    pw_ok = verify_password(password, user.password_hash)
    if not pw_ok or not user.is_active:
        return None
    return user


def create_auth_session(db: Session, user: User) -> tuple[str, AuthSession]:
    """Issue a new opaque session token and persist its SHA-256 hash in AuthSession."""
    now = _utcnow()
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_session_token(raw_token)
    expires_at = now + timedelta(seconds=session_ttl_seconds())

    db.execute(
        delete(AuthSession).where(
            AuthSession.user_id == user.id,
            (AuthSession.expires_at <= now) | (AuthSession.revoked_at.is_not(None)),
        )
    )

    session_row = AuthSession(
        token_hash=token_hash,
        user_id=user.id,
        created_at=now,
        expires_at=expires_at,
        revoked_at=None,
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    return raw_token, session_row


def get_authenticated_user(db: Session, raw_token: str | None) -> User | None:
    """Resolve an active, non-expired, non-revoked session cookie to its active User."""
    if not raw_token or not isinstance(raw_token, str):
        return None
    cleaned = raw_token.strip()
    if not cleaned or len(cleaned) > 256:
        return None

    token_hash = hash_session_token(cleaned)
    session_row = db.scalar(
        select(AuthSession).options(selectinload(AuthSession.user)).where(AuthSession.token_hash == token_hash)
    )
    if session_row is None or session_row.revoked_at is not None:
        return None
    if _ensure_utc(session_row.expires_at) <= _utcnow():
        return None
    user = session_row.user
    if user is None or not user.is_active:
        return None
    return user


def revoke_auth_session(db: Session, raw_token: str | None) -> bool:
    """Revoke the AuthSession matching raw_token if present."""
    if not raw_token or not isinstance(raw_token, str):
        return False
    cleaned = raw_token.strip()
    if not cleaned or len(cleaned) > 256:
        return False
    token_hash = hash_session_token(cleaned)
    res = db.execute(
        update(AuthSession)
        .where(AuthSession.token_hash == token_hash, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_utcnow())
    )
    db.commit()
    return bool(res.rowcount)


class LoginRateLimiter:
    """Sliding-window per-IP and per-account rate limiter for login brute-force protection."""

    def __init__(
        self,
        *,
        max_attempts: int = 5,
        window_seconds: int = 300,
        max_keys: int = 10_000,
    ) -> None:
        self._lock = threading.RLock()
        self.default_max_attempts = max(1, max_attempts)
        self.default_window_seconds = max(1, window_seconds)
        self.max_keys = max(100, max_keys)
        self._failures: dict[str, list[float]] = {}

    def _limits(self) -> tuple[int, int]:
        try:
            max_attempts = int(os.environ.get("LOGIN_RATE_LIMIT_MAX_ATTEMPTS", str(self.default_max_attempts)))
        except ValueError:
            max_attempts = self.default_max_attempts
        try:
            window_seconds = int(os.environ.get("LOGIN_RATE_LIMIT_WINDOW_SECONDS", str(self.default_window_seconds)))
        except ValueError:
            window_seconds = self.default_window_seconds
        return max(1, max_attempts), max(1, window_seconds)

    def _prune_key(self, key: str, cutoff: float) -> list[float]:
        entries = self._failures.get(key)
        if not entries:
            return []
        fresh = [ts for ts in entries if ts > cutoff]
        if fresh:
            self._failures[key] = fresh
        else:
            self._failures.pop(key, None)
        return fresh

    def _evict_if_full(self, cutoff: float) -> None:
        if len(self._failures) < self.max_keys:
            return
        for k in list(self._failures.keys()):
            self._prune_key(k, cutoff)
        while len(self._failures) >= self.max_keys:
            oldest = next(iter(self._failures))
            del self._failures[oldest]

    @staticmethod
    def _keys(client_ip: str, username: str) -> list[str]:
        keys = [f"ip:{client_ip or 'unknown'}"]
        clean_user = (username or "").strip().lower()
        if clean_user:
            keys.append(f"acct:{clean_user}")
        return keys

    def check_allowed(self, client_ip: str, username: str) -> tuple[bool, int]:
        max_attempts, window_seconds = self._limits()
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            retry_after = 0
            for key in self._keys(client_ip, username):
                fresh = self._prune_key(key, cutoff)
                if len(fresh) >= max_attempts:
                    remaining = max(1, int(window_seconds - (now - fresh[0])) + 1)
                    retry_after = max(retry_after, remaining)
            if retry_after > 0:
                return False, retry_after
            return True, 0

    def record_failure(self, client_ip: str, username: str) -> None:
        _max_attempts, window_seconds = self._limits()
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            self._evict_if_full(cutoff)
            for key in self._keys(client_ip, username):
                fresh = self._prune_key(key, cutoff)
                fresh.append(now)
                self._failures[key] = fresh

    def clear(self, client_ip: str, username: str) -> None:
        with self._lock:
            for key in self._keys(client_ip, username):
                self._failures.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


login_rate_limiter = LoginRateLimiter()


def extract_client_ip(request: Request) -> str:
    """Resolve client IP from socket peer, or validated X-Real-IP from a trusted proxy."""
    direct_host = (request.client.host if request.client else "").strip()
    if _is_trusted_proxy(request):
        real_ip_raw = (request.headers.get("x-real-ip") or "").strip()
        if real_ip_raw:
            try:
                parsed_ip = ipaddress.ip_address(real_ip_raw)
                if isinstance(parsed_ip, ipaddress.IPv6Address) and parsed_ip.scope_id is not None:
                    raise ValueError("Scoped IPv6 address not accepted")
                return str(parsed_ip)
            except ValueError:
                pass
    return (direct_host or "unknown")[:64]


def _normalize_origin_value(raw_origin: str) -> str | None:
    cleaned = raw_origin.strip()
    if not cleaned or cleaned.lower() == "null":
        return None
    try:
        parsed = urlparse(cleaned)
        _ = parsed.port
    except ValueError:
        return None
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if scheme not in {"http", "https"} or not netloc or not parsed.hostname:
        return None
    return f"{scheme}://{netloc}"


def is_allowed_origin(origin_str: str, request: Request) -> bool:
    normalized = _normalize_origin_value(origin_str)
    if normalized is None:
        return False

    configured = {o.lower() for o in get_cors_origins()}
    if normalized in configured:
        return True

    host_header = (request.headers.get("host") or "").strip().lower()
    if not host_header:
        return False

    parsed = urlparse(normalized)
    allowed_schemes = {request.url.scheme.lower()}
    if _is_trusted_proxy(request):
        forwarded_proto = (request.headers.get("x-forwarded-proto") or "").split(",", 1)[0].strip().lower()
        if forwarded_proto in {"http", "https"}:
            allowed_schemes.add(forwarded_proto)

    if parsed.scheme.lower() not in allowed_schemes:
        return False

    netloc = parsed.netloc.lower()
    if netloc == host_header:
        return True
    if parsed.scheme == "http" and (netloc == f"{host_header}:80" or host_header == f"{netloc}:80"):
        return True
    if parsed.scheme == "https" and (netloc == f"{host_header}:443" or host_header == f"{netloc}:443"):
        return True
    return False


def validate_csrf_origin(request: Request) -> None:
    """Validate Origin or Referer against CORS_ORIGINS and same-origin Host when present."""
    origin = request.headers.get("origin")
    if origin is not None:
        if not is_allowed_origin(origin, request):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin request rejected",
            )
        return

    referer = request.headers.get("referer")
    if referer is not None:
        if not is_allowed_origin(referer, request):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cross-origin referer rejected",
            )


def require_csrf(request: Request) -> None:
    """Enforce CSRF Origin/Referer + custom X-Requested-With header on mutating methods."""
    if request.method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return
    validate_csrf_origin(request)
    x_requested_with = (request.headers.get(CSRF_HEADER_NAME.lower()) or "").strip()
    if not x_requested_with:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing required CSRF header",
        )


def require_auth(
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> User:
    """FastAPI dependency enforcing a valid authenticated session cookie."""
    if not db_module._initialized:
        db_module.init_db()
    with db_module.SessionLocal() as db:
        user = get_authenticated_user(db, session_token)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
            )
        db.expunge(user)
        return user


def require_admin(current_user: User = Depends(require_auth)) -> User:
    """FastAPI dependency enforcing that the authenticated user has admin privileges."""
    if not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return current_user
