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


def test_ollama_catalog_lists_many_families_with_fit(client):
    models = client.get("/api/brain/ollama-catalog").json()["models"]
    assert len(models) >= 25
    assert {"Qwen", "Llama", "Gemma", "Mistral", "Phi"} <= {m["family"] for m in models}
    assert {"great", "good", "weak"} == {m["fit"] for m in models}
    assert all(m["size_gb"] > 0 for m in models)


def test_ollama_catalog_refresh_checks_sizes_live(tmp_path):
    from app.brain import ollama_catalog

    def registry(req):
        if "/qwen3/manifests/8b" in str(req.url):
            return httpx.Response(200, json={"layers": [{"size": 5_000_000_000}, {"size": 234_000_000}]})
        return httpx.Response(404)

    out = ollama_catalog.refresh(tmp_path, httpx.Client(transport=httpx.MockTransport(registry)))
    q = next(m for m in out["models"] if m["name"] == "qwen3:8b")
    assert out["live"] and out["checked"] == 1 and q["size_gb"] == 5.2 and q["checked"]
    # remembered for next time; models the registry didn't answer for keep their built-in size
    again = ollama_catalog.catalog(tmp_path)
    assert next(m for m in again["models"] if m["name"] == "qwen3:8b")["checked"] and again["checked_at"]

    offline = ollama_catalog.refresh(tmp_path / "x", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    assert not offline["live"] and all(not m["checked"] for m in offline["models"])


def test_ollama_delete_model(client, monkeypatch):
    import app.main as main
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, json.loads(req.content)["model"]))
        return httpx.Response(200) if json.loads(req.content)["model"] == "qwen3:4b" else httpx.Response(404, json={"error": "model not found"})

    fake = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(main.httpx, "request", lambda method, url, **k: fake.request(method, url, json=k["json"]))
    assert client.post("/api/brain/ollama-delete", json={"model": "qwen3:4b"}).json() == {"deleted": "qwen3:4b"}
    assert seen == [("DELETE", "/api/delete", "qwen3:4b")]
    assert client.post("/api/brain/ollama-delete", json={"model": "nope:1b"}).status_code == 404
    assert client.post("/api/brain/ollama-delete", json={"model": "bad name; rm"}).status_code == 422
