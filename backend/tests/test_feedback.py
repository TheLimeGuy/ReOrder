from __future__ import annotations

import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.db as db_module
import app.feedback as feedback_module
from app.main import app
from app.models import FeedbackSubmission
from tests.auth_helpers import make_authenticated_client

SYNTHETIC_TOKEN = "synthetic-placeholder-not-a-real-credential"  # noqa: S105


def test_feedback_requires_auth_and_csrf() -> None:
    unauth = TestClient(app)
    res = unauth.post(
        "/api/feedback",
        json={"type": "bug", "title": "Broken button", "description": "Nothing happens on click."},
    )
    assert res.status_code == 401

    no_csrf = make_authenticated_client(with_csrf=False)
    res_csrf = no_csrf.post(
        "/api/feedback",
        json={"type": "bug", "title": "Broken button", "description": "Nothing happens on click."},
    )
    assert res_csrf.status_code == 403

    with_csrf = make_authenticated_client(with_csrf=True)
    res_origin = with_csrf.post(
        "/api/feedback",
        headers={"Origin": "https://evil.example"},
        json={"type": "bug", "title": "Broken button", "description": "Nothing happens on click."},
    )
    assert res_origin.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        {"type": "other", "title": "Valid", "description": "Valid description"},
        {"type": "bug", "title": "", "description": "Valid description"},
        {"type": "bug", "title": "   ", "description": "Valid description"},
        {"type": "bug", "title": "Valid", "description": ""},
        {"type": "bug", "title": "Valid", "description": " \n\t "},
        {"type": "bug", "title": "x" * 161, "description": "Valid description"},
        {"type": "bug", "title": "Valid", "description": "x" * 4001},
        {"type": "bug", "title": "Valid", "description": "Valid desc", "stepsToReproduce": "s" * 4001},
        {"type": "bug", "title": "Bad\ntitle", "description": "Valid description"},
        {"type": "bug", "title": "Bad\x00title", "description": "Valid description"},
        {"type": "bug", "title": "Valid", "description": "Bad\x07description"},
        {"type": "bug", "title": "Valid", "description": "Valid", "githubForwarded": True},
        {
            "type": "bug",
            "title": "Valid",
            "description": "Valid",
            "context": {"route": "/", "token": "should-be-blocked"},
        },
        {
            "type": "bug",
            "title": "Valid",
            "description": "Valid",
            "context": {"route": "/", "catalog": [{"sku": "SECRET"}]},
        },
        {
            "type": "bug",
            "title": "Valid",
            "description": "Valid",
            "context": {"route": "/orders?token=leak"},
        },
        {
            "type": "bug",
            "title": "Valid",
            "description": "Valid",
            "context": {"route": "https://evil.example/path"},
        },
        {
            "type": "bug",
            "title": "Valid",
            "description": "Valid",
            "context": {"route": "/../secret"},
        },
        {
            "type": "bug",
            "title": "Valid",
            "description": "Valid",
            "context": {"datasetEpoch": True},
        },
        {
            "type": "bug",
            "title": "Valid",
            "description": "Valid",
            "context": {"viewMode": "grid"},
        },
    ],
)
def test_feedback_validation_rejects_invalid_payloads(payload: dict) -> None:
    client = make_authenticated_client()
    res = client.post("/api/feedback", json=payload)
    assert res.status_code == 422, f"Expected 422 for {payload!r}, got {res.status_code}: {res.text}"


