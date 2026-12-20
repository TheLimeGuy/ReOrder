"""Build, audit, and package the standalone Windows x64 ReOrder installer.

Stages PyInstaller `--onedir`, runs strict bundle hygiene checks, compiles the
Inno Setup 6 installer (`ReOrder-Setup-<version>-win-x64.exe`), and writes
`SHA256SUMS.txt`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_PATH = REPO_ROOT / "packaging" / "windows" / "reorder.spec"
ISS_PATH = REPO_ROOT / "packaging" / "windows" / "reorder.iss"
DEFAULT_DIST_BUNDLE = REPO_ROOT / "dist" / "ReOrder"
DEFAULT_INSTALLER_OUT = REPO_ROOT / "dist" / "installer"

BANNED_PACKAGES: tuple[str, ...] = (
    "pandas",
    "numpy",
    "openpyxl",
    "polars",
    "fireducks",
    "modin",
    "scipy",
    "psycopg",
    "psycopg2",
    "pytest",
    "ruff",
)

BANNED_FILENAMES: frozenset[str] = frozenset(
    {
        ".env",
        ".env.local",
        "stocklevelinfo.txt",
        "products",
        "reorder.db",
        "reorder.db-wal",
        "reorder.db-shm",
        "device_state.json",
        "active_stock.bin",
        "dictionary_overrides.json",
        "stock_import_defaults.json",
    }
)

REQUIRED_INTERNAL_FILES: tuple[str, ...] = (
    "frontend/dist/index.html",
    "backend/app/dictionary.json",
    "examples/STOCKLEVELINFO.sample.txt",
    "examples/supplier-feed.sample.xml",
    "examples/distributor-stocklist.sample.csv",
)

_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")


def compute_numeric_version(version: str) -> str:
    """Convert a release version tag (`v1.2.3`, `main`) to 4-part Windows VersionInfoVersion."""
    match = _SEMVER_RE.match(version.strip())
    if not match:
        return ".".join(("0", "0", "0", "0"))
    return f"{match.group(1)}.{match.group(2)}.{match.group(3)}.0"


def _normalize_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip().lower())


def _is_banned_package_entry(name: str) -> str | None:
    lower = name.lower()
    if lower.endswith(".dist-info"):
        base = _normalize_pkg(lower[: -len(".dist-info")])
        for banned in BANNED_PACKAGES:
            if base == banned or base.startswith(f"{banned}-"):
                return banned
    if lower.endswith(".egg-info"):
        base = _normalize_pkg(lower[: -len(".egg-info")])
        for banned in BANNED_PACKAGES:
            if base == banned or base.startswith(f"{banned}-"):
                return banned
    stem = _normalize_pkg(Path(lower).stem)
    if stem in BANNED_PACKAGES:
        return stem
    return None


def audit_bundle(bundle_dir: Path, *, require_windows_dlls: bool = True) -> list[str]:
    """
    Validate a staged PyInstaller `--onedir` bundle for required runtime assets,
    Windows Python/VC++ DLLs, and zero banned packages or private/local files.
    """
    violations: list[str] = []
    if not bundle_dir.is_dir():
        return [f"Bundle directory does not exist: {bundle_dir}"]

    internal_dir = bundle_dir / "_internal"
    if not internal_dir.is_dir():
        violations.append(f"Missing PyInstaller internal directory: {internal_dir}")
        return violations

    if require_windows_dlls:
        if not (bundle_dir / "ReOrder.exe").is_file():
            violations.append("Missing executable: ReOrder.exe")
        dll_names = [p.name.lower() for p in internal_dir.rglob("*.dll")]
        if not any(re.match(r"^python3\d+\.dll$", name) for name in dll_names):
            violations.append("Missing bundled Python runtime DLL (python3*.dll)")
        if not any(name.startswith("vcruntime140") for name in dll_names):
            violations.append("Missing bundled VC++ runtime DLL (vcruntime140*.dll)")

    for rel in REQUIRED_INTERNAL_FILES:
        if not (internal_dir / rel).is_file():
            violations.append(f"Missing required bundled asset: _internal/{rel}")

    # Check top-level entries inside _internal for banned packages/dist-info
    for child in sorted(internal_dir.iterdir()):
        hit = _is_banned_package_entry(child.name)
        if hit:
            violations.append(f"Banned package artifact in bundle: _internal/{child.name} ({hit})")

    # Walk all files for leaked secrets, private feeds, local DB/state, or .git/backend/data
    for path in sorted(bundle_dir.rglob("*")):
        rel_bundle = path.relative_to(bundle_dir)
        parts_lower = [part.lower() for part in rel_bundle.parts]
        if ".git" in parts_lower:
            violations.append(f"Leaked .git path in bundle: {rel_bundle.as_posix()}")
            continue
        for i in range(len(parts_lower) - 1):
            if parts_lower[i] == "backend" and parts_lower[i + 1] == "data":
                violations.append(f"Leaked backend/data path in bundle: {rel_bundle.as_posix()}")
                break
        if not path.is_file():
            continue
        name_lower = path.name.lower()
        if name_lower in BANNED_FILENAMES:
            violations.append(f"Leaked private/runtime file in bundle: {rel_bundle.as_posix()}")
            continue
        if path.is_relative_to(internal_dir):
            rel_internal = path.relative_to(internal_dir)
            if path.suffix.lower() in {".xml", ".csv", ".tsv"}:
                if not rel_internal.parts or rel_internal.parts[0].lower() != "examples":
                    violations.append(
                        f"Unexpected feed/data file outside examples/: _internal/{rel_internal.as_posix()}"
                    )
            if name_lower.endswith(".pyd"):
                hit = _is_banned_package_entry(path.name)
                if hit:
                    violations.append(f"Banned native extension in bundle: _internal/{rel_internal.as_posix()} ({hit})")

    return violations


def find_iscc() -> Path:
    """Locate Inno Setup 6 compiler (`ISCC.exe`)."""
    on_path = shutil.which("ISCC") or shutil.which("iscc")
    if on_path:
        return Path(on_path)
    candidates = (
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Inno Setup 6" / "ISCC.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("Inno Setup 6 compiler (ISCC.exe) not found on PATH or standard install directories.")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_sha256sums(files: list[Path], out_path: Path) -> None:
    lines = [f"{sha256_file(f)}  {f.name}\n" for f in files]
    out_path.write_text("".join(lines), encoding="utf-8", newline="\n")


def run_pyinstaller(bundle_dir: Path) -> None:
    frontend_index = REPO_ROOT / "frontend" / "dist" / "index.html"
    if not frontend_index.is_file():
        raise FileNotFoundError(f"Missing prebuilt frontend asset: {frontend_index}. Run `npm run build` first.")

    dist_root = bundle_dir.parent
    work_root = REPO_ROOT / "build" / "pyinstaller"
    if bundle_dir.exists():
        shutil.rmtree(bundle_dir)
    if work_root.exists():
        shutil.rmtree(work_root)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(dist_root),
        "--workpath",
        str(work_root),
        str(SPEC_PATH),
    ]
    print(f"Running PyInstaller: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=REPO_ROOT, check=True)


def compile_installer(
    *,
    bundle_dir: Path,
    output_dir: Path,
    version: str,
    output_base_filename: str,
) -> Path:
    iscc = find_iscc()
    output_dir.mkdir(parents=True, exist_ok=True)
    numeric_version = compute_numeric_version(version)
    cmd = [
        str(iscc),
        f"/DAppVersion={version}",
        f"/DAppNumericVersion={numeric_version}",
        f"/DOutputBaseFilename={output_base_filename}",
        f"/DSourceDir={bundle_dir}",
        f"/DOutputDir={output_dir}",
        str(ISS_PATH),
    ]
    print(f"Running Inno Setup: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=ISS_PATH.parent, check=True)
    installer_path = output_dir / f"{output_base_filename}.exe"
    if not installer_path.is_file():
        raise FileNotFoundError(f"Expected installer not created: {installer_path}")
    return installer_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and audit ReOrder Windows x64 installer")
    parser.add_argument("--version", default="main", help="Installer version label (e.g. main, v1.0.0)")
    parser.add_argument(
        "--output-name",
        default=None,
        help="Output filename without .exe (default: ReOrder-Setup-<version>-win-x64)",
    )
    parser.add_argument("--bundle-dir", type=Path, default=DEFAULT_DIST_BUNDLE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_INSTALLER_OUT)
    parser.add_argument("--audit-only", action="store_true", help="Only audit an existing bundle dir")
    parser.add_argument(
        "--skip-inno", action="store_true", help="Build and audit PyInstaller bundle without Inno Setup"
    )
    args = parser.parse_args(argv)

    version = args.version.strip() or "main"
    output_base = args.output_name or f"ReOrder-Setup-{version}-win-x64"
    bundle_dir = args.bundle_dir.resolve()
    output_dir = args.output_dir.resolve()

    if not args.audit_only:
        run_pyinstaller(bundle_dir)

    violations = audit_bundle(bundle_dir, require_windows_dlls=(sys.platform == "win32"))
    if violations:
        print("Bundle hygiene audit FAILED:", file=sys.stderr)
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"Bundle hygiene audit PASSED: {bundle_dir}", flush=True)

    if args.audit_only or args.skip_inno:
        return 0

    installer_path = compile_installer(
        bundle_dir=bundle_dir,
        output_dir=output_dir,
        version=version,
        output_base_filename=output_base,
    )
    sums_path = output_dir / "SHA256SUMS.txt"
    write_sha256sums([installer_path], sums_path)
    print(f"Built installer: {installer_path} ({installer_path.stat().st_size} bytes)", flush=True)
    print(f"Wrote checksums: {sums_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
