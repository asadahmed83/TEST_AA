"""End-to-end API tests with a fake brain (no LLM / network needed)."""
from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

SAMPLE = Path(__file__).resolve().parent.parent / "sample_data" / "sales.csv"


class FakeBrain:
    provider, model = "fake", "fake-1"

    def __init__(self):
        self.query_calls = 0

    def status(self):
        return {"provider": "fake", "model": "fake-1", "configured": True, "detail": ""}

    def complete_json(self, system, prompt, schema):
        props = schema["properties"]
        if "ok" in props:
            return {"ok": True}
        if "suggestions" in props:
            return {
                "summary": "Sales orders.", "domain": "retail sales",
                "columns": [{"table": "sales", "name": "units", "meaning": "Units sold"}],
                "data_quality": ["customer_rating has blanks"],
                "suggestions": [{"title": "Sales by region", "question": "Total units by region?", "output": "chart"}],
            }
        if "sql" in props:
            self.query_calls += 1
            if self.query_calls == 1:  # first attempt is broken -> exercises self-correction
                return {"reasoning": "", "sql": "SELECT regionz FROM sales", "output": "table",
                        "chart": {"type": "", "x": "", "y": [], "color": "", "title": ""}}
            return {"reasoning": "group by region",
                    "sql": "SELECT region, sum(units) AS total_units FROM sales GROUP BY 1 ORDER BY 2 DESC",
                    "output": "chart",
                    "chart": {"type": "bar", "x": "region", "y": ["total_units", "nope"], "color": "", "title": "Units"}}
        return {"answer": "East leads.", "follow_ups": ["Why?"]}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from app import brain, config
    config.get_settings.cache_clear()
    brain.get_brain.cache_clear()
    fake = FakeBrain()
    from app.main import app
    import app.main as main
    monkeypatch.setattr(main, "get_brain", lambda: fake)
    monkeypatch.setattr(main, "build_brain", lambda *a, **k: fake)
    yield TestClient(app)
    config.get_settings.cache_clear()
    brain.get_brain.cache_clear()


def _upload(client, name="sales.csv", data=None):
    data = data if data is not None else SAMPLE.read_bytes()
    r = client.post("/api/datasets", files={"file": (name, io.BytesIO(data))})
    assert r.status_code == 200, r.text
    return r.json()


def test_upload_profiles_and_cleans_columns(client):
    meta = _upload(client)
    assert meta["tables"] == ["sales"]
    t = meta["profile"]["tables"][0]
    assert t["row_count"] == 1200
    names = [c["name"] for c in t["columns"]]
    assert "unit_price" in names and "discount" in names
    assert meta["column_maps"]["sales"]["unit_price"] == "Unit Price"


def test_unsupported_and_empty_files(client):
    r = client.post("/api/datasets", files={"file": ("x.exe", io.BytesIO(b"abc"))})
    assert r.status_code == 400
    r = client.post("/api/datasets", files={"file": ("x.csv", io.BytesIO(b""))})
    assert r.status_code == 400


def test_insights_cached(client):
    ds = _upload(client)["id"]
    a = client.post(f"/api/datasets/{ds}/insights").json()
    assert a["suggestions"][0]["title"] == "Sales by region"
    assert client.get(f"/api/datasets/{ds}").json()["insights"]["domain"] == "retail sales"


def test_ask_self_corrects_and_validates_chart(client):
    ds = _upload(client)["id"]
    r = client.post(f"/api/datasets/{ds}/ask", json={"question": "units by region"}).json()
    assert r["ok"]
    assert len(r["attempts"]) == 2 and r["attempts"][0]["error"]
    assert r["output"] == "chart"
    assert r["chart"]["y"] == ["total_units"]  # invalid 'nope' dropped
    assert r["result"]["row_count"] == 4
    assert r["answer"] == "East leads."


def test_sql_mode_create_and_query(client):
    ds = _upload(client)["id"]
    r = client.post(f"/api/datasets/{ds}/sql", json={"sql": "CREATE VIEW big AS SELECT * FROM sales WHERE units > 5"})
    assert r.status_code == 200 and r.json()["schema_changed"]
    assert any(t["name"] == "big" for t in r.json()["profile"]["tables"])
    r = client.post(f"/api/datasets/{ds}/sql", json={"sql": "SELECT count(*) AS n FROM big"})
    assert r.json()["rows"][0][0] > 0


def test_save_as_table(client):
    ds = _upload(client)["id"]
    r = client.post(f"/api/datasets/{ds}/tables", json={"name": "East Orders", "sql": "SELECT * FROM sales WHERE region='East'"})
    assert r.json()["table"] == "east_orders"


@pytest.mark.parametrize("sql", [
    "SELECT * FROM read_csv('/etc/passwd')",
    "COPY sales TO '/tmp/leak.csv'",
    "ATTACH '/tmp/other.db'",
    "INSTALL httpfs",
    "SET enable_external_access = true",
])
def test_sandbox_blocks_filesystem_and_config(client, sql):
    ds = _upload(client)["id"]
    r = client.post(f"/api/datasets/{ds}/sql", json={"sql": sql})
    assert r.status_code == 400, r.text


