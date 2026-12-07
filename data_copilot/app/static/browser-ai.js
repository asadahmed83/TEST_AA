/* Browser AI: runs an open model on this device's GPU with WebLLM (WebGPU).
 *
 * Works in any browser with WebGPU: Chrome / Edge 113+, Safari 26+, Firefox 141+.
 * The model downloads once (from Hugging Face), is cached by the browser, and
 * runs in a background Web Worker so the page never freezes.
 *
 * Also home to the shared hardware profile used to rate models 🟢 🟡 🔴 for
 * both Browser AI and Ollama.
 */
(function () {
  "use strict";
  const WEBLLM_VERSION = "0.2.89";
  const WEBLLM_URL = `https://cdn.jsdelivr.net/npm/@mlc-ai/web-llm@${WEBLLM_VERSION}/lib/index.js`;
  const HW_STORE = "dc_hw";

  // Curated for writing SQL: newest Qwen family, which is strong at code for its size.
  // vram = WebLLM's measured GPU memory need (MB) with f16 / f32 shaders; dl = approx download (GB).
  const CATALOG = [
    { base: "Qwen3.5-2B", label: "Qwen3.5 2B", note: "fastest, fine for simple questions", vram: [2245, 2592], dl: 1.4, rank: 1 },
    { base: "Qwen3-4B", label: "Qwen3 4B", note: "balanced", vram: [3432, 4328], dl: 2.3, rank: 2 },
    { base: "Qwen3.5-4B", label: "Qwen3.5 4B", note: "best balance of speed and accuracy", vram: [3868, 4681], dl: 2.6, rank: 3 },
    { base: "Qwen3-8B", label: "Qwen3 8B", note: "more accurate, slower", vram: [5696, 6853], dl: 4.6, rank: 4 },
    { base: "Qwen3.5-9B", label: "Qwen3.5 9B", note: "most accurate, slowest", vram: [6433, 7545], dl: 5.3, rank: 5 },
  ];
  const AUTO_MAX_RANK = 3; // auto-pick stops at the 4B class: the speed/accuracy sweet spot

  // ── hardware ──────────────────────────────────────────────
  let detected = null;

  async function detect() {
    if (detected) return detected;
    const hw = {
      webgpu: false, f16: false, gpuName: "", gpu: "none",
      ramHint: navigator.deviceMemory || null,   // Chromium only, capped at 8
      mobile: /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent),
      apple: /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent),
    };
    try {
      const adapter = navigator.gpu && (await navigator.gpu.requestAdapter({ powerPreference: "high-performance" }));
      if (adapter) {
        const info = adapter.info || (adapter.requestAdapterInfo ? await adapter.requestAdapterInfo() : {}) || {};
        const vendor = (info.vendor || "").toLowerCase();
        const arch = (info.architecture || "").toLowerCase();
        const software = info.isFallbackAdapter || adapter.isFallbackAdapter || /swiftshader|llvmpipe|software/i.test(`${vendor} ${arch} ${info.description || ""}`);
        hw.webgpu = !software;
        hw.f16 = adapter.features.has("shader-f16");
        hw.gpuName = info.description || [vendor, arch].filter(Boolean).join(" ") || "GPU";
        if (software) hw.gpu = "none";
        else if (vendor === "apple" || (hw.apple && !vendor)) hw.gpu = "apple";
        else if (vendor === "nvidia" || /^(rdna|gcn|cdna)/.test(arch) && vendor === "amd" || /xe-hpg|alchemist|battlemage/.test(arch)) hw.gpu = "dedicated";
        else hw.gpu = "integrated";
      }
    } catch { /* no WebGPU */ }
    detected = hw;
    return hw;
  }

  // What the user's machine has. Browsers can't see exact memory, so we guess and let them adjust.
  function profile() {
    const d = detected || {};
    const guess = {
      gpu: d.gpu || "none",
      vram: d.gpu === "dedicated" ? 8 : 0,
      ram: d.ramHint && d.ramHint < 8 ? d.ramHint : 16,
    };
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(HW_STORE)) || {}; } catch { /* ignore */ }
    return { ...guess, ...saved, guessed: !Object.keys(saved).length };
  }

  function saveProfile(p) {
    localStorage.setItem(HW_STORE, JSON.stringify({ gpu: p.gpu, vram: +p.vram || 0, ram: +p.ram || 8 }));
  }

  // GPU memory (GB) the browser can realistically use for a model.
  function gpuBudget(p = profile()) {
    if (!detected?.webgpu) return 0;
    let b = p.gpu === "dedicated" ? p.vram * 0.9
      : p.gpu === "apple" ? p.ram * 0.6
      : p.gpu === "integrated" ? Math.min(p.ram * 0.4, 6) : 0;
    if (detected.mobile) b = Math.min(b, 2.5);
    return b;
  }

  // 🟢 great · 🟡 OK (slower) · 🔴 too large for this device
  function rateBrowser(needGB, p = profile()) {
    const b = gpuBudget(p);
    if (!b || needGB > b) return "red";
    // Built-in graphics share memory bandwidth with the CPU: fine for small models, slow for bigger ones.
    if (needGB <= b * 0.8 && !(p.gpu === "integrated" && needGB > 3)) return "green";
    return "yellow";
  }

  // Ollama runs natively: fast on a GPU, slower but workable from system RAM.
  function rateOllama(needGB, p = profile()) {
    if (p.gpu === "dedicated" && needGB <= p.vram) return "green";
    if (p.gpu === "apple" && needGB <= p.ram * 0.65) return "green";
    if (p.gpu !== "dedicated" && p.gpu !== "apple" && needGB <= 4 && needGB + 4 <= p.ram) return "green";
    if (needGB + 3 <= p.ram) return "yellow";
    return "red";
  }

  function models() {
    const f16 = detected?.f16 !== false;
    return CATALOG.map((m) => {
      const needMB = m.vram[f16 ? 0 : 1];
      const need = Math.round((needMB / 1024) * 10) / 10;
      return { ...m, id: `${m.base}-${f16 ? "q4f16_1" : "q4f32_1"}-MLC`, need, rating: rateBrowser(need) };
    });
  }

  // Prefer a 4B-class model (accuracy) if it runs at least OK; else the best that runs great; null if nothing fits.
  function recommended(list = models()) {
    const pick = (r, minRank = 1) => list.filter((m) => m.rating === r && m.rank >= minRank && m.rank <= AUTO_MAX_RANK)
      .sort((a, b) => b.rank - a.rank)[0];
    return pick("green", 2) || pick("yellow", 2) || pick("green") || pick("yellow") || null;
  }

  // ── engine ────────────────────────────────────────────────
  let libP = null, engine = null, loadedId = null, loadingP = null, queue = Promise.resolve();
  const listeners = new Set();
  const status = { state: "idle", modelId: "", progress: 0, text: "", tps: null, error: "" };
  const emit = (patch) => { Object.assign(status, patch); listeners.forEach((f) => f({ ...status })); };

  const lib = () => (libP ||= import(WEBLLM_URL).catch((e) => {
    libP = null;
    throw new Error("Couldn't load the Browser AI engine. Check your internet connection and try again.");
  }));

  async function isCached(id) {
    try { return await (await lib()).hasModelInCache(id); } catch { return false; }
  }

  async function load(id) {
    if (loadedId === id && engine) return;
    if (loadingP && status.modelId === id) return loadingP;
    if (!detected?.webgpu) throw new Error("This browser can't run Browser AI (WebGPU isn't available).");
    const run = async () => {
      emit({ state: "loading", modelId: id, progress: 0, text: "Starting…", error: "", tps: null });
      try {
        const w = await lib();
        const cached = await w.hasModelInCache(id).catch(() => false);
        const onProgress = (r) => emit({ progress: r.progress || 0, text: cached ? "Loading into GPU memory…" : r.text || "Downloading…" });
        if (!engine) {
          const worker = new Worker("/static/browser-ai-worker.js", { type: "module" });
          engine = await w.CreateWebWorkerMLCEngine(worker, id, { initProgressCallback: onProgress });
        } else {
          engine.setInitProgressCallback(onProgress);
          await engine.reload(id);
        }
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
    if (/quota|storage/i.test(m)) return "Not enough browser storage for this model. Free up disk space or pick a smaller model.";
    if (/fetch|network|Failed to load/i.test(m)) return "Download failed. Check your internet connection and try again (it resumes where it stopped).";
    return m;
  }

  // One request at a time: the GPU runs a single generation anyway.
  function complete(system, prompt, schema) {
    const job = queue.then(async () => {
      if (!engine || !loadedId) throw new Error("Browser AI isn't loaded yet.");
      const r = await engine.chat.completions.create({
        messages: [{ role: "system", content: system }, { role: "user", content: prompt }],
        temperature: 0.2, top_p: 0.9, max_tokens: 1500,
        response_format: { type: "json_object", schema: JSON.stringify(schema) },
        extra_body: { enable_thinking: false },
      });
      const tps = r.usage?.extra?.decode_tokens_per_s;
      if (tps) emit({ tps: Math.round(tps) });
      return r.choices?.[0]?.message?.content || "";
    });
    queue = job.catch(() => {});
    return job;
  }

  async function measureSpeed() {
    try {
      await complete("You are a speed test. Reply only with JSON.", 'Return {"ok": true, "note": "ready"}.',
        { type: "object", properties: { ok: { type: "boolean" }, note: { type: "string" } }, required: ["ok", "note"] });
    } catch { /* speed is informational only */ }
  }

  // Delete a downloaded model from this browser. If it's the one running, free its GPU memory first.
  async function remove(id) {
    await queue;   // let any answer in progress finish
    if (loadedId === id && engine) { try { await engine.unload(); } catch { /* ignore */ } }
    await (await lib()).deleteModelAllInfoInCache(id);
    if (loadedId === id || status.modelId === id) { loadedId = null; emit({ state: "idle", modelId: "", tps: null }); }
  }

  window.BrowserAI = {
    detect, profile, saveProfile, models, recommended, rateOllama, rateBrowser, gpuBudget,
    isCached, load, complete, remove,
    status: () => ({ ...status }), loadedId: () => loadedId,
    onStatus: (f) => { listeners.add(f); return () => listeners.delete(f); },
    WEBLLM_URL,
  };
})();
