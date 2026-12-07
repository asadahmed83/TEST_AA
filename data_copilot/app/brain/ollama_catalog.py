"""Models offered for download in the Local Ollama card.

Each entry says how well the model does at *data analysis* (writing correct SQL
from a question and summarising the result), which matters more here than chat
quality:

    great  strong at SQL / reasoning for its size
    good   works for most questions
    weak   small enough to run almost anywhere, but too small for reliable SQL

Sizes are the default (≈4-bit) download from ollama.com/library. They're built
in so the list works offline; "Refresh" re-checks them live against the Ollama
registry (the same one `ollama pull` uses) and remembers the result.
"""
from __future__ import annotations

import datetime as dt
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

REGISTRY = "https://registry.ollama.ai/v2/library"
MANIFEST = "application/vnd.docker.distribution.manifest.v2+json"

# name, approx GB, family, fit, note, score (0-10: how well it writes SQL and analyses data; picks the recommendation)
_C = [
    # ── great for data analysis ──
    ("qwen3:8b", 5.2, "Qwen", "great", "accurate, good all-rounder", 7),
    ("qwen3:14b", 9.3, "Qwen", "great", "very accurate", 8),
    ("qwen3:30b", 19, "Qwen", "great", "very accurate, fast for its size (MoE)", 9),
    ("qwen3:32b", 20, "Qwen", "great", "top accuracy", 10),
    ("qwen2.5-coder:7b", 4.7, "Qwen", "great", "strong at SQL and code", 7),
    ("qwen2.5-coder:14b", 9.0, "Qwen", "great", "very strong at SQL and code", 8.5),
    ("qwen2.5-coder:32b", 20, "Qwen", "great", "best-in-class at SQL and code", 10),
    ("qwen3-coder:30b", 19, "Qwen", "great", "coding model, strong at SQL", 9),
    ("gpt-oss:20b", 14, "OpenAI", "great", "strong reasoning", 9),
    ("gemma3:12b", 8.1, "Gemma", "great", "accurate", 6.5),
    ("gemma3:27b", 17, "Gemma", "great", "very accurate", 8),
    ("phi4:14b", 9.1, "Phi", "great", "strong reasoning and maths", 7.5),
    ("mistral-small3.2:24b", 15, "Mistral", "great", "accurate, follows instructions well", 8),
    ("deepseek-r1:14b", 9.0, "DeepSeek", "great", "careful reasoning, slower (thinks first)", 7),
    ("llama3.3:70b", 43, "Llama", "great", "very accurate, needs a big machine", 10),
    # ── good ──
    ("qwen3:4b", 2.5, "Qwen", "good", "fast, good balance", 6),
    ("qwen2.5:7b", 4.7, "Qwen", "good", "solid all-rounder", 5),
    ("llama3.1:8b", 4.9, "Llama", "good", "good all-rounder", 5),
    ("gemma3:4b", 3.3, "Gemma", "good", "fast", 4),
    ("mistral:7b", 4.4, "Mistral", "good", "fast all-rounder", 4),
    ("granite3.3:8b", 4.9, "IBM Granite", "good", "business-focused", 5),
    ("deepseek-r1:8b", 5.2, "DeepSeek", "good", "reasoning, slower (thinks first)", 5),
    ("phi4-mini:3.8b", 2.5, "Phi", "good", "small, decent reasoning", 4),
    ("qwen2.5-coder:3b", 1.9, "Qwen", "good", "small, still decent at SQL", 4.5),
    # ── weak: runs on almost anything, not reliable for analysis ──
    ("qwen3:1.7b", 1.4, "Qwen", "weak", "very fast, simple questions only", 2),
    ("qwen3:0.6b", 0.5, "Qwen", "weak", "tiny", 1),
    ("llama3.2:3b", 2.0, "Llama", "weak", "small chat model", 2),
    ("llama3.2:1b", 1.3, "Llama", "weak", "tiny chat model", 1),
    ("gemma3:1b", 0.8, "Gemma", "weak", "tiny", 1),
    ("gemma3:270m", 0.3, "Gemma", "weak", "tiny", 0.5),
    ("smollm2:1.7b", 1.8, "SmolLM", "weak", "tiny", 1),
    ("tinyllama:1.1b", 0.6, "TinyLlama", "weak", "tiny", 0.5),
]
CATALOG = [{"name": n, "size_gb": s, "family": f, "fit": fit, "note": note, "score": sc} for n, s, f, fit, note, sc in _C]


def _cache(data_dir: Path) -> Path:
    return data_dir / "ollama_catalog_sizes.json"


def catalog(data_dir: Path) -> dict:
    """The catalog, with live-checked sizes if a refresh has been done."""
    try:
        saved = json.loads(_cache(data_dir).read_text())
    except (OSError, ValueError):
        saved = {}
    sizes = saved.get("sizes", {})
    models = [{**m, "size_gb": sizes.get(m["name"], m["size_gb"]), "checked": m["name"] in sizes} for m in CATALOG]
    return {"models": models, "checked_at": saved.get("checked_at")}


def _size(client: httpx.Client, name: str) -> float | None:
    model, tag = name.split(":", 1) if ":" in name else (name, "latest")
    try:
        r = client.get(f"{REGISTRY}/{model}/manifests/{tag}", headers={"Accept": MANIFEST})
        if r.status_code != 200:
            return None
        total = sum(int(layer.get("size", 0)) for layer in r.json().get("layers", []))
        return round(total / 1e9, 1) if total else None
    except (httpx.HTTPError, ValueError, TypeError):
        return None


def refresh(data_dir: Path, client: httpx.Client | None = None) -> dict:
    """Re-check every model's download size against the Ollama registry."""
    own = client is None
    client = client or httpx.Client(timeout=6.0, follow_redirects=True)
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            found = dict(zip([m["name"] for m in CATALOG], pool.map(lambda m: _size(client, m["name"]), CATALOG)))
    finally:
        if own:
            client.close()
    sizes = {k: v for k, v in found.items() if v}
    if sizes:
        data_dir.mkdir(parents=True, exist_ok=True)
        _cache(data_dir).write_text(json.dumps({"sizes": sizes, "checked_at": dt.datetime.now(dt.timezone.utc).isoformat()}))
    out = catalog(data_dir)
    out["live"] = bool(sizes)
    out["checked"] = len(sizes)
    return out
