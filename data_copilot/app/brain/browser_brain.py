"""Browser AI: the model runs in the user's browser (WebGPU), not on the server.

The analysis flow (write SQL → run → fix on error → answer) stays here on the
server, so every brain shares the same prompts, checks and retries. When the
flow needs the model, it stops and hands the prompt to the browser:

    1. browser → POST /ask {question, completions: []}
    2. server  → {"need_completion": {system, prompt, schema, key}}
    3. browser runs the model locally, appends {key, output}, and POSTs again
    4. server replays the flow, feeding saved outputs in order, until done

Replays are deterministic (same data, same SQL), and each saved output is tied
to a hash of its prompt so a mismatch is caught instead of silently mixed up.
"""
from __future__ import annotations

import hashlib
import json

from .base import Brain, BrainError, parse_json

MAX_STEPS = 8  # model calls per request: plan + retries + answer, with headroom


def prompt_key(system: str, prompt: str) -> str:
    return hashlib.sha256(f"{system}\x00{prompt}".encode()).hexdigest()[:16]


class NeedCompletion(Exception):
    """The flow needs the browser to run the model on this prompt."""

    def __init__(self, system: str, prompt: str, schema: dict, step: int):
        super().__init__("browser completion needed")
        self.payload = {"system": system, "prompt": prompt, "schema": schema,
                        "key": prompt_key(system, prompt), "step": step}


class BrowserBrain(Brain):
    provider = "browser"
    # Browser models run with a 4K-token context, so prompts are kept compact.
    max_context_chars = 6500
    extra_sql_retries = 1   # small models get one more go at fixing SQL
    check_numbers = True    # verify numbers in the written answer against the data
    lean_output = True      # skip the reasoning sentence; shorter answers and fewer follow-ups

    def __init__(self, model: str, completions: list[dict] | None = None):
        self.model = model or "browser-model"
        self.completions = list(completions or [])
        self.calls = 0

    def complete_json(self, system: str, prompt: str, schema: dict) -> dict:
        step = self.calls
        self.calls += 1
        if step >= MAX_STEPS:
            raise BrainError("Too many AI steps for one request.")
        if step >= len(self.completions):
            raise NeedCompletion(system, prompt, schema, step)
        done = self.completions[step] or {}
        if done.get("key") != prompt_key(system, prompt):
            raise BrainError("Browser AI got out of sync with the server. Please ask again.")
        # How long the model took in the browser (for the timing details shown under each answer).
        self.last_ms = done.get("ms") if isinstance(done.get("ms"), (int, float)) else None
        out = done.get("output")
        return out if isinstance(out, dict) else parse_json(out if isinstance(out, str) else json.dumps(out))


class GemmaBrain(BrowserBrain):
    """Gemma 3 in the browser via MediaPipe. Same hand-off; the browser asks for JSON in the prompt
    (MediaPipe has no JSON grammar), so outputs are parsed tolerantly by parse_json."""
    provider = "gemma"

    def __init__(self, model: str, completions: list[dict] | None = None):
        super().__init__(model or "gemma-3", completions)
