# Men's Clothing Assistant

A chat assistant for the **Men's Clothing** shop website. Customers can ask about products, prices, sizes in stock, materials, shipping and returns, and browse the catalog next to the chat.

The assistant uses Claude and only answers from the shop's own data. It never makes up prices or stock, and it politely declines questions that aren't about the shop.

> The products in `data/products.json` are **fictional sample data**. Replace them with your real catalog.

## What's inside

| File | What it does |
|---|---|
| `app.py` | Web server: the shop page, `/api/health`, `/api/products`, `/api/chat` |
| `agent.py` | Sends the chat to Claude, runs the tools it asks for (max 6 rounds) |
| `tools.py` | The 5 tools: search products, product details, check stock, delivery info, calculate shipping |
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
2. Get an Anthropic API key at https://console.anthropic.com
3. Copy `.env.example` to `.env` and put your key after `ANTHROPIC_API_KEY=`. Never share this file.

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
- **Model:** the default is `claude-opus-5-5`. Set `CLAUDE_MODEL` in `.env` to change it. `CLAUDE_EFFORT` (low / medium / high) trades speed for thoroughness.

Restart the app after editing.
