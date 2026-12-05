from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod


class BrainError(Exception):
    """LLM misconfigured, unreachable, refused, or returned unusable output."""


class Brain(ABC):
    provider: str = "abstract"
    model: str = ""

    @abstractmethod
    def complete_json(self, system: str, prompt: str, schema: dict) -> dict:
        """Return a dict that matches `schema` (a JSON Schema object)."""

    def status(self) -> dict:
        """Cheap config check (no network call)."""
        return {"provider": self.provider, "model": self.model, "configured": True, "detail": ""}


_fence = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_json(text: str) -> dict:
    """Parse model output as a JSON object, tolerating code fences / chatter."""
    if not text or not text.strip():
        raise BrainError("The model returned an empty response.")
    t = _fence.sub("", text.strip())
    try:
        obj = json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start == -1 or end <= start:
            raise BrainError(f"The model did not return JSON: {text[:200]!r}")
        try:
            obj = json.loads(t[start : end + 1])
        except json.JSONDecodeError as e:
            raise BrainError(f"The model returned malformed JSON: {e}") from e
    if not isinstance(obj, dict):
        raise BrainError("The model returned JSON that is not an object.")
    return obj
