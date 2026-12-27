"""Pluggable REST/JSON supplier connector interface, TTL caching, secret redaction, and fault isolation."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import re
import threading
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

import app.db as db_module
from app.csv_feeds import _parse_csv_price, _parse_csv_stock_qty, _parse_float, _parse_image_url, _parse_int
from app.security import (
    DEFAULT_REMOTE_FETCH_MAX_REDIRECTS,
    RemoteFetchError,
    RemoteFetchTooLargeError,
    UnsafeRemoteUrlError,
    _parse_http_url,
    fetch_public_url_bytes,
    strip_url_for_log,
    validate_public_http_url,
)
from app.xml_feeds import XmlFeedRegistry, _atomic_write_bytes, xml_registry

logger = logging.getLogger(__name__)

MAX_CONNECTOR_ITEMS = 100_000
MAX_SAFE_INT_ABS = 10**12
MAX_DOT_PATH_SEGMENTS = 12
MAX_DOT_PATH_LEN = 128
MAX_ERROR_MESSAGE_LEN = 240
MAX_FIELD_MAPPING_ENTRIES = 20

MIN_CONNECTOR_MAX_BYTES = 1024
HARD_MAX_CONNECTOR_BYTES = 50 * 1024 * 1024
DEFAULT_CONNECTOR_MAX_BYTES = 10 * 1024 * 1024

MIN_CONNECTOR_TIMEOUT = 0.5
MAX_CONNECTOR_CONNECT_TIMEOUT = 30.0
DEFAULT_CONNECTOR_CONNECT_TIMEOUT = 5.0
MAX_CONNECTOR_READ_TIMEOUT = 60.0
DEFAULT_CONNECTOR_READ_TIMEOUT = 15.0

MIN_CONNECTOR_TTL_SECONDS = 10
MAX_CONNECTOR_TTL_SECONDS = 86_400
DEFAULT_CONNECTOR_TTL_SECONDS = 300

CONNECTOR_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}\Z")
AUTH_ENV_VAR_RE = re.compile(r"^SUPPLIER_API_[A-Z0-9_]{1,64}\Z")
HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]{1,64}\Z")
DOT_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_$-]{1,64}\Z")
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s'\"<>]+", re.IGNORECASE)

ALLOWED_CONNECTOR_TYPES = frozenset({"rest_json"})
ALLOWED_AUTH_MODES = frozenset({"none", "bearer", "api_key_header", "basic"})
DEFAULT_API_KEY_HEADER = "X-API-Key"

FORBIDDEN_AUTH_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "transfer-encoding",
        "connection",
        "keep-alive",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "origin",
        "referer",
        "x-forwarded-for",
        "x-real-ip",
        "x-requested-with",
        "accept",
    }
)

ALLOWED_FIELD_MAPPING_KEYS = frozenset(
    {
        "sku",
        "vendorCode",
        "description",
        "price",
        "stockQty",
        "stockBreakdown",
        "eta",
        "url",
        "imageUrl",
        "brand",
        "barcode",
        "category",
        "weight",
        "boxWidth",
        "boxLength",
        "boxHeight",
        "warranty",
    }
)

_DEFAULT_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "sku": ("sku", "code", "partNumber", "part_number", "stockCode", "productCode"),
    "vendorCode": ("vendorCode", "vendor_code", "mpn", "manufacturerCode"),
    "description": ("description", "name", "title", "productName", "product_name"),
    "price": ("price", "cost", "unitPrice", "unit_price", "sellingPrice", "selling_price"),
    "stockQty": ("stockQty", "stock_qty", "stock", "qty", "quantity", "onHand", "on_hand", "available"),
    "stockBreakdown": ("stockBreakdown", "stock_breakdown", "warehouses"),
    "eta": ("eta", "nextEta", "next_eta", "nextShipmentEta"),
    "url": ("url", "productUrl", "product_url", "link"),
    "imageUrl": ("imageUrl", "image_url", "image", "thumbnail", "img"),
    "brand": ("brand", "vendor", "manufacturer"),
    "barcode": ("barcode", "ean", "upc"),
    "category": ("category", "categories", "productType", "product_type"),
    "weight": ("weight",),
    "boxWidth": ("boxWidth", "box_width", "width"),
    "boxLength": ("boxLength", "box_length", "length"),
    "boxHeight": ("boxHeight", "box_height", "height"),
    "warranty": ("warranty",),
}


class ConnectorConfigError(ValueError):
    """Raised when supplier connector configuration or auth env var setup is invalid."""

    def __init__(self, safe_message: str, status_code: int = 400) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message
        self.status_code = status_code


class ConnectorUpstreamError(RuntimeError):
    """Raised when an upstream supplier REST API fails, times out, or returns invalid data."""

    def __init__(self, safe_message: str, status_code: int = 502) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message
        self.status_code = status_code


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_env_int(name: str, default: int, min_val: int, max_val: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(min_val, min(max_val, parsed))


def _get_env_float(name: str, default: float, min_val: float, max_val: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
    except (ValueError, OverflowError):
        return default
    if not math.isfinite(parsed):
        return default
    return max(min_val, min(max_val, parsed))


def get_connector_max_bytes() -> int:
    return _get_env_int(
        "SUPPLIER_CONNECTOR_MAX_BYTES",
        DEFAULT_CONNECTOR_MAX_BYTES,
        MIN_CONNECTOR_MAX_BYTES,
        HARD_MAX_CONNECTOR_BYTES,
    )


def get_connector_connect_timeout() -> float:
    return _get_env_float(
        "SUPPLIER_CONNECTOR_CONNECT_TIMEOUT",
        DEFAULT_CONNECTOR_CONNECT_TIMEOUT,
        MIN_CONNECTOR_TIMEOUT,
        MAX_CONNECTOR_CONNECT_TIMEOUT,
    )


def get_connector_read_timeout() -> float:
    return _get_env_float(
        "SUPPLIER_CONNECTOR_READ_TIMEOUT",
        DEFAULT_CONNECTOR_READ_TIMEOUT,
        MIN_CONNECTOR_TIMEOUT,
        MAX_CONNECTOR_READ_TIMEOUT,
    )


def get_connector_default_ttl_seconds() -> int:
    return _get_env_int(
        "SUPPLIER_CONNECTOR_DEFAULT_TTL_SECONDS",
        DEFAULT_CONNECTOR_TTL_SECONDS,
        MIN_CONNECTOR_TTL_SECONDS,
        MAX_CONNECTOR_TTL_SECONDS,
    )


_strip_url_query = strip_url_for_log


def sanitize_error_message(message: str, secrets: tuple[str, ...] = ()) -> str:
    """Scrub secret values, URL query strings/credentials, and control chars from error messages."""
    text = str(message or "").strip()
    if not text:
        return "Connector request failed"
    for secret in secrets:
        if secret and len(secret) >= 3:
            text = text.replace(secret, "[REDACTED]")
    text = _URL_IN_TEXT_RE.sub(lambda match: _strip_url_query(match.group(0)), text)
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > MAX_ERROR_MESSAGE_LEN:
        text = text[: MAX_ERROR_MESSAGE_LEN - 3].rstrip() + "..."
    return text or "Connector request failed"


def validate_connector_id(connector_id: str) -> str:
    if not isinstance(connector_id, str):
        raise ConnectorConfigError("Invalid connector identifier")
    cleaned = connector_id.strip().lower()
    if not CONNECTOR_ID_RE.match(cleaned):
        raise ConnectorConfigError("Invalid connector identifier")
    return cleaned


def validate_connector_endpoint_url(raw_url: str) -> str:
    """Validate connector endpoint URL for scheme, absence of embedded credentials, and SSRF safety."""
    parsed_clean = _parse_http_url(raw_url)
    if parsed_clean is None:
        raise UnsafeRemoteUrlError("URL must be a valid http:// or https:// address")
    parsed = urlparse(parsed_clean)
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeRemoteUrlError("Endpoint URL must not contain embedded credentials; use env var authentication")
    return validate_public_http_url(parsed_clean)


def validate_dot_path(raw_path: str, *, allow_empty: bool = True, field_name: str = "path") -> str:
    if not isinstance(raw_path, str):
        raise ConnectorConfigError(f"{field_name} must be a string")
    cleaned = raw_path.strip()
    if not cleaned:
        if allow_empty:
            return ""
        raise ConnectorConfigError(f"{field_name} must not be empty")
    if len(cleaned) > MAX_DOT_PATH_LEN:
        raise ConnectorConfigError(f"{field_name} exceeds maximum length ({MAX_DOT_PATH_LEN})")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ConnectorConfigError(f"{field_name} contains invalid characters")
    segments = cleaned.split(".")
    if len(segments) > MAX_DOT_PATH_SEGMENTS:
        raise ConnectorConfigError(f"{field_name} nesting exceeds maximum depth ({MAX_DOT_PATH_SEGMENTS})")
    for seg in segments:
        if not seg or not DOT_PATH_SEGMENT_RE.match(seg):
            raise ConnectorConfigError(f"{field_name} contains an invalid path segment")
    return ".".join(segments)


def validate_field_mapping(raw_mapping: Any) -> dict[str, str]:
    if raw_mapping is None:
        return {}
    if not isinstance(raw_mapping, dict):
        raise ConnectorConfigError("fieldMapping must be an object")
    if len(raw_mapping) > MAX_FIELD_MAPPING_ENTRIES:
        raise ConnectorConfigError("fieldMapping contains too many entries")
    cleaned: dict[str, str] = {}
    for raw_key, raw_path in raw_mapping.items():
        if not isinstance(raw_key, str) or raw_key not in ALLOWED_FIELD_MAPPING_KEYS:
            raise ConnectorConfigError(f"Unsupported fieldMapping key: {raw_key}")
        if raw_path is None:
            continue
        path = validate_dot_path(str(raw_path), allow_empty=True, field_name=f"fieldMapping.{raw_key}")
        if path:
            cleaned[raw_key] = path
    return cleaned


def validate_auth_config(
    auth_mode: str,
    auth_env_var: str | None,
    auth_header_name: str | None,
) -> tuple[str, str | None, str | None]:
    mode = (auth_mode or "none").strip().lower()
    if mode not in ALLOWED_AUTH_MODES:
        raise ConnectorConfigError(f"authMode must be one of: {', '.join(sorted(ALLOWED_AUTH_MODES))}")

    env_var = auth_env_var.strip() if isinstance(auth_env_var, str) else ""
    header_name = auth_header_name.strip() if isinstance(auth_header_name, str) else ""

    if mode == "none":
        if env_var:
            raise ConnectorConfigError("authEnvVar must be empty when authMode is 'none'")
        return mode, None, None

    if not env_var or not AUTH_ENV_VAR_RE.match(env_var):
        raise ConnectorConfigError(
            "authEnvVar must start with 'SUPPLIER_API_' and contain only uppercase letters, digits, and underscores"
        )

    if mode == "api_key_header":
        resolved_header = header_name or DEFAULT_API_KEY_HEADER
        if not HEADER_NAME_RE.match(resolved_header):
            raise ConnectorConfigError("authHeaderName must be a valid HTTP header name")
        if resolved_header.lower() in FORBIDDEN_AUTH_HEADERS:
            raise ConnectorConfigError(f"authHeaderName '{resolved_header}' is not allowed")
        return mode, env_var, resolved_header

    return mode, env_var, None


def validate_cache_ttl(raw_ttl: Any) -> int:
    if raw_ttl is None:
        return get_connector_default_ttl_seconds()
    if isinstance(raw_ttl, bool) or not isinstance(raw_ttl, int):
        raise ConnectorConfigError("cacheTtlSeconds must be an integer")
    if raw_ttl < MIN_CONNECTOR_TTL_SECONDS or raw_ttl > MAX_CONNECTOR_TTL_SECONDS:
        raise ConnectorConfigError(
            f"cacheTtlSeconds must be between {MIN_CONNECTOR_TTL_SECONDS} and {MAX_CONNECTOR_TTL_SECONDS}"
        )
    return raw_ttl


@dataclass(frozen=True)
class SupplierConnectorConfig:
    id: str
    name: str
    supplier_name: str
    connector_type: str
    enabled: bool
    endpoint_url: str
    items_path: str
    field_mapping: dict[str, str]
    auth_mode: str
    auth_env_var: str | None
    auth_header_name: str | None
    cache_ttl_seconds: int
    created_at: str
    updated_at: str

    def is_auth_configured(self) -> bool:
        if self.auth_mode == "none" or not self.auth_env_var:
            return False
        return bool(os.environ.get(self.auth_env_var, "").strip())

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "supplierName": self.supplier_name,
            "connectorType": self.connector_type,
            "enabled": self.enabled,
            "endpointUrl": self.endpoint_url,
            "itemsPath": self.items_path,
            "fieldMapping": dict(self.field_mapping),
            "authMode": self.auth_mode,
            "authEnvVar": self.auth_env_var,
            "authHeaderName": self.auth_header_name,
            "cacheTtlSeconds": self.cache_ttl_seconds,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }

    @classmethod
    def from_storage_dict(cls, raw: dict[str, Any]) -> "SupplierConnectorConfig":
        cid = validate_connector_id(str(raw.get("id") or ""))
        name = str(raw.get("name") or "").strip()[:120]
        supplier_name = str(raw.get("supplierName") or "").strip()[:120]
        if not name or not supplier_name:
            raise ConnectorConfigError("Connector name and supplierName are required")
        connector_type = str(raw.get("connectorType") or "rest_json").strip().lower()
        if connector_type not in ALLOWED_CONNECTOR_TYPES:
            raise ConnectorConfigError("Unsupported connectorType")
        enabled = bool(raw.get("enabled", True))
        endpoint_url = _parse_http_url(raw.get("endpointUrl"))
        if endpoint_url is None:
            raise ConnectorConfigError("Stored endpointUrl must be a valid http(s) URL")
        parsed = urlparse(endpoint_url)
        if parsed.username is not None or parsed.password is not None:
            raise ConnectorConfigError("Stored endpointUrl must not contain embedded credentials")
        items_path = validate_dot_path(str(raw.get("itemsPath") or ""), allow_empty=True, field_name="itemsPath")
        field_mapping = validate_field_mapping(raw.get("fieldMapping") or {})
        auth_mode, auth_env_var, auth_header_name = validate_auth_config(
            str(raw.get("authMode") or "none"),
            raw.get("authEnvVar"),
            raw.get("authHeaderName"),
        )
        cache_ttl_seconds = validate_cache_ttl(raw.get("cacheTtlSeconds"))
        created_at = str(raw.get("createdAt") or _utcnow_iso())
        updated_at = str(raw.get("updatedAt") or created_at)
        return cls(
            id=cid,
            name=name,
            supplier_name=supplier_name,
            connector_type=connector_type,
            enabled=enabled,
            endpoint_url=endpoint_url,
            items_path=items_path,
            field_mapping=field_mapping,
            auth_mode=auth_mode,
            auth_env_var=auth_env_var,
            auth_header_name=auth_header_name,
            cache_ttl_seconds=cache_ttl_seconds,
            created_at=created_at,
            updated_at=updated_at,
        )


@dataclass
class ConnectorRuntimeState:
    status: str = "idle"  # "idle" | "ok" | "error"
    item_count: int = 0
    has_cached_items: bool = False
    last_refresh_at: str | None = None
    last_attempt_at: str | None = None
    last_attempt_monotonic: float | None = None
    last_error: str | None = None
    in_flight: bool = False
    generation: int = 0
    attempt_seq: int = 0
    cached_items: list[dict[str, Any]] = field(default_factory=list)


def _build_redaction_hints(cfg: SupplierConnectorConfig) -> tuple[str, ...]:
    if not cfg.auth_env_var:
        return ()
    secret = os.environ.get(cfg.auth_env_var, "").strip()
    if not secret:
        return ()
    hints = [secret]
    if cfg.auth_mode == "basic" and ":" in secret:
        _user, password = secret.split(":", 1)
        if password:
            hints.append(password)
        hints.append(base64.b64encode(secret.encode("utf-8")).decode("ascii"))
    return tuple(hints)


def build_auth_headers(config: SupplierConnectorConfig) -> tuple[dict[str, str], tuple[str, ...]]:
    """Build outbound HTTP headers from env-var-referenced auth config. Never returns raw secrets in logs."""
    headers: dict[str, str] = {"Accept": "application/json"}
    if config.auth_mode == "none":
        return headers, ()
    if not config.auth_env_var or not AUTH_ENV_VAR_RE.match(config.auth_env_var):
        raise ConnectorConfigError("Invalid authentication environment variable configuration")

    secret = os.environ.get(config.auth_env_var, "")
    if not secret or not secret.strip():
        raise ConnectorConfigError("Configured authentication environment variable is missing or empty")
    secret = secret.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in secret):
        raise ConnectorConfigError("Authentication credential contains invalid characters")

    secrets_to_redact: list[str] = [secret]
    if config.auth_mode == "bearer":
        headers["Authorization"] = f"Bearer {secret}"
    elif config.auth_mode == "api_key_header":
        header_name = config.auth_header_name or DEFAULT_API_KEY_HEADER
        if not HEADER_NAME_RE.match(header_name) or header_name.lower() in FORBIDDEN_AUTH_HEADERS:
            raise ConnectorConfigError("Invalid authentication header name")
        headers[header_name] = secret
    elif config.auth_mode == "basic":
        if ":" not in secret:
            raise ConnectorConfigError("Basic auth environment variable must use username:password format")
        _user, password = secret.split(":", 1)
        if password:
            secrets_to_redact.append(password)
        encoded = base64.b64encode(secret.encode("utf-8")).decode("ascii")
        secrets_to_redact.append(encoded)
        headers["Authorization"] = f"Basic {encoded}"
    else:
        raise ConnectorConfigError("Unsupported authentication mode")

    return headers, tuple(secrets_to_redact)


def _get_dot_value(obj: Any, path: str) -> Any:
    if not path:
        return obj
    cur = obj
    for seg in path.split("."):
        if isinstance(cur, dict):
            if seg in cur:
                cur = cur[seg]
            else:
                return None
        elif isinstance(cur, list) and seg.isdigit():
            idx = int(seg)
            if 0 <= idx < len(cur):
                cur = cur[idx]
            else:
                return None
        else:
            return None
    return cur


def _extract_mapped_value(record: dict[str, Any], field_name: str, field_mapping: dict[str, str]) -> Any:
    explicit_path = field_mapping.get(field_name)
    if explicit_path:
        return _get_dot_value(record, explicit_path)
    for alias in _DEFAULT_FIELD_ALIASES.get(field_name, ()):
        if alias in record:
            return record[alias]
    # Case-insensitive fallback on top-level keys only for unmapped fields
    lower_aliases = {a.lower() for a in _DEFAULT_FIELD_ALIASES.get(field_name, ())}
    if lower_aliases:
        for k, v in record.items():
            if isinstance(k, str) and k.lower() in lower_aliases:
                return v
    return None


def _safe_str(value: Any, max_len: int) -> str | None:
    if value is None or isinstance(value, (bool, dict, list)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    text = str(value).strip()
    if not text:
        return None
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", " ", text).strip()
    if not cleaned:
        return None
    return cleaned[:max_len]


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, (bool, dict, list)):
        return None
    if isinstance(value, (int, float)):
        try:
            num = float(value)
        except (ValueError, TypeError, OverflowError):
            return None
        if not math.isfinite(num) or num < 0:
            return None
        return num
    if isinstance(value, str):
        parsed = _parse_csv_price(value)
        if parsed is not None:
            return parsed
        return _parse_float(value)
    return None


def _safe_nonneg_int(value: Any) -> int | None:
    if value is None or isinstance(value, (bool, dict, list)):
        return None
    if isinstance(value, (int, float)):
        try:
            num = float(value)
        except (ValueError, TypeError, OverflowError):
            return None
        if not math.isfinite(num) or num < 0 or num > MAX_SAFE_INT_ABS:
            return None
        return int(num)
    if isinstance(value, str):
        parsed = _parse_csv_stock_qty(value)
        if parsed is not None:
            return parsed if parsed <= MAX_SAFE_INT_ABS else None
        fallback = _parse_int(value)
        if fallback is None or fallback < 0 or fallback > MAX_SAFE_INT_ABS:
            return None
        return fallback
    return None


def _safe_stock_breakdown(value: Any) -> tuple[str | None, int | None]:
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, str):
        return _safe_str(value, 512), None
    if isinstance(value, dict):
        parts: list[str] = []
        total = 0
        has_qty = False
        for k, v in list(value.items())[:20]:
            label = _safe_str(k, 32)
            qty = _safe_nonneg_int(v)
            if label and qty is not None:
                parts.append(f"{label}: {qty}")
                total += qty
                has_qty = True
        if parts:
            return ", ".join(parts)[:512], (total if has_qty and total <= MAX_SAFE_INT_ABS else None)
    return None, None


def normalize_supplier_json_record(
    record: Any,
    supplier_name: str,
    field_mapping: dict[str, str],
) -> dict[str, Any] | None:
    """Normalize one REST/JSON supplier object into the shared SupplierItem dict schema."""
    if not isinstance(record, dict):
        return None

    sku = _safe_str(_extract_mapped_value(record, "sku", field_mapping), 256) or ""
    description = _safe_str(_extract_mapped_value(record, "description", field_mapping), 2000) or ""
    if not sku and not description:
        return None

    vendor_code = _safe_str(_extract_mapped_value(record, "vendorCode", field_mapping), 256) or sku or None
    breakdown_str, breakdown_total = _safe_stock_breakdown(
        _extract_mapped_value(record, "stockBreakdown", field_mapping)
    )
    stock_qty = _safe_nonneg_int(_extract_mapped_value(record, "stockQty", field_mapping))
    if stock_qty is None and breakdown_total is not None:
        stock_qty = breakdown_total

    raw_url = _safe_str(_extract_mapped_value(record, "url", field_mapping), 2048)
    raw_img = _safe_str(_extract_mapped_value(record, "imageUrl", field_mapping), 2048)

    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": vendor_code,
        "brand": _safe_str(_extract_mapped_value(record, "brand", field_mapping), 128),
        "barcode": _safe_str(_extract_mapped_value(record, "barcode", field_mapping), 64),
        "description": description or sku,
        "price": _safe_float(_extract_mapped_value(record, "price", field_mapping)),
        "stockQty": stock_qty,
        "stockBreakdown": breakdown_str,
        "eta": _safe_str(_extract_mapped_value(record, "eta", field_mapping), 64),
        "url": _parse_http_url(raw_url) if raw_url else None,
        "imageUrl": _parse_image_url(raw_img) if raw_img else None,
        "category": _safe_str(_extract_mapped_value(record, "category", field_mapping), 256),
        "weight": _safe_float(_extract_mapped_value(record, "weight", field_mapping)),
        "boxWidth": _safe_float(_extract_mapped_value(record, "boxWidth", field_mapping)),
        "boxLength": _safe_float(_extract_mapped_value(record, "boxLength", field_mapping)),
        "boxHeight": _safe_float(_extract_mapped_value(record, "boxHeight", field_mapping)),
        "warranty": _safe_nonneg_int(_extract_mapped_value(record, "warranty", field_mapping)),
    }


def parse_rest_json_payload(
    raw: bytes,
    *,
    supplier_name: str,
    items_path: str = "",
    field_mapping: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Decode and normalize a REST/JSON supplier payload with strict numeric and URL guards."""
    if not raw or not raw.strip():
        raise ConnectorUpstreamError("Supplier API returned an empty response")
    if b"\x00" in raw[:4096]:
        raise ConnectorUpstreamError("Supplier API returned binary data instead of JSON")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConnectorUpstreamError("Supplier API response is not valid UTF-8 JSON") from exc
    try:
        parsed = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ConnectorUpstreamError("Supplier API returned invalid JSON") from exc

    records = _get_dot_value(parsed, items_path) if items_path else parsed
    if not isinstance(records, list):
        raise ConnectorUpstreamError("Supplier API payload did not resolve to a JSON array")
    if len(records) > MAX_CONNECTOR_ITEMS:
        raise ConnectorUpstreamError(f"Supplier API returned too many records (max {MAX_CONNECTOR_ITEMS})")

    mapping = field_mapping or {}
    items: list[dict[str, Any]] = []
    for rec in records:
        normalized = normalize_supplier_json_record(rec, supplier_name, mapping)
        if normalized is not None:
            items.append(normalized)
    return items


