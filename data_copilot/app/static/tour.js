/* Data Orbit guided tour — runs once on first visit, replay with the "?" button. */
(function () {
  const DONE_KEY = "dc_tour_done";
  const $ = (s) => document.querySelector(s);
  const visible = (sel) => { const el = $(sel); return el && el.getClientRects().length ? el : null; };
  const hasData = () => !!visible("#workspace");

  // Each step: target (selector or function → element, or null for a centered card), title, body.
  const STEPS = [
    { title: "Welcome to Data Orbit 🪐",
      body: "Your AI powered data analyzer. Upload a file, let AI find the story in it, or dig in yourself with SQL. This quick tour takes about a minute." },
    { target: "#brain-status", title: "1. Pick your AI brain",
      body: "Choose who does the thinking: Browser AI or Gemma 3 (free, run right in this browser, nothing to install), Local Ollama on your computer, or Gemini / Claude with your own API key. Click here any time to change it." },
    { target: "#dropzone", title: "2. Upload a data file",
      body: "Click or drag in a CSV, TXT, TSV, Excel, JSON or Parquet file. Data Orbit loads it into DuckDB and the AI reads it to understand what's inside." },
    { target: "#dataset-list", pad: 6, title: "3. Your datasets",
      body: "Everything you upload is listed here. Click one to open it. Your files are private to this browser." },
    { target: "#schema", pad: 6, title: "4. Schema",
      body: "The tables and columns of the open dataset, with their data types, so you always know what you can ask about." },
    { target: () => visible("#insights") || visible("#empty-state"), title: "5. Suggested analyses",
      body: "After an upload the AI summarizes your data, flags data quality issues and suggests analyses. Click a suggestion to run it, or ✨ More ideas for fresh ones." },
    { target: () => (hasData() ? visible("#ask-form") : null), title: "6. AI Assistant mode",
      body: "Ask questions in plain English, like “monthly revenue by region”. Pick how to see the answer (Auto lets the AI decide, or choose Text, Table or Chart). You can switch chart types, download CSV, or save the result as a new table." },
    { target: () => (hasData() ? visible(".tabs") : null), title: "7. SQL Editor mode",
      body: "Prefer writing queries yourself? Switch to the SQL Editor and run your own SQL queries on your data. Ctrl+Enter runs it. Any AI answer can be opened in SQL to tweak." },
    { target: "#theme-toggle", pad: 4, title: "8. Light or dark",
      body: "Switch the theme here. Your choice is remembered." },
    { target: "#tour-btn", pad: 4, title: "Replay anytime",
      body: "Click ? to see this tour again whenever you like. That's it, enjoy exploring! 🚀" },
  ];

  let i = 0, root, spot, card, onEnd;

  function build() {
    root = document.createElement("div");
    root.className = "tour";
    root.innerHTML = `
      <div class="tour-spot"></div>
      <div class="tour-card" role="dialog" aria-modal="true" aria-labelledby="tour-title">
        <div class="tour-step"></div>
        <h3 id="tour-title"></h3>
        <p class="tour-body"></p>
        <div class="tour-actions">
          <button type="button" class="btn sm tour-skip">Skip tour</button>
          <span class="spacer"></span>
          <button type="button" class="btn sm tour-back">Back</button>
          <button type="button" class="btn sm primary tour-next">Next</button>
        </div>
      </div>`;
    document.body.appendChild(root);
    spot = root.querySelector(".tour-spot");
    card = root.querySelector(".tour-card");
    root.querySelector(".tour-skip").onclick = () => end();
    root.querySelector(".tour-back").onclick = () => go(i - 1);
    root.querySelector(".tour-next").onclick = () => (i === STEPS.length - 1 ? end() : go(i + 1));
    // Clicks outside the card do nothing (keeps the tour from being dismissed by accident).
    root.addEventListener("click", (e) => { if (e.target === root || e.target === spot) e.stopPropagation(); });
  }

  function resolve(step) {
    const t = typeof step.target === "function" ? step.target() : step.target && visible(step.target);
    return t || null;
  }

  function go(n) {
    i = Math.max(0, Math.min(STEPS.length - 1, n));
    const step = STEPS[i];
    root.querySelector(".tour-step").textContent = `${i + 1} of ${STEPS.length}`;
    root.querySelector("#tour-title").textContent = step.title;
    root.querySelector(".tour-body").textContent = step.body;
    root.querySelector(".tour-back").style.visibility = i === 0 ? "hidden" : "visible";
    root.querySelector(".tour-next").textContent = i === STEPS.length - 1 ? "Done" : i === 0 ? "Start tour" : "Next";
    const el = resolve(step);
    if (el) el.scrollIntoView({ block: "nearest" });
    place();
    root.querySelector(".tour-next").focus({ preventScroll: true });
  }

  function place() {
    if (!root) return;
    const step = STEPS[i], el = resolve(step), pad = step.pad ?? 8, gap = 14;
    const vw = innerWidth, vh = innerHeight;
    if (!el) {  // centered card, whole page dimmed
      root.classList.add("centered");
      Object.assign(spot.style, { left: vw / 2 + "px", top: vh / 2 + "px", width: "0px", height: "0px" });
      Object.assign(card.style, { left: (vw - card.offsetWidth) / 2 + "px", top: (vh - card.offsetHeight) / 2 + "px" });
      return;
    }
    root.classList.remove("centered");
    const r = el.getBoundingClientRect();
    const s = { left: r.left - pad, top: r.top - pad, width: r.width + pad * 2, height: r.height + pad * 2 };
    Object.assign(spot.style, { left: s.left + "px", top: s.top + "px", width: s.width + "px", height: s.height + "px" });
    const cw = card.offsetWidth, ch = card.offsetHeight;
    let left, top;
    if (s.left + s.width + gap + cw <= vw - 12) {            // right of target
      left = s.left + s.width + gap; top = s.top;
    } else if (s.top + s.height + gap + ch <= vh - 12) {     // below
      left = s.left + s.width - cw; top = s.top + s.height + gap;
    } else if (s.top - gap - ch >= 12) {                     // above
      left = s.left; top = s.top - gap - ch;
    } else {                                                 // left
      left = s.left - gap - cw; top = s.top;
    }
    card.style.left = Math.max(12, Math.min(left, vw - cw - 12)) + "px";
    card.style.top = Math.max(12, Math.min(top, vh - ch - 12)) + "px";
  }

  function onKey(e) {
    if (!root) return;
    if (e.key === "Escape") { e.preventDefault(); end(); }
    else if (e.key === "ArrowRight") go(i + 1);
    else if (e.key === "ArrowLeft") go(i - 1);
  }

  function start(opts = {}) {
    if (root) return;
    onEnd = opts.onEnd;
    build();
    addEventListener("resize", place);
    addEventListener("keydown", onKey, true);
    document.querySelector(".main")?.addEventListener("scroll", place);
    requestAnimationFrame(() => { root.classList.add("in"); go(0); });
  }

  function end() {
    if (!root) return;
    localStorage.setItem(DONE_KEY, "1");
    removeEventListener("resize", place);
    removeEventListener("keydown", onKey, true);
    document.querySelector(".main")?.removeEventListener("scroll", place);
    root.remove(); root = null;
    $("#tour-btn")?.focus({ preventScroll: true });
    const cb = onEnd; onEnd = null;
    cb && cb();
  }

  window.DataOrbitTour = { start, seen: () => localStorage.getItem(DONE_KEY) === "1", isOpen: () => !!root };
})();
