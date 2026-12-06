"""The 'brain': a pluggable LLM that returns JSON matching a schema.

Users pick the brain in the web app (Settings → Brain). The choice travels with
each AI request as headers; API keys live only in the user's browser and are
never stored on the server. Server env vars (.env) are optional fallbacks.
"""
from __future__ import annotations

import dataclasses
from functools import lru_cache

from ..config import Settings, get_settings
from .base import Brain, BrainError  # noqa: F401

PROVIDERS = ("browser", "ollama", "anthropic", "gemini", "gemma")


def _make(s: Settings) -> Brain:
    if s.brain_provider == "anthropic":
        from .anthropic_brain import AnthropicBrain
        return AnthropicBrain(s)
    if s.brain_provider == "gemini":
        from .gemini_brain import GeminiBrain
        return GeminiBrain(s)
    if s.brain_provider == "ollama":
        from .ollama_brain import OllamaBrain
        return OllamaBrain(s)
    raise BrainError(f"Unknown brain '{s.brain_provider}'. Use ollama, anthropic or gemini.")


@lru_cache
def get_brain() -> Brain:
    """Server default brain (from env). Used when the browser hasn't picked one."""
    return _make(get_settings())


def build_brain(provider: str | None = None, model: str | None = None,
                api_key: str | None = None, completions: list[dict] | None = None) -> Brain:
    """Brain chosen in the web app. Falls back to the server default if no provider."""
    provider = (provider or "").strip().lower()
    if not provider:
        return get_brain()
    if provider not in PROVIDERS:
        raise BrainError(f"Unknown brain '{provider}'. Use browser, ollama, anthropic, gemini or gemma.")
    model = (model or "").strip()
    if provider == "browser":
        # The model runs in the user's browser; the server only hands it prompts.
        from .browser_brain import BrowserBrain
        return BrowserBrain(model, completions)
    if provider == "gemma":
        # Gemma 3 also runs in the browser (Google's MediaPipe engine): same hand-off.
        from .browser_brain import GemmaBrain
        return GemmaBrain(model, completions)
    api_key = (api_key or "").strip()
    changes: dict = {"brain_provider": provider}
    if provider == "ollama":
        if model:
            changes["ollama_model"] = model
    else:
        # A browser-selected cloud brain must bring its own key — never fall
        # back to a key the server operator may have configured.
        if not api_key:
            name = "Anthropic" if provider == "anthropic" else "Gemini"
            raise BrainError(f"Enter your {name} API key in Settings → Brain.")
        changes[f"{provider}_api_key"] = api_key
        if model:
            changes[f"{provider}_model"] = model
    return _make(dataclasses.replace(get_settings(), **changes))
