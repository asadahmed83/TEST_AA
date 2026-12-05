/* Data Orbit frontend — no build step. */
"use strict";

// Categorical palette in fixed order (validated reference palette), per theme.
const PALETTES = {
  light: ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
  dark: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
};
const theme = () => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const CHART_TYPES = ["bar", "line", "area", "scatter", "pie", "histogram"];
const NUM_RE = /INT|DOUBLE|FLOAT|DECIMAL|REAL|NUMERIC/i;

const state = { datasets: [], current: null, meta: null, history: {}, health: null };
const $ = (s, el = document) => el.querySelector(s);

// ── utils ────────────────────────────────────────────────────
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}

async function api(path, opts = {}) {
  const { brain, ...rest } = opts;
  opts = rest;
  const headers = opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {};
  if (brain) Object.assign(headers, brainHeaders(brain === true ? loadBrainCfg() : brain));
  const res = await fetch(path, {
    headers,
    ...opts,
    body: opts.body && !(opts.body instanceof FormData) ? JSON.stringify(opts.body) : opts.body,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : `HTTP ${res.status}`);
  return data;
}

let toastTimer;
function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), isErr ? 7000 : 3000);
}

const fmt = (v) => {
  if (v == null) return "∅";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 4 });
  return String(v);
};
const isNumCol = (c) => NUM_RE.test(c.type);

// ── health ───────────────────────────────────────────────
async function loadHealth() {
  try {
    const hl = await api("/api/health");
    state.health = hl;
    $("#dz-sub").textContent = `${hl.supported_extensions.join(" ")} · max ${hl.limits.max_upload_mb} MB`;
    $("#file-input").setAttribute("accept", hl.supported_extensions.join(","));
  } catch (e) {
    toast("Server unreachable", true);
  }
}

// ── brain settings (stored only in this browser) ─────────────
const BRAIN_STORE = "dc_brain";
const PROVIDER_LABEL = { ollama: "Local", gemini: "Gemini", anthropic: "Anthropic" };

function loadBrainCfg() {
  try { return JSON.parse(localStorage.getItem(BRAIN_STORE)) || {}; } catch { return {}; }
}

function brainHeaders(cfg) {
  if (!cfg.provider) return {};
  const h = { "X-Brain-Provider": cfg.provider };
  if (cfg.provider === "ollama") h["X-Brain-Model"] = cfg.ollama_model || "";
  else {
    h["X-Brain-Key"] = cfg[`${cfg.provider}_key`] || "";
    if (cfg[`${cfg.provider}_model`]) h["X-Brain-Model"] = cfg[`${cfg.provider}_model`];
  }
  return h;
}

function renderBrainPill() {
  const cfg = loadBrainCfg();
  const pill = $("#brain-status");
  if (!cfg.provider) {
    pill.textContent = "Choose AI brain";
    pill.className = "brain-pill bad";
    return;
  }
  const detail = cfg.provider === "ollama" ? cfg.ollama_model : cfg[`${cfg.provider}_model`] || state.health?.default_models?.[cfg.provider] || "";
  pill.textContent = `Brain: ${PROVIDER_LABEL[cfg.provider]}${detail ? " · " + detail : ""}`;
  pill.className = "brain-pill ok";
}

function draftCfg() {
  const checked = document.querySelector("#brain-modal .opt-head input:checked");
  return {
    provider: checked ? checked.value : "",
    ollama_model: $("#ollama-model").value.trim(),
    gemini_key: $("#gemini-key").value.trim(),
    anthropic_key: $("#anthropic-key").value.trim(),
    gemini_model: $("#gemini-model").value,
    anthropic_model: $("#anthropic-model").value,
  };
}

function selectProvider(p) {
  document.querySelectorAll("#brain-modal .brain-opt").forEach((opt) => {
    const on = opt.dataset.p === p;
    opt.classList.toggle("on", on);
    $(".opt-head input", opt).checked = on;
  });
  setTestMsg("");
}

function setTestMsg(text, kind = "") {
  const m = $("#brain-test-msg");
  m.textContent = text;
  m.className = "small test-msg " + kind;
}

function validateDraft(cfg) {
  if (!cfg.provider) return "Tick one of the options.";
  if (cfg.provider === "ollama" && !cfg.ollama_model) return "Pick a model from the list (start Ollama and click ↻ if it's empty).";
  if (cfg.provider !== "ollama" && !cfg[`${cfg.provider}_key`]) return `Enter your ${PROVIDER_LABEL[cfg.provider]} API key.`;
  return "";
}

