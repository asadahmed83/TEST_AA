"""The AI part: sends the chat to Claude, runs the tools it asks for, and returns the reply."""

import os
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from tools import TOOLS, execute_tool

HERE = Path(__file__).parent
load_dotenv(HERE / ".env")

MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("CLAUDE_EFFORT", "low")  # low keeps chat replies quick; raise to medium/high if answers feel thin
MAX_TOOL_ROUNDS = 6
MAX_HISTORY = 20  # only the last 20 chat messages are sent, to keep requests small

SYSTEM_PROMPT = (HERE / "instructions.md").read_text(encoding="utf-8")

NO_KEY_MESSAGE = (
    "The assistant isn't set up yet: no AI key was found. "
    "Copy .env.example to .env, put your ANTHROPIC_API_KEY in it, then restart the app."
)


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


def _text_of(response):
    return "\n".join(b.text for b in response.content if b.type == "text").strip()


def run_agent(history, client=None):
    """history: list of {"role": "user"|"assistant", "content": str}, ending with the customer's question.

    Returns {"reply": str, "tools_used": [names], "error": bool}.
    """
    messages = _clean_history(history)
    if not messages or messages[-1]["role"] != "user":
        return {"reply": "Please type a question.", "tools_used": [], "error": True}

    if client is None:
        if not os.getenv("ANTHROPIC_API_KEY"):
            return {"reply": NO_KEY_MESSAGE, "tools_used": [], "error": True}
        client = anthropic.Anthropic()

    tools_used = []
    try:
        for round_no in range(MAX_TOOL_ROUNDS + 1):
            response = client.beta.messages.create(
                model=MODEL,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": EFFORT},
                # If the model declines a request for policy reasons, the API retries on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )

            if response.stop_reason == "refusal":
                return {"reply": "Sorry, I can't help with that. I can answer questions about our clothes, stock and delivery.",
                        "tools_used": tools_used, "error": False}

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

            reply = _text_of(response)
            if not reply:
                reply = "Sorry, I couldn't work that out. Could you rephrase your question?"
            return {"reply": reply, "tools_used": tools_used, "error": False}

        return {"reply": "Sorry, that took too many steps. Could you ask a simpler question?",
                "tools_used": tools_used, "error": True}

    except anthropic.AuthenticationError:
        return {"reply": "The AI key in .env isn't valid. Check ANTHROPIC_API_KEY and restart the app.",
                "tools_used": tools_used, "error": True}
    except anthropic.RateLimitError:
        return {"reply": "The assistant is busy right now. Please try again in a minute.",
                "tools_used": tools_used, "error": True}
    except anthropic.APIConnectionError:
        return {"reply": "Couldn't reach the AI service. Check your internet connection.",
                "tools_used": tools_used, "error": True}
    except anthropic.APIStatusError as e:
        return {"reply": f"The AI service returned an error ({e.status_code}). Please try again.",
                "tools_used": tools_used, "error": True}
