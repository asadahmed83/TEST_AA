"""The 'brain': a pluggable LLM that returns JSON matching a schema.

Pick the provider in .env with BRAIN_PROVIDER=ollama|anthropic|gemini.
"""
from __future__ import annotations

from functools import lru_cache

from ..config import get_settings
from .base import Brain, BrainError  # noqa: F401


@lru_cache
def get_brain() -> Brain:
    s = get_settings()
    provider = s.brain_provider
    if provider == "anthropic":
        from .anthropic_brain import AnthropicBrain
        return AnthropicBrain(s)
    if provider == "gemini":
        from .gemini_brain import GeminiBrain
        return GeminiBrain(s)
    if provider == "ollama":
        from .ollama_brain import OllamaBrain
        return OllamaBrain(s)
    raise BrainError(f"Unknown BRAIN_PROVIDER '{provider}'. Use ollama, anthropic or gemini.")