async function openBrainModal() {
  const cfg = loadBrainCfg();
  $("#gemini-key").value = cfg.gemini_key || "";
  $("#anthropic-key").value = cfg.anthropic_key || "";
  document.querySelectorAll("#brain-modal .key-wrap input").forEach((i) => (i.type = "password"));
  document.querySelectorAll("#brain-modal .reveal").forEach((b) => (b.textContent = "Show"));
  selectProvider(cfg.provider || "");
  $("#brain-modal").classList.remove("hidden");
  loadOllamaModels(cfg.ollama_model || "");
  ["gemini", "anthropic"].forEach((p) => loadCloudModels(p, cfg[`${p}_model`] || ""));
}

// Fill a cloud provider's model dropdown with the models its API key can use.
const cloudLoadSeq = { gemini: 0, anthropic: 0 };
async function loadCloudModels(p, wanted) {
  const sel = $(`#${p}-model`), hint = $(`#${p}-hint`);
  const key = $(`#${p}-key`).value.trim();
  const keep = wanted ?? sel.value;
  const seq = ++cloudLoadSeq[p];  // ignore answers to older requests (user kept typing)
  hint.className = "small muted hint";
  hint.textContent = "";
  sel.disabled = true;
  if (!key) {
    sel.replaceChildren(h("option", { value: "" }, "Enter your API key to see models"));
    return;
  }
  sel.replaceChildren(h("option", { value: "" }, "Loading models…"));
  try {
    const r = await api("/api/brain/models", { method: "POST", brain: { provider: p, [`${p}_key`]: key } });
    if (seq !== cloudLoadSeq[p]) return;
    if (!r.models.length) {
      sel.replaceChildren(h("option", { value: "" }, "No models available for this key"));
      hint.textContent = "This key can't use any text models.";
      hint.className = "small hint bad";
      return;
    }
    sel.replaceChildren(...r.models.map((m) =>
      h("option", { value: m.id, title: m.context ? `${m.id} · ${Math.round(m.context / 1000).toLocaleString()}K context` : m.id },
        m.label === m.id ? m.id : `${m.label} (${m.id})`)));
    sel.disabled = false;
    const ids = r.models.map((m) => m.id);
    sel.value = keep && ids.includes(keep) ? keep : r.default;
    if (keep && !ids.includes(keep)) {
      hint.textContent = `Your saved model "${keep}" isn't available for this key. Pick another.`;
      hint.className = "small hint bad";
    } else {
      hint.textContent = `${r.models.length} model${r.models.length > 1 ? "s" : ""} available`;
    }
  } catch (e) {
    if (seq !== cloudLoadSeq[p]) return;
    sel.replaceChildren(h("option", { value: "" }, "Couldn't load models"));
    hint.textContent = e.message;
    hint.className = "small hint bad";
  }
}

// Fill the model dropdown with what's installed in Ollama (same list as `ollama list`).
async function loadOllamaModels(wanted) {
  const sel = $("#ollama-model");
  const hint = $("#ollama-hint");
  const keep = wanted ?? sel.value;
  sel.disabled = true;
  state.ollamaModels = [];
  $("#ollama-req").classList.add("hidden");
  sel.replaceChildren(h("option", { value: "" }, "Looking for models…"));
  hint.className = "small muted hint";
  hint.textContent = "";
  let r;
  try {
    r = await api("/api/brain/ollama-models");
  } catch (e) {
    r = { reachable: false, models: [] };
  }
  if (!r.reachable) {
    sel.replaceChildren(h("option", { value: "" }, "Ollama not found"));
    hint.textContent = "Ollama isn't reachable. Start the Ollama app, then click ↻.";
    hint.className = "small hint bad";
    return;
  }
  if (!r.models.length) {
    sel.replaceChildren(h("option", { value: "" }, "No models installed"));
    hint.textContent = "Ollama is running but has no models. Run: ollama pull llama3.1, then click ↻.";
    hint.className = "small hint bad";
    return;
  }
  state.ollamaModels = r.models;
  const label = (m) => [TIER_DOT[m.requirements?.tier] || "⚪", m.name, m.parameters, m.size_gb ? `${m.size_gb} GB` : ""].filter(Boolean).join(" · ").replace(" · ", " ");
  sel.replaceChildren(...r.models.map((m) => h("option", { value: m.name, title: reqTooltip(m) }, label(m))));
  sel.disabled = false;
  if (keep && r.models.some((m) => m.name === keep)) {
    sel.value = keep;
  } else if (keep) {
    hint.textContent = `Your saved model "${keep}" isn't installed anymore. Pick another.`;
    hint.className = "small hint bad";
  }
  if (!hint.textContent) hint.textContent = `${r.models.length} model${r.models.length > 1 ? "s" : ""} installed · 🟢 light → 🔴 heavy`;
  renderModelReq();
}

