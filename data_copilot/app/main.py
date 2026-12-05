"""Data Copilot — FastAPI app. Run: uvicorn app.main:app --reload"""
from __future__ import annotations

from pathlib import Path

import secrets

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analyst, engine
from .brain import BrainError, get_brain
from .config import get_settings
from .sources import SUPPORTED_EXTENSIONS
from .sources.base import IngestError

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Data Copilot", version="0.1.0")

WS_COOKIE = "dc_workspace"


@app.middleware("http")
async def workspace_cookie(request: Request, call_next):
    """Give every browser its own private workspace (anonymous, cookie-based).

    Datasets are only visible to the workspace that uploaded them. This is
    isolation, not authentication: real user accounts replace it later.
    """
    ws = request.cookies.get(WS_COOKIE, "")
    is_new = not (len(ws) == 32 and ws.isalnum())
    if is_new:
        ws = secrets.token_hex(16)
    request.state.workspace = ws
    response = await call_next(request)
    if is_new:
        response.set_cookie(
            WS_COOKIE, ws, max_age=60 * 60 * 24 * 365, httponly=True, samesite="lax",
            secure=request.url.scheme == "https",
        )
    return response


# ── request models ────────────────────────────────────────────
class AskIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list)


class SqlIn(BaseModel):
    sql: str = Field(..., min_length=1, max_length=100_000)


class SaveTableIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=63)
    sql: str = Field(..., min_length=1, max_length=100_000)


# ── error mapping ─────────────────────────────────────────────
def _meta_or_404(ds_id: str, request: Request) -> dict:
    try:
        meta = engine.load_meta(ds_id)
    except engine.NotFound:
        raise HTTPException(404, "Dataset not found.")
    if meta.get("workspace") != request.state.workspace:
        raise HTTPException(404, "Dataset not found.")
    return meta


@app.exception_handler(engine.NotFound)
async def _nf(_, __):
    return JSONResponse({"detail": "Dataset not found."}, status_code=404)


# ── routes ────────────────────────────────────────────────────
@app.get("/api/health")
def health():
    s = get_settings()
    try:
        brain = get_brain().status()
    except BrainError as e:
        brain = {"provider": s.brain_provider, "model": "", "configured": False, "detail": str(e)}
    return {
        "status": "ok",
        "brain": brain,
        "limits": {"max_upload_mb": s.max_upload_mb, "max_result_rows": s.max_result_rows},
        "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
    }


@app.get("/api/datasets")
def list_datasets(request: Request):
    return engine.list_datasets(request.state.workspace)


@app.post("/api/datasets")
async def upload(request: Request, file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(400, "No file name.")
    try:
        meta = await run_in_threadpool(
            engine.create_dataset_from_upload, file.file, file.filename, request.state.workspace
        )
    except IngestError as e:
        raise HTTPException(400, str(e))
    return meta


@app.get("/api/datasets/{ds_id}")
def get_dataset(request: Request, ds_id: str):
    return _meta_or_404(ds_id, request)


@app.delete("/api/datasets/{ds_id}")
def delete_dataset(request: Request, ds_id: str):
    _meta_or_404(ds_id, request)
    engine.delete_dataset(ds_id)
    return {"deleted": ds_id}


@app.post("/api/datasets/{ds_id}/insights")
async def insights(request: Request, ds_id: str, refresh: bool = False):
    _meta_or_404(ds_id, request)
    try:
        return await run_in_threadpool(analyst.get_insights, ds_id, refresh)
    except BrainError as e:
        raise HTTPException(502, str(e))


@app.post("/api/datasets/{ds_id}/ask")
async def ask(request: Request, ds_id: str, body: AskIn):
    _meta_or_404(ds_id, request)
    try:
        return await run_in_threadpool(analyst.ask, ds_id, body.question, body.history)
    except BrainError as e:
        raise HTTPException(502, str(e))


@app.post("/api/datasets/{ds_id}/sql")
async def run_sql(request: Request, ds_id: str, body: SqlIn):
    _meta_or_404(ds_id, request)
    try:
        res = await run_in_threadpool(engine.run_query, ds_id, body.sql, "user")
    except engine.QueryError as e:
        raise HTTPException(400, str(e))
    if res["schema_changed"]:
        res["profile"] = engine.load_meta(ds_id)["profile"]
    return res


@app.post("/api/datasets/{ds_id}/tables")
async def save_table(request: Request, ds_id: str, body: SaveTableIn):
    _meta_or_404(ds_id, request)
    try:
        name = await run_in_threadpool(engine.save_as_table, ds_id, body.name, body.sql)
    except engine.QueryError as e:
        raise HTTPException(400, str(e))
    return {"table": name, "profile": engine.load_meta(ds_id)["profile"]}


# ── frontend ──────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
