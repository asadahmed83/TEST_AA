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

const state = { datasets: [], current: null, meta: null, history: {}, health: null, fast: localStorage.getItem("dc_fast") === "1" };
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
// The ⓘ in the upload box: every file type the server accepts, grouped by kind.
const FILE_GROUPS = [
  ["Text tables", [".csv", ".tsv", ".psv", ".txt", ".dat"]],
  ["Excel", [".xlsx", ".xls", ".xlsm"]],
  ["JSON", [".json", ".jsonl", ".ndjson"]],
  ["Parquet", [".parquet"]],
];
function renderFileTypes(exts, maxMb) {
  const left = new Set(exts), rows = [];
  FILE_GROUPS.forEach(([name, list]) => {
    const have = list.filter((e) => exts.includes(e));
    have.forEach((e) => left.delete(e));
    if (have.length) rows.push(name, have.join("  "));
  });
  if (left.size) rows.push("Other", [...left].join("  "));
  $("#dz-tip").replaceChildren(
    h("b", {}, "All supported file types"),
    h("div", { class: "dz-types" }, ...rows.map((t, i) => (i % 2 ? h("code", {}, t) : h("span", { class: "muted" }, t)))),
    `Up to ${maxMb} MB per file. Click the box or drag a file onto it. Excel files with several sheets load every sheet as its own table.`);
}

async function loadHealth() {
  try {
    const hl = await api("/api/health");
    state.health = hl;
    $("#dz-sub").textContent = `CSV, Excel, JSON, Parquet · ${hl.limits.max_upload_mb} MB`;
    renderFileTypes(hl.supported_extensions, hl.limits.max_upload_mb);
    $("#file-input").setAttribute("accept", hl.supported_extensions.join(","));
  } catch (e) {
    toast("Server unreachable", true);
  }
}

