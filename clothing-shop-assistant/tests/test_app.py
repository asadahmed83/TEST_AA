"""Tests for the shop assistant. The AI is faked, so no API key or internet is needed."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agent  # noqa: E402
import tools  # noqa: E402
from app import app  # noqa: E402

client = TestClient(app)


# ---------- fake AI ----------

def text_block(text):
    return SimpleNamespace(type="text", text=text)


def tool_block(name, args, id_="tu_1"):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=id_)


def response(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))


class FakeClient:
    """Plays back scripted responses and records every request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(json.loads(json.dumps(kwargs["messages"], default=lambda o: o.__dict__)))
        return self.responses.pop(0)


def ask(question):
    return [{"role": "user", "content": question}]


# ---------- server ----------

def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["products"] == 26


def test_index_page():
    r = client.get("/")
    assert r.status_code == 200
    assert "Men's Clothing" in r.text


def test_products_endpoint_filters():
    r = client.get("/api/products", params={"category": "Jeans", "size": "L"}).json()
    names = [p["name"] for p in r["products"]]
    assert "Black Stretch Jeans" not in names  # sold out in L
    assert "Slim Fit Selvedge Jeans" in names
    assert "Shirts" in r["categories"]


# ---------- tools ----------

def test_search_products_by_material_and_price():
    r = tools.search_products(material="silk", max_price=50)
    assert {p["name"] for p in r["products"]} == {"Silk Tie", "Silk Pocket Square"}


def test_search_products_size_filter_skips_sold_out():
    r = tools.search_products(category="Shirts", size="large")
    assert "Classic Oxford Shirt" not in [p["name"] for p in r["products"]]


def test_get_product_by_partial_name():
    p = tools.get_product("oxford")
    assert p["id"] == "MC-001"
    assert p["price"] == 49.00
    assert p["stock_by_size"]["L"]["status"] == "sold out"


def test_check_stock_one_size_and_unknown():
    assert tools.check_stock("MC-003", "S")["status"] == "low stock"
    assert tools.check_stock("Essential Crew Tee", "M")["status"] == "in stock"
    with pytest.raises(ValueError):
        tools.get_product("Leather Trench Coat")


def test_get_delivery_info():
    d = tools.get_delivery_info()
    assert d["free_standard_shipping_over"] == 99.00
    assert "United States" in d["shipping_area"]


def test_calculate_shipping_rules():
    assert tools.calculate_shipping(120)["shipping_cost"] == 0.0
    assert tools.calculate_shipping(99)["shipping_cost"] == 5.99  # must be OVER $99
    assert tools.calculate_shipping(50, "express")["grand_total"] == 64.99
    assert tools.calculate_shipping(150, "express")["shipping_cost"] == 14.99  # express never free


def test_execute_tool_reports_errors():
    out, is_error = tools.execute_tool("check_stock", {"product": "MC-001", "size": "XS"})
    assert is_error and "not made in size" in out
    out, is_error = tools.execute_tool("no_such_tool", {})
    assert is_error


# ---------- chat (AI faked) ----------

def test_chat_stock_question_uses_check_stock():
    fake = FakeClient(
        response("tool_use", tool_block("check_stock", {"product": "oxford shirt", "size": "L"})),
        response("end_turn", text_block("Sorry, the Classic Oxford Shirt is sold out in L.")),
    )
    result = agent.run_agent(ask("Do you have the oxford shirt in L?"), client=fake)
    assert result["tools_used"] == ["check_stock"]
    assert "sold out" in result["reply"]
    tool_result = fake.calls[1][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == "tu_1"
    assert json.loads(tool_result["content"])["status"] == "sold out"


def test_chat_shipping_question_uses_calculate_shipping():
    fake = FakeClient(
        response("tool_use", tool_block("calculate_shipping", {"order_total": 120})),
        response("end_turn", text_block("Standard shipping on $120 is free!")),
    )
    result = agent.run_agent(ask("How much is shipping on $120?"), client=fake)
    assert result["tools_used"] == ["calculate_shipping"]
    assert json.loads(fake.calls[1][-1]["content"][0]["content"])["free_shipping"] is True


def test_chat_off_topic_is_declined_without_tools():
    fake = FakeClient(response("end_turn", text_block("I can only help with shopping at Men's Clothing.")))
    result = agent.run_agent(ask("What's the weather today?"), client=fake)
    assert result["tools_used"] == []
    assert "only help" in result["reply"]


def test_chat_multiple_tools_in_one_turn():
    fake = FakeClient(
        response("tool_use",
                 tool_block("check_stock", {"product": "MC-006", "size": "M"}, "a"),
                 tool_block("get_delivery_info", {}, "b")),
        response("end_turn", text_block("Yes, and delivery is 5-7 business days.")),
    )
    result = agent.run_agent(ask("Crew tee in M and delivery time?"), client=fake)
    assert result["tools_used"] == ["check_stock", "get_delivery_info"]
    assert len(fake.calls[1][-1]["content"]) == 2  # both results sent back together


def test_chat_stops_after_max_tool_rounds():
    loops = [response("tool_use", tool_block("get_delivery_info", {}, f"t{i}")) for i in range(agent.MAX_TOOL_ROUNDS + 1)]
    result = agent.run_agent(ask("loop"), client=FakeClient(*loops))
    assert result["error"] and "too many steps" in result["reply"]


def test_missing_key_gives_friendly_message(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = agent.run_agent(ask("hi"))
    assert result["error"] and ".env" in result["reply"]


def test_chat_endpoint_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 200
    assert r.json()["error"] is True