// ── local model hardware estimates ───────────────────────────
const TIER_DOT = { light: "🟢", medium: "🟡", heavy: "🟠", very_heavy: "🔴", server: "🟣" };
const REQ_NOTE = "Estimate only: model file size × 1.2 + ~1 GB for context. Long chats or bigger context " +
  "windows need more. On Apple Silicon Macs, unified memory counts as both RAM and GPU memory.";

function reqTooltip(m) {
  const q = m.requirements;
  if (!q) return "Hardware estimate unavailable";
  return `${q.tier_label}: needs about ${q.memory_gb} GB of memory\n` +
    `Fast (GPU): ≥ ${q.gpu_vram_gb} GB VRAM\n` +
    `CPU only (slower): ${q.system_ram_gb ? q.system_ram_gb + " GB RAM computer" : "more than 512 GB RAM"}`;
}

function renderModelReq() {
  const card = $("#ollama-req");
  const m = (state.ollamaModels || []).find((x) => x.name === $("#ollama-model").value);
  if (!m) { card.classList.add("hidden"); return; }
  const q = m.requirements;
  const meta = [m.parameters && `${m.parameters} parameters`, m.quantization, m.family && `${m.family} family`].filter(Boolean).join(" · ");
  card.replaceChildren(
    h("div", { class: "req-head" },
      h("span", {}, q ? `${TIER_DOT[q.tier]} ${q.tier_label} · needs ~${q.memory_gb} GB memory` : "Hardware estimate unavailable"),
      h("span", { class: "info", title: REQ_NOTE }, "ⓘ")),
    q && h("div", { class: "row" }, "Fast (GPU): ", h("b", {}, `graphics card with ≥ ${q.gpu_vram_gb} GB VRAM`)),
    q && h("div", { class: "row" }, "CPU only (slower): ",
      h("b", {}, q.system_ram_gb ? `computer with ${q.system_ram_gb} GB RAM` : "more than 512 GB RAM")),
    meta && h("div", { class: "row small" }, meta));
  card.classList.remove("hidden");
}

function closeBrainModal() {
  $("#brain-modal").classList.add("hidden");
}

async function testBrain() {
  const cfg = draftCfg();
  const err = validateDraft(cfg);
  if (err) return setTestMsg(err, "bad");
  setTestMsg("");
  $("#brain-test-msg").append(h("span", { class: "spinner" }), "Testing… (a local model can take ~30 s to load the first time)");
  $("#brain-test").disabled = true;
  try {
    const r = await api("/api/brain/test", { method: "POST", brain: cfg });
    setTestMsg(`✓ Connected to ${PROVIDER_LABEL[r.provider]} · ${r.model} (${(r.ms / 1000).toFixed(1)} s)`, "ok");
    return true;
  } catch (e) {
    setTestMsg(e.message, "bad");
    return false;
  } finally {
    $("#brain-test").disabled = false;
  }
}

function saveBrain() {
  const cfg = draftCfg();
  const err = validateDraft(cfg);
  if (err) return setTestMsg(err, "bad");
  localStorage.setItem(BRAIN_STORE, JSON.stringify(cfg));
  closeBrainModal();
  renderBrainPill();
  toast(`AI brain set to ${PROVIDER_LABEL[cfg.provider]}`);
  if (state.current && !$("#insights .chip")) loadInsights(false);
}

function wireBrainModal() {
  $("#brain-status").addEventListener("click", openBrainModal);
  document.querySelectorAll("#brain-modal .opt-head input").forEach((cb) =>
    cb.addEventListener("change", () => selectProvider(cb.checked ? cb.value : "")));
  // Typing in a field selects its option.
  document.querySelectorAll("#brain-modal .brain-opt").forEach((opt) =>
    opt.querySelectorAll(".field input, .field select").forEach((i) =>
      ["focus", "input", "change"].forEach((ev) => i.addEventListener(ev, () => {
        if (!opt.classList.contains("on")) selectProvider(opt.dataset.p);
      }))));
  document.querySelectorAll("#brain-modal .reveal").forEach((b) => b.addEventListener("click", () => {
    const i = document.getElementById(b.dataset.for);
    i.type = i.type === "password" ? "text" : "password";
    b.textContent = i.type === "password" ? "Show" : "Hide";
  }));
  $("#ollama-model").addEventListener("change", renderModelReq);
  ["gemini", "anthropic"].forEach((p) => {
    let t;
    $(`#${p}-key`).addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => loadCloudModels(p), 700); });
  });
  document.querySelectorAll(".cloud-refresh").forEach((b) => b.addEventListener("click", () => {
    selectProvider(b.dataset.provider);
    loadCloudModels(b.dataset.provider);
  }));
  $("#ollama-refresh").addEventListener("click", () => { selectProvider("ollama"); loadOllamaModels(); });
  $("#brain-test").addEventListener("click", testBrain);
  $("#brain-save").addEventListener("click", saveBrain);
  $("#brain-cancel").addEventListener("click", closeBrainModal);
  $("#brain-modal").addEventListener("click", (e) => { if (e.target.id === "brain-modal") closeBrainModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeBrainModal(); });
}

