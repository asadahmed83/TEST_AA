"""Claude via the official Anthropic SDK, with structured (JSON-schema) outputs."""
from __future__ import annotations

import json

import anthropic

from ..config import Settings
from .base import Brain, BrainError, parse_json

# Models that accept the server-side refusal fallback with fallbacks="default".
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
EFFORT_ORDER = ("low", "medium", "high", "xhigh", "max")

# Capabilities don't depend on the API key, so cache them per model id.
_caps_cache: dict[str, dict] = {}


def _supported(caps: dict, *path: str) -> bool:
    node = caps
    for k in path:
        if not isinstance(node, dict):
            return False
        node = node.get(k)
    return isinstance(node, dict) and bool(node.get("supported"))


def _closest_effort(wanted: str, levels: list[str]) -> str:
    """The wanted effort if supported, else the nearest supported level."""
    if wanted in levels:
        return wanted
    w = EFFORT_ORDER.index(wanted) if wanted in EFFORT_ORDER else EFFORT_ORDER.index("medium")
    return min(levels, key=lambda lv: abs(EFFORT_ORDER.index(lv) - w))


def _friendly_error(e: Exception, model: str = "") -> BrainError:
    if isinstance(e, anthropic.AuthenticationError):
        return BrainError("Anthropic rejected the API key. Double-check it in Brain settings.")
    if isinstance(e, anthropic.PermissionDeniedError):
        return BrainError("This Anthropic API key doesn't have access to that model.")
    if isinstance(e, anthropic.NotFoundError):
        return BrainError(f"Anthropic model '{model}' not found. Pick another in Brain settings.")
    if isinstance(e, anthropic.RateLimitError):
        return BrainError("Anthropic rate limit hit. Try again in a moment.")
    if isinstance(e, anthropic.APIStatusError):
        return BrainError(f"Anthropic API error ({e.status_code}): {e.message}")
    if isinstance(e, anthropic.APIConnectionError):
        return BrainError(f"Could not reach the Anthropic API: {e}")
    return BrainError(str(e))


def list_models(api_key: str) -> list[dict]:
    """Models this key can use (newest first), with what each supports."""
    client = anthropic.Anthropic(api_key=api_key)
    out = []
    try:
        for m in client.models.list():
            caps = getattr(m, "capabilities", None) or {}
            _caps_cache[m.id] = caps
            out.append({
                "id": m.id,
                "label": getattr(m, "display_name", None) or m.id,
                "context": getattr(m, "max_input_tokens", None),
            })
    except anthropic.APIError as e:
        raise _friendly_error(e) from e
    return out


class AnthropicBrain(Brain):
    provider = "anthropic"

    def __init__(self, s: Settings):
        self.model = s.anthropic_model
        self.effort = s.anthropic_effort
        self.fallbacks = s.anthropic_fallbacks
        self._has_key = bool(s.anthropic_api_key)
        # With no key the SDK still picks up ANTHROPIC_API_KEY / `ant auth login`.
        self.client = anthropic.Anthropic(api_key=s.anthropic_api_key or None)

    def status(self) -> dict:
        st = super().status()
        if not self._has_key:
            st["detail"] = "No server API key; using SDK default credentials if any."
        return st

    def _capabilities(self) -> dict:
        if self.model not in _caps_cache:
            try:
                m = self.client.models.retrieve(self.model)
                _caps_cache[self.model] = getattr(m, "capabilities", None) or {}
            except anthropic.NotFoundError as e:
                raise _friendly_error(e, self.model) from e
            except anthropic.APIError:
                return {}  # unknown: fall back to the safest request shape
        return _caps_cache[self.model]

    def complete_json(self, system: str, prompt: str, schema: dict) -> dict:
        caps = self._capabilities()
        output_config: dict = {}
        # Only send what this model supports, so older models (e.g. Haiku 4.5) still work.
        if _supported(caps, "effort"):
            levels = [lv for lv in EFFORT_ORDER if _supported(caps, "effort", lv)]
            if levels:
                output_config["effort"] = _closest_effort(self.effort, levels)
        if _supported(caps, "structured_outputs"):
            output_config["format"] = {"type": "json_schema", "schema": schema}
        else:
            system += "\n\nRespond with only a JSON object matching this JSON Schema:\n" + json.dumps(schema)
        kwargs = dict(
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        if output_config:
            kwargs["output_config"] = output_config
        try:
            if self.fallbacks and self.model in FALLBACK_MODELS:
                # If Claude declines, the API transparently retries on a fallback model.
                resp = self.client.beta.messages.create(
                    **kwargs,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
            else:
                resp = self.client.messages.create(**kwargs)
        except anthropic.APIError as e:
            raise _friendly_error(e, self.model) from e

        if resp.stop_reason == "refusal":
            raise BrainError("Claude declined this request.")
        if resp.stop_reason == "max_tokens":
            raise BrainError("Claude's response was cut off (max_tokens).")
        text = "".join(b.text for b in resp.content if b.type == "text")
        return parse_json(text)
