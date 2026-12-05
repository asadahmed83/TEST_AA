/* Data Copilot frontend — no build step. */
"use strict";

// Categorical palette in fixed order (validated reference palette, light mode).
const PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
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
  const res = await fetch(path, {
    headers: opts.body && !(opts.body instanceof FormData) ? { "Content-Type": "application/json" } : {},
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

// ── health / brain ───────────────────────────────────────────
async function loadHealth() {
  try {
    const hl = await api("/api/health");
    state.health = hl;
    const b = hl.brain;
    const pill = $("#brain-status");
    pill.textContent = `Brain: ${b.provider}${b.model ? " · " + b.model : ""}`;
    pill.className = "brain-pill " + (b.configured ? "ok" : "bad");
    pill.title = b.detail || "";
    $("#dz-sub").textContent = `${hl.supported_extensions.join(" ")} · max ${hl.limits.max_upload_mb} MB`;
    $("#file-input").setAttribute("accept", hl.supported_extensions.join(","));
  } catch (e) {
    $("#brain-status").textContent = "Server unreachable";
  }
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
  box.replaceChildren(h("div", { class: "skeleton" }, h("span", { class: "spinner" }), "Understanding your data…"));
  try {
    const ins = await api(`/api/datasets/${id}/insights${refresh ? "?refresh=true" : ""}`, { method: "POST" });
    if (state.current !== id) return;
    renderInsights(ins);
  } catch (e) {
    if (state.current !== id) return;
    box.replaceChildren(
      h("h3", {}, "AI assistant unavailable"),
      h("p", { class: "error" }, e.message),
      h("p", { class: "muted small" }, "Check BRAIN_PROVIDER and keys in .env, then restart. SQL Editor still works."),
      h("button", { class: "btn sm", onclick: () => loadInsights(true) }, "Retry")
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
  card.scrollIntoView({ behavior: "smooth", block: "end" });
  $("#ask-input").value = "";
  $("#ask-btn").disabled = true;
  try {
    const r = await api(`/api/datasets/${id}/ask`, { method: "POST", body: { question, history: state.history[id].slice(-4) } });
    if (r.ok) state.history[id].push({ question, sql: r.sql });
    renderAnswer(card, r);
  } catch (e) {
    card.replaceChildren(h("div", { class: "q" }, question), h("p", { class: "error" }, e.message));
  } finally {
    $("#ask-btn").disabled = false;
  }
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
  if (typeof Plotly === "undefined") { el.replaceChildren(h("p", { class: "error" }, "Plotly failed to load (offline?).")); return; }
  const idx = Object.fromEntries(result.columns.map((c, i) => [c.name, i]));
  const col = (n) => result.rows.map((r) => r[idx[n]]);
  const traces = [];
  const t = spec.type;
  const base = (name, i) => ({ name, marker: { color: PALETTE[i % PALETTE.length] }, line: { color: PALETTE[i % PALETTE.length], width: 2 } });

  if (t === "pie") {
    traces.push({ type: "pie", labels: col(spec.x), values: col(spec.y[0]), hole: 0.45, sort: false,
      marker: { colors: PALETTE, line: { color: "#fff", width: 2 } }, textinfo: "label+percent" });
  } else if (t === "histogram") {
    traces.push({ ...base(spec.x, 0), type: "histogram", x: col(spec.x), marker: { color: PALETTE[0], line: { color: "#fff", width: 1 } } });
  } else {
    const make = (name, xs, ys, i) => {
      const tr = { ...base(name, i), x: xs, y: ys };
      if (t === "bar") return { ...tr, type: "bar", marker: { color: PALETTE[i % PALETTE.length] } };
      if (t === "scatter") return { ...tr, type: "scatter", mode: "markers", marker: { color: PALETTE[i % PALETTE.length], size: 8, line: { color: "#fff", width: 1 } } };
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

  const ink = "#191919", ink2 = "#666666", grid = "#e7e7e7", axis = "#c2c2c2";
  const ax = { gridcolor: grid, linecolor: axis, zeroline: false, tickfont: { color: ink2 }, title: { font: { color: ink2 } }, automargin: true };
  const layout = {
    title: spec.title ? { text: spec.title, font: { size: 14, color: ink }, x: 0, xref: "paper", y: 0.97, yref: "container", yanchor: "top" } : undefined,
    font: { family: "-apple-system, Segoe UI, Inter, Roboto, sans-serif", size: 12, color: ink },
    paper_bgcolor: "#fff", plot_bgcolor: "#fff",
    margin: { l: 50, r: 20, t: (spec.title ? 34 : 0) + (traces.length > 1 || t === "pie" ? 36 : 16), b: 50 },
    xaxis: { ...ax, title: { ...ax.title, text: spec.x } },
    yaxis: { ...ax, title: { ...ax.title, text: t === "histogram" ? "count" : spec.y.length === 1 ? spec.y[0] : "" } },
    showlegend: traces.length > 1 || t === "pie",
    legend: { orientation: "h", y: 1.02, yanchor: "bottom", x: 0, font: { color: ink2 } },
    hovermode: t === "line" || t === "area" ? "x unified" : "closest",
    bargap: 0.3, barcornerradius: 4,
    hoverlabel: { bgcolor: "#fff", bordercolor: axis, font: { color: ink } },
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
loadHealth();
loadDatasets();
