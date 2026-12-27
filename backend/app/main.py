from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import logging
import math
import os
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import defusedxml.ElementTree as ET
from defusedxml import DefusedXmlException
from fastapi import APIRouter, Cookie, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app import feedback, order_service, pricing, stock_import, supplier_connectors, supplier_settings
from app.auth import (
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    authenticate_user,
    create_auth_session,
    ensure_initial_admin,
    extract_client_ip,
    get_cors_origins,
    is_cookie_secure,
    login_rate_limiter,
    require_admin,
    require_auth,
    require_csrf,
    revoke_auth_session,
    session_ttl_seconds,
    validate_csrf_origin,
)
from app.db import FEEDS_DIR as DEFAULT_FEEDS_DIR
from app.db import get_db, init_db
from app.description_matcher import (
    DICTIONARY_OVERRIDES_PATH,
    DICTIONARY_PATH,
    LOCKED_SIZE_PATTERN,
    CatalogMatchContext,
    dictionary_lock,
    get_or_build_supplier_match_index,
    invalidate_supplier_index_cache,
    load_dictionary,
    save_dictionary,
    search_unmatched_supplier_items,
)
from app.models import User
from app.paths import get_app_dir
from app.reorder import (
    _normalize_supplier_for_export,
    analyze_stock,
    export_reorder_zip,
    load_stock_dataframe,
)
from app.security import (
    RemoteFetchError,
    RemoteFetchTooLargeError,
    build_content_disposition,
    resolve_contained_path,
    validate_public_http_url,
    validate_uploaded_document,
)
from app.session_store import DEVICE_COOKIE_NAME, TooManySubscribersError, session_store
from app.xml_feeds import xml_registry

logger = logging.getLogger(__name__)

MAX_FEED_UPLOAD_BYTES = 100 * 1024 * 1024
MAX_FEED_BATCH_FILES = 10
MAX_FEED_REQUEST_BYTES = 100 * 1024 * 1024
MAX_STOCK_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_DOC_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_DOC_BATCH_FILES = 10
MAX_DOC_REQUEST_BYTES = 50 * 1024 * 1024

_CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' https: http: data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)


class SecurityHeadersMiddleware:
    """ASGI middleware setting baseline security headers without buffering streaming responses."""

    def __init__(self, asgi_app: Any) -> None:
        self.asgi_app = asgi_app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.asgi_app(scope, receive, send)
            return

        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                raw_headers = list(message.get("headers") or [])
                existing = {name.lower() for name, _ in raw_headers}
                defaults = (
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", _CSP_POLICY.encode("ascii")),
                )
                for name, value in defaults:
                    if name not in existing:
                        raw_headers.append((name, value))
                message = {**message, "headers": raw_headers}
            await send(message)

        await self.asgi_app(scope, receive, send_with_headers)


async def read_upload_limited(
    file: UploadFile,
    max_bytes: int,
    chunk_size: int = 65536,
) -> bytes:
    """Stream-read an UploadFile up to max_bytes, raising HTTP 413 when exceeded."""
    declared_size = getattr(file, "size", None)
    if isinstance(declared_size, int) and declared_size > max_bytes:
        raise HTTPException(
            status_code=413,
            detail="Uploaded file exceeds maximum allowed size",
        )
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=413,
                detail="Uploaded file exceeds maximum allowed size",
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def read_upload_batch_limited(
    files: list[UploadFile],
    *,
    max_files: int,
    max_file_bytes: int,
    max_total_bytes: int,
) -> list[tuple[UploadFile, bytes]]:
    """Stream-read a batch of UploadFile objects enforcing file-count, per-file, and total byte caps."""
    if len(files) > max_files:
        raise HTTPException(
            status_code=413,
            detail=f"Upload batch exceeds maximum allowed file count ({max_files})",
        )
    results: list[tuple[UploadFile, bytes]] = []
    remaining = max_total_bytes
    for file in files:
        cap = min(max_file_bytes, remaining)
        raw = await read_upload_limited(file, cap)
        remaining = max(0, remaining - len(raw))
        results.append((file, raw))
    return results


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    ensure_initial_admin()
    try:
        yield
    finally:
        supplier_connectors.connector_manager.reset()
        session_store.close_all_subscribers()


_cors_origins = get_cors_origins()

app = FastAPI(title="ReOrder API", version="1.0.0", lifespan=lifespan)


