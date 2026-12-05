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
| Brain | Pluggable: **Ollama** (local) · **Anthropic** (Claude) · **Gemini**, chosen by each user in the app |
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

Click the **Brain** button in the sidebar (it opens automatically on first visit) and tick one:

| Option | What to enter |
|---|---|
| **Local Resources** (Ollama) | Pick a model from the dropdown. It lists every model Ollama has installed (same as `ollama list`), with size. Click ↻ after pulling a new one. Free, and data stays on your machine. |
| **Gemini** | Your Gemini API key, then pick a model. The dropdown lists the text models your key can use (default `gemini-2.5-flash`). |
| **Anthropic** | Your Anthropic API key, then pick a model. The dropdown lists the models your key can use (default `claude-opus-5-5`). The app checks each model's capabilities and only sends settings it supports, so older models like Haiku 4.5 work too. |

**Test connection** does a tiny round-trip before you save. The choice and keys are stored **only in your
browser** (localStorage) and sent with each AI request. They are never written to the server's disk.

> 🔐 With Gemini/Anthropic, the **schema, column stats and a few sample rows** of your data go to the
> provider, plus the first ~40 result rows when writing an answer. Use Local if data must stay local.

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

### Mode 1 — AI Assistant
Click a suggestion or type a question. The brain writes DuckDB SQL + picks an output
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
| POST | `/api/datasets/{id}/ask` | `{question, history}` → SQL, result, chart spec, answer |

AI routes read the brain from headers: `X-Brain-Provider` (`ollama`/`gemini`/`anthropic`),
`X-Brain-Model` (chosen model), `X-Brain-Key` (cloud API key).
| POST | `/api/datasets/{id}/sql` | `{sql}` → result (user SQL) |
| POST | `/api/datasets/{id}/tables` | `{name, sql}` → save a SELECT as a table |

Interactive docs at http://localhost:8002/docs.

## Project layout

```
data_copilot/
├── app/
│   ├── main.py            # FastAPI routes + static frontend
│   ├── config.py          # optional server defaults (.env)
│   ├── engine.py          # DuckDB storage, sandboxed execution, profiling
│   ├── analyst.py         # insights + question → SQL → answer loop
│   ├── brain/             # LLM providers behind one interface
│   │   ├── base.py, prompts.py
│   │   └── anthropic_brain.py, gemini_brain.py, ollama_brain.py
│   ├── sources/           # DataSource interface; FileSource (v1)
│   └── static/            # index.html, app.js, style.css
├── lambda_handler.py      # AWS Lambda entry (Mangum)
├── sample_data/sales.csv
└── tests/test_app.py      # runs with a fake brain: `pytest`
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
SQL mode, save-as-table, and the sandbox (file reads/COPY/ATTACH/INSTALL/SET are blocked). No LLM needed.

## Roadmap
- **Pro: database connectors** — new `DataSource` classes that `ATTACH` Postgres/MySQL/SQLite via
  DuckDB extensions (or Snowflake/BigQuery via their drivers); AI + SQL modes work unchanged.
- User accounts (sign-in, so workspaces follow you across devices); S3/GCS dataset storage for multi-instance serverless; upload rate limits & workspace quotas; saved dashboards;
  streaming answers; joins across multiple uploaded files in one workspace.
