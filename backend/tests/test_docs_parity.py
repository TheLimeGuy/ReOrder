from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest
import yaml

import app.main as main_module
from app.xml_feeds import xml_registry
from tests.auth_helpers import make_authenticated_client

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_DIR = REPO_ROOT / "backend" / "app"
DOCS_TO_CHECK = (
    REPO_ROOT / "README.md",
    REPO_ROOT / "docs" / "USAGE.md",
    REPO_ROOT / "CONTRIBUTING.md",
    REPO_ROOT / "SECURITY.md",
)
EXAMPLES_DIR = REPO_ROOT / "examples"
ISSUE_TEMPLATE_DIR = REPO_ROOT / ".github" / "ISSUE_TEMPLATE"
PR_TEMPLATE_PATH = REPO_ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"

_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
_MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")


def _strip_code_spans(markdown: str) -> str:
    without_fences = _FENCED_CODE_RE.sub("", markdown)
    return _INLINE_CODE_RE.sub("", without_fences)


def _git_tracked_files() -> set[str]:
    result = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def _extract_env_keys_from_app() -> set[str]:
    keys: set[str] = set()
    for py_file in sorted(APP_DIR.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and node.args:
                first_arg = node.args[0]
                if not (isinstance(first_arg, ast.Constant) and isinstance(first_arg.value, str)):
                    continue
                if isinstance(node.func, ast.Attribute):
                    # os.getenv("KEY")
                    if (
                        isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "os"
                        and node.func.attr == "getenv"
                    ):
                        keys.add(first_arg.value)
                    # os.environ.get("KEY")
                    elif (
                        node.func.attr == "get"
                        and isinstance(node.func.value, ast.Attribute)
                        and isinstance(node.func.value.value, ast.Name)
                        and node.func.value.value.id == "os"
                        and node.func.value.attr == "environ"
                    ):
                        keys.add(first_arg.value)
                # Local truthy env helper: _is_truthy_env("KEY")
                elif isinstance(node.func, ast.Name) and node.func.id == "_is_truthy_env":
                    keys.add(first_arg.value)
            # os.environ["KEY"]
            elif isinstance(node, ast.Subscript):
                if (
                    isinstance(node.value, ast.Attribute)
                    and isinstance(node.value.value, ast.Name)
                    and node.value.value.id == "os"
                    and node.value.attr == "environ"
                    and isinstance(node.slice, ast.Constant)
                    and isinstance(node.slice.value, str)
                ):
                    keys.add(node.slice.value)
    return keys


def test_markdown_relative_links_and_assets_resolve_to_tracked_files() -> None:
    tracked = _git_tracked_files()
    missing_or_untracked: list[str] = []

    for doc_path in DOCS_TO_CHECK:
        assert doc_path.is_file(), f"Expected documentation file: {doc_path}"
        cleaned = _strip_code_spans(doc_path.read_text(encoding="utf-8"))
        for raw_target in _MD_LINK_RE.findall(cleaned):
            target = raw_target.strip()
            # Drop optional markdown title: (path "title")
            if " " in target and not target.startswith("<"):
                target = target.split(" ", 1)[0]
            target = target.strip("<>")
            if not target or target.startswith(("#", "http://", "https://", "mailto:")):
                continue
            path_part = target.split("#", 1)[0].split("?", 1)[0]
            if not path_part:
                continue
            resolved = (doc_path.parent / path_part).resolve()
            if not resolved.is_relative_to(REPO_ROOT):
                missing_or_untracked.append(f"{doc_path.relative_to(REPO_ROOT)} -> {raw_target} (escapes repo)")
                continue
            rel_path = resolved.relative_to(REPO_ROOT).as_posix()
            if not resolved.exists():
                missing_or_untracked.append(f"{doc_path.relative_to(REPO_ROOT)} -> {raw_target} (missing)")
            elif rel_path not in tracked:
                missing_or_untracked.append(f"{doc_path.relative_to(REPO_ROOT)} -> {raw_target} (untracked)")

    assert not missing_or_untracked, "Broken or untracked markdown links:\n" + "\n".join(missing_or_untracked)


def test_sample_datasets_load_group_and_match_via_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stock_sample = EXAMPLES_DIR / "STOCKLEVELINFO.sample.txt"
    xml_sample = EXAMPLES_DIR / "supplier-feed.sample.xml"
    csv_sample = EXAMPLES_DIR / "distributor-stocklist.sample.csv"
    for sample in (stock_sample, xml_sample, csv_sample):
        assert sample.is_file(), f"Missing sample file: {sample}"

    feeds_dir = tmp_path / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)

    orig_feeds = dict(xml_registry._feeds)
    try:
        xml_registry._feeds.clear()
        client = make_authenticated_client()
        feed_resp = client.post(
            "/api/xml/upload",
            files=[
                ("files", (xml_sample.name, xml_sample.read_bytes(), "application/xml")),
                ("files", (csv_sample.name, csv_sample.read_bytes(), "text/csv")),
            ],
        )
        assert feed_resp.status_code == 200, feed_resp.text
        loaded_feeds = feed_resp.json()["feeds"]
        assert len(loaded_feeds) == 2

        analyze_resp = client.post(
            "/api/analyze?needs_order_only=false&include_xml=true",
            files={"file": (stock_sample.name, stock_sample.read_bytes(), "text/plain")},
        )
        assert analyze_resp.status_code == 200, analyze_resp.text
        body = analyze_resp.json()
        items = body["items"]
        assert len(items) >= 10
        assert len(body["loadedFeeds"]) == 2

        # Variant grouping produces at least one multi-item group
        group_sizes: dict[str, int] = {}
        for item in items:
            gid = item.get("groupId")
            if gid:
                group_sizes[gid] = group_sizes.get(gid, 0) + 1
        assert any(count >= 2 for count in group_sizes.values()), "Expected sample catalog to contain grouped variants"

        # Match types cover exact, fuzzy, and alternative
        match_types = {m["matchType"] for item in items for m in item.get("supplierMatches", [])}
        assert {"exact", "fuzzy", "alternative"} <= match_types

        # At least one item is OOS at its exact primary supplier with an in-stock alternative
        oos_with_alt = [
            item
            for item in items
            if any(m["matchType"] == "exact" and (m.get("stockQty") or 0) == 0 for m in item.get("supplierMatches", []))
            and any(
                m["matchType"] == "alternative" and (m.get("stockQty") or 0) > 0
                for m in item.get("supplierMatches", [])
            )
        ]
        assert oos_with_alt, "Expected at least one OOS exact match with an in-stock alternative"

        # Sample data also demonstrates outlier exclusion and stocked (needsOrder=False) rows
        assert any(item.get("outlierIndices") for item in items)
        assert any(not item.get("needsOrder") for item in items)
    finally:
        xml_registry._feeds.clear()
        xml_registry._feeds.update(orig_feeds)


