from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
CONTRIBUTING_PATH = REPO_ROOT / "CONTRIBUTING.md"

_MATRIX_EXPR_RE = re.compile(r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}")
_SECTION_HEADING_RE = re.compile(r"^### Branch Protection \(`main`\)\s*$", re.MULTILINE)
_NEXT_HEADING_RE = re.compile(r"^##+ ", re.MULTILINE)
_REQUIRED_CHECK_LINE_RE = re.compile(
    r"^\s*-\s+`([^`]+)`\s*\(\[\.github/workflows/([^]]+\.yml)\]\(\.github/workflows/\2\)\)\s*$",
    re.MULTILINE,
)

_EXPECTED_REQUIRED_CHECKS = {
    ("Backend lint, format & tests (minimal deps)", "ci.yml"),
    ("Frontend lint, format, typecheck, test & build", "ci.yml"),
    ("Playwright E2E (SERVE_FRONTEND=true)", "ci.yml"),
    ("Prerequisite Merge Gate", "ci.yml"),
    ("Backend dependency audit (pip-audit)", "security.yml"),
    ("Frontend dependency audit (npm audit)", "security.yml"),
    ("Python SAST (bandit)", "security.yml"),
    ("Secret scanning (gitleaks)", "security.yml"),
    ("Build backend image", "docker.yml"),
    ("Build frontend image", "docker.yml"),
    ("Build & smoke-test Windows x64 installer", "installer.yml"),
}


def _expand_matrix_combinations(matrix: dict[str, Any]) -> list[dict[str, Any]]:
    axis_keys = [k for k, v in matrix.items() if k not in {"include", "exclude"} and isinstance(v, list)]
    combinations: list[dict[str, Any]] = []
    if axis_keys:
        value_lists = [matrix[k] for k in axis_keys]
        for combo in itertools.product(*value_lists):
            combinations.append(dict(zip(axis_keys, combo, strict=True)))

    excludes = matrix.get("exclude") or []
    if isinstance(excludes, list) and excludes:
        combinations = [
            combo
            for combo in combinations
            if not any(isinstance(rule, dict) and all(combo.get(k) == v for k, v in rule.items()) for rule in excludes)
        ]

    includes = matrix.get("include") or []
    if isinstance(includes, list):
        for entry in includes:
            if not isinstance(entry, dict):
                continue
            if not axis_keys:
                combinations.append(dict(entry))
                continue
            matched = False
            for combo in combinations:
                if all(combo[k] == entry[k] for k in axis_keys if k in entry):
                    combo.update(entry)
                    matched = True
            if not matched:
                combinations.append(dict(entry))

    return combinations


def _workflow_job_display_names(workflow_path: Path) -> set[str]:
    data = yaml.safe_load(workflow_path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{workflow_path} must parse as a YAML mapping"
    jobs = data.get("jobs") or {}
    assert isinstance(jobs, dict), f"{workflow_path} jobs must be a mapping"

    names: set[str] = set()
    for job_id, job_cfg in jobs.items():
        assert isinstance(job_cfg, dict), f"{workflow_path} job {job_id} must be a mapping"
        template = str(job_cfg.get("name") or job_id)
        strategy = job_cfg.get("strategy")
        matrix = strategy.get("matrix") if isinstance(strategy, dict) else None

        if isinstance(matrix, dict) and _MATRIX_EXPR_RE.search(template):
            combinations = _expand_matrix_combinations(matrix)
            assert combinations, f"{workflow_path} job {job_id} matrix produced no combinations"
            for combo in combinations:
                rendered = _MATRIX_EXPR_RE.sub(lambda m: str(combo[m.group(1)]), template)
                assert "${{" not in rendered, f"Unresolved expression in job name: {rendered}"
                names.add(rendered)
        else:
            names.add(template)

    return names


def _extract_branch_protection_section(markdown: str) -> str:
    match = _SECTION_HEADING_RE.search(markdown)
    assert match is not None, "CONTRIBUTING.md is missing '### Branch Protection (`main`)' section"
    rest = markdown[match.end() :]
    next_heading = _NEXT_HEADING_RE.search(rest)
    return rest[: next_heading.start()] if next_heading else rest


def _extract_documented_required_checks(section: str) -> list[tuple[str, str]]:
    return [(check.strip(), wf.strip()) for check, wf in _REQUIRED_CHECK_LINE_RE.findall(section)]


def test_branch_protection_policy_documented_in_contributing() -> None:
    content = CONTRIBUTING_PATH.read_text(encoding="utf-8")
    section = _extract_branch_protection_section(content)
    lower = section.lower()

    assert "refs/heads/main" in section
    assert "no direct commits" in lower or "direct commits or pushes" in lower
    assert "no force pushes" in lower
    assert "no branch deletion" in lower
    assert "admin" in lower and "bypass_actors: []" in section
    assert "main-latest" in section and "refs/tags/main-latest" in section


def test_documented_required_status_checks_match_workflow_jobs() -> None:
    workflow_jobs: dict[str, set[str]] = {
        wf_path.name: _workflow_job_display_names(wf_path) for wf_path in sorted(WORKFLOWS_DIR.glob("*.yml"))
    }
    assert {"ci.yml", "security.yml", "docker.yml", "installer.yml"} <= set(workflow_jobs)
    assert {"Build backend image", "Build frontend image"} <= workflow_jobs["docker.yml"]

    all_job_names = set().union(*workflow_jobs.values())
    section = _extract_branch_protection_section(CONTRIBUTING_PATH.read_text(encoding="utf-8"))
    documented = _extract_documented_required_checks(section)

    assert len(documented) == len(set(documented)), f"Duplicate required checks in CONTRIBUTING.md: {documented}"
    assert set(documented) == _EXPECTED_REQUIRED_CHECKS, (
        f"Documented required checks mismatch.\n"
        f"Missing: {sorted(_EXPECTED_REQUIRED_CHECKS - set(documented))}\n"
        f"Extra: {sorted(set(documented) - _EXPECTED_REQUIRED_CHECKS)}"
    )

    missing_in_workflow = [
        (check, wf) for check, wf in documented if wf not in workflow_jobs or check not in workflow_jobs[wf]
    ]
    assert not missing_in_workflow, f"Checks missing from referenced workflow: {missing_in_workflow}"

    documented_names = {check for check, _ in documented}
    assert documented_names <= all_job_names, (
        f"Documented checks missing from workflow job names: {sorted(documented_names - all_job_names)}"
    )
