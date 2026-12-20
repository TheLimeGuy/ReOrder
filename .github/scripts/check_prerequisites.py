#!/usr/bin/env python3
"""Verify that all prerequisite issues declared in a PR's linked issue are CLOSED."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

_CLOSING_ISSUE_RE = re.compile(
    r"\b(?:closes|close|closed|fixes|fix|fixed|resolves|resolve|resolved)\s+#(\d+)\b",
    re.IGNORECASE,
)
_TITLE_ISSUE_RE = re.compile(r"\(#(\d+)\)")
_BRANCH_ISSUE_RE = re.compile(r"(?:^|/)issue-(\d+)(?:$|[-_])", re.IGNORECASE)
_GATE_HEADER_RE = re.compile(r"^##\s+Prerequisite\s+Merge\s+Gate\s*$", re.IGNORECASE)
_NEXT_H2_RE = re.compile(r"^##\s+")
_DEPENDS_ON_RE = re.compile(r"^-\s+\*\*Depends\s+on:\*\*\s*(.+)$", re.IGNORECASE)
_ISSUE_REF_RE = re.compile(r"#(\d+)")


def extract_linked_issue_numbers(
    pr_body: str | None,
    pr_title: str | None,
    head_ref: str | None,
) -> list[int]:
    """Return ordered unique issue numbers linked by PR body, title, or head branch."""
    found: list[int] = []
    seen: set[int] = set()

    def _add(raw_num: str) -> None:
        num = int(raw_num)
        if num > 0 and num not in seen:
            seen.add(num)
            found.append(num)

    for match in _CLOSING_ISSUE_RE.finditer(pr_body or ""):
        _add(match.group(1))
    if not found:
        for match in _TITLE_ISSUE_RE.finditer(pr_title or ""):
            _add(match.group(1))
    if not found:
        match = _BRANCH_ISSUE_RE.search(head_ref or "")
        if match:
            _add(match.group(1))
    return found


def parse_prerequisite_issues(issue_body: str | None) -> list[int]:
    """Parse `- **Depends on:**` issue numbers inside `## Prerequisite Merge Gate`."""
    if not issue_body:
        return []
    in_gate = False
    prereqs: list[int] = []
    seen: set[int] = set()

    for raw_line in issue_body.splitlines():
        line = raw_line.strip()
        if not in_gate:
            if _GATE_HEADER_RE.match(line):
                in_gate = True
            continue
        if _NEXT_H2_RE.match(line):
            break
        match = _DEPENDS_ON_RE.match(line)
        if not match:
            continue
        rhs = match.group(1).strip()
        if re.match(r"^none\b", rhs, re.IGNORECASE):
            return []
        for ref in _ISSUE_REF_RE.finditer(rhs):
            num = int(ref.group(1))
            if num > 0 and num not in seen:
                seen.add(num)
                prereqs.append(num)
        break
    return prereqs


def evaluate_prerequisite_gate(
    *,
    pr_body: str | None,
    pr_title: str | None,
    head_ref: str | None,
    fetch_issue: Callable[[int], dict[str, Any]],
) -> tuple[bool, list[str]]:
    """Evaluate merge gate; returns (passed, messages)."""
    linked = extract_linked_issue_numbers(pr_body, pr_title, head_ref)
    if not linked:
        return True, ["No linked issue found in PR body, title, or branch name; gate passed."]

    messages: list[str] = []
    blockers: list[str] = []
    checked_prereqs: dict[int, dict[str, Any]] = {}

    for issue_num in linked:
        issue = fetch_issue(issue_num)
        prereqs = parse_prerequisite_issues(issue.get("body"))
        if not prereqs:
            messages.append(f"Issue #{issue_num} declares no prerequisite issues.")
            continue
        messages.append(
            f"Issue #{issue_num} depends on: {', '.join(f'#{p}' for p in prereqs)}"
        )
        for prereq_num in prereqs:
            if prereq_num not in checked_prereqs:
                checked_prereqs[prereq_num] = fetch_issue(prereq_num)
            prereq = checked_prereqs[prereq_num]
            state = str(prereq.get("state") or "").lower()
            if state != "closed":
                title = str(prereq.get("title") or "").strip()
                url = str(prereq.get("html_url") or "").strip()
                blockers.append(
                    f"Blocking prerequisite #{prereq_num} is {state.upper() or 'UNKNOWN'}: "
                    f"{title} {url}".strip()
                )

    if blockers:
        return False, [*messages, *blockers]
    if checked_prereqs:
        messages.append("All prerequisite issues are CLOSED.")
    return True, messages


def _make_github_fetcher(repo: str, token: str) -> Callable[[int], dict[str, Any]]:
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo):
        raise ValueError(f"Invalid repository identifier: {repo!r}")

    def _fetch(issue_num: int) -> dict[str, Any]:
        url = f"https://api.github.com/repos/{repo}/issues/{issue_num}"
        if not url.startswith("https://api.github.com/"):
            raise ValueError("Unexpected GitHub API URL scheme")
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "reorder-prerequisite-gate",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:  # nosec B310
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(
                f"GitHub API request failed for issue #{issue_num}: HTTP {exc.code}"
            ) from exc

    return _fetch


def main() -> int:
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    if not event_path or not repo or not token:
        print(
            "Missing required environment variables: GITHUB_EVENT_PATH, GITHUB_REPOSITORY, GITHUB_TOKEN",
            file=sys.stderr,
        )
        return 1

    with open(event_path, encoding="utf-8") as f:
        event = json.load(f)
    pr = event.get("pull_request") or {}
    head = pr.get("head") or {}

    fetcher = _make_github_fetcher(repo, token)
    passed, messages = evaluate_prerequisite_gate(
        pr_body=pr.get("body"),
        pr_title=pr.get("title"),
        head_ref=head.get("ref"),
        fetch_issue=fetcher,
    )
    for msg in messages:
        print(msg, file=sys.stdout if passed else sys.stderr)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
