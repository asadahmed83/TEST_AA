"""The AI part: sends the chat to the AI, runs the tools it asks for, and returns the reply.

Works with three "brains":
  - Ollama: a free model running on your own PC (AI_PROVIDER=ollama)
  - Google Gemini (GEMINI_API_KEY)
  - Anthropic Claude (ANTHROPIC_API_KEY)
Set AI_PROVIDER in .env to choose. Without it, Gemini is used if its key is set, then Claude.
"""

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv

from tools import TOOLS, execute_tool

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")

def _clean_name(value):
    """Fix model names pasted with look-alike dashes, quotes or spaces."""
    return re.sub(r"[\u2010-\u2015\u2212]", "-", value).strip().strip('"\'')


GEMINI_MODEL = _clean_name(os.getenv("GEMINI_MODEL") or "gemini-3.8-flash")
CLAUDE_MODEL = _clean_name(os.getenv("CLAUDE_MODEL") or "claude-opus-5-5")
CLAUDE_EFFORT = os.getenv("CLAUDE_EFFORT", "low")
OLLAMA_MODEL = _clean_name(os.getenv("OLLAMA_MODEL") or "qwen3:4b")
OLLAMA_URL = (os.getenv("OLLAMA_URL") or "http://localhost:11434").rstrip("/")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT") or 300)  # local models on a CPU can be slow
MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 20  # only the last 20 chat messages are sent, to keep requests small

SYSTEM_PROMPT = (HERE / "instructions.md").read_text(encoding="utf-8")

NO_KEY_MESSAGE = (
    "The assistant isn't set up yet: no AI key was found. "
    "Copy .env.example to .env and either set AI_PROVIDER=ollama (free, runs on your PC) "
    "or add a GEMINI_API_KEY, then restart the app."
)
SAFETY_MESSAGE = "Sorry, I can't help with that. I can answer questions about our clothes, stock and delivery."
TOO_MANY_STEPS = "Sorry, that took too many steps. Could you ask a simpler question?"
EMPTY_REPLY = "Sorry, I couldn't work that out. Could you rephrase your question?"


def pick_provider():
    choice = os.getenv("AI_PROVIDER", "").strip().lower()
    if choice in ("gemini", "anthropic", "ollama"):
        return choice
    if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
        return "gemini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.getenv("OLLAMA_MODEL"):
        return "ollama"
    return None


def _clean_history(history):
    """Keep only valid user/assistant text messages, starting with a user message."""
    msgs = []
    for m in history or []:
        role, content = m.get("role"), m.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            if msgs and msgs[-1]["role"] == role:
                msgs[-1]["content"] += "\n" + content.strip()  # merge back-to-back messages from the same side
            else:
                msgs.append({"role": role, "content": content.strip()})
    msgs = msgs[-MAX_HISTORY:]
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


def _result(reply, tools_used, error=False):
    return {"reply": reply, "tools_used": tools_used, "error": error}


def run_agent(history, client=None, provider=None):
    """history: list of {"role": "user"|"assistant", "content": str}, ending with the customer's question.

    Returns {"reply": str, "tools_used": [names], "error": bool}.
    """
    messages = _clean_history(history)
    if not messages or messages[-1]["role"] != "user":
        return _result("Please type a question.", [], True)

    provider = provider or pick_provider()
    if provider is None:
        return _result(NO_KEY_MESSAGE, [], True)
    if provider == "gemini":
        return _run_gemini(messages, client)
    if provider == "ollama":
        return _run_ollama(messages, client)
    return _run_claude(messages, client)


# ---------------- Ollama (free, runs on your PC) ----------------

