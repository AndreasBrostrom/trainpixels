/* TrainPixels debug UI
 *
 * Polls /api/state from either
 *   - the simulation server (tools/debug_ui/server.py): real engine with dummy LEDs + controls, or
 *   - a running main.py started with --debug-ui: live, read-only.
 */
"use strict";

const CW = 24;          // px per plan column
const CH = 22;          // px per plan row
const PAD = 26;
const SVGNS = "http://www.w3.org/2000/svg";
const SPEEDS = [0.5, 1, 2, 5, 10, 20, 50, 100];
const TRAIN_COLORS = ["#ff6b6b", "#4fb3ff", "#ffd54a", "#3ccf6e", "#c58cff", "#ff9f43", "#5ee6d0", "#ff7ac6"];

const app = {
  layout: null,
  net: null,            // /api/network
  state: null,          // last /api/state
  track: [], util: [],
  els: { track: [], util: [], strip: { track: [], util: [] } },
  pinned: null,         // {kind:"train"|"scheme"|"platform", id}
  hover: null,
  raw: false,
  trainColor: {},
  lastEventKey: null,
  failures: 0,
  code: "",             // typed on the keypad, not sent yet
  keyQueue: Promise.resolve(),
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
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

function setStatus(kind, text) {
  $("status").className = `status ${kind}`;
  $("status-text").textContent = text;
}

/* ---------- colours ---------- */
function cssColor(rgb) {
  if (!rgb || (rgb[0] | rgb[1] | rgb[2]) === 0) return null;
  let [r, g, b] = rgb;
  if (!app.raw) { const k = 255 / Math.max(r, g, b); r *= k; g *= k; b *= k; }
  return `rgb(${r | 0},${g | 0},${b | 0})`;
}
function textOn(rgb) {
  const c = cssColor(rgb);
  if (!c) return "";
  const [r, g, b] = c.match(/\d+/g).map(Number);
  return r * 0.3 + g * 0.6 + b * 0.1 > 140 ? "#000" : "#fff";
}
function trainColor(id) {
  if (!(id in app.trainColor)) app.trainColor[id] = TRAIN_COLORS[Object.keys(app.trainColor).length % TRAIN_COLORS.length];
  return app.trainColor[id];
}

/* ---------- geometry ---------- */
function nodePos(node) {
  if (typeof node === "number") {
    const p = app.els.track[node]?.[0];
    return p ? [p.x, p.y] : null;
  }
  return app.net?.network?.positions?.[node] || null;
}
function nearestRailAngle(x, y) {
  let best = { d: Infinity, a: 0 };
  for (const r of app.layout.rails) {
    if (r.thin) continue;
    const dx = r.x2 - r.x1, dy = r.y2 - r.y1;
    const len2 = dx * dx + dy * dy || 1;
    const t = Math.max(0, Math.min(1, ((x - r.x1) * dx + (y - r.y1) * dy) / len2));
    const ex = (r.x1 + t * dx - x) * CW, ey = (r.y1 + t * dy - y) * CH;
    const d = ex * ex + ey * ey;
    if (d < best.d) best = { d, a: (Math.atan2(dy * CH, dx * CW) * 180) / Math.PI };
  }
  return best.d < 14 * 14 ? best.a : 0;
}

/* ---------- static map ---------- */
// Drawn to look like the physical board: light grid panel, black rails with LED slots, signal
// letters and track-end markers that glow in the colour of their util LED.
function utilTarget(led) {
  const t = led.target;
  if (t?.kind === "letter") return { kind: "letter", ...app.layout.cell_labels[t.cell] };
  if (t?.kind === "fixture") return { kind: app.layout.fixtures[t.fixture].kind, ...app.layout.fixtures[t.fixture] };
  return null;
}

function buildMap() {
  const L = app.layout;
  const svg = $("map");
  svg.innerHTML = "";
  const W = PAD * 2 + (L.grid.width + 1) * CW;
  const H = PAD * 2 + (L.grid.height + 1) * CH;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  svgEl("rect", { class: "board-bg", x: 0, y: 0, width: W, height: H }, svg);
  const cells = svgEl("g", { class: "board-grid" }, svg);
  for (let x = 0.5; x <= L.grid.width + 1.5; x++) svgEl("line", { x1: px(x), y1: 0, x2: px(x), y2: H }, cells);
  for (let y = 0.5; y <= L.grid.height + 1.5; y++) svgEl("line", { x1: 0, y1: py(y), x2: W, y2: py(y) }, cells);
  const grid = svgEl("g", { class: "grid" }, svg);
  for (let x = 1; x <= L.grid.width; x++) svgEl("text", { x: px(x), y: py(0.5) - 3, "text-anchor": "middle" }, grid).textContent = x;
  for (let y = 1; y <= L.grid.height; y++) svgEl("text", { x: px(0.5) - 3, y: py(y) + 3, "text-anchor": "end" }, grid).textContent = y;

  const rails = svgEl("g", {}, svg);
  for (const r of L.rails) svgEl("line", { class: "rail" + (r.thin ? " thin" : ""), x1: px(r.x1), y1: py(r.y1), x2: px(r.x2), y2: py(r.y2) }, rails);

  const signs = svgEl("g", {}, svg);
  for (const s of L.texts) svgEl("text", { class: "station-name" + (s.major ? " major" : ""), x: px(s.x), y: py(s.y) + (s.major ? 11 : 5), "text-anchor": "middle" }, signs).textContent = s.text;

  app.routeLayer = svgEl("g", {}, svg);
  const ledLayer = svgEl("g", {}, svg);
  const numLayer = svgEl("g", {}, svg);
  app.els.track = []; app.els.util = [];
  for (const led of L.track_leds) {
    const a = nearestRailAngle(led.x, led.y);
    const g = svgEl("g", { transform: `translate(${px(led.x)},${py(led.y)}) rotate(${a})` }, ledLayer);
    svgEl("rect", { class: "hit", x: -9, y: -6, width: 18, height: 12 }, g);
    const el = svgEl("rect", { class: "led track off", x: -8, y: -3.5, width: 16, height: 7, rx: 2 }, g);
    bindHover(g, () => ({ kind: "led", string: "track", index: led.index }));
    (app.els.track[led.index] ||= []).push({ el, x: led.x, y: led.y });
    svgEl("text", { class: "led-num track", x: px(led.x), y: py(led.y) - 7, "text-anchor": "middle" }, numLayer).textContent = led.index;
  }

  // Signal letters, track-end markers and the status lamp; the ones no util LED drives stay dark.
  const owned = { letter: new Set(), fixture: new Set() };
  for (const led of L.util_leds) if (led.target) owned[led.target.kind].add(led.target.cell ?? led.target.fixture);
  const drawTarget = (t, parent) => {
    const g = svgEl("g", { transform: `translate(${px(t.x)},${py(t.y)})` }, parent);
    let el;
    if (t.kind === "letter") {
      svgEl("rect", { class: "hit", x: -CW / 2, y: -CH / 2, width: CW, height: CH }, g);
      el = svgEl("text", { class: "led util letter off", x: 0, y: 7.5, "text-anchor": "middle" }, g);
      el.textContent = t.text;
    } else if (t.kind === "status") {
      svgEl("rect", { class: "hit", x: -CW / 2, y: -CH / 2, width: CW, height: CH }, g);
      el = svgEl("circle", { class: "led util lamp off", r: 5.5 }, g);
    } else {
      svgEl("rect", { class: "hit", x: -6, y: -CH / 2, width: 12, height: CH }, g);
      el = svgEl("rect", { class: "led util marker off", x: -2.5, y: -(t.h * CH) / 2, width: 5, height: t.h * CH, rx: 1 }, g);
    }
    return { g, el };
  };
  L.cell_labels.forEach((c, i) => { if (!owned.letter.has(i)) drawTarget({ kind: "letter", ...c }, ledLayer); });
  L.fixtures.forEach((f, i) => { if (!owned.fixture.has(i)) drawTarget(f, ledLayer); });
  for (const led of L.util_leds) {
    const t = utilTarget(led) || { kind: "status", x: led.x, y: led.y };
    const { g, el } = drawTarget(t, ledLayer);
    g.classList.add("util");
    bindHover(g, () => ({ kind: "led", string: "util", index: led.index }));
    (app.els.util[led.index] ||= []).push({ el, x: t.x, y: t.y });
    svgEl("text", { class: "led-num util", x: px(t.x) + (t.kind === "letter" ? 8 : 5), y: py(t.y) - 7 }, numLayer).textContent = led.index;
  }
  app.netLayer = svgEl("g", { class: "net" }, svg);
  app.platLayer = svgEl("g", {}, svg);
  app.portalLayer = svgEl("g", {}, svg);
  app.trainLayer = svgEl("g", {}, svg);
  app.hlLayer = svgEl("g", {}, svg);
}

function buildNetworkLayers() {
  const N = app.net?.network;
  app.netLayer.innerHTML = ""; app.platLayer.innerHTML = ""; app.portalLayer.innerHTML = "";
  if (!N) return;
  for (const [a, b] of N.links || []) {
    const pa = nodePos(a), pb = nodePos(b);
    if (pa && pb) svgEl("line", { class: "net-link", x1: px(pa[0]), y1: py(pa[1]), x2: px(pb[0]), y2: py(pb[1]) }, app.netLayer);
  }
  for (const [name, p] of Object.entries(N.positions || {})) {
    if (N.portals?.[name]) continue;
    svgEl("circle", { class: "net-junction", cx: px(p[0]), cy: py(p[1]), r: 2.4 }, app.netLayer);
    svgEl("text", { class: "net-label", x: px(p[0]) + 3, y: py(p[1]) + 9 }, app.netLayer).textContent = name;
  }
  for (const [sid, st] of Object.entries(N.stations || {})) {
    for (const [pid, p] of Object.entries(st.platforms || {})) {
      const pos = nodePos(p.stop);
      if (!pos) continue;
      const g = svgEl("g", { class: "plat-tag", "data-plat": `${sid}:${pid}`, transform: `translate(${px(pos[0]) - 6},${py(pos[1]) + 6})` }, app.platLayer);
      svgEl("rect", { x: 0, y: 0, width: 12, height: 11, rx: 2 }, g);
      svgEl("text", { x: 6, y: 8.5, "text-anchor": "middle" }, g).textContent = pid;
      bindHover(g, () => ({ kind: "platform", station: sid, platform: pid }));
    }
  }
  for (const [pid, p] of Object.entries(N.portals || {})) {
    const pos = N.positions?.[pid];
    if (!pos) continue;
    const west = (p.side || "") === "west";
    const t = svgEl("text", { class: "portal", x: px(pos[0]) + (west ? -6 : 6), y: py(pos[1]) - 8, "text-anchor": west ? "end" : "start" }, app.portalLayer);
    t.textContent = west ? "◀ WEST" : "EAST ▶";
    svgEl("text", { class: "portal-count", "data-portal": pid, x: px(pos[0]) + (west ? -6 : 6), y: py(pos[1]) + 14, "text-anchor": west ? "end" : "start" }, app.portalLayer);
  }
}

function stringLength(kind) {
  const cfg = app.net?.config || {};
  const fromCfg = kind === "track" ? cfg.TRACK_PIXEL_LENGTH : cfg.UTIL_PIXEL_LENGTH;
  return fromCfg || Math.max(-1, ...app.layout[kind + "_leds"].map((l) => l.index)) + 1;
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
      bindHover(d, () => ({ kind: "led", string: kind, index: i }));
      box.appendChild(d);
      app.els.strip[kind].push(d);
    }
    $(kind + "-count").textContent = `${n} LEDs · ${app.layout[kind + "_leds"].length} placed on plan`;
  }
}

