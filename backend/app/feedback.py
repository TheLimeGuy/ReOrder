"""Feedback submission validation, rate limiting, SQLite persistence, and optional GitHub forwarding."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.models import FeedbackSubmission

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 160
MAX_DESCRIPTION_LENGTH = 4000
MAX_STEPS_LENGTH = 4000
MAX_ROUTE_LENGTH = 256
MAX_DATASET_EPOCH = 1_000_000_000

DEFAULT_FEEDBACK_RATE_LIMIT_MAX = 5
DEFAULT_FEEDBACK_RATE_LIMIT_WINDOW_SECONDS = 300

GITHUB_API_HOST = "api.github.com"
GITHUB_API_BASE = f"https://{GITHUB_API_HOST}"
GITHUB_ISSUE_URL_PREFIX = "https://github.com/"
_GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9._-]{1,100}$")
_SAFE_ROUTE_RE = re.compile(r"^/[A-Za-z0-9/_.-]*$")


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _has_disallowed_control_chars(value: str, *, allow_newlines: bool) -> bool:
    for ch in value:
        code = ord(ch)
        if code == 127:
            return True
        if code < 32:
            if allow_newlines and ch in ("\n", "\r", "\t"):
                continue
            return True
    return False


def _redact_secret(message: str, secret: str) -> str:
    if not secret:
        return message
    return message.replace(secret, "[REDACTED]")


class FeedbackContextPayload(BaseModel):
    """Strict allowlist of non-sensitive UI context optionally attached to feedback."""

    model_config = ConfigDict(extra="forbid")

    route: str | None = Field(default=None, max_length=MAX_ROUTE_LENGTH)
    viewMode: Literal["table", "cards"] | None = None
    datasetEpoch: int | None = Field(default=None, ge=0, le=MAX_DATASET_EPOCH)

    @field_validator("route")
    @classmethod
    def validate_route(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > MAX_ROUTE_LENGTH:
            raise ValueError(f"route must not exceed {MAX_ROUTE_LENGTH} characters")
        if _has_disallowed_control_chars(cleaned, allow_newlines=False):
            raise ValueError("route contains invalid control characters")
        if ".." in cleaned or not _SAFE_ROUTE_RE.match(cleaned):
            raise ValueError("route must be a safe relative application path")
        return cleaned

    @field_validator("datasetEpoch", mode="before")
    @classmethod
    def reject_bool_epoch(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise ValueError("datasetEpoch must be an integer, not a boolean")
        return value


class FeedbackSubmitRequest(BaseModel):
    """Validated payload for POST /api/feedback."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["bug", "feature"]
    title: str = Field(min_length=1, max_length=MAX_TITLE_LENGTH)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION_LENGTH)
    stepsToReproduce: str | None = Field(default=None, max_length=MAX_STEPS_LENGTH)
    context: FeedbackContextPayload | None = None
    # Accepted only so spoofed reporter fields are cleanly ignored in favor of the
    # server-authenticated session user.
    reporter: str | None = Field(default=None, max_length=256)
    username: str | None = Field(default=None, max_length=256)
    reportedBy: str | None = Field(default=None, max_length=256)
    reporterUsername: str | None = Field(default=None, max_length=256)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        if _has_disallowed_control_chars(value, allow_newlines=False):
            raise ValueError("Title contains invalid control characters")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title must not be empty")
        if len(cleaned) > MAX_TITLE_LENGTH:
            raise ValueError(f"Title must not exceed {MAX_TITLE_LENGTH} characters")
        return cleaned

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        if _has_disallowed_control_chars(value, allow_newlines=True):
            raise ValueError("Description contains invalid control characters")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Description must not be empty")
        if len(cleaned) > MAX_DESCRIPTION_LENGTH:
            raise ValueError(f"Description must not exceed {MAX_DESCRIPTION_LENGTH} characters")
        return cleaned

    @field_validator("stepsToReproduce")
    @classmethod
    def validate_steps(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if _has_disallowed_control_chars(value, allow_newlines=True):
            raise ValueError("Steps to reproduce contain invalid control characters")
        cleaned = value.strip()
        if not cleaned:
            return None
        if len(cleaned) > MAX_STEPS_LENGTH:
            raise ValueError(f"Steps to reproduce must not exceed {MAX_STEPS_LENGTH} characters")
        return cleaned


class FeedbackRateLimiter:
    """Sliding-window per-IP and per-user rate limiter for feedback submissions."""

    def __init__(
        self,
        *,
        max_requests: int = DEFAULT_FEEDBACK_RATE_LIMIT_MAX,
        window_seconds: int = DEFAULT_FEEDBACK_RATE_LIMIT_WINDOW_SECONDS,
        max_keys: int = 10_000,
    ) -> None:
        self._lock = threading.RLock()
        self.max_requests = max(1, max_requests)
        self.window_seconds = max(1, window_seconds)
        self.max_keys = max(100, max_keys)
        self._events: dict[str, list[float]] = {}

    def _prune_key(self, key: str, cutoff: float) -> list[float]:
        entries = self._events.get(key)
        if not entries:
            return []
        fresh = [ts for ts in entries if ts > cutoff]
        if fresh:
            self._events[key] = fresh
        else:
            self._events.pop(key, None)
        return fresh

    def _evict_if_full(self, cutoff: float) -> None:
        if len(self._events) < self.max_keys:
            return
        for k in list(self._events.keys()):
            self._prune_key(k, cutoff)
        while len(self._events) >= self.max_keys:
            oldest = next(iter(self._events))
            del self._events[oldest]

    @staticmethod
    def _keys(client_ip: str, username: str) -> list[str]:
        keys = [f"ip:{client_ip or 'unknown'}"]
        clean_user = (username or "").strip().lower()
        if clean_user:
            keys.append(f"user:{clean_user}")
        return keys

    def check_and_record(self, client_ip: str, username: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            keys = self._keys(client_ip, username)
            retry_after = 0
            for key in keys:
                fresh = self._prune_key(key, cutoff)
                if len(fresh) >= self.max_requests:
                    remaining = max(1, int(self.window_seconds - (now - fresh[0])) + 1)
                    retry_after = max(retry_after, remaining)
            if retry_after > 0:
                return False, retry_after

            self._evict_if_full(cutoff)
            for key in keys:
                fresh = self._prune_key(key, cutoff)
                fresh.append(now)
                self._events[key] = fresh
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


feedback_rate_limiter = FeedbackRateLimiter()


def validate_github_repo(raw_repo: str) -> str | None:
    """Validate an owner/repo identifier strictly to prevent URL path traversal or SSRF."""
    if not isinstance(raw_repo, str):
        return None
    cleaned = raw_repo.strip()
    if not cleaned or not _GITHUB_REPO_RE.match(cleaned):
        return None
    owner, repo = cleaned.split("/", 1)
    if not owner or not repo or repo in {".", ".."} or ".." in repo:
        return None
    return f"{owner}/{repo}"


def build_github_issues_url(repo: str, *, base_url: str = GITHUB_API_BASE) -> str | None:
    """Construct and strictly allowlist https://api.github.com/repos/<owner>/<repo>/issues."""
    validated_repo = validate_github_repo(repo)
    if validated_repo is None:
        return None
    try:
        parsed_base = urlparse(base_url.strip())
        _ = parsed_base.port
    except ValueError:
        return None
    if (
        parsed_base.scheme.lower() != "https"
        or parsed_base.netloc.lower() != GITHUB_API_HOST
        or parsed_base.hostname != GITHUB_API_HOST
        or parsed_base.path not in {"", "/"}
        or parsed_base.params
        or parsed_base.query
        or parsed_base.fragment
    ):
        return None

    candidate = f"{GITHUB_API_BASE}/repos/{validated_repo}/issues"
    parsed = urlparse(candidate)
    if (
        parsed.scheme != "https"
        or parsed.netloc != GITHUB_API_HOST
        or parsed.hostname != GITHUB_API_HOST
        or parsed.port is not None
        or parsed.path != f"/repos/{validated_repo}/issues"
        or parsed.query
        or parsed.fragment
    ):
        return None
    return candidate


@dataclass(frozen=True)
class GitHubForwardResult:
    """Outcome of optional GitHub Issue forwarding."""

    forwarded: bool
    issue_url: str | None = None
    issue_number: int | None = None
    error: str | None = None


def _build_github_issue_body(
    *,
    feedback_type: str,
    reporter_username: str,
    description: str,
    steps_to_reproduce: str | None,
    safe_context: dict[str, Any] | None,
) -> str:
    kind_label = "Bug Report" if feedback_type == "bug" else "Feature Request"
    lines = [
        f"**Type:** {kind_label}",
        f"**Reported by:** `{reporter_username}`",
        "",
        "### Description",
        description,
    ]
    if steps_to_reproduce:
        lines.extend(["", "### Steps to Reproduce", steps_to_reproduce])
    if safe_context:
        lines.extend(["", "### Attached Safe Context"])
        if "route" in safe_context:
            lines.append(f"- Route: `{safe_context['route']}`")
        if "viewMode" in safe_context:
            lines.append(f"- View mode: `{safe_context['viewMode']}`")
        if "datasetEpoch" in safe_context:
            lines.append(f"- Dataset epoch: `{safe_context['datasetEpoch']}`")
    return "\n".join(lines)


def _validate_github_issue_url(raw_url: Any, validated_repo: str) -> str | None:
    if not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip()
    if not cleaned.startswith(GITHUB_ISSUE_URL_PREFIX):
        return None
    try:
        parsed = urlparse(cleaned)
        _ = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.netloc.lower() != "github.com"
        or parsed.hostname != "github.com"
        or parsed.port is not None
        or not parsed.path.lower().startswith(f"/{validated_repo.lower()}/issues/")
    ):
        return None
    return cleaned[:512]


def forward_feedback_to_github(
    *,
    feedback_type: str,
    title: str,
    description: str,
    steps_to_reproduce: str | None,
    reporter_username: str,
    safe_context: dict[str, Any] | None,
    api_base: str = GITHUB_API_BASE,
    transport: httpx.BaseTransport | None = None,
) -> GitHubForwardResult:
    """
    Optionally forward feedback as a GitHub Issue when both GITHUB_FEEDBACK_TOKEN
    and GITHUB_FEEDBACK_REPO are configured. Never raises and never leaks tokens.
    """
    token = os.environ.get("GITHUB_FEEDBACK_TOKEN", "").strip()
    raw_repo = os.environ.get("GITHUB_FEEDBACK_REPO", "").strip()
    if not token or not raw_repo:
        return GitHubForwardResult(forwarded=False)

    validated_repo = validate_github_repo(raw_repo)
    target_url = build_github_issues_url(raw_repo, base_url=api_base) if validated_repo else None
    if validated_repo is None or target_url is None:
        logger.warning("Skipping GitHub feedback forwarding due to invalid repo or API host configuration")
        return GitHubForwardResult(forwarded=False, error="Invalid GitHub forwarding configuration")

    prefix = "Bug" if feedback_type == "bug" else "Feature"
    label = "bug" if feedback_type == "bug" else "enhancement"
    payload = {
        "title": f"[{prefix}] {title}",
        "body": _build_github_issue_body(
            feedback_type=feedback_type,
            reporter_username=reporter_username,
            description=description,
            steps_to_reproduce=steps_to_reproduce,
            safe_context=safe_context,
        ),
        "labels": [label],
    }
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    timeout = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
    client_kwargs: dict[str, Any] = {"timeout": timeout, "follow_redirects": False}
    if transport is not None:
        client_kwargs["transport"] = transport

    try:
        with httpx.Client(**client_kwargs) as client:
            resp = client.post(target_url, json=payload, headers=headers)
        if 200 <= resp.status_code < 300:
            data = resp.json()
            raw_html_url = data.get("html_url") if isinstance(data, dict) else None
            issue_url = _validate_github_issue_url(raw_html_url, validated_repo)
            raw_num = data.get("number") if isinstance(data, dict) else None
            issue_number = raw_num if isinstance(raw_num, int) and not isinstance(raw_num, bool) else None
            return GitHubForwardResult(forwarded=True, issue_url=issue_url, issue_number=issue_number)

        logger.warning("GitHub feedback forwarding returned HTTP %s", resp.status_code)
        return GitHubForwardResult(
            forwarded=False,
            error=f"GitHub forwarding failed (HTTP {resp.status_code})",
        )
    except httpx.TimeoutException:
        logger.warning("GitHub feedback forwarding timed out")
        return GitHubForwardResult(forwarded=False, error="GitHub forwarding timed out")
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("GitHub feedback forwarding error: %s", _redact_secret(str(exc), token))
        return GitHubForwardResult(forwarded=False, error="GitHub forwarding unavailable")


def serialize_feedback_submission(row: FeedbackSubmission) -> dict[str, Any]:
    context: dict[str, Any] | None = None
    if row.context_json:
        try:
            parsed = json.loads(row.context_json)
            if isinstance(parsed, dict):
                context = parsed
        except ValueError:
            context = None
    return {
        "id": row.id,
        "type": row.feedback_type,
        "title": row.title,
        "reporterUsername": row.reporter_username,
        "context": context,
        "githubForwarded": bool(row.github_forwarded),
        "githubIssueUrl": row.github_issue_url,
        "githubIssueNumber": row.github_issue_number,
        "createdAt": _iso(row.created_at),
    }


def submit_feedback(
    db: Session,
    payload: FeedbackSubmitRequest,
    *,
    reporter_username: str,
    reporter_user_id: int | None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Persist feedback locally to SQLite, then optionally forward to GitHub Issues."""
    safe_context = payload.context.model_dump(exclude_none=True) if payload.context is not None else None
    context_json = json.dumps(safe_context) if safe_context else None

    row = FeedbackSubmission(
        feedback_type=payload.type,
        title=payload.title,
        description=payload.description,
        steps_to_reproduce=payload.stepsToReproduce,
        reporter_username=reporter_username,
        reporter_user_id=reporter_user_id,
        context_json=context_json,
        github_forwarded=False,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    result = forward_feedback_to_github(
        feedback_type=row.feedback_type,
        title=row.title,
        description=row.description,
        steps_to_reproduce=row.steps_to_reproduce,
        reporter_username=row.reporter_username,
        safe_context=safe_context,
        transport=transport,
    )
    if result.forwarded or result.error is not None:
        row.github_forwarded = result.forwarded
        row.github_issue_url = result.issue_url
        row.github_issue_number = result.issue_number
        row.github_error = result.error[:256] if result.error else None
        db.commit()
        db.refresh(row)

    return serialize_feedback_submission(row)