// ── datasets ─────────────────────────────────────────────────
async function loadDatasets(selectId) {
  state.datasets = await api("/api/datasets");
  const ul = $("#dataset-list");
  ul.replaceChildren(
    ...state.datasets.map((d) =>
      h("li", { class: d.id === (selectId || state.current) ? "active" : "", onclick: () => openDataset(d.id) },
        h("span", {}, d.name),
        h("button", { class: "del", title: "Delete dataset", onclick: (e) => { e.stopPropagation(); deleteDataset(d); } }, "✕"))
    )
  );
  if (!state.datasets.length) ul.append(h("li", { class: "muted small" }, "No datasets yet"));
}

async function deleteDataset(d) {
  if (!confirm(`Delete dataset "${d.name}"?`)) return;
  await api(`/api/datasets/${d.id}`, { method: "DELETE" });
  if (state.current === d.id) {
    state.current = null;
    $("#workspace").classList.add("hidden");
    $("#empty-state").classList.remove("hidden");
    $("#schema").replaceChildren(h("div", { class: "muted small" }, "Select a dataset"));
  }
  loadDatasets();
}

async function upload(file) {
  const dz = $("#dropzone");
  dz.classList.add("busy");
  $(".dz-title", dz).textContent = `Loading ${file.name}…`;
  try {
    const fd = new FormData();
    fd.append("file", file);
    const meta = await api("/api/datasets", { method: "POST", body: fd });
    toast(`Loaded ${meta.tables.length} table(s) from ${meta.name}`);
    await loadDatasets(meta.id);
    await openDataset(meta.id, meta);
  } catch (e) {
    toast(e.message, true);
  } finally {
    dz.classList.remove("busy");
    $(".dz-title", dz).textContent = "Upload a data file";
    $("#file-input").value = "";
  }
}

async function openDataset(id, meta) {
  state.current = id;
  state.meta = meta || (await api(`/api/datasets/${id}`));
  state.history[id] = state.history[id] || [];
  $("#empty-state").classList.add("hidden");
  $("#workspace").classList.remove("hidden");
  [...$("#dataset-list").children].forEach((li, i) => li.classList.toggle("active", state.datasets[i]?.id === id));
  renderHeader();
  renderSchema();
  $("#feed").replaceChildren();
  $("#sql-result").replaceChildren();
  const first = state.meta.profile.tables[0];
  $("#sql-editor").value = first ? `SELECT *\nFROM ${first.name}\nLIMIT 100;` : "";
  loadInsights(false);
}

function renderHeader() {
  const m = state.meta;
  $("#ds-title").textContent = m.name;
  const rows = m.profile.tables.reduce((a, t) => a + t.row_count, 0);
  const kb = m.source?.bytes ? ` · ${(m.source.bytes / 1024).toFixed(0)} KB` : "";
  $("#ds-meta").textContent = `${m.profile.tables.length} table(s) · ${rows.toLocaleString()} rows${kb}`;
}

function renderSchema() {
  const box = $("#schema");
  box.replaceChildren(
    ...state.meta.profile.tables.map((t, i) =>
      h("details", { open: i === 0 },
        h("summary", { title: "Click a name to insert it into the SQL editor" },
          `${t.kind === "view" ? "👁 " : "▦ "}${t.name} `, h("span", { class: "muted small" }, `(${t.row_count.toLocaleString()})`)),
        ...t.columns.map((c) =>
          h("div", { class: "col", title: colTitle(c), onclick: () => insertSql(c.name) },
            h("span", {}, c.name), h("span", { class: "t" }, c.type.toLowerCase())))
      )
    )
  );
}
const colTitle = (c) => [c.min != null && `min: ${c.min}`, c.max != null && `max: ${c.max}`, c.distinct != null && `~${c.distinct} distinct`, c.null_pct ? `${c.null_pct}% null` : null].filter(Boolean).join("\n");

