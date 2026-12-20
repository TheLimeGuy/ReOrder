"""Centralized runtime path resolution for source, Docker, and packaged desktop builds."""

from __future__ import annotations

import os
import sys
from pathlib import Path, PureWindowsPath

APP_NAME = "ReOrder"
_OS_LOCAL_APP_DATA = "LOCALAPPDATA"
_OS_XDG_DATA_HOME = "XDG_DATA_HOME"


def is_frozen() -> bool:
    """Return True when running from a frozen/packaged executable (e.g., PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def get_source_project_root() -> Path:
    """Return the repository root derived from this module's source location."""
    return Path(__file__).resolve().parents[2]


def get_app_dir() -> Path:
    """
    Return the read-only application/bundle root containing bundled assets
    (`backend/app/dictionary.json`, `frontend/dist`, `examples/`).
    """
    override = os.environ.get("REORDER_APP_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(str(meipass)).resolve()
        return Path(sys.executable).resolve().parent
    return get_source_project_root()


def get_os_user_data_dir() -> Path:
    """Return the platform-standard per-user writable data directory for packaged builds."""
    if sys.platform == "win32" or os.name == "nt":
        local_appdata = os.environ.get(_OS_LOCAL_APP_DATA, "").strip()
        if local_appdata:
            return Path(local_appdata) / APP_NAME / "data"
        return Path.home() / "AppData" / "Local" / APP_NAME / "data"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME / "data"
    xdg_data_home = os.environ.get(_OS_XDG_DATA_HOME, "").strip()
    if xdg_data_home:
        return Path(xdg_data_home) / "reorder" / "data"
    return Path.home() / ".local" / "share" / "reorder" / "data"


def get_data_dir() -> Path:
    """
    Return the writable runtime data directory.

    Precedence:
      1. `REORDER_DATA_DIR` environment variable
      2. OS user-data dir (`%LOCALAPPDATA%\\ReOrder\\data` on Windows) when frozen
      3. `<repo>/backend/data` in dev/source/Docker mode for backward compatibility
    """
    override = os.environ.get("REORDER_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen():
        return get_os_user_data_dir().resolve()
    return (get_source_project_root() / "backend" / "data").resolve()


def get_db_path(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "reorder.db"


def get_default_database_url(db_path: Path | None = None) -> str:
    """
    Return the active SQLAlchemy database URL.
    An explicit `DATABASE_URL` always takes precedence over the SQLite default.
    """
    env_url = os.environ.get("DATABASE_URL", "").strip()
    if env_url:
        return env_url
    target = db_path if db_path is not None else get_db_path()
    return f"sqlite:///{target.as_posix()}"


def get_documents_dir(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "documents"


def get_feeds_dir(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "feeds"


def get_dictionary_overrides_path(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "dictionary_overrides.json"


def get_device_state_path(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "device_state.json"


def get_active_stock_path(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "active_stock.bin"


def get_stock_import_defaults_path(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "stock_import_defaults.json"


def get_pricing_settings_path(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "pricing_settings.json"


def get_supplier_connectors_path(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "supplier_connectors.json"


def get_logs_dir(data_dir: Path | None = None) -> Path:
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    return base / "logs"


def get_dictionary_path(app_dir: Path | None = None) -> Path:
    """Return the read-only base dictionary.json path inside the app/bundle dir."""
    root = app_dir.resolve() if app_dir is not None else get_app_dir()
    bundled = root / "backend" / "app" / "dictionary.json"
    if bundled.exists() or app_dir is not None or is_frozen() or os.environ.get("REORDER_APP_DIR", "").strip():
        return bundled
    return Path(__file__).resolve().parent / "dictionary.json"


def get_frontend_dist_dir(app_dir: Path | None = None) -> Path:
    """Return the read-only frontend/dist directory, respecting FRONTEND_DIST_DIR."""
    override = os.environ.get("FRONTEND_DIST_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    root = app_dir.resolve() if app_dir is not None else get_app_dir()
    return (root / "frontend" / "dist").resolve()


def get_examples_dir(app_dir: Path | None = None) -> Path:
    """Return the read-only bundled examples directory."""
    root = app_dir.resolve() if app_dir is not None else get_app_dir()
    return (root / "examples").resolve()


def get_default_stock_file(app_dir: Path | None = None) -> Path:
    """Return the optional default STOCKLEVELINFO.TXT path under the app root."""
    root = app_dir.resolve() if app_dir is not None else get_app_dir()
    return root / "STOCKLEVELINFO.TXT"


def ensure_data_dirs(data_dir: Path | None = None) -> Path:
    """Create the writable data directory and standard subdirectories if missing."""
    base = data_dir.resolve() if data_dir is not None else get_data_dir()
    for subdir in (base, get_documents_dir(base), get_feeds_dir(base), get_logs_dir(base)):
        subdir.mkdir(parents=True, exist_ok=True)
    return base


def resolve_data_path(*relative_parts: str, data_dir: Path | None = None, allow_subdirs: bool = True) -> Path:
    """
    Resolve relative path parts strictly inside the writable data directory,
    rejecting traversal (`..`), absolute paths, drive prefixes, and symlink escapes.
    """
    base_resolved = data_dir.resolve() if data_dir is not None else get_data_dir()
    cleaned: list[str] = []
    for part in relative_parts:
        if not isinstance(part, str) or "\x00" in part or "\\" in part:
            raise ValueError("Invalid path component")
        if part.startswith("/") or PureWindowsPath(part).drive:
            raise ValueError("Absolute or drive-prefixed path is not allowed")
        subparts = [p for p in part.split("/") if p != ""]
        if not allow_subdirs and len(subparts) > 1:
            raise ValueError("Subdirectory path is not allowed")
        if ".." in subparts or "." in subparts:
            raise ValueError("Path traversal is not allowed")
        cleaned.extend(subparts)
    if not allow_subdirs and len(cleaned) > 1:
        raise ValueError("Subdirectory path is not allowed")
    if not cleaned:
        raise ValueError("Target path cannot be empty")
    candidate = base_resolved.joinpath(*cleaned).resolve()
    if not candidate.is_relative_to(base_resolved) or candidate == base_resolved:
        raise ValueError("Path escapes data directory")
    return candidate