// ── brain settings (stored only in this browser) ─────────────
const BRAIN_STORE = "dc_brain";
const PROVIDER_LABEL = { browser: "Browser AI", ollama: "Local Ollama", gemini: "Gemini", anthropic: "Anthropic" };
const DOT = { green: "🟢", yellow: "🟡", red: "🔴" };
const RATING_TEXT = { green: "runs great on this device", yellow: "OK on this device, but slower", red: "too large for this device" };
const GEMINI_KEY_URL = "https://aistudio.google.com/apikey";
const IS_MAC = /Mac/i.test(navigator.platform || navigator.userAgent);
const UA_BRANDS = (navigator.userAgentData?.brands || []).map((b) => b.brand);
const BROWSER = /Edg\//.test(navigator.userAgent) || UA_BRANDS.includes("Microsoft Edge") ? "edge"
  : UA_BRANDS.includes("Google Chrome") || (/Chrome\//.test(navigator.userAgent) && !/OPR\/|Brave|Vivaldi/.test(navigator.userAgent) && !UA_BRANDS.some((b) => /Brave|Opera|Vivaldi/.test(b))) ? "chrome"
  : /Firefox\//.test(navigator.userAgent) ? "firefox" : /Safari\//.test(navigator.userAgent) ? "safari" : "other";

function loadBrainCfg() {
  try { return JSON.parse(localStorage.getItem(BRAIN_STORE)) || {}; } catch { return {}; }
}

function brainHeaders(cfg) {
  if (!cfg.provider) return {};
  const h = { "X-Brain-Provider": cfg.provider };
  if (cfg.provider === "browser") h["X-Brain-Model"] = cfg.browser_model || "";
  else if (cfg.provider === "ollama") h["X-Brain-Model"] = cfg.ollama_model || "";
  else {
    h["X-Brain-Key"] = cfg[`${cfg.provider}_key`] || "";
    if (cfg[`${cfg.provider}_model`]) h["X-Brain-Model"] = cfg[`${cfg.provider}_model`];
  }
  return h;
}

const browserModelLabel = (id) => BrowserAI.models().find((m) => m.id === id)?.label || id;

function renderBrainPill() {
  const cfg = loadBrainCfg();
  const pill = $("#brain-status"), val = $("#bp-value"), sub = $("#bp-sub");
  sub.textContent = "";
  $(".bp-change", pill).textContent = cfg.provider ? "Change" : "Choose";
  if (!cfg.provider) {
    val.textContent = "Not set";
    sub.textContent = "Click to choose one";
    pill.className = "brain-pill bad";
    return;
  }
  let detail = cfg.provider === "browser" ? browserModelLabel(cfg.browser_model)
    : cfg.provider === "ollama" ? cfg.ollama_model
    : cfg[`${cfg.provider}_model`] || state.health?.default_models?.[cfg.provider] || "";
  let cls = "ok";
  if (cfg.provider === "browser") {
    const st = BrowserAI.status();
    if (st.state === "loading") { cls = "busy"; detail += ` · ${st.text.startsWith("Loading") ? "loading" : "downloading"} ${Math.round(st.progress * 100)}%`; }
    else if (st.state === "error") { cls = "bad"; detail += " · failed to load"; }
    else if (cfg.provider === "browser" && baiRemoved.has(cfg.browser_model)) { cls = "bad"; detail += " · removed, download again"; }
    else if (st.state !== "ready") cls = "busy";
  }
  val.textContent = PROVIDER_LABEL[cfg.provider];
  sub.textContent = detail;
  pill.className = `brain-pill ${cls}`;
}

function draftCfg() {
  const checked = document.querySelector("#brain-modal .opt-head input:checked");
  return {
    provider: checked ? checked.value : "",
    browser_model: $("#browser-model").value,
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
  if (cfg.provider === "browser") {
    if (!state.hw?.webgpu) return "This browser can't run Browser AI. Pick Gemini or Anthropic instead.";
    if (!cfg.browser_model) return "Pick a model.";
  }
  if (cfg.provider === "ollama" && !cfg.ollama_model) return "Pick an installed model (or download one below).";
  if ((cfg.provider === "gemini" || cfg.provider === "anthropic") && !cfg[`${cfg.provider}_key`]) return `Enter your ${PROVIDER_LABEL[cfg.provider]} API key.`;
  return "";
}

async function openBrainModal() {
  const cfg = loadBrainCfg();
  $("#gemini-key").value = cfg.gemini_key || "";
  $("#anthropic-key").value = cfg.anthropic_key || "";
  document.querySelectorAll("#brain-modal .key-wrap input").forEach((i) => (i.type = "password"));
  document.querySelectorAll("#brain-modal .reveal").forEach((b) => (b.textContent = "Show"));
  $("#brain-modal").classList.remove("hidden");
  state.hw = await BrowserAI.detect();
  // Browser AI is the default when this device can run it; otherwise steer to a cloud key.
  selectProvider(cfg.provider || (state.hw.webgpu ? "browser" : ""));
  renderDevice();
  renderBrowserModels(cfg.browser_model);
  loadOllamaModels(cfg.ollama_model || "");
  ["gemini", "anthropic"].forEach((p) => loadCloudModels(p, cfg[`${p}_model`] || ""));
}

// ── device profile (shared by Browser AI and Ollama ratings) ─
function renderDevice() {
  const hw = state.hw || {}, p = BrowserAI.profile();
  const gpu = { dedicated: "dedicated GPU", apple: "Apple Silicon", integrated: "built-in graphics", none: "no usable GPU" }[p.gpu];
  const parts = [hw.webgpu && hw.gpuName ? `${hw.gpuName} (${gpu})` : gpu];
  if (p.gpu === "dedicated") parts.push(`${p.vram} GB GPU memory`);
  parts.push(`${p.ram} GB RAM`);
  $("#device-text").textContent = `Your device: ${parts.join(" · ")}${p.guessed ? " (estimated)" : ""}`;
  $("#hw-gpu").value = p.gpu;
  $("#hw-vram").value = String(p.vram || 8);
  $("#hw-ram").value = String(p.ram);
  $("#hw-vram-wrap").classList.toggle("hidden", p.gpu !== "dedicated");
}

function onDeviceChange() {
  BrowserAI.saveProfile({ gpu: $("#hw-gpu").value, vram: $("#hw-vram").value, ram: $("#hw-ram").value });
  renderDevice();
  renderBrowserModels($("#browser-model").value, true);
  renderOllamaOptions($("#ollama-model").value);
  renderPullOptions();
}

// ── Browser AI card ──────────────────────────────────────────
// Which Browser AI models are already downloaded in this browser (refreshed when the picker opens).
const baiCached = new Set();
const baiRemoved = new Set();   // removed this session: the brain button flags it if it's the chosen model

function renderBrowserModels(wanted, keepChoice = false) {
  const sel = $("#browser-model"), hw = state.hw || {};
  const list = BrowserAI.models(), rec = BrowserAI.recommended(list);
  fillBrowserOptions((keepChoice || wanted) && list.some((m) => m.id === wanted) ? wanted : (rec || list[0]).id);
  sel.disabled = !hw.webgpu;
  renderBrowserPicker();
  renderBrowserCard();
  refreshBrowserCached();
}

// Options are grouped: downloaded ones first (ready to load), then the rest. The recommended one is starred.
// The hidden native <select> holds the value (the rest of the app reads it); the custom list on top
// shows the same options with a 🗑 on each downloaded model, which a native dropdown can't hold.
function browserGroups() {
  const list = BrowserAI.models(), rec = BrowserAI.recommended(list), loaded = BrowserAI.loadedId();
  const row = (m) => ({ m, rec: m.id === rec?.id, downloaded: baiCached.has(m.id) || m.id === loaded,
    status: `~${m.dl} GB · ` + (m.id === loaded ? "▶ Currently Deployed" : baiCached.has(m.id) ? "✓ Downloaded, Ready to Deploy" : "Download Now") });
  const rows = list.map(row);
  return [["✓ Ready to be deployed on this device:", rows.filter((r) => r.downloaded)],
          ["⬇ Needs a one-time download:", rows.filter((r) => !r.downloaded)]].filter(([, r]) => r.length);
}

function fillBrowserOptions(value = $("#browser-model").value) {
  const sel = $("#browser-model"), groups = browserGroups();
  sel.replaceChildren(...groups.map(([label, rows]) => h("optgroup", { label },
    ...rows.map((r) => h("option", { value: r.m.id }, [`${DOT[r.m.rating]} ${r.m.label}`, r.status, r.rec ? "⭐ Recommended" : ""].filter(Boolean).join(" · "))))));
  sel.value = value;
  renderBrowserPicker();
}

function modelLine(r) {
  return [h("span", { class: "msel-name" }, `${DOT[r.m.rating]} ${r.m.label}`),
    h("span", { class: "msel-status" }, ` · ${r.status}`),
    r.rec ? h("span", { class: "rec-mini", title: "Recommended for your device" }, " ⭐ ", h("small", {}, "Recommended")) : null].filter(Boolean);
}

// ── custom dropdown ──────────────────────────────────────────
// Sits on top of a hidden native <select> (which keeps the value the rest of the app reads) so rows can
// carry a 🗑 button, which a native dropdown can't. opts.groups() → [[groupLabel|null, rows]], each row
// { id, parts() → nodes, deletable, delTitle, title }; opts.onDelete(id) handles the 🗑.
const pickers = {};
function makePicker(wrap, sel, opts) {
  const btn = $(".msel-btn", wrap), listEl = $(".msel-list", wrap);
  const open = (on) => {
    if (on && btn.disabled) return;
    listEl.classList.toggle("hidden", !on);
    btn.setAttribute("aria-expanded", String(on));
    if (on) ($(".msel-row.on", listEl) || $(".msel-row", listEl))?.focus();
  };
  const render = () => {
    const groups = opts.groups().filter(([, rows]) => rows.length);
    const cur = groups.flatMap(([, rows]) => rows).find((r) => r.id === sel.value);
    btn.disabled = sel.disabled;
    btn.replaceChildren(...(cur ? cur.parts() : [h("span", { class: "muted" }, sel.selectedOptions[0]?.textContent || "Pick a model")]),
      h("span", { class: "msel-caret" }, "▾"));
    listEl.replaceChildren(...groups.flatMap(([label, rows]) => [
      label ? h("span", { class: "msel-group" }, label) : null,
      ...rows.map((r) => h("span", { class: `msel-row${r.id === sel.value ? " on" : ""}`, role: "option", tabindex: "-1",
        "aria-selected": String(r.id === sel.value), "data-id": r.id, title: r.title || "" },
        r.deletable ? h("button", { type: "button", class: "msel-del", title: r.delTitle, "aria-label": r.delTitle }, "🗑")
          : h("span", { class: "msel-del-space" }),
        ...r.parts())),
    ].filter(Boolean)));
  };
  btn.addEventListener("click", (e) => {
    e.preventDefault();
    opts.onOpen?.();
    open(listEl.classList.contains("hidden"));
  });
  listEl.addEventListener("click", (e) => {
    e.preventDefault();
    const rowEl = e.target.closest(".msel-row");
    if (!rowEl) return;
    if (e.target.closest(".msel-del")) { open(false); opts.onDelete(rowEl.dataset.id); return; }
    sel.value = rowEl.dataset.id;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
    open(false);
    btn.focus();
  });
  listEl.addEventListener("keydown", (e) => {
    const rows = [...listEl.querySelectorAll(".msel-row")], i = rows.indexOf(document.activeElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); rows[Math.max(0, Math.min(rows.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))]?.focus(); }
    if ((e.key === "Enter" || e.key === " ") && i >= 0) { e.preventDefault(); rows[i].click(); }
    if (e.key === "Delete" && i >= 0) rows[i].querySelector(".msel-del")?.click();
  });
  // Escape closes just the list, not the whole brain picker.
  wrap.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !listEl.classList.contains("hidden")) { e.stopPropagation(); open(false); btn.focus(); }
  });
  document.addEventListener("click", (e) => { if (!wrap.contains(e.target)) open(false); });
  sel.addEventListener("change", render);
  // Whenever the app refills the select or (dis)ables it, redraw.
  new MutationObserver(render).observe(sel, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"] });
  render();
  return { render, open };
}

const renderBrowserPicker = () => pickers.browser?.render();

function wirePickers() {
  pickers.browser = makePicker($("#browser-msel"), $("#browser-model"), {
    onOpen: () => { if (!$('.brain-opt[data-p="browser"]').classList.contains("on")) selectProvider("browser"); },
    onDelete: (id) => removeBrowserModel(BrowserAI.models().find((m) => m.id === id)),
    groups: () => (BrowserAI.models().length ? browserGroups() : []).map(([label, rows]) => [label, rows.map((r) => ({
      id: r.m.id, parts: () => modelLine(r), deletable: r.downloaded,
      delTitle: `Remove ${r.m.label} from this device (frees ~${r.m.dl} GB)`,
      title: `${r.m.label}: ${r.m.note}. Needs ~${r.m.need} GB GPU memory.` }))]),
  });
  pickers.ollama = makePicker($("#ollama-msel"), $("#ollama-model"), {
    onOpen: () => { if (!$('.brain-opt[data-p="ollama"]').classList.contains("on")) selectProvider("ollama"); },
    onDelete: (name) => deleteOllamaModel(name),
    groups: () => [[null, (state.ollamaModels || []).map((m) => ({
      id: m.name, deletable: true, title: reqTooltip(m),
      delTitle: `Delete ${m.name} from Ollama${m.size_gb ? ` (frees ${m.size_gb} GB)` : ""}`,
      parts: () => [h("span", { class: "msel-name" }, `${m.rating ? DOT[m.rating] : "⚪"} ${m.name}`),
        h("span", { class: "msel-status" }, [m.parameters, m.size_gb ? `${m.size_gb} GB` : ""].filter(Boolean).map((x) => ` · ${x}`).join(""))],
    }))]],
  });
}

