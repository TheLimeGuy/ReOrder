"""Isolated single-process FastAPI + SERVE_FRONTEND=true server for Playwright E2E tests.

Seeds purely synthetic, anonymized catalog/XML data inside a temporary directory
so no private local files or backend/data/ paths are ever read or modified.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
DIST_DIR = REPO_ROOT / "frontend" / "dist"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TMP_ROOT = Path(tempfile.mkdtemp(prefix="reorder-e2e-"))


def _cleanup() -> None:
    shutil.rmtree(TMP_ROOT, ignore_errors=True)


atexit.register(_cleanup)

# Configure environment before importing app modules.
os.environ["DATABASE_URL"] = f"sqlite:///{TMP_ROOT / 'e2e_reorder.db'}"
os.environ["SERVE_FRONTEND"] = "true"
os.environ["FRONTEND_DIST_DIR"] = str(DIST_DIR)
os.environ.setdefault("ADMIN_USERNAME", "e2e_admin")
os.environ.setdefault("ADMIN_PASSWORD", "e2e-local-only-pass")
os.environ.setdefault("COOKIE_SECURE", "false")

import uvicorn  # noqa: E402

import app.db as db_module  # noqa: E402
import app.description_matcher as desc_matcher_module  # noqa: E402
import app.main as main_module  # noqa: E402
import app.stock_import as stock_import_module  # noqa: E402
from app.auth import ensure_initial_admin  # noqa: E402
from app.session_store import session_store  # noqa: E402
from app.xml_feeds import xml_registry  # noqa: E402

SYNTHETIC_STOCK_CSV = (
    '"ITEMNO","DESCRIPTION","CAT","PERIOD 15","PERIOD 16","PERIOD 17","PERIOD 18",'
    '"PERIOD 19","PERIOD 20","MARGIN","IN STOCK","COST","SUPPLIER","IMPORT SUPPLIER",'
    '"LAST PURCHASED","LAST SOLD"\n'
    '"SYN-FD64-BK","SanDisk 64GB USB Flash Drive Black","FD",6,6,6,6,6,6,28.0,1,85.00,"Syntech","","01/11/2026","10/12/2026"\n'
    '"KIN-FD64-SL","Kingston 64GB USB Flash Drive Silver","FD",4,4,4,4,4,4,26.0,0,90.00,"Syntech","","15/10/2026","08/12/2026"\n'
    '"SYN-SSD1T","Crucial 1TB M.2 2280 NVMe SSD","SSD",5,5,5,5,5,5,22.0,1,950.00,"Syntech","","20/10/2026","11/12/2026"\n'
    '"PIN-SW8","TP-Link 8-Port Gigabit Unmanaged Switch","NCS",4,4,4,4,4,4,24.0,1,320.00,"Pinnacle","","05/11/2026","09/12/2026"\n'
    '"RCT-HDMI2M","UGreen HDMI 2m 4K Cable","CAB",8,8,8,8,8,8,35.0,2,75.00,"Rectron","","02/11/2026","12/12/2026"\n'
    '"SYN-MOU-WL","Logitech Wireless Mouse Black","MSW",6,6,6,6,6,6,30.0,1,199.00,"Syntech","","10/11/2026","12/12/2026"\n'
    '"PIN-PSU750","Antec 750W 80+ Gold Modular PSU","PSU",3,3,3,3,3,3,20.0,0,1250.00,"Pinnacle","","28/10/2026","05/12/2026"\n'
    '"RCT-PB20K","Romoss 20000mAh Power Bank","PB",5,5,5,5,5,5,29.0,1,280.00,"Rectron","","18/10/2026","07/12/2026"\n'
)

SYNTHETIC_SYNTECH_XML = """<?xml version="1.0" encoding="UTF-8"?>
<syntechstock>
  <stock>
    <product>
      <sku>SYN-SSD1T</sku>
      <name>Crucial 1TB M.2 2280 NVMe SSD</name>
      <price>1099.00</price>
      <cptstock>0</cptstock>
      <jhbstock>0</jhbstock>
      <dbnstock>0</dbnstock>
      <category>SSD</category>
    </product>
    <product>
      <sku>SYN-MOU-WL</sku>
      <name>Logitech Wireless Mouse Black</name>
      <price>199.00</price>
      <cptstock>12</cptstock>
      <jhbstock>8</jhbstock>
      <dbnstock>4</dbnstock>
      <category>Mouse</category>
    </product>
    <product>
      <sku>SYN-NEW-KB</sku>
      <name>Syntech Wireless Mechanical Keyboard RGB</name>
      <price>899.00</price>
      <cptstock>6</cptstock>
      <jhbstock>4</jhbstock>
      <dbnstock>2</dbnstock>
      <category>Keyboard</category>
    </product>
  </stock>
</syntechstock>
"""

SYNTHETIC_PINNACLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Pinnacle>
  <PTH_XaltPL_Feed_SPMRH001>
    <StockCode>PIN-SSD1T-ALT</StockCode>
    <Brand>Kingston</Brand>
    <ProdName>Kingston 1TB M.2 2280 NVMe SSD</ProdName>
    <ProdPriceExclVAT>895.00</ProdPriceExclVAT>
    <ProdQty>10</ProdQty>
    <TopCat>storage/ssd/m2</TopCat>
  </PTH_XaltPL_Feed_SPMRH001>
  <PTH_XaltPL_Feed_SPMRH001>
    <StockCode>PIN-SW8</StockCode>
    <Brand>TP-Link</Brand>
    <ProdName>TP-Link 8-Port Gigabit Unmanaged Switch</ProdName>
    <ProdPriceExclVAT>315.00</ProdPriceExclVAT>
    <ProdQty>15</ProdQty>
    <TopCat>networking/switches</TopCat>
  </PTH_XaltPL_Feed_SPMRH001>
</Pinnacle>
"""


def main() -> None:
    docs_dir = TMP_ROOT / "documents"
    feeds_dir = TMP_ROOT / "feeds"
    docs_dir.mkdir(parents=True, exist_ok=True)
    feeds_dir.mkdir(parents=True, exist_ok=True)

    stock_path = TMP_ROOT / "STOCKLEVELINFO.TXT"
    stock_path.write_bytes(SYNTHETIC_STOCK_CSV.encode("cp1252"))
    (feeds_dir / "syntech_e2e.xml").write_text(SYNTHETIC_SYNTECH_XML, encoding="utf-8")
    (feeds_dir / "pinnacle_e2e.xml").write_text(SYNTHETIC_PINNACLE_XML, encoding="utf-8")

    overrides_path = TMP_ROOT / "dictionary_overrides.json"
    db_module.configure_database(f"sqlite:///{TMP_ROOT / 'e2e_reorder.db'}", documents_dir=docs_dir)
    main_module.FEEDS_DIR = feeds_dir
    main_module.DEFAULT_STOCK_FILE = stock_path
    stock_import_module._DEFAULT_STOCK_FILE = stock_path
    desc_matcher_module.DICTIONARY_OVERRIDES_PATH = overrides_path
    main_module.DICTIONARY_OVERRIDES_PATH = overrides_path
    session_store.state_path = TMP_ROOT / "device_state.json"
    session_store.dataset_epoch = 1
    session_store.last_reset_reason = None
    session_store.devices.clear()
    session_store.active_stock_bytes = None
    session_store.active_stock_filename = None
    xml_registry.clear_uploaded()
    xml_registry.sync_local_directory(feeds_dir)
    ensure_initial_admin()

    host = os.environ.get("E2E_HOST", "127.0.0.1")
    port = int(os.environ.get("E2E_PORT", "8765"))
    uvicorn.run(main_module.app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
