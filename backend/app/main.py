from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from app.description_matcher import load_dictionary, save_dictionary
from app.reorder import analyze_stock, export_reorder_csv, load_stock_dataframe

app = FastAPI(title="ReOrder API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DEFAULT_STOCK_FILE = Path(__file__).resolve().parents[2] / "STOCKLEVELINFO.TXT"


class ExportRequest(BaseModel):
    items: list[dict[str, Any]]


class NeverGroupRequest(BaseModel):
    itemNo: str
    otherItemNos: list[str]


class AlwaysGroupRequest(BaseModel):
    itemNos: list[str]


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


@app.get("/api/default")
def analyze_default(
    needs_order_only: bool = Query(default=True),
    cover_months: float = Query(default=1.0, ge=0.5, le=12.0),
) -> dict[str, Any]:
    if not DEFAULT_STOCK_FILE.exists():
        raise HTTPException(status_code=404, detail="STOCKLEVELINFO.TXT not found in project root")
    df = load_stock_dataframe(DEFAULT_STOCK_FILE.read_bytes())
    return analyze_stock(df, needs_order_only=needs_order_only, cover_months=cover_months)


@app.post("/api/analyze")
async def analyze_upload(
    file: UploadFile = File(...),
    needs_order_only: bool = Query(default=True),
    cover_months: float = Query(default=1.0, ge=0.5, le=12.0),
) -> dict[str, Any]:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")
    df = load_stock_dataframe(raw)
    return analyze_stock(df, needs_order_only=needs_order_only, cover_months=cover_months)


@app.post("/api/export")
def export_csv(payload: ExportRequest) -> PlainTextResponse:
    csv_text = export_reorder_csv(payload.items)
    return PlainTextResponse(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="reorder-list.csv"'},
    )