def _run_ollama(messages, http=None):
    """Same tool loop, using Ollama's local chat API: POST /api/chat with a list of tools."""
    import httpx

    http = http or httpx.Client(timeout=OLLAMA_TIMEOUT)
    tools = [{"type": "function",
              "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
             for t in TOOLS]
    chat = [{"role": "system", "content": SYSTEM_PROMPT}] + [dict(m) for m in messages]

    tools_used = []
    try:
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            r = http.post(f"{OLLAMA_URL}/api/chat",
                          json={"model": OLLAMA_MODEL, "messages": chat, "tools": tools, "stream": False})
            if r.status_code != 200:
                return _ollama_error(r, tools_used)
            msg = r.json().get("message") or {}

            calls = msg.get("tool_calls") or []
            if calls:
                if round_no == MAX_TOOL_ROUNDS:
                    break  # still asking for tools after the limit
                chat.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
                for call in calls:
                    fn = call.get("function") or {}
                    name, args = fn.get("name", ""), fn.get("arguments") or {}
                    if isinstance(args, str):  # some models send the arguments as a JSON string
                        try:
                            args = json.loads(args or "{}")
                        except json.JSONDecodeError:
                            args = {}
                    tools_used.append(name)
                    output, _ = execute_tool(name, args if isinstance(args, dict) else {})
                    chat.append({"role": "tool", "tool_name": name, "content": output})
                continue

            # some models write their thinking inside <think> tags; customers shouldn't see it
            text = re.sub(r"<think>.*?</think>", "", msg.get("content") or "", flags=re.S).strip()
            return _result(text or EMPTY_REPLY, tools_used)

        return _result(TOO_MANY_STEPS, tools_used, True)

    except httpx.ConnectError:
        return _result("Can't reach Ollama. Open the Ollama app (or run 'ollama serve'), then try again.", tools_used, True)
    except httpx.TimeoutException:
        return _result("The local model took too long to answer. Try a smaller model (OLLAMA_MODEL in .env).", tools_used, True)


def _ollama_error(r, tools_used):
    try:
        detail = str(r.json().get("error", ""))
    except ValueError:
        detail = r.text
    low = detail.lower()
    if r.status_code == 404 or "not found" in low:
        return _result(f"The model '{OLLAMA_MODEL}' isn't downloaded yet. In a terminal run:  ollama pull {OLLAMA_MODEL}",
                       tools_used, True)
    if "does not support tools" in low:
        return _result(f"The model '{OLLAMA_MODEL}' can't use tools, so it can't check stock. "
                       "Pick a model with tool support (for example qwen3:4b) and set OLLAMA_MODEL in .env.", tools_used, True)
    return _result(f"Ollama returned an error ({r.status_code}): {detail[:300]}", tools_used, True)


# ---------------- Google Gemini ----------------

def _run_gemini(messages, client=None):
    import httpx
    from google import genai
    from google.genai import errors, types

    if client is None:
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not key:
            return _result(NO_KEY_MESSAGE, [], True)
        # Retry automatically when Google is busy (503) or rate-limits us: up to 4 tries, waiting 1s, 2s, 4s...
        retry = types.HttpRetryOptions(attempts=4, initial_delay=1.0, max_delay=8.0,
                                       http_status_codes=[500, 502, 503, 504])  # not 429: retrying burns free quota
        client = genai.Client(api_key=key, http_options=types.HttpOptions(retry_options=retry))

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name=t["name"], description=t["description"],
                                      parameters_json_schema=t["input_schema"])
            for t in TOOLS
        ])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),  # we run the tools ourselves
    )
    contents = [
        types.Content(role="user" if m["role"] == "user" else "model", parts=[types.Part(text=m["content"])])
        for m in messages
    ]

    tools_used = []
    try:
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            response = client.models.generate_content(model=GEMINI_MODEL, contents=contents, config=config)

            if not response.candidates or response.candidates[0].content is None:
                return _result(SAFETY_MESSAGE, tools_used)

            calls = response.function_calls or []
            if calls:
                if round_no == MAX_TOOL_ROUNDS:
                    break  # still asking for tools after the limit
                contents.append(response.candidates[0].content)  # keeps Gemini's thought signatures intact
                parts = []
                for call in calls:
                    tools_used.append(call.name)
                    output, is_error = execute_tool(call.name, dict(call.args or {}))
                    payload = {"error": output} if is_error else {"result": output}
                    parts.append(types.Part(function_response=types.FunctionResponse(
                        id=call.id, name=call.name, response=payload)))
                contents.append(types.Content(role="user", parts=parts))  # all results in one message
                continue

            text = "".join(p.text for p in (response.candidates[0].content.parts or []) if getattr(p, "text", None))
            return _result(text.strip() or EMPTY_REPLY, tools_used)

        return _result(TOO_MANY_STEPS, tools_used, True)

    except errors.ClientError as e:
        if e.code in (400, 401, 403) and "key" in str(e).lower():
            return _result("The Gemini key in .env isn't valid. Check GEMINI_API_KEY and restart the app.", tools_used, True)
        if e.code == 429:
            why = (getattr(e, "message", None) or str(e)).strip()[:400]
            return _result(f"Google's usage limit was hit for model '{GEMINI_MODEL}'. Wait a minute and try again. "
                           f"Google says: {why}", tools_used, True)
        if e.code == 404:
            return _result(f"The model '{GEMINI_MODEL}' wasn't found. Set GEMINI_MODEL in .env to a current Gemini model.", tools_used, True)
        why = (getattr(e, "message", None) or str(e)).strip()[:300]
        return _result(f"The AI service returned an error ({e.code}) for model '{GEMINI_MODEL}'. Google says: {why}",
                       tools_used, True)
    except errors.ServerError as e:
        return _result(f"Google's AI is overloaded right now ({e.code}). Please try again in a minute.", tools_used, True)
    except errors.APIError as e:
        return _result(f"The AI service returned an error ({e.code}). Please try again.", tools_used, True)
    except httpx.TransportError:
        return _result("Couldn't reach the AI service. Check your internet connection.", tools_used, True)


# ---------------- Anthropic Claude ----------------

def _run_claude(messages, client=None):
    import anthropic

    if client is None:
        if not os.getenv("ANTHROPIC_API_KEY"):
            return _result(NO_KEY_MESSAGE, [], True)
        client = anthropic.Anthropic()

    tools_used = []
    try:
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            response = client.beta.messages.create(
                model=CLAUDE_MODEL,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": CLAUDE_EFFORT},
                # If the model declines a request for policy reasons, the API retries on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )

            if response.stop_reason == "refusal":
                return _result(SAFETY_MESSAGE, tools_used)

            if response.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue

            if response.stop_reason == "tool_use":
                if round_no == MAX_TOOL_ROUNDS:
                    break  # still asking for tools after the limit
                messages.append({"role": "assistant", "content": response.content})
                results = []
                for block in response.content:
                    if block.type == "tool_use":
                        tools_used.append(block.name)
                        output, is_error = execute_tool(block.name, block.input)
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": output, "is_error": is_error})
                messages.append({"role": "user", "content": results})  # all results in one message
                continue

            reply = "\n".join(b.text for b in response.content if b.type == "text").strip()
            return _result(reply or EMPTY_REPLY, tools_used)

        return _result(TOO_MANY_STEPS, tools_used, True)

    except anthropic.AuthenticationError:
        return _result("The Claude key in .env isn't valid. Check ANTHROPIC_API_KEY and restart the app.", tools_used, True)
    except anthropic.RateLimitError:
        return _result("The assistant is busy right now. Please try again in a minute.", tools_used, True)
    except anthropic.APIConnectionError:
        return _result("Couldn't reach the AI service. Check your internet connection.", tools_used, True)
    except anthropic.APIStatusError as e:
        return _result(f"The AI service returned an error ({e.status_code}). Please try again.", tools_used, True)
