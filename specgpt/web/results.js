"use strict";
/* ================================================================ results */
const NAMES = { modified: "Changed", added: "Added", removed: "Removed", moved: "Moved", renumbered: "Renumbered", cosmetic: "Format only" };
const SIGN = { modified: "", added: "+", removed: "−", moved: "↕", renumbered: "#", cosmetic: "a" };
const words = v => v == null || v === "" ? "" : Array.isArray(v) ? v.map(words).join("\n")
  : typeof v === "object" ? Object.entries(v).map(([k, x]) => `${k}: ${words(x)}`).join(", ") : String(v);
const title = c => c.label.replace(/^(Figure|Table) in /, "") || "(no name)";
const isFig = c => c.scope === "figure" && c.fields.length;

/* "wire into CSI_RX.ICLK" -> a title, a kind and two plain values */
const pin = t => t.replace(/\.(out|in)\d*(?= \+|$)/g, "").replace(/\.(top|bottom)(\d*)$/, ", $1 pin");
function plain(f) {
  const p = plainly(f); return { ...p, t: pin(p.t), ...(/wire/.test(p.k) ? { o: pin(p.o), n: pin(p.n) } : {}) };
}
function plainly(f) {
  const c = f.column, from = v => words(v).replace(/^from /, "").replace(/^present: /, "");
  if (c.startsWith("wire into ")) return { t: c.slice(10), k: "Input wire", o: from(f.old), n: from(f.new) };
  if (c.startsWith("wire to ")) return { t: c.slice(8), k: "Output wire", o: from(f.old), n: from(f.new) };
  if (c.startsWith("text in ")) return { t: c.slice(8), k: "Text", o: words(f.old) || "(nothing)", n: words(f.new) || "(nothing)" };
  if (c.startsWith("block ")) {
    const t = c.slice(6);
    if (words(f.old).startsWith("named ")) return { t, k: "Block renamed", o: f.old.slice(6), n: f.new.slice(6) };
    return f.new === "removed" ? { t, k: "Block removed", o: from(f.old), n: "" } : { t, k: "Block added", o: "", n: words(f.new).replace(/^added: /, "") };
  }
  if (c === "labels") return { t: "Other labels", k: "Text", o: words(f.old), n: words(f.new) };
  if (c === "layout") return { t: "Layout moved", k: "Drawing", o: "", n: words(f.new) };
  if (c.startsWith("area ")) return { t: "Area " + c.slice(5), k: "Drawing", o: words(f.old), n: words(f.new) };
  return { t: c === "title" ? "Title" : c, k: "Text", o: words(f.old), n: words(f.new) };
}

