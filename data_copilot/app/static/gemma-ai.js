/* Gemma 3 (Browser): Google's open Gemma model on this device's GPU, run by
 * Google's MediaPipe LLM Inference engine (WebGPU + WebAssembly).
 *
 * Works in any browser with WebGPU: Chrome / Edge 113+, Safari 26+, Firefox 141+.
 * Model files (*.task / *.litertlm) come from:
 *   • this server's models/ folder (an admin drops them in once, everyone downloads from here), or
 *   • a file on this computer (picked once, then kept in the browser), or
 *   • a direct link.
 * Every model is kept in the browser's Cache Storage, so it downloads only once.
 *
 * MediaPipe has no JSON grammar (WebLLM does), so we ask for JSON in the prompt,
 * show the exact shape, parse tolerantly, fill any missing keys and retry once.
 */
(function () {
  "use strict";
  const MP_VERSION = "0.10.30";
  const MP_BASE = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-genai@${MP_VERSION}`;
  const MP_URL = `${MP_BASE}/genai_bundle.mjs`;
  const CACHE = "dataorbit-gemma-v1";
  const MAX_TOKENS = 4096;     // prompt + reply; our prompts are kept under ~2K tokens
  const HF_PAGE = "https://huggingface.co/litert-community/Gemma3-1B-IT";
  const RECOMMENDED_FILE = "gemma3-1b-it-int4-web.task";

  // ── model naming / sizing ─────────────────────────────────
  const GB = 1024 ** 3;
  const fileName = (id) => decodeURIComponent(String(id).split("?")[0].split("/").pop() || "model");
  function describe(name) {
    const n = name.toLowerCase();
    const size = (n.match(/(?:^|[-_])(e?\d+(?:\.\d+)?[bm])(?:[-_.]|$)/) || [])[1];
    const label = `Gemma ${/gemma-?3n/.test(n) ? "3n" : /gemma-?4/.test(n) ? "4" : "3"}${size ? " " + size.toUpperCase() : ""}`;
    const note = /270m/.test(n) ? "tiny, too small for reliable SQL"
      : /(^|[-_])1b/.test(n) ? "fast, fine for simple questions"
      : /(^|[-_])(e2b|e4b|4b)/.test(n) ? "balanced"
      : /(^|[-_])(12b|27b)/.test(n) ? "most accurate, needs a big GPU" : "";
    return { label: /gemma/.test(n) ? label : name, note };
  }
  // GPU memory need (GB): weights + KV cache for a 4K context + runtime.
  const needGB = (bytes) => Math.round(((bytes / GB) * 1.2 + 0.8) * 10) / 10;

  // ── cache ─────────────────────────────────────────────────
  const cacheP = () => caches.open(CACHE);
  const localKey = (name) => `${location.origin}/gemma-local/${encodeURIComponent(name)}`;
  const serverKey = (name) => `${location.origin}/models/${encodeURIComponent(name)}`;

  async function isCached(id) {
    try { return !!(await (await cacheP()).match(id)); } catch { return false; }
  }

  async function saved() {
    try {
      const c = await cacheP();
      return Promise.all((await c.keys()).map(async (req) => {
        const r = await c.match(req);
        return { id: req.url, size: +(r?.headers.get("x-model-size") || 0), name: r?.headers.get("x-model-name") || fileName(req.url) };
      }));
    } catch { return []; }
  }

  // Server models + models kept in this browser, rated for this device.
  async function list() {
    let server = [];
    try {
      const r = await fetch("/api/brain/gemma-models");
      if (r.ok) server = (await r.json()).models || [];
    } catch { /* server offers none */ }
    const have = await saved();
    const byId = new Map();
    server.forEach((m) => byId.set(serverKey(m.name), { id: serverKey(m.name), name: m.name, size: m.size, source: "server", cached: false }));
    have.forEach((m) => {
      const cur = byId.get(m.id);
      if (cur) cur.cached = true;
      else byId.set(m.id, { ...m, source: m.id.includes("/gemma-local/") ? "file" : "link", cached: true });
    });
    return [...byId.values()].map((m) => {
      const need = needGB(m.size || 0.6 * GB);
      return { ...m, ...describe(m.name), dl: Math.round((m.size / GB) * 10) / 10, need, rating: window.BrowserAI.rateBrowser(need) };
    });
  }

  // ── status ────────────────────────────────────────────────
  const listeners = new Set();
  const status = { state: "idle", modelId: "", progress: 0, text: "", tps: null, error: "" };
  const emit = (patch) => { Object.assign(status, patch); listeners.forEach((f) => f({ ...status })); };

  const counter = (total, text) => {
    let got = 0, last = 0;
    return new TransformStream({
      transform(chunk, c) {
        got += chunk.byteLength;
        const p = total ? Math.min(got / total, 1) : 0;
        if (p - last >= 0.01 || p === 1) { last = p; emit({ progress: p, text }); }
        c.enqueue(chunk);
      },
    });
  };

  // Store a model in the browser, with progress. `src` is a URL or a File.
  async function store(id, src, name, sizeHint = 0) {
    let body, size;
    if (src instanceof Blob) { body = src.stream(); size = src.size; }
    else {
      let r;
      try { r = await fetch(src); } catch { throw new Error("Download failed. Check the link and your internet connection (the site must allow downloads from other websites)."); }
      if (r.status === 401 || r.status === 403) throw new Error("That link needs a login (Hugging Face Gemma files do). Download the file yourself and use \"Choose file\" instead.");
      if (!r.ok) throw new Error(`Download failed (HTTP ${r.status}).`);
      body = r.body; size = +r.headers.get("content-length") || sizeHint;
    }
    const text = src instanceof Blob ? "Saving into your browser…" : "Downloading…";
    emit({ state: "loading", modelId: id, progress: 0, text, error: "" });
    const c = await cacheP();
    await c.put(id, new Response(body.pipeThrough(counter(size, text)), {
      headers: { "x-model-size": String(size), "x-model-name": name, "content-type": "application/octet-stream" },
    }));
  }

  // ── engine ────────────────────────────────────────────────
  let libP = null, filesetP = null, llm = null, loadedId = null, loadingP = null, queue = Promise.resolve();
  const lib = () => (libP ||= import(MP_URL).catch(() => {
    libP = null;
    throw new Error("Couldn't load Google's MediaPipe engine. Check your internet connection and try again.");
  }));

  async function load(id, { file = null, url = "", size = 0 } = {}) {
    if (loadedId === id && llm) return;
    if (loadingP && status.modelId === id) return loadingP;
    if (!(await window.BrowserAI.detect()).webgpu) throw new Error("This browser can't run Gemma 3 (WebGPU isn't available).");
    const run = async () => {
      emit({ state: "loading", modelId: id, progress: 0, text: "Starting…", error: "", tps: null });
      try {
        if (!(await isCached(id))) {
          if (file) await store(id, file, file.name);
          else if (url || id.startsWith(location.origin + "/models/")) await store(id, url || id, fileName(url || id), size);
          else throw new Error("This model isn't saved in this browser any more. Choose the file again.");
        }
        const { FilesetResolver, LlmInference } = await lib();
        filesetP ||= FilesetResolver.forGenAiTasks(`${MP_BASE}/wasm`);
        const fileset = await filesetP;
        const res = await (await cacheP()).match(id);
        const total = +(res.headers.get("x-model-size") || 0);
        emit({ progress: 0, text: "Loading into GPU memory…" });
        if (llm) { try { llm.close(); } catch { /* ignore */ } llm = null; loadedId = null; }
        llm = await LlmInference.createFromOptions(fileset, {
          baseOptions: { modelAssetBuffer: res.body.pipeThrough(counter(total, "Loading into GPU memory…")).getReader() },
          maxTokens: MAX_TOKENS,
          topK: 1, temperature: 0, randomSeed: 1,   // deterministic: same question → same SQL
        });
        loadedId = id;
        emit({ state: "ready", progress: 1, text: "" });
        measureSpeed();
      } catch (e) {
        loadedId = null;
        emit({ state: "error", error: friendly(e) });
        throw new Error(friendly(e));
      } finally {
        loadingP = null;
      }
    };
    loadingP = run();
    return loadingP;
  }

  function friendly(e) {
    const m = String(e?.message || e);
    if (/out of memory|OOM|allocate|device was lost|DeviceLost/i.test(m))
      return "Your device ran out of GPU memory for this model. Pick a smaller (🟢) model, or close other heavy tabs and apps.";
    if (/quota|storage|QuotaExceeded/i.test(m)) return "Not enough browser storage for this model. Free up disk space or pick a smaller model.";
    if (/Unable to open zip|flatbuffer|invalid model|not a valid/i.test(m))
      return "That file isn't a MediaPipe web model. Use a file whose name ends in -web.task (e.g. " + RECOMMENDED_FILE + ").";
    return m;
  }

  // ── JSON by prompt ────────────────────────────────────────
  function skeleton(s) {
    if (!s) return "...";
    if (s.type === "object") {
      const o = {};
      Object.entries(s.properties || {}).forEach(([k, v]) => (o[k] = skeleton(v)));
      return o;
    }
    if (s.type === "array") return [skeleton(s.items)];
    if (s.enum) return s.enum.join(" | ");
    if (s.type === "number" || s.type === "integer") return 0;
    if (s.type === "boolean") return true;
    return s.description ? `<${s.description}>` : "<text>";
  }
  function blank(s) {
    if (!s) return "";
    if (s.type === "object") {
      const o = {};
      Object.entries(s.properties || {}).forEach(([k, v]) => (o[k] = blank(v)));
      return o;
    }
    return s.type === "array" ? [] : s.type === "number" || s.type === "integer" ? 0 : s.type === "boolean" ? false : s.enum ? s.enum[0] : "";
  }
  // Fill keys the model forgot, so one small slip doesn't fail the whole question.
  function fill(v, s) {
    if (!s || s.type !== "object" || !v || typeof v !== "object" || Array.isArray(v)) return v;
    Object.entries(s.properties || {}).forEach(([k, sub]) => { v[k] = k in v ? fill(v[k], sub) : blank(sub); });
    return v;
  }
  function parse(text, schema) {
    const t = String(text).replace(/```(?:json)?/gi, "").trim();
    const a = t.indexOf("{"), b = t.lastIndexOf("}");
    if (a < 0 || b <= a) return null;
    try { return fill(JSON.parse(t.slice(a, b + 1)), schema); } catch { return null; }
  }
  const turn = (role, text) => `<start_of_turn>${role}\n${text}<end_of_turn>\n`;
  function chat(system, prompt, schema, retry) {
    const rule = "Reply with ONLY one JSON object (no markdown, no extra text) in exactly this shape:\n" +
      JSON.stringify(skeleton(schema));
    let p = turn("user", `${system}\n\n${prompt}\n\n${rule}`);
    if (retry) p += turn("model", retry) + turn("user", `That was not valid JSON. ${rule}`);
    return p + "<start_of_turn>model\n";
  }

  async function generate(p) {
    const t0 = performance.now();
    const out = await llm.generateResponse(p);
    const secs = (performance.now() - t0) / 1000;
    try {
      const n = llm.sizeInTokens(out);
      if (n && secs > 0) emit({ tps: Math.max(1, Math.round(n / secs)) });
    } catch { /* speed is informational only */ }
    return out;
  }

  // One request at a time: the GPU runs a single generation anyway.
  function complete(system, prompt, schema) {
    const job = queue.then(async () => {
      if (!llm || !loadedId) throw new Error("Gemma 3 isn't loaded yet.");
      let out = await generate(chat(system, prompt, schema));
      let obj = parse(out, schema);
      if (!obj) obj = parse(out = await generate(chat(system, prompt, schema, out.slice(0, 1500))), schema);
      if (!obj) throw new Error("Gemma 3 didn't reply with valid JSON. Try asking again, or use a bigger model.");
      return JSON.stringify(obj);
    });
    queue = job.catch(() => {});
    return job;
  }

  async function measureSpeed() {
    try {
      await complete("You are a speed test.", 'Say ready.', { type: "object", properties: { ok: { type: "boolean" }, note: { type: "string" } } });
    } catch { /* informational only */ }
  }

  async function remove(id) {
    try { await (await cacheP()).delete(id); } catch { /* ignore */ }
    if (loadedId === id) {
      try { llm?.close(); } catch { /* ignore */ }
      llm = null; loadedId = null;
      emit({ state: "idle", modelId: "" });
    }
  }

  window.GemmaAI = {
    list, isCached, load, complete, remove, describe, fileName, localKey,
    status: () => ({ ...status }), loadedId: () => loadedId,
    onStatus: (f) => { listeners.add(f); return () => listeners.delete(f); },
    HF_PAGE, RECOMMENDED_FILE, MP_URL,
    _parse: parse,
  };
})();
