"""Google Gemini via the google-genai SDK, with JSON-schema constrained output."""
from __future__ import annotations

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from ..config import Settings
from .base import Brain, BrainError, parse_json


class GeminiBrain(Brain):
    provider = "gemini"

    def __init__(self, s: Settings):
        self.model = s.gemini_model
        self._key = s.gemini_api_key
        self._client = genai.Client(api_key=s.gemini_api_key) if s.gemini_api_key else None

    def status(self) -> dict:
        st = super().status()
        if not self._client:
            st.update(configured=False, detail="No Gemini API key.")
        return st

    def complete_json(self, system: str, prompt: str, schema: dict) -> dict:
        if not self._client:
            raise BrainError("Enter your Gemini API key in Brain settings.")
        try:
            resp = self._client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_json_schema=schema,
                    temperature=0.1,
                ),
            )
        except genai_errors.APIError as e:
            raise BrainError(f"Gemini API error ({getattr(e, 'code', '?')}): {e}") from e
        except Exception as e:
            raise BrainError(f"Could not reach Gemini: {e}") from e
        return parse_json(resp.text or "")
