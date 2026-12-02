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


# ---------- chat with Claude (AI faked) ----------

def test_chat_stock_question_uses_check_stock():
    fake = FakeClient(
        response("tool_use", tool_block("check_stock", {"product": "oxford shirt", "size": "L"})),
        response("end_turn", text_block("Sorry, the Classic Oxford Shirt is sold out in L.")),
    )
    result = agent.run_agent(ask("Do you have the oxford shirt in L?"), client=fake, provider="anthropic")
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
    result = agent.run_agent(ask("How much is shipping on $120?"), client=fake, provider="anthropic")
    assert result["tools_used"] == ["calculate_shipping"]
    assert json.loads(fake.calls[1][-1]["content"][0]["content"])["free_shipping"] is True


def test_chat_off_topic_is_declined_without_tools():
    fake = FakeClient(response("end_turn", text_block("I can only help with shopping at Men's Clothing.")))
    result = agent.run_agent(ask("What's the weather today?"), client=fake, provider="anthropic")
    assert result["tools_used"] == []
    assert "only help" in result["reply"]


def test_chat_multiple_tools_in_one_turn():
    fake = FakeClient(
        response("tool_use",
                 tool_block("check_stock", {"product": "MC-006", "size": "M"}, "a"),
                 tool_block("get_delivery_info", {}, "b")),
        response("end_turn", text_block("Yes, and delivery is 5-7 business days.")),
    )
    result = agent.run_agent(ask("Crew tee in M and delivery time?"), client=fake, provider="anthropic")
    assert result["tools_used"] == ["check_stock", "get_delivery_info"]
    assert len(fake.calls[1][-1]["content"]) == 2  # both results sent back together


def test_chat_stops_after_max_tool_rounds():
    loops = [response("tool_use", tool_block("get_delivery_info", {}, f"t{i}")) for i in range(agent.MAX_TOOL_ROUNDS + 1)]
    result = agent.run_agent(ask("loop"), client=FakeClient(*loops), provider="anthropic")
    assert result["error"] and "too many steps" in result["reply"]


def _no_keys(monkeypatch):
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "AI_PROVIDER"):
        monkeypatch.delenv(k, raising=False)


def test_missing_key_gives_friendly_message(monkeypatch):
    _no_keys(monkeypatch)
    result = agent.run_agent(ask("hi"))
    assert result["error"] and ".env" in result["reply"]


def test_chat_endpoint_without_key(monkeypatch):
    _no_keys(monkeypatch)
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 200
    assert r.json()["error"] is True


def test_provider_choice(monkeypatch):
    _no_keys(monkeypatch)
    assert agent.pick_provider() is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    assert agent.pick_provider() == "anthropic"
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert agent.pick_provider() == "gemini"  # Gemini wins when both are set
    monkeypatch.setenv("AI_PROVIDER", "anthropic")
    assert agent.pick_provider() == "anthropic"


# ---------- chat with Gemini (AI faked) ----------

from google.genai import types  # noqa: E402


def g_text(text):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=[types.Part(text=text)]))])


def g_calls(*calls):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(
        role="model",
        parts=[types.Part(function_call=types.FunctionCall(id=f"c{i}", name=n, args=a)) for i, (n, a) in enumerate(calls)]))])


class FakeGemini:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.models = SimpleNamespace(generate_content=self._gen)

    def _gen(self, model, contents, config):
        self.calls.append(list(contents))
        return self.responses.pop(0)


def test_gemini_stock_question_uses_check_stock():
    fake = FakeGemini(g_calls(("check_stock", {"product": "oxford shirt", "size": "L"})),
                      g_text("Sorry, the Classic Oxford Shirt is sold out in L."))
    result = agent.run_agent(ask("Do you have the oxford shirt in L?"), client=fake, provider="gemini")
    assert result == {"reply": "Sorry, the Classic Oxford Shirt is sold out in L.", "tools_used": ["check_stock"], "error": False}
    fr = fake.calls[1][-1].parts[0].function_response
    assert fr.name == "check_stock" and fr.id == "c0"
    assert json.loads(fr.response["result"])["status"] == "sold out"


def test_gemini_multiple_tools_and_history():
    fake = FakeGemini(g_calls(("calculate_shipping", {"order_total": 120}), ("get_delivery_info", {})),
                      g_text("Shipping is free on $120."))
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello!"},
               {"role": "user", "content": "Shipping on $120?"}]
    result = agent.run_agent(history, client=fake, provider="gemini")
    assert result["tools_used"] == ["calculate_shipping", "get_delivery_info"]
    assert [c.role for c in fake.calls[0]] == ["user", "model", "user"]
    assert len(fake.calls[1][-1].parts) == 2  # both results sent back together


def test_gemini_tool_error_is_reported():
    fake = FakeGemini(g_calls(("get_product", {"product": "Leather Trench Coat"})), g_text("We don't sell that."))
    agent.run_agent(ask("trench coat?"), client=fake, provider="gemini")
    assert "error" in fake.calls[1][-1].parts[0].function_response.response


