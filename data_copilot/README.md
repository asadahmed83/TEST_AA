# Data Orbit 🪐 — AI Powered Data Analyzer

**Current version: v1.0.0.** See [CHANGELOG.md](CHANGELOG.md) for what's in each version and how to load an older one.

Upload a data file → DuckDB loads it → an AI "brain" understands it and suggests analyses →
ask questions in plain English **or** write your own SQL. Answers come back as text, tables, or charts.

**v1 scope:** file uploads. **Roadmap:** live database connections for Pro users (see below).

## Stack

| Layer | Choice |
|---|---|
| API | Python 3.10+ · FastAPI |
| Compute | DuckDB (in-process, serverless-friendly — one `.duckdb` file per dataset) |
| Brain | Pluggable, chosen by each user in the app: **Browser AI** (WebLLM on the user's GPU) · **Ollama** · **Gemini** · **Anthropic** · **Gemma 3** (MediaPipe on the user's GPU, beta) |
| Frontend | Plain HTML/JS + Plotly.js (no build step) |
| Serverless | Stateless request handling; `lambda_handler.py` (Mangum) for AWS Lambda |

## Using it

**End users:** open the hosted URL in a browser → upload a file → go. Nothing to install.
Each browser gets its own private workspace (datasets aren't visible to anyone else).

**Run it yourself (one command)** — needs [Docker Desktop](https://www.docker.com/products/docker-desktop/):

```bash
docker compose up --build
```

Open http://localhost:8002 and pick your AI brain in the app. No config files needed. Datasets persist in a Docker volume between restarts.

**Deploy it** — the same Docker image runs on any container host. They inject `PORT`; users pick
their brain and paste their own API key in the app:
- **Google Cloud Run:** `gcloud run deploy data-copilot --source . --region us-central1` (mount a volume for `DATA_DIR`)
- **Render / Railway / Fly.io:** point at this folder; it detects the `Dockerfile`.
- Hosted visitors use Gemini/Anthropic with their own keys, or run Ollama next to the app and set `OLLAMA_BASE_URL`.

<details><summary>Developer setup without Docker (for hacking on the code)</summary>

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m app        # http://localhost:8002, auto-reloads on code changes
```
</details>

## Choosing the brain (in the app)

Click the **AI Brain** button in the sidebar (it opens automatically on first visit) and tick one.
The top line shows **your device** (GPU and RAM, estimated; click *Adjust* to correct it) and every model
is rated for it: 🟢 runs great · 🟡 OK, slower · 🔴 too large for this device.

| Option | What to enter |
|---|---|
| **Browser AI** (default) | Nothing to install or pay for. Pick a model (the best fit for your device is pre-selected) and click **Download** once; the browser caches it. The model runs on your GPU via [WebLLM](https://github.com/mlc-ai/web-llm) (WebGPU: latest Chrome, Edge, Safari, Firefox), so prompts never leave the device. Models: Qwen3.5 2B / 4B / 9B and Qwen3 4B / 8B. If the device can't run it, the app says so and points to a free Gemini key. |
| **Local Ollama** | Pick an installed model (same list as `ollama list`), or **download one right in the app** from a list rated for your hardware (or type any name from ollama.com/library). If Ollama isn't installed, the card shows a download link and steps. |
| **Gemini** | Your Gemini API key ([get one free](https://aistudio.google.com/apikey)), then pick a model. Default `gemini-3.5-flash-lite`, which works well on the free tier. |
| **Anthropic** | Your Anthropic API key, then pick a model. The dropdown lists the models your key can use (default `claude-opus-5-5`). The app checks each model's capabilities and only sends settings it supports, so older models like Haiku 4.5 work too. |
| **Gemma 3** (beta) | Google's open Gemma model, run in the browser by Google's [MediaPipe LLM Inference](https://ai.google.dev/edge/mediapipe/solutions/genai/llm_inference/web_js) engine (WebGPU: same browsers as Browser AI). Nothing to install. Google's Gemma files need a free Hugging Face login, so a model comes from one of three places: **the server's `models/` folder** (an admin drops `gemma3-1b-it-int4-web.task` from [litert-community/Gemma3-1B-IT](https://huggingface.co/litert-community/Gemma3-1B-IT) there once, and every user downloads it from the app, no login), **a file on your computer** (📁 Choose file), or **a direct link**. The model is kept in the browser after the first time and rated 🟢🟡🔴 like Browser AI. MediaPipe has no JSON grammar, so the app asks for JSON in the prompt, fills any missing keys and retries once on bad JSON. |

**Test connection** does a tiny round-trip before you save. The choice and keys are stored **only in your
browser** (localStorage) and sent with each AI request. They are never written to the server's disk.

> 🔐 With Gemini/Anthropic, the **schema, column stats and a few sample rows** of your data go to the
> provider, plus the first ~40 result rows when writing an answer. Use Browser AI or Ollama if data must stay local.

> **Local means "Ollama reachable from the server".** Running locally (Docker or Python), that's the
> Ollama on your computer. On a hosted deployment it's whatever Ollama the host runs. A visitor's own
> laptop can't be reached from the server.

`.env` is **optional**. It only sets server-side defaults (default model names, `OLLAMA_BASE_URL`,
limits, `PORT`).

## How it works

### Upload & understand
1. File is streamed to disk, loaded into its own DuckDB database (`DATA_DIR/datasets/<id>/data.duckdb`).
   - CSV/TSV/TXT/PSV → DuckDB `read_csv` (auto-detects delimiter/types; falls back to all-text for messy files).
     Free-form `.txt` becomes a `(line_number, line)` table.
   - XLSX/XLS → pandas; **each sheet becomes a table**.
   - JSON/NDJSON → `read_json_auto`; Parquet → `read_parquet`.
   - Column names are normalized to `snake_case` (originals are kept and shown to the AI).
2. DuckDB `SUMMARIZE` profiles every column (type, min/max, distinct, nulls) + sample rows.
3. The brain reads the profile and returns: a summary, column meanings, data-quality notes, and
   **suggested analyses** (cached per dataset; "regenerate" re-runs it).

**How Browser AI works:** the analysis flow (write SQL → run → fix on error → answer) stays on the server,
so all four brains share the same prompts, checks and retries. When the flow needs the model, the server
replies `{"need_completion": {system, prompt, schema, key}}`; the browser runs the model and posts again
with the output appended to `completions`, and the server replays the flow until it finishes. Each output is
tied to a hash of its prompt, so a mismatch is rejected rather than mixed up. Prompts are kept compact for the
4K-token context, and small models get one extra SQL fix attempt.

**Answer check:** with Browser AI, every number in the written answer is checked against the query result
(allowing for rounding like "1.2M" or "32%"). If one doesn't match, the answer is replaced by a plain
summary built from the data, and the card says so.

### Mode 1 — AI Assistant
Pick how to see the answer (**✨ Auto** lets the AI decide, or **Text / Table / Chart**), then click a
suggestion or type a question. **✨ More ideas** asks for new analyses that don't repeat the current ones.
**⚡ Fast mode** (sidebar checkbox, any brain) skips the AI-written answer and shows a summary straight from
the data: same results, one less AI step. Each answer lists how long every step took. The brain writes DuckDB SQL + picks an output
(`text` / `table` / `chart` with a chart spec). The SQL runs **read-only**; if it errors, the error is fed
back and the brain fixes it (up to `SQL_RETRY_ATTEMPTS`). A second call writes the plain-English answer
plus follow-up questions. Every result can be switched Table ⇄ Chart, re-charted, downloaded as CSV,
opened in the SQL editor, or **saved as a new table**. Follow-ups use recent questions as context.

### Mode 2 — SQL Editor
Full DuckDB SQL: `SELECT`, `CREATE TABLE/VIEW`, `INSERT/UPDATE/DELETE`, `DROP`, `ALTER`.
`Ctrl/⌘+Enter` runs. Click a column in the schema panel to insert it. Build charts from any result.

### Safety model
Each query connection runs with `enable_external_access=false` + `lock_configuration=true`, so neither
the AI nor a user can read server files (`read_csv('/etc/passwd')`), `COPY` out, `ATTACH`, `INSTALL`
extensions, or flip settings back. AI mode is additionally restricted to a single `SELECT`. Queries are
cancelled after 60 s; results are capped at `MAX_RESULT_ROWS`.

**Workspaces:** each browser gets an anonymous private workspace (a random `HttpOnly` cookie).
Datasets are invisible to other workspaces (404). This is isolation, not login: clearing cookies or
switching browsers starts a fresh workspace. User accounts are on the roadmap.

## API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Limits + default model names |
| GET | `/api/brain/ollama-models` | Models installed in the reachable Ollama |
| POST | `/api/brain/models` | Models a Gemini/Anthropic key can use (`X-Brain-Provider`, `X-Brain-Key`) |
| POST | `/api/brain/test` | Round-trip check of the selected brain |
| GET/POST | `/api/datasets` | List / upload (multipart `file`) |
| GET/DELETE | `/api/datasets/{id}` | Metadata + profile / delete |
| POST | `/api/datasets/{id}/insights?refresh=` | AI summary + suggested analyses |
| POST | `/api/datasets/{id}/suggestions` | More suggested analyses (no repeats) |
| POST | `/api/datasets/{id}/ask` | `{question, history, format}` → SQL, result, chart spec, answer |
| POST | `/api/brain/ollama-pull` | `{model}` → downloads into Ollama, streams progress (NDJSON) |

| POST | `/api/datasets/{id}/sql` | `{sql}` → result (user SQL) |
| POST | `/api/datasets/{id}/tables` | `{name, sql}` → save a SELECT as a table |

AI routes read the brain from headers: `X-Brain-Provider` (`browser`/`ollama`/`gemini`/`anthropic`),
`X-Brain-Model` (chosen model), `X-Brain-Key` (cloud API key). Browser AI routes also take `completions` in the body.

Interactive docs at http://localhost:8002/docs.

## Project layout

```
data_copilot/
├── app/
│   ├── main.py            # FastAPI routes + static frontend
│   ├── config.py          # optional server defaults (.env)
│   ├── engine.py          # DuckDB storage, sandboxed execution, profiling
│   ├── analyst.py         # insights + question → SQL → answer loop
│   ├── answer_check.py    # verifies numbers in AI answers against the result
│   ├── brain/             # LLM providers behind one interface
│   │   ├── base.py, prompts.py
│   │   ├── browser_brain.py   # Browser AI + Gemma 3 hand-off (model runs in the user's browser)
│   │   └── anthropic_brain.py, gemini_brain.py, ollama_brain.py
│   ├── sources/           # DataSource interface; FileSource (v1)
│   └── static/            # index.html, app.js, style.css, tour.js,
│                          # browser-ai.js + browser-ai-worker.js (WebLLM), gemma-ai.js (MediaPipe)
├── models/              # optional Gemma 3 .task files served to browsers (git-ignored)
├── lambda_handler.py      # AWS Lambda entry (Mangum)
├── sample_data/sales.csv
└── tests/                 # runs with fake brains, no LLM needed: `pytest`
```

## Serverless deployment

The app keeps no in-memory state between requests, so it runs on Cloud Run, Lambda, Fly, etc.
- **Cloud Run / containers:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, with `DATA_DIR` on a mounted volume.
- **AWS Lambda:** handler `lambda_handler.handler`, `DATA_DIR=/tmp/data_copilot`. Note `/tmp` is
  per-instance — use EFS (or the S3 storage on the roadmap) so all instances share datasets.

## Tests

```bash
pytest
```
Covers ingestion (CSV/Excel multi-sheet/TXT), profiling, AI self-correction, chart-spec validation,
SQL mode, save-as-table, the sandbox (file reads/COPY/ATTACH/INSTALL/SET are blocked), the Browser AI
hand-off, the answer number check, answer formats, more suggestions and Ollama downloads. No LLM needed.

## Roadmap
- **Pro: database connectors** — new `DataSource` classes that `ATTACH` Postgres/MySQL/SQLite via
  DuckDB extensions (or Snowflake/BigQuery via their drivers); AI + SQL modes work unchanged.
- User accounts (sign-in, so workspaces follow you across devices); S3/GCS dataset storage for multi-instance serverless; upload rate limits & workspace quotas; saved dashboards;
  streaming answers; joins across multiple uploaded files in one workspace.