async function deleteOllamaModel(name) {
  const m = (state.ollamaModels || []).find((x) => x.name === name) || { name };
  const cfg = loadBrainCfg();
  const inUse = cfg.provider === "ollama" && cfg.ollama_model === name;
  const msg = [`Delete ${name} from Ollama?`, "",
    `This removes it from this computer${m.size_gb ? ` and frees ${m.size_gb} GB of disk space` : ""}.`,
    inUse ? "It's your chosen AI brain: pick another model afterwards." : "",
    "You can download it again any time."].filter((x, i) => x || i === 1).join("\n");
  if (!confirm(msg)) return;
  try {
    await api("/api/brain/ollama-delete", { method: "POST", body: { model: name } });
    toast(`Deleted ${name}${m.size_gb ? ` · freed ${m.size_gb} GB` : ""}`);
  } catch (e) {
    toast(`Couldn't delete ${name}: ${e.message}`, true);
  }
  const cur = $("#ollama-model").value;
  await loadOllamaModels(cur === name ? "" : cur);
}

async function refreshBrowserCached() {
  if (!state.hw?.webgpu) return;
  const ids = BrowserAI.models().map((m) => m.id);
  const flags = await Promise.all(ids.map((id) => BrowserAI.isCached(id)));
  const before = [...baiCached].sort().join();
  baiCached.clear();
  ids.forEach((id, i) => flags[i] && baiCached.add(id));
  if ([...baiCached].sort().join() !== before) { fillBrowserOptions(); renderBrowserCard(); }
}

// One floating screenshot popover, placed next to whatever is hovered and kept inside the window.
function showShot(anchor, [src, caption]) {
  let pop = $("#shot-pop");
  if (!pop) {
    pop = h("div", { id: "shot-pop", class: "shot-pop", role: "tooltip" }, h("img", { alt: "" }), h("div", { class: "shot-cap" }));
    document.body.append(pop);
  }
  const img = pop.querySelector("img");
  if (img.getAttribute("src") !== src) img.src = src;
  img.alt = caption;
  pop.querySelector(".shot-cap").textContent = caption;
  pop.classList.add("on");
  const place = () => {
    const a = anchor.getBoundingClientRect(), w = pop.offsetWidth, ht = pop.offsetHeight, m = 8;
    const left = Math.min(Math.max(m, a.left + a.width / 2 - w / 2), innerWidth - w - m);
    const below = a.bottom + m + ht <= innerHeight;
    pop.style.left = `${left}px`;
    pop.style.top = `${below ? a.bottom + m : Math.max(m, a.top - m - ht)}px`;
  };
  place();
  if (!img.complete) img.onload = place;
}
function hideShot() { $("#shot-pop")?.classList.remove("on"); }

// "Is Browser AI on the graphics card?" WebLLM runs on the same WebGPU adapter we detect, so its name
// tells the user what the browser is really using. Then: steps for Chrome / Edge, and a Task Manager test.
let gpuHelpKey = "";
function renderGpuHelp(hw) {
  const box = $("#bai-gpu"), key = `${hw.gpu}|${hw.gpuName}|${hw.webgpu}`;
  if (gpuHelpKey === key) return; // keep the open/closed state of the steps
  gpuHelpKey = key;
  const VENDOR = { nvidia: "NVIDIA", amd: "AMD", intel: "Intel", apple: "Apple", qualcomm: "Qualcomm", arm: "Arm" };
  const name = (hw.gpuName || "graphics").split(" ")
    .map((w) => VENDOR[w] || (w === w.toLowerCase() ? w.charAt(0).toUpperCase() + w.slice(1) : w)).join(" ");
  const status = !hw.webgpu
    ? ["warn", "⚠ This browser isn't using a graphics card right now. ", "Graphics acceleration may be off: follow step 1 below."]
    : hw.gpu === "dedicated" ? ["ok", "✓ This browser is using your graphics card: ", h("b", {}, name), "."]
    : hw.gpu === "apple" ? ["ok", "✓ This browser is using the Apple Silicon GPU: ", h("b", {}, name), ". Macs pick it automatically."]
    : ["warn", "⚠ This browser is using built-in graphics: ", h("b", {}, name), ". If this computer also has an NVIDIA or AMD graphics card, follow the steps below. It's usually several times faster."];
  const browserLine = BROWSER === "chrome" ? ["🌐 ", h("b", {}, "Google Chrome is the preferred browser"), " for Browser AI. You're using it ✓"]
    : BROWSER === "edge" ? ["🌐 ", h("b", {}, "Google Chrome is the preferred browser"), " for Browser AI. Edge works too (same engine as Chrome)."]
    : ["🌐 ", h("b", {}, "Google Chrome is the preferred browser"), " for Browser AI. For the best speed, open this app in Chrome."];
  const code = (txt) => h("button", { type: "button", class: "code-copy", title: "Copy (browsers don't let pages open this link)",
    onclick: async () => { try { await navigator.clipboard.writeText(txt); toast(`Copied ${txt}. Paste it in the address bar.`); } catch { toast(`Type ${txt} in the address bar.`); } } }, txt, " ⧉");
  // Hovering a link (or the ⓘ next to it) shows a screenshot of the setting, where we have one.
  const SHOTS = {
    "chrome://settings/system": ["/static/help/chrome-settings-system.png", "Chrome settings → System: switch on “Use graphics acceleration when available”"],
    "edge://settings/system/manageSystem#GraphicsAcceleration&1": ["/static/help/edge-settings-system.png", "Edge settings → System and performance → System: switch on “Use graphics acceleration when available”"],
  };
  const withShot = (txt) => {
    const shot = SHOTS[txt], btn = code(txt);
    if (!shot) return btn;
    const info = h("span", { class: "shot-info", tabindex: "0", role: "img", "aria-label": `What it looks like: ${shot[1]}` }, "ⓘ");
    const wrap = h("span", { class: "shot-wrap" }, info, btn);
    [btn, info].forEach((el) => {
      el.addEventListener("mouseenter", () => showShot(el, shot));
      el.addEventListener("focus", () => showShot(el, shot));
      el.addEventListener("mouseleave", hideShot);
      el.addEventListener("blur", hideShot);
    });
    return wrap;
  };
  const both = (chrome, edge) => [h("span", { class: "browser-links" },
    h("span", {}, h("span", { class: "bl-name" }, "Chrome:"), withShot(chrome)), h("span", {}, h("span", { class: "bl-name" }, "Edge:"), withShot(edge)))];
  const ACCEL = ["chrome://settings/system", "edge://settings/system/manageSystem#GraphicsAcceleration&1"];
  const GPU_PAGE = ["chrome://gpu", "edge://gpu"];
  const steps = IS_MAC
    ? [h("li", {}, h("b", {}, "Turn on graphics acceleration: "), "open", ...both(...ACCEL), "switch on ", h("i", {}, "Use graphics acceleration when available"), " and click Relaunch."),
       h("li", {}, h("b", {}, "Check it: "), "open", ...both(...GPU_PAGE), "Next to ", h("i", {}, "WebGPU"), " it should say ", h("i", {}, "Hardware accelerated"), "."),
       h("li", {}, h("b", {}, "Watch it work: "), "open Activity Monitor → Window → GPU History, then ask a question. The GPU graph should jump up. If not, quit the browser fully (⌘ + Q) and open it again, or restart the Mac.")]
    : [h("li", {}, h("b", {}, "Turn on graphics acceleration: "), "open", ...both(...ACCEL), "switch on ", h("i", {}, "Use graphics acceleration when available"), " and click Relaunch."),
       h("li", {}, h("b", {}, "Tell Windows to use the graphics card: "), "Windows Settings → System → Display → Graphics. Find ",
         h("i", {}, "Google Chrome"), " (or ", h("i", {}, "Microsoft Edge"), "; if it's not listed, add it), set it to ",
         h("b", {}, "High performance"), " (your NVIDIA / AMD card) and save."),
       h("li", {}, h("b", {}, "Restart so the new settings take effect: "), "close ", h("b", {}, "every"),
         " browser window. Chrome and Edge can keep running in the background, so also check the taskbar's hidden icons (^ next to the clock): if the browser is there, right-click it → ",
         h("i", {}, "Exit"), ". Then open the browser again. Still not on the graphics card? ", h("b", {}, "Restart the computer"), " and check again."),
       h("li", {}, h("b", {}, "Check it: "), "open", ...both(...GPU_PAGE), "Next to ", h("i", {}, "WebGPU"), " it should say ", h("i", {}, "Hardware accelerated"), ". The line above (", h("i", {}, "This browser is using…"), ") should now name your graphics card."),
       h("li", {}, h("b", {}, "Watch it work: "), "press ", h("b", {}, "Ctrl + Shift + Esc"), " (Task Manager) → ", h("b", {}, "Performance"),
         " → click your graphics card (", h("i", {}, "GPU 1 – NVIDIA…"), "), then ask a question here. The GPU graph should jump up (if not, switch one of the small graphs to ",
         h("i", {}, "Compute"), " or ", h("i", {}, "Cuda"), "). If the ", h("b", {}, "CPU"), " shoots to 100% while the GPU stays flat, the browser isn't using the graphics card.")];
  const [cls, ...msg] = status;
  const details = h("details", { class: "gpu-steps" }, h("summary", {}, "How to make sure it runs on the GPU"), h("ol", {}, ...steps));
  details.open = true;
  box.className = `gpu-box small ${cls}`;
  box.replaceChildren(h("div", { class: "gpu-title" }, "⚡ Browser AI is much faster on a graphics card (GPU)"),
    h("div", { class: "gpu-status" }, ...msg), h("div", {}, ...browserLine), details);
}