def test_github_issue_forms_and_pr_template_schema() -> None:
    yaml_files = sorted(ISSUE_TEMPLATE_DIR.glob("*.yml"))
    names = {p.name for p in yaml_files}
    assert {"config.yml", "bug_report.yml", "feature_request.yml"} <= names

    for yml_path in yaml_files:
        data = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
        assert isinstance(data, dict), f"{yml_path} must parse as a YAML mapping"
        if yml_path.name == "config.yml":
            assert isinstance(data.get("blank_issues_enabled"), bool)
            if "contact_links" in data:
                assert isinstance(data["contact_links"], list)
                for link in data["contact_links"]:
                    assert isinstance(link.get("name"), str) and link["name"].strip()
                    assert isinstance(link.get("url"), str) and link["url"].startswith("https://")
                    assert isinstance(link.get("about"), str) and link["about"].strip()
            continue

        assert isinstance(data.get("name"), str) and data["name"].strip()
        assert isinstance(data.get("description"), str) and data["description"].strip()
        body = data.get("body")
        assert isinstance(body, list) and body
        seen_ids: set[str] = set()
        for field in body:
            assert isinstance(field, dict)
            assert isinstance(field.get("type"), str) and field["type"].strip()
            assert isinstance(field.get("attributes"), dict)
            fid = field.get("id")
            if fid is not None:
                assert isinstance(fid, str) and fid not in seen_ids
                seen_ids.add(fid)

    pr_template = PR_TEMPLATE_PATH.read_text(encoding="utf-8")
    lower = pr_template.lower()
    assert "flowbite react" in lower
    assert "minimal" in lower and "dependenc" in lower
    assert "prerequisite merge gate" in lower
    assert "- [ ]" in pr_template


def test_all_backend_env_vars_documented_in_env_example_and_readme() -> None:
    os_standard_vars = {"LOCALAPPDATA", "XDG_DATA_HOME"}
    env_keys = _extract_env_keys_from_app() - os_standard_vars
    assert "DATABASE_URL" in env_keys
    assert "SERVE_FRONTEND" in env_keys
    assert "FRONTEND_DIST_DIR" in env_keys
    assert "TRUST_PROXY_HEADERS" in env_keys
    assert "REORDER_DATA_DIR" in env_keys
    assert "REORDER_APP_DIR" in env_keys
    assert "REORDER_HOST" in env_keys
    assert "REORDER_PORT" in env_keys
    assert "REORDER_OPEN_BROWSER" in env_keys

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

    missing_in_example = sorted(k for k in env_keys if re.search(rf"\b{re.escape(k)}\s*=", env_example) is None)
    missing_in_readme = sorted(k for k in env_keys if re.search(rf"\b{re.escape(k)}\b", readme) is None)

    assert not missing_in_example, f"Undocumented env var(s) in .env.example: {missing_in_example}"
    assert not missing_in_readme, f"Undocumented env var(s) in README.md: {missing_in_readme}"
