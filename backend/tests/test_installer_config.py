from __future__ import annotations

import importlib.util
import struct
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGING_DIR = REPO_ROOT / "packaging"
ASSETS_DIR = PACKAGING_DIR / "assets"
WINDOWS_DIR = PACKAGING_DIR / "windows"
ISS_PATH = WINDOWS_DIR / "reorder.iss"
SPEC_PATH = WINDOWS_DIR / "reorder.spec"
BUILD_SCRIPT_PATH = WINDOWS_DIR / "build_windows.py"
INSTALLER_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "installer.yml"
RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"


def _load_build_module():
    spec = importlib.util.spec_from_file_location("build_windows", BUILD_SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_inno_setup_script_directives_and_data_safety() -> None:
    raw = ISS_PATH.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "reorder.iss should carry UTF-8 BOM for em-dash fidelity on Windows"
    iss = raw.decode("utf-8-sig")

    for required in (
        "AppName=ReOrder — Stock Replenishment",
        "AppPublisher=TheLimeGuy",
        "PrivilegesRequired=lowest",
        "PrivilegesRequiredOverridesAllowed=dialog",
        r"DefaultDirName={localappdata}\Programs\ReOrder",
        "AppMutex=ReOrder_SingleInstance",
        "CloseApplications=yes",
        r"LicenseFile=..\..\LICENSE",
        r"SetupIconFile=..\assets\reorder.ico",
        r"WizardImageFile=..\assets\wizard-side.bmp",
        r"WizardSmallImageFile=..\assets\wizard-small.bmp",
        "ArchitecturesAllowed=x64compatible",
        "ArchitecturesInstallIn64BitMode=x64compatible",
        "VersionInfoVersion={#AppNumericVersion}",
        "VersionInfoProductVersion={#AppNumericVersion}",
        "UninstallSilent()",
        "MB_DEFBUTTON2",
    ):
        assert required in iss, f"Missing {required!r} in reorder.iss"

    assert "VersionInfoProductVersion={#AppVersion}" not in iss

    # Never unconditionally delete user data on uninstall
    assert "[UninstallDelete]" not in iss or "DelTree" not in iss.split("[UninstallDelete]", 1)[1].split("[", 1)[0]


def test_brand_assets_exist_and_have_valid_dimensions() -> None:
    svg = (ASSETS_DIR / "reorder-icon.svg").read_text(encoding="utf-8")
    for color in ("#2563EB", "#06B6D4", "#059669", "#F5F5F5", "#262626"):
        assert color in svg, f"Expected AMOLED palette color {color} in reorder-icon.svg"

    ico = (ASSETS_DIR / "reorder.ico").read_bytes()
    reserved, icon_type, count = struct.unpack_from("<HHH", ico, 0)
    assert (reserved, icon_type) == (0, 1)
    assert count >= 5
    sizes = set()
    for idx in range(count):
        w, h = struct.unpack_from("<BB", ico, 6 + idx * 16)
        sizes.add((256 if w == 0 else w, 256 if h == 0 else h))
    assert {(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)} <= sizes

    for bmp_name, expected_w, expected_h in (
        ("wizard-side.bmp", 164, 314),
        ("wizard-small.bmp", 55, 58),
    ):
        data = (ASSETS_DIR / bmp_name).read_bytes()
        assert data[:2] == b"BM"
        _hdr_size, width, height, _planes, bpp = struct.unpack_from("<IIIHH", data, 14)
        assert (width, height, bpp) == (expected_w, expected_h, 24)


def test_installer_workflow_gates_and_rolling_main_latest_release() -> None:
    wf = yaml.safe_load(INSTALLER_WORKFLOW.read_text(encoding="utf-8"))
    # PyYAML parses bare `on` key as boolean True
    triggers = wf.get("on", wf.get(True))
    assert "push" in triggers and triggers["push"]["branches"] == ["main"]
    assert "pull_request" in triggers and triggers["pull_request"]["branches"] == ["main"]
    assert "workflow_dispatch" in triggers
    assert "concurrency" in wf
    assert wf["permissions"] == {"contents": "read"}

    jobs = wf["jobs"]
    for gate in ("verify-backend", "verify-frontend", "verify-security"):
        assert gate in jobs

    build_job = jobs["build-windows-installer"]
    assert build_job["runs-on"] == "windows-latest"
    assert set(build_job["needs"]) >= {"verify-backend", "verify-frontend", "verify-security"}

    pub_job = jobs["publish-main-release"]
    assert pub_job["if"] == "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert pub_job["permissions"] == {"contents": "write"}
    assert set(pub_job["needs"]) >= {"verify-backend", "verify-frontend", "verify-security", "build-windows-installer"}

    pub_text = INSTALLER_WORKFLOW.read_text(encoding="utf-8")
    assert "tag_name: main-latest" in pub_text
    assert "prerelease: true" in pub_text
    assert "make_latest: false" in pub_text
    assert "sha256sum -c SHA256SUMS.txt" in pub_text
    assert "SmartScreen" in pub_text
    # Ensure rolling tag cannot trigger release.yml (`v*.*.*`)
    assert not "main-latest".startswith("v")


def test_release_workflow_builds_and_attaches_versioned_windows_installer() -> None:
    wf = yaml.safe_load(RELEASE_WORKFLOW.read_text(encoding="utf-8"))
    triggers = wf.get("on", wf.get(True))
    assert triggers["push"]["tags"] == ["v*.*.*"]

    jobs = wf["jobs"]
    assert "windows-installer" in jobs
    assert jobs["windows-installer"]["runs-on"] == "windows-latest"
    assert set(jobs["windows-installer"]["needs"]) >= {"test-and-build", "security-gates"}
    assert "windows-installer" in jobs["package-and-release"]["needs"]

    release_text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    assert "ReOrder-Setup-${VERSION}-win-x64.exe" in release_text
    assert "dist/ReOrder-Setup-*.exe" in release_text
    assert "SHA256SUMS.txt" in release_text


def test_pyinstaller_spec_and_bundle_audit_exclusions(tmp_path: Path) -> None:
    spec_text = SPEC_PATH.read_text(encoding="utf-8")
    for banned in ("pandas", "numpy", "openpyxl", "psycopg", "pytest", "ruff"):
        assert f'"{banned}"' in spec_text
    assert "dictionary.json" in spec_text
    assert "STOCKLEVELINFO.sample.txt" in spec_text
    assert "supplier-feed.sample.xml" in spec_text
    assert "distributor-stocklist.sample.csv" in spec_text

    installer_reqs = (PACKAGING_DIR / "requirements-installer.txt").read_text(encoding="utf-8").lower()
    assert "pyinstaller" in installer_reqs
    core_reqs = (REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "pyinstaller" not in core_reqs

    build_mod = _load_build_module()
    assert build_mod.compute_numeric_version("v1.2.3") == "1.2.3.0"
    assert build_mod.compute_numeric_version("1.2.3") == "1.2.3.0"
    assert build_mod.compute_numeric_version("main") == "0.0.0.0"

    # Build a clean minimal fake bundle -> zero violations
    bundle = tmp_path / "ReOrder"
    internal = bundle / "_internal"
    for rel in build_mod.REQUIRED_INTERNAL_FILES:
        p = internal / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("ok", encoding="utf-8")
    assert build_mod.audit_bundle(bundle, require_windows_dlls=False) == []

    # Inject forbidden files/packages -> every single one caught
    for bad_rel in (
        "_internal/pandas-2.2.3.dist-info",
        "_internal/numpy",
        "_internal/openpyxl",
        "_internal/psycopg",
        "_internal/pytest",
        "_internal/ruff",
        "_internal/STOCKLEVELINFO.TXT",
        "_internal/secret.xml",
        "_internal/prices.csv",
        "_internal/Products",
        "_internal/.env",
        "_internal/backend/data/reorder.db",
        "_internal/.git/HEAD",
    ):
        target = bundle / bad_rel
        if bad_rel.endswith((".dist-info", "numpy", "openpyxl", "psycopg", "pytest", "ruff")):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("bad", encoding="utf-8")

    violations = "\n".join(build_mod.audit_bundle(bundle, require_windows_dlls=False))
    for expected in (
        "pandas",
        "numpy",
        "openpyxl",
        "psycopg",
        "pytest",
        "ruff",
        "STOCKLEVELINFO.TXT",
        "secret.xml",
        "prices.csv",
        "Products",
        ".env",
        "backend/data",
        ".git",
    ):
        assert expected in violations, f"Expected audit_bundle to flag {expected!r}, got:\n{violations}"