async function renderBrowserCard() {
  const hw = state.hw || {}, note = $("#browser-note"), box = $("#bai-status"), warn = $("#bai-warn");
  renderGpuHelp(hw);
  const m = BrowserAI.models().find((x) => x.id === $("#browser-model").value);
  const allRed = BrowserAI.models().every((x) => x.rating === "red");
  warn.classList.toggle("hidden", hw.webgpu && !allRed);
  warn.replaceChildren(...(!hw.webgpu ? [
    h("b", {}, "This browser or device can't run Browser AI"), " (it needs WebGPU, available in the latest Chrome, Edge, Safari and Firefox). ",
    ...cloudNudge(),
  ] : [
    h("b", {}, "⚠️ This device's hardware isn't enough to run Browser AI well. "),
    "You can still try with the CPU/GPU you have, but questions and answers may be very slow. ",
    ...cloudNudge(),
  ]));
  if (!hw.webgpu || !m) { note.textContent = ""; box.replaceChildren(); return; }
  const rec = BrowserAI.recommended();
  note.replaceChildren(`${DOT[m.rating]} ${m.label}: ${m.note}. Needs ~${m.need} GB GPU memory, ${RATING_TEXT[m.rating]}.`,
    ...(m.id === rec?.id ? [h("span", { class: "rec-tag" }, " ⭐ Recommended for your device")]
      : rec ? [h("br"), "⭐ Recommended for your device: ", h("b", {}, rec.label), " ",
        h("button", { type: "button", class: "linkish", onclick: () => { $("#browser-model").value = rec.id; renderBrowserPicker(); renderBrowserCard(); } }, "Use it")] : []));
  const st = BrowserAI.status();
  if (st.state === "loading" && st.modelId === m.id) {
    box.replaceChildren(h("div", { class: "progress" }, h("i", { style: `width:${Math.round(st.progress * 100)}%` })),
      h("span", {}, `${st.text} ${Math.round(st.progress * 100)}%`));
    return;
  }
  const removeBtn = () => h("button", { type: "button", class: "btn sm remove-model", onclick: () => removeBrowserModel(m),
    title: `Delete ${m.label} from this browser and free ~${m.dl} GB of disk space` }, "🗑 Remove from this device");
  if (st.state === "ready" && st.modelId === m.id) {
    box.replaceChildren(h("span", { class: "ready" }, "✓ Ready on this device"),
      h("span", {}, st.tps ? `· ${st.tps} tokens/s, about ${secsPerQuestion(st.tps)} s per question` : "· measuring speed…"),
      removeBtn());
    return;
  }
  const cached = await BrowserAI.isCached(m.id);
  if ($("#browser-model").value !== m.id) return; // changed while we checked
  box.replaceChildren(...[
    h("button", { type: "button", class: "btn sm primary", onclick: () => startBrowserLoad(m.id) },
      cached ? "Deploy Model" : `⬇ Download (~${m.dl} GB, one time)`),
    h("span", {}, cached ? "Already downloaded on this device." : "Saved in your browser afterwards. Starts when you click Download or Save."),
    cached ? removeBtn() : null,
    st.state === "error" && st.modelId === m.id ? h("span", { class: "err" }, st.error) : null].filter(Boolean));
}

async function removeBrowserModel(m) {
  const deployed = BrowserAI.loadedId() === m.id;
  const inUse = loadBrainCfg().provider === "browser" && loadBrainCfg().browser_model === m.id;
  const msg = [`Remove ${m.label} from this device?`, "",
    `This deletes it from this browser and frees about ${m.dl} GB of disk space.`,
    deployed ? "It's deployed right now, so it will stop running." : "",
    inUse ? "It's your chosen AI brain: questions will need it downloaded again, or pick another model." : "",
    "You can download it again any time."].filter((x, i) => x || i === 1).join("\n");
  if (!confirm(msg)) return;
  try {
    await BrowserAI.remove(m.id);
    baiCached.delete(m.id);
    baiRemoved.add(m.id);
    toast(`Removed ${m.label} · freed ~${m.dl} GB`);
  } catch (e) {
    toast(`Couldn't remove ${m.label}: ${e.message}`, true);
  }
  fillBrowserOptions();
  renderBrowserCard();
  renderBrainPill();
}

// ~350 tokens written per question across its AI steps, plus reading the prompts.
const secsPerQuestion = (tps) => Math.max(3, Math.round(350 / tps + 3));

function cloudNudge() {
  return [
    "For the best experience use Gemini or Anthropic. ",
    h("a", { href: GEMINI_KEY_URL, target: "_blank", rel: "noopener" }, "Get a free Gemini API key ↗"),
    " (takes about a minute). A free Gemini key works well with the model ",
    h("b", {}, "Gemini 3.5 Flash Lite (gemini-3.5-flash-lite)"), ". ",
    h("button", { type: "button", class: "linkish", onclick: () => { selectProvider("gemini"); $("#gemini-key").focus(); } }, "Use Gemini instead"),
  ];
}

