"""Local LLM via Ollama's HTTP API (structured outputs through `format`)."""
from __future__ import annotations

import httpx

from .hardware import estimate_requirements

from ..config import Settings
from .base import Brain, BrainError, parse_json


class OllamaBrain(Brain):
    provider = "ollama"

    def __init__(self, s: Settings):
        self.model = s.ollama_model
        self.base_url = s.ollama_base_url

    def status(self) -> dict:
        st = super().status()
        st["detail"] = f"Ollama at {self.base_url}"
        return st

    def complete_json(self, system: str, prompt: str, schema: dict) -> dict:
        payload = {
            "model": self.model,
            "stream": False,
            "format": schema,
            "options": {"temperature": 0.1},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            r = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=300)
        except httpx.HTTPError as e:
            raise BrainError(
                f"Could not reach Ollama at {self.base_url}. Is `ollama serve` running? ({e})"
            ) from e
        if r.status_code == 404:
            raise BrainError(f"Ollama model '{self.model}' not found. Run: ollama pull {self.model}")
        if r.status_code >= 400:
            raise BrainError(f"Ollama error {r.status_code}: {r.text[:300]}")
        return parse_json(r.json().get("message", {}).get("content", ""))


def list_models(base_url: str) -> list[dict]:
    """Installed models, same list as `ollama list` (raises httpx.HTTPError if unreachable)."""
    r = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=5)
    r.raise_for_status()
    out = []
    for m in r.json().get("models", []):
        details = m.get("details") or {}
        out.append({
            "name": m["name"],
            "size_gb": round(m.get("size", 0) / 1e9, 1) if m.get("size") else None,
            "parameters": details.get("parameter_size") or "",
            "quantization": details.get("quantization_level") or "",
            "family": details.get("family") or "",
            "requirements": estimate_requirements(m.get("size")),
        })
    return sorted(out, key=lambda m: m["name"].lower())
