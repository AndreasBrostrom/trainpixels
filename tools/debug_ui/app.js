/* TrainPixels debug UI
 *
 * Live:      polls /api/state from a main.py started with --debug-ui (hardware or dummy LEDs).
 * Simulated: runs the same track/util logic as src/main.py in the browser.
 */
"use strict";

const CW = 24;          // px per plan column
const CH = 22;          // px per plan row
const PAD = 26;
const SVGNS = "http://www.w3.org/2000/svg";
const SPEEDS = [0.25, 0.5, 1, 2, 5, 10, 20];

const app = {
  layout: null,
  data: null,            // config + tracks + utils
  mode: null,            // "live" | "sim"
  track: [],             // current RGB per track LED
  util: [],
  els: { track: [], util: [], strip: { track: [], util: [] } },
  highlight: null,       // {track:Set, util:Set}
  pinned: null,
  raw: false,
  live: { timer: null, ok: false, lastError: null },
  sim: null,
};

const $ = (id) => document.getElementById(id);
const svgEl = (tag, attrs = {}, parent) => {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (parent) parent.appendChild(el);
  return el;
};
const px = (x) => PAD + x * CW;
const py = (y) => PAD + y * CH;

function log(msg) {
  const el = $("log");
  const t = new Date().toLocaleTimeString();
  el.textContent += `${t}  ${msg}\n`;
  const lines = el.textContent.split("\n");
  if (lines.length > 300) el.textContent = lines.slice(-300).join("\n");
  el.scrollTop = el.scrollHeight;
}

function setStatus(kind, text) {
  $("status").className = `status ${kind}`;
  $("status-text").textContent = text;
}

/* ---------- colours ---------- */
function cssColor(rgb) {
  if (!rgb || (rgb[0] | rgb[1] | rgb[2]) === 0) return null;
  let [r, g, b] = rgb;
  if (!app.raw) {
    const k = 255 / Math.max(r, g, b);
    r *= k; g *= k; b *= k;
  }
  return `rgb(${r | 0},${g | 0},${b | 0})`;
}
function textOn(rgb) {
  const c = cssColor(rgb);
  if (!c) return "";
  const [r, g, b] = c.match(/\d+/g).map(Number);
  return (r * 0.3 + g * 0.6 + b * 0.1) > 140 ? "#000" : "#fff";
}

/* ---------- build the map ---------- */
function nearestRailAngle(x, y) {
  let best = { d: Infinity, a: 0 };
  for (const r of app.layout.rails) {
    if (r.thin) continue;
    const dx = r.x2 - r.x1, dy = r.y2 - r.y1;
    const len2 = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((x - r.x1) * dx + (y - r.y1) * dy) / len2));
    const ex = (r.x1 + t * dx - x) * CW, ey = (r.y1 + t * dy - y) * CH;
    const d = ex * ex + ey * ey;
    if (d < best.d) best = { d, a: Math.atan2(dy * CH, dx * CW) * 180 / Math.PI };
  }
  return best.d < 14 * 14 ? best.a : 0;
}