function startBrowserLoad(id) {
  selectProvider("browser");
  BrowserAI.load(id).catch(() => {});
  renderBrowserCard();
}

// ── cloud model lists ────────────────────────────────────────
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

// ── Local Ollama card ────────────────────────────────────────
// Popular models worth downloading, best first. size = download GB (approx).
// Download list for Local Ollama: comes from the server (app/brain/ollama_catalog.py) with each model's
// fit for data analysis; sizes can be re-checked live with ↻.
const FIT_TEXT = { great: "great for data analysis", good: "good for data analysis", weak: "⚠ too small for reliable data analysis" };
const ollamaNeed = (sizeGB) => Math.ceil(sizeGB * 1.2 + 1); // same rule as the server's estimate

async function loadOllamaModels(wanted) {
  const sel = $("#ollama-model");
  const hint = $("#ollama-hint");
  sel.disabled = true;
  state.ollamaModels = [];
  $("#ollama-req").classList.add("hidden");
  sel.replaceChildren(h("option", { value: "" }, "Looking for models…"));
  renderOllamaChip(null);
  hint.className = "small muted hint";
  hint.textContent = "";
  let r;
  try {
    r = await api("/api/brain/ollama-models");
  } catch (e) {
    r = { reachable: false, models: [] };
  }
  renderOllamaChip(r.reachable);
  $("#ollama-setup").classList.toggle("hidden", r.reachable);
  $("#ollama-get").classList.toggle("hidden", !r.reachable);
  if (!r.reachable) {
    sel.replaceChildren(h("option", { value: "" }, "Ollama not found"));
    return;
  }
  state.ollamaModels = r.models;
  renderOllamaOptions(wanted);
  if (state.ollamaCatalog) renderPullOptions(); else loadOllamaCatalog();
}

// Top-right of the Ollama card: is Ollama there? (null = still checking)
// A web page can't search the computer or start programs, so we tell the user how to find Ollama,
// then quietly keep checking while the Brain window is open: the chip turns green once Ollama starts.
const FIND_OLLAMA = IS_MAC
  ? "Press ⌘\u00a0+\u00a0Space, search for “Ollama” and open it."
  : "Click 🔍 on the taskbar or press Windows\u00a0key\u00a0+\u00a0S, search for “Ollama” and open it.";
let ollamaWait = null;
function renderOllamaChip(found) {
  const old = $("#ollama-chip");
  let chip;
  if (found === null) chip = h("span", { class: "ollama-chip checking" }, "Checking for Ollama…");
  else if (found === true) chip = h("span", { class: "ollama-chip ok", title: "Ollama is running on this computer" }, "✓ Ollama is installed");
  else chip = h("span", { class: "ollama-stack" },
    h("span", { class: "ollama-chip warn", title: "This updates by itself as soon as Ollama starts." },
      "⚠ Ollama is either not installed or closed", h("small", {}, FIND_OLLAMA)),
    h("a", { class: "ollama-chip missing", href: "https://ollama.com/download", target: "_blank", rel: "noopener",
      title: "Free download for Windows, Mac and Linux" },
      "⬇ Click here to install Ollama", h("small", {}, "(this will update and run Ollama if it already exists on the system)")));
  chip.id = "ollama-chip";
  old.replaceWith(chip);
  if (found === false) watchForOllama(); else stopOllamaWait();
}

// While Ollama isn't found and the Brain window is open, check every few seconds.
function watchForOllama() {
  if (ollamaWait) return;
  const tick = async () => {
    if ($("#brain-modal").classList.contains("hidden")) { ollamaWait = null; return; }
    let r = {};
    try { r = await api("/api/brain/ollama-models"); } catch { /* keep looking */ }
    if (!ollamaWait) return; // stopped meanwhile
    if (r.reachable) { ollamaWait = null; toast("Found Ollama ✓"); loadOllamaModels($("#ollama-model").value); return; }
    ollamaWait = setTimeout(tick, 3000);
  };
  ollamaWait = setTimeout(tick, 3000);
}

function stopOllamaWait() {
  if (ollamaWait) clearTimeout(ollamaWait);
  ollamaWait = null;
}

function renderOllamaOptions(wanted) {
  const sel = $("#ollama-model"), hint = $("#ollama-hint");
  const models = state.ollamaModels || [];
  hint.className = "small muted hint";
  hint.textContent = "";
  if (!models.length) {
    sel.replaceChildren(h("option", { value: "" }, "No models installed yet"));
    sel.disabled = true;
    hint.textContent = "Ollama is running but has no models. Download one below.";
    renderModelReq();
    return;
  }
  const keep = wanted ?? sel.value;
  models.forEach((m) => { m.rating = m.requirements ? BrowserAI.rateOllama(m.requirements.memory_gb) : null; });
  const label = (m) => [`${m.rating ? DOT[m.rating] : "⚪"} ${m.name}`, m.parameters, m.size_gb ? `${m.size_gb} GB` : ""].filter(Boolean).join(" · ");
  sel.replaceChildren(...models.map((m) => h("option", { value: m.name, title: reqTooltip(m) }, label(m))));
  sel.disabled = false;
  if (keep && models.some((m) => m.name === keep)) {
    sel.value = keep;
  } else {
    const best = models.find((m) => m.rating === "green") || models.find((m) => m.rating === "yellow");
    if (best) sel.value = best.name;
    if (keep) {
      hint.textContent = `Your saved model "${keep}" isn't installed anymore. Pick another.`;
      hint.className = "small hint bad";
    }
  }
  if (!hint.textContent) hint.textContent = `${models.length} model${models.length > 1 ? "s" : ""} installed`;
  renderModelReq();
}

let catalogRefreshing = false;
async function loadOllamaCatalog(refresh = false) {
  if (refresh) { catalogRefreshing = true; $("#ollama-catalog-refresh").disabled = true; renderPullNote(); }
  try {
    state.ollamaCatalog = await api(`/api/brain/ollama-catalog${refresh ? "?refresh=1" : ""}`);
  } catch (e) {
    if (refresh) toast(`Couldn't refresh the list: ${e.message}`, true);
  } finally {
    if (refresh) { catalogRefreshing = false; $("#ollama-catalog-refresh").disabled = false; }
  }
  if (refresh) {
    const c = state.ollamaCatalog || {};
    toast(c.live ? `Model list refreshed · sizes checked live for ${c.checked} models` : "Couldn't reach the Ollama library; showing built-in sizes", !c.live);
  }
  renderPullOptions();
}

function pullList() {
  const have = new Set((state.ollamaModels || []).map((m) => m.name.replace(/:latest$/, "")));
  return (state.ollamaCatalog?.models || []).filter((m) => !have.has(m.name))
    .map((m) => ({ ...m, need: ollamaNeed(m.size_gb), rating: BrowserAI.rateOllama(ollamaNeed(m.size_gb)) }));
}