function buildSchemes() {
  const sl = $("scheme-list");
  sl.innerHTML = "";
  for (const s of app.layout.schemes) {
    const li = document.createElement("li");
    li.innerHTML = `<span class="tag ${s.string}">${esc(s.id)}</span><span class="name">${esc(s.name)}<br><span class="meta">${s.string} · ${s.leds.join(", ")}</span></span>`;
    li.addEventListener("click", () => pin({ kind: "scheme", id: s.id }));
    sl.appendChild(li);
  }
}

function buildWarnings() {
  const w = $("warnings");
  w.innerHTML = "";
  const msgs = (app.layout.warnings || []).filter((m) => !m.startsWith("override"));
  const unreachable = app.state?.engine?.unreachable || [];
  if (unreachable.length) msgs.push(`Not connected to the network: ${unreachable.join(", ")}`);
  if (app.state?.error) msgs.push(app.state.error);
  for (const m of msgs) { const d = document.createElement("div"); d.textContent = m; w.appendChild(d); }
}

/* ---------- hover / pin / highlight ---------- */
function bindHover(el, what) {
  el.addEventListener("mouseenter", (e) => { app.hover = what(); refreshSelection(); showTip(e); });
  el.addEventListener("mousemove", moveTip);
  el.addEventListener("mouseleave", () => { app.hover = null; hideTip(); refreshSelection(); });
  el.addEventListener("click", (ev) => { ev.stopPropagation(); pin(what()); });
}
function pin(item) {
  const same = app.pinned && JSON.stringify(app.pinned) === JSON.stringify(item);
  app.pinned = same ? null : item;
  refreshSelection();
  renderLists();
}
function showTip(e) { const t = $("tooltip"); t.innerHTML = infoHtml(app.hover); t.hidden = !t.innerHTML; moveTip(e); }
function moveTip(e) { const t = $("tooltip"); t.style.left = e.clientX + 14 + "px"; t.style.top = e.clientY + 12 + "px"; }
function hideTip() { $("tooltip").hidden = true; }