function buildMap() {
  const L = app.layout;
  const svg = $("map");
  svg.innerHTML = "";
  const W = PAD * 2 + (L.grid.width + 1) * CW;
  const H = PAD * 2 + (L.grid.height + 1) * CH;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  const defs = svgEl("defs", {}, svg);
  const f = svgEl("filter", { id: "glow", x: "-80%", y: "-80%", width: "260%", height: "260%" }, defs);
  svgEl("feGaussianBlur", { stdDeviation: "2.2", result: "b" }, f);
  const m = svgEl("feMerge", {}, f);
  svgEl("feMergeNode", { in: "b" }, m);
  svgEl("feMergeNode", { in: "SourceGraphic" }, m);

  const grid = svgEl("g", { class: "grid" }, svg);
  for (let x = 1; x <= L.grid.width; x++) {
    svgEl("line", { x1: px(x), y1: py(0.5), x2: px(x), y2: py(L.grid.height + 0.5) }, grid);
    const t = svgEl("text", { x: px(x), y: py(0), "text-anchor": "middle" }, grid); t.textContent = x;
  }
  for (let y = 1; y <= L.grid.height; y++) {
    svgEl("line", { x1: px(0.5), y1: py(y), x2: px(L.grid.width + 0.5), y2: py(y) }, grid);
    const t = svgEl("text", { x: px(0), y: py(y) + 3, "text-anchor": "middle" }, grid); t.textContent = y;
  }

  const rails = svgEl("g", {}, svg);
  for (const r of L.rails) {
    svgEl("line", { class: "rail" + (r.thin ? " thin" : ""), x1: px(r.x1), y1: py(r.y1), x2: px(r.x2), y2: py(r.y2) }, rails);
  }
  for (const fx of L.fixtures) {
    if (fx.kind === "status") svgEl("circle", { class: "status-lamp", cx: px(fx.x), cy: py(fx.y), r: 5 }, rails);
    else svgEl("rect", { class: "buffer", x: px(fx.x) - 2, y: py(fx.y) - (fx.h * CH) / 2, width: 4, height: fx.h * CH, rx: 1 }, rails);
  }
  const signs = svgEl("g", {}, svg);
  for (const c of L.cell_labels) {
    const t = svgEl("text", { class: "sign", x: px(c.x), y: py(c.y) + 4, "text-anchor": "middle" }, signs);
    t.textContent = c.text;
  }
  for (const s of L.texts) {
    const t = svgEl("text", { class: "station", x: px(s.x), y: py(s.y) + 5, "text-anchor": "middle" }, signs);
    t.textContent = s.text;
  }

  const ledLayer = svgEl("g", {}, svg);
  const numLayer = svgEl("g", {}, svg);
  app.els.track = []; app.els.util = [];
  for (const led of L.track_leds) {
    const a = nearestRailAngle(led.x, led.y);
    const g = svgEl("g", { transform: `translate(${px(led.x)},${py(led.y)}) rotate(${a})` }, ledLayer);
    const el = svgEl("rect", { class: "led track off", x: -9, y: -4, width: 18, height: 8, rx: 2 }, g);
    bindLed(el, "track", led.index);
    (app.els.track[led.index] ||= []).push({ el, x: led.x, y: led.y });
    const t = svgEl("text", { class: "led-num track", x: px(led.x), y: py(led.y) - 7, "text-anchor": "middle" }, numLayer);
    t.textContent = led.index;
  }
  for (const led of L.util_leds) {
    const el = svgEl("circle", { class: "led util off", cx: px(led.x), cy: py(led.y), r: 5.5 }, ledLayer);
    bindLed(el, "util", led.index);
    (app.els.util[led.index] ||= []).push({ el, x: led.x, y: led.y });
    const t = svgEl("text", { class: "led-num util", x: px(led.x) + 7, y: py(led.y) - 5 }, numLayer);
    t.textContent = led.index;
  }
  app.hlLayer = svgEl("g", {}, svg);
}

function stringLength(kind) {
  const cfg = app.data?.config || {};
  const fromCfg = kind === "track" ? cfg.TRACK_PIXEL_LENGTH : cfg.UTIL_PIXEL_LENGTH;
  const fromLayout = Math.max(-1, ...app.layout[kind + "_leds"].map((l) => l.index)) + 1;
  return fromCfg || fromLayout;
}

function buildStrips() {
  for (const kind of ["track", "util"]) {
    const n = stringLength(kind);
    const box = $("strip-" + kind);
    box.innerHTML = "";
    app.els.strip[kind] = [];
    for (let i = 0; i < n; i++) {
      const d = document.createElement("div");
      d.className = "px" + (app.els[kind][i] ? "" : " missing");
      d.textContent = i;
      bindLed(d, kind, i);
      box.appendChild(d);
      app.els.strip[kind].push(d);
    }
    const placed = app.layout[kind + "_leds"].length;
    $(kind + "-count").textContent = `${n} LEDs · ${placed} placed on plan`;
    if (app[kind].length !== n) app[kind] = Array.from({ length: n }, () => [0, 0, 0]);
  }
}