function renderPullOptions() {
  const sel = $("#ollama-pull-model");
  if (!sel || !state.ollamaCatalog) return;
  const keep = sel.value, list = pullList();
  const fitOrder = { great: 0, good: 1, weak: 2 }, rateOrder = { green: 0, yellow: 1, red: 2 };
  const fits = list.filter((m) => m.rating !== "red" && m.fit !== "weak")
    .sort((a, b) => rateOrder[a.rating] - rateOrder[b.rating] || b.score - a.score || b.size_gb - a.size_gb);
  const small = list.filter((m) => m.rating !== "red" && m.fit === "weak").sort((a, b) => b.score - a.score || b.size_gb - a.size_gb);
  const big = list.filter((m) => m.rating === "red").sort((a, b) => a.size_gb - b.size_gb);
  // Recommended: the best model for data analysis that runs great here (else the best that runs OK).
  const rec = fits.find((m) => m.rating === "green") || fits[0];
  state.ollamaRec = rec?.name;
  const opt = (m) => h("option", { value: m.name, title: `${m.family} · ${m.note}` },
    `${DOT[m.rating]} ${m.name} · ${m.size_gb} GB${m.name === rec?.name ? " · ⭐ Recommended" : ""}`);
  sel.replaceChildren(...[
    fits.length && h("optgroup", { label: "✓ Good for data analysis · fits this PC" }, ...fits.map(opt)),
    small.length && h("optgroup", { label: "⚠ Fits, but too small for reliable data analysis" }, ...small.map(opt)),
    big.length && h("optgroup", { label: "🔴 Too large for this PC" }, ...big.map(opt)),
  ].filter(Boolean));
  if (!list.length) sel.replaceChildren(h("option", { value: "" }, "All listed models are installed"));
  sel.value = keep && list.some((m) => m.name === keep) ? keep : rec?.name || list[0]?.name || "";
  renderPullNote();
}

function renderPullButton() {
  const custom = $("#ollama-pull-custom").value.trim(), m = pullList().find((x) => x.name === $("#ollama-pull-model").value);
  const btn = $("#ollama-pull-btn");
  btn.textContent = custom ? `⬇ Download ${custom}` : m ? `⬇ Download ${m.name} (${m.size_gb} GB)` : "⬇ Download";
  btn.classList.toggle("warn-btn", !custom && m?.rating === "red");
  btn.title = !custom && m?.rating === "red" ? "This model is too large for this PC: it may not run, or run very slowly." : "";
}

function renderPullNote() {
  renderPullButton();
  const note = $("#ollama-pull-note"), m = pullList().find((x) => x.name === $("#ollama-pull-model").value);
  if (catalogRefreshing) { note.replaceChildren(h("span", { class: "spinner" }), "Checking the Ollama library for current sizes…"); return; }
  if (!m) { note.textContent = ""; return; }
  const when = state.ollamaCatalog?.checked_at;
  note.replaceChildren(
    h("b", {}, `${DOT[m.rating]} ${m.name}`), ` (${m.family}): ${m.note}.`, h("br"),
    `${m.size_gb} GB download, needs ~${m.need} GB memory · ${RATING_TEXT[m.rating].replace("device", "PC")} · `,
    h("span", { class: `fit-${m.fit}` }, FIT_TEXT[m.fit]),
    m.name === state.ollamaRec ? h("span", { class: "rec-tag" }, " · ⭐ Recommended") : "",
    h("br"),
    h("span", { class: "muted" }, when ? `Sizes checked live ${new Date(when).toLocaleDateString(undefined, { month: "short", day: "numeric" })}.` : "Approximate sizes · ↻ checks them live."));
}

async function pullOllamaModel() {
  const name = $("#ollama-pull-custom").value.trim() || $("#ollama-pull-model").value;
  const box = $("#ollama-pull-status"), btn = $("#ollama-pull-btn");
  if (!name) return;
  btn.disabled = true;
  const bar = h("i");
  const text = h("span", {}, `Starting download of ${name}…`);
  box.replaceChildren(h("div", { class: "progress" }, bar), text);
  try {
    const res = await fetch("/api/brain/ollama-pull", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ model: name }),
    });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(typeof d.detail === "string" ? d.detail : "That doesn't look like a valid model name.");
    }
    const reader = res.body.getReader(), dec = new TextDecoder();
    let buf = "", done = false, last = {};
    while (!done) {
      const chunk = await reader.read();
      done = chunk.done;
      buf += dec.decode(chunk.value || new Uint8Array(), { stream: !done });
      const lines = buf.split("\n");
      buf = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        last = JSON.parse(line);
        if (last.error) throw new Error(/not found|does not exist/i.test(last.error) ? `"${name}" isn't in the Ollama library. Check the name on ollama.com/library.` : last.error);
        if (last.total) {
          const pct = Math.round((last.completed || 0) / last.total * 100);
          bar.style.width = `${pct}%`;
          text.textContent = `Downloading ${name}: ${pct}% of ${(last.total / 1e9).toFixed(1)} GB`;
        } else {
          text.textContent = `${name}: ${last.status}`;
        }
      }
    }
    if (last.status !== "success") throw new Error("The download stopped before finishing. Click Download to resume.");
    box.replaceChildren(h("span", { class: "ready" }, `✓ ${name} downloaded`));
    $("#ollama-pull-custom").value = "";
    renderPullButton();
    selectProvider("ollama");
    await loadOllamaModels(name.includes(":") ? name : `${name}:latest`);
  } catch (e) {
    box.replaceChildren(h("span", { class: "err" }, e.message));
  } finally {
    btn.disabled = false;
  }
}

const REQ_NOTE = "Estimate only: model file size × 1.2 + ~1 GB for context. Long chats or bigger context " +
  "windows need more. On Apple Silicon Macs, unified memory counts as both RAM and GPU memory.";

function reqTooltip(m) {
  const q = m.requirements;
  if (!q) return "Hardware estimate unavailable";
  return `${m.rating ? DOT[m.rating] + " " + RATING_TEXT[m.rating] + "\n" : ""}Needs about ${q.memory_gb} GB of memory\n` +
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
      h("span", {}, q ? `${DOT[m.rating] || "⚪"} ${q.tier_label} · needs ~${q.memory_gb} GB · ${RATING_TEXT[m.rating] || ""}` : "Hardware estimate unavailable"),
      h("span", { class: "info", title: REQ_NOTE }, "ⓘ")),
    q && h("div", { class: "row" }, "Fast (GPU): ", h("b", {}, `graphics card with ≥ ${q.gpu_vram_gb} GB VRAM`)),
    q && h("div", { class: "row" }, "CPU only (slower): ",
      h("b", {}, q.system_ram_gb ? `computer with ${q.system_ram_gb} GB RAM` : "more than 512 GB RAM")),
    meta && h("div", { class: "row small" }, meta));
  card.classList.remove("hidden");
}

function closeBrainModal() {
  stopOllamaWait();
  hideShot();
  $("#brain-modal").classList.add("hidden");
}

