"""Shared security helpers: SSRF guard, URL parsing, path containment, CSV neutralization, and upload validation."""

from __future__ import annotations

import ipaddress
import logging
import math
import re
import socket
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlparse, urlunparse

import httpx
from fastapi import HTTPException

logger = logging.getLogger(__name__)

DEFAULT_REMOTE_FETCH_MAX_BYTES = 100 * 1024 * 1024  # 100 MB
DEFAULT_REMOTE_FETCH_MAX_REDIRECTS = 3
DEFAULT_REMOTE_CONNECT_TIMEOUT = 10.0
DEFAULT_REMOTE_READ_TIMEOUT = 30.0

ALLOWED_DOC_EXTENSIONS = frozenset({".pdf", ".csv", ".xlsx", ".png", ".jpg", ".jpeg", ".webp"})
ALLOWED_DOC_MIMES_BY_EXT: dict[str, frozenset[str]] = {
    ".pdf": frozenset({"application/pdf", "application/x-pdf", "application/octet-stream", ""}),
    ".csv": frozenset(
        {
            "text/csv",
            "application/csv",
            "text/plain",
            "application/vnd.ms-excel",
            "application/octet-stream",
            "",
        }
    ),
    ".xlsx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/octet-stream",
            "",
        }
    ),
    ".png": frozenset({"image/png", "application/octet-stream", ""}),
    ".jpg": frozenset({"image/jpeg", "image/jpg", "image/pjpeg", "application/octet-stream", ""}),
    ".jpeg": frozenset({"image/jpeg", "image/jpg", "image/pjpeg", "application/octet-stream", ""}),
    ".webp": frozenset({"image/webp", "application/octet-stream", ""}),
}
CANONICAL_DOC_MIME_BY_EXT: dict[str, str] = {
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
SAFE_INLINE_MIME_BY_EXT: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
SAFE_ATTACHMENT_MIME_BY_EXT: dict[str, str] = {
    ".csv": "text/csv; charset=utf-8",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

_FORMULA_TRIGGER_PREFIXES = ("=", "+", "@", "\t", "\r")
_SAFE_NEGATIVE_NUMBER_RE = re.compile(r"^\s*-\d+(?:\.\d+)?\s*$")
_DISALLOWED_CSV_HTML_PREFIXES = (b"<!doctype", b"<html", b"<svg", b"<script", b"<?xml")


class RemoteFetchError(ValueError):
    """Sanitized remote fetch error safe to surface in API responses."""

    def __init__(self, safe_message: str, status_code: int = 400) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message
        self.status_code = status_code


class UnsafeRemoteUrlError(RemoteFetchError):
    """Raised when a URL fails scheme, hostname, DNS, IP, or redirect SSRF checks."""


class RemoteFetchTooLargeError(RemoteFetchError):
    """Raised when a remote response exceeds the configured byte limit."""

    def __init__(self, safe_message: str = "Remote response exceeds maximum allowed size") -> None:
        super().__init__(safe_message, status_code=413)


class DocumentSecurityError(ValueError):
    """Raised when document parsing/validation triggers a security or resource limit."""

    def __init__(self, safe_message: str, status_code: int = 400) -> None:
        super().__init__(safe_message)
        self.safe_message = safe_message
        self.status_code = status_code


def parse_http_url(raw: Any) -> str | None:
    """Validate an external product/image URL, strictly allowing http(s) with non-empty netloc."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return None
    try:
        parsed = urlparse(cleaned)
        _ = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    if not parsed.netloc or not parsed.hostname:
        return None
    return cleaned


_parse_http_url = parse_http_url


def _is_disallowed_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        return True
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None and _is_disallowed_ip(ip.ipv4_mapped):
            return True
        if ip.sixtofour is not None and _is_disallowed_ip(ip.sixtofour):
            return True
        if ip.teredo is not None and (_is_disallowed_ip(ip.teredo[0]) or _is_disallowed_ip(ip.teredo[1])):
            return True
    return False


def validate_public_http_url(raw_url: str) -> str:
    """
    Validate that raw_url is http(s) and resolves only to public global IP addresses.
    Rejects loopback, private RFC 1918/4193, link-local/metadata, multicast, reserved,
    and unspecified addresses.
    """
    url = parse_http_url(raw_url)
    if url is None:
        raise UnsafeRemoteUrlError("URL must be a valid http:// or https:// address")

    parsed = urlparse(url)
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname or hostname == "localhost" or hostname.endswith(".localhost"):
        raise UnsafeRemoteUrlError("Remote host is not allowed")

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        logger.warning("DNS lookup failed for remote URL host=%s: %s", hostname, exc)
        raise UnsafeRemoteUrlError("Could not resolve remote host") from exc

    if not addr_infos:
        raise UnsafeRemoteUrlError("Could not resolve remote host")

    for info in addr_infos:
        sockaddr = info[4]
        raw_ip = str(sockaddr[0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            logger.warning("Invalid resolved IP %r for host=%s", raw_ip, hostname)
            raise UnsafeRemoteUrlError("Remote host resolved to an invalid address") from exc
        if _is_disallowed_ip(ip):
            logger.warning("Blocked SSRF target host=%s resolved_ip=%s", hostname, raw_ip)
            raise UnsafeRemoteUrlError("Remote URL resolves to a disallowed network address")

    return url


_SAFE_REDIRECT_HEADERS = frozenset({"accept", "accept-encoding", "accept-language", "cache-control", "user-agent"})


def strip_url_for_log(url: str) -> str:
    """Return scheme://host[:port]/path with userinfo, query string, and fragment stripped."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return "[invalid-url]"
    if not parsed.scheme or not parsed.hostname:
        return "[invalid-url]"
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parsed.port
    except ValueError:
        port = None
    netloc = f"{host}:{port}" if port else host
    return urlunparse((parsed.scheme, netloc, parsed.path or "/", "", "", ""))


def _url_origin(url: str) -> tuple[str, str, int]:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    port = parsed.port or (443 if scheme == "https" else 80)
    return scheme, host, port


def _has_sensitive_headers(headers: dict[str, str] | None) -> bool:
    if not headers:
        return False
    return any(k.lower() not in _SAFE_REDIRECT_HEADERS for k in headers)


def _strip_sensitive_headers(headers: dict[str, str] | None) -> dict[str, str] | None:
    if not headers:
        return None
    kept = {k: v for k, v in headers.items() if k.lower() in _SAFE_REDIRECT_HEADERS}
    return kept or None


@dataclass(frozen=True)
class FetchedRemoteResponse:
    """Bounded response payload returned by fetch_public_url_bytes."""

    data: bytes
    content_type: str | None
    final_url: str
    status_code: int


async def fetch_public_url_bytes(
    url: str,
    *,
    max_bytes: int | None = None,
    max_redirects: int = DEFAULT_REMOTE_FETCH_MAX_REDIRECTS,
    connect_timeout: float = DEFAULT_REMOTE_CONNECT_TIMEOUT,
    read_timeout: float = DEFAULT_REMOTE_READ_TIMEOUT,
    headers: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FetchedRemoteResponse:
    """
    SSRF-safe remote GET fetcher:
    - Enforces http/https and validates resolved IPs before every connection and redirect hop.
    - Disables automatic redirect following; validates up to max_redirects hops manually.
    - Streams response bytes with separate connect/read timeouts and aborts if max_bytes is exceeded.
    """
    byte_cap = DEFAULT_REMOTE_FETCH_MAX_BYTES if max_bytes is None else max_bytes
    current_url = validate_public_http_url(url)
    current_headers = dict(headers) if headers is not None else None
    timeout = httpx.Timeout(connect=connect_timeout, read=read_timeout, write=10.0, pool=10.0)
    client_kwargs: dict[str, Any] = {"timeout": timeout, "follow_redirects": False}
    if transport is not None:
        client_kwargs["transport"] = transport

    try:
        async with httpx.AsyncClient(**client_kwargs) as client:
            for hop in range(max_redirects + 1):
                current_url = validate_public_http_url(current_url)
                async with client.stream("GET", current_url, headers=current_headers) as resp:
                    if resp.status_code in {301, 302, 303, 307, 308}:
                        location = resp.headers.get("location")
                        if not location:
                            raise UnsafeRemoteUrlError("Remote server returned an empty redirect")
                        if hop >= max_redirects:
                            raise UnsafeRemoteUrlError("Remote URL exceeded maximum redirect limit")
                        next_url = urljoin(current_url, location)
                        parsed_next = urlparse(next_url)
                        if parsed_next.username is not None or parsed_next.password is not None:
                            raise UnsafeRemoteUrlError("Redirect URL must not contain embedded credentials")
                        next_url = validate_public_http_url(next_url)
                        prev_origin = _url_origin(current_url)
                        next_origin = _url_origin(next_url)
                        if prev_origin[0] == "https" and next_origin[0] == "http":
                            if _has_sensitive_headers(current_headers):
                                raise UnsafeRemoteUrlError(
                                    "Refusing insecure redirect downgrade with authentication headers"
                                )
                        if prev_origin != next_origin and _has_sensitive_headers(current_headers):
                            logger.warning(
                                "Stripped sensitive headers on cross-origin redirect to %s",
                                strip_url_for_log(next_url),
                            )
                            current_headers = _strip_sensitive_headers(current_headers)
                        current_url = next_url
                        continue

                    resp.raise_for_status()

                    content_length = resp.headers.get("content-length")
                    if content_length:
                        stripped_len = content_length.strip()
                        if stripped_len.isdigit() and int(stripped_len) > byte_cap:
                            raise RemoteFetchTooLargeError()

                    buf = bytearray()
                    async for chunk in resp.aiter_bytes():
                        if not chunk:
                            continue
                        if len(buf) + len(chunk) > byte_cap:
                            raise RemoteFetchTooLargeError()
                        buf.extend(chunk)

                    return FetchedRemoteResponse(
                        data=bytes(buf),
                        content_type=resp.headers.get("content-type"),
                        final_url=current_url,
                        status_code=resp.status_code,
                    )
    except RemoteFetchError:
        raise
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "Remote HTTP error status=%s url=%s",
            exc.response.status_code,
            strip_url_for_log(current_url),
        )
        raise RemoteFetchError("Remote server returned an error response") from exc
    except httpx.TimeoutException as exc:
        logger.warning(
            "Remote HTTP timeout url=%s err=%s",
            strip_url_for_log(current_url),
            type(exc).__name__,
        )
        raise RemoteFetchError("Timed out fetching remote URL") from exc
    except httpx.HTTPError as exc:
        logger.warning(
            "Remote HTTP client error url=%s err=%s",
            strip_url_for_log(current_url),
            type(exc).__name__,
        )
        raise RemoteFetchError("Failed to connect to remote URL") from exc

    raise UnsafeRemoteUrlError("Remote URL exceeded maximum redirect limit")


def resolve_contained_path(
    base_dir: Path,
    *relative_parts: str,
    allow_subdirs: bool = False,
    allow_base: bool = False,
) -> Path:
    """
    Resolve relative path parts inside base_dir and verify strict containment via
    Path.resolve().is_relative_to(base_dir.resolve()).
    """
    base_resolved = base_dir.resolve()
    cleaned_parts: list[str] = []
    for part in relative_parts:
        if not isinstance(part, str) or "\x00" in part:
            raise ValueError("Invalid path component")
        if "\\" in part:
            raise ValueError("Invalid path separator")
        if part.startswith("/"):
            raise ValueError("Absolute path is not allowed")
        subparts = [p for p in part.split("/") if p != ""]
        if not allow_subdirs and len(subparts) > 1:
            raise ValueError("Subdirectory path is not allowed")
        if ".." in subparts or "." in subparts:
            raise ValueError("Path traversal is not allowed")
        cleaned_parts.extend(subparts)

    if not cleaned_parts and not allow_base:
        raise ValueError("Target path cannot be empty")

    candidate = base_resolved.joinpath(*cleaned_parts) if cleaned_parts else base_resolved
    resolved = candidate.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise ValueError("Path escapes base directory")
    if not allow_base and resolved == base_resolved:
        raise ValueError("Target path cannot resolve to base directory")
    return resolved


def sanitize_csv_cell(value: Any) -> Any:
    """
    Neutralize spreadsheet formula triggers (=, +, @, \\t, \\r, and non-numeric leading '-')
    without corrupting valid negative numbers.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    text = str(value)
    if not text:
        return text
    stripped = text.lstrip(" \n")
    if text[0] in _FORMULA_TRIGGER_PREFIXES or (stripped and stripped[0] in _FORMULA_TRIGGER_PREFIXES):
        return f"'{text}"
    if text[0] == "-" or (stripped and stripped[0] == "-"):
        if _SAFE_NEGATIVE_NUMBER_RE.match(text):
            try:
                if math.isfinite(float(text.strip())):
                    return text
            except ValueError:
                pass
        return f"'{text}"
    return text


def sanitize_download_filename(filename: str | None, fallback: str = "download") -> tuple[str, str]:
    """Return (ascii_fallback, utf8_clean_filename) safe for Content-Disposition headers."""
    raw = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    utf8_clean = re.sub(r'[\x00-\x1f\x7f";\\]+', "_", raw).strip(" .")
    if not utf8_clean:
        utf8_clean = fallback
    utf8_clean = utf8_clean[:200]

    ascii_norm = unicodedata.normalize("NFKD", utf8_clean).encode("ascii", "ignore").decode("ascii")
    ascii_clean = re.sub(r"[^A-Za-z0-9._ -]+", "_", ascii_norm).strip(" .")
    if not ascii_clean:
        ascii_clean = fallback
    return ascii_clean, utf8_clean


def build_content_disposition(
    filename: str | None,
    disposition: str = "attachment",
    fallback: str = "download",
) -> str:
    """Build an injection-safe RFC 5987 Content-Disposition header with ASCII fallback."""
    disp = "inline" if disposition == "inline" else "attachment"
    ascii_name, utf8_name = sanitize_download_filename(filename, fallback=fallback)
    encoded_utf8 = quote(utf8_name, safe="-_.~")
    return f"{disp}; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_utf8}"


def matches_magic_bytes(ext: str, raw_bytes: bytes) -> bool:
    """Verify file magic bytes for supported binary document formats (and text sanity for CSV)."""
    if ext == ".pdf":
        return raw_bytes.startswith(b"%PDF-")
    if ext == ".png":
        return raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg"}:
        return raw_bytes.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return len(raw_bytes) >= 12 and raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP"
    if ext == ".xlsx":
        return raw_bytes.startswith(b"PK\x03\x04")
    if ext == ".csv":
        if b"\x00" in raw_bytes[:8192]:
            return False
        head = raw_bytes[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if head.startswith(_DISALLOWED_CSV_HTML_PREFIXES):
            return False
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                raw_bytes.decode(enc)
                return True
            except UnicodeDecodeError:
                continue
        return False
    return False


def validate_uploaded_document(
    filename: str | None,
    content_type: str | None,
    raw_bytes: bytes,
) -> tuple[str, str]:
    """
    Validate extension, client Content-Type allowlist, path-traversal-free filename,
    and magic bytes. Returns (normalized_ext, canonical_content_type).
    """
    raw_name = (filename or "").strip()
    if not raw_name or "\x00" in raw_name:
        raise HTTPException(status_code=400, detail="Invalid document filename")
    normalized_slashes = raw_name.replace("\\", "/")
    if ".." in Path(normalized_slashes).parts:
        raise HTTPException(status_code=400, detail="Invalid document filename")

    ext = Path(normalized_slashes).suffix.lower()
    if ext not in ALLOWED_DOC_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported document file type (allowed: .pdf, .csv, .xlsx, .png, .jpg, .jpeg, .webp)",
        )

    base_mime = (content_type or "").split(";", 1)[0].strip().lower()
    if base_mime not in ALLOWED_DOC_MIMES_BY_EXT[ext]:
        raise HTTPException(status_code=400, detail="Uploaded document Content-Type is not allowed")

    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded document is empty")

    if not matches_magic_bytes(ext, raw_bytes):
        raise HTTPException(
            status_code=400,
            detail="Uploaded document contents do not match its file extension",
        )

    return ext, CANONICAL_DOC_MIME_BY_EXT[ext]


def resolve_safe_download_spec(filename: str | None, file_path: Path) -> tuple[str, str]:
    """
    Derive (media_type, disposition) strictly from server-side safe maps and magic bytes.
    Never trusts stored client content_type; forces application/octet-stream + attachment
    for non-safe or mismatched files.
    """
    ext = Path(filename or "").suffix.lower()
    try:
        with file_path.open("rb") as f:
            head = f.read(16)
    except OSError:
        head = b""

    if ext in SAFE_INLINE_MIME_BY_EXT and matches_magic_bytes(ext, head):
        return SAFE_INLINE_MIME_BY_EXT[ext], "inline"
    if ext in SAFE_ATTACHMENT_MIME_BY_EXT:
        return SAFE_ATTACHMENT_MIME_BY_EXT[ext], "attachment"
    return "application/octet-stream", "attachment"