function insertSql(text) {
  switchTab("sql");
  const ed = $("#sql-editor");
  const [s, e] = [ed.selectionStart, ed.selectionEnd];
  ed.setRangeText(text, s, e, "end");
  ed.focus();
}

// ── AI mode: insights ────────────────────────────────────────
async function loadInsights(refresh) {
  const box = $("#insights");
  const id = state.current;
  if (!loadBrainCfg().provider) {
    box.replaceChildren(
      h("h3", {}, "Pick an AI brain to get insights"),
      h("p", { class: "muted" }, "Choose Local (Ollama), Gemini or Anthropic. The SQL Editor works without one."),
      h("button", { class: "btn primary sm", onclick: openBrainModal }, "Choose AI brain"));
    return;
  }
  box.replaceChildren(h("div", { class: "skeleton" }, h("span", { class: "spinner" }), "Understanding your data…"));
  try {
    const ins = await api(`/api/datasets/${id}/insights${refresh ? "?refresh=true" : ""}`, { method: "POST", brain: true });
    if (state.current !== id) return;
    renderInsights(ins);
  } catch (e) {
    if (state.current !== id) return;
    box.replaceChildren(
      h("h3", {}, "AI assistant unavailable"),
      h("p", { class: "error" }, e.message),
      h("p", { class: "muted small" }, "Check the brain settings. The SQL Editor still works."),
      h("div", { class: "chips" },
        h("button", { class: "btn primary sm", onclick: openBrainModal }, "Brain settings"),
        h("button", { class: "btn sm", onclick: () => loadInsights(true) }, "Retry"))
    );
  }
}

function renderInsights(ins) {
  const box = $("#insights");
  const cols = h("details", {}, h("summary", { class: "small muted" }, `Column meanings (${ins.columns.length})`),
    h("ul", {}, ...ins.columns.map((c) => h("li", { class: "small" }, h("b", {}, `${c.table}.${c.name}`), ` — ${c.meaning}`))));
  box.replaceChildren(
    h("h3", {}, "What this data is", h("span", { class: "tag" }, ins.domain || "dataset")),
    h("p", {}, ins.summary),
    ins.data_quality?.length ? h("details", {}, h("summary", { class: "small muted" }, `Data quality notes (${ins.data_quality.length})`),
      h("ul", {}, ...ins.data_quality.map((d) => h("li", { class: "small" }, d)))) : null,
    cols,
    h("div", { class: "section-label" }, "Suggested analyses"),
    h("div", { class: "chips" }, ...ins.suggestions.map((s) =>
      h("button", { class: "chip", title: s.question, onclick: () => ask(s.question) }, h("span", { class: "k" }, s.output), s.title))),
    h("div", { class: "small muted", style: "margin-top:10px" }, `by ${ins.generated_by || "AI"} · `,
      h("a", { href: "#", onclick: (e) => { e.preventDefault(); loadInsights(true); } }, "regenerate"))
  );
}

// ── AI mode: ask ─────────────────────────────────────────────
async function ask(question) {
  question = question.trim();
  if (!question) return;
  const id = state.current;
  const card = h("div", { class: "card" }, h("div", { class: "q" }, question),
    h("div", { class: "skeleton" }, h("span", { class: "spinner" }), "Thinking, writing SQL, running it…"));
  $("#feed").append(card);
  scrollToCard(card);
  $("#ask-input").value = "";
  $("#ask-btn").disabled = true;
  try {
    const r = await api(`/api/datasets/${id}/ask`, { method: "POST", brain: true, body: { question, history: state.history[id].slice(-4) } });
    if (r.ok) state.history[id].push({ question, sql: r.sql });
    renderAnswer(card, r);
    scrollToCard(card);
  } catch (e) {
    card.replaceChildren(h("div", { class: "q" }, question), h("p", { class: "error" }, e.message));
    scrollToCard(card);
  } finally {
    $("#ask-btn").disabled = false;
  }
}

// Bring a feed card's question to the top of the view; the answer reads downward from there.
// Runs after layout so the card's final height (table/chart) is known.
function scrollToCard(card) {
  requestAnimationFrame(() => card.scrollIntoView({ behavior: "smooth", block: "start" }));
}

