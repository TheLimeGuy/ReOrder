from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import Cookie, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from app.description_matcher import (
    load_dictionary,
    match_catalog_to_supplier_items,
    save_dictionary,
)
from app.reorder import analyze_stock, export_reorder_zip, load_stock_dataframe
from app.session_store import DEVICE_COOKIE_NAME, session_store
from app.xml_feeds import xml_registry

app = FastAPI(title="ReOrder API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_STOCK_FILE = PROJECT_ROOT / "STOCKLEVELINFO.TXT"


def _attach_xml_matches(result: dict[str, Any], include_xml: bool = True) -> dict[str, Any]:
    feeds = xml_registry.sync_local_directory(PROJECT_ROOT)
    if include_xml:
        supplier_items = xml_registry.all_items()
        match_catalog_to_supplier_items(
            result["items"], supplier_items, result["dictionary"]
        )
    result["loadedFeeds"] = feeds
    return result


class XmlUrlRequest(BaseModel):
    url: str
    supplierName: str | None = None


class ExportRequest(BaseModel):
    items: list[dict[str, Any]]


class NeverGroupRequest(BaseModel):
    itemNo: str
    otherItemNos: list[str]


class AlwaysGroupRequest(BaseModel):
    itemNos: list[str]


class DevicePositionRequest(BaseModel):
    entryKey: str
    itemNo: str
    epoch: int


def _set_device_cookie(response: Response, device_id: str) -> None:
    response.set_cookie(
        key=DEVICE_COOKIE_NAME,
        value=device_id,
        max_age=60 * 60 * 24 * 365,
        path="/",
        samesite="lax",
        httponly=False,
    )


@app.get("/api/dictionary")
def get_dictionary() -> dict[str, Any]:
    return load_dictionary()


@app.put("/api/dictionary")
def update_dictionary(config: dict[str, Any]) -> dict[str, Any]:
    return save_dictionary(config)


@app.post("/api/grouping/never-group")
def add_never_group(payload: NeverGroupRequest) -> dict[str, Any]:
    config = load_dictionary()
    existing = {
        (min(str(p[0]), str(p[1])), max(str(p[0]), str(p[1])))
        for p in config.get("neverGroup", [])
        if len(p) == 2
    }
    for other in payload.otherItemNos:
        if other and other != payload.itemNo:
            existing.add((min(payload.itemNo, other), max(payload.itemNo, other)))
    config["neverGroup"] = [list(pair) for pair in sorted(existing)]

    # Remove itemNo from any alwaysGroup entry
    updated_always = []
    for grp in config.get("alwaysGroup", []):
        filtered = [ino for ino in grp if ino != payload.itemNo]
        if len(filtered) >= 2:
            updated_always.append(filtered)
    config["alwaysGroup"] = updated_always

    return save_dictionary(config)


@app.post("/api/grouping/always-group")
def add_always_group(payload: AlwaysGroupRequest) -> dict[str, Any]:
    unique_items = list(dict.fromkeys(ino for ino in payload.itemNos if ino))
    if len(unique_items) < 2:
        raise HTTPException(status_code=400, detail="Select at least 2 items to group")

    config = load_dictionary()
    selected_set = set(unique_items)

    # Remove any conflicting neverGroup pairs among the selected items
    config["neverGroup"] = [
        p
        for p in config.get("neverGroup", [])
        if not (len(p) == 2 and p[0] in selected_set and p[1] in selected_set)
    ]

    always_groups: list[list[str]] = config.get("alwaysGroup", [])
    always_groups.append(unique_items)
    config["alwaysGroup"] = always_groups
    return save_dictionary(config)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/session")
def get_session(
    response: Response,
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> dict[str, Any]:
    device_id, created = session_store.ensure_device_id(device_cookie)
    if created:
        _set_device_cookie(response, device_id)
    return session_store.snapshot(device_id)


@app.put("/api/session/position")
def update_session_position(
    payload: DevicePositionRequest,
    response: Response,
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> dict[str, Any]:
    device_id, created = session_store.ensure_device_id(device_cookie)
    if created:
        _set_device_cookie(response, device_id)
    saved = session_store.set_device_position(
        device_id, payload.entryKey, payload.itemNo, payload.epoch
    )
    return {"saved": saved, "datasetEpoch": session_store.dataset_epoch}


@app.get("/api/events")
async def stream_events(request: Request) -> StreamingResponse:
    queue = session_store.subscribe()

    async def event_generator():
        try:
            init_payload = json.dumps({"datasetEpoch": session_store.dataset_epoch})
            yield f"event: connected\ndata: {init_payload}\n\n"
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            session_store.unsubscribe(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/xml/status")
def xml_status() -> dict[str, Any]:
    return {"feeds": xml_registry.sync_local_directory(PROJECT_ROOT)}


@app.post("/api/xml/upload")
async def xml_upload(
    files: list[UploadFile] = File(...),
    supplier_name: str | None = Query(default=None),
) -> dict[str, Any]:
    for file in files:
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail=f"Uploaded file '{file.filename}' is empty")
        xml_registry.add_bytes(
            raw,
            filename=file.filename or "supplier.xml",
            source="upload",
            supplier_override=supplier_name,
        )
    feeds = xml_registry.sync_local_directory(PROJECT_ROOT)
    new_epoch = session_store.bump_dataset_epoch("Supplier XML updated")
    return {"feeds": feeds, "datasetEpoch": new_epoch}


@app.post("/api/xml/url")
async def xml_from_url(payload: XmlUrlRequest) -> dict[str, Any]:
    if not payload.url.strip().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="URL must start with http:// or https://")
    try:
        await xml_registry.add_url(payload.url.strip(), supplier_override=payload.supplierName)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to fetch XML feed: {exc}") from exc
    feeds = xml_registry.sync_local_directory(PROJECT_ROOT)
    new_epoch = session_store.bump_dataset_epoch("Supplier XML imported from URL")
    return {"feeds": feeds, "datasetEpoch": new_epoch}


@app.delete("/api/xml/{feed_id:path}")
def xml_delete(feed_id: str) -> dict[str, Any]:
    if not xml_registry.remove_feed(feed_id):
        raise HTTPException(status_code=404, detail="XML feed not found")
    feeds = xml_registry.summaries()
    new_epoch = session_store.bump_dataset_epoch("Supplier XML removed")
    return {"feeds": feeds, "datasetEpoch": new_epoch}


@app.get("/api/default")
def analyze_default(
    response: Response,
    needs_order_only: bool = Query(default=True),
    cover_months: float = Query(default=1.0, ge=0.25, le=12.0),
    include_xml: bool = Query(default=True),
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> dict[str, Any]:
    device_id, created = session_store.ensure_device_id(device_cookie)
    if created:
        _set_device_cookie(response, device_id)

    raw = session_store.active_stock_bytes
    if raw is None:
        if not DEFAULT_STOCK_FILE.exists():
            raise HTTPException(status_code=404, detail="STOCKLEVELINFO.TXT not found in project root")
        raw = DEFAULT_STOCK_FILE.read_bytes()

    df = load_stock_dataframe(raw)
    result = analyze_stock(df, needs_order_only=needs_order_only, cover_months=cover_months)
    result = _attach_xml_matches(result, include_xml=include_xml)
    result["datasetEpoch"] = session_store.dataset_epoch
    result["activeStockName"] = session_store.active_stock_filename
    return result


@app.post("/api/analyze")
async def analyze_upload(
    response: Response,
    file: UploadFile = File(...),
    needs_order_only: bool = Query(default=True),
    cover_months: float = Query(default=1.0, ge=0.25, le=12.0),
    include_xml: bool = Query(default=True),
    device_cookie: str | None = Cookie(default=None, alias=DEVICE_COOKIE_NAME),
) -> dict[str, Any]:
    device_id, created = session_store.ensure_device_id(device_cookie)
    if created:
        _set_device_cookie(response, device_id)

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    filename = file.filename or "STOCKLEVELINFO.TXT"
    df = load_stock_dataframe(raw)
    result = analyze_stock(df, needs_order_only=needs_order_only, cover_months=cover_months)
    result = _attach_xml_matches(result, include_xml=include_xml)

    session_store.set_active_stock(raw, filename)
    new_epoch = session_store.bump_dataset_epoch(f"New stock file uploaded: {filename}")
    result["datasetEpoch"] = new_epoch
    result["activeStockName"] = filename
    return result


@app.post("/api/export")
def export_csv(payload: ExportRequest) -> Response:
    zip_bytes = export_reorder_zip(payload.items)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="reorder-export.zip"'},
    )
