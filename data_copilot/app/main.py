"""Data Orbit (AI Powered Data Analyzer) — FastAPI app. Run: uvicorn app.main:app --reload"""
from __future__ import annotations

from pathlib import Path

import secrets

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analyst, engine
import json
import time

import httpx

from .brain import Brain, BrainError, build_brain, get_brain
from .brain import anthropic_brain, gemini_brain
from .brain.browser_brain import NeedCompletion
from .brain import ollama_catalog
from .brain.ollama_brain import list_models
from .config import get_settings
from .sources import SUPPORTED_EXTENSIONS
from .sources.base import IngestError

STATIC = Path(__file__).parent / "static"

app = FastAPI(title="Data Orbit", version="1.0.0")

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
class BrainIn(BaseModel):
    # Browser AI only: model outputs the browser has produced so far (see brain/browser_brain.py).
    completions: list[dict] = Field(default_factory=list, max_length=12)


class AskIn(BrainIn):
    question: str = Field(..., min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list)
    format: str = Field("auto", pattern="^(auto|text|table|chart)$")
    fast: bool = False  # skip the AI-written answer; summary comes straight from the data


class PullIn(BaseModel):
    model: str = Field(..., min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._:/\-]+$")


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


def brain_for(request: Request, completions: list[dict] | None = None) -> Brain:
    """The brain the browser selected (headers), else the server default."""
    h = request.headers
    return build_brain(h.get("x-brain-provider"), h.get("x-brain-model"), h.get("x-brain-key"), completions)


async def run_ai(fn, *args):
    """Run an AI flow; a Browser AI hand-off becomes a normal response asking the browser for the next step."""
    try:
        return await run_in_threadpool(fn, *args)
    except NeedCompletion as n:
        return {"need_completion": n.payload}
    except BrainError as e:
        raise HTTPException(502, str(e))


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
        "default_models": {"ollama": s.ollama_model, "anthropic": s.anthropic_model, "gemini": s.gemini_model},
        "limits": {"max_upload_mb": s.max_upload_mb, "max_result_rows": s.max_result_rows},
        "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
    }


@app.get("/api/brain/ollama-models")
def ollama_models():
    """Models installed in the Ollama the server can reach (for the model picker)."""
    url = get_settings().ollama_base_url
    try:
        return {"reachable": True, "url": url, "models": list_models(url)}
    except (httpx.HTTPError, ValueError, KeyError) as e:
        return {"reachable": False, "url": url, "models": [], "error": str(e)}


@app.get("/api/brain/ollama-catalog")
def ollama_catalog_list(refresh: bool = False):
    """Models offered for download, with their data-analysis fit. refresh=1 re-checks sizes live."""
    d = get_settings().data_dir
    return ollama_catalog.refresh(d) if refresh else ollama_catalog.catalog(d)


@app.post("/api/brain/ollama-pull")
def ollama_pull(body: PullIn):
    """Download a model into Ollama, streaming progress lines (NDJSON) back to the browser."""
    url = get_settings().ollama_base_url.rstrip("/")

    def stream():
        try:
            with httpx.stream("POST", f"{url}/api/pull", json={"model": body.model, "stream": True},
                              timeout=httpx.Timeout(30, read=600)) as r:
                if r.status_code >= 400:
                    r.read()
                    yield json.dumps({"error": _pull_error(r)}) + "\n"
                    return
                for line in r.iter_lines():
                    if line.strip():
                        yield line + "\n"
        except httpx.HTTPError as e:
            yield json.dumps({"error": f"Couldn't reach Ollama at {url}: {e}"}) + "\n"

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@app.post("/api/brain/ollama-delete")
def ollama_delete(body: PullIn):
    """Delete an installed model from Ollama (frees its disk space)."""
    url = get_settings().ollama_base_url.rstrip("/")
    try:
        r = httpx.request("DELETE", f"{url}/api/delete", json={"model": body.model}, timeout=30)
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Couldn't reach Ollama at {url}: {e}")
    if r.status_code == 404:
        raise HTTPException(404, f"{body.model} isn't installed in Ollama.")
    if r.status_code >= 400:
        raise HTTPException(502, _pull_error(r))
    return {"deleted": body.model}


def _pull_error(r: httpx.Response) -> str:
    try:
        return r.json().get("error") or f"Ollama returned HTTP {r.status_code}"
    except ValueError:
        return f"Ollama returned HTTP {r.status_code}"


CLOUD_LISTERS = {"anthropic": anthropic_brain.list_models, "gemini": gemini_brain.list_models}


@app.post("/api/brain/models")
async def cloud_models(request: Request):
    """Models a Gemini/Anthropic key can use. Key comes in X-Brain-Key and is not stored."""
    provider = request.headers.get("x-brain-provider", "").lower()
    key = request.headers.get("x-brain-key", "").strip()
    if provider not in CLOUD_LISTERS:
        raise HTTPException(400, "Provider must be anthropic or gemini.")
    if not key:
        raise HTTPException(400, "Enter an API key first.")
    try:
        models = await run_in_threadpool(CLOUD_LISTERS[provider], key)
    except BrainError as e:
        raise HTTPException(502, str(e))
    s = get_settings()
    default = s.anthropic_model if provider == "anthropic" else s.gemini_model
    ids = [m["id"] for m in models]
    return {"models": models, "default": default if default in ids else (ids[0] if ids else "")}


@app.post("/api/brain/test")
async def test_brain(request: Request):
    """Tiny round-trip to confirm the selected brain works."""
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}},
              "required": ["ok"], "additionalProperties": False}
    t0 = time.perf_counter()
    try:
        brain = brain_for(request)
        out = await run_in_threadpool(
            brain.complete_json, "You are a health check. Reply only with JSON.",
            'Return {"ok": true}.', schema)
    except BrainError as e:
        raise HTTPException(502, str(e))
    return {"ok": bool(out.get("ok")), "provider": brain.provider, "model": brain.model,
            "ms": int((time.perf_counter() - t0) * 1000)}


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
    return {"deleted": ds_id, "freed_bytes": engine.delete_dataset(ds_id)}


@app.delete("/api/datasets")
def delete_all_datasets(request: Request):
    """Delete all of this browser's datasets (never other users')."""
    return engine.delete_all(request.state.workspace)


def _brain_or_502(request: Request, completions: list[dict] | None = None) -> Brain:
    try:
        return brain_for(request, completions)
    except BrainError as e:
        raise HTTPException(502, str(e))


@app.post("/api/datasets/{ds_id}/insights")
async def insights(request: Request, ds_id: str, refresh: bool = False, body: BrainIn | None = None):
    _meta_or_404(ds_id, request)
    brain = _brain_or_502(request, body.completions if body else None)
    return await run_ai(analyst.get_insights, ds_id, brain, refresh)


@app.post("/api/datasets/{ds_id}/suggestions")
async def suggestions(request: Request, ds_id: str, body: BrainIn | None = None):
    """More AI-suggested analyses, different from the ones already shown."""
    _meta_or_404(ds_id, request)
    brain = _brain_or_502(request, body.completions if body else None)
    return await run_ai(analyst.more_suggestions, ds_id, brain)


@app.post("/api/datasets/{ds_id}/ask")
async def ask(request: Request, ds_id: str, body: AskIn):
    _meta_or_404(ds_id, request)
    brain = _brain_or_502(request, body.completions)
    return await run_ai(analyst.ask, ds_id, body.question, brain, body.history, body.format, body.fast)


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
