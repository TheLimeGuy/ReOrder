from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import app.db as db_module
import app.main as main_module
import app.paths as paths_module
import app.security as security_module
import app.session_store as session_store_module
import app.stock_import as stock_import_module

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_source_mode_defaults_preserve_backend_data(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("REORDER_DATA_DIR", raising=False)
    monkeypatch.delenv("REORDER_APP_DIR", raising=False)
    monkeypatch.delenv("FRONTEND_DIST_DIR", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)

    expected_root = paths_module.get_source_project_root()
    expected_data = expected_root / "backend" / "data"

    assert paths_module.get_app_dir() == expected_root
    assert paths_module.get_data_dir() == expected_data
    assert paths_module.get_db_path() == expected_data / "reorder.db"
    assert paths_module.get_documents_dir() == expected_data / "documents"
    assert paths_module.get_feeds_dir() == expected_data / "feeds"
    assert paths_module.get_dictionary_overrides_path() == expected_data / "dictionary_overrides.json"
    assert paths_module.get_device_state_path() == expected_data / "device_state.json"
    assert paths_module.get_active_stock_path() == expected_data / "active_stock.bin"
    assert paths_module.get_stock_import_defaults_path() == expected_data / "stock_import_defaults.json"
    assert paths_module.get_logs_dir() == expected_data / "logs"

    assert db_module.DEFAULT_DATA_DIR == expected_data
    assert main_module.DEFAULT_FEEDS_DIR == expected_data / "feeds"
    assert session_store_module.DEFAULT_STATE_PATH == expected_data / "device_state.json"
    assert stock_import_module._DEFAULT_STOCK_FILE == expected_root / "STOCKLEVELINFO.TXT"

    # Check import-time defaults in a clean subprocess (before conftest.py overrides).
    env = {**os.environ, "PYTHONPATH": str(BACKEND_DIR)}
    for key in ("REORDER_DATA_DIR", "REORDER_APP_DIR", "FRONTEND_DIST_DIR", "DATABASE_URL"):
        env.pop(key, None)
    probe = (
        "import json; "
        "import app.db as db, app.description_matcher as dm, app.main as m, "
        "app.session_store as ss, app.stock_import as si; "
        "print(json.dumps({"
        "'db_data': str(db.DEFAULT_DATA_DIR), "
        "'feeds': str(m.DEFAULT_FEEDS_DIR), "
        "'dict_overrides': str(dm.DICTIONARY_OVERRIDES_PATH), "
        "'state': str(ss.DEFAULT_STATE_PATH), "
        "'stock_file': str(si._DEFAULT_STOCK_FILE)"
        "}))"
    )
    res = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    defaults = json.loads(res.stdout.strip().splitlines()[-1])
    assert Path(defaults["db_data"]) == expected_data
    assert Path(defaults["feeds"]) == expected_data / "feeds"
    assert Path(defaults["dict_overrides"]) == expected_data / "dictionary_overrides.json"
    assert Path(defaults["state"]) == expected_data / "device_state.json"
    assert Path(defaults["stock_file"]) == expected_root / "STOCKLEVELINFO.TXT"


def test_explicit_database_url_overrides_reorder_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "Jane Doe" / "ReOrder Data"
    explicit_url = "sqlite:////custom/override/explicit.db"
    monkeypatch.setenv("REORDER_DATA_DIR", str(data_dir))
    monkeypatch.setenv("DATABASE_URL", explicit_url)

    assert paths_module.get_data_dir() == data_dir.resolve()
    assert paths_module.get_default_database_url() == explicit_url

    monkeypatch.delenv("DATABASE_URL", raising=False)
    default_url = paths_module.get_default_database_url()
    assert default_url == f"sqlite:///{(data_dir.resolve() / 'reorder.db').as_posix()}"


def test_reorder_data_dir_with_spaces_isolates_mutable_state_in_fresh_process(tmp_path: Path) -> None:
    fake_app = tmp_path / "Install Dir"
    data_dir = tmp_path / "Jane Doe" / "ReOrder Data"
    (fake_app / "backend" / "app").mkdir(parents=True)
    (fake_app / "frontend" / "dist").mkdir(parents=True)
    (fake_app / "examples").mkdir(parents=True)
    (fake_app / "backend" / "app" / "dictionary.json").write_text('{"synonyms": {}}\n', encoding="utf-8")
    (fake_app / "frontend" / "dist" / "index.html").write_text("<html>ok</html>", encoding="utf-8")

    script = (
        "import json; "
        "import app.db as db, app.description_matcher as dm, app.main as m, "
        "app.paths as p, app.session_store as ss, app.stock_import as si; "
        "db.init_db(); "
        "dm.save_dictionary({'neverGroup': [['A', 'B']]}); "
        "si.save_stock_import_defaults({'taxcode': 1}); "
        "ss.session_store.set_active_stock(b'sku,desc\\n', 'TEST.TXT'); "
        "print(json.dumps({"
        "'data_dir': str(p.get_data_dir()), "
        "'db_path': str(db.DEFAULT_DB_PATH), "
        "'docs_dir': str(db.DOCUMENTS_DIR), "
        "'feeds_dir': str(db.FEEDS_DIR), "
        "'dict_path': str(dm.DICTIONARY_PATH), "
        "'dict_overrides': str(dm.DICTIONARY_OVERRIDES_PATH), "
        "'state_path': str(ss.DEFAULT_STATE_PATH), "
        "'stock_defaults': str(db.STOCK_IMPORT_DEFAULTS_PATH), "
        "'frontend_dist': str(m._get_frontend_dist_dir()), "
        "'default_stock': str(si._DEFAULT_STOCK_FILE), "
        "}))"
    )
    env = {
        **os.environ,
        "PYTHONPATH": str(BACKEND_DIR),
        "REORDER_APP_DIR": str(fake_app),
        "REORDER_DATA_DIR": str(data_dir),
    }
    env.pop("DATABASE_URL", None)
    env.pop("FRONTEND_DIST_DIR", None)

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    resolved = json.loads(result.stdout.strip().splitlines()[-1])

    assert Path(resolved["data_dir"]) == data_dir.resolve()
    for key in ("db_path", "docs_dir", "feeds_dir", "dict_overrides", "state_path", "stock_defaults"):
        assert Path(resolved[key]).resolve().is_relative_to(data_dir.resolve()), f"{key} escaped data_dir"

    assert Path(resolved["dict_path"]) == (fake_app / "backend" / "app" / "dictionary.json").resolve()
    assert Path(resolved["frontend_dist"]) == (fake_app / "frontend" / "dist").resolve()
    assert Path(resolved["default_stock"]) == (fake_app / "STOCKLEVELINFO.TXT").resolve()

    # Confirm actual mutable files landed in data_dir and nothing was written to fake_app
    for rel in (
        "reorder.db",
        "dictionary_overrides.json",
        "stock_import_defaults.json",
        "device_state.json",
        "active_stock.bin",
    ):
        assert (data_dir / rel).is_file(), f"Missing {rel} inside REORDER_DATA_DIR"
    assert not (fake_app / "backend" / "data").exists()
    assert not (fake_app / "reorder.db").exists()


def test_frozen_mode_separates_bundle_dir_from_os_user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bundle = tmp_path / "Program Files" / "ReOrder" / "_internal"
    fake_bundle.mkdir(parents=True)
    fake_local_appdata = tmp_path / "Users" / "Jane Doe" / "AppData" / "Local"

    monkeypatch.delenv("REORDER_DATA_DIR", raising=False)
    monkeypatch.delenv("REORDER_APP_DIR", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(fake_bundle), raising=False)

    assert paths_module.is_frozen() is True
    assert paths_module.get_app_dir() == fake_bundle.resolve()

    data_dir = paths_module.get_data_dir()
    assert not data_dir.is_relative_to(fake_bundle.resolve())
    assert paths_module.get_dictionary_path() == fake_bundle.resolve() / "backend" / "app" / "dictionary.json"
    assert paths_module.get_examples_dir() == fake_bundle.resolve() / "examples"

    # Verify Windows LOCALAPPDATA branch explicitly
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(fake_local_appdata))
    win_data_dir = paths_module.get_os_user_data_dir()
    assert win_data_dir == fake_local_appdata / "ReOrder" / "data"