function renderAnswer(card, r) {
  const kids = [h("div", { class: "q" }, r.question)];
  if (!r.ok) {
    kids.push(h("p", { class: "error" }, r.error), sqlBlock(r.sql, true));
    card.replaceChildren(...kids);
    return;
  }
  kids.push(h("p", { class: "answer" }, r.answer));
  const view = h("div");
  kids.push(view);
  if (r.follow_ups?.length) {
    kids.push(h("div", { class: "chips followups" }, ...r.follow_ups.map((f) => h("button", { class: "chip", onclick: () => ask(f) }, f))));
  }
  if (r.attempts?.length > 1) kids.push(h("div", { class: "small muted" }, `Self-corrected SQL after ${r.attempts.length - 1} failed attempt(s).`));
  card.replaceChildren(...kids);
  // Render after the card is in the DOM so charts size to the real width.
  renderResult(view, r.result, { sql: r.sql, output: r.output, chart: r.chart });
}

function sqlBlock(sql, open = false) {
  return h("details", { open }, h("summary", { class: "small muted" }, "SQL"), h("pre", { class: "sql" }, sql));
}

// ── shared result renderer (table / chart / big number) ──────
function renderResult(container, result, { sql, output = "table", chart = null, allowSave = true } = {}) {
  const st = { view: output, spec: chart || defaultSpec(result) };
  const body = h("div");
  const seg = h("div", { class: "seg" });
  const views = [["table", "▦ Table"], ["chart", "📈 Chart"]];
  if (output === "text") views.unshift(["text", "Answer"]);

  const draw = () => {
    [...seg.children].forEach((b) => b.classList.toggle("on", b.dataset.v === st.view));
    body.replaceChildren();
    if (!result.columns.length) { body.append(h("p", { class: "muted" }, "Statement executed.")); return; }
    if (st.view === "text") body.append(bigNumber(result));
    else if (st.view === "table") body.append(table(result));
    else {
      const builder = chartBuilder(result, st.spec, (s) => { st.spec = s; plot(plotEl, result, s); });
      const plotEl = h("div", { class: "chart" });
      body.append(builder, plotEl);
      plot(plotEl, result, st.spec);
    }
  };
  views.forEach(([v, label]) => seg.append(h("button", { "data-v": v, onclick: () => { st.view = v; draw(); } }, label)));

  const actions = h("div", { class: "result-actions" }, seg,
    h("span", { class: "small muted" }, `${result.row_count.toLocaleString()} row(s)${result.truncated ? " (truncated)" : ""} · ${result.elapsed_ms} ms`),
    h("span", { class: "spacer" }),
    h("button", { class: "btn sm", onclick: () => downloadCsv(result) }, "⬇ CSV"),
    sql && h("button", { class: "btn sm", onclick: () => { $("#sql-editor").value = sql; switchTab("sql"); } }, "Open in SQL"),
    sql && allowSave && h("button", { class: "btn sm", onclick: () => saveAsTable(sql) }, "💾 Save as table"));

  container.replaceChildren(actions, body, sql ? sqlBlock(sql) : "");
  if (!result.columns.length) seg.classList.add("hidden");
  draw();
}

function bigNumber(result) {
  if (result.row_count === 1 && result.columns.length <= 3) {
    return h("div", {}, ...result.columns.map((c, i) =>
      h("div", {}, h("div", { class: "small muted" }, c.name), h("div", { class: "big-number" }, fmt(result.rows[0][i])))));
  }
  return table(result);
}

function table(result) {
  const numIdx = new Set(result.columns.map((c, i) => (isNumCol(c) ? i : -1)));
  const shown = result.rows.slice(0, 1000);
  return h("div", {},
    h("div", { class: "table-wrap" },
      h("table", { class: "grid" },
        h("thead", {}, h("tr", {}, ...result.columns.map((c) => h("th", {}, c.name, h("span", { class: "t" }, c.type.toLowerCase()))))),
        h("tbody", {}, ...shown.map((r) => h("tr", {}, ...r.map((v, i) => h("td", { class: numIdx.has(i) ? "num" : "", title: v == null ? "" : String(v) }, fmt(v)))))))),
    result.rows.length > shown.length ? h("div", { class: "small muted" }, `Showing first ${shown.length} rows — download CSV for all ${result.rows.length}.`) : null);
}

// ── charts ───────────────────────────────────────────────────
function defaultSpec(result) {
  const cols = result.columns;
  const nums = cols.filter(isNumCol).map((c) => c.name);
  const cats = cols.filter((c) => !isNumCol(c)).map((c) => c.name);
  const x = cats[0] || cols[0]?.name || "";
  const y = nums.filter((n) => n !== x).slice(0, 1);
  const isTime = /DATE|TIME/i.test(cols.find((c) => c.name === x)?.type || "");
  return { type: isTime ? "line" : y.length ? "bar" : "histogram", x, y, color: "", title: "" };
}

