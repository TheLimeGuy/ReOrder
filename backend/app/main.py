from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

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
