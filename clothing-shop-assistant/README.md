Change: added Ollama, a free AI that runs on your own PC (AI_PROVIDER=ollama).

# Men's Clothing Assistant

A chat assistant for the **Men's Clothing** shop website. Customers can ask about products, prices, sizes in stock, materials, shipping and returns, and browse the catalog next to the chat.

The assistant can use a free local model through Ollama, Google Gemini, or Anthropic Claude, and only answers from the shop's own data. It never makes up prices or stock, and it politely declines questions that aren't about the shop.

> The products in `data/products.json` are **fictional sample data**. Replace them with your real catalog.

## What's inside

| File | What it does |
|---|---|
| `app.py` | Web server: the shop page, `/api/health`, `/api/products`, `/api/chat` |
| `agent.py` | Sends the chat to the chosen AI (Ollama, Gemini or Claude), runs the tools it asks for (max 6 rounds) |
| `tools.py` | The 6 tools: search products, product details, check stock, suggest alternatives, delivery info, calculate shipping |
| `instructions.md` | The assistant's rules and tone. Edit this to change how it behaves |
| `data/products.json` | 26 sample products with sizes and stock |
| `data/delivery.json` | Shipping prices, delivery times, free-shipping rule, returns |
| `static/index.html` | The page: chat on the left, catalog with filters on the right |
| `cli.py` | Use the assistant from the terminal |
| `tests/test_app.py` | Automatic tests (no API key needed) |

## Setup (once)

1. Install **Python 3.11 or newer**.
   - Windows: `winget install Python.Python.3.12`
   - Mac: `brew install python@3.12`
2. Choose the AI "brain" in `.env` (copy `.env.example` to `.env` first):
   - **Ollama (free, runs on your PC):** install from https://ollama.com, then run `ollama pull qwen3:4b` once. Keep `AI_PROVIDER=ollama`.
   - **Google Gemini (free tier, online):** set `AI_PROVIDER=gemini` and `GEMINI_API_KEY=` your key from https://aistudio.google.com/apikey
   - **Anthropic Claude (paid, strongest):** set `AI_PROVIDER=anthropic` and `ANTHROPIC_API_KEY=` your key.
   Never share `.env`.

## Run it

**Windows:** double-click `START.bat`. It sets everything up and opens http://localhost:8000

**Mac / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --port 8000
```
Then open http://localhost:8000

**From the terminal:**
```bash
python cli.py "Do you have the Classic Oxford Shirt in L?"
```

**Run the tests:**
```bash
pytest -q
```

## Things to try
- "Do you have the Classic Oxford Shirt in L?"
- "How much is shipping on a $120 order?"
- "Show me silk items under $50"
- "Do you ship to Canada?"

## Change things
- **Products / stock:** edit `data/products.json`
- **Shipping and returns:** edit `data/delivery.json`
- **How the assistant talks:** edit `instructions.md`
- **Model:** the default is `gemini-3.8-flash`. If Google retires it or you get a "model wasn't found" message, set `GEMINI_MODEL` in `.env` to a current model.
- **Ollama model:** `OLLAMA_MODEL` (default `qwen3:4b`). It must support tools. Bigger models are smarter but slower.
- **Use Claude instead:** put `ANTHROPIC_API_KEY` in `.env` and set `AI_PROVIDER=anthropic`. Default model `claude-opus-5-5`.

Restart the app after editing.