def test_gemini_off_topic_and_blocked():
    fake = FakeGemini(g_text("I can only help with shopping at Men's Clothing."))
    assert agent.run_agent(ask("Weather?"), client=fake, provider="gemini")["tools_used"] == []
    blocked = FakeGemini(types.GenerateContentResponse(candidates=[]))
    assert agent.run_agent(ask("bad"), client=blocked, provider="gemini")["reply"] == agent.SAFETY_MESSAGE


def test_gemini_stops_after_max_tool_rounds():
    loops = [g_calls(("get_delivery_info", {})) for _ in range(agent.MAX_TOOL_ROUNDS + 1)]
    result = agent.run_agent(ask("loop"), client=FakeGemini(*loops), provider="gemini")
    assert result["error"] and "too many steps" in result["reply"]


def test_model_name_cleanup():
    assert agent._clean_name("gemini\u20113.8\u2011flash ") == "gemini-3.8-flash"
    assert agent._clean_name('"gemini-3.1-flash-lite"') == "gemini-3.1-flash-lite"


# ---------- suggestions ----------

def test_suggest_brown_tshirt_offers_closest_colours():
    r = tools.suggest_alternatives(category="T-Shirts", colour="brown")
    top = r["suggestions"][0]
    assert top["name"] == "Heavyweight Pocket Tee"
    assert set(top["matching_colours"]) == {"Olive", "Rust"}
    assert all(s["category"] == "T-Shirts" for s in r["suggestions"])


def test_suggest_respects_size_budget_and_exclusion():
    r = tools.suggest_alternatives(category="Shirts", size="L", exclude_product="MC-001", max_price=50)
    names = [s["name"] for s in r["suggestions"]]
    assert "Classic Oxford Shirt" not in names
    assert all(s["price"] <= 50 and "L" in s["sizes_in_stock"] for s in r["suggestions"])


def test_suggest_never_crosses_category():
    r = tools.suggest_alternatives(category="Jackets", colour="navy", max_price=100)
    assert [s["name"] for s in r["suggestions"]] == ["Lightweight Running Jacket"]


def test_search_understands_colour_families():
    names = [p["name"] for p in tools.search_products(category="Shirts", colour="blue")["products"]]
    assert "Silk Evening Shirt" in names  # Midnight Navy counts as blue
    assert tools.search_products(colour="brown")["count"] == 0  # we really don't carry brown


def test_products_endpoint_search():
    r = client.get("/api/products", params={"q": "silk"}).json()
    assert r["count"] == 4
    r = client.get("/api/products", params={"q": "navy", "category": "Jackets"}).json()
    assert {p["name"] for p in r["products"]} == {"Waxed Cotton Field Jacket", "Quilted Puffer Jacket", "Unstructured Blazer"}
    assert client.get("/api/products", params={"q": "brown"}).json()["count"] == 0


# ---------- chat with Ollama (fake local server) ----------

import httpx  # noqa: E402


def fake_ollama(*replies, status=200):
    """An httpx client whose /api/chat answers with the given messages, recording each request."""
    sent, queue = [], list(replies)

    def handler(request):
        sent.append(json.loads(request.content))
        if status != 200:
            return httpx.Response(status, json={"error": queue[0]})
        return httpx.Response(200, json={"message": queue.pop(0), "done": True})

    return httpx.Client(transport=httpx.MockTransport(handler)), sent


def o_call(name, args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


def test_ollama_stock_question_uses_tools():
    http, sent = fake_ollama(o_call("check_stock", {"product": "oxford", "size": "L"}),
                             {"role": "assistant", "content": "<think>sold out</think>Sorry, it's sold out in L."})
    result = agent.run_agent(ask("Oxford shirt in L?"), client=http, provider="ollama")
    assert result == {"reply": "Sorry, it's sold out in L.", "tools_used": ["check_stock"], "error": False}
    assert sent[0]["messages"][0]["role"] == "system"
    assert {t["function"]["name"] for t in sent[0]["tools"]} >= {"check_stock", "suggest_alternatives"}
    tool_msg = sent[1]["messages"][-1]
    assert tool_msg["role"] == "tool" and json.loads(tool_msg["content"])["status"] == "sold out"


def test_ollama_string_arguments_are_parsed():
    http, sent = fake_ollama(o_call("calculate_shipping", '{"order_total": 120}'),
                             {"role": "assistant", "content": "Free!"})
    agent.run_agent(ask("Shipping on $120?"), client=http, provider="ollama")
    assert json.loads(sent[1]["messages"][-1]["content"])["free_shipping"] is True


def test_ollama_friendly_errors():
    http, _ = fake_ollama("model 'qwen3:4b' not found", status=404)
    assert "ollama pull" in agent.run_agent(ask("hi"), client=http, provider="ollama")["reply"]
    http, _ = fake_ollama("registry.ollama.ai/library/gemma:2b does not support tools", status=400)
    assert "can't use tools" in agent.run_agent(ask("hi"), client=http, provider="ollama")["reply"]

    def down(request):
        raise httpx.ConnectError("refused")
    http = httpx.Client(transport=httpx.MockTransport(down))
    assert "Open the Ollama app" in agent.run_agent(ask("hi"), client=http, provider="ollama")["reply"]


def test_ollama_chosen_by_ai_provider(monkeypatch):
    _no_keys(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("AI_PROVIDER", "ollama")
    assert agent.pick_provider() == "ollama"
