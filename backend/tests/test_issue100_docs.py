from __future__ import annotations

import inspect
from pathlib import Path

import app.db as db_module
import app.main as main_module
import app.session_store as session_store_module
from app.session_store import DeviceSessionStore
from app.xml_feeds import XmlFeedRegistry

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_sync_local_directory_docstring_and_comments_reference_feeds_dir() -> None:
    xml_feeds_src = (REPO_ROOT / "backend" / "app" / "xml_feeds.py").read_text(encoding="utf-8")
    assert xml_feeds_src.count("import defusedxml.ElementTree as SafeET") == 1

    sync_doc = inspect.getdoc(XmlFeedRegistry.sync_local_directory) or ""
    assert "FEEDS_DIR" in sync_doc
    assert "project root" not in sync_doc.lower()

    sync_src = inspect.getsource(XmlFeedRegistry.sync_local_directory)
    comment_lines = [line.strip() for line in sync_src.splitlines() if "#" in line]
    assert any("FEEDS_DIR" in line for line in comment_lines)

    registry_src = inspect.getsource(XmlFeedRegistry)
    for stale in ("project root", "repo root", "repository root"):
        assert stale not in registry_src.lower()


def test_readme_paths_and_commands_match_runtime_and_docker_config(tmp_path: Path) -> None:
    # Verify actual runtime paths match documented paths (checking import-time
    # defaults and source definitions so earlier configure_database() calls in
    # the test suite do not affect assertions).
    expected_data_dir = db_module.PROJECT_ROOT / "backend" / "data"
    assert db_module.DEFAULT_DATA_DIR == expected_data_dir
    assert main_module.DEFAULT_FEEDS_DIR == expected_data_dir / "feeds"
    assert main_module.DEFAULT_STOCK_FILE == db_module.PROJECT_ROOT / "STOCKLEVELINFO.TXT"
    assert session_store_module.DEFAULT_STATE_PATH == expected_data_dir / "device_state.json"

    db_src = (REPO_ROOT / "backend" / "app" / "db.py").read_text(encoding="utf-8")
    assert 'DEFAULT_DATA_DIR = PROJECT_ROOT / "backend" / "data"' in db_src
    assert 'FEEDS_DIR = DEFAULT_DATA_DIR / "feeds"' in db_src
    assert 'DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "reorder.db"' in db_src

    isolated_store = DeviceSessionStore(state_path=tmp_path / "device_state.json")
    assert isolated_store.active_stock_path == tmp_path / "active_stock.bin"

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")

    # 1. Root feed migration + LAN data paths
    assert "backend/data/feeds/" in readme
    assert "no longer scanned" in readme
    assert "mv \"$f\" backend/data/feeds/" in readme

    lan_start = readme.index("### Exposing on LAN")
    docker_start = readme.index("## Running with Docker Compose")
    lan_section = readme[lan_start:docker_start]
    assert "backend/data/feeds/" in lan_section
    assert "STOCKLEVELINFO.TXT" in lan_section
    assert "backend/data/active_stock.bin" in lan_section

    # 2. active_stock.bin precedence and revert steps
    assert "backend/data/active_stock.bin` takes precedence over `STOCKLEVELINFO.TXT`" in readme
    assert "backend/data/device_state.json" in readme
    assert "rm -f backend/data/active_stock.bin" in readme

    # 3. Docker Compose seeding and CORS_ORIGINS alignment
    for ignored in ("STOCKLEVELINFO.TXT", "*.xml", "*.csv", "backend/data/"):
        assert ignored in dockerignore
        assert ignored in readme
    assert "backend_data:/app/backend/data" in compose
    assert "CORS_ORIGINS" in compose

    docker_section = readme[docker_start:]
    assert "### Seeding Local Stock & Supplier Feeds" in docker_section
    assert "backend_data" in docker_section
    assert "docker compose cp" in docker_section
    assert "backend:/app/backend/data/feeds/" in docker_section
    assert "backend:/app/backend/data/active_stock.bin" in docker_section
    assert "CORS_ORIGINS" in docker_section

    # 4. Cross-references for #93 and #102
    assert "#93" in readme
    assert "#102" in readme


def test_feeds_dir_scan_ignores_root_and_active_stock_revert_roundtrip(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "backend" / "data"
    feeds_dir = data_dir / "feeds"
    feeds_dir.mkdir(parents=True, exist_ok=True)

    valid_xml = (
        b"<Pinnacle><PTH_XaltPL_Feed_SPMRH001>"
        b"<StockCode>SKU1</StockCode><ProdName>Feed Item</ProdName>"
        b"</PTH_XaltPL_Feed_SPMRH001></Pinnacle>"
    )
    (tmp_path / "ignored_root_feed.xml").write_bytes(valid_xml)
    (feeds_dir / "active_feed.xml").write_bytes(valid_xml)

    registry = XmlFeedRegistry()
    summaries = registry.sync_local_directory(feeds_dir)
    assert [s["feedId"] for s in summaries] == ["local:active_feed.xml"]

    state_path = data_dir / "device_state.json"
    store = DeviceSessionStore(state_path=state_path)
    stock_bytes = b'"ITEMNO","DESCRIPTION"\n"A1","Test Item"\n'
    store.set_active_stock(stock_bytes, "UPLOADED.TXT")
    assert store.active_stock_path.exists()

    reloaded = DeviceSessionStore(state_path=state_path)
    assert reloaded.active_stock_bytes == stock_bytes
    assert reloaded.active_stock_filename == "UPLOADED.TXT"

    # Deleting active_stock.bin (as documented in README.md) reverts on next backend load
    store.active_stock_path.unlink()
    reverted = DeviceSessionStore(state_path=state_path)
    assert reverted.active_stock_bytes is None
    assert reverted.active_stock_filename is None