function trainById(id) { return app.state?.engine?.trains.find((t) => t.id === id); }
function stationName(sid) { return app.net?.network?.stations?.[sid]?.name || app.net?.network?.portals?.[sid]?.name || sid; }
function placeLabel(place, platform) { return place ? `${stationName(place)}${platform ? " " + platform : ""}` : "–"; }

function whoUses(node) {
  const eng = app.state?.engine;
  if (!eng) return {};
  const at = eng.trains.find((t) => t.state !== "offboard" && t.node === node);
  const res = eng.reserved.find(([n]) => n === node);
  return { at, reservedBy: res ? trainById(res[1]) : null };
}

function infoHtml(item) {
  if (!item) return "";
  if (item.kind === "led") {
    const vals = item.string === "track" ? app.track : app.util;
    const rgb = vals[item.index] || [0, 0, 0];
    let extra = "";
    if (item.string === "track") {
      const { at, reservedBy } = whoUses(item.index);
      if (at) extra += `<div>Train: <b>${esc(at.name)}</b> (${at.state})</div>`;
      if (reservedBy && reservedBy !== at) extra += `<div>Reserved by: <b>${esc(reservedBy.name)}</b></div>`;
      const plat = platformAt(item.index);
      if (plat) extra += `<div>Platform: ${esc(stationName(plat[0]))} ${esc(plat[1])}</div>`;
      const links = (app.net?.network?.links || []).filter(([a, b]) => a === item.index || b === item.index).map(([a, b]) => (a === item.index ? b : a));
      extra += `<div class="seq">Links: ${links.join(", ") || "none"}</div>`;
    } else if (app.net?.config?.STATUS_UTIL_LED === item.index) extra += "<div>STATUS_UTIL_LED</div>";
    return `<div class="big">${item.string === "track" ? "Track" : "Util"} LED ${item.index}</div>
      <div>RGB ${rgb.join(", ")}${(rgb[0] | rgb[1] | rgb[2]) ? "" : " (off)"}</div>${extra}`;
  }
  if (item.kind === "train") {
    const t = trainById(item.id);
    if (!t) return "";
    const leds = (t.path || []).filter((n) => typeof n === "number");
    return `<div class="big"><span class="chip" style="display:inline-block;background:${trainColor(t.id)}"></span> ${esc(t.name)}</div>
      <div>${t.state}${t.ready_in ? ` · next in ${t.ready_in}s` : ""} · speed ${t.speed} (${t.step_time}s/LED) · ${t.trips} trips</div>
      <div>At: ${typeof t.node === "number" ? "LED " + t.node : esc(t.node)} · ${esc(placeLabel(t.place, t.platform))}</div>
      ${t.dest ? `<div>To: <b>${esc(placeLabel(t.dest.place, t.dest.platform))}</b></div>` : ""}
      ${leds.length ? `<div class="seq">Route: ${(t.path || []).join(" → ")}</div>` : ""}
      <div class="seq">${esc(t.file || "")}</div>`;
  }
  if (item.kind === "platform") {
    const p = app.state?.engine?.stations?.[item.station]?.platforms?.[item.platform];
    if (!p) return "";
    const tr = p.train ? trainById(p.train) : null;
    const rb = p.reserved_by ? trainById(p.reserved_by) : null;
    return `<div class="big">${esc(stationName(item.station))} ${esc(item.platform)}</div>
      <div>Stop LED ${p.stop} · track ${p.leds.join(", ")}</div>
      <div>${tr ? `Occupied by <b>${esc(tr.name)}</b>` : rb ? `Reserved by <b>${esc(rb.name)}</b>` : "Free"}</div>`;
  }
  if (item.kind === "scheme") {
    const s = app.layout.schemes.find((x) => x.id === item.id);
    return s ? `<div class="big">Schema ${esc(s.id)}: ${esc(s.name)}</div><div class="seq">${s.string} string: ${s.leds.join(" → ")}</div>` : "";
  }
  return "";
}

