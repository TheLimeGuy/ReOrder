# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller --onedir spec for ReOrder standalone Windows x64 executable."""

from __future__ import annotations

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

REPO_ROOT = Path(SPECPATH).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIST_DIR = REPO_ROOT / "frontend" / "dist"
EXAMPLES_DIR = REPO_ROOT / "examples"
ICON_PATH = REPO_ROOT / "packaging" / "assets" / "reorder.ico"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Explicit allowlist of bundled read-only data files so local/private files
# (STOCKLEVELINFO.TXT, *.xml, *.csv, Products, .env, backend/data/) can never leak in.
datas = [
    (str(BACKEND_DIR / "app" / "dictionary.json"), "backend/app"),
    (str(FRONTEND_DIST_DIR), "frontend/dist"),
    (str(EXAMPLES_DIR / "STOCKLEVELINFO.sample.txt"), "examples"),
    (str(EXAMPLES_DIR / "supplier-feed.sample.xml"), "examples"),
    (str(EXAMPLES_DIR / "distributor-stocklist.sample.csv"), "examples"),
]

hiddenimports = [
    *collect_submodules("uvicorn"),
    *collect_submodules("app"),
    "sqlalchemy.dialects.sqlite",
    "sqlite3",
    "defusedxml",
    "defusedxml.ElementTree",
    "rapidfuzz",
    "pypdf",
    "httpx",
    "multipart",
    "python_multipart",
    "anyio",
    "anyio._backends._asyncio",
    "httptools",
    "watchfiles",
    "websockets",
    "email.mime.multipart",
    "email.mime.text",
]

excludes = [
    "pandas",
    "numpy",
    "openpyxl",
    "polars",
    "fireducks",
    "modin",
    "scipy",
    "psycopg",
    "psycopg2",
    "psycopg2_binary",
    "pytest",
    "ruff",
    "bandit",
    "pip_audit",
    "tkinter",
    "matplotlib",
    "PIL",
    "IPython",
    "notebook",
]

a = Analysis(
    [str(BACKEND_DIR / "app" / "launcher.py")],
    pathex=[str(BACKEND_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ReOrder",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ReOrder",
)