class SupplierConnector(ABC):
    """Pluggable interface for external supplier catalog/stock integrations."""

    def __init__(self, config: SupplierConnectorConfig) -> None:
        self.config = config

    @property
    def connector_id(self) -> str:
        return self.config.id

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def supplier_name(self) -> str:
        return self.config.supplier_name

    @abstractmethod
    async def fetch_items(self) -> list[dict[str, Any]]:
        """Fetch and normalize supplier product dicts using the shared SupplierItem schema."""


class RestJsonSupplierConnector(SupplierConnector):
    """REST/JSON supplier API connector reusing #86 SSRF protections and httpx."""

    def __init__(
        self,
        config: SupplierConnectorConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        max_bytes: int | None = None,
        connect_timeout: float | None = None,
        read_timeout: float | None = None,
    ) -> None:
        super().__init__(config)
        self._transport = transport
        self._max_bytes = max_bytes if max_bytes is not None else get_connector_max_bytes()
        self._connect_timeout = connect_timeout if connect_timeout is not None else get_connector_connect_timeout()
        self._read_timeout = read_timeout if read_timeout is not None else get_connector_read_timeout()

    async def fetch_items(self) -> list[dict[str, Any]]:
        validated_url = validate_connector_endpoint_url(self.config.endpoint_url)
        headers, secrets = build_auth_headers(self.config)
        try:
            fetched = await fetch_public_url_bytes(
                validated_url,
                max_bytes=self._max_bytes,
                max_redirects=DEFAULT_REMOTE_FETCH_MAX_REDIRECTS,
                connect_timeout=self._connect_timeout,
                read_timeout=self._read_timeout,
                headers=headers,
                transport=self._transport,
            )
        except RemoteFetchTooLargeError:
            raise
        except UnsafeRemoteUrlError:
            raise
        except RemoteFetchError as exc:
            safe_msg = sanitize_error_message(exc.safe_message, secrets)
            raise ConnectorUpstreamError(safe_msg, status_code=502) from exc
        except Exception as exc:
            safe_msg = sanitize_error_message(f"Unexpected connector fetch error: {type(exc).__name__}", secrets)
            logger.warning("Connector %s fetch failed: %s", self.config.id, safe_msg)
            raise ConnectorUpstreamError("Failed to fetch data from supplier API", status_code=502) from exc

        try:
            return parse_rest_json_payload(
                fetched.data,
                supplier_name=self.config.supplier_name,
                items_path=self.config.items_path,
                field_mapping=self.config.field_mapping,
            )
        except ConnectorUpstreamError:
            raise
        except Exception as exc:
            safe_msg = sanitize_error_message(str(exc), secrets)
            logger.warning("Connector %s parse failed: %s", self.config.id, safe_msg)
            raise ConnectorUpstreamError("Failed to parse supplier API response", status_code=502) from exc