function platformAt(led) {
  for (const [sid, st] of Object.entries(app.net?.network?.stations || {}))
    for (const [pid, p] of Object.entries(st.platforms || {})) if (p.stop === led) return [sid, pid];
  return null;
}

function highlightSets(item) {
  const h = { track: new Set(), util: new Set() };
  if (!item) return h;
  if (item.kind === "led") h[item.string].add(item.index);
  if (item.kind === "train") (trainById(item.id)?.path || []).forEach((n) => typeof n === "number" && h.track.add(n));
  if (item.kind === "train") { const t = trainById(item.id); if (typeof t?.node === "number") h.track.add(t.node); }
  if (item.kind === "platform") (app.net?.network?.stations?.[item.station]?.platforms?.[item.platform]?.leds || []).forEach((n) => h.track.add(n));
  if (item.kind === "scheme") { const s = app.layout.schemes.find((x) => x.id === item.id); s?.leds.forEach((n) => h[s.string].add(n)); }
  return h;
}

function refreshSelection() {
  const item = app.hover || app.pinned;
  $("selection").innerHTML = infoHtml(item) || `<p class="hint">Hover or click a LED, train or platform.</p>`;
  const h = highlightSets(item);
  app.hlLayer.innerHTML = "";
  for (const kind of ["track", "util"]) {
    app.els.strip[kind].forEach((d, i) => d.classList.toggle("hl", h[kind].has(i)));
    for (const i of h[kind]) for (const p of app.els[kind][i] || [])
      svgEl("circle", { class: "hl-ring", cx: px(p.x), cy: py(p.y), r: kind === "track" ? 12 : 9 }, app.hlLayer);
  }
}