def _sanitize_nonfinite(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _sanitize_nonfinite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_nonfinite(v) for v in value]
    if isinstance(value, tuple):
        return [_sanitize_nonfinite(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def _handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    sanitized_errors = []
    for err in jsonable_encoder(exc.errors()):
        if isinstance(err, dict) and err.get("type") == "extra_forbidden" and "input" in err:
            err = {**err, "input": "[omitted]"}
        sanitized_errors.append(err)
    return JSONResponse(
        status_code=422,
        content={"detail": _sanitize_nonfinite(sanitized_errors)},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Accept",
        "Authorization",
        "Cache-Control",
        "Last-Event-ID",
        CSRF_HEADER_NAME,
    ],
)
app.add_middleware(SecurityHeadersMiddleware)

# Explicit unauthenticated public router seam reserved for future #84 (/api/public/*).
public_router = APIRouter(prefix="/api/public", tags=["public"])

# Mandatory authenticated + CSRF-protected router for all main ReOrder endpoints.
protected_router = APIRouter(
    prefix="/api",
    dependencies=[Depends(require_auth), Depends(require_csrf)],
)

PROJECT_ROOT = get_app_dir()
FEEDS_DIR = DEFAULT_FEEDS_DIR
DEFAULT_STOCK_FILE = PROJECT_ROOT / "STOCKLEVELINFO.TXT"

_catalog_ctx_lock = threading.RLock()
_catalog_ctx_cache: tuple[Any, CatalogMatchContext] | None = None
_DEFAULT_ANALYZE_CACHE_MAX = 8
_default_analyze_lock = threading.RLock()
_default_analyze_cache: OrderedDict[tuple[Any, ...], bytes] = OrderedDict()
_default_cache_generation = 0
_default_inflight: dict[tuple[Any, ...], threading.Event] = {}


def _dictionary_signature() -> str:
    h = hashlib.sha1(usedforsecurity=False)
    for p in (DICTIONARY_PATH, DICTIONARY_OVERRIDES_PATH):
        if p.exists():
            h.update(p.read_bytes())
        else:
            h.update(b"none")
    return h.hexdigest()


def _current_stock_and_dict_sig() -> tuple[Any, str, bytes | None, int, str | None]:
    raw, epoch, filename = session_store.stock_snapshot()
    if raw is not None:
        stock_sig: Any = (
            "active",
            epoch,
            filename,
            hashlib.sha1(raw, usedforsecurity=False).hexdigest(),
        )
    elif DEFAULT_STOCK_FILE.exists():
        stat = DEFAULT_STOCK_FILE.stat()
        stock_sig = ("default", stat.st_mtime_ns, stat.st_size)
    else:
        stock_sig = ("missing",)

    dict_sig = _dictionary_signature()
    return stock_sig, dict_sig, raw, epoch, filename


def _get_catalog_match_context() -> CatalogMatchContext:
    global _catalog_ctx_cache
    stock_sig, dict_sig, raw, _epoch, _filename = _current_stock_and_dict_sig()
    cache_key = (stock_sig, dict_sig)

    with _catalog_ctx_lock:
        if _catalog_ctx_cache is not None and _catalog_ctx_cache[0] == cache_key:
            return _catalog_ctx_cache[1]

    stock_bytes = raw
    if stock_bytes is None and DEFAULT_STOCK_FILE.exists():
        stock_bytes = DEFAULT_STOCK_FILE.read_bytes()

    catalog_items: list[dict[str, Any]] = []
    if stock_bytes:
        df = load_stock_dataframe(stock_bytes)
        for row in df.rows:
            catalog_items.append(
                {
                    "itemNo": row["ITEMNO"],
                    "description": row["DESCRIPTION"],
                    "cat": str(row["CAT"]).strip() or "—",
                    "supplier": str(row["SUPPLIER"]).strip() or "—",
                    "cost": round(float(row["COST"]), 2),
                }
            )

    config = load_dictionary()
    ctx = CatalogMatchContext(catalog_items, config)
    with _catalog_ctx_lock:
        latest_stock_sig, latest_dict_sig, _, _, _ = _current_stock_and_dict_sig()
        latest_key = (latest_stock_sig, latest_dict_sig)
        if latest_key == cache_key:
            _catalog_ctx_cache = (cache_key, ctx)
        elif _catalog_ctx_cache is not None and _catalog_ctx_cache[0] == latest_key:
            return _catalog_ctx_cache[1]
    return ctx


def _invalidate_default_analyze_cache(*, clear_supplier_index: bool = False) -> None:
    global _default_cache_generation
    with _default_analyze_lock:
        _default_cache_generation += 1
        _default_analyze_cache.clear()
    pricing.invalidate_pricing_catalog_cache()
    if clear_supplier_index:
        invalidate_supplier_index_cache()


supplier_connectors.connector_manager.set_on_data_changed(
    lambda: _invalidate_default_analyze_cache(clear_supplier_index=True)
)


class XmlUrlRequest(BaseModel):
    url: str
    supplierName: str | None = None


class SupplierConnectorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    supplierName: str = Field(min_length=1, max_length=120)
    connectorType: Literal["rest_json"] = "rest_json"
    enabled: bool = True
    endpointUrl: str = Field(min_length=1, max_length=2048)
    itemsPath: str = Field(default="", max_length=128)
    fieldMapping: dict[str, str] = Field(default_factory=dict, max_length=20)
    authMode: Literal["none", "bearer", "api_key_header", "basic"] = "none"
    authEnvVar: str | None = Field(default=None, max_length=80)
    authHeaderName: str | None = Field(default=None, max_length=64)
    cacheTtlSeconds: int | None = Field(default=None)

    @field_validator("cacheTtlSeconds", mode="before")
    @classmethod
    def reject_bool_ttl(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("cacheTtlSeconds must be an integer, not a boolean")
        return value


class ExportRequest(BaseModel):
    items: list[dict[str, Any]]


_DictToken = Annotated[str, Field(max_length=200)]
_DictGroup = Annotated[list[_DictToken], Field(max_length=100)]


class DictionaryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    synonyms: dict[_DictToken, _DictToken] = Field(default_factory=dict, max_length=2000)
    typos: dict[_DictToken, _DictToken] = Field(default_factory=dict, max_length=2000)
    phraseReplacements: dict[_DictToken, _DictToken] = Field(default_factory=dict, max_length=2000)
    ignoredForGrouping: list[_DictToken] = Field(default_factory=list, max_length=1000)
    sizePattern: str | None = Field(default=None, max_length=500)
    categoryTypes: dict[_DictToken, _DictToken] = Field(default_factory=dict, max_length=500)
    supplierCategoryTypes: dict[_DictToken, _DictToken] = Field(default_factory=dict, max_length=500)
    exclusiveTypes: list[_DictGroup] = Field(default_factory=list, max_length=500)
    strictTypes: list[_DictGroup] = Field(default_factory=list, max_length=500)
    brandTokens: list[_DictToken] = Field(default_factory=list, max_length=1000)
    neverGroup: list[_DictGroup] = Field(default_factory=list, max_length=2000)
    alwaysGroup: list[_DictGroup] = Field(default_factory=list, max_length=2000)
    descriptionTemplates: dict[_DictToken, _DictToken] = Field(default_factory=dict, max_length=500)
    descriptionAbbreviations: dict[_DictToken, _DictToken] = Field(default_factory=dict, max_length=500)

    @field_validator("sizePattern")
    @classmethod
    def validate_size_pattern(cls, value: str | None) -> str | None:
        if value is not None and value != LOCKED_SIZE_PATTERN:
            raise ValueError("sizePattern is server-managed and cannot be modified")
        return value


class NeverGroupRequest(BaseModel):
    itemNo: str
    otherItemNos: list[str]


class AlwaysGroupRequest(BaseModel):
    itemNos: list[str]


class DevicePositionRequest(BaseModel):
    entryKey: str = Field(max_length=4096)
    itemNo: str = Field(max_length=4096)
    epoch: int


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class DoubleOrderConfirmationRequest(BaseModel):
    confirmedBy: str | None = None
    isSpecialOrder: bool = False


class AddCartItemsRequest(BaseModel):
    items: list[dict[str, Any]]
    confirmation: DoubleOrderConfirmationRequest | None = None


class UndoCartRequest(BaseModel):
    deltas: list[dict[str, Any]]


class UpdateCartQtyRequest(BaseModel):
    orderedQty: int


class CancelTicketRequest(BaseModel):
    reason: str | None = None


class ResolveActionRequest(BaseModel):
    note: str | None = None


class AcknowledgeDiscrepancyRequest(BaseModel):
    discrepancyId: int | None = None
    acknowledgeAll: bool = False
    actorName: str | None = None
    note: str | None = None


class EscalateDiscrepancyRequest(BaseModel):
    discrepancyIds: list[int] | None = None
    actorName: str | None = None
    note: str | None = None


class StockImportDefaultsRequest(BaseModel):
    includeHeaderRow: bool = False
    unit: str = ""
    group: str = ""
    defaultCategory: str = ""
    salacc: str = ""
    cstacc: str = ""
    binloc: str = ""
    warant: int | None = None
    minmargin: float | None = None
    retailMarkupPct: float | None = None
    taxcode: int = 1
    pstruc: int = 1
    serialno: str = "Y"
    itemtype: str = "0"
    negative: str = "N"
    pricelist: str = "Y"
    seclevel: str = "0"
    weblist: str = "Y"
    multiples: str = "N"
    pomultiple: str = "N"
    levytype: str = "A"
    supplierCodes: dict[str, dict[str, str]] = Field(default_factory=dict)


class PricingSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vatPct: float = Field(
        default=pricing.DEFAULT_VAT_PCT, ge=pricing.MIN_VAT_PCT, le=pricing.MAX_VAT_PCT, allow_inf_nan=False
    )
    defaultMarginPct: float = Field(
        default=pricing.DEFAULT_MARGIN_PCT,
        ge=pricing.MIN_MARGIN_PCT,
        le=pricing.MAX_MARGIN_PCT,
        allow_inf_nan=False,
    )
    categoryMargins: dict[str, float] = Field(default_factory=dict, max_length=pricing.MAX_CATEGORY_MARGINS)
    roundingMode: Literal["exact", "nearest_1", "nearest_5", "dot_99"] = pricing.DEFAULT_ROUNDING_MODE

    @field_validator("vatPct", "defaultMarginPct", mode="before")
    @classmethod
    def reject_bool_pct(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("Percentage must be a number, not a boolean")
        return value

    @field_validator("categoryMargins", mode="before")
    @classmethod
    def validate_category_margins(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            raise ValueError("categoryMargins must be an object")
        for raw_key, raw_pct in value.items():
            if isinstance(raw_pct, bool):
                raise ValueError(f"Category margin for '{raw_key}' must be a number, not a boolean")
            if isinstance(raw_pct, (int, float)):
                try:
                    numeric_pct = float(raw_pct)
                except OverflowError as exc:
                    raise ValueError(f"Category margin for '{raw_key}' must be a finite number") from exc
                if not math.isfinite(numeric_pct):
                    raise ValueError(f"Category margin for '{raw_key}' must be a finite number")
                if raw_pct < pricing.MIN_MARGIN_PCT or raw_pct > pricing.MAX_MARGIN_PCT:
                    raise ValueError(
                        f"Category margin for '{raw_key}' must be between {pricing.MIN_MARGIN_PCT:g} and {pricing.MAX_MARGIN_PCT:g}"
                    )
        return value


def _set_device_cookie(response: Response, device_id: str) -> None:
    response.set_cookie(
        key=DEVICE_COOKIE_NAME,
        value=device_id,
        max_age=60 * 60 * 24 * 365,
        path="/",
        samesite="lax",
        httponly=True,
        secure=is_cookie_secure(),
    )


def _set_session_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=session_ttl_seconds(),
        path="/",
        samesite="lax",
        httponly=True,
        secure=is_cookie_secure(),
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        samesite="lax",
        httponly=True,
        secure=is_cookie_secure(),
    )


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@public_router.get("/status")
def public_status() -> dict[str, str]:
    """Unauthenticated seam endpoint reserved for future public customer catalog routes (#84)."""
    return {"status": "ok", "scope": "public"}


@public_router.get("/pricing/items")
def get_public_pricing_items(
    q: str = Query(default="", max_length=200),
    category: str | None = Query(default=None, max_length=pricing.MAX_CATEGORY_KEY_LEN),
    in_stock_only: bool = Query(default=False),
    sort: Literal["description", "sku", "category", "price_asc", "price_desc"] = Query(default="description"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=24, ge=1, le=100),
) -> dict[str, Any]:
    """Unauthenticated customer-safe catalog with category margin, VAT, and rounding applied."""
    raw_stock, _epoch, _filename = session_store.stock_snapshot()
    return pricing.query_public_pricing_items(
        q=q,
        category=category,
        in_stock_only=in_stock_only,
        sort=sort,
        page=page,
        page_size=page_size,
        stock_bytes=raw_stock,
        default_stock_file=DEFAULT_STOCK_FILE,
        feeds_dir=FEEDS_DIR,
    )


@app.post("/api/auth/login")
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    validate_csrf_origin(request)
    client_ip = extract_client_ip(request)
    allowed, retry_after = login_rate_limiter.check_allowed(client_ip, payload.username)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many failed login attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    user = authenticate_user(db, payload.username, payload.password)
    if user is None:
        login_rate_limiter.record_failure(client_ip, payload.username)
        raise HTTPException(status_code=401, detail="Invalid username or password")

    login_rate_limiter.clear(client_ip, payload.username)
    raw_token, _session = create_auth_session(db, user)
    _set_session_cookie(response, raw_token)
    return {"id": user.id, "username": user.username, "isAdmin": user.is_admin}


@app.post("/api/auth/logout", dependencies=[Depends(require_csrf)])
def logout(
    response: Response,
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    revoke_auth_session(db, session_token)
    _clear_session_cookie(response)
    return {"ok": True}


@protected_router.get("/auth/me")
def get_me(current_user: User = Depends(require_auth)) -> dict[str, Any]:
    return {
        "id": current_user.id,
        "username": current_user.username,
        "isAdmin": current_user.is_admin,
    }


@protected_router.post("/feedback", status_code=201)
def create_feedback(
    payload: feedback.FeedbackSubmitRequest,
    request: Request,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    client_ip = extract_client_ip(request)
    allowed, retry_after = feedback.feedback_rate_limiter.check_and_record(client_ip, current_user.username)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many feedback submissions. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    # Ignore any client-supplied reporter fields; always bind server-side session user.
    return feedback.submit_feedback(
        db,
        payload,
        reporter_username=current_user.username,
        reporter_user_id=current_user.id,
    )


@protected_router.get("/dictionary")
def get_dictionary() -> dict[str, Any]:
    return load_dictionary()


@protected_router.put("/dictionary", dependencies=[Depends(require_admin)])
def update_dictionary(payload: DictionaryUpdateRequest) -> dict[str, Any]:
    updates = payload.model_dump(exclude_unset=True, exclude={"sizePattern"})
    with dictionary_lock:
        config = load_dictionary()
        config.update(updates)
        saved = save_dictionary(config)
    _invalidate_default_analyze_cache(clear_supplier_index=True)
    return saved


@protected_router.post("/grouping/never-group")
def add_never_group(payload: NeverGroupRequest) -> dict[str, Any]:
    item_no = payload.itemNo.strip()
    if not item_no:
        raise HTTPException(status_code=400, detail="itemNo must not be empty")

    with dictionary_lock:
        config = load_dictionary()
        existing = {
            (min(str(p[0]), str(p[1])), max(str(p[0]), str(p[1]))) for p in config.get("neverGroup", []) if len(p) == 2
        }
        for raw_other in payload.otherItemNos:
            other = raw_other.strip()
            if other and other != item_no:
                existing.add((min(item_no, other), max(item_no, other)))
        config["neverGroup"] = [list(pair) for pair in sorted(existing)]

        # Remove itemNo from any alwaysGroup entry
        updated_always = []
        for grp in config.get("alwaysGroup", []):
            filtered = [ino for ino in grp if ino != item_no]
            if len(filtered) >= 2:
                updated_always.append(filtered)
        config["alwaysGroup"] = updated_always

        saved = save_dictionary(config)
    _invalidate_default_analyze_cache(clear_supplier_index=True)
    return saved


@protected_router.post("/grouping/always-group")
def add_always_group(payload: AlwaysGroupRequest) -> dict[str, Any]:
    unique_items = list(dict.fromkeys(ino.strip() for ino in payload.itemNos if ino and ino.strip()))
    if len(unique_items) < 2:
        raise HTTPException(status_code=400, detail="Select at least 2 items to group")

    with dictionary_lock:
        config = load_dictionary()
        selected_set = set(unique_items)

        # Remove any conflicting neverGroup pairs among the selected items
        config["neverGroup"] = [
            p
            for p in config.get("neverGroup", [])
            if not (len(p) == 2 and p[0] in selected_set and p[1] in selected_set)
        ]

        always_groups: list[list[str]] = config.get("alwaysGroup", [])
        always_groups.append(unique_items)
        config["alwaysGroup"] = always_groups
        saved = save_dictionary(config)
    _invalidate_default_analyze_cache(clear_supplier_index=True)
    return saved


@protected_router.get("/session")
def get_session(
    response: Response,
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> dict[str, Any]:
    device_id, created = session_store.ensure_device_id(device_cookie)
    if created:
        _set_device_cookie(response, device_id)
    return session_store.snapshot(device_id)


@protected_router.put("/session/position")
def update_session_position(
    payload: DevicePositionRequest,
    response: Response,
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> dict[str, Any]:
    device_id, created = session_store.ensure_device_id(device_cookie)
    if created:
        _set_device_cookie(response, device_id)
    saved, current_epoch = session_store.set_device_position_with_epoch(
        device_id, payload.entryKey, payload.itemNo, payload.epoch
    )
    return {"saved": saved, "datasetEpoch": current_epoch}


@protected_router.get("/events")
async def stream_events(request: Request) -> StreamingResponse:
    if session_store.subscriber_count >= session_store.max_subscribers:
        raise HTTPException(
            status_code=503,
            detail="Too many concurrent SSE connections",
        )

    async def event_generator():
        queue: asyncio.Queue[dict[str, Any] | None] | None = None
        try:
            try:
                queue = session_store.subscribe()
            except TooManySubscribersError:
                return
            init_payload = json.dumps({"datasetEpoch": session_store.current_epoch()})
            yield f"event: connected\ndata: {init_payload}\n\n"
            idle_seconds = 0.0
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    idle_seconds += 1.0
                    if idle_seconds >= 25.0:
                        idle_seconds = 0.0
                        yield ": keepalive\n\n"
                    continue
                if event is None:
                    break
                idle_seconds = 0.0
                yield f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
        finally:
            if queue is not None:
                session_store.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@protected_router.get("/xml/status")
def xml_status() -> dict[str, Any]:
    supplier_connectors.connector_manager.sync_config()
    return {"feeds": xml_registry.sync_local_directory(FEEDS_DIR)}


@protected_router.get("/xml/search")
def xml_search(
    q: str = Query(default=""),
    suppliers: list[str] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    sort_key: str | None = Query(default=None),
    sort_dir: str = Query(default="desc"),
    in_stock_only: bool = Query(default=False),
) -> dict[str, Any]:
    supplier_connectors.connector_manager.sync_config()
    xml_registry.sync_local_directory(FEEDS_DIR)
    if len(q.strip()) < 2:
        return {"items": [], "totalMatches": 0, "truncated": False}

    allowed_supplier_keys: set[str] | None = None
    if suppliers:
        keys = {_normalize_supplier_for_export(s)[0] for s in suppliers if s and s.strip()}
        if keys:
            allowed_supplier_keys = keys

    ctx = _get_catalog_match_context()
    return search_unmatched_supplier_items(
        q,
        xml_registry.all_items(),
        ctx,
        allowed_supplier_keys=allowed_supplier_keys,
        limit=limit,
        sort_key=sort_key,
        sort_dir=sort_dir,
        in_stock_only=in_stock_only,
    )


@protected_router.post("/xml/upload")
async def xml_upload(
    files: list[UploadFile] = File(...),
    supplier_name: str | None = Query(default=None),
) -> dict[str, Any]:
    if not files:
        raise HTTPException(status_code=400, detail="At least one supplier feed file is required")
    batch = await read_upload_batch_limited(
        files,
        max_files=MAX_FEED_BATCH_FILES,
        max_file_bytes=MAX_FEED_UPLOAD_BYTES,
        max_total_bytes=MAX_FEED_REQUEST_BYTES,
    )
    entries: list[tuple[bytes, str | None, str | None]] = []
    for file, raw in batch:
        if not raw:
            raise HTTPException(status_code=400, detail="Uploaded feed file is empty")
        entries.append((raw, file.filename or "supplier.xml", file.content_type))

    try:
        saved_files = xml_registry.save_local_batch(
            entries,
            directory=FEEDS_DIR,
            supplier_override=supplier_name,
        )
    except (ET.ParseError, DefusedXmlException, ValueError, csv.Error) as exc:
        logger.warning("Rejected invalid uploaded feed batch: %s", exc)
        raise HTTPException(
            status_code=400,
            detail="Invalid or unsupported supplier feed file",
        ) from exc
    feeds = xml_registry.sync_local_directory(FEEDS_DIR)
    _invalidate_default_analyze_cache(clear_supplier_index=True)
    new_epoch = session_store.bump_dataset_epoch("Supplier feed updated")
    return {"feeds": feeds, "datasetEpoch": new_epoch, "savedFiles": saved_files}


@protected_router.post("/xml/url")
async def xml_from_url(payload: XmlUrlRequest) -> dict[str, Any]:
    raw_url = payload.url.strip()
    try:
        validated_url = validate_public_http_url(raw_url)
        saved = await xml_registry.save_local_url(
            validated_url,
            directory=FEEDS_DIR,
            supplier_override=payload.supplierName,
        )
    except RemoteFetchTooLargeError as exc:
        raise HTTPException(status_code=413, detail=exc.safe_message) from exc
    except RemoteFetchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    except (ET.ParseError, DefusedXmlException, ValueError) as exc:
        logger.warning("Invalid supplier feed fetched from URL %s: %s", raw_url, exc)
        raise HTTPException(
            status_code=400,
            detail="Fetched supplier feed is invalid or unsupported",
        ) from exc
    except Exception as exc:
        logger.exception("Unexpected error fetching supplier feed from URL %s", raw_url)
        raise HTTPException(status_code=400, detail="Failed to fetch supplier feed") from exc
    feeds = xml_registry.sync_local_directory(FEEDS_DIR)
    _invalidate_default_analyze_cache(clear_supplier_index=True)
    new_epoch = session_store.bump_dataset_epoch("Supplier feed imported from URL")
    return {"feeds": feeds, "datasetEpoch": new_epoch, "savedFiles": [saved]}


@protected_router.delete("/xml/{feed_id:path}")
def xml_delete(feed_id: str) -> dict[str, Any]:
    try:
        removed = xml_registry.remove_feed(feed_id, directory=FEEDS_DIR)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid supplier feed identifier") from exc
    if not removed:
        raise HTTPException(status_code=404, detail="Supplier feed not found")
    feeds = xml_registry.summaries()
    _invalidate_default_analyze_cache(clear_supplier_index=True)
    new_epoch = session_store.bump_dataset_epoch("Supplier feed removed")
    return {"feeds": feeds, "datasetEpoch": new_epoch}


@protected_router.get("/connectors")
def list_connectors() -> dict[str, Any]:
    return {"connectors": supplier_connectors.connector_manager.list_connectors()}


@protected_router.post("/connectors", status_code=201, dependencies=[Depends(require_admin)])
def create_connector(payload: SupplierConnectorRequest) -> dict[str, Any]:
    try:
        connector = supplier_connectors.connector_manager.create_connector(payload.model_dump())
    except RemoteFetchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    except supplier_connectors.ConnectorConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    return {
        "connector": connector,
        "connectors": supplier_connectors.connector_manager.list_connectors(),
    }


@protected_router.put("/connectors/{connector_id}", dependencies=[Depends(require_admin)])
def update_connector(connector_id: str, payload: SupplierConnectorRequest) -> dict[str, Any]:
    try:
        connector, invalidated = supplier_connectors.connector_manager.update_connector(
            connector_id,
            payload.model_dump(),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Supplier connector not found") from exc
    except RemoteFetchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    except supplier_connectors.ConnectorConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    feeds = xml_registry.sync_local_directory(FEEDS_DIR)
    epoch = session_store.current_epoch()
    if invalidated:
        _invalidate_default_analyze_cache(clear_supplier_index=True)
        epoch = session_store.bump_dataset_epoch("Supplier connector updated")
    return {
        "connector": connector,
        "connectors": supplier_connectors.connector_manager.list_connectors(),
        "feeds": feeds,
        "datasetEpoch": epoch,
    }


@protected_router.delete("/connectors/{connector_id}", dependencies=[Depends(require_admin)])
def delete_connector(connector_id: str) -> dict[str, Any]:
    try:
        deleted, data_changed = supplier_connectors.connector_manager.delete_connector(connector_id)
    except supplier_connectors.ConnectorConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Supplier connector not found")
    feeds = xml_registry.sync_local_directory(FEEDS_DIR)
    epoch = session_store.current_epoch()
    if data_changed:
        _invalidate_default_analyze_cache(clear_supplier_index=True)
        epoch = session_store.bump_dataset_epoch("Supplier connector removed")
    return {
        "deleted": True,
        "connectors": supplier_connectors.connector_manager.list_connectors(),
        "feeds": feeds,
        "datasetEpoch": epoch,
    }


@protected_router.post("/connectors/{connector_id}/refresh", dependencies=[Depends(require_admin)])
async def refresh_connector(
    connector_id: str,
    force: bool = Query(default=True),
) -> dict[str, Any]:
    try:
        connector, cached, _count = await supplier_connectors.connector_manager.refresh_connector(
            connector_id,
            force=force,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Supplier connector not found") from exc
    except RemoteFetchTooLargeError as exc:
        raise HTTPException(status_code=413, detail=exc.safe_message) from exc
    except RemoteFetchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    except supplier_connectors.ConnectorConfigError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    except supplier_connectors.ConnectorUpstreamError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.safe_message) from exc
    feeds = xml_registry.sync_local_directory(FEEDS_DIR)
    epoch = session_store.current_epoch()
    if not cached:
        _invalidate_default_analyze_cache(clear_supplier_index=True)
        epoch = session_store.bump_dataset_epoch("Supplier connector refreshed")
    return {
        "connector": connector,
        "connectors": supplier_connectors.connector_manager.list_connectors(),
        "feeds": feeds,
        "cached": cached,
        "datasetEpoch": epoch,
    }


@protected_router.get("/default")
def analyze_default(
    needs_order_only: bool = Query(default=True),
    cover_months: float = Query(default=1.0, ge=0.25, le=12.0),
    include_xml: bool = Query(default=True),
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> Response:
    debug_enabled = logger.isEnabledFor(logging.DEBUG)
    t_total_start = time.perf_counter() if debug_enabled else 0.0
    device_id, created = session_store.ensure_device_id(device_cookie)

    def _build_json_response(payload_bytes: bytes) -> Response:
        out = Response(content=payload_bytes, media_type="application/json")
        if created:
            _set_device_cookie(out, device_id)
        return out

    stock_sig, dict_sig, raw, epoch, active_filename = _current_stock_and_dict_sig()
    if stock_sig == ("missing",):
        raise HTTPException(status_code=404, detail="STOCKLEVELINFO.TXT not found in project root")

    t_xml_sync = time.perf_counter() if debug_enabled else 0.0
    supplier_connectors.connector_manager.sync_config()
    supplier_connectors.connector_manager.maybe_trigger_stale_refresh()
    feeds, feeds_sig = xml_registry.sync_local_directory_with_version(FEEDS_DIR)
    xml_sync_ms = (time.perf_counter() - t_xml_sync) * 1000.0 if debug_enabled else 0.0

    xml_sig = feeds_sig if include_xml else ()
    cache_key = (
        stock_sig,
        dict_sig,
        xml_sig,
        feeds_sig,
        epoch,
        active_filename,
        needs_order_only,
        cover_months,
        include_xml,
    )

    t_lookup = time.perf_counter() if debug_enabled else 0.0
    is_owner = False
    inflight_event: threading.Event | None = None
    start_generation = 0
    cached_bytes: bytes | None = None

    for _attempt in range(2):
        with _default_analyze_lock:
            cached_bytes = _default_analyze_cache.get(cache_key)
            if cached_bytes is not None:
                _default_analyze_cache.move_to_end(cache_key)
                break
            existing_event = _default_inflight.get(cache_key)
            if existing_event is None:
                inflight_event = threading.Event()
                _default_inflight[cache_key] = inflight_event
                start_generation = _default_cache_generation
                is_owner = True
                break
        existing_event.wait()

    if cached_bytes is not None:
        if debug_enabled:
            now = time.perf_counter()
            logger.debug(
                "GET /api/default cache=hit xml_sync_ms=%.2f cache_lookup_ms=%.2f total_ms=%.2f payload_bytes=%d",
                xml_sync_ms,
                (now - t_lookup) * 1000.0,
                (now - t_total_start) * 1000.0,
                len(cached_bytes),
            )
        return _build_json_response(cached_bytes)

    if not is_owner:
        with _default_analyze_lock:
            cached_bytes = _default_analyze_cache.get(cache_key)
            if cached_bytes is not None:
                _default_analyze_cache.move_to_end(cache_key)
        if cached_bytes is not None:
            return _build_json_response(cached_bytes)

    try:
        t_stock_read = time.perf_counter() if debug_enabled else 0.0
        stock_bytes = raw if raw is not None else DEFAULT_STOCK_FILE.read_bytes()
        stock_read_ms = (time.perf_counter() - t_stock_read) * 1000.0 if debug_enabled else 0.0

        t_xml_snap = time.perf_counter() if debug_enabled else 0.0
        if include_xml:
            feeds, xml_sig, supplier_items = xml_registry.snapshot()
            feeds_sig = xml_sig
            final_key = (
                stock_sig,
                dict_sig,
                xml_sig,
                feeds_sig,
                epoch,
                active_filename,
                needs_order_only,
                cover_months,
                include_xml,
            )
        else:
            supplier_items = None
            final_key = cache_key
        xml_snap_ms = (time.perf_counter() - t_xml_snap) * 1000.0 if debug_enabled else 0.0

        t_dict = time.perf_counter() if debug_enabled else 0.0
        config = load_dictionary()
        dict_load_ms = (time.perf_counter() - t_dict) * 1000.0 if debug_enabled else 0.0

        t_sup_idx = time.perf_counter() if debug_enabled else 0.0
        supplier_index = (
            get_or_build_supplier_match_index(supplier_items, config, cache_key=(xml_sig, dict_sig))
            if supplier_items
            else None
        )
        sup_idx_ms = (time.perf_counter() - t_sup_idx) * 1000.0 if debug_enabled else 0.0

        try:
            t_csv = time.perf_counter() if debug_enabled else 0.0
            df = load_stock_dataframe(stock_bytes)
            csv_parse_ms = (time.perf_counter() - t_csv) * 1000.0 if debug_enabled else 0.0

            analyze_timings: dict[str, float] | None = {} if debug_enabled else None
            t_analyze = time.perf_counter() if debug_enabled else 0.0
            computed = analyze_stock(
                df,
                needs_order_only=needs_order_only,
                cover_months=cover_months,
                supplier_items=supplier_items,
                config=config,
                supplier_index=supplier_index,
                timing_out=analyze_timings,
            )
            analyze_ms = (time.perf_counter() - t_analyze) * 1000.0 if debug_enabled else 0.0
        except (ValueError, csv.Error) as exc:
            raise HTTPException(status_code=400, detail=f"Invalid stock file: {exc}") from exc

        computed["loadedFeeds"] = feeds
        computed["datasetEpoch"] = epoch
        computed["activeStockName"] = active_filename

        t_json = time.perf_counter() if debug_enabled else 0.0
        json_bytes = json.dumps(computed, allow_nan=False, separators=(",", ":")).encode("utf-8")
        json_serialize_ms = (time.perf_counter() - t_json) * 1000.0 if debug_enabled else 0.0

        with _default_analyze_lock:
            if _default_cache_generation == start_generation:
                _default_analyze_cache[final_key] = json_bytes
                _default_analyze_cache.move_to_end(final_key)
                while len(_default_analyze_cache) > _DEFAULT_ANALYZE_CACHE_MAX:
                    _default_analyze_cache.popitem(last=False)

        if debug_enabled:
            logger.debug(
                "GET /api/default cache=miss stock_read_ms=%.2f csv_parse_ms=%.2f dict_load_ms=%.2f "
                "xml_sync_ms=%.2f xml_snapshot_ms=%.2f supplier_index_ms=%.2f analyze_ms=%.2f "
                "match_ms=%.2f group_ms=%.2f alt_ms=%.2f json_serialize_ms=%.2f total_ms=%.2f "
                "payload_bytes=%d items=%d supplier_items=%d",
                stock_read_ms,
                csv_parse_ms,
                dict_load_ms,
                xml_sync_ms,
                xml_snap_ms,
                sup_idx_ms,
                analyze_ms,
                (analyze_timings or {}).get("match_ms", 0.0),
                (analyze_timings or {}).get("group_ms", 0.0),
                (analyze_timings or {}).get("alt_ms", 0.0),
                json_serialize_ms,
                (time.perf_counter() - t_total_start) * 1000.0,
                len(json_bytes),
                len(computed["items"]),
                len(supplier_items) if supplier_items is not None else 0,
            )

        return _build_json_response(json_bytes)
    finally:
        if is_owner and inflight_event is not None:
            with _default_analyze_lock:
                if _default_inflight.get(cache_key) is inflight_event:
                    del _default_inflight[cache_key]
            inflight_event.set()


@protected_router.post("/analyze")
async def analyze_upload(
    response: Response,
    file: UploadFile = File(...),
    needs_order_only: bool = Query(default=True),
    cover_months: float = Query(default=1.0, ge=0.25, le=12.0),
    include_xml: bool = Query(default=True),
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> dict[str, Any]:
    device_id, created = session_store.ensure_device_id(device_cookie)
    if created:
        _set_device_cookie(response, device_id)

    raw = await read_upload_limited(file, MAX_STOCK_UPLOAD_BYTES)
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    filename = file.filename or "STOCKLEVELINFO.TXT"
    supplier_connectors.connector_manager.sync_config()
    feeds = xml_registry.sync_local_directory(FEEDS_DIR)
    supplier_items = xml_registry.all_items() if include_xml else None
    try:
        df = load_stock_dataframe(raw)
        result = analyze_stock(
            df,
            needs_order_only=needs_order_only,
            cover_months=cover_months,
            supplier_items=supplier_items,
        )
    except (ValueError, csv.Error) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid stock CSV: {exc}") from exc
    result["loadedFeeds"] = feeds

    session_store.set_active_stock(raw, filename)
    _invalidate_default_analyze_cache(clear_supplier_index=False)
    new_epoch = session_store.bump_dataset_epoch(f"New stock file uploaded: {filename}")
    result["datasetEpoch"] = new_epoch
    result["activeStockName"] = filename
    return result


@protected_router.post("/export", deprecated=True)
def export_csv(payload: ExportRequest) -> Response:
    try:
        zip_bytes = export_reorder_zip(payload.items)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": build_content_disposition(
                "reorder-export.zip", disposition="attachment", fallback="reorder-export.zip"
            )
        },
    )


@protected_router.get("/cart")
def get_cart(db: Session = Depends(get_db)) -> dict[str, Any]:
    return order_service.get_cart_response(db)


@protected_router.post("/cart/items")
def add_cart_items(
    payload: AddCartItemsRequest,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    confirmation = payload.confirmation.model_dump() if payload.confirmation else None
    if confirmation is not None:
        confirmation["confirmedBy"] = current_user.username
    result = order_service.add_cart_items(db, payload.items, confirmation=confirmation)
    session_store.broadcast({"type": "cart_updated"})
    return result


@protected_router.post("/cart/undo")
def undo_cart_items(
    payload: UndoCartRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cart = order_service.undo_cart_add(db, payload.deltas)
    session_store.broadcast({"type": "cart_updated"})
    return cart


@protected_router.patch("/cart/items/{item_id}")
def update_cart_item_qty(
    item_id: int,
    payload: UpdateCartQtyRequest,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cart = order_service.update_cart_item_qty(db, item_id, payload.orderedQty)
    session_store.broadcast({"type": "cart_updated"})
    return cart


@protected_router.delete("/cart/items/{item_id}")
def delete_cart_item(
    item_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cart = order_service.remove_cart_item(db, item_id)
    session_store.broadcast({"type": "cart_updated"})
    return cart


@protected_router.post("/cart/clear")
def clear_cart(db: Session = Depends(get_db)) -> dict[str, Any]:
    cart = order_service.clear_cart(db)
    session_store.broadcast({"type": "cart_updated"})
    return cart


@protected_router.get("/stock-import/defaults")
def get_stock_import_defaults() -> dict[str, Any]:
    supplier_connectors.connector_manager.sync_config()
    xml_registry.sync_local_directory(FEEDS_DIR)
    defaults = stock_import.load_stock_import_defaults()
    cat_idx = stock_import.get_active_catalog_index()

    known_map: dict[str, str] = {}
    for feed in xml_registry.summaries():
        sup_name = str(feed.get("supplierName") or "").strip()
        if sup_name:
            k, d = _normalize_supplier_for_export(sup_name)
            known_map.setdefault(k, d)
    for k, entry in (defaults.get("supplierCodes") or {}).items():
        if isinstance(entry, dict) and entry.get("supplierDisplay"):
            known_map.setdefault(k, str(entry["supplierDisplay"]))
    for sup_name in cat_idx.suppliers[:50]:
        k, d = _normalize_supplier_for_export(sup_name)
        known_map.setdefault(k, d)

    known_suppliers = [
        {"supplierKey": k, "supplierDisplay": d} for k, d in sorted(known_map.items(), key=lambda x: x[1].lower())
    ]
    return {
        "defaults": defaults,
        "categories": list(cat_idx.categories),
        "knownSuppliers": known_suppliers,
    }


@protected_router.put("/stock-import/defaults", dependencies=[Depends(require_admin)])
def update_stock_import_defaults(payload: StockImportDefaultsRequest) -> dict[str, Any]:
    saved = stock_import.save_stock_import_defaults(payload.model_dump())
    return {"defaults": saved}


@protected_router.get("/pricing/settings")
def get_pricing_settings() -> dict[str, Any]:
    raw_stock, _epoch, _filename = session_store.stock_snapshot()
    settings = pricing.load_pricing_settings()
    categories = pricing.list_known_pricing_categories(
        stock_bytes=raw_stock,
        default_stock_file=DEFAULT_STOCK_FILE,
        feeds_dir=FEEDS_DIR,
        settings=settings,
    )
    return {
        "settings": settings,
        "categories": categories,
        "roundingModes": list(pricing.ROUNDING_MODES),
    }


@protected_router.put("/pricing/settings", dependencies=[Depends(require_admin)])
def update_pricing_settings(payload: PricingSettingsRequest) -> dict[str, Any]:
    saved = pricing.save_pricing_settings(payload.model_dump())
    return {"settings": saved}


def _reject_nonfinite_json_constant(val: str) -> Any:
    raise ValueError(f"Non-standard JSON constant '{val}' is not allowed")


@protected_router.get("/suppliers/delivery-minimums")
def get_supplier_delivery_minimums(db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"minimums": supplier_settings.list_free_delivery_minimums(db)}


@protected_router.put(
    "/suppliers/delivery-minimums/{supplier_key}",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "freeDeliveryMin": {"type": ["number", "null"], "minimum": 0},
                            "supplierDisplay": {"type": ["string", "null"], "maxLength": 256},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        }
    },
)
async def put_supplier_delivery_minimum(
    supplier_key: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_body = await request.body()
    if not raw_body:
        raise HTTPException(status_code=400, detail="Request body is required")
    try:
        parsed = json.loads(raw_body, parse_constant=_reject_nonfinite_json_constant)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=422, detail="Payload must be a JSON object")

    unknown_keys = set(parsed.keys()) - {"freeDeliveryMin", "supplierDisplay"}
    if unknown_keys:
        raise HTTPException(status_code=422, detail=f"Unexpected field(s): {', '.join(sorted(unknown_keys))}")
    if "freeDeliveryMin" not in parsed:
        raise HTTPException(status_code=422, detail="freeDeliveryMin is required")

    supplier_display = parsed.get("supplierDisplay")
    if supplier_display is not None:
        if not isinstance(supplier_display, str):
            raise HTTPException(status_code=422, detail="supplierDisplay must be a string or null")
        if len(supplier_display) > 256:
            raise HTTPException(status_code=422, detail="supplierDisplay must not exceed 256 characters")

    normalized_key, setting, minimums = supplier_settings.upsert_free_delivery_minimum(
        db,
        supplier_key,
        parsed.get("freeDeliveryMin"),
        supplier_display=supplier_display,
    )
    session_store.broadcast({"type": "supplier_settings_updated"})
    return {
        "supplierKey": normalized_key,
        "setting": setting,
        "minimums": minimums,
    }


@protected_router.delete("/suppliers/delivery-minimums/{supplier_key}")
def delete_supplier_delivery_minimum(
    supplier_key: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    normalized_key, deleted, minimums = supplier_settings.delete_free_delivery_minimum(db, supplier_key)
    if deleted:
        session_store.broadcast({"type": "supplier_settings_updated"})
    return {
        "deleted": deleted,
        "supplierKey": normalized_key,
        "minimums": minimums,
    }


@protected_router.get("/cart/export-all-po")
def export_cart_all_po(db: Session = Depends(get_db)) -> Response:
    filename, zip_bytes = order_service.export_cart_all_po_zip(db)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": build_content_disposition(filename, disposition="attachment")},
    )


@protected_router.get("/cart/export-stock-import")
def export_cart_stock_import(db: Session = Depends(get_db)) -> Response:
    filename, csv_bytes = order_service.export_cart_stock_import_csv(db)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=cp1252",
        headers={"Content-Disposition": build_content_disposition(filename, disposition="attachment")},
    )


@protected_router.get("/cart/export-stock-import/{supplier_key}")
def export_cart_supplier_stock_import(
    supplier_key: str,
    db: Session = Depends(get_db),
) -> Response:
    filename, csv_bytes = order_service.export_cart_stock_import_csv(db, supplier_key=supplier_key)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=cp1252",
        headers={"Content-Disposition": build_content_disposition(filename, disposition="attachment")},
    )


@protected_router.post("/cart/checkout/{supplier_key}")
def checkout_supplier(
    supplier_key: str,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticket = order_service.checkout_supplier(db, supplier_key, actor_name=current_user.username)
    session_store.broadcast({"type": "cart_updated"})
    session_store.broadcast({"type": "orders_updated"})
    return {"ticket": ticket, "cart": order_service.get_cart_response(db)}


@protected_router.post("/cart/add-to-order/{supplier_key}/{ticket_id}")
def add_cart_to_existing_order(
    supplier_key: str,
    ticket_id: int,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    result = order_service.add_cart_to_ticket(db, supplier_key, ticket_id, actor_name=current_user.username)
    session_store.broadcast({"type": "cart_updated"})
    session_store.broadcast({"type": "orders_updated"})
    return {**result, "cart": order_service.get_cart_response(db)}


@protected_router.get("/orders")
def list_orders(db: Session = Depends(get_db)) -> dict[str, Any]:
    return order_service.get_orders_dashboard(db)


@protected_router.get("/orders/aggregate/all")
def get_all_on_order(db: Session = Depends(get_db)) -> dict[str, Any]:
    return order_service.get_all_on_order_detail(db)


@protected_router.get("/orders/aggregate/supplier/{supplier_key}")
def get_supplier_on_order(
    supplier_key: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return order_service.get_all_on_order_detail(db, supplier_key=supplier_key)


@protected_router.get("/orders/export-all-po")
def export_orders_all_po(
    scope: str = Query(default="active"),
    ticket_ids: list[int] | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    filename, zip_bytes = order_service.export_orders_all_po_zip(db, scope=scope, ticket_ids=ticket_ids)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": build_content_disposition(filename, disposition="attachment")},
    )


@protected_router.get("/orders/{ticket_id}")
def get_order_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return order_service.get_ticket_detail(db, ticket_id)


@protected_router.get("/orders/{ticket_id}/export-po")
def export_ticket_po(
    ticket_id: int,
    db: Session = Depends(get_db),
) -> Response:
    filename, csv_text = order_service.export_ticket_po_csv(db, ticket_id)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": build_content_disposition(filename, disposition="attachment")},
    )


@protected_router.get("/orders/{ticket_id}/export-stock-import")
def export_ticket_stock_import(
    ticket_id: int,
    db: Session = Depends(get_db),
) -> Response:
    filename, csv_bytes = order_service.export_ticket_stock_import_csv(db, ticket_id)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=cp1252",
        headers={"Content-Disposition": build_content_disposition(filename, disposition="attachment")},
    )


@protected_router.post("/orders/extract-po-number")
async def extract_po_number(file: UploadFile = File(...)) -> dict[str, str | None]:
    raw = await read_upload_limited(file, MAX_DOC_UPLOAD_BYTES)
    ext, _mime = validate_uploaded_document(file.filename or "po.pdf", file.content_type, raw)
    if ext != ".pdf":
        raise HTTPException(status_code=400, detail="Only PDF files are supported for PO extraction")
    po_number = order_service.extract_po_number_from_pdf(raw, file.filename or "")
    return {"poNumber": po_number}


@protected_router.post("/orders/{ticket_id}/documents/parse-preview")
async def preview_order_document_parse(
    ticket_id: int,
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
    doc_type: str = Form(...),
    is_revision: bool = Form(default=False),
    reconciliation_mode: str = Form(default="replace"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    incoming_files = [*(files or []), *([file] if file is not None else [])]
    if not incoming_files:
        raise HTTPException(status_code=400, detail="At least one document file is required")
    batch = await read_upload_batch_limited(
        incoming_files,
        max_files=MAX_DOC_BATCH_FILES,
        max_file_bytes=MAX_DOC_UPLOAD_BYTES,
        max_total_bytes=MAX_DOC_REQUEST_BYTES,
    )
    uploads: list[tuple[str, str | None, bytes]] = [
        (f.filename or "document.bin", f.content_type, raw) for f, raw in batch
    ]
    return order_service.preview_ticket_document_parse(
        db=db,
        ticket_id=ticket_id,
        uploads=uploads,
        doc_type=doc_type,
        is_revision=is_revision,
        reconciliation_mode=reconciliation_mode,
    )


@protected_router.post("/orders/{ticket_id}/documents")
async def upload_order_document(
    ticket_id: int,
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
    doc_type: str = Form(...),
    is_revision: bool = Form(default=False),
    label: str | None = Form(default=None),
    labels_json: str | None = Form(default=None),
    notes: str | None = Form(default=None),
    uploaded_by: str | None = Form(default=None),
    po_number: str | None = Form(default=None),
    reconciliation_json: str | None = Form(default=None),
    reconciliation_mode: str = Form(default="replace"),
    unexpected_lines_json: str | None = Form(default=None),
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    incoming_files = [*(files or []), *([file] if file is not None else [])]
    if not incoming_files:
        raise HTTPException(status_code=400, detail="At least one document file is required")

    def _reject_nonfinite_constant(val: str) -> Any:
        raise ValueError(f"Non-standard JSON constant '{val}' is not allowed")

    labels: list[str | None] = []
    if labels_json:
        try:
            parsed_labels = json.loads(labels_json, parse_constant=_reject_nonfinite_constant)
            if not isinstance(parsed_labels, list):
                raise ValueError("labels_json must be a JSON array")
            labels = [str(x).strip() if x is not None else None for x in parsed_labels]
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid labels_json") from exc

    reconciliation: list[dict[str, Any]] | None = None
    if reconciliation_json:
        try:
            parsed = json.loads(reconciliation_json, parse_constant=_reject_nonfinite_constant)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid reconciliation_json") from exc
        if not isinstance(parsed, list) or not all(isinstance(entry, dict) for entry in parsed):
            raise HTTPException(
                status_code=400,
                detail="reconciliation_json must be a JSON array of objects",
            )
        reconciliation = parsed

    unexpected_lines: list[dict[str, Any]] | None = None
    if unexpected_lines_json:
        try:
            parsed_unexpected = json.loads(unexpected_lines_json, parse_constant=_reject_nonfinite_constant)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid unexpected_lines_json") from exc
        if not isinstance(parsed_unexpected, list) or not all(isinstance(entry, dict) for entry in parsed_unexpected):
            raise HTTPException(
                status_code=400,
                detail="unexpected_lines_json must be a JSON array of objects",
            )
        unexpected_lines = parsed_unexpected

    batch = await read_upload_batch_limited(
        incoming_files,
        max_files=MAX_DOC_BATCH_FILES,
        max_file_bytes=MAX_DOC_UPLOAD_BYTES,
        max_total_bytes=MAX_DOC_REQUEST_BYTES,
    )
    uploads: list[tuple[str, str | None, bytes, str | None]] = []
    for idx, (f, raw) in enumerate(batch):
        item_label = labels[idx] if idx < len(labels) and labels[idx] else label
        uploads.append((f.filename or "document.bin", f.content_type, raw, item_label))

    _ = uploaded_by  # Server-bound identity overrides client-supplied uploader field
    ticket = order_service.upload_ticket_documents(
        db=db,
        ticket_id=ticket_id,
        uploads=uploads,
        doc_type=doc_type,
        is_revision=is_revision,
        notes=notes,
        uploaded_by=current_user.username,
        po_number=po_number,
        reconciliation=reconciliation,
        reconciliation_mode=reconciliation_mode,
        unexpected_lines=unexpected_lines,
    )
    session_store.broadcast({"type": "orders_updated"})
    return ticket


@protected_router.get("/orders/{ticket_id}/documents/{doc_id}")
def download_order_document(
    ticket_id: int,
    doc_id: int,
    db: Session = Depends(get_db),
) -> FileResponse:
    doc, path, media_type, disposition = order_service.get_document_download(db, ticket_id, doc_id)
    return FileResponse(
        path=path,
        media_type=media_type,
        headers={
            "Content-Disposition": build_content_disposition(
                doc.original_filename, disposition=disposition, fallback="document"
            ),
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@protected_router.post("/orders/{ticket_id}/cancel")
def cancel_order_ticket(
    ticket_id: int,
    payload: CancelTicketRequest | None = None,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticket = order_service.cancel_ticket(
        db,
        ticket_id,
        reason=payload.reason if payload else None,
        actor_name=current_user.username,
    )
    session_store.broadcast({"type": "orders_updated"})
    return ticket


@protected_router.delete("/orders/{ticket_id}")
def delete_order_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    order_service.delete_cancelled_ticket(db, ticket_id)
    session_store.broadcast({"type": "orders_updated"})
    return {"deleted": True}


@protected_router.post("/orders/{ticket_id}/resolve")
def resolve_action_ticket(
    ticket_id: int,
    payload: ResolveActionRequest | None = None,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticket = order_service.resolve_action_ticket(
        db,
        ticket_id,
        note=payload.note if payload else None,
        actor_name=current_user.username,
    )
    session_store.broadcast({"type": "orders_updated"})
    return ticket


@protected_router.post("/orders/{ticket_id}/discrepancies/acknowledge")
def acknowledge_ticket_discrepancies(
    ticket_id: int,
    payload: AcknowledgeDiscrepancyRequest,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticket = order_service.acknowledge_ticket_discrepancies(
        db=db,
        ticket_id=ticket_id,
        discrepancy_id=payload.discrepancyId,
        acknowledge_all=payload.acknowledgeAll,
        actor_name=current_user.username,
        note=payload.note,
    )
    session_store.broadcast({"type": "orders_updated"})
    return ticket


@protected_router.post("/orders/{ticket_id}/discrepancies/escalate")
def escalate_ticket_discrepancies(
    ticket_id: int,
    payload: EscalateDiscrepancyRequest | None = None,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticket = order_service.escalate_ticket_discrepancies(
        db=db,
        ticket_id=ticket_id,
        discrepancy_ids=payload.discrepancyIds if payload else None,
        actor_name=current_user.username,
        note=payload.note if payload else None,
    )
    session_store.broadcast({"type": "orders_updated"})
    return ticket


@protected_router.post("/orders/{ticket_id}/documents/rescan")
def rescan_order_documents(
    ticket_id: int,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    ticket = order_service.rescan_ticket_documents(db=db, ticket_id=ticket_id, actor_name=current_user.username)
    session_store.broadcast({"type": "orders_updated"})
    return ticket


@protected_router.post("/orders/{ticket_id}/readd-to-cart")
def readd_action_shortfall(
    ticket_id: int,
    current_user: User = Depends(require_auth),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    res = order_service.readd_shortfall_to_cart(db, ticket_id, actor_name=current_user.username)
    session_store.broadcast({"type": "cart_updated"})
    session_store.broadcast({"type": "orders_updated"})
    return res


app.include_router(public_router)
app.include_router(protected_router)


def _is_truthy_env(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def _get_frontend_dist_dir() -> Path:
    override = os.environ.get("FRONTEND_DIST_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return (PROJECT_ROOT / "frontend" / "dist").resolve()


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend_spa(full_path: str) -> Response:
    """Serve prebuilt frontend/dist assets and SPA fallback when SERVE_FRONTEND=true."""
    if not _is_truthy_env("SERVE_FRONTEND"):
        raise HTTPException(status_code=404, detail="Not Found")

    normalized = full_path.lstrip("/")
    if normalized == "api" or normalized.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not Found")

    dist_dir = _get_frontend_dist_dir().resolve()
    index_file = (dist_dir / "index.html").resolve()
    if not index_file.is_relative_to(dist_dir) or not index_file.is_file():
        raise HTTPException(
            status_code=503,
            detail="Frontend build not found; build frontend/dist or disable SERVE_FRONTEND.",
        )

    if "\x00" in full_path or "\\" in full_path:
        raise HTTPException(status_code=404, detail="Not Found")

    if normalized:
        try:
            candidate = resolve_contained_path(dist_dir, normalized, allow_subdirs=True, allow_base=False)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="Not Found") from exc
        if candidate.is_file():
            return FileResponse(path=candidate)

    return FileResponse(path=index_file, media_type="text/html")
