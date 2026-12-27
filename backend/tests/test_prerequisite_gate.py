from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / ".github" / "scripts" / "check_prerequisites.py"

_SPEC = importlib.util.spec_from_file_location("check_prerequisites", SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MOD)


def test_extract_linked_issue_numbers_precedence() -> None:
    assert _MOD.extract_linked_issue_numbers("Closes #13\nFixes #86", "chore: x (#99)", "issue-42") == [13, 86]
    assert _MOD.extract_linked_issue_numbers("no closing keyword", "feat: thing (#13)", "issue-42") == [13]
    assert _MOD.extract_linked_issue_numbers("", "feat: thing", "issue-13") == [13]
    assert _MOD.extract_linked_issue_numbers("", "feat: thing", "feature/issue-92-e2e") == [92]
    assert _MOD.extract_linked_issue_numbers("", "chore: misc", "main") == []


def test_parse_prerequisite_issues() -> None:
    body_deps = (
        "## Summary\nStuff.\n\n"
        "## Prerequisite Merge Gate\n"
        "> Merge Policy\n\n"
        "- **Depends on:** #86, #87, #89, #90\n"
        "  - Note\n\n"
        "## Scope\n- References #999 which is NOT a prerequisite\n"
    )
    assert _MOD.parse_prerequisite_issues(body_deps) == [86, 87, 89, 90]

    body_none = "## Prerequisite Merge Gate\n- **Depends on:** None (independent)\n\n## Scope\n- mentions #55\n"
    assert _MOD.parse_prerequisite_issues(body_none) == []
    assert _MOD.parse_prerequisite_issues("## Summary\nNo gate here.\n") == []


def test_evaluate_prerequisite_gate_blocks_open_and_passes_closed() -> None:
    issues: dict[int, dict[str, Any]] = {
        13: {
            "state": "open",
            "title": "CI & Standardization",
            "body": "## Prerequisite Merge Gate\n- **Depends on:** #86, #87\n\n## Scope\n",
        },
        86: {"state": "closed", "title": "Security", "html_url": "https://example.invalid/86"},
        87: {"state": "open", "title": "Auth", "html_url": "https://example.invalid/87"},
    }
    passed, msgs = _MOD.evaluate_prerequisite_gate(
        pr_body="Closes #13",
        pr_title="chore: standardize (#13)",
        head_ref="issue-13",
        fetch_issue=lambda num: issues[num],
    )
    assert passed is False
    assert any("#87" in m and "OPEN" in m for m in msgs)
    assert not any("#86" in m and "OPEN" in m for m in msgs)

    issues[87]["state"] = "closed"
    passed_after, msgs_after = _MOD.evaluate_prerequisite_gate(
        pr_body="Closes #13",
        pr_title="chore: standardize (#13)",
        head_ref="issue-13",
        fetch_issue=lambda num: issues[num],
    )
    assert passed_after is True
    assert any("CLOSED" in m for m in msgs_after)


def test_evaluate_prerequisite_gate_passes_when_no_deps_or_no_linked_issue() -> None:
    passed_none, _ = _MOD.evaluate_prerequisite_gate(
        pr_body="",
        pr_title="docs: readme",
        head_ref="docs-update",
        fetch_issue=lambda _num: (_ for _ in ()).throw(AssertionError("should not fetch")),
    )
    assert passed_none is True

    passed_independent, _ = _MOD.evaluate_prerequisite_gate(
        pr_body="Fixes #10",
        pr_title="fix: independent",
        head_ref="issue-10",
        fetch_issue=lambda _num: {"state": "open", "body": "## Prerequisite Merge Gate\n- **Depends on:** None\n"},
    )
    assert passed_independent is True
