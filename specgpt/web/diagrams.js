"use strict";
/* The diagram extractor's window: a page with what was found drawn on it, next to the connections and blocks. */
const ARROW = { forward: "→", "both ways": "↔", unknown: "?" };
const SVG = (tag, a) => { const e = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in a) e.setAttribute(k, a[k]); return e; };

/* One page that can be moved and zoomed. The picture is drawn again, sharp, for the part in view. */
class PageView {
  constructor(on = {}) {
    Object.assign(this, { on, z: 1, x: 0, y: 0, size: null, graph: null, nets: new Set(), blocks: new Set(), check: new Set(), shown: true, fitted: true });
    this.base = el("img", { alt: "", draggable: false }); this.sharp = el("img", { alt: "", draggable: false, class: "sharp" });
    this.svg = SVG("svg", { "aria-hidden": "true" });
    this.root = el("div", { class: "pageview", tabIndex: 0, "aria-label": "Page. Drag to move, Ctrl and wheel to zoom" }, this.base, this.sharp, this.svg);
    this.watch = new ResizeObserver(() => this.fitted ? this.fit() : this.draw()); this.watch.observe(this.root);
    this.hands();
  }
  get w() { return this.root.clientWidth || 1; } get h() { return this.root.clientHeight || 1; }
  /* src(z, clip) gives the address of the picture; clip is [x, y, w, h] in page points */
  show(size, src, graph = null, check = []) {
    Object.assign(this, { size, src, graph, check: new Set(check), nets: new Set(), blocks: new Set(), places: [], sharpAt: null, turn: (this.turn || 0) + 1 });
    const z = Math.min(2, 2600 / Math.max(...size), Math.sqrt(9e6 / (size[0] * size[1])));
    this.base.src = src(z); this.sharp.hidden = true; this.paint(); this.fit();
  }
  /* places to point at, in points; the first one decides where to look */
  spots(q) {
    this.places = q; this.paint(); if (!q.length) return;
    const join = l => [Math.min(...l.map(b => b[0])), Math.min(...l.map(b => b[1])), Math.max(...l.map(b => b[2])), Math.max(...l.map(b => b[3]))], fits = b => Math.min(this.w / (b[2] - b[0] + 80), this.h / (b[3] - b[1] + 80));
    let b = join(q); if (fits(b) < 1.1) b = q[0];
    this.z = Math.max(this.least(), Math.min(fits(b), 2.4)); this.x = (b[0] + b[2]) / 2 - this.w / this.z / 2; this.y = (b[1] + b[3]) / 2 - this.h / this.z / 2; this.fitted = false; this.draw();
  }
  mark(nets = [], blocks = [], reveal = false) {
    this.nets = new Set(nets); this.blocks = new Set(blocks); this.paint();
    if (reveal) this.reveal(); else this.draw();
  }
  toggle(on) { this.shown = on; this.svg.classList.toggle("quiet", !on); }
  reveal() {
    if (!this.graph) return;
    const q = [...this.graph.nets.filter(n => this.nets.has(n.id)).flatMap(n => n.segments), ...this.graph.blocks.filter(b => this.blocks.has(b.id)).map(b => b.bbox)];
    if (!q.length) return this.draw();
    const b = [Math.min(...q.map(s => Math.min(s[0], s[2]))), Math.min(...q.map(s => Math.min(s[1], s[3]))), Math.max(...q.map(s => Math.max(s[0], s[2]))), Math.max(...q.map(s => Math.max(s[1], s[3])))];
    const { w, h } = this, inside = this.x <= b[0] && this.y <= b[1] && b[2] <= this.x + w / this.z && b[3] <= this.y + h / this.z;
    if (!(inside && Math.max(b[2] - b[0], b[3] - b[1]) * this.z > 90)) {
      const room = Math.min(w / (b[2] - b[0] + 60), h / (b[3] - b[1] + 60));
      this.z = Math.max(this.least(), Math.min(room, Math.max(this.z, 2.2)));
      this.x = (b[0] + b[2]) / 2 - w / this.z / 2; this.y = (b[1] + b[3]) / 2 - h / this.z / 2; this.fitted = false;
    }
    this.draw();
  }
  least() { return .96 * Math.min(this.w / this.size[0], this.h / this.size[1]); }
  fit() {
    if (!this.size) return;
    this.z = this.least(); this.fitted = true;
    this.x = (this.size[0] - this.w / this.z) / 2; this.y = (this.size[1] - this.h / this.z) / 2; this.draw();
  }
  zoom(f, px = this.w / 2, py = this.h / 2) {
    if (!this.size) return;
    const z = Math.max(Math.min(this.least(), 1) * .5, Math.min(this.z * f, 12));
    this.x += px / this.z - px / z; this.y += py / this.z - py / z; this.z = z; this.fitted = false; this.draw();
  }
  pan(dx, dy) { this.x -= dx / this.z; this.y -= dy / this.z; this.fitted = false; this.draw(); }
  place(img, [x, y, w, h]) { Object.assign(img.style, { left: (x - this.x) * this.z + "px", top: (y - this.y) * this.z + "px", width: w * this.z + "px", height: h * this.z + "px" }); }
  draw() {
    if (!this.size) return;
    this.place(this.base, [0, 0, ...this.size]); if (this.sharpAt) this.place(this.sharp, this.sharpAt);
    this.svg.setAttribute("viewBox", `${this.x} ${this.y} ${this.w / this.z} ${this.h / this.z}`);
    this.on.zoom?.(this.z); clearTimeout(this.later); this.later = setTimeout(() => this.sharpen(), 140);
  }
  sharpen() {
    if (!this.root.isConnected || !this.size) return;
    const x = Math.max(0, this.x), y = Math.max(0, this.y), w = Math.min(this.size[0], this.x + this.w / this.z) - x, h = Math.min(this.size[1], this.y + this.h / this.z) - y;
    if (w <= 1 || h <= 1) return;
    const at = [x, y, w, h].map(v => Math.round(v * 100) / 100), img = new Image(), turn = this.turn, mine = this.want = {};
    img.src = this.src(Math.round(this.z * (devicePixelRatio || 1) * 1000) / 1000, at);
    img.decode().then(() => { if (turn !== this.turn || mine !== this.want) return; this.sharp.src = img.src; this.sharpAt = at; this.place(this.sharp, at); this.sharp.hidden = false; }, () => {});
  }
  paint() {
    const pointed = (this.places || []).map(([a, b, c, d]) => SVG("rect", { x: a - 3, y: b - 3, width: c - a + 6, height: d - b + 6, rx: 2, class: "spot" }));
    if (!this.graph) return this.svg.replaceChildren(...pointed);
    const out = [], any = this.nets.size || this.blocks.size;
    for (const top of [false, true]) {                   /* what is marked goes on top */
      for (const b of this.graph.blocks) if (this.blocks.has(b.id) === top && b.kind !== "table") {
        const [x0, y0, x1, y1] = b.bbox, q = b.outline || [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
        out.push(SVG("polygon", { points: q.map(p => p.join()).join(" "), class: "b" + (top ? " mark" : any ? " faded" : "") }));
      }
      for (const n of this.graph.nets) if (this.nets.has(n.id) === top && n.segments.length)
        out.push(SVG("path", { d: n.segments.map(s => `M${s[0]} ${s[1]}L${s[2]} ${s[3]}`).join(""), class: "w" + (top ? " mark" : any ? " faded" : this.check.has(n.id) ? " check" : "") }));
    }
    this.svg.replaceChildren(...out, ...pointed);
  }
  /* The wire or block at a place on the screen. A wire wins where it is closer than a few pixels. */
  under(px, py) {
    const x = this.x + px / this.z, y = this.y + py / this.z; let best = 6 / this.z, wire = null;
    for (const n of this.graph.nets) for (const [a, b, c, d] of n.segments) {
      const L = (c - a) ** 2 + (d - b) ** 2 || 1e-9, t = Math.max(0, Math.min(1, ((x - a) * (c - a) + (y - b) * (d - b)) / L)), g = Math.hypot(a + t * (c - a) - x, b + t * (d - b) - y);
      if (g < best) { best = g; wire = n.id; }
    }
    if (wire) return ["wire", wire];
    const area = b => (b.bbox[2] - b.bbox[0]) * (b.bbox[3] - b.bbox[1]);
    const hit = this.graph.blocks.filter(b => b.bbox[0] <= x && x <= b.bbox[2] && b.bbox[1] <= y && y <= b.bbox[3]).sort((a, b) => area(a) - area(b));
    return hit.length ? ["block", hit[0].id] : [null, null];
  }
  hands() {
    const p = this.root, at = new Map(); let moved = false, gap = 0;
    p.addEventListener("wheel", e => {
      e.preventDefault(); const r = p.getBoundingClientRect(), d = e.deltaY * (e.deltaMode ? 24 : 1);
      if (e.ctrlKey || e.metaKey) this.zoom(Math.exp(-d * (Math.abs(d) < 20 ? .01 : .0019)), e.clientX - r.left, e.clientY - r.top);
      else if (e.shiftKey) this.pan(-(d || e.deltaX), 0); else this.pan(-e.deltaX, -d);
    }, { passive: false });
    p.addEventListener("pointerdown", e => { p.focus({ preventScroll: true }); p.setPointerCapture(e.pointerId); at.set(e.pointerId, [e.clientX, e.clientY]); if (at.size === 1) moved = false; gap = 0; });
    p.addEventListener("pointermove", e => {
      const a = at.get(e.pointerId), r = p.getBoundingClientRect();
      if (!a) { if (this.graph && this.shown) p.style.cursor = this.under(e.clientX - r.left, e.clientY - r.top)[0] ? "pointer" : ""; return; }
      if (!moved && Math.hypot(e.clientX - a[0], e.clientY - a[1]) <= 4) return;
      moved = true; p.style.cursor = "grabbing"; this.pan((e.clientX - a[0]) / at.size, (e.clientY - a[1]) / at.size); at.set(e.pointerId, [e.clientX, e.clientY]);
      if (at.size === 2) { const [q, t] = [...at.values()], d = Math.hypot(q[0] - t[0], q[1] - t[1]); if (gap) this.zoom(d / gap, (q[0] + t[0]) / 2 - r.left, (q[1] + t[1]) / 2 - r.top); gap = d; }
    });
    p.addEventListener("pointerup", e => {
      at.delete(e.pointerId); p.style.cursor = ""; if (moved || at.size || !this.graph || !this.shown) return;
      const r = p.getBoundingClientRect(), [kind, what] = this.under(e.clientX - r.left, e.clientY - r.top);
      kind === "wire" ? this.on.wire?.(what) : kind === "block" ? this.on.block?.(what) : this.on.nothing?.();
    });
    p.addEventListener("pointercancel", e => at.delete(e.pointerId));
  }
}
const pagePicture = (P, v, n, stamp = 0) => (z, c) => `/api/p/${P.id}/v/${v}/page/${n}/picture?z=${z}` + (c ? `&x=${c[0]}&y=${c[1]}&w=${c[2]}&h=${c[3]}` : "") + (stamp ? `&t=${stamp}` : "");
/* "P93.N2+P94.N5" -> [[93, "N2"], [94, "N5"]] */
const netsOf = r => (r.net || "").split("+").filter(Boolean).map(s => { const [p, n] = s.split("."); return [+p.slice(1), n]; });

async function diagramsTab(P, where) {
  const list = P.data.versions.filter(v => v.kind === "pdf" && v.state === "done");
  const add = filePicker(f => openTab(P, "specs", null, null, f));
  if (!list.length) return P.show(el("div", { class: "blank" }, el("h1", {}, "No drawings yet"), el("p", {}, "Add a PDF or a picture of a block diagram. Its blocks and connections are then listed here."),
    el("button", { class: "btn main", onclick: () => add.click() }, "Open drawing…"), add));
  const [vid, pno] = (where || "").split("/").map(Number), V = list.find(v => v.id === vid) || list.find(v => v.id === P.lastDrawing) || list.findLast(v => v.connections) || list.at(-1);
  P.lastDrawing = V.id; document.title = `Diagrams, ${V.file_name}`;
  const count = V.page_count, first = V.read.find(r => /diagram/.test(r.holds));
  let number = pno >= 1 && pno <= count ? pno : first?.page || 1, data = { connections: [], blocks: [], pages: [] }, stamp = 0, sortBy = null, down = false, tab = 0, rowsShown = 800, active = null, busy = null, choice = "this";
  const openBlocks = new Set(); let path = null;            /* path: what "What feeds this" found */

  /* ---- top row */
  const pick = el("select", { "aria-label": "Drawing", onchange: () => openTab(P, "diagrams", pick.value) }, list.map(v => el("option", { value: v.id, selected: v.id === V.id }, `${P.spec(v.spec_id).name} ${v.label}`)));
  const pagesText = el("input", { class: "pages", placeholder: "5,17,84-86", "aria-label": "Page numbers", onfocus: () => setChoice("some"), onkeydown: e => { if (e.key === "Enter") start(); } });
  const radios = {}, radio = (v, t) => el("label", { class: "pickone" }, radios[v] = el("input", { type: "radio", name: "which", checked: v === choice, onchange: () => { choice = v; if (v === "some") pagesText.focus(); } }), t);
  function setChoice(v) { choice = v; radios[v].checked = true; }
  const goBtn = el("button", { class: "btn main", onclick: () => start() }, "Find connections"), saveBtn = el("button", { class: "btn", title: "Ctrl+S", onclick: () => save() }, "Save results");
  const status = el("span", { class: "status", role: "status" }), folderBtn = el("button", { class: "btn small", hidden: true }, "Open folder"), stopBtn = el("button", { class: "btn small", hidden: true, onclick: () => busy && api("POST", `p/${P.id}/jobs/${busy}/stop`) }, "Stop"), bar = el("progress", { hidden: true });

  /* ---- the page */
  const back = el("button", { class: "btn square", "aria-label": "Page before", onclick: () => turn(-1) }, "‹"), next = el("button", { class: "btn square", "aria-label": "Next page", onclick: () => turn(1) }, "›");
  const box = el("input", { class: "number", "aria-label": "Page", onkeydown: e => { if (e.key === "Enter") jump(); }, onblur: () => box.value = number });
  const percent = el("span", { class: "percent" }), shown = el("input", { type: "checkbox", checked: true, onchange: () => view.toggle(shown.checked) });
  const view = new PageView({ zoom: z => percent.textContent = Math.round(z * 100) + "%", wire: pickWire, block: pickBlock, nothing: clear });
  const legend = [["--block", "block"], ["--wire", "wire"], ["--check", "wire to check"], ["--marked", "selected"]].map(([c, t]) => { const i = el("i"); i.style.background = `var(${c})`; return el("span", {}, i, t); });

  /* ---- the tables */
  const find = el("input", { type: "search", placeholder: "Search signals, blocks and ports", "aria-label": "Search", oninput: () => { rowsShown = 800; fill(); } }), only = el("input", { type: "checkbox", onchange: () => fill() });
  const tabs = ["Connections", "Blocks"].map((t, n) => el("button", { role: "tab", onclick: () => { tab = n; fill(); } }, t)), table = el("div", { class: "grid" }); let split, handle; const why = el("div", { class: "why" });
  const root = el("div", { class: "diagrams" }, el("div", { class: "bar" }, el("button", { class: "btn", title: "Ctrl+O", onclick: () => add.click() }, "Open drawing…"), add, pick,
      el("span", { class: "read" }, "Read", radio("this", "this page"), radio("all", "all pages"), radio("some", "pages"), pagesText), el("span", { class: "gap" }), goBtn, saveBtn),
    split = el("div", { class: "split" }, el("section", { class: "left" }, el("div", { class: "row" }, back, box, el("span", {}, "of " + count), next, el("span", { class: "gap" }), el("label", {}, shown, "Show what was found"),
        el("button", { class: "btn square", "aria-label": "Zoom out", onclick: () => view.zoom(1 / 1.3) }, "−"), percent, el("button", { class: "btn square", "aria-label": "Zoom in", onclick: () => view.zoom(1.3) }, "+"), el("button", { class: "btn small", onclick: () => view.fit() }, "Fit")),
      view.root, el("div", { class: "row legend" }, legend, el("span", { class: "gap" }), el("span", {}, "Drag to move, Ctrl + wheel to zoom"))),
      el("section", { class: "right" }, el("div", { class: "row" }, find, el("label", {}, only, "Only those to check")), el("div", { class: "tabs", role: "tablist" }, tabs), el("div", { class: "pathbar", hidden: true }), table, why), handle = el("div", { class: "handle", role: "separator", "aria-label": "Width of the table", title: "Drag to change the width" })),
    el("div", { class: "foot" }, status, folderBtn, el("span", { class: "gap" }), stopBtn, bar));

  const pathBar = root.querySelector(".pathbar"), share = v => split.style.setProperty("--left", Math.min(Math.max(v, 28), 78) + "%"); if (+kept.get("split")) share(+kept.get("split"));
  handle.onpointerdown = e => { handle.setPointerCapture(e.pointerId); handle.onpointermove = m => { const r = split.getBoundingClientRect(), v = (m.clientX - r.left) / r.width * 100; share(v); kept.set("split", v.toFixed(1)); }; };
  handle.onpointerup = handle.onpointercancel = () => { handle.onpointermove = null; };
  /* Follow connections through the blocks. Same rule as Tools._way in chat.py: without an arrowhead, outputs are on the right side. */
  const way = e => { if (e.direction === "forward") return "from"; const a = /^\((left|right)/.exec(e.from_port || "")?.[1], b = /^\((left|right)/.exec(e.to_port || "")?.[1]; return e.direction === "unknown" && a && b ? a === b ? "none" : a === "right" ? "from" : "to" : "both"; };
  function follow(starts, up, name) {
    const node = (e, k) => e[k + "_id"] ? `${e[k + "_page"]}/${e[k + "_id"]}` : null, out = new Map(), seen = new Set(starts); let level = starts, step = 0;
    while (level.length && step < 30) { step++; const next = [];
      data.connections.forEach((e, i) => { const w = way(e); for (const [a, b] of [["from", "to"], ["to", "from"]]) { const ok = w === "both" || (up ? w === b : w === a), n = node(e, a), m = node(e, b); if (ok && n && level.includes(n)) { if (!out.has(i)) out.set(i, step); if (m && !seen.has(m)) { seen.add(m); next.push(m); } } } });
      level = next; }
    path = { rows: out, blocks: seen, up, name }; tab = 0; sortBy = null; active = null; rowsShown = 800; find.value = ""; only.checked = false; fill(); showPath();
  }
  function showPath() {
    pathBar.hidden = !path; if (!path) return; const pages = [...new Set([...path.rows.keys()].flatMap(i => netsOf(data.connections[i]).map(q => q[0])))].sort((a, b) => a - b);
    pathBar.replaceChildren(el("b", {}, path.up ? `What feeds ${path.name}` : `What ${path.name} feeds`), el("span", {}, path.rows.size ? `${plural(path.rows.size, "connection")} on page ${pages.join(", ")}` : "Nothing found in the pages that were read"), el("button", { class: "btn small", onclick: () => { path = null; showPath(); clear(); } }, "Close"));
    view.mark([...path.rows.keys()].flatMap(i => netsOf(data.connections[i])).filter(q => q[0] === number).map(q => q[1]), [...path.blocks].filter(k => +k.split("/")[0] === number).map(k => k.split("/")[1]));
  }
  const feeds = (starts, name) => starts.length ? el("div", { class: "feeds" }, el("button", { class: "btn small", onclick: () => follow(starts, true, name) }, "What feeds this"), el("button", { class: "btn small", onclick: () => follow(starts, false, name) }, "What it feeds")) : "";
  const readPages = () => new Set(data.pages.map(p => p.page)), several = () => data.pages.length > 1;
  const say = t => { status.textContent = t; folderBtn.hidden = true; };
  let asked = 0;
  async function showPage() {
    const me = ++asked, n = number;
    history.replaceState(null, "", `#p/${P.id}/diagrams/${V.id}/${n}`); box.value = n; back.disabled = n <= 1; next.disabled = n >= count;
    let i; try { i = await api("GET", `p/${P.id}/v/${V.id}/page/${n}`); } catch (e) { return say(e.message); }
    if (me !== asked) return;
    const check = data.connections.filter(e => e.status !== "ok").flatMap(netsOf).filter(q => q[0] === n).map(q => q[1]);
    view.show(i.size, pagePicture(P, V.id, n, stamp), i.graph, check); shown.disabled = !i.graph; if (path) showPath();
  }
  function turn(by) { if (number + by >= 1 && number + by <= count) { number += by; showPage(); } }
  function jump() { const n = +box.value; if (Number.isInteger(n) && n >= 1 && n <= count) { number = n; showPage(); view.root.focus(); } else { box.value = number; box.select(); } }
  async function goTo(pages) { if (pages.length && !pages.includes(number)) { number = pages[0]; await showPage(); } }

  /* ---- filling the tables, as in the diagram extractor */
  const terms = () => find.value.toLowerCase().split(/\s+/).filter(Boolean);
  const fits = (e, ...k) => (!only.checked || e.status === "review") && terms().every(w => k.map(x => e[x] ?? "").join(" ").toLowerCase().includes(w));
  const groups = () => { const g = new Map(); data.blocks.forEach(r => { const k = `${r.page}/${r.block_id}`; g.has(k) ? g.get(k).push(r) : g.set(k, [r]); }); return [...g].sort((a, b) => a[1][0].page - b[1][0].page || a[1][0].block.localeCompare(b[1][0].block)); };
  function fill() {
    const pageOf = e => e.from_page === e.to_page ? String(e.from_page) : `${e.from_page}→${e.to_page}`;
    const cols = [...(path ? [["step", "Step", e => path.rows.get(data.connections.indexOf(e))]] : [["state", "", e => e.status !== "ok" ? "Check" : "OK"]]), ...(several() ? [["page", "Page", pageOf]] : []), ["signal", "Signal", e => e.signal], ["from", "From", e => e.from_block], ["fport", "Port", e => e.from_port], ["dir", "", e => ARROW[e.direction]],
      ["to", "To", e => e.to_block], ["tport", "Port", e => e.to_port], ...(data.connections.some(e => e.width) ? [["width", "Width", e => e.width]] : [])];
    let rows = data.connections.map((e, i) => [e, i]).filter(([e]) => fits(e, "signal", "from_block", "from_port", "to_block", "to_port", "width", "check"));
    if (path) rows = rows.filter(r => path.rows.has(r[1])).sort((a, b) => path.rows.get(a[1]) - path.rows.get(b[1]));
    if (sortBy) { const f = cols.find(c => c[0] === sortBy)?.[2]; if (f) rows.sort((a, b) => String(f(a[0]) ?? "").localeCompare(String(f(b[0]) ?? ""), undefined, { numeric: true }) * (down ? -1 : 1)); }
    const bl = groups().map(([k, rs]) => { const mine = rs.filter(r => r.connected_block), hit = mine.filter(r => fits(r, "block", "port", "signal", "width", "connected_block", "connected_port", "check")); return [k, rs, mine, hit]; })
      .filter(([, rs, mine, hit]) => hit.length || !(only.checked || mine.length || !fits(rs[0], "block")));
    tabs.forEach((t, n) => { t.setAttribute("aria-selected", n === tab); t.textContent = (n ? "Blocks" : "Connections") + (data.pages.length ? ` (${n ? bl.length : rows.length})` : ""); });
    if (!data.pages.length) { table.replaceChildren(el("p", { class: "none" }, "Go to the page with the drawing, then press “Find connections”.")); return explain(); }
    if (tab === 0) {
      if (active?.wire != null) { const n = rows.findIndex(r => r[1] === active.wire); if (n >= rowsShown) rowsShown = n + 50; }
      table.replaceChildren(el("table", {}, el("thead", {}, el("tr", {}, cols.map(([k, t]) => el("th", {}, el("button", { "aria-label": "Sort by " + (t || (k === "state" ? "state" : "direction")), onclick: () => { down = sortBy === k && !down; sortBy = k; fill(); } }, t || (k === "state" ? "State" : "Way"), sortBy === k ? (down ? " ↓" : " ↑") : ""))))),
        el("tbody", {}, rows.slice(0, rowsShown).map(([e, i]) => el("tr", { class: e.status !== "ok" ? "check" : "", tabIndex: 0, "data-row": i, "aria-selected": active?.wire === i, onclick: () => wireRow(i), onkeydown: ev => keys(ev, () => wireRow(i)) }, cols.map(c => el("td", { class: "c-" + c[0] }, brk(c[2](e)))))))),
        ...(rows.length > rowsShown ? [el("button", { class: "btn small more", onclick: () => { rowsShown = 1e9; fill(); } }, `Show all ${rows.length} rows`)] : rows.length ? [] : [el("p", { class: "none" }, data.connections.length ? "Nothing matches." : "No connections found on these pages.")]));
    } else {
      const body = [];
      for (const [k, rs, mine, hit] of bl) {
        const open = openBlocks.has(k) || terms().length > 0;
        body.push(el("tr", { class: "block", tabIndex: 0, "data-row": k, "aria-expanded": open, "aria-selected": active?.block === k, onclick: () => blockRow(k), onkeydown: ev => keys(ev, () => blockRow(k)) },
          el("td", { colSpan: 2 }, el("button", { class: "fold", "aria-label": open ? "Close" : "Open", onclick: ev => { ev.stopPropagation(); open ? openBlocks.delete(k) : openBlocks.add(k); fill(); } }, open ? "▾" : "▸"), `${rs[0].block}  (${mine.length})`), el("td", {}, several() ? `p. ${rs[0].page}` : ""), el("td", { colSpan: 4 }, mine.length ? "" : "no connection found")));
        if (open) hit.forEach((r, n) => body.push(el("tr", { class: r.status !== "ok" ? "check" : "", tabIndex: 0, "data-row": `${k}/${n}`, "aria-selected": active?.block === `${k}/${n}`, onclick: () => subRow(r, `${k}/${n}`), onkeydown: ev => keys(ev, () => subRow(r, `${k}/${n}`)) },
          [r.direction, r.port, r.signal, r.connected_block + (r.connected_page !== r.page ? ` → p. ${r.connected_page}` : ""), r.connected_port, r.width].map((t, n) => el("td", { class: n ? "" : "in" }, brk(t))), el("td"))));
      }
      table.replaceChildren(el("table", {}, el("thead", {}, el("tr", {}, ["Way", "Port", "Signal", "Connected to", "Port", "Width", ""].map(t => el("th", {}, t)))), el("tbody", {}, body)), ...(bl.length ? [] : [el("p", { class: "none" }, "Nothing matches.")]));
    }
    if (!active) explain();
  }
  function keys(e, act) {
    if (e.target.tagName === "BUTTON") return;
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); act(); }
    const to = e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.key === "ArrowUp" ? e.currentTarget.previousElementSibling : null;
    if (to) { e.preventDefault(); e.stopPropagation(); const k = to.dataset.row; to.click(); table.querySelector(`[data-row="${CSS.escape(k)}"]`)?.focus(); }
  }
  /* the selected connection in words, and why it should be checked */
  function explain(e) {
    why.classList.toggle("check", !!e && e.status !== "ok"); if (!e) return why.replaceChildren(data.pages.length ? "Select a row, or click a block or wire in the drawing." : "");
    const end = k => (e[k + "_block"] !== "(external)" ? e[k + "_block"] : "the edge of the drawing") + (e[k + "_port"] ? `, port ${e[k + "_port"]}` : "");
    why.replaceChildren(el("div", {}, `${end("from")}  ${ARROW[e.direction]}  ${end("to")}`), el("div", {}, `Signal: ${e.signal || "no name printed on the wire"}` + (e.width ? `    Bus width: ${e.width}` : "")), el("div", {}, e.status !== "ok" ? `To check: ${e.check}` : "OK"), feeds([e.to_id && `${e.to_page}/${e.to_id}`].filter(Boolean), e.to_block));
  }
  function describe(k) {
    const rows = data.blocks.filter(r => `${r.page}/${r.block_id}` === k); if (!rows.length) return explain();
    const ways = rows.filter(r => r.connected_block).map(r => r.direction), bad = rows.filter(r => r.status === "review").length;
    const parts = [["in", "in"], ["out", "out"], ["in/out", "both ways"], ["unknown", "without a direction"]].filter(([w]) => ways.includes(w)).map(([w, t]) => `${ways.filter(x => x === w).length} ${t}`);
    why.classList.remove("check"); why.replaceChildren(el("div", {}, rows[0].block + (rows[0].text_inside ? `, text inside: ${rows[0].text_inside}` : "")), el("div", {}, parts.join(", ") || "No connection found"), ...(bad ? [el("div", {}, `${bad} to check`)] : []), feeds([k], rows[0].block));
  }
  const see = k => table.querySelector(`[data-row="${CSS.escape(String(k))}"]`)?.scrollIntoView({ block: "nearest" });
  const here = r => netsOf(r).filter(q => q[0] === number).map(q => q[1]);
  async function wireRow(i) {
    const e = data.connections[i]; active = { wire: i }; fill(); see(i); explain(e); await goTo(netsOf(e).map(q => q[0]));
    view.mark(here(e), ["from", "to"].filter(q => e[q + "_id"] && e[q + "_page"] === number).map(q => e[q + "_id"]), true);
  }
  const markBlock = (k, reveal) => { const b = k.split("/")[1]; view.mark(new Set(data.blocks.filter(r => r.page === number && r.block_id === b).flatMap(here)), [b], reveal); };
  async function blockRow(k) { const p = +k.split("/")[0]; active = { block: k }; openBlocks.add(k); fill(); describe(k); await goTo([p]); markBlock(k, true); }
  async function subRow(r, k) {
    active = { block: k }; fill();
    explain(data.connections.find(e => e.net === r.net && [e.from_id, e.to_id].includes(r.block_id) && [e.from_id, e.to_id].includes(r.connected_id) && (e.from_port === r.port || e.to_port === r.port)) || data.connections.find(e => e.net === r.net));
    await goTo([r.page]); view.mark(here(r), [r.block_id, ...(r.connected_id && r.connected_page === number ? [r.connected_id] : [])], true);
  }
  function pickBlock(b) { const k = `${number}/${b}`; tab = 1; openBlocks.clear(); openBlocks.add(k); active = { block: k }; fill(); describe(k); see(k); markBlock(k, false); }
  function pickWire(net) {
    const rows = data.connections.map((e, i) => i).filter(i => netsOf(data.connections[i]).some(q => q[0] === number && q[1] === net));
    if (!rows.length) { active = {}; why.classList.remove("check"); why.replaceChildren("This line does not join two ends, so it is not in the list."); return view.mark([net]); }
    tab = 0; active = { wire: rows[0] }; fill(); see(rows[0]); explain(data.connections[rows[0]]);
    view.mark([net], rows.flatMap(i => ["from", "to"].filter(q => data.connections[i][q + "_page"] === number).map(q => data.connections[i][q + "_id"])).filter(Boolean));
  }
  function clear() { view.places = []; if (path) { path = null; showPath(); } active = null; fill(); explain(); view.mark(); }

  /* ---- reading and saving */
  async function start() {
    if (busy) return;
    const pages = choice === "this" ? String(number) : choice === "all" ? "all" : pagesText.value;
    try { busy = (await api("POST", `p/${P.id}/v/${V.id}/diagrams`, { pages })).job; } catch (e) { say(e.message); if (choice === "some") pagesText.focus(); return; }
    working(true); P.poll();
  }
  function working(on) { goBtn.disabled = saveBtn.disabled = on; stopBtn.hidden = bar.hidden = !on; }
  P.onjob = j => {
    if (j.kind !== "diagrams" || j.number !== V.id) return;
    if (j.state === "queued" || j.state === "running") {
      busy = j.id; working(true); bar.max = j.total; if (j.total > 1) bar.value = j.done; else bar.removeAttribute("value");
      say(j.state === "queued" ? "Waiting for the work before this…" : j.stage === "save" ? "Joining pages and writing the result…" : `Reading page ${j.page ?? ""}${j.total > 1 ? ` (${Math.min(j.done + 1, j.total)} of ${j.total})` : ""}… ${Math.round(j.elapsed)} s`);
    } else if (busy === j.id) {
      busy = null; working(false);
      if (j.state === "stopped") return say("Stopped. Nothing was kept.");
      if (j.state === "failed") return say("The page could not be read. " + j.error);
      const r = j.result; number = readPages().has(number) || choice === "this" ? number : r.page; stamp = Date.now();
      load().then(() => say(!r.connections ? (r.holds.length ? `No connections found. This holds: ${r.holds.join(", ")}.` : "No connections found. Is this the page with the block diagram?")
        : `${plural(r.connections, "connection")}, ${plural(r.blocks, "block")}. ` + (r.check ? `${plural(r.check, "connection")} to check, shown in orange.` : "Nothing marked to check.")));
    }
  };
  async function save() {
    if (saveBtn.disabled) return; saveBtn.disabled = true;
    const pages = choice === "some" && pagesText.value.trim() ? pagesText.value.trim() : choice === "this" && readPages().has(number) ? String(number) : "all";
    try {
      const name = await download(`p/${P.id}/v/${V.id}/export?pages=${encodeURIComponent(pages)}`);
      say(`Saved ${name} (${pages === "all" ? "all pages that were read" : "page " + pages})`); folderBtn.hidden = false;
      folderBtn.onclick = () => api("POST", `p/${P.id}/open?export=${encodeURIComponent(name.replace(/\.zip$/, ""))}`).catch(e => toast(e.message));
    } catch (e) { say("Not saved. " + e.message); }
    saveBtn.disabled = false;
  }
  async function load() { data = await api("GET", `p/${P.id}/v/${V.id}/diagrams`); active = null; saveBtn.disabled = !data.pages.length; fill(); await showPage(); }
  P.show(root); await load().catch(e => say(e.message));
  if (P.point?.length) { const q = P.point; P.point = null; api("GET", `p/${P.id}/v/${V.id}/page/${number}/places?terms=${encodeURIComponent(q.join("|"))}`).then(r => view.spots(r.places), () => {}); } setChoice(count > 1 && data.pages.length ? "this" : "this");
  const bad = data.connections.filter(e => e.status !== "ok").length;
  say(data.connections.length ? `${plural(data.connections.length, "connection")} on ${plural(new Set(data.connections.map(e => e.from_page)).size, "page")}. ` + (bad ? `${bad} to check, shown in orange.` : "Nothing marked to check.") : count > 1 ? `${count} pages. Go to the page with the drawing, then press “Find connections”.` : "Press “Find connections”.");
  P.jobs.forEach(P.onjob);
  document.onkeydown = e => {
    const c = e.ctrlKey || e.metaKey, typing = /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) && !/checkbox|radio/.test(e.target.type), inTable = table.contains(e.target);
    if (c && e.key === "o") add.click(); else if (c && e.key === "s") save(); else if (c && e.key === "f") find.focus();
    else if (e.key === "Escape") { clear(); e.target.blur(); }
    else if (c || e.altKey || typing || inTable) return;
    else if (e.key === "PageDown" || e.key === "ArrowRight") turn(1); else if (e.key === "PageUp" || e.key === "ArrowLeft") turn(-1); else if (e.key === "0") view.fit(); else return;
    e.preventDefault();
  };
}