/* ---------- rendering state ---------- */
function render() {
  for (const kind of ["track", "util"]) {
    const vals = app[kind];
    vals.forEach((rgb, i) => {
      const c = cssColor(rgb);
      for (const { el } of app.els[kind][i] || []) {
        el.classList.toggle("off", !c);
        el.classList.toggle("lit", !!c);
        el.style.fill = c || "";
      }
      const s = app.els.strip[kind][i];
      if (s) {
        s.classList.toggle("lit", !!c);
        s.style.background = c || "";
        s.style.color = c ? textOn(rgb) : "";
      }
    });
  }
}

/* ---------- highlight & selection ---------- */
function setHighlight(h) {
  app.highlight = h;
  app.hlLayer.innerHTML = "";
  for (const kind of ["track", "util"]) {
    app.els.strip[kind].forEach((d, i) => d.classList.toggle("hl", !!h?.[kind]?.has(i)));
    if (!h?.[kind]) continue;
    for (const i of h[kind]) {
      for (const p of app.els[kind][i] || []) {
        svgEl("circle", { class: "hl-ring", cx: px(p.x), cy: py(p.y), r: kind === "track" ? 12 : 9 }, app.hlLayer);
      }
    }
  }
}

function usages(kind, index) {
  const out = [];
  for (const s of app.layout.schemes) if (s.string === kind && s.leds.includes(index)) out.push(`Schema ${s.id} (${s.name})`);
  for (const t of app.data?.tracks || []) {
    if (kind === "track" && trackPositions(t).includes(index)) out.push(`Track ${t.id}`);
  }
  if (kind === "util") {
    for (const u of app.data?.utils || []) if ((u.utils || []).some((x) => x.led === index)) out.push(`Util ${u.id}`);
    if (app.data?.config?.STATUS_UTIL_LED === index) out.push("STATUS_UTIL_LED");
  }
  return out;
}

function ledInfoHtml(kind, index) {
  const rgb = app[kind][index] || [0, 0, 0];
  const placed = (app.els[kind][index] || []).map((p) => `X ${p.x.toFixed(1)} · Y ${p.y.toFixed(1)}`);
  const use = usages(kind, index);
  return `<div class="big">${kind === "track" ? "Track" : "Util"} LED ${index}</div>
    <div>RGB ${rgb.join(", ")}${(rgb[0] | rgb[1] | rgb[2]) ? "" : " (off)"}</div>
    <div class="seq">${placed.length ? placed.join("<br>") : "Not placed on the plan"}</div>
    ${use.length ? `<div class="seq">Used by: ${use.join(", ")}</div>` : ""}`;
}

function bindLed(el, kind, index) {
  el.addEventListener("mouseenter", (e) => {
    if (!app.pinned) {
      setHighlight({ [kind]: new Set([index]) });
      $("selection").innerHTML = ledInfoHtml(kind, index);
    }
    showTip(e, ledInfoHtml(kind, index));
  });
  el.addEventListener("mousemove", moveTip);
  el.addEventListener("mouseleave", () => {
    hideTip();
    if (!app.pinned) setHighlight(null);
  });
  el.addEventListener("click", () => {
    if (app.mode === "sim" && app.sim) app.sim.toggleLed(kind, index);
    $("selection").innerHTML = ledInfoHtml(kind, index);
  });
}

function showTip(e, html) { const t = $("tooltip"); t.innerHTML = html; t.hidden = false; moveTip(e); }
function moveTip(e) { const t = $("tooltip"); t.style.left = e.clientX + 14 + "px"; t.style.top = e.clientY + 12 + "px"; }
function hideTip() { $("tooltip").hidden = true; }

function pin(item, h, html) {
  document.querySelectorAll(".list li.active").forEach((li) => li.classList.remove("active"));
  if (app.pinned === item) { app.pinned = null; setHighlight(null); return; }
  app.pinned = item;
  item.classList.add("active");
  setHighlight(h);
  $("selection").innerHTML = html;
}

/* ---------- side lists ---------- */
function trackPositions(track) {
  return (track.track_path || []).map((s) => (Array.isArray(s) ? s[0] : s)).filter((n) => n !== -1);
}
function trackUtils(track) {
  const ids = [];
  for (const s of track.track_path || []) {
    if (Array.isArray(s) && s.length > 1) ids.push(...[].concat(s[1]).filter(Boolean));
  }
  return ids;
}
function utilLeds(id) {
  const u = (app.data?.utils || []).find((x) => x.id === id);
  return u ? (u.utils || []).map((x) => x.led) : [];
}