function chartBuilder(result, spec, onChange) {
  const names = result.columns.map((c) => c.name);
  const sel = (opts, val, multiple = false) => {
    const s = h("select", { multiple });
    opts.forEach((o) => s.append(h("option", { value: o, selected: multiple ? val.includes(o) : val === o }, o || "(none)")));
    return s;
  };
  const tSel = sel(CHART_TYPES, spec.type);
  const xSel = sel(names, spec.x);
  const ySel = sel(names, spec.y, true);
  const cSel = sel(["", ...names], spec.color || "");
  const fire = () => onChange({ type: tSel.value, x: xSel.value, y: [...ySel.selectedOptions].map((o) => o.value), color: cSel.value, title: spec.title });
  [tSel, xSel, ySel, cSel].forEach((s) => s.addEventListener("change", fire));
  return h("div", { class: "chart-builder" }, "Type", tSel, "X", xSel, "Y", ySel, "Series", cSel);
}

function plot(el, result, spec) {
  if (!el.isConnected) { requestAnimationFrame(() => plot(el, result, spec)); return; }
  el._plotArgs = [result, spec];  // so a theme switch can redraw it
  const PALETTE = PALETTES[theme()];
  const surface = cssVar("--surface");
  if (typeof Plotly === "undefined") { el.replaceChildren(h("p", { class: "error" }, "Plotly failed to load (offline?).")); return; }
  const idx = Object.fromEntries(result.columns.map((c, i) => [c.name, i]));
  const col = (n) => result.rows.map((r) => r[idx[n]]);
  const traces = [];
  const t = spec.type;
  const base = (name, i) => ({ name, marker: { color: PALETTE[i % PALETTE.length] }, line: { color: PALETTE[i % PALETTE.length], width: 2 } });

  if (t === "pie") {
    traces.push({ type: "pie", labels: col(spec.x), values: col(spec.y[0]), hole: 0.45, sort: false,
      marker: { colors: PALETTE, line: { color: surface, width: 2 } }, textinfo: "label+percent" });
  } else if (t === "histogram") {
    traces.push({ ...base(spec.x, 0), type: "histogram", x: col(spec.x), marker: { color: PALETTE[0], line: { color: surface, width: 1 } } });
  } else {
    const make = (name, xs, ys, i) => {
      const tr = { ...base(name, i), x: xs, y: ys };
      if (t === "bar") return { ...tr, type: "bar", marker: { color: PALETTE[i % PALETTE.length] } };
      if (t === "scatter") return { ...tr, type: "scatter", mode: "markers", marker: { color: PALETTE[i % PALETTE.length], size: 8, line: { color: surface, width: 1 } } };
      if (t === "area") return { ...tr, type: "scatter", mode: "lines", stackgroup: "one" };
      return { ...tr, type: "scatter", mode: "lines" };
    };
    if (spec.color && spec.y[0]) {
      // Series column: one trace per entity, color keyed by first appearance (stable).
      const groups = new Map();
      result.rows.forEach((r) => {
        const k = String(r[idx[spec.color]]);
        if (!groups.has(k)) groups.set(k, { x: [], y: [] });
        groups.get(k).x.push(r[idx[spec.x]]);
        groups.get(k).y.push(r[idx[spec.y[0]]]);
      });
      [...groups.entries()].slice(0, 8).forEach(([k, g], i) => traces.push(make(k, g.x, g.y, i)));
    } else {
      spec.y.slice(0, 8).forEach((y, i) => traces.push(make(y, col(spec.x), col(y), i)));
    }
  }

  const ink = cssVar("--ink"), ink2 = cssVar("--ink-2"), grid = cssVar("--line"), axis = cssVar("--axis");
  const ax = { gridcolor: grid, linecolor: axis, zeroline: false, tickfont: { color: ink2 }, title: { font: { color: ink2 } }, automargin: true };
  const layout = {
    title: spec.title ? { text: spec.title, font: { size: 14, color: ink }, x: 0, xref: "paper", y: 0.97, yref: "container", yanchor: "top" } : undefined,
    font: { family: "-apple-system, Segoe UI, Inter, Roboto, sans-serif", size: 12, color: ink },
    paper_bgcolor: surface, plot_bgcolor: surface,
    margin: { l: 50, r: 20, t: (spec.title ? 34 : 0) + (traces.length > 1 || t === "pie" ? 36 : 16), b: 50 },
    xaxis: { ...ax, title: { ...ax.title, text: spec.x } },
    yaxis: { ...ax, title: { ...ax.title, text: t === "histogram" ? "count" : spec.y.length === 1 ? spec.y[0] : "" } },
    showlegend: traces.length > 1 || t === "pie",
    legend: { orientation: "h", y: 1.02, yanchor: "bottom", x: 0, font: { color: ink2 } },
    hovermode: t === "line" || t === "area" ? "x unified" : "closest",
    bargap: 0.3, barcornerradius: 4,
    hoverlabel: { bgcolor: surface, bordercolor: axis, font: { color: ink } },
  };
  Plotly.react(el, traces, layout, { responsive: true, displaylogo: false, modeBarButtonsToRemove: ["lasso2d", "select2d"] });
}

