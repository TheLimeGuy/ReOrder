from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
APP_DIR = BACKEND_DIR / "app"
REQUIREMENTS_PATH = BACKEND_DIR / "requirements.txt"

# Strict minimal runtime package allowlist (normalized lowercase, PEP 503).
ALLOWED_RUNTIME_PACKAGES: frozenset[str] = frozenset(
    {
        "fastapi",
        "uvicorn",
        "python-multipart",
        "sqlalchemy",
        "defusedxml",
        "rapidfuzz",
        "pypdf",
        "httpx",
    }
)

# Mapping of allowed top-level third-party import names -> canonical package name.
ALLOWED_IMPORT_TO_PACKAGE: dict[str, str] = {
    "fastapi": "fastapi",
    "pydantic": "fastapi",  # transitive core dependency of FastAPI
    "starlette": "fastapi",  # transitive core dependency of FastAPI
    "uvicorn": "uvicorn",
    "multipart": "python-multipart",
    "sqlalchemy": "sqlalchemy",
    "defusedxml": "defusedxml",
    "rapidfuzz": "rapidfuzz",
    "pypdf": "pypdf",
    "httpx": "httpx",
}

FORBIDDEN_PACKAGES: frozenset[str] = frozenset(
    {
        "pandas",
        "numpy",
        "openpyxl",
        "polars",
        "fireducks",
        "modin",
        "scipy",
        "requests",
        "argon2-cffi",
        "bcrypt",
        "pytest",
        "ruff",
        "psycopg",
        "psycopg2",
        "psycopg2-binary",
    }
)

_REQ_NAME_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)")


def _normalize_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def parse_requirements_packages(text: str) -> list[str]:
    """Extract normalized package names (stripping extras/version specifiers) from requirements text."""
    packages: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        match = _REQ_NAME_RE.match(line)
        if not match:
            continue
        packages.append(_normalize_pkg_name(match.group(1)))
    return packages


def validate_requirements_allowlist(text: str) -> None:
    """Raise AssertionError if any requirement is forbidden or outside the minimal runtime allowlist."""
    packages = parse_requirements_packages(text)
    pkg_set = set(packages)
    forbidden_hits = sorted(pkg_set & FORBIDDEN_PACKAGES)
    if forbidden_hits:
        raise AssertionError(f"Forbidden package(s) in runtime requirements.txt: {forbidden_hits}")
    disallowed = sorted(pkg_set - ALLOWED_RUNTIME_PACKAGES)
    if disallowed:
        raise AssertionError(f"Unapproved package(s) in runtime requirements.txt: {disallowed}")
    missing = sorted(ALLOWED_RUNTIME_PACKAGES - pkg_set)
    if missing:
        raise AssertionError(f"Missing required core package(s) in runtime requirements.txt: {missing}")


def extract_third_party_imports(source: str, filename: str = "<memory>") -> set[str]:
    """Parse Python source via AST and return top-level imported modules not in stdlib or local `app`."""
    tree = ast.parse(source, filename=filename)
    stdlib = sys.stdlib_module_names
    third_party: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                if top and top not in stdlib and top != "app":
                    third_party.add(top)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue
            if not node.module:
                continue
            top = node.module.split(".", 1)[0]
            if top and top not in stdlib and top != "app":
                third_party.add(top)
    return third_party


def validate_app_imports_source(source: str, filename: str = "<memory>") -> None:
    """Raise AssertionError if source imports any non-stdlib third-party module outside the allowlist."""
    third_party = extract_third_party_imports(source, filename=filename)
    unapproved = sorted(third_party - set(ALLOWED_IMPORT_TO_PACKAGE.keys()))
    if unapproved:
        raise AssertionError(f"Unapproved third-party import(s) in {filename}: {unapproved}")


def test_requirements_txt_matches_minimal_allowlist() -> None:
    text = REQUIREMENTS_PATH.read_text(encoding="utf-8")
    validate_requirements_allowlist(text)


def test_requirements_files_are_cleanly_split() -> None:
    postgres_reqs = set(
        parse_requirements_packages((BACKEND_DIR / "requirements-postgres.txt").read_text(encoding="utf-8"))
    )
    assert postgres_reqs == {"psycopg"}

    dev_reqs = set(parse_requirements_packages((BACKEND_DIR / "requirements-dev.txt").read_text(encoding="utf-8")))
    assert {"pytest", "ruff"} <= dev_reqs
    assert not (dev_reqs & ALLOWED_RUNTIME_PACKAGES)
    assert not (dev_reqs & {"pandas", "numpy", "openpyxl"})


def test_all_backend_app_imports_are_allowlisted() -> None:
    py_files = sorted(APP_DIR.glob("*.py"))
    assert py_files, "Expected Python modules in backend/app"
    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        validate_app_imports_source(source, filename=str(py_file.relative_to(REPO_ROOT)))


@pytest.mark.parametrize(
    "bad_pkg",
    [
        "pandas>=2.2.0",
        "numpy>=2.0.0",
        "openpyxl>=3.1.0",
        "fireducks>=0.1",
        "polars>=1.0",
        "requests>=2.32",
        "bcrypt>=4.0",
        "pytest>=8.3.0",
        "ruff>=0.9",
    ],
)
def test_requirements_allowlist_rejects_unapproved_packages(bad_pkg: str) -> None:
    base_text = REQUIREMENTS_PATH.read_text(encoding="utf-8")
    with pytest.raises(AssertionError):
        validate_requirements_allowlist(f"{base_text}\n{bad_pkg}\n")


@pytest.mark.parametrize(
    "bad_source",
    [
        "import pandas as pd\n",
        "import numpy\n",
        "from openpyxl import load_workbook\n",
        "import requests\n",
        "from polars import DataFrame\n",
    ],
)
def test_import_validator_rejects_undeclared_third_party_modules(bad_source: str) -> None:
    with pytest.raises(AssertionError, match="Unapproved third-party import"):
        validate_app_imports_source(bad_source, filename="fixture.py")