/* ---------- dynamic rendering ---------- */
function renderLeds() {
  for (const kind of ["track", "util"]) {
    (app[kind] || []).forEach((rgb, i) => {
      const c = cssColor(rgb);
      for (const { el } of app.els[kind][i] || []) {
        el.classList.toggle("off", !c);
        el.classList.toggle("lit", !!c);
        el.style.fill = c || "";
        el.style.setProperty("--halo", c || "transparent");
      }
      const s = app.els.strip[kind][i];
      if (s) { s.classList.toggle("lit", !!c); s.style.background = c || ""; s.style.color = c ? textOn(rgb) : ""; }
    });
  }
}

function renderTrains() {
  const eng = app.state?.engine;
  app.routeLayer.innerHTML = ""; app.trainLayer.innerHTML = "";
  if (!eng) return;
  const sel = app.hover?.kind === "train" ? app.hover.id : app.pinned?.kind === "train" ? app.pinned.id : null;
  for (const t of eng.trains) {
    const color = trainColor(t.id);
    if ((t.state === "moving" || t.state === "lighting") && t.path?.length > 1) {
      const pts = t.path.map(nodePos).filter(Boolean).map(([x, y]) => `${px(x)},${py(y)}`).join(" ");
      svgEl("polyline", { class: "route-line" + (sel === t.id ? " hl" : ""), points: pts, stroke: color }, app.routeLayer);
    }
    if (t.state === "offboard") continue;
    const pos = nodePos(t.node);
    if (!pos) continue;
    const label = t.name.length > 10 ? t.name.slice(0, 9) + "…" : t.name;
    const w = label.length * 5.6 + 8;
    const g = svgEl("g", { class: "train-tag", transform: `translate(${px(pos[0]) - w / 2},${py(pos[1]) - 25})` }, app.trainLayer);
    svgEl("rect", { x: 0, y: 0, width: w, height: 12, fill: color }, g);
    svgEl("text", { x: w / 2, y: 9, "text-anchor": "middle" }, g).textContent = label;
    bindHover(g, () => ({ kind: "train", id: t.id }));
  }
  // platform tags + portal counters
  for (const g of app.platLayer.querySelectorAll(".plat-tag")) {
    const [sid, pid] = g.dataset.plat.split(":");
    const p = eng.stations?.[sid]?.platforms?.[pid];
    const who = p?.train || p?.reserved_by;
    const rect = g.querySelector("rect");
    g.classList.toggle("busy", !!who);
    rect.style.stroke = who ? trainColor(who) : "";
    rect.style.fill = p?.train ? trainColor(p.train) : "";
  }
  for (const el of app.portalLayer.querySelectorAll(".portal-count")) {
    const ids = eng.portals?.[el.dataset.portal]?.trains || [];
    el.textContent = ids.length ? ids.map((id) => trainById(id)?.name || id).join(", ") : "";
  }
}