// ── actions ──────────────────────────────────────────────────
function downloadCsv(result) {
  const esc = (v) => (v == null ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const lines = [result.columns.map((c) => esc(c.name)).join(","), ...result.rows.map((r) => r.map(esc).join(","))];
  const a = h("a", { href: URL.createObjectURL(new Blob([lines.join("\n")], { type: "text/csv" })), download: "result.csv" });
  a.click();
  URL.revokeObjectURL(a.href);
}

async function saveAsTable(sql) {
  const name = prompt("Name for the new table:", "my_table");
  if (!name) return;
  try {
    const r = await api(`/api/datasets/${state.current}/tables`, { method: "POST", body: { name, sql } });
    state.meta.profile = r.profile;
    renderSchema();
    renderHeader();
    toast(`Created table ${r.table} — the AI and SQL editor can now use it.`);
  } catch (e) {
    toast(e.message, true);
  }
}

// ── SQL mode ─────────────────────────────────────────────────
async function runSql() {
  const sql = $("#sql-editor").value;
  const out = $("#sql-result");
  out.replaceChildren(h("div", { class: "card skeleton" }, h("span", { class: "spinner" }), "Running…"));
  try {
    const r = await api(`/api/datasets/${state.current}/sql`, { method: "POST", body: { sql } });
    if (r.profile) { state.meta.profile = r.profile; renderSchema(); renderHeader(); }
    const card = h("div", { class: "card" });
    out.replaceChildren(card);
    const isSingleSelect = /^\s*(with|select|from|\()/i.test(sql) && !/;\s*\S/.test(sql.trim().replace(/;\s*$/, ""));
    renderResult(card, r, { sql: null, output: "table" });
    if (isSingleSelect && r.columns.length) {
      $(".result-actions", card).append(h("button", { class: "btn sm", onclick: () => saveAsTable(sql.trim().replace(/;\s*$/, "")) }, "💾 Save as table"));
    }
  } catch (e) {
    out.replaceChildren(h("div", { class: "card" }, h("pre", { class: "sql error" }, e.message)));
  }
}

// ── theme ────────────────────────────────────────────────────
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem("dc_theme", t);
  const next = t === "dark" ? "light" : "dark";
  const btn = $("#theme-toggle");
  btn.title = btn.ariaLabel = `Switch to ${next} theme`;
  // Redraw charts with the new theme's colors.
  document.querySelectorAll(".chart").forEach((el) => el._plotArgs && plot(el, ...el._plotArgs));
}

// ── tabs & wiring ────────────────────────────────────────────
function switchTab(name) {
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
  $("#tab-ai").classList.toggle("hidden", name !== "ai");
  $("#tab-sql").classList.toggle("hidden", name !== "sql");
}

function wire() {
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => switchTab(t.dataset.tab)));
  $("#file-input").addEventListener("change", (e) => e.target.files[0] && upload(e.target.files[0]));
  const dz = $("#dropzone");
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("drag"); }));
  dz.addEventListener("drop", (e) => e.dataTransfer.files[0] && upload(e.dataTransfer.files[0]));
  $("#ask-form").addEventListener("submit", (e) => { e.preventDefault(); ask($("#ask-input").value); });
  $("#run-sql").addEventListener("click", runSql);
  $("#sql-editor").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); runSql(); }
    if (e.key === "Tab") { e.preventDefault(); e.target.setRangeText("  ", e.target.selectionStart, e.target.selectionEnd, "end"); }
  });
}

wire();
wireBrainModal();
$("#theme-toggle").addEventListener("click", () => setTheme(theme() === "dark" ? "light" : "dark"));
$("#theme-toggle").title = `Switch to ${theme() === "dark" ? "light" : "dark"} theme`;
$("#tour-btn").addEventListener("click", () => { closeBrainModal(); DataOrbitTour.start(); });
loadHealth().then(() => {
  renderBrainPill();
  const needBrain = () => { if (!loadBrainCfg().provider) openBrainModal(); };  // first visit: pick a brain
  if (!DataOrbitTour.seen()) DataOrbitTour.start({ onEnd: needBrain });         // first visit: tour first
  else needBrain();
});
loadDatasets();
