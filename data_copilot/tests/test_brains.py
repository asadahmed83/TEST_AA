"""Cloud brains: model listing and per-model request shaping (no network)."""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from app.brain import anthropic_brain, gemini_brain
from app.brain.base import BrainError

SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
          "additionalProperties": False}

FULL_CAPS = {
    "structured_outputs": {"supported": True},
    "effort": {"supported": True, **{lv: {"supported": True} for lv in ("low", "medium", "high", "xhigh", "max")}},
}
OLD_CAPS = {"structured_outputs": {"supported": True}, "effort": {"supported": False}}


class FakeAnthropic:
    """Stands in for anthropic.Anthropic; records what would be sent."""
    calls: list = []
    caps = {"claude-opus-5-5": FULL_CAPS, "claude-haiku-4-5": OLD_CAPS}

    def __init__(self, api_key=None):
        rec = FakeAnthropic.calls

        def create(**kw):
            rec.append(kw)
            return NS(stop_reason="end_turn", content=[NS(type="text", text=json.dumps({"ok": True}))])

        self.models = NS(
            retrieve=lambda mid: NS(id=mid, capabilities=FakeAnthropic.caps[mid]),
            list=lambda: [NS(id=k, display_name=k.replace("-", " ").title(), max_input_tokens=1_000_000,
                             capabilities=v) for k, v in FakeAnthropic.caps.items()],
        )
        self.messages = NS(create=create)
        self.beta = NS(messages=NS(create=create))


@pytest.fixture()
def fake_anthropic(monkeypatch):
    FakeAnthropic.calls = []
    anthropic_brain._caps_cache.clear()
    monkeypatch.setattr(anthropic_brain.anthropic, "Anthropic", FakeAnthropic)
    yield FakeAnthropic
    anthropic_brain._caps_cache.clear()


def _brain(monkeypatch, tmp_path, provider, model, key="k"):
    from app import brain, config
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    brain.get_brain.cache_clear()
    return brain.build_brain(provider, model, key)


def test_anthropic_lists_models(fake_anthropic):
    models = anthropic_brain.list_models("k")
    assert [m["id"] for m in models] == ["claude-opus-5-5", "claude-haiku-4-5"]
    assert models[0]["label"] == "Claude Opus 5 5"


def test_anthropic_new_model_gets_effort_schema_and_fallbacks(fake_anthropic, monkeypatch, tmp_path):
    b = _brain(monkeypatch, tmp_path, "anthropic", "claude-opus-5-5")
    assert b.model == "claude-opus-5-5"
    assert b.complete_json("sys", "p", SCHEMA) == {"ok": True}
    kw = fake_anthropic.calls[-1]
    assert kw["output_config"]["effort"] == "medium"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["fallbacks"] == "default"


def test_anthropic_older_model_omits_unsupported_settings(fake_anthropic, monkeypatch, tmp_path):
    b = _brain(monkeypatch, tmp_path, "anthropic", "claude-haiku-4-5")
    assert b.complete_json("sys", "p", SCHEMA) == {"ok": True}
    kw = fake_anthropic.calls[-1]
    assert "effort" not in kw["output_config"]          # Haiku 4.5 rejects effort
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert "fallbacks" not in kw                         # not a fallback-capable model


def test_anthropic_no_structured_outputs_puts_schema_in_prompt(fake_anthropic, monkeypatch, tmp_path):
    fake_anthropic.caps = {**FakeAnthropic.caps, "claude-legacy": {}}
    try:
        b = _brain(monkeypatch, tmp_path, "anthropic", "claude-legacy")
        assert b.complete_json("sys", "p", SCHEMA) == {"ok": True}
        kw = fake_anthropic.calls[-1]
        assert "output_config" not in kw
        assert "JSON Schema" in kw["system"]
    finally:
        fake_anthropic.caps = {"claude-opus-5-5": FULL_CAPS, "claude-haiku-4-5": OLD_CAPS}


def test_effort_falls_back_to_nearest_supported():
    f = anthropic_brain._closest_effort
    assert f("medium", ["low", "medium", "high"]) == "medium"
    assert f("max", ["low", "medium", "high"]) == "high"
    assert f("nonsense", ["low", "high"]) in ("low", "high")


def test_gemini_lists_only_text_models(monkeypatch):
    def model(name, actions=("generateContent",)):
        return NS(name=f"models/{name}", display_name=name.title(), supported_actions=list(actions),
                  input_token_limit=1_048_576)

    listed = [model("gemini-2.5-flash"), model("gemini-2.5-pro"), model("text-embedding-004", ("embedContent",)),
              model("gemini-embedding-001", ("embedContent",)), model("gemini-2.5-flash-preview-tts"),
              model("gemini-2.5-flash-image"), model("imagen-4.0-generate-001", ("predict",))]

    class FakeGenai:
        def __init__(self, api_key):
            self.models = NS(list=lambda: listed)

    monkeypatch.setattr(gemini_brain.genai, "Client", FakeGenai)
    assert [m["id"] for m in gemini_brain.list_models("k")] == ["gemini-2.5-flash", "gemini-2.5-pro"]


def test_cloud_brain_uses_chosen_model(monkeypatch, tmp_path):
    assert _brain(monkeypatch, tmp_path, "gemini", "gemini-2.5-pro").model == "gemini-2.5-pro"
    assert _brain(monkeypatch, tmp_path, "gemini", "").model == "gemini-3.5-flash-lite"  # default


def test_models_endpoint(monkeypatch, tmp_path):
    from app import config
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    config.get_settings.cache_clear()
    import app.main as main
    monkeypatch.setitem(main.CLOUD_LISTERS, "anthropic",
                        lambda key: [{"id": "claude-haiku-4-5", "label": "Haiku", "context": 1},
                                     {"id": "claude-opus-5-5", "label": "Opus", "context": 1}])

    def bad_key(key):
        raise BrainError("Gemini rejected the API key. Double-check it in Brain settings.")
    monkeypatch.setitem(main.CLOUD_LISTERS, "gemini", bad_key)

    c = TestClient(main.app)
    r = c.post("/api/brain/models", headers={"X-Brain-Provider": "anthropic", "X-Brain-Key": "k"})
    assert r.status_code == 200 and r.json()["default"] == "claude-opus-5-5"
    assert c.post("/api/brain/models", headers={"X-Brain-Provider": "anthropic"}).status_code == 400
    assert c.post("/api/brain/models", headers={"X-Brain-Provider": "ollama", "X-Brain-Key": "k"}).status_code == 400
    r = c.post("/api/brain/models", headers={"X-Brain-Provider": "gemini", "X-Brain-Key": "bad"})
    assert r.status_code == 502 and "rejected" in r.json()["detail"]
    config.get_settings.cache_clear()
