"""Claude via the official Anthropic SDK, with structured (JSON-schema) outputs."""
from __future__ import annotations

import anthropic

from ..config import Settings
from .base import Brain, BrainError, parse_json


class AnthropicBrain(Brain):
    provider = "anthropic"

    def __init__(self, s: Settings):
        self.model = s.anthropic_model
        self.effort = s.anthropic_effort
        self.fallbacks = s.anthropic_fallbacks
        self._has_key = bool(s.anthropic_api_key)
        # With no key in .env the SDK still picks up ANTHROPIC_API_KEY / `ant auth login`.
        self.client = anthropic.Anthropic(api_key=s.anthropic_api_key or None)

    def status(self) -> dict:
        st = super().status()
        if not self._has_key:
            st["detail"] = "ANTHROPIC_API_KEY is empty in .env; using SDK default credentials if any."
        return st

    def complete_json(self, system: str, prompt: str, schema: dict) -> dict:
        kwargs = dict(
            model=self.model,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={
                "effort": self.effort,
                "format": {"type": "json_schema", "schema": schema},
            },
        )
        try:
            if self.fallbacks:
                # If Claude declines, the API transparently retries on a fallback model.
                resp = self.client.beta.messages.create(
                    **kwargs,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
            else:
                resp = self.client.messages.create(**kwargs)
        except anthropic.AuthenticationError as e:
            raise BrainError("Anthropic rejected the API key. Check ANTHROPIC_API_KEY in .env.") from e
        except anthropic.NotFoundError as e:
            raise BrainError(f"Anthropic model '{self.model}' not found. Check ANTHROPIC_MODEL.") from e
        except anthropic.RateLimitError as e:
            raise BrainError("Anthropic rate limit hit — try again in a moment.") from e
        except anthropic.APIStatusError as e:
            raise BrainError(f"Anthropic API error ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise BrainError(f"Could not reach the Anthropic API: {e}") from e

        if resp.stop_reason == "refusal":
            raise BrainError("Claude declined this request.")
        if resp.stop_reason == "max_tokens":
            raise BrainError("Claude's response was cut off (max_tokens).")
        text = "".join(b.text for b in resp.content if b.type == "text")
        return parse_json(text)
