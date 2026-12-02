"""Web server: serves the shop page, the catalog and the chat."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel

from agent import run_agent
from tools import CLOTHING_SIZES, load_products, search_products

HERE = Path(__file__).parent
app = FastAPI(title="Men's Clothing Assistant")


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage]


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "products": len(load_products())}


@app.get("/api/products")
def products(category: str | None = None, size: str | None = None, q: str | None = None):
    categories = sorted({p["category"] for p in load_products()})
    result = search_products(query=(q or "").strip()[:100] or None, category=category or None, size=size or None)
    return {"categories": categories, "sizes": CLOTHING_SIZES + ["One Size"], **result}


@app.post("/api/chat")
def chat(req: ChatRequest):  # plain def: FastAPI runs it in a worker thread
    return run_agent([m.model_dump() for m in req.messages])