CONNECTOR_FACTORIES: dict[str, Callable[..., SupplierConnector]] = {
    "rest_json": RestJsonSupplierConnector,
}


def build_connector(
    config: SupplierConnectorConfig,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> SupplierConnector:
    factory = CONNECTOR_FACTORIES.get(config.connector_type)
    if factory is None:
        raise ConnectorConfigError(f"Unsupported connectorType: {config.connector_type}")
    return factory(config, transport=transport)


def _validate_and_build_config(
    payload: dict[str, Any],
    *,
    connector_id: str,
    created_at: str | None = None,
) -> SupplierConnectorConfig:
    if not isinstance(payload, dict):
        raise ConnectorConfigError("Connector payload must be an object")

    name = str(payload.get("name") or "").strip()[:120]
    supplier_name = str(payload.get("supplierName") or "").strip()[:120]
    if not name:
        raise ConnectorConfigError("name is required")
    if not supplier_name:
        raise ConnectorConfigError("supplierName is required")

    connector_type = str(payload.get("connectorType") or "rest_json").strip().lower()
    if connector_type not in ALLOWED_CONNECTOR_TYPES:
        raise ConnectorConfigError(f"connectorType must be one of: {', '.join(sorted(ALLOWED_CONNECTOR_TYPES))}")

    enabled = payload.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConnectorConfigError("enabled must be a boolean")

    raw_url = payload.get("endpointUrl")
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ConnectorConfigError("endpointUrl is required")
    endpoint_url = validate_connector_endpoint_url(raw_url.strip())

    items_path = validate_dot_path(str(payload.get("itemsPath") or ""), allow_empty=True, field_name="itemsPath")
    field_mapping = validate_field_mapping(payload.get("fieldMapping") or {})
    auth_mode, auth_env_var, auth_header_name = validate_auth_config(
        str(payload.get("authMode") or "none"),
        payload.get("authEnvVar"),
        payload.get("authHeaderName"),
    )
    cache_ttl_seconds = validate_cache_ttl(payload.get("cacheTtlSeconds"))
    now_iso = _utcnow_iso()
    return SupplierConnectorConfig(
        id=validate_connector_id(connector_id),
        name=name,
        supplier_name=supplier_name,
        connector_type=connector_type,
        enabled=enabled,
        endpoint_url=endpoint_url,
        items_path=items_path,
        field_mapping=field_mapping,
        auth_mode=auth_mode,
        auth_env_var=auth_env_var,
        auth_header_name=auth_header_name,
        cache_ttl_seconds=cache_ttl_seconds,
        created_at=created_at or now_iso,
        updated_at=now_iso,
    )


class SupplierConnectorManager:
    """Thread-safe manager for persisted supplier REST connector configs, TTL caching, and fault isolation."""

    def __init__(
        self,
        registry: XmlFeedRegistry = xml_registry,
        *,
        on_data_changed: Callable[[], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._registry = registry
        self._on_data_changed = on_data_changed
        self._configs: dict[str, SupplierConnectorConfig] = {}
        self._states: dict[str, ConnectorRuntimeState] = {}
        self._config_sig: tuple[int, int] | None = None
        self._global_generation = 0
        self._default_transport: httpx.AsyncBaseTransport | None = None
        self._config_path_override: Path | None = None

    def set_on_data_changed(self, callback: Callable[[], None] | None) -> None:
        with self._lock:
            self._on_data_changed = callback

    def set_config_path(self, path: Path | None) -> None:
        with self._lock:
            self._config_path_override = path
            self._config_sig = None

    def set_default_transport(self, transport: httpx.AsyncBaseTransport | None) -> None:
        with self._lock:
            self._default_transport = transport

    def _config_path(self) -> Path:
        return self._config_path_override or db_module.SUPPLIER_CONNECTORS_PATH

    def _notify_changed(self) -> None:
        cb = self._on_data_changed
        if cb is not None:
            cb()

    def _save_configs_unlocked(self, configs: dict[str, SupplierConnectorConfig]) -> None:
        path = self._config_path()
        payload = {"connectors": [cfg.to_storage_dict() for cfg in configs.values()]}
        raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
        _atomic_write_bytes(path, raw)
        try:
            stat = path.stat()
            self._config_sig = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            self._config_sig = None

    def sync_config(self) -> None:
        """Load persisted connector metadata when changed on disk; never performs network I/O."""
        with self._lock:
            path = self._config_path()
            if not path.exists():
                if self._configs:
                    for cid in list(self._configs.keys()):
                        self._registry.remove_api_feed(cid)
                    self._configs.clear()
                    self._states.clear()
                self._config_sig = None
                return

            try:
                stat = path.stat()
            except OSError:
                return
            sig = (stat.st_mtime_ns, stat.st_size)
            if self._config_sig == sig:
                return

            try:
                parsed = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning("Failed to read supplier connectors config %s: %s", path.name, type(exc).__name__)
                self._config_sig = sig
                return

            raw_list = parsed.get("connectors", []) if isinstance(parsed, dict) else []
            if not isinstance(raw_list, list):
                logger.warning("Invalid supplier connectors config format in %s", path.name)
                self._config_sig = sig
                return

            loaded: dict[str, SupplierConnectorConfig] = {}
            for entry in raw_list:
                if not isinstance(entry, dict):
                    continue
                try:
                    cfg = SupplierConnectorConfig.from_storage_dict(entry)
                except ConnectorConfigError as exc:
                    logger.warning("Skipping invalid stored connector config: %s", sanitize_error_message(str(exc)))
                    continue
                loaded[cfg.id] = cfg

            # Drop removed or disabled connectors from registry
            for old_id in list(self._configs.keys()):
                if old_id not in loaded:
                    self._registry.remove_api_feed(old_id)
                    self._states.pop(old_id, None)

            for cid, cfg in loaded.items():
                prev = self._configs.get(cid)
                state = self._states.get(cid)
                if state is None:
                    self._states[cid] = ConnectorRuntimeState()
                elif prev is not None and (
                    cfg.enabled != prev.enabled
                    or cfg.endpoint_url != prev.endpoint_url
                    or cfg.supplier_name != prev.supplier_name
                    or cfg.items_path != prev.items_path
                    or cfg.field_mapping != prev.field_mapping
                    or cfg.auth_mode != prev.auth_mode
                    or cfg.auth_env_var != prev.auth_env_var
                    or cfg.auth_header_name != prev.auth_header_name
                ):
                    state.generation += 1
                    state.cached_items = []
                    state.has_cached_items = False
                    state.item_count = 0
                    state.last_refresh_at = None
                    state.last_attempt_at = None
                    state.last_attempt_monotonic = None
                    state.last_error = None
                    state.status = "idle"
                    self._registry.remove_api_feed(cid)
                if not cfg.enabled:
                    self._registry.remove_api_feed(cid)

            self._configs = loaded
            self._config_sig = sig

    def _serialize_unlocked(self, cfg: SupplierConnectorConfig) -> dict[str, Any]:
        state = self._states.get(cfg.id) or ConnectorRuntimeState()
        return {
            "id": cfg.id,
            "name": cfg.name,
            "supplierName": cfg.supplier_name,
            "connectorType": cfg.connector_type,
            "enabled": cfg.enabled,
            "endpointUrl": cfg.endpoint_url,
            "itemsPath": cfg.items_path,
            "fieldMapping": dict(cfg.field_mapping),
            "authMode": cfg.auth_mode,
            "authEnvVar": cfg.auth_env_var,
            "authHeaderName": cfg.auth_header_name,
            "authConfigured": cfg.is_auth_configured(),
            "cacheTtlSeconds": cfg.cache_ttl_seconds,
            "status": state.status,
            "itemCount": state.item_count,
            "hasCachedItems": state.has_cached_items,
            "lastRefreshAt": state.last_refresh_at,
            "lastError": state.last_error,
            "createdAt": cfg.created_at,
            "updatedAt": cfg.updated_at,
        }

    def list_connectors(self) -> list[dict[str, Any]]:
        with self._lock:
            self.sync_config()
            return [
                self._serialize_unlocked(cfg)
                for cfg in sorted(self._configs.values(), key=lambda c: (c.supplier_name.lower(), c.name.lower()))
            ]

    def get_connector(self, connector_id: str) -> dict[str, Any] | None:
        cid = validate_connector_id(connector_id)
        with self._lock:
            self.sync_config()
            cfg = self._configs.get(cid)
            if cfg is None:
                return None
            return self._serialize_unlocked(cfg)

    def create_connector(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.sync_config()
            cid = f"conn_{uuid.uuid4().hex[:12]}"
            while cid in self._configs:
                cid = f"conn_{uuid.uuid4().hex[:12]}"
            cfg = _validate_and_build_config(payload, connector_id=cid)
            next_configs = dict(self._configs)
            next_configs[cid] = cfg
            self._save_configs_unlocked(next_configs)
            self._configs = next_configs
            self._states[cid] = ConnectorRuntimeState()
            return self._serialize_unlocked(cfg)

    def update_connector(self, connector_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        cid = validate_connector_id(connector_id)
        with self._lock:
            self.sync_config()
            existing = self._configs.get(cid)
            if existing is None:
                raise KeyError(cid)
            cfg = _validate_and_build_config(payload, connector_id=cid, created_at=existing.created_at)
            data_invalidated = (
                cfg.enabled != existing.enabled
                or cfg.endpoint_url != existing.endpoint_url
                or cfg.supplier_name != existing.supplier_name
                or cfg.items_path != existing.items_path
                or cfg.field_mapping != existing.field_mapping
                or cfg.auth_mode != existing.auth_mode
                or cfg.auth_env_var != existing.auth_env_var
                or cfg.auth_header_name != existing.auth_header_name
            )
            next_configs = dict(self._configs)
            next_configs[cid] = cfg
            self._save_configs_unlocked(next_configs)
            self._configs = next_configs
            state = self._states.setdefault(cid, ConnectorRuntimeState())
            state.generation += 1
            if data_invalidated:
                state.cached_items = []
                state.has_cached_items = False
                state.item_count = 0
                state.last_refresh_at = None
                state.last_attempt_at = None
                state.last_attempt_monotonic = None
                state.last_error = None
                state.status = "idle"
                self._registry.remove_api_feed(cid)
            else:
                self._registry.update_api_feed_metadata(
                    cid,
                    name=cfg.name,
                    supplier_name=cfg.supplier_name,
                    auth_configured=cfg.is_auth_configured(),
                    cache_ttl_seconds=cfg.cache_ttl_seconds,
                    last_error=state.last_error,
                )
            serialized = self._serialize_unlocked(cfg)
        if data_invalidated:
            self._notify_changed()
        return serialized, data_invalidated

    def delete_connector(self, connector_id: str) -> tuple[bool, bool]:
        cid = validate_connector_id(connector_id)
        with self._lock:
            self.sync_config()
            existing = self._configs.get(cid)
            if existing is None:
                return False, False
            was_enabled = existing.enabled
            next_configs = dict(self._configs)
            del next_configs[cid]
            self._save_configs_unlocked(next_configs)
            self._configs = next_configs
            state = self._states.pop(cid, None)
            had_cached_items = bool(state is not None and (state.has_cached_items or state.item_count > 0))
            if state is not None:
                state.generation += 1
            removed_feed = self._registry.remove_api_feed(cid)
            data_changed = was_enabled or had_cached_items or removed_feed
        if removed_feed:
            self._notify_changed()
        return True, data_changed

    def _is_ttl_fresh_unlocked(self, cfg: SupplierConnectorConfig, state: ConnectorRuntimeState) -> bool:
        if state.last_attempt_monotonic is None:
            return False
        return (time.monotonic() - state.last_attempt_monotonic) < cfg.cache_ttl_seconds

    async def refresh_connector(
        self,
        connector_id: str,
        *,
        force: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[dict[str, Any], bool, int]:
        """
        Fetch and cache items for a connector.
        Returns (sanitized_connector, served_from_cache, item_count).
        """
        return await self._refresh_connector_impl(
            connector_id,
            force=force,
            transport=transport,
            already_claimed=False,
        )

    async def _refresh_connector_impl(
        self,
        connector_id: str,
        *,
        force: bool,
        transport: httpx.AsyncBaseTransport | None,
        already_claimed: bool,
        expected_global_gen: int | None = None,
        expected_conn_gen: int | None = None,
    ) -> tuple[dict[str, Any], bool, int]:
        cid = validate_connector_id(connector_id)
        with self._lock:
            self.sync_config()
            cfg = self._configs.get(cid)
            if cfg is None:
                raise KeyError(cid)
            if not cfg.enabled:
                if already_claimed and cid in self._states:
                    self._states[cid].in_flight = False
                raise ConnectorConfigError("Connector is disabled")
            state = self._states.setdefault(cid, ConnectorRuntimeState())
            if expected_global_gen is not None and self._global_generation != expected_global_gen:
                return self._serialize_unlocked(cfg), True, state.item_count
            if expected_conn_gen is not None and state.generation != expected_conn_gen:
                return self._serialize_unlocked(cfg), True, state.item_count
            if not force and self._is_ttl_fresh_unlocked(cfg, state):
                if already_claimed:
                    state.in_flight = False
                return self._serialize_unlocked(cfg), True, state.item_count
            if not already_claimed and state.in_flight and not force:
                return self._serialize_unlocked(cfg), True, state.item_count
            state.in_flight = True
            state.attempt_seq += 1
            global_gen = self._global_generation
            conn_gen = state.generation
            attempt_seq = state.attempt_seq
            active_transport = transport if transport is not None else self._default_transport

        now_iso = _utcnow_iso()
        now_mono = time.monotonic()
        secrets_hint = _build_redaction_hints(cfg)

        try:
            connector = build_connector(cfg, transport=active_transport)
            items = await connector.fetch_items()
        except (UnsafeRemoteUrlError, RemoteFetchTooLargeError, ConnectorConfigError, ConnectorUpstreamError) as exc:
            safe_err = sanitize_error_message(getattr(exc, "safe_message", str(exc)), secrets_hint)
            with self._lock:
                cur_state = self._states.get(cid)
                if (
                    self._global_generation == global_gen
                    and cur_state is not None
                    and cur_state.generation == conn_gen
                    and cur_state.attempt_seq == attempt_seq
                ):
                    cur_state.in_flight = False
                    cur_state.status = "error"
                    cur_state.last_error = safe_err
                    cur_state.last_attempt_at = now_iso
                    cur_state.last_attempt_monotonic = now_mono
                    if cur_state.has_cached_items:
                        self._registry.update_api_feed_metadata(
                            cid,
                            status="error",
                            last_error=safe_err,
                            auth_configured=cfg.is_auth_configured(),
                            cache_ttl_seconds=cfg.cache_ttl_seconds,
                        )
            raise
        except Exception as exc:
            safe_err = sanitize_error_message(f"Connector refresh failed: {type(exc).__name__}", secrets_hint)
            logger.warning("Unexpected connector refresh failure id=%s: %s", cid, safe_err)
            with self._lock:
                cur_state = self._states.get(cid)
                if (
                    self._global_generation == global_gen
                    and cur_state is not None
                    and cur_state.generation == conn_gen
                    and cur_state.attempt_seq == attempt_seq
                ):
                    cur_state.in_flight = False
                    cur_state.status = "error"
                    cur_state.last_error = safe_err
                    cur_state.last_attempt_at = now_iso
                    cur_state.last_attempt_monotonic = now_mono
            raise ConnectorUpstreamError("Failed to refresh supplier API connector", status_code=502) from exc

        updated = False
        with self._lock:
            cur_cfg = self._configs.get(cid)
            cur_state = self._states.get(cid)
            if (
                self._global_generation == global_gen
                and cur_cfg is not None
                and cur_cfg.enabled
                and cur_state is not None
                and cur_state.generation == conn_gen
                and cur_state.attempt_seq == attempt_seq
            ):
                cur_state.in_flight = False
                cur_state.status = "ok"
                cur_state.last_error = None
                cur_state.last_refresh_at = now_iso
                cur_state.last_attempt_at = now_iso
                cur_state.last_attempt_monotonic = now_mono
                cur_state.cached_items = list(items)
                cur_state.has_cached_items = True
                cur_state.item_count = len(items)
                if items:
                    self._registry.upsert_api_feed(
                        cid,
                        cur_cfg.name,
                        cur_cfg.supplier_name,
                        items,
                        status="ok",
                        last_refresh_at=now_iso,
                        last_error=None,
                        auth_configured=cur_cfg.is_auth_configured(),
                        cache_ttl_seconds=cur_cfg.cache_ttl_seconds,
                    )
                else:
                    self._registry.remove_api_feed(cid)
                updated = True
                serialized = self._serialize_unlocked(cur_cfg)
            else:
                if cur_state is not None and cur_state.generation == conn_gen and cur_state.attempt_seq == attempt_seq:
                    cur_state.in_flight = False
                serialized = self._serialize_unlocked(cur_cfg or cfg)

        if updated:
            self._notify_changed()
        return serialized, False, len(items)

    def _run_background_refresh(
        self,
        connector_id: str,
        global_gen: int,
        conn_gen: int,
        claimed_seq: int,
    ) -> None:
        try:
            asyncio.run(
                self._refresh_connector_impl(
                    connector_id,
                    force=False,
                    transport=None,
                    already_claimed=True,
                    expected_global_gen=global_gen,
                    expected_conn_gen=conn_gen,
                )
            )
        except Exception as exc:
            with self._lock:
                cfg = self._configs.get(connector_id)
                secrets_hint = _build_redaction_hints(cfg) if cfg is not None else ()
            logger.warning(
                "Background connector refresh degraded id=%s: %s",
                connector_id,
                sanitize_error_message(getattr(exc, "safe_message", type(exc).__name__), secrets_hint),
            )
        finally:
            with self._lock:
                state = self._states.get(connector_id)
                if (
                    self._global_generation == global_gen
                    and state is not None
                    and state.generation == conn_gen
                    and state.attempt_seq == claimed_seq
                ):
                    state.in_flight = False

    def maybe_trigger_stale_refresh(self) -> None:
        """Non-blocking check: spawn single-flight background refresh daemon threads for expired enabled connectors."""
        to_spawn: list[tuple[str, int, int, int]] = []
        with self._lock:
            self.sync_config()
            for cid, cfg in self._configs.items():
                if not cfg.enabled:
                    continue
                state = self._states.setdefault(cid, ConnectorRuntimeState())
                if state.in_flight or self._is_ttl_fresh_unlocked(cfg, state):
                    continue
                state.in_flight = True
                state.attempt_seq += 1
                to_spawn.append((cid, self._global_generation, state.generation, state.attempt_seq))

        for cid, g_gen, c_gen, seq in to_spawn:
            try:
                thread = threading.Thread(
                    target=self._run_background_refresh,
                    args=(cid, g_gen, c_gen, seq),
                    name=f"connector-refresh-{cid}",
                    daemon=True,
                )
                thread.start()
            except RuntimeError:
                with self._lock:
                    state = self._states.get(cid)
                    if (
                        self._global_generation == g_gen
                        and state is not None
                        and state.generation == c_gen
                        and state.attempt_seq == seq
                    ):
                        state.in_flight = False

    def reset(self) -> None:
        """Clear in-memory connector state and invalidate any in-flight background refreshes (for tests/shutdown)."""
        with self._lock:
            self._global_generation += 1
            for cid in list(self._configs.keys()):
                self._registry.remove_api_feed(cid)
            for cid in list(self._states.keys()):
                self._registry.remove_api_feed(cid)
            self._configs.clear()
            self._states.clear()
            self._config_sig = None
            self._default_transport = None


connector_manager = SupplierConnectorManager(registry=xml_registry)