async function results(P, id, want) {
  const base = `p/${P.id}/c/${id}`;
  let data;
  try { data = await api("GET", base + "/result"); } catch (e) { return openTab(P, "compare", null, e.message); }
  const { changes, marks, run, warnings } = data;
  document.title = `${run.old_label} and ${run.new_label}, ${P.name}`;
  const on = new Set(["modified", "added", "removed", "moved"]);
  const count = {}; changes.forEach(c => count[c.status] = (count[c.status] || 0) + 1);
  if (![...on].some(s => count[s])) Object.keys(count).forEach(s => on.add(s));
  let todo = false, query = "", visible = [], at = -1, viewer = null, line = -1, saving;

  const keys = i => isFig(changes[i]) ? changes[i].fields.map((_, k) => `${i}.${k}`) : [String(i)];
  const done = i => keys(i).every(k => marks[k]?.done);
  const allKeys = changes.flatMap((_, i) => keys(i));
  const text = changes.map(c => [c.label, c.sheet, ...c.fields.flatMap(f => [f.column, words(f.old), words(f.new)]), words(c.detail)].join(" ").toLowerCase());

  function save() {
    tally(); clearTimeout(saving);
    saving = setTimeout(() => { saving = null; api("PUT", base + "/marks", marks).catch(e => toast("Not saved. " + e.message)); }, 350);
  }
  window.onbeforeunload = e => { if (saving) e.preventDefault(); };
  function set(key, v) { marks[key] = { ...marks[key], ...v }; save(); }

  /* ---- header and list */
  const count2 = el("span", { class: "tally" });
  function tally() { const n = allKeys.filter(k => marks[k]?.done).length; count2.textContent = allKeys.length ? `${n} of ${allKeys.length} reviewed` : ""; }
  const list = el("nav", { class: "list", "aria-label": "Changes" }), main = el("main", { class: "work" });
  const search = el("input", { type: "search", placeholder: "Find a signal, register or word", "aria-label": "Find in changes", oninput: () => { query = search.value.trim().toLowerCase(); fill(); } });
  const chips = el("div", { class: "chips" }, Object.keys(NAMES).filter(s => count[s]).map(s => {
    const b = el("button", { class: "chip", "aria-pressed": String(on.has(s)), onclick: () => { on.has(s) ? on.delete(s) : on.add(s); b.setAttribute("aria-pressed", on.has(s)); fill(); } }, `${NAMES[s]} ${count[s].toLocaleString()}`);
    return b;
  }), changes.length ? (() => { const b = el("button", { class: "chip", "aria-pressed": "false", onclick: () => { todo = !todo; b.setAttribute("aria-pressed", todo); fill(); } }, "Hide reviewed"); return b; })() : null);
  const home = el("button", { class: "btn", onclick: async () => { await flush(); openTab(P, "compare"); } }, "All comparisons");
  const exp = el("button", { class: "btn main", onclick: async () => {
    exp.disabled = true; exp.textContent = "Exporting…";
    try {
      await flush(); const r = await fetch(`/api/${base}/export`);
      if (!r.ok) throw new Error((await r.json()).error);
      const a = el("a", { href: URL.createObjectURL(await r.blob()), download: decodeURIComponent(r.headers.get("Content-Disposition").split("''")[1]) });
      a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 9e3); toast("Excel report exported");
    } catch (e) { toast("Not exported. " + e.message); }
    exp.disabled = false; exp.textContent = "Export Excel";
  } }, "Export Excel");
  async function flush() { if (saving) { clearTimeout(saving); saving = null; await api("PUT", base + "/marks", marks).catch(e => toast("Not saved. " + e.message)); } }
  const root = el("div", { class: "results" },
    el("header", { class: "bar" }, home, el("div", { class: "names" }, el("span", { title: run.old }, `${run.old_label}, ${run.old}`), el("span", { title: run.new }, `${run.new_label}, ${run.new}`)), count2, exp),
    el("aside", { class: "side" }, el("div", { class: "tools" }, search, chips), list), main);

  /* title blocks and headers whose only news is the revision or date go last */
  const minor = changes.map(c => c.label === "Header/footer" && c.scope === "text" || isFig(c) && c.fields.every(f => /^(labels|area )/.test(f.column) && (words(f.old) + words(f.new)).length < 80) && c.fields.some(f => /\b(rev(ision)?|date|sheet|drawn|version)\b/i.test(words(f.old) + " " + words(f.new))));
  const part = c => minor[changes.indexOf(c)] ? "Revision and title blocks" : c.sheet === "Figures" ? "Diagrams" : c.sheet;
  const i0 = c => changes.indexOf(c);
  function gist(c) {
    if (isFig(c)) return [plural(c.fields.length, "change") + (!minor[i0(c)] && c.fields.length > 1 ? "" : ": ") + (!minor[i0(c)] && c.fields.length > 1 ? "" :  [...new Set(c.fields.map(f => plain(f).t))].join(", "))];
    if (c.fields.length) {
      const f = c.fields[0], more = c.fields.length > 1 ? `, and ${plural(c.fields.length - 1, "more field")}` : "";
      if (f.pieces && (c.scope === "text" || (words(f.old).length > 40 && f.pieces.some(p => p[0] === "same" && p[1].trim())))) {
        const cut = f.pieces.filter(p => p[0] === "cut").map(p => p[1].trim()).filter(Boolean), add = f.pieces.filter(p => p[0] === "new").map(p => p[1].trim()).filter(Boolean);
        return [c.scope === "text" ? null : f.column + (cut.length ? " " : ", added "), cut.length ? el("span", { class: "o" }, cut.join(" … ")) : null, cut.length && add.length ? " to " : null, add.length ? el("span", { class: "n" }, add.join(" … ")) : " removed", c.scope === "text" ? null : more];
      }
      return [f.column + " ", el("span", { class: "o" }, words(f.old) || "(empty)"), " to ", el("span", { class: "n" }, words(f.new) || "(empty)"), more];
    }
    if (c.status === "moved") return [`From ${c.old_ref} to ${c.new_ref}`];
    if (Array.isArray(c.detail)) return ["Whole table, " + plural(c.detail.length, "row")];
    if (c.scope === "column") return ["Whole column, " + plural(Object.keys(c.detail || {}).length, "value")];
    if (c.detail && c.detail.Text) return [c.detail.Text === c.label ? "Heading" : c.detail.Text];
    return [c.detail && typeof c.detail === "object" ? Object.values(c.detail).map(words).filter(v => v && v !== c.label).join(", ") : words(c.detail)];
  }
  const items = changes.map((c, i) => el("button", { class: "item", onclick: () => { pick(i); root.classList.add("detail"); } },
    el("span", { class: "sign " + c.status, title: NAMES[c.status] }),
    el("b", {}, title(c)), el("span", { class: "where" }, (c.new_ref || c.old_ref).replace("p.", "p. ")), el("span", { class: "gist" }, gist(c))));
  /* document order: text, then tables, then diagrams, each by page */
  const page = c => run.kind === "pdf" ? +((c.new_ref || c.old_ref).match(/^p\.(\d+)/)?.[1] ?? 0) : 0, first = {};
  changes.forEach(c => first[c.sheet] = Math.min(first[c.sheet] ?? 1e9, page(c) || 1e9));
  const rank = c => minor[changes.indexOf(c)] ? 3 : c.scope === "text" ? 0 : c.scope === "figure" ? 2 : 1;
  const order = changes.map((_, i) => i).sort((i, j) => { const a = changes[i], b = changes[j]; return rank(a) - rank(b) || (rank(a) === 1 ? first[a.sheet] - first[b.sheet] : 0) || (a.sheet === b.sheet ? page(a) - page(b) : 0) || i - j; });
  /* each wire or block of a drawing gets its own line */
  const subs = changes.map((c, i) => isFig(c) && !minor[i] && c.fields.length > 1 ? el("div", { class: "subs" }, c.fields.map((f, k) => { const p = plain(f); return el("button", { onclick: () => { at === i && viewer?.go ? viewer.go(k) : pick(i, k); root.classList.add("detail"); } }, el("b", {}, p.t), el("span", {}, p.k), p.o && p.n && (p.o + p.n).length < 60 ? el("small", {}, el("span", { class: "o" }, p.o), " to ", el("span", { class: "n" }, p.n)) : null); })) : null);
  const tallyOf = {}; changes.forEach((c, i) => { if (minor[i]) return; const add = k => tallyOf[k] = (tallyOf[k] || 0) + 1;
    if (isFig(c)) c.fields.forEach(f => { const p = plain(f); if (/wire/.test(p.k)) add("wire"); else if (/^Block (added|removed|renamed)/.test(p.k)) add(p.k.toLowerCase()); else if (p.k === "Text" && f.column.startsWith("text in")) add("block value"); }); else add(c.scope === "row" ? "table row" : c.scope === "text" ? "sentence" : c.scope); });
  const paint = i => { subs[i]?.childNodes.forEach((b, k) => b.classList.toggle("done", !!marks[`${i}.${k}`]?.done)); const d = done(i); items[i].classList.toggle("done", d); items[i].firstChild.textContent = d ? "✓" : SIGN[changes[i].status]; };
  function fill() {
    visible = order.filter(i => on.has(changes[i].status) && (!todo || !done(i)) && (!query || text[i].includes(query)));
    const out = [], n = {}; let last;
    visible.forEach(i => n[part(changes[i])] = (n[part(changes[i])] || 0) + 1);
    for (const i of visible) {
      const s = part(changes[i]);
      if (s !== last) { out.push(el("div", { class: "group" }, el("span", { title: s }, s), el("span", {}, n[s]))); last = s; }
      paint(i); out.push(items[i]); if (subs[i]) out.push(subs[i]);
    }
    if (!visible.length && changes.length) out.push(el("p", { class: "none" }, query ? `Nothing matches "${search.value}" with these filters.` : "Nothing to show with these filters."));
    list.replaceChildren(...out);
    if (!visible.includes(at)) visible.length ? pick(visible[0]) : (at = -1, main.replaceChildren(empty()));
  }
  function empty() { return el("p", { class: "none" }, changes.length ? "Turn on another filter to see more changes." : "No differences were found between these two files."); }

  /* ---- one change */
  function pick(i, field = -1) {
    if (at >= 0) items[at].removeAttribute("aria-current");
    at = i; line = -1; const c = changes[i];
    items[i].setAttribute("aria-current", "true"); items[i].scrollIntoView({ block: "nearest" });
    viewer?.gone(); viewer = null;
    const key = String(i), fig = isFig(c);
    const okBtn = el("button", { class: "btn", onclick: () => tick() }), flagBtn = el("button", { class: "btn", onclick: () => { set(key, { flag: !marks[key]?.flag }); state(); } });
    const area = el("textarea", { placeholder: "Note for your report", "aria-label": "Note", value: marks[key]?.note || "", oninput: () => set(key, { note: area.value }) });
    const noteBox = el("div", { class: "note", hidden: !marks[key]?.note }, area);
    function state() {
      const d = done(i); okBtn.textContent = d ? "Reviewed" : fig ? "Mark all reviewed" : "Mark reviewed"; okBtn.classList.toggle("on", d); okBtn.setAttribute("aria-pressed", d);
      const f = !!marks[key]?.flag; flagBtn.textContent = f ? "Needs follow-up" : "Flag"; flagBtn.classList.toggle("flagged", f); flagBtn.setAttribute("aria-pressed", f);
      paint(i); finds.forEach((x, k) => { const y = !!marks[`${i}.${k}`]?.done; x.classList.toggle("done", y); x.querySelector("input").checked = y; });
    }
    function tick() { const v = !done(i); keys(i).forEach(k => set(k, { done: v })); state(); }
    const finds = [];
    const refs = c.old_ref && c.new_ref ? (c.old_ref === c.new_ref ? c.new_ref : `${c.old_ref} in the old version, ${c.new_ref} in the new`) : c.new_ref ? `${c.new_ref} in the new version` : c.old_ref ? `${c.old_ref} in the old version` : "";
    const head = el("div", { class: "head" }, el("div", {}, el("button", { class: "btn plain back", onclick: () => root.classList.remove("detail") }, "Back to the list"),
      el("h2", {}, title(c)),
      el("p", {}, [NAMES[c.status], rank(c) === 1 && c.sheet !== c.label ? ` in ${c.sheet}` : "", refs ? ", " + refs.replace(/\bp\./g, "page ") : "", c.moved && c.status !== "moved" ? ", and moved" : ""])),
      el("div", { class: "act" }, el("button", { class: "btn", onclick: () => { noteBox.hidden = !noteBox.hidden; if (!noteBox.hidden) area.focus(); } }, "Note"), flagBtn, okBtn));
    const body = el("div", { class: "body" });
    const tip = c.review.replace(/\d+ areas? boxed in the picture(; )?/, "").replace(/(spelling may be off); Labels read by OCR/, "$1").replace(/; $/, "").replace(/; /g, ". ");
    main.replaceChildren(head, noteBox, ...(tip ? [el("p", { class: "hint" }, tip + ".")] : []), body);

    if (c.view) {
      const src = (s, tint) => `/api/${base}/figure/${i}/${s}${tint ? "?tint=1" : ""}`;
      const side = s => c.view[s] && { src: t => src(s, t), size: c.view.size, boxes: c.view.areas };
      viewer = new Viewer(side("old"), side("new"), c.view.old && c.view.new ? "over" : "side", true);
      const col = fig ? el("div", { class: "finds" }) : null;
      if (fig) c.fields.forEach((f, k) => {
        const p = plain(f);
        const row = el("div", { class: "find" },
          el("button", { onclick: () => go(k) }, el("span", { class: "what" }, p.k), el("b", {}, p.t),
            p.o ? el("span", { class: "v o" }, p.o) : null, p.n ? el("span", { class: "v n" }, p.n) : null),
          el("label", {}, el("input", { type: "checkbox", "aria-label": `Reviewed: ${p.k} ${p.t}`, onchange: e => { set(`${i}.${k}`, { done: e.target.checked }); state(); } })));
        finds.push(row); col.append(row);
      });
      function go(k) {
        line = k; finds.forEach((x, n) => n === k ? x.firstChild.setAttribute("aria-current", "true") : x.firstChild.removeAttribute("aria-current"));
        finds[k].scrollIntoView({ block: "nearest" }); const s = c.fields[k].spot; s && (s.old.length || s.new.length) ? viewer.focus(s) : viewer.fit(true);
      }
      viewer.go = go;
      body.append(el("div", { class: "stage" + (fig ? " with" : "") }, viewer.root, col || ""));
      viewer.ready.then(() => { if (field >= 0) go(field); });
    } else {
      const pdf = run.kind === "pdf" && (/^p\.|every/.test(c.old_ref) || /^p\.|every/.test(c.new_ref));
      body.append(el("div", { class: "diff" + (pdf ? "" : " alone") }, told(c)));
      if (pdf) {
        const stage = el("div", { class: "stage" }, el("div", { class: "look" }, el("div", { class: "wait" }, "Finding the page…"))); body.append(stage);
        api("GET", `${base}/locate/${i}`).then(w => {
          if (at !== i) return;
          const side = s => w[s] && { src: t => `/api/${base}/page/${w[s].page}/${s}${t ? "?tint=1" : ""}`, size: w[s].size, boxes: [], label: `page ${w[s].page + 1}` };
          viewer = new Viewer(side("old"), side("new"), "side", false); stage.replaceChildren(viewer.root);
          viewer.ready.then(() => viewer.focus({ old: w.old?.boxes || [], new: w.new?.boxes || [] }, true));
        }).catch(e => at === i && stage.replaceChildren(el("p", { class: "none" }, e.message)));
      }
    }
    pick.tick = tick; state();
  }

  /* one side of a change, marking only the words that differ */
  function half(f, drop) {
    const whole = words(drop === "new" ? f.old : f.new), cls = drop === "new" ? "cut" : "add";
    if (!f.pieces || !f.pieces.some(p => p[0] === "same" && p[1].trim())) return el("span", { class: cls }, whole || "(empty)");
    return f.pieces.filter(p => p[0] !== drop).map(([k, t]) => k === "same" ? t : el("span", { class: cls }, t));
  }
  function told(c) {
    if (c.fields.length === 1 && (c.scope === "text" || words(c.fields[0].old).length + words(c.fields[0].new).length > 120)) {
      const f = c.fields[0], p = f.pieces || [["cut", words(f.old)], ["new", words(f.new)]];
      const side = drop => el("p", {}, half({ ...f, pieces: p }, drop));
      return el("div", { class: "para" }, el("div", {}, el("h3", {}, c.scope === "text" ? "Old" : "Old, " + f.column), side("new")), el("div", {}, el("h3", {}, c.scope === "text" ? "New" : "New, " + f.column), side("cut")));
    }
    if (c.fields.length) return el("table", { class: "fields" }, el("tr", {}, el("th", {}, "Field"), el("th", {}, "Old"), el("th", {}, "New")),
      c.fields.map(f => el("tr", {}, el("td", {}, f.column), el("td", {}, half(f, "new")), el("td", {}, half(f, "cut")))));
    const tone = c.status === "added" ? "add" : c.status === "removed" ? "cut" : "";
    if (c.detail && c.detail.Text && Object.keys(c.detail).length === 1) return el("div", { class: "para" }, c.status === "added" ? [el("div", {}, el("h3", {}, "Old"), el("p", {}, "Not in the old version")), el("div", {}, el("h3", {}, "New"), el("p", {}, el("span", { class: "add" }, c.detail.Text)))]
      : [el("div", {}, el("h3", {}, "Old"), el("p", {}, el("span", { class: "cut" }, c.detail.Text))), el("div", {}, el("h3", {}, "New"), el("p", {}, "Not in the new version"))]);
    if (Array.isArray(c.detail)) {
      const cols = [...new Set(c.detail.flatMap(Object.keys))];
      return el("div", { class: "scroll" }, el("table", { class: "fields" }, el("tr", {}, cols.map(x => el("th", {}, x))), c.detail.slice(0, 500).map(r => el("tr", {}, cols.map(x => el("td", {}, words(r[x])))))),
        c.detail.length > 500 ? el("p", {}, `Showing 500 of ${c.detail.length} rows. The Excel report has them all.`) : null);
    }
    if (c.detail && typeof c.detail === "object") return el("table", { class: "fields" }, Object.entries(c.detail).map(([k, v]) => el("tr", {}, el("th", {}, k), el("td", {}, el("span", { class: tone }, words(v))))));
    return el("p", {}, c.status === "moved" ? "Same content in a different place." : words(c.detail));
  }

  const parts = Object.entries(tallyOf).map(([k, v]) => /^block (added|removed|renamed)$/.test(k) ? `${v} ${v > 1 ? "blocks" : "block"} ${k.slice(6)}` : plural(v, k) + (k === "wire" ? " changed" : ""));
  if (parts.length) chips.before(el("p", { class: "sum" }, parts.join(", ")));
  P.show(root); tally(); fill();
  if (want != null && changes[want]) { on.add(changes[want].status); chips.querySelectorAll(".chip").forEach((b, n) => { const s = Object.keys(NAMES).filter(s => count[s])[n]; if (s) b.setAttribute("aria-pressed", on.has(s)); }); fill(); pick(want); root.classList.add("detail"); }
  if (!changes.length) main.replaceChildren(empty());
  if (warnings.length) list.prepend(el("details", { class: "hint" }, el("summary", {}, plural(warnings.length, "thing") + " to know about these files"), warnings.map(w => el("p", {}, w))));
  document.onkeydown = e => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (/INPUT|TEXTAREA/.test(e.target.tagName) && e.target.type !== "checkbox") { if (e.key === "Escape") e.target.blur(); return; }
    const step = d => { const n = visible[visible.indexOf(at) + d]; if (n != null) pick(n); };
    const k = e.key;
    if (k === "ArrowDown" || k === "j") step(1);
    else if (k === "ArrowUp" || k === "k") step(-1);
    else if ((k === "n" || k === "p") && viewer?.go) { const m = changes[at].fields.length; viewer.go((line + (k === "n" ? 1 : -1) + m) % m); }
    else if (k === "r" && at >= 0) pick.tick();
    else if (k === "o" && viewer) viewer.flip();
    else if (k === "0" && viewer) viewer.fit(true);
    else if (k === "/") search.focus();
    else return;
    e.preventDefault();
  };
}