function renderLists() {
  const eng = app.state?.engine;
  const tl = $("train-list");
  if (!eng) { tl.innerHTML = `<li class="meta">No engine running</li>`; $("station-list").innerHTML = ""; return; }
  $("train-count").textContent = `${eng.onboard} / ${eng.max_trains} on board · ${eng.trains.length} defined`;
  tl.innerHTML = "";
  for (const t of eng.trains) {
    const li = document.createElement("li");
    if (app.pinned?.kind === "train" && app.pinned.id === t.id) li.classList.add("active");
    let where;
    if (t.state === "waiting") where = `at ${placeLabel(t.place, t.platform)} · leaves in ${Math.ceil(t.ready_in)}s`;
    else if (t.state === "offboard") where = `${placeLabel(t.place)} · back in ≥${Math.ceil(t.ready_in)}s`;
    else where = `${placeLabel(t.place)} → <b>${esc(placeLabel(t.dest?.place, t.dest?.platform))}</b>`;
    li.innerHTML = `<div class="top"><span class="chip" style="background:${trainColor(t.id)}"></span>
        <span class="name">${esc(t.name)}</span><span class="meta">×${t.speed}</span><span class="state ${t.state}">${t.state}</span></div>
      <div class="where">${where}</div>`;
    li.addEventListener("mouseenter", () => { app.hover = { kind: "train", id: t.id }; refreshSelection(); });
    li.addEventListener("mouseleave", () => { app.hover = null; refreshSelection(); });
    li.addEventListener("click", () => pin({ kind: "train", id: t.id }));
    tl.appendChild(li);
  }

  const sl = $("station-list");
  sl.innerHTML = "";
  for (const [sid, st] of Object.entries(eng.stations)) {
    const plats = Object.entries(st.platforms);
    const used = plats.filter(([, p]) => p.train).length;
    const row = document.createElement("div");
    row.className = "station";
    row.innerHTML = `<span class="sname">${st.code ? `${esc(st.code)} · ` : ""}${esc(st.name)}</span><span class="cap">${used}/${plats.length}</span><span class="plats"></span>`;
    const box = row.querySelector(".plats");
    for (const [pid, p] of plats) {
      const d = document.createElement("span");
      d.className = "plat" + (p.train ? " busy" : p.reserved_by ? " reserved" : "");
      d.textContent = pid;
      if (p.train) d.style.background = trainColor(p.train);
      else if (p.reserved_by) d.style.borderColor = trainColor(p.reserved_by);
      d.title = `${st.name} ${pid} (LED ${p.stop})`;
      d.addEventListener("mouseenter", () => { app.hover = { kind: "platform", station: sid, platform: pid }; refreshSelection(); });
      d.addEventListener("mouseleave", () => { app.hover = null; refreshSelection(); });
      d.addEventListener("click", () => pin({ kind: "platform", station: sid, platform: pid }));
      box.appendChild(d);
    }
    sl.appendChild(row);
  }
  for (const [pid, p] of Object.entries(eng.portals)) {
    const row = document.createElement("div");
    row.className = "station";
    const names = p.trains.map((id) => `<span style="color:${trainColor(id)}">${esc(trainById(id)?.name || id)}</span>`).join(", ");
    row.innerHTML = `<span class="sname">${p.code ? `${esc(p.code)} · ` : ""}${esc(p.name)}</span><span class="cap">${p.trains.length}</span><span class="offboard-trains">${names || "–"}</span>`;
    sl.appendChild(row);
  }
}

