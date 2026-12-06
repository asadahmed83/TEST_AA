"""Browser AI hand-off, answer number checks, answer format, more suggestions, Ollama pull."""
from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.answer_check import check_answer, plain_summary
from test_app import FakeBrain

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data" / "sales.csv"
BROWSER = {"X-Brain-Provider": "browser", "X-Brain-Model": "Qwen3-4B-q4f16_1-MLC"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app import brain, config
    config.get_settings.cache_clear()
    brain.get_brain.cache_clear()
    from app.main import app
    yield TestClient(app)
    config.get_settings.cache_clear()


def _upload(c):
    r = c.post("/api/datasets", files={"file": ("sales.csv", io.BytesIO(SAMPLE.read_bytes()))})
    assert r.status_code == 200
    return r.json()["id"]


def _drive(c, path, body, model):
    """Play the browser: answer each hand-off with `model` until the server finishes."""
    body = {**body, "completions": []}
    steps = []
    for _ in range(10):
        r = c.post(path, json=body, headers=BROWSER)
        assert r.status_code == 200, r.text
        out = r.json()
        if "need_completion" not in out:
            return out, steps
        need = out["need_completion"]
        steps.append(need)
        assert need["step"] == len(body["completions"])
        result = model.complete_json(need["system"], need["prompt"], need["schema"])
        body["completions"].append({"key": need["key"], "output": json.dumps(result), "ms": 1000 + len(steps)})
    raise AssertionError("never finished")


def test_browser_ask_round_trips_with_sql_retry(client):
    ds = _upload(client)
    out, steps = _drive(client, f"/api/datasets/{ds}/ask", {"question": "Units by region?"}, FakeBrain())
    # plan (broken SQL) → fixed plan → answer
    assert len(steps) == 3
    assert "Your previous SQL failed" in steps[1]["prompt"]
    assert out["ok"] and out["output"] == "chart" and out["brain"].startswith("browser:")
    assert out["answer_check"]["status"] == "verified"   # "East leads." cites no numbers


def test_browser_insights_and_more_suggestions(client):
    ds = _upload(client)
    ins, steps = _drive(client, f"/api/datasets/{ds}/insights", {}, FakeBrain())
    assert len(steps) == 1 and ins["suggestions"]
    assert len(steps[0]["prompt"]) < 8000                     # compact prompt for a 4K-token model

    class More(FakeBrain):
        def complete_json(self, system, prompt, schema):
            assert "do NOT repeat" in prompt and "Total units by region?" in prompt
            return {"suggestions": [
                {"title": "dup", "question": "Total units by region?", "output": "chart"},
                {"title": "Top products", "question": "Top 5 products by revenue?", "output": "table"}]}

    more, _ = _drive(client, f"/api/datasets/{ds}/suggestions", {}, More())
    assert [s["question"] for s in more["new"]] == ["Top 5 products by revenue?"]   # duplicate dropped
    assert len(more["suggestions"]) == len(ins["suggestions"]) + 1


def test_browser_out_of_sync_completion_is_rejected(client):
    ds = _upload(client)
    body = {"question": "Units by region?", "completions": [{"key": "wrong", "output": "{}"}]}
    r = client.post(f"/api/datasets/{ds}/ask", json=body, headers=BROWSER)
    assert r.status_code == 502 and "out of sync" in r.json()["detail"]


def test_made_up_number_is_replaced_by_plain_summary(client):
    ds = _upload(client)

    class Fibber(FakeBrain):
        def complete_json(self, system, prompt, schema):
            if "answer" in schema["properties"]:
                return {"answer": "East sold 999,999 units.", "follow_ups": []}
            return super().complete_json(system, prompt, schema)

    out, _ = _drive(client, f"/api/datasets/{ds}/ask", {"question": "Units by region?"}, Fibber())
    assert out["answer_check"] == {"status": "replaced", "unmatched": ["999,999"]}
    assert "999,999" not in out["answer"] and "First row" in out["answer"]


def test_format_choice_is_sent_to_model_and_enforced(client):
    ds = _upload(client)
    out, steps = _drive(client, f"/api/datasets/{ds}/ask", {"question": "Units by region?", "format": "table"},
                        FakeBrain())
    assert "The user wants a TABLE" in steps[0]["prompt"]
    assert out["output"] == "table" and out["chart"] is None and out["format"] == "table"
    r = client.post(f"/api/datasets/{ds}/ask", json={"question": "x", "format": "pie"}, headers=BROWSER)
    assert r.status_code == 422


@pytest.mark.parametrize("answer,ok", [
    ("Total revenue was 1,234,567.89.", True),
    ("Revenue was about 1.23M.", True),
    ("Revenue was about $1.2 million.", True),
    ("East has 32% of sales.", True),          # stored as 0.32
    ("East has 32.5% of sales.", True),
    ("The top 5 regions in 2024 ...", True),   # small counts and years are ignored
    ("There are 4 rows.", True),
    ("Revenue was 1,300,000.", False),
    ("Average was 7.25.", False),
])
def test_check_answer(answer, ok):
    result = {"columns": [], "row_count": 4, "rows": [
        ["East", 1234567.89, 0.32, date(2024, 1, 1)], ["West", 99.5, 0.325, "2024-02"]]}
    assert (check_answer(answer, result) == []) is ok


def test_plain_summary():
    assert "no rows" in plain_summary(["a"], {"rows": [], "row_count": 0})
    assert plain_summary(["total_units"], {"rows": [[1234]], "row_count": 1}) == "Result: total units: 1,234."


def test_ollama_pull_streams_progress(client, monkeypatch):
    import app.main as main

    lines = [{"status": "pulling manifest"}, {"status": "downloading", "total": 100, "completed": 50},
             {"status": "success"}]

    def handler(req):
        assert json.loads(req.content)["model"] == "qwen3:4b"
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines))

    fake_ollama = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main.httpx, "stream", lambda method, url, **k: fake_ollama.stream(method, url, json=k["json"]))
    r = client.post("/api/brain/ollama-pull", json={"model": "qwen3:4b"})
    got = [json.loads(x) for x in r.text.splitlines()]
    assert got[-1]["status"] == "success" and got[1]["completed"] == 50
    assert client.post("/api/brain/ollama-pull", json={"model": "bad name; rm"}).status_code == 422


