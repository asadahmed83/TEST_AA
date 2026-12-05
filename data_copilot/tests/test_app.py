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
    from app import analyst, config
    config.get_settings.cache_clear()
    fake = FakeBrain()
    monkeypatch.setattr(analyst, "get_brain", lambda: fake)
    from app.main import app
    import app.main as main
    monkeypatch.setattr(main, "get_brain", lambda: fake)
    yield TestClient(app)
    config.get_settings.cache_clear()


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