def test_feedback_ignores_spoofed_reporter_and_persists_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_network(*_args, **_kwargs):
        raise AssertionError("httpx.Client must not be called when GitHub forwarding is unconfigured")

    monkeypatch.setattr(httpx, "Client", _forbid_network)

    client = make_authenticated_client(username="realstaff", is_admin=False)
    res = client.post(
        "/api/feedback",
        json={
            "type": "bug",
            "title": "  Search spinner hangs  ",
            "description": "Steps freeze after pressing enter.\nHappens repeatedly.",
            "stepsToReproduce": "1. Open Reorder\n2. Search HDMI",
            "reporter": "spoofed-admin",
            "username": "other-user",
            "reportedBy": "root",
            "reporterUsername": "impersonator",
            "context": {
                "route": "/orders/42",
                "viewMode": "cards",
                "datasetEpoch": 7,
            },
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["type"] == "bug"
    assert body["title"] == "Search spinner hangs"
    assert body["reporterUsername"] == "realstaff"
    assert body["context"] == {"route": "/orders/42", "viewMode": "cards", "datasetEpoch": 7}
    assert body["githubForwarded"] is False
    assert body["githubIssueUrl"] is None
    assert body["githubIssueNumber"] is None

    with db_module.SessionLocal() as db:
        rows = list(db.scalars(select(FeedbackSubmission)).all())
        assert len(rows) == 1
        row = rows[0]
        assert row.feedback_type == "bug"
        assert row.title == "Search spinner hangs"
        assert row.description == "Steps freeze after pressing enter.\nHappens repeatedly."
        assert row.steps_to_reproduce == "1. Open Reorder\n2. Search HDMI"
        assert row.reporter_username == "realstaff"
        assert row.reporter_user_id is not None
        assert json.loads(row.context_json or "{}") == {
            "route": "/orders/42",
            "viewMode": "cards",
            "datasetEpoch": 7,
        }
        assert row.github_forwarded is False
        assert row.github_error is None


def test_feedback_offline_when_only_one_github_env_set(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_network(*_args, **_kwargs):
        raise AssertionError("httpx.Client must not be called when only one GitHub env var is set")

    monkeypatch.setattr(httpx, "Client", _forbid_network)
    monkeypatch.setenv("GITHUB_FEEDBACK_TOKEN", SYNTHETIC_TOKEN)
    monkeypatch.delenv("GITHUB_FEEDBACK_REPO", raising=False)

    client = make_authenticated_client()
    res = client.post(
        "/api/feedback",
        json={"type": "feature", "title": "CSV export presets", "description": "Save custom column presets."},
    )
    assert res.status_code == 201
    assert res.json()["githubForwarded"] is False
    assert SYNTHETIC_TOKEN not in res.text


def test_feedback_rate_limit_returns_429_and_retry_after() -> None:
    client = make_authenticated_client(username="burstuser")
    for idx in range(feedback_module.DEFAULT_FEEDBACK_RATE_LIMIT_MAX):
        res = client.post(
            "/api/feedback",
            json={"type": "feature", "title": f"Idea {idx}", "description": f"Description {idx}"},
        )
        assert res.status_code == 201, res.text

    blocked = client.post(
        "/api/feedback",
        json={"type": "feature", "title": "Too fast", "description": "Should be rate limited."},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1

    limiter = feedback_module.FeedbackRateLimiter(max_requests=2, window_seconds=60)
    assert limiter.check_and_record("10.0.0.1", "alice") == (True, 0)
    assert limiter.check_and_record("10.0.0.2", "alice") == (True, 0)
    allowed_user, retry_user = limiter.check_and_record("10.0.0.3", "alice")
    assert allowed_user is False and retry_user >= 1
    assert limiter.check_and_record("10.0.0.1", "bob") == (True, 0)  # 2nd hit for ip:10.0.0.1
    assert limiter.check_and_record("10.0.0.1", "carol")[0] is False  # 3rd hit for ip:10.0.0.1 blocked
    assert limiter.check_and_record("10.0.0.9", "carol") == (True, 0)


def test_feedback_github_forwarding_success_and_strict_url_check(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("GITHUB_FEEDBACK_TOKEN", SYNTHETIC_TOKEN)
    monkeypatch.setenv("GITHUB_FEEDBACK_REPO", "acme-org/reorder-app")

    captured: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            201,
            json={
                "number": 104,
                "html_url": "https://github.com/acme-org/reorder-app/issues/104",
            },
        )

    real_client = httpx.Client

    def _mock_client(*args, **kwargs):
        assert kwargs.get("follow_redirects") is False
        kwargs["transport"] = httpx.MockTransport(_handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _mock_client)

    with caplog.at_level(logging.DEBUG):
        client = make_authenticated_client(username="reporter1")
        res = client.post(
            "/api/feedback",
            json={
                "type": "bug",
                "title": "Cart total rounding",
                "description": "Rounded off by one cent.",
                "stepsToReproduce": "Add two discounted SKUs.",
                "context": {"route": "/checkout", "viewMode": "table", "datasetEpoch": 3},
            },
        )

    assert res.status_code == 201, res.text
    assert len(captured) == 1
    req = captured[0]
    assert str(req.url) == "https://api.github.com/repos/acme-org/reorder-app/issues"
    assert req.method == "POST"
    assert req.headers["authorization"] == f"Bearer {SYNTHETIC_TOKEN}"
    sent_json = json.loads(req.content.decode("utf-8"))
    assert sent_json["title"] == "[Bug] Cart total rounding"
    assert sent_json["labels"] == ["bug"]
    assert "`reporter1`" in sent_json["body"]
    assert "Add two discounted SKUs." in sent_json["body"]
    assert "/checkout" in sent_json["body"]

    body = res.json()
    assert body["githubForwarded"] is True
    assert body["githubIssueNumber"] == 104
    assert body["githubIssueUrl"] == "https://github.com/acme-org/reorder-app/issues/104"
    assert SYNTHETIC_TOKEN not in res.text
    assert SYNTHETIC_TOKEN not in caplog.text

    with db_module.SessionLocal() as db:
        row = db.scalar(select(FeedbackSubmission).where(FeedbackSubmission.id == body["id"]))
        assert row is not None
        assert row.github_forwarded is True
        assert row.github_issue_number == 104
        assert row.github_issue_url == "https://github.com/acme-org/reorder-app/issues/104"
        assert row.github_error is None


@pytest.mark.parametrize(
    "bad_repo",
    [
        "../other",
        "owner/..",
        "owner/repo/extra",
        "https://evil.example/owner/repo",
        "owner/repo?foo=bar",
        "owner/repo#frag",
        "owner/re..po",
        "no-slash-here",
        "",
    ],
)
def test_feedback_blocks_invalid_github_repo_without_network(
    bad_repo: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _forbid_network(*_args, **_kwargs):
        raise AssertionError("Network call must be blocked for invalid GITHUB_FEEDBACK_REPO")

    monkeypatch.setattr(httpx, "Client", _forbid_network)
    monkeypatch.setenv("GITHUB_FEEDBACK_TOKEN", SYNTHETIC_TOKEN)
    monkeypatch.setenv("GITHUB_FEEDBACK_REPO", bad_repo)

    client = make_authenticated_client()
    res = client.post(
        "/api/feedback",
        json={"type": "feature", "title": "Dark mode contrast", "description": "Boost badge contrast."},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["githubForwarded"] is False
    assert SYNTHETIC_TOKEN not in res.text


@pytest.mark.parametrize(
    "bad_host",
    [
        "http://api.github.com",
        "https://evil.example",
        "https://api.github.com.evil.example",
        "https://user@api.github.com",
        "https://api.github.com:8443",
        "https://api.github.com/proxy",
    ],
)
def test_build_github_issues_url_blocks_non_allowlisted_hosts(bad_host: str) -> None:
    assert feedback_module.build_github_issues_url("acme-org/reorder-app", base_url=bad_host) is None


@pytest.mark.parametrize(
    "failure_mode",
    ["http_500", "redirect_302", "timeout", "transport_error_with_token", "bad_issue_url"],
)
def test_feedback_github_failures_degrade_cleanly_without_leaking_token(
    failure_mode: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("GITHUB_FEEDBACK_TOKEN", SYNTHETIC_TOKEN)
    monkeypatch.setenv("GITHUB_FEEDBACK_REPO", "acme-org/reorder-app")

    def _handler(request: httpx.Request) -> httpx.Response:
        if failure_mode == "http_500":
            return httpx.Response(500, text=f"upstream failed token={SYNTHETIC_TOKEN}")
        if failure_mode == "redirect_302":
            return httpx.Response(302, headers={"Location": "https://evil.example/steal"})
        if failure_mode == "timeout":
            raise httpx.ReadTimeout(f"timeout bearing {SYNTHETIC_TOKEN}", request=request)
        if failure_mode == "transport_error_with_token":
            raise httpx.ConnectError(f"boom with {SYNTHETIC_TOKEN}", request=request)
        return httpx.Response(
            201,
            json={"number": 55, "html_url": "https://evil.example/not-github/issues/55"},
        )

    real_client = httpx.Client

    def _mock_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(_handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", _mock_client)

    with caplog.at_level(logging.DEBUG):
        client = make_authenticated_client()
        res = client.post(
            "/api/feedback",
            json={"type": "bug", "title": "Export timeout", "description": "Large ZIP export stalled."},
        )

    assert res.status_code == 201, res.text
    assert SYNTHETIC_TOKEN not in res.text
    assert SYNTHETIC_TOKEN not in caplog.text

    body = res.json()
    with db_module.SessionLocal() as db:
        row = db.scalar(select(FeedbackSubmission).where(FeedbackSubmission.id == body["id"]))
        assert row is not None
        assert row.title == "Export timeout"
        assert SYNTHETIC_TOKEN not in (row.github_error or "")
        if failure_mode == "bad_issue_url":
            assert body["githubForwarded"] is True
            assert body["githubIssueUrl"] is None
            assert row.github_issue_url is None
        else:
            assert body["githubForwarded"] is False
            assert row.github_forwarded is False
            assert row.github_error is not None