class LeanFake(FakeBrain):
    """FakeBrain that also behaves like a small model given the lean schema (no reasoning field)."""
    def complete_json(self, system, prompt, schema):
        out = super().complete_json(system, prompt, schema)
        if "sql" in out and "reasoning" not in schema["properties"]:
            out.pop("reasoning")
        return out


def test_browser_uses_lean_output_and_reports_device_timings(client):
    ds = _upload(client)
    out, steps = _drive(client, f"/api/datasets/{ds}/ask", {"question": "Units by region?"}, LeanFake())
    assert "reasoning" not in steps[0]["schema"]["properties"]          # no reasoning sentence to write
    assert "1-2 short sentences" in steps[2]["prompt"] and "suggest 2 follow-ups" in steps[2]["prompt"]
    names = [t["step"] for t in out["timings"]]
    assert names == ["Write SQL", "Run query (failed)", "Fix SQL", "Run query", "Write answer"]
    assert [t["ms"] for t in out["timings"] if "SQL" in t["step"] or "answer" in t["step"]] == [1001, 1002, 1003]
    assert len(out["follow_ups"]) <= 2


def test_fast_mode_skips_the_answer_step(client):
    ds = _upload(client)
    out, steps = _drive(client, f"/api/datasets/{ds}/ask", {"question": "Units by region?", "fast": True}, LeanFake())
    assert len(steps) == 2                                     # plan + fix, no answer step
    assert out["fast"] and out["follow_ups"] == [] and "First row" in out["answer"]
    assert "Write answer" not in [t["step"] for t in out["timings"]]


def test_fast_mode_and_timings_for_server_side_brains(client, monkeypatch):
    import app.main as main
    fake = FakeBrain()
    monkeypatch.setattr(main, "build_brain", lambda *a, **k: fake)
    ds = _upload(client)
    out = client.post(f"/api/datasets/{ds}/ask", json={"question": "Units by region?", "fast": True}).json()
    assert out["ok"] and out["fast"] and out["reasoning"] == "group by region"   # full schema for cloud brains
    assert [t["step"] for t in out["timings"]][-1] == "Run query"


GEMMA = {"X-Brain-Provider": "gemma", "X-Brain-Model": "gemma3-1b-it-int4-web.task"}


def test_gemma_uses_the_browser_hand_off(client):
    ds = _upload(client)
    body = {"question": "Units by region?", "completions": []}
    model = LeanFake()
    for _ in range(10):
        out = client.post(f"/api/datasets/{ds}/ask", json=body, headers=GEMMA).json()
        if "need_completion" not in out:
            break
        need = out["need_completion"]
        res = model.complete_json(need["system"], need["prompt"], need["schema"])
        # Gemma has no JSON grammar: replies may come fenced with chatter around them.
        body["completions"].append({"key": need["key"], "output": f"Sure!\n```json\n{json.dumps(res)}\n```", "ms": 5})
    assert out["ok"] and out["brain"].startswith("gemma:gemma3-1b")
    assert "reasoning" not in out or not out["reasoning"]


def test_gemma_model_files_are_listed_and_served(client, tmp_path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    (models / "gemma3-1b-it-int4-web.task").write_bytes(b"x" * 1234)
    (models / "notes.txt").write_text("not a model")
    (tmp_path / "secret.task").write_text("outside")
    monkeypatch.setenv("MODELS_DIR", str(models))
    from app import config
    config.get_settings.cache_clear()
    got = client.get("/api/brain/gemma-models").json()["models"]
    assert got == [{"name": "gemma3-1b-it-int4-web.task", "size": 1234, "url": "/models/gemma3-1b-it-int4-web.task"}]
    r = client.get("/models/gemma3-1b-it-int4-web.task")
    assert r.status_code == 200 and len(r.content) == 1234
    assert client.get("/models/notes.txt").status_code == 404
    assert client.get("/models/..%2Fsecret.task").status_code == 404