/* ================================================================ the light table */
class Viewer {
  /* old/new: {src(tint), size, boxes, label}. View = centre of the new sheet + zoom; the old sheet follows with an offset. */
  constructor(old, neu, mode, figure) {
    Object.assign(this, { old, neu, mode, figure, cx: 0, cy: 0, z: 1, dx: 0, dy: 0, spot: null, dead: false });
    this.both = !!(old && neu);
    this.panes = el("div", { class: "look" });
    this.modes = {}; const seg = el("div", { class: "seg", role: "group", "aria-label": "View" });
    for (const [m, t] of [["over", "Overlay"], ["side", "Side by side"]]) seg.append(this.modes[m] = el("button", { onclick: () => this.setMode(m), title: "O switches the view" }, t));
    const b = (t, label, f) => el("button", { class: "btn square", title: label, "aria-label": label, onclick: f }, t);
    this.key = el("div", { class: "key" }, [["var(--old)", "Only in old"], ["var(--new)", "Only in new"], ["var(--ink)", "Unchanged"]].map(([c, t]) => { const i = el("i"); i.style.background = c; return el("span", {}, i, t); }));
    this.ctl = el("div", { class: "controls" }, el("div", {}, this.key), this.both ? seg : null, el("div", { class: "steps" }, b("−", "Zoom out", () => this.zoom(1 / 1.5)), b("+", "Zoom in", () => this.zoom(1.5)), el("button", { class: "btn", title: "Shortcut: 0", onclick: () => this.fit(true) }, "Fit")));
    this.root = el("div", { class: "view" }, this.ctl, this.panes);
    this.watch = new ResizeObserver(() => { if (!this.sized && this.panes.clientWidth) { this.sized = true; this.build(); this.fit(); this.up(); } else if (this.sized) this.place(); });
    this.ready = new Promise(r => this.up = r); this.watch.observe(this.panes);
  }
  gone() { this.dead = true; this.watch.disconnect(); this.root.remove(); }
  setMode(m) { if (m === this.mode) return; this.mode = m; this.build(); this.spot && !this.hand ? this.focus(this.spot, this.page) : this.fit0 ? this.fit() : this.place(); }
  flip() { if (this.both) this.setMode(this.mode === "over" ? "side" : "over"); }
  build() {
    const over = this.mode === "over" && this.both; this.films = [];
    for (const m in this.modes) this.modes[m].setAttribute("aria-pressed", (m === "over") === over);
    this.key.hidden = !over;
    const film = (s, d, name) => {
      const f = el("div", { class: `film is-${name}` + (over && name === "new" ? " multiply" : "") }, el("img", { src: d.src(over), alt: name === "old" ? "Old version" : "New version", draggable: false }));
      f.style.width = d.size[0] + "px"; f.style.height = d.size[1] + "px"; f.which = name; f.size = d.size; this.films.push(f); return f;
    };
    const load = pane => {
      const w = el("div", { class: "wait" }, "Drawing…"); pane.append(w);
      Promise.all([...pane.querySelectorAll("img")].map(i => i.decode())).then(() => w.remove(), () => { w.textContent = "This picture couldn't be drawn."; });
    };
    const list = [];
    if (over) {
      const p = el("div", { class: "pane" }, film(0, this.old, "old"), film(1, this.neu, "new")); list.push(p);
    } else for (const [d, n] of [[this.old, "old"], [this.neu, "new"]]) {
      if (!d && this.figure) continue;
      const p = el("div", { class: "pane" });
      if (d) p.append(film(0, d, n), el("div", { class: "tag " + (n === "new" ? "n" : "") }, (n === "old" ? "Old" : "New") + (d.label ? ", " + d.label : "")));
      else p.append(el("div", { class: "empty" }, n === "old" ? "Not in the old version" : "Not in the new version"));
      list.push(p);
    }
    list.forEach(p => { if (p.querySelector("img")) { load(p); this.hands(p); } });
    this.panes.replaceChildren(...list); this.boxes();
  }
  boxes() {
    for (const f of this.films) {
      f.querySelectorAll(".box").forEach(b => b.remove());
      const add = (q, c) => { const b = el("div", { class: "box " + c }); Object.assign(b.style, { left: q[0] * 100 + "%", top: q[1] * 100 + "%", width: (q[2] - q[0]) * 100 + "%", height: (q[3] - q[1]) * 100 + "%" }); f.append(b); };
      const d = f.which === "old" ? this.old : this.neu;
      if (!this.spot || !this.figure) d.boxes.forEach(q => add(q, ""));
      if (this.spot) this.spot[f.which].forEach((q, n) => add(q, n && this.figure ? "from" : "now"));
    }
  }
  pane() { const p = this.panes.firstElementChild; return [p.clientWidth || 1, p.clientHeight || 1]; }
  main() { return this.neu || this.old; }
  least() { const [w, h] = this.pane(), s = this.main().size; return Math.min(w / s[0], h / s[1]) * .97; }
  place(glide) {
    if (glide && !still.matches) { this.panes.classList.add("glide"); clearTimeout(this.g); this.g = setTimeout(() => this.panes.classList.remove("glide"), 360); } else this.panes.classList.remove("glide");
    const [w, h] = this.pane();
    for (const f of this.films) {
      const o = f.which === "old" && this.neu, x = this.cx + (o ? this.dx : 0), y = this.cy + (o ? this.dy : 0);
      f.style.transform = `translate(${w / 2 - x * this.z}px, ${h / 2 - y * this.z}px) scale(${this.z})`; f.style.setProperty("--z", this.z);
    }
  }
  fit(glide) {
    if (glide) { this.spot = null; this.boxes(); }
    const s = this.main().size; this.fit0 = true; this.cx = s[0] / 2; this.cy = s[1] / 2; this.dx = this.dy = 0; this.z = this.least();
    const [w] = this.pane();                          /* tall sheet: start at the top, readable */
    if (s[1] / s[0] > 2.4) { this.z = w / s[0] * .97; this.cy = this.pane()[1] / 2 / this.z; }
    this.place(glide);
  }
  zoom(k, px, py) {
    const [w, h] = this.pane(), z = Math.min(Math.max(this.z * k, this.least() * .8), 8), x = (px ?? w / 2) - w / 2, y = (py ?? h / 2) - h / 2;
    this.cx += x / this.z - x / z; this.cy += y / this.z - y / z; this.z = z; this.fit0 = false; this.hand = true; this.place(px == null);
  }
  /* Bring a changed place to the centre of both sheets, with its source block too when that stays readable. */
  focus(spot, page) {
    this.spot = spot; this.page = page; this.hand = false; this.boxes(); this.fit0 = false;
    const px = (q, d) => [q[0] * d.size[0], q[1] * d.size[1], q[2] * d.size[0], q[3] * d.size[1]];
    const join = l => l.reduce((a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]);
    const N = this.neu ? spot.new.map(q => px(q, this.neu)) : [], O = this.old ? spot.old.map(q => px(q, this.old)) : [];
    const lead = N.length ? N : O; if (!lead.length) return this.fit();
    const mid = b => [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], [w, h] = this.pane(), s = this.main().size;
    let b = page ? join(lead) : lead[0];
    const room = (q, m) => Math.min(w / ((q[2] - q[0]) * m), h / ((q[3] - q[1]) * m));
    this.dx = this.dy = 0;
    if (N.length && O.length) { const m = mid(page ? join(N) : N[0]), o = mid(page ? join(O) : O[0]); this.dx = o[0] - m[0]; this.dy = o[1] - m[1]; }
    if (page) { this.z = Math.max(Math.min(room(b, 1.12), 1.6), this.least()); this.cx = mid(b)[0]; this.cy = mid(b)[1]; }
    else {
      const all = join([...N, ...O.map(q => [q[0] - this.dx, q[1] - this.dy, q[2] - this.dx, q[3] - this.dy])]), wide = room(all, 1.18);
      const text = 13 / 21;                             /* zoom at which 5 pt text is about 13 px tall */
      if (wide >= text * .62) b = all;
      this.z = Math.max(Math.min(room(b, b === all ? 1.18 : 3.4), 1.25), this.least()); [this.cx, this.cy] = mid(b);
    }
    this.place(true);
  }
  hands(p) {
    const at = new Map(); let gap = 0;
    p.addEventListener("wheel", e => { e.preventDefault(); const r = p.getBoundingClientRect(); this.zoom(Math.exp(-e.deltaY * (e.deltaMode ? 24 : 1) * (e.ctrlKey ? .01 : .0016)), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
    p.addEventListener("pointerdown", e => { p.setPointerCapture(e.pointerId); at.set(e.pointerId, [e.clientX, e.clientY]); p.classList.add("drag"); gap = 0; });
    p.addEventListener("pointermove", e => {
      const a = at.get(e.pointerId); if (!a) return;
      const n = [e.clientX, e.clientY];
      this.cx -= (n[0] - a[0]) / this.z / at.size; this.cy -= (n[1] - a[1]) / this.z / at.size; at.set(e.pointerId, n); this.fit0 = false; this.hand = true;
      if (at.size === 2) { const [q, t] = [...at.values()], d = Math.hypot(q[0] - t[0], q[1] - t[1]), r = p.getBoundingClientRect(); if (gap) this.zoom(d / gap, (q[0] + t[0]) / 2 - r.left, (q[1] + t[1]) / 2 - r.top); gap = d; }
      this.place();
    });
    const up = e => { at.delete(e.pointerId); gap = 0; if (!at.size) p.classList.remove("drag"); };
    p.addEventListener("pointerup", up); p.addEventListener("pointercancel", up);
    p.addEventListener("dblclick", e => { const r = p.getBoundingClientRect(); this.zoom(2, e.clientX - r.left, e.clientY - r.top); });
  }
}