function renderLog() {
  const ev = app.state?.engine?.events || [];
  const key = ev.length ? ev[ev.length - 1].join("|") + ev.length : "";
  if (key === app.lastEventKey) return;
  app.lastEventKey = key;
  const el = $("log");
  const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 4;
  el.textContent = ev.map(([t, m]) => `${fmtTime(t)}  ${m}`).join("\n");
  if (atBottom) el.scrollTop = el.scrollHeight;
}
const fmtTime = (s) => { s = Math.floor(s); return `${String(Math.floor(s / 3600)).padStart(2, "0")}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };

function renderHeader() {
  const s = app.state;
  const sim = s.mode === "simulation";
  $("mode").textContent = sim ? "Simulation · dummy LEDs" : `Live · ${s.backend === "hardware" ? "hardware LEDs" : "dummy LEDs"}`;
  $("mode").className = "badge " + (sim ? "sim" : "live");
  $("sim-panel").hidden = !s.controls;
  $("live-panel").hidden = s.controls;
  $("keypad-panel").hidden = !s.controls;
  const eng = s.engine;
  $("clock").textContent = eng ? `engine time ${fmtTime(eng.time)}${eng.paused ? " · paused" : ""}${eng.time_scale !== 1 ? ` · ${eng.time_scale}×` : ""}${eng.speed !== 1 ? ` · trains ${eng.speed * 100}%` : ""}` : "";
  if (s.controls && eng) {
    $("sim-pause").textContent = eng.paused ? "Resume" : "Pause";
    const max = $("sim-max");
    max.max = Math.max(eng.trains.length, 1);
    if (document.activeElement !== max) max.value = eng.max_trains;
    $("sim-max-out").textContent = eng.max_trains;
    const sp = $("sim-speed");
    if (document.activeElement !== sp) {
      const i = SPEEDS.indexOf(eng.time_scale);
      if (i >= 0) sp.value = i;
    }
    $("sim-speed-out").textContent = eng.time_scale + "×";
  }
  if (!s.controls) {
    $("live-info").innerHTML = `<dt>Backend</dt><dd>${esc(s.backend)}</dd><dt>UI uptime</dt><dd>${Math.round(s.uptime)} s</dd>`;
  }
}

/* ---------- polling ---------- */
async function poll() {
  try {
    const r = await fetch("api/state", { cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const s = await r.json();
    const hadError = app.state?.error;
    app.state = s;
    app.failures = 0;
    app.track = s.track; app.util = s.util;
    if (s.error !== hadError || !app.netLoaded) await loadNetwork();
    renderHeader();
    renderLeds();
    renderTrains();
    renderLists();
    renderLog();
    if (app.hover || app.pinned) refreshSelection();
    setStatus(s.error ? "bad" : "ok", s.error ? "Config error" : s.engine?.paused ? "Paused" : "Running");
  } catch (e) {
    app.failures++;
    if (app.failures > 2) setStatus("bad", "No connection to the server");
  } finally {
    setTimeout(poll, 200);
  }
}

async function loadNetwork() {
  app.net = await fetch("api/network", { cache: "no-store" }).then((r) => r.json()).catch(() => null);
  app.netLoaded = true;
  buildNetworkLayers();
  buildStrips();
  buildWarnings();
}

async function control(action, value) {
  const r = await fetch("api/control", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, value }) });
  const res = await r.json().catch(() => ({}));
  if (!r.ok || res.error) setStatus("bad", res.error || `HTTP ${r.status}`);
  if (action === "reset") { app.trainColor = {}; app.pinned = null; await loadNetwork(); }
}

/* ---------- keypad ---------- */
// Works like the real numpad: every key lights the code lamp, Enter sends the code.
function pressKey(key) {
  const button = $("keypad").querySelector(`[data-key="${key}"]`);
  button.classList.add("pressed");
  setTimeout(() => button.classList.remove("pressed"), 120);
  if (key !== "Enter") {
    app.code += key;
    sendKey("typing");
  } else if (app.code) {
    sendKey(app.code);
    app.code = "";
  }
  $("keypad-display").textContent = app.code;
}
// one after the other, so the server gets them in the order they were pressed
function sendKey(value) { app.keyQueue = app.keyQueue.then(() => control("numpad", value)).catch(() => {}); }

async function init() {
  try {
    app.layout = await fetch("api/layout").then((r) => { if (!r.ok) throw new Error("layout.json missing – run build_layout.py"); return r.json(); });
  } catch (e) { setStatus("bad", e.message); return; }
  buildMap();
  buildSchemes();

  const toggles = {
    "show-track": "hide-track", "show-util": "hide-util", "show-numbers": "hide-numbers", "show-grid": "hide-grid",
    "show-trains": "hide-trains", "show-routes": "hide-routes",
    "show-network": "hide-network-layer", "show-platforms": "hide-platforms",
  };
  for (const [id, cls] of Object.entries(toggles)) {
    const apply = () => document.body.classList.toggle(cls, !$(id).checked);
    $(id).addEventListener("change", apply); apply();
  }
  $("raw-brightness").addEventListener("change", (e) => { app.raw = e.target.checked; renderLeds(); });
  $("sim-pause").addEventListener("click", () => control(app.state?.engine?.paused ? "resume" : "pause"));
  $("sim-reset").addEventListener("click", () => control("reset"));
  $("keypad").addEventListener("mousedown", (e) => e.preventDefault());   // keep focus off the keys, so Enter is not a click
  $("keypad").addEventListener("click", (e) => { const b = e.target.closest("[data-key]"); if (b) pressKey(b.dataset.key); });
  document.addEventListener("keydown", (e) => {
    if ($("keypad-panel").hidden || e.ctrlKey || e.altKey || e.metaKey) return;
    if (!/^([0-9+*/-]|Enter)$/.test(e.key)) return;
    if (e.key === "Enter" && !app.code) return;   // Enter may be meant for a focused button
    e.preventDefault();
    if (!e.repeat) pressKey(e.key);
  });
  $("sim-speed").addEventListener("input", (e) => { $("sim-speed-out").textContent = SPEEDS[+e.target.value] + "×"; });
  $("sim-speed").addEventListener("change", (e) => control("speed", SPEEDS[+e.target.value]));
  $("sim-max").addEventListener("input", (e) => { $("sim-max-out").textContent = e.target.value; });
  $("sim-max").addEventListener("change", (e) => control("max_trains", +e.target.value));
  document.addEventListener("click", (e) => { if (e.target.closest("#map") && !e.target.closest(".led,.train-tag,.plat-tag") && app.pinned) pin(app.pinned); });
  poll();
}

init();
