# Changelog

Versions are git tags (`data-copilot-v1.0.0`, …). Each one is a fixed snapshot you can
load at any time. See **Working with versions** below.

## Unreleased (after v1.0.0)

- **Guided tour:** a 10-step spotlight walkthrough (brain, upload, datasets, schema, suggestions,
  AI Assistant, SQL Editor, theme, replay). Runs once on a browser's first visit, then the AI brain
  picker opens. Replay it anytime with the **?** button next to the theme switch. Keyboard: ← → to
  move, Esc to close.
- **Renamed to Data Orbit — AI Powered Data Analyzer.** New orbit logo: teal→blue tile in light mode,
  midnight-navy tile in dark mode (favicon follows the system theme). The folder is still
  `data_copilot`, so local paths and the `.bat` keep working.
- **Light / dark theme:** toggle button at the top right. Remembers your choice per browser
  (defaults to the system setting). Charts redraw in theme-matched colors when you switch.
- **Local model dropdown:** the Local Resources option now lists every installed Ollama model
  (same list as `ollama list`, with parameter count and size) instead of a text field. ↻ re-scans
  after you pull a new model. Clear messages when Ollama isn't running or has no models.
- Picking a model or typing a key now ticks that option automatically.
- **Hardware estimates for local models:** each model in the dropdown gets a tier dot
  (🟢 light, 🟡 medium, 🟠 heavy, 🔴 very heavy, 🟣 server-class). A card under the dropdown shows
  the memory needed, the GPU VRAM for fast runs, and the computer RAM for CPU-only runs, plus
  quantization and family. The ⓘ explains it's a rule-of-thumb estimate
  (file size × 1.2 + ~1 GB), not a check of the user's machine.
- **Pick the Gemini / Anthropic model:** after entering an API key, a Model dropdown lists the
  models that key can use (Gemini: text-generation models only). Defaults to `gemini-2.5-flash` /
  `claude-opus-5-5`; ↻ reloads. For Claude, the app reads each model's capabilities and only sends
  what it supports (effort, structured outputs, refusal fallback), so older models work too.
  Gemini models that reject a JSON schema fall back to putting the schema in the prompt.
- **Fix:** asking a question now scrolls the page to the new answer once it arrives. Before, only
  the "Thinking…" placeholder scrolled into view, and from the 2nd question on the result landed
  below the screen.

## v1.0.0 (2026-12-05): first version

**Data loading**
- Upload CSV, TSV, TXT, PSV, Excel (`.xlsx`/`.xls`, one table per sheet), JSON/NDJSON, Parquet.
- Each dataset is its own DuckDB file; column names normalized to snake_case.
- Automatic profiling (types, min/max, distinct, nulls, sample rows).

**AI Assistant mode**
- Brain picked in the app: Local (Ollama, model suggested from installed models), Gemini, or
  Anthropic, with Test connection. Keys stay in the browser and are never saved on the server.
- Data summary, column meanings, data-quality notes, and suggested analyses on upload.
- Ask in plain English: SQL is generated, run read-only, and self-corrected on errors.
  Answers come back as text, tables or charts, with follow-up suggestions.
- Save any result as a new table; download CSV; open the query in the SQL editor.

**SQL Editor mode**
- Full DuckDB SQL (SELECT, CREATE TABLE/VIEW, INSERT, UPDATE, DELETE, DROP, ALTER).
- Chart builder (bar, line, area, scatter, pie, histogram) on any result.

**Platform**
- Per-browser private workspaces (cookie-based; not yet user accounts).
- Sandbox: queries cannot touch the server's files, network, or settings.
- Docker image plus `docker compose up --build`, served on port 8002.
- Stateless request handling; AWS Lambda handler included.
- 17 automated tests (`pytest`).

**Known limitations**
- No user accounts: clearing cookies or switching browsers starts a fresh workspace.
- On a hosted deployment, "Local" means an Ollama the server can reach, not the visitor's laptop.
- Datasets live on local disk (`DATA_DIR`); multi-server hosting needs shared storage.

---

## Working with versions

See every saved version:
```bash
git fetch --tags
git tag -l "data-copilot-v*"
```

Look at or run v1 exactly as it was (read-only snapshot):
```bash
git checkout data-copilot-v1.0.0
```

Start new work from v1 (a fresh branch based on the snapshot):
```bash
git checkout -b my-new-idea data-copilot-v1.0.0
```

Go back to the latest code:
```bash
git checkout claude/affectionate-brown-hojdih
```

Compare what changed since v1:
```bash
git diff data-copilot-v1.0.0 -- data_copilot
```
