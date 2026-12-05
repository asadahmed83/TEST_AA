"""Google Gemini via the google-genai SDK, with JSON-schema constrained output."""
from __future__ import annotations

import json

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from ..config import Settings
from .base import Brain, BrainError, parse_json

# Text-chat models only: skip embedding, image, speech and live-audio variants.
_SKIP = ("embedding", "image", "tts", "live", "native-audio", "aqa", "imagen", "veo", "learnlm")


def list_models(api_key: str) -> list[dict]:
    """Gemini models this key can use for text generation."""
    client = genai.Client(api_key=api_key)
    out = []
    try:
        for m in client.models.list():
            mid = (m.name or "").removeprefix("models/")
            actions = m.supported_actions or []
            if not mid.startswith("gemini") or "generateContent" not in actions:
                continue
            if any(k in mid for k in _SKIP):
                continue
            out.append({"id": mid, "label": m.display_name or mid, "context": m.input_token_limit})
    except genai_errors.APIError as e:
        if getattr(e, "code", None) in (400, 401, 403):
            raise BrainError("Gemini rejected the API key. Double-check it in Brain settings.") from e
        raise BrainError(f"Gemini API error ({getattr(e, 'code', '?')}): {e}") from e
    except Exception as e:
        raise BrainError(f"Could not reach Gemini: {e}") from e
    return out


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
        def call(with_schema: bool):
            extra = {"response_json_schema": schema} if with_schema else {}
            sys_text = system if with_schema else (
                system + "\n\nRespond with only a JSON object matching this JSON Schema:\n" + json.dumps(schema))
            return self._client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=sys_text,
                    response_mime_type="application/json",
                    temperature=0.1,
                    **extra,
                ),
            )

        try:
            try:
                resp = call(with_schema=True)
            except genai_errors.ClientError as e:
                # Older models may not accept a JSON schema: retry with the schema in the prompt.
                if getattr(e, "code", None) == 400 and "schema" in str(e).lower():
                    resp = call(with_schema=False)
                else:
                    raise
        except genai_errors.APIError as e:
            code = getattr(e, "code", None)
            if code in (401, 403) or (code == 400 and "api key" in str(e).lower()):
                raise BrainError("Gemini rejected the API key. Double-check it in Brain settings.") from e
            if code == 404:
                raise BrainError(f"Gemini model '{self.model}' not found. Pick another in Brain settings.") from e
            if code == 429:
                raise BrainError("Gemini rate limit or quota hit. Try again in a moment.") from e
            raise BrainError(f"Gemini API error ({code}): {e}") from e
        except Exception as e:
            raise BrainError(f"Could not reach Gemini: {e}") from e
        return parse_json(resp.text or "")