async function testBrain() {
  const cfg = draftCfg();
  const err = validateDraft(cfg);
  if (err) return setTestMsg(err, "bad");
  setTestMsg("");
  $("#brain-test").disabled = true;
  try {
    if (cfg.provider === "browser") {
      $("#brain-test-msg").append(h("span", { class: "spinner" }), "Loading the model on this device… (first time downloads it)");
      const t0 = performance.now();
      await BrowserAI.load(cfg.browser_model);
      await BrowserAI.complete("You are a health check. Reply only with JSON.", 'Return {"ok": true}.',
        { type: "object", properties: { ok: { type: "boolean" } }, required: ["ok"] });
      setTestMsg(`✓ Browser AI works · ${browserModelLabel(cfg.browser_model)} (${((performance.now() - t0) / 1000).toFixed(1)} s)`, "ok");
      return true;
    }
    $("#brain-test-msg").append(h("span", { class: "spinner" }), "Testing… (a local model can take ~30 s to load the first time)");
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
  if (cfg.provider === "browser") BrowserAI.load(cfg.browser_model).catch((e) => toast(e.message, true));
  renderBrainPill();
  toast(`AI brain set to ${PROVIDER_LABEL[cfg.provider]}`);
  if (state.current && !$("#insights .chip")) loadInsights(false);
}

function wireBrainModal() {
  $("#brain-status").addEventListener("click", openBrainModal);
  document.querySelectorAll("#brain-modal .opt-head input").forEach((cb) =>
    cb.addEventListener("change", () => selectProvider(cb.checked ? cb.value : "")));
  // Using a field selects its option.
  document.querySelectorAll("#brain-modal .brain-opt").forEach((opt) =>
    opt.querySelectorAll(".field input, .field select, .custom-model").forEach((i) =>
      ["focus", "input", "change"].forEach((ev) => i.addEventListener(ev, () => {
        if (!opt.classList.contains("on")) selectProvider(opt.dataset.p);
      }))));
  document.querySelectorAll("#brain-modal .reveal").forEach((b) => b.addEventListener("click", () => {
    const i = document.getElementById(b.dataset.for);
    i.type = i.type === "password" ? "text" : "password";
    b.textContent = i.type === "password" ? "Show" : "Hide";
  }));
  $("#device-adjust-btn").addEventListener("click", (e) => {
    const open = $("#device-adjust").classList.toggle("hidden") === false;
    e.currentTarget.setAttribute("aria-expanded", String(open));
    $(".adj-txt", e.currentTarget).textContent = open ? "Done" : "Adjust specs";
    $(".adj-ico", e.currentTarget).textContent = open ? "✓" : "⚙";
  });
  ["#hw-gpu", "#hw-vram", "#hw-ram"].forEach((s) => $(s).addEventListener("change", onDeviceChange));
  $("#browser-model").addEventListener("change", renderBrowserCard);
  wirePickers();
  $("#ollama-model").addEventListener("change", renderModelReq);
  $("#ollama-pull-btn").addEventListener("click", () => { selectProvider("ollama"); pullOllamaModel(); });
  $("#ollama-pull-model").addEventListener("change", renderPullNote);
  $("#ollama-pull-custom").addEventListener("input", renderPullButton);
  $("#ollama-catalog-refresh").addEventListener("click", () => {
    selectProvider("ollama");
    loadOllamaModels($("#ollama-model").value);
    loadOllamaCatalog(true);
  });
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
  // Keep the pill and the Browser AI card in step with download / load progress.
  let lastLoaded = null;
  BrowserAI.onStatus((st) => {
    renderBrainPill();
    if (st.state === "loading") baiRemoved.delete(st.modelId);   // downloading it again
    if (BrowserAI.loadedId() !== lastLoaded) {          // a model finished loading: it's downloaded now
      lastLoaded = BrowserAI.loadedId();
      if (lastLoaded) baiCached.add(lastLoaded);
      fillBrowserOptions();
    }
    if (!$("#brain-modal").classList.contains("hidden")) renderBrowserCard();
  });
}

// ── AI calls (all brains) ────────────────────────────────────
// Browser AI: the server hands each model step back to us; we run it on this device and resend.
const STEP_TEXT = (need) => {
  const p = need.schema?.properties || {};
  if (p.answer) return "Writing the answer on your device…";
  if (p.sql) return need.prompt.includes("Your previous SQL failed") ? "Fixing the SQL on your device…" : "Writing SQL on your device…";
  return "Reading your data on your device…";
};

async function aiCall(path, body = {}, onStep = () => {}) {
  const cfg = loadBrainCfg();
  if (cfg.provider !== "browser") return api(path, { method: "POST", brain: true, body });
  let loadMs = 0;
  if (BrowserAI.loadedId() !== cfg.browser_model) {
    const t0 = performance.now();
    const st = BrowserAI.status();
    const busy = st.state === "loading" && st.modelId === cfg.browser_model;
    if (!busy && !(await BrowserAI.isCached(cfg.browser_model))) {
      throw new Error("The Browser AI model isn't downloaded on this device yet. Open AI Brain settings and click Download.");
    }
    const off = BrowserAI.onStatus((s) => s.state === "loading" && onStep(`Loading AI model on your device… ${Math.round(s.progress * 100)}%`));
    try { await BrowserAI.load(cfg.browser_model); } finally { off(); }
    loadMs = Math.round(performance.now() - t0);
  }
  const completions = [];
  for (;;) {
    const r = await api(path, { method: "POST", brain: cfg, body: { ...body, completions } });
    if (!r.need_completion) {
      if (loadMs && r.timings) r.timings.unshift({ step: "Load AI model", ms: loadMs });
      return r;
    }
    const need = r.need_completion;
    onStep(STEP_TEXT(need));
    const t0 = performance.now();
    const output = await BrowserAI.complete(need.system, need.prompt, need.schema);
    completions.push({ key: need.key, output, ms: Math.round(performance.now() - t0) });
  }
}

// ── datasets ─────────────────────────────────────────────────
async function loadDatasets(selectId) {
  state.datasets = await api("/api/datasets");
  const ul = $("#dataset-list");
  const day = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "");
  ul.replaceChildren(
    ...state.datasets.map((d) =>
      h("li", { class: d.id === (selectId || state.current) ? "active" : "", onclick: () => openDataset(d.id), title: d.name },
        h("span", { class: "ds-name" }, h("b", {}, d.name), h("span", { class: "ds-sub" }, `${fmtBytes(d.disk_bytes)} · ${day(d.created_at)}`)),
        h("button", { class: "del", title: `Delete "${d.name}" (frees ${fmtBytes(d.disk_bytes)})`, "aria-label": `Delete ${d.name}`,
          onclick: (e) => { e.stopPropagation(); deleteDataset(d); } }, "🗑"))
    )
  );
  if (!state.datasets.length) ul.append(h("li", { class: "muted small" }, "No datasets yet"));
  const total = state.datasets.reduce((a, d) => a + (d.disk_bytes || 0), 0);
  $("#ds-usage").textContent = state.datasets.length ? `· ${state.datasets.length} · ${fmtBytes(total)}` : "";
  $("#ds-clear").classList.toggle("hidden", state.datasets.length < 2);
}

const fmtBytes = (b = 0) => (b < 1024 ** 2 ? `${Math.max(1, Math.round(b / 1024))} KB`
  : b < 1024 ** 3 ? `${(b / 1024 ** 2).toFixed(1)} MB` : `${(b / 1024 ** 3).toFixed(2)} GB`);

function closeDataset(ids) {
  ids.forEach((id) => delete state.history[id]);
  if (state.current && ids.includes(state.current)) {
    state.current = null;
    $("#workspace").classList.add("hidden");
    $("#empty-state").classList.remove("hidden");
    $("#schema").replaceChildren(h("div", { class: "muted small" }, "Select a dataset"));
  }
}

async function deleteDataset(d) {
  if (!confirm(`Delete "${d.name}"?\n\nThis removes it from the server and frees ${fmtBytes(d.disk_bytes)}. It can't be undone; you can upload the file again any time.`)) return;
  const r = await api(`/api/datasets/${d.id}`, { method: "DELETE" });
  closeDataset([d.id]);
  await loadDatasets();
  toast(`Deleted "${d.name}" · freed ${fmtBytes(r.freed_bytes)}`);
}