def test_excel_multi_sheet_and_txt(client):
    import pandas as pd
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as w:
        pd.DataFrame({"Name": ["a", "b"], "Score": [1, 2]}).to_excel(w, sheet_name="Q1", index=False)
        pd.DataFrame({"Name": ["c"], "Score": [3]}).to_excel(w, sheet_name="Q2", index=False)
    assert _upload(client, "scores.xlsx", buf.getvalue())["tables"] == ["scores_q1", "scores_q2"]
    t = _upload(client, "notes.txt", b"just some\nfree text\nhere\n")["profile"]["tables"][0]
    assert [c["name"] for c in t["columns"]] == ["line_number", "line"]


def test_delete(client):
    ds = _upload(client)["id"]
    assert client.delete(f"/api/datasets/{ds}").status_code == 200
    assert client.get(f"/api/datasets/{ds}").status_code == 404
    assert client.get("/api/datasets/..%2F..").status_code == 404


def test_workspaces_are_isolated_per_browser(client):
    from app.main import app
    ds = _upload(client)["id"]
    assert len(client.get("/api/datasets").json()) == 1

    stranger = TestClient(app)  # different browser = no cookie = new workspace
    assert stranger.get("/api/datasets").json() == []
    assert stranger.get(f"/api/datasets/{ds}").status_code == 404
    assert stranger.post(f"/api/datasets/{ds}/sql", json={"sql": "SELECT 1"}).status_code == 404
    assert stranger.delete(f"/api/datasets/{ds}").status_code == 404
    assert client.get(f"/api/datasets/{ds}").status_code == 200  # owner still has it


def test_list_shows_disk_use_and_delete_frees_it(client, tmp_path):
    ds = _upload(client)["id"]
    item = client.get("/api/datasets").json()[0]
    assert item["disk_bytes"] > 0
    r = client.delete(f"/api/datasets/{ds}").json()
    assert r["freed_bytes"] == item["disk_bytes"]
    assert not (tmp_path / "datasets" / ds).exists()          # gone from the drive, not just the list


def test_delete_all_only_touches_my_workspace(client):
    from app.main import app
    mine = [_upload(client)["id"] for _ in range(3)]
    stranger = TestClient(app)
    theirs = _upload(stranger)["id"]
    r = client.delete("/api/datasets").json()
    assert r["deleted"] == 3 and r["freed_bytes"] > 0
    assert client.get("/api/datasets").json() == []
    assert all(client.get(f"/api/datasets/{d}").status_code == 404 for d in mine)
    assert stranger.get(f"/api/datasets/{theirs}").status_code == 200   # other browser's data untouched
    assert client.delete("/api/datasets").json() == {"deleted": 0, "freed_bytes": 0}


def test_brain_test_endpoint(client):
    r = client.post("/api/brain/test", headers={"X-Brain-Provider": "ollama", "X-Brain-Model": "x"})
    assert r.status_code == 200 and r.json()["ok"] is True


def test_ollama_models_unreachable_is_reported(client, monkeypatch):
    from app import config
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:9")  # nothing listens here
    config.get_settings.cache_clear()
    r = client.get("/api/brain/ollama-models").json()
    assert r["reachable"] is False and r["models"] == []


def test_build_brain_from_browser_choice(monkeypatch, tmp_path):
    from app import brain, config
    from app.brain import BrainError, build_brain
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "server-operator-key")
    config.get_settings.cache_clear()
    brain.get_brain.cache_clear()

    b = build_brain("ollama", "nemotron-3.5-bolt:e4b")
    assert (b.provider, b.model) == ("ollama", "nemotron-3.5-bolt:e4b")

    # A browser-picked cloud brain must supply its own key, never the server's.
    with pytest.raises(BrainError, match="API key"):
        build_brain("anthropic", None, "")
    with pytest.raises(BrainError, match="API key"):
        build_brain("gemini", None, None)
    assert build_brain("gemini", None, "k").provider == "gemini"
    assert build_brain("anthropic", None, "k").provider == "anthropic"
    with pytest.raises(BrainError):
        build_brain("openai", None, "k")
    config.get_settings.cache_clear()
    brain.get_brain.cache_clear()


def test_hardware_estimates_are_consistent():
    from app.brain.hardware import estimate_requirements as est
    assert est(None) is None and est(0) is None
    small, mid, big, huge = (est(int(gb * 1e9)) for gb in (2.0, 4.3, 40, 140))
    assert small["tier"] == "light" and small["system_ram_gb"] == 8
    assert mid["memory_gb"] == 7 and mid["system_ram_gb"] == 16 and mid["tier"] == "medium"
    assert big["system_ram_gb"] == 64 and big["tier"] == "very_heavy"
    assert huge["tier"] == "server"
    # Bigger models never need less.
    sizes = [est(int(gb * 1e9)) for gb in (0.5, 1, 2, 4, 8, 16, 32, 64, 128)]
    assert all(a["memory_gb"] <= b["memory_gb"] for a, b in zip(sizes, sizes[1:]))
