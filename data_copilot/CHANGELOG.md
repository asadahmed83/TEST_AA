# Changelog

Versions are git tags (`data-copilot-v1.0.0`, …). Each one is a fixed snapshot you can
load at any time. See **Working with versions** below.

## Unreleased (after v2.0.0)

- **Browser AI: "make sure it runs on the GPU" panel.** Shows which graphics chip the browser is really using
  (the same WebGPU adapter WebLLM runs on): ✓ a graphics card, ⚠ built-in graphics, or ⚠ none (graphics
  acceleration off). Says Google Chrome is the preferred browser (Edge works too). Steps for Chrome and Edge:
  turn on graphics acceleration (`chrome://settings/system` / `edge://settings/system/manageSystem#GraphicsAcceleration&1`, with copy buttons since
  pages can't open those links), set the browser to *High performance* in Windows' Graphics settings, restart
  the browser fully (including from the hidden taskbar icons), or the computer if needed, check
  `chrome://gpu` / `edge://gpu` for *WebGPU: Hardware accelerated*, then watch the GPU graph rise in Task Manager
  while a question runs (Activity Monitor's GPU History on a Mac).
  Hovering either settings link (or the ⓘ in front of it) shows a screenshot of the Chrome / Edge setting to switch on.

## v2.0.0 (2026-12-10): Data Orbit

Saved as the git tag `data-copilot-v2.0.0` (see *Working with versions* at the bottom).

- **Dark theme by default:** the app now opens in dark mode for everyone, whatever the system setting. If you
  switch to light with the theme button, that choice is remembered.

- **Logo:** the planet in the Data Orbit logo now has a deep-blue infinity symbol (∞) on it, in both the light
  and dark logos (also the browser tab icon).

- **Gemini key links:** the Gemini card now offers "Set up a Free Gemini API Key" and "Set up a Paid Gemini
  API Key for faster performance" (Google's billing page, which lifts the free tier's rate limits).

- **Browser AI sizes:** every model in the Browser AI list now shows its size, including downloaded and
  deployed ones (e.g. "Qwen3.5 4B · ~2.6 GB · ▶ Currently Deployed").

- **Delete installed Ollama models:** the Installed model list now has a 🗑 in front of every model. It asks
  first (saying how much space it frees, and warning if it's your chosen brain), then deletes it through Ollama;
  the model reappears in the download list. The Browser AI and Ollama lists share one custom dropdown component.
  New API: `POST /api/brain/ollama-delete`.
- **Bigger Ollama download list:** ~30 models across Qwen, Llama, Gemma, Mistral, Phi, DeepSeek, GPT-OSS,
  Granite, SmolLM and TinyLlama, grouped into "✓ Good for data analysis · fits this PC", "⚠ Fits, but too small
  for reliable data analysis" and "🔴 Too large for this PC", each with its size. The recommended model (⭐) is
  the best one for data analysis that runs great on your hardware. A detail line explains the selected model
  (fit, memory needed), the Download button names the model and size (amber when it's too large), and **↻**
  re-checks sizes live against the Ollama registry and re-scans installed models. New API:
  `GET /api/brain/ollama-catalog[?refresh=1]`.
- **Ollama status chip** in the top-right of the Local Ollama card: green **✓ Ollama is installed** when the app
  finds Ollama. When it doesn't: **⚠ Ollama is either not installed or closed** (tells you how to find
  it: 🔍 on the taskbar or Windows key + S, or ⌘ + Space on a Mac, then search "Ollama"; a web page can't start
  programs itself. While the Brain window is open the app checks every 3 s and turns green once Ollama starts) and
  **⬇ Click here to install Ollama** (ollama.com/download; the installer also updates and starts an existing Ollama).
- **Adjust specs** button in the brain picker's device line: a pill with a ⚙ icon (turns ✓ **Done** while the
  settings are open), replacing the small underlined link. Local Ollama shows the same green **Free** badge as Browser AI.
- **Remove Browser AI models:** a downloaded model shows **🗑 Remove from this device**, which deletes it from
  the browser and frees its disk space (after a confirmation that says how much). Removing the deployed model
  stops it and frees its GPU memory first; if it was the chosen AI brain, the brain button flags it. The model
  list is now a custom dropdown with a small 🗑 in front of every downloaded model (keyboard friendly: arrows,
  Enter, Delete, Escape), and a smaller "⭐ Recommended" tag so every row fits.
- **Browser AI model list shows what's on your device:** models are grouped into "✓ Ready to be
  deployed on this device:" and "⬇ Needs a one-time download:", each marked ✓ Downloaded, Ready to Deploy,
  ▶ Currently Deployed, or its size with Download Now. The button for a downloaded model reads **Deploy Model**.
  The recommended model is starred (⭐), and if you pick another one the card names the recommended model with
  a one-click **Use it**.
- **Compact upload box:** one row (icon, title, "CSV, Excel, JSON, Parquet · 200 MB"), about a third of the
  old height. An ⓘ next to the title shows every supported file type grouped by kind (text tables, Excel, JSON,
  Parquet), the size limit, and that multi-sheet Excel files load each sheet as a table.
- **Delete datasets, clearly:** every dataset row now has a visible 🗑 button and shows its size on the server
  and upload date. The Datasets header shows the count and total space used, plus **Delete all** (2+ datasets;
  only ever this browser's own datasets). Deleting removes the data from the server's drive and says how much
  was freed. The list scrolls after a few entries instead of pushing the schema down. New API: `DELETE /api/datasets`.
- **⚡ Fast mode** checkbox under the AI Brain button (any brain): skips the AI-written answer step and shows
  a summary straight from the data, with no follow-ups. Same numbers, table and chart; one less AI step per
  question. Remembered per browser; the ⓘ tooltip explains the trade-off.
- **Timing details** under every answer: Load AI model, Write SQL, Run query, Fix SQL, Write answer and the
  total, with the slowest step highlighted. Browser AI steps are timed on the device.
- **Leaner Browser AI output:** no reasoning sentence in the SQL step, 1-2 sentence answers, 2 follow-ups.
- **Browser AI, the new default brain:** a free AI that runs inside the browser on the user's own GPU
  (WebLLM / WebGPU, works in the latest Chrome, Edge, Safari and Firefox). Nothing to install, and
  prompts never leave the device. Models: Qwen3.5 2B / 4B / 9B, Qwen3 4B / 8B, each rated for the
  user's device: 🟢 runs great, 🟡 OK but slower, 🔴 too large. The best fit is pre-selected; one-time
  download with a progress bar, cached by the browser, warmed up automatically on later visits, and
  measured speed shown after loading. Devices that can't run it get a clear message, the option to try
  anyway, and a link to get a free Gemini key (works well with `gemini-3.5-flash-lite`).
- **Your device** line in the brain picker (GPU type, GPU memory, RAM; estimated, adjustable) drives the
  🟢🟡🔴 ratings for both Browser AI and Ollama models.
- **Ollama setup from the app:** if Ollama isn't found, the card shows a download link and steps; once it
  runs, download models right in the app (suggested list rated for your hardware, or any name), with progress.
- **Answer number check:** numbers in Browser AI answers are verified against the query result; if any
  don't match, a plain summary from the data is shown instead, and the card says which one you got.
- **Show as Auto / Text / Table / Chart** picker next to the question box.
- **More suggested analyses:** 8 on upload (was 6), plus a **✨ More ideas** button for new, non-repeating ones.
- **AI Brain button** in the sidebar is bigger and clearly clickable (status dot, model name, Change).
- Brain picker order: Browser AI, Local Ollama, Gemini, Anthropic. Default Gemini model is now
  `gemini-3.5-flash-lite`. Notifications moved to the top right so they no longer cover the Ask button.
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

Look at or run a saved version exactly as it was (read-only snapshot), e.g. v2:
```bash
git checkout data-copilot-v2.0.0
```
To run it, open a terminal in `data_copilot` and run `docker compose up --build`. Don't use the .bat here:
its `git pull` step stops with an error on a snapshot, because you're not on a branch.

Start new work from v2 (a fresh branch based on the snapshot):
```bash
git checkout -b my-new-idea data-copilot-v2.0.0
```

Go back to the latest code:
```bash
git checkout claude/affectionate-brown-hojdih
```

Compare what changed since v2:
```bash
git diff data-copilot-v2.0.0 -- data_copilot
```