async function deleteAllDatasets() {
  const n = state.datasets.length;
  const total = state.datasets.reduce((a, d) => a + (d.disk_bytes || 0), 0);
  if (!n || !confirm(`Delete all ${n} datasets?\n\nThis frees ${fmtBytes(total)} on the server and can't be undone. Your original files on your computer are not touched.`)) return;
  const r = await api("/api/datasets", { method: "DELETE" });
  closeDataset(state.datasets.map((d) => d.id));
  await loadDatasets();
  toast(`Deleted ${r.deleted} datasets · freed ${fmtBytes(r.freed_bytes)}`);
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
      h("p", { class: "muted" }, "Choose Browser AI (free, runs on this device), Local Ollama, Gemini or Anthropic. The SQL Editor works without one."),
      h("button", { class: "btn primary sm", onclick: openBrainModal }, "Choose AI brain"));
    return;
  }
  const msg = h("span", {}, "Understanding your data…");
  box.replaceChildren(h("div", { class: "skeleton" }, h("span", { class: "spinner" }), msg));
  try {
    const ins = await aiCall(`/api/datasets/${id}/insights${refresh ? "?refresh=true" : ""}`, {}, (t) => (msg.textContent = t));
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
    h("div", { class: "section-label" }, `Suggested analyses (${ins.suggestions.length})`),
    h("div", { class: "chips", id: "suggestion-chips" }, ...ins.suggestions.map((s) => suggestionChip(s)),
      h("button", { class: "chip more-ideas", id: "more-ideas", title: "Ask the AI for more analyses of this data", onclick: moreIdeas }, "✨ More ideas")),
    h("div", { class: "small muted", style: "margin-top:10px" }, `by ${ins.generated_by || "AI"} · `,
      h("a", { href: "#", onclick: (e) => { e.preventDefault(); loadInsights(true); } }, "regenerate"))
  );
}

function suggestionChip(s, isNew = false) {
  return h("button", { class: "chip" + (isNew ? " new" : ""), title: s.question, onclick: () => ask(s.question, "auto") },
    h("span", { class: "k" }, s.output), s.title);
}

async function moreIdeas() {
  const id = state.current, btn = $("#more-ideas");
  btn.disabled = true;
  btn.replaceChildren(h("span", { class: "spinner" }), "Thinking of more…");
  try {
    const r = await aiCall(`/api/datasets/${id}/suggestions`, {}, (t) => (btn.lastChild.textContent = t.replace("…", "") + "…"));
    if (state.current !== id) return;
    document.querySelectorAll("#suggestion-chips .chip.new").forEach((c) => c.classList.remove("new"));
    r.new.forEach((s) => btn.before(suggestionChip(s, true)));
    $("#insights .section-label").textContent = `Suggested analyses (${r.suggestions.length})`;
    toast(r.new.length ? `Added ${r.new.length} new idea${r.new.length > 1 ? "s" : ""}` : "No new ideas this time. Try again.");
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.replaceChildren("✨ More ideas");
  }
}

// ── AI mode: ask ─────────────────────────────────────────────
async function ask(question, format = state.format || "auto") {
  question = question.trim();
  if (!question) return;
  const id = state.current;
  const msg = h("span", {}, "Thinking, writing SQL, running it…");
  const card = h("div", { class: "card" }, h("div", { class: "q" }, question),
    h("div", { class: "skeleton" }, h("span", { class: "spinner" }), msg));
  $("#feed").append(card);
  scrollToCard(card);
  $("#ask-input").value = "";
  $("#ask-btn").disabled = true;
  try {
    const t0 = performance.now();
    const r = await aiCall(`/api/datasets/${id}/ask`, { question, history: state.history[id].slice(-4), format, fast: state.fast },
      (t) => (msg.textContent = t));
    r.total_ms = Math.round(performance.now() - t0);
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
    kids.push(h("p", { class: "error" }, r.error), sqlBlock(r.sql, true), timingLine(r));
    card.replaceChildren(...kids);
    return;
  }
  kids.push(h("p", { class: "answer" }, r.answer));
  if (r.answer_check?.status === "verified") kids.push(h("div", { class: "answer-check" }, "✓ Numbers in this answer were checked against your data"));
  if (r.answer_check?.status === "replaced") kids.push(h("div", { class: "answer-check replaced" },
    "⚠️ The AI's summary had numbers that didn't match your data, so this is a plain summary straight from the result."));
  const view = h("div");
  kids.push(view);
  if (r.follow_ups?.length) {
    kids.push(h("div", { class: "chips followups" }, ...r.follow_ups.map((f) => h("button", { class: "chip", onclick: () => ask(f) }, f))));
  }
  if (r.fast) kids.splice(2, 0, h("div", { class: "answer-check" }, "⚡ Fast mode: summary straight from the data (no AI-written answer)"));
  if (r.attempts?.length > 1) kids.push(h("div", { class: "small muted" }, `Self-corrected SQL after ${r.attempts.length - 1} failed attempt(s).`));
  kids.push(timingLine(r));
  card.replaceChildren(...kids);
  // Render after the card is in the DOM so charts size to the real width.
  renderResult(view, r.result, { sql: r.sql, output: r.output, chart: r.chart });
}

// "Where did the time go": each step, slowest highlighted, plus the total the user waited.
const fmtMs = (ms) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);
function timingLine(r) {
  const t = r.timings || [];
  if (!t.length) return null;
  const slowest = Math.max(...t.map((x) => x.ms));
  return h("div", { class: "timings", title: "How long each step took" }, "⏱",
    ...t.map((x) => h("span", { class: "t" + (x.ms === slowest && t.length > 1 ? " slow" : "") }, `${x.step} ${fmtMs(x.ms)}`)),
    r.total_ms ? h("span", { class: "total" }, `Total ${fmtMs(r.total_ms)}`) : null);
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
// The tooltip floats above the page (the sidebar would clip it), placed next to its ⓘ.
document.querySelectorAll(".tip-wrap").forEach((w) => {
  const place = () => {
    const r = w.getBoundingClientRect(), tip = $(".tip", w);
    tip.style.left = `${Math.min(r.left - 40, innerWidth - 316)}px`;
    const below = (w.closest(".dropzone") || w).getBoundingClientRect().bottom;  // never cover the box it explains
    tip.style.top = `${Math.min(below + 6, innerHeight - tip.offsetHeight - 10)}px`;
  };
  ["mouseenter", "focus"].forEach((ev) => w.addEventListener(ev, () => requestAnimationFrame(place)));
});
// The ⓘ sits inside the upload box: clicking it shows the list, it doesn't open the file picker.
$(".dz-info").addEventListener("click", (e) => { e.preventDefault(); e.currentTarget.focus(); });
$("#fast-mode").checked = state.fast;
$("#fast-mode").addEventListener("change", (e) => {
  state.fast = e.target.checked;
  localStorage.setItem("dc_fast", state.fast ? "1" : "0");
  toast(state.fast ? "⚡ Fast mode on: answers skip the AI-written summary" : "Fast mode off: the AI writes each answer");
});
document.querySelectorAll(".fmt-pick button").forEach((b) => b.addEventListener("click", () => {
  state.format = b.dataset.fmt;
  document.querySelectorAll(".fmt-pick button").forEach((x) => {
    x.classList.toggle("on", x === b);
    x.setAttribute("aria-checked", x === b);
  });
  $("#ask-input").focus();
}));
$("#ds-clear").addEventListener("click", deleteAllDatasets);
$("#tour-btn").addEventListener("click", () => { closeBrainModal(); DataOrbitTour.start(); });
loadHealth().then(async () => {
  state.hw = await BrowserAI.detect();
  renderBrainPill();
  // Browser AI: if the model is already on this device, warm it up in the background.
  const saved = loadBrainCfg();
  if (saved.provider === "browser" && saved.browser_model && state.hw.webgpu && (await BrowserAI.isCached(saved.browser_model))) {
    BrowserAI.load(saved.browser_model).catch(() => {});
  }
  const needBrain = () => { if (!loadBrainCfg().provider) openBrainModal(); };  // first visit: pick a brain
  if (!DataOrbitTour.seen()) DataOrbitTour.start({ onEnd: needBrain });         // first visit: tour first
  else needBrain();
});
loadDatasets();