function buildLists() {
  const tl = $("track-list");
  tl.innerHTML = "";
  const sel = $("sim-track");
  sel.length = 1;
  for (const t of app.data?.tracks || []) {
    const li = document.createElement("li");
    const pos = trackPositions(t);
    const utils = trackUtils(t);
    const missing = pos.filter((i) => !app.els.track[i]);
    li.innerHTML = `<span class="tag">track</span><span class="name">${t.name || t.id}<br><span class="meta">${t._file}${missing.length ? ` · ⚠ not on plan: ${missing.join(", ")}` : ""}</span></span><button class="run">▶</button>`;
    const h = { track: new Set(pos), util: new Set(utils.flatMap(utilLeds)) };
    const html = `<div class="big">${t.name || t.id}</div><div class="seq">${t._file} · speed ${t.speed ?? 1}</div>
      <div class="seq">Path: ${(t.track_path || []).map((s) => (Array.isArray(s) ? `${s[0]}[${[].concat(s[1] || []).join(",")}]` : s)).join(" → ")}</div>`;
    li.addEventListener("click", (e) => {
      if (e.target.classList.contains("run")) { runTrackFromList(t.id); return; }
      pin(li, h, html);
    });
    tl.appendChild(li);
    const o = document.createElement("option");
    o.value = t.id; o.textContent = t.name || t.id;
    sel.appendChild(o);
  }
  if (!app.data?.tracks?.length) tl.innerHTML = `<li class="meta">No tracks found</li>`;

  const sl = $("scheme-list");
  sl.innerHTML = "";
  for (const s of app.layout.schemes) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="tag ${s.string}">${s.id}</span><span class="name">${s.name}<br><span class="meta">${s.string} · ${s.leds.join(", ")}</span></span>`;
    const h = { [s.string]: new Set(s.leds) };
    const html = `<div class="big">Schema ${s.id}: ${s.name}</div><div class="seq">${s.string} string: ${s.leds.join(" → ")}</div>`;
    li.addEventListener("click", () => pin(li, h, html));
    sl.appendChild(li);
  }

  const w = $("warnings");
  w.innerHTML = "";
  const msgs = [...(app.layout.warnings || []).filter((m) => !m.startsWith("override"))];
  for (const kind of ["track", "util"]) {
    const missing = [];
    for (let i = 0; i < stringLength(kind); i++) if (!app.els[kind][i]) missing.push(i);
    if (missing.length) msgs.push(`${kind} LEDs not on the plan: ${missing.join(", ")}`);
  }
  for (const m of msgs) { const d = document.createElement("div"); d.textContent = m; w.appendChild(d); }
}

function runTrackFromList(id) {
  if (app.mode !== "sim") setMode("sim");
  $("sim-track").value = id;
  app.sim.start({ once: true, boot: false });
}

/* ---------- live mode ---------- */
async function pollLive() {
  try {
    const r = await fetch("api/state", { cache: "no-store" });
    if (r.status === 404) throw new Error("not-live");
    const s = await r.json();
    if (app.mode !== "live") return;
    app.track = s.track; app.util = s.util;
    if (!app.live.ok) { log(`Live: connected (${s.backend} LEDs)`); }
    app.live.ok = true; app.live.lastError = null;
    setStatus("ok", `Live · ${s.backend === "hardware" ? "hardware LEDs" : "dummy LEDs (simulated pixels)"}`);
    $("live-info").innerHTML = `<dt>Backend</dt><dd>${s.backend}</dd><dt>Uptime</dt><dd>${Math.round(s.uptime)} s</dd>
      <dt>Track lit</dt><dd>${s.track.filter((c) => c[0] | c[1] | c[2]).length} / ${s.track.length}</dd>
      <dt>Util lit</dt><dd>${s.util.filter((c) => c[0] | c[1] | c[2]).length} / ${s.util.length}</dd>`;
    render();
  } catch (e) {
    if (app.mode !== "live") return;
    const reason = e.message === "not-live"
      ? "main.py is not running with --debug-ui (this is the standalone server)"
      : "No connection to main.py";
    if (app.live.lastError !== reason) log(`Live: ${reason}`);
    app.live.ok = false; app.live.lastError = reason;
    setStatus(e.message === "not-live" ? "warn" : "bad", "Live · not connected");
    $("live-info").innerHTML = `<dt>State</dt><dd>${reason}. Use <b>Simulated</b>, or start <code>./start.sh --debug-ui</code>.</dd>`;
  }
}

/* ---------- simulation (mirrors src/main.py) ---------- */
class Simulator {
  constructor() { this.token = 0; this.running = false; }
  get cfg() { return app.data?.config || {}; }
  get speed() { return SPEEDS[+$("sim-speed").value]; }

  color(name) {
    const c = (this.cfg.COLOR_TABLE || {})[name];
    if (!c) { log(`WARNING: Color '${name}' not found in color table, using default (off)`); return [0, 0, 0]; }
    const [r, g, b, br = 1] = c;
    return [Math.trunc(r * br), Math.trunc(g * br), Math.trunc(b * br)];
  }
  set(kind, i, name) {
    if (i < 0 || i >= app[kind].length) { log(`ERROR: Setting ${kind} LED ${i}: index out of range`); return; }
    app[kind][i] = this.color(name);
  }
  sleep(sec, token) {
    return new Promise((res, rej) => setTimeout(() => (token === this.token ? res() : rej(new Error("stopped"))), (sec * 1000) / this.speed));
  }
  clear() { app.track.forEach((_, i) => (app.track[i] = [0, 0, 0])); app.util.forEach((_, i) => (app.util[i] = [0, 0, 0])); render(); }
  toggleLed(kind, i) {
    const on = (app[kind][i] || [0, 0, 0]).some(Boolean);
    app[kind][i] = on ? [0, 0, 0] : this.color("white");
    render();
  }
  runUtil(id) {
    const u = (app.data.utils || []).find((x) => x.id === id);
    if (!u) { log(`  WARNING: Utility '${id}' not found`); return; }
    log(`  Running utility: ${u.name || id} [${id}]`);
    for (const it of u.utils || []) if (it.led != null && it.color) this.set("util", it.led, it.color);
    render();
  }
  stop() {
    this.token++;
    if (this.running) log("Simulation stopped");
    this.running = false;
    updateSimButtons();
  }

  async start({ once = false, boot = $("sim-boot").checked } = {}) {
    this.stop();
    const token = ++this.token;
    this.running = true;
    updateSimButtons();
    const cfg = this.cfg;
    const tracks = app.data.tracks || [];
    try {
      if (boot) {
        this.clear();
        log("Starting TrainPixels (simulated)");
        this.set("util", cfg.STATUS_UTIL_LED, "status_indicator_yellow");
        for (let f = 0; f < 40; f++) {               // boot rainbow, like boot_startup_sequence()
          const n = app.track.length;
          for (let i = 0; i < n; i++) app.track[i] = wheel(((i * 256 / n) | 0) + f * 8 & 255).map((v) => (v * 0.2) | 0);
          render();
          await this.sleep(0.05, token);
        }
        app.track = app.track.map(() => [0, 0, 0]);
        render();
        const init = (app.data.utils || []).filter((u) => u.enabled_on_init);
        log(`Executing ${init.length} initialization utility functions...`);
        for (const u of init) this.runUtil(u.id);
        this.set("util", cfg.STATUS_UTIL_LED, "status_indicator_green");
        render();
        log("Starting main track loop");
      }
      do {
        const chosen = $("sim-track").value;
        const t = chosen ? tracks.find((x) => x.id === chosen) : tracks[Math.floor(Math.random() * tracks.length)];
        if (!t) { log("No tracks to run"); break; }
        await this.runTrack(t, token);
      } while (!once && token === this.token);
    } catch (e) {
      if (e.message !== "stopped") log(`ERROR: ${e.message}`);
      return;
    }
    if (token === this.token) { this.running = false; updateSimButtons(); }
  }

  async runTrack(t, token) {
    const mod = this.cfg.TRACK_SPEED_MODIFIER ?? 1;
    log(`Picking track: ${t.name || "Unknown"} (${t.id})`);
    log(`  Path: [${trackPositions(t).join(", ")}]`);
    for (const p of trackPositions(t)) this.set("track", p, "white");
    render();
    for (const step of t.track_path || []) {
      const pos = Array.isArray(step) ? step[0] : step;
      const utils = Array.isArray(step) && step.length > 1 ? [].concat(step[1]) : [];
      if (pos !== -1) this.set("track", pos, "red");
      for (const id of utils) if (id) this.runUtil(id);
      render();
      await this.sleep(10 * mod, token);
      if (pos !== -1) { this.set("track", pos, "off"); render(); }
    }
  }
}

function wheel(pos) {
  if (pos < 85) return [pos * 3, 255 - pos * 3, 0];
  if (pos < 170) { pos -= 85; return [255 - pos * 3, 0, pos * 3]; }
  pos -= 170; return [0, pos * 3, 255 - pos * 3];
}

function updateSimButtons() {
  $("sim-start").disabled = !!app.sim?.running;
  $("sim-stop").disabled = !app.sim?.running;
}

/* ---------- modes ---------- */
function setMode(mode) {
  if (app.mode === mode) return;
  app.mode = mode;
  for (const b of document.querySelectorAll(".modes button")) b.setAttribute("aria-selected", b.dataset.mode === mode);
  $("sim-panel").hidden = mode !== "sim";
  $("live-panel").hidden = mode !== "live";
  clearInterval(app.live.timer);
  app.sim?.stop();
  app.track = app.track.map(() => [0, 0, 0]);
  app.util = app.util.map(() => [0, 0, 0]);
  render();
  if (mode === "live") {
    app.live.ok = false; app.live.lastError = null;
    setStatus("", "Live · connecting…");
    pollLive();
    app.live.timer = setInterval(pollLive, 150);
  } else {
    setStatus("ok", "Simulated · in browser");
    log("Simulated mode");
  }
  history.replaceState(null, "", "#" + mode);
}

async function init() {
  try {
    const [layout, data] = await Promise.all([
      fetch("api/layout").then((r) => { if (!r.ok) throw new Error("layout.json missing – run build_layout.py"); return r.json(); }),
      fetch("api/data").then((r) => r.json()).catch(() => null),
    ]);
    app.layout = layout;
    app.data = data || { config: {}, tracks: [], utils: [] };
  } catch (e) {
    setStatus("bad", e.message);
    return;
  }
  app.sim = new Simulator();
  buildMap();
  buildStrips();
  buildLists();
  render();
  if (app.data.paths) log(`Data: config ${app.data.paths.config || "–"}, tracks ${app.data.paths.tracks || "–"}, utils ${app.data.paths.utils || "–"}`);

  for (const b of document.querySelectorAll(".modes button")) b.addEventListener("click", () => setMode(b.dataset.mode));
  const toggles = { "show-track": "hide-track", "show-util": "hide-util", "show-numbers": "hide-numbers", "show-grid": "hide-grid", "show-signs": "hide-signs" };
  for (const [id, cls] of Object.entries(toggles)) {
    const apply = () => document.body.classList.toggle(cls, !$(id).checked);
    $(id).addEventListener("change", apply); apply();
  }
  $("raw-brightness").addEventListener("change", (e) => { app.raw = e.target.checked; render(); });
  $("sim-start").addEventListener("click", () => app.sim.start());
  $("sim-stop").addEventListener("click", () => app.sim.stop());
  $("sim-clear").addEventListener("click", () => { app.sim.stop(); app.sim.clear(); });
  const speedOut = () => ($("sim-speed-out").textContent = SPEEDS[+$("sim-speed").value] + "×");
  $("sim-speed").addEventListener("input", speedOut); speedOut();
  updateSimButtons();

  // Start in live if main.py serves state, otherwise simulated (unless the URL asks for one).
  const wanted = location.hash.slice(1);
  if (wanted === "live" || wanted === "sim") return setMode(wanted);
  const live = await fetch("api/state", { cache: "no-store" }).then((r) => r.ok).catch(() => false);
  setMode(live ? "live" : "sim");
}

init();