@pytest.mark.parametrize(
    "bad_part",
    [
        "../escape",
        "feeds/../../escape",
        "/etc/passwd",
        "..\\windows",
        "a\x00b",
        ".",
        "C:relative",
        "C:/Windows/System32",
    ],
)
def test_path_traversal_rejected(tmp_path: Path, bad_part: str) -> None:
    data_dir = tmp_path / "Jane Doe" / "ReOrder Data"
    data_dir.mkdir(parents=True)
    with pytest.raises(ValueError):
        paths_module.resolve_data_path(bad_part, data_dir=data_dir)


def test_resolve_data_path_rejects_multi_arg_subdirs_when_disallowed(tmp_path: Path) -> None:
    data_dir = tmp_path / "Jane Doe" / "ReOrder Data"
    data_dir.mkdir(parents=True)
    with pytest.raises(ValueError, match="Subdirectory path"):
        paths_module.resolve_data_path("feeds", "sample.xml", data_dir=data_dir, allow_subdirs=False)


def test_security_resolve_contained_path_with_spaces(tmp_path: Path) -> None:
    base = tmp_path / "Jane Doe" / "ReOrder Data"
    base.mkdir(parents=True)
    ok = security_module.resolve_contained_path(base, "feeds/sample.xml", allow_subdirs=True)
    assert ok == (base / "feeds" / "sample.xml").resolve()
    assert ok.is_relative_to(base.resolve())
    with pytest.raises(ValueError):
        security_module.resolve_contained_path(base, "../outside.txt", allow_subdirs=True)
