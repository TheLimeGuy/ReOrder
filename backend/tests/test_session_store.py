from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.main import app
from app.session_store import DEVICE_COOKIE_NAME, session_store
from app.xml_feeds import xml_registry
from tests.auth_helpers import make_authenticated_client


@pytest.fixture(autouse=True)
def _isolated_session_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main_module, "FEEDS_DIR", tmp_path)
    orig_path = session_store.state_path
    orig_epoch = session_store.dataset_epoch
    orig_reason = session_store.last_reset_reason
    orig_devices = dict(session_store.devices)
    orig_bytes = session_store.active_stock_bytes
    orig_name = session_store.active_stock_filename

    session_store.state_path = tmp_path / "device_state.json"
    session_store.dataset_epoch = 1
    session_store.last_reset_reason = None
    session_store.devices.clear()
    session_store.clear_active_stock()
    yield

    session_store.state_path = orig_path
    session_store.dataset_epoch = orig_epoch
    session_store.last_reset_reason = orig_reason
    session_store.devices = orig_devices
    session_store.active_stock_bytes = orig_bytes
    session_store.active_stock_filename = orig_name
    xml_registry.clear_uploaded()


def test_independent_device_cookies_save_and_restore_positions() -> None:
    client_a = make_authenticated_client(username="device_a")
    client_b = make_authenticated_client(username="device_b")

    res_a = client_a.get("/api/session")
    res_b = client_b.get("/api/session")
    assert res_a.status_code == 200
    assert res_b.status_code == 200
    dev_a = res_a.json()["deviceId"]
    dev_b = res_b.json()["deviceId"]
    assert dev_a != dev_b
    assert DEVICE_COOKIE_NAME in client_a.cookies
    assert DEVICE_COOKIE_NAME in client_b.cookies

    epoch = res_a.json()["datasetEpoch"]
    put_a = client_a.put(
        "/api/session/position",
        json={"entryKey": "ITEM-10", "itemNo": "ITEM-10", "epoch": epoch},
    )
    put_b = client_b.put(
        "/api/session/position",
        json={"entryKey": "grp-ABC", "itemNo": "ABC-1", "epoch": epoch},
    )
    assert put_a.json()["saved"] is True
    assert put_b.json()["saved"] is True

    snap_a = client_a.get("/api/session").json()
    snap_b = client_b.get("/api/session").json()
    assert snap_a["position"]["entryKey"] == "ITEM-10"
    assert snap_b["position"]["entryKey"] == "grp-ABC"


def test_stock_and_xml_upload_bumps_epoch_clears_all_devices_and_shares_stock() -> None:
    client_a = make_authenticated_client(username="device_a")
    client_b = make_authenticated_client(username="device_b")

    epoch1 = client_a.get("/api/session").json()["datasetEpoch"]
    client_b.get("/api/session")

    client_a.put(
        "/api/session/position",
        json={"entryKey": "SKU-1", "itemNo": "SKU-1", "epoch": epoch1},
    )
    client_b.put(
        "/api/session/position",
        json={"entryKey": "SKU-2", "itemNo": "SKU-2", "epoch": epoch1},
    )

    csv_bytes = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","MARGIN","IN STOCK","COST","SUPPLIER"\n'
        '"NEW-SHARED-1","SHARED ITEM","CAT1",5,5,20.0,1,50.0,"SUP A"\n'
    ).encode("cp1252")

    up_res = client_a.post(
        "/api/analyze?include_xml=false",
        files={"file": ("NEWSTOCK.TXT", csv_bytes, "text/plain")},
    )
    assert up_res.status_code == 200
    epoch2 = up_res.json()["datasetEpoch"]
    assert epoch2 == epoch1 + 1

    # Both devices are reset to position=None and stale writes are rejected
    assert client_a.get("/api/session").json()["position"] is None
    assert client_b.get("/api/session").json()["position"] is None
    stale_put = client_b.put(
        "/api/session/position",
        json={"entryKey": "SKU-2", "itemNo": "SKU-2", "epoch": epoch1},
    )
    assert stale_put.json()["saved"] is False

    # Other device's /api/default now receives the uploaded stock dataset
    def_b = client_b.get("/api/default?include_xml=false").json()
    assert def_b["datasetEpoch"] == epoch2
    assert def_b["activeStockName"] == "NEWSTOCK.TXT"
    assert def_b["items"][0]["itemNo"] == "NEW-SHARED-1"

    # XML upload also bumps epoch and clears positions
    client_b.put(
        "/api/session/position",
        json={"entryKey": "NEW-SHARED-1", "itemNo": "NEW-SHARED-1", "epoch": epoch2},
    )
    assert client_b.get("/api/session").json()["position"] is not None

    xml_bytes = b"""<Pinnacle><PTH_XaltPL_Feed_SPMRH001><StockCode>X1</StockCode><ProdName>X</ProdName></PTH_XaltPL_Feed_SPMRH001></Pinnacle>"""
    xml_res = client_a.post(
        "/api/xml/upload",
        files={"files": ("test.xml", xml_bytes, "application/xml")},
    )
    assert xml_res.status_code == 200
    assert xml_res.json()["datasetEpoch"] == epoch2 + 1
    assert client_b.get("/api/session").json()["position"] is None
