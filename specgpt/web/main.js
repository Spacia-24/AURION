"use strict";
/* Projects, the frame around the tabs, and the Specs, Contents, Compare and Ask tabs. */
let current = null;                                       /* the open project */

async function openProject(id, tab = "overview", where = null) {
  let data; try { data = await api("GET", "p/" + id); } catch (e) { return home(e.message); }
  if (current) current.dead = true;
  const P = current = { id, data, name: data.name, jobs: data.jobs, told: new Set(data.jobs.filter(j => !/queued|running/.test(j.state)).map(j => j.id)), picked: { old: null, new: null } };
  P.spec = i => P.data.specs.find(s => s.id === i) || { name: "?" };
  P.version = i => P.data.versions.find(v => v.id === i);
  P.title = i => { const v = P.version(i); return v ? `${P.spec(v.spec_id).name} ${v.label}` : "deleted version"; };
  P.refresh = async () => { P.data = await api("GET", "p/" + id); P.name = P.data.name; P.jobs = P.data.jobs; };
  const work = el("button", { class: "work-now", hidden: true, onclick: () => openTab(P, "specs") }), body = el("div", { class: "frame-body" });
  const nav = el("nav", { "aria-label": "Project" }, Object.entries(TABS).map(([k, t]) => el("button", { "data-tab": k, title: MODULES[k]?.tag || "Where this project stands", onclick: () => openTab(P, k) }, icon(k), el("span", {}, t))));
  const strip = el("div", { class: "strip" }), help = el("button", { class: "tool", title: "What this tab does", "aria-label": "What this tab does", onclick: () => P.guide(P.tab, !strip.firstChild) }, icon("help"));
  P.guide = (k, on) => { help.hidden = !MODULES[k]; const shut = () => { kept.set("seen." + k, "1"); strip.replaceChildren(); help.setAttribute("aria-expanded", "false"); }; if (on && MODULES[k]) { strip.replaceChildren(guide(k, shut)); help.setAttribute("aria-expanded", "true"); } else if (strip.firstChild) shut(); };
  const name = el("button", { class: "project", title: "Rename the project", onclick: async () => { const r = await askFor("Rename the project", [["Name", P.name]], "Rename"); if (r && r[0]) { await api("PUT", "p/" + id, { name: r[0] }); P.name = P.data.name = name.textContent = r[0]; } } }, P.name);
  app.replaceChildren(el("div", { class: "frame" }, el("header", { class: "top" }, el("button", { class: "mark", title: "All projects", onclick: () => home() }, mark()), name, nav, el("span", { class: "gap" }), work,
    el("button", { class: "tool", title: "Find in the project (Ctrl+K)", "aria-label": "Find in the project", onclick: () => finder(P) }, icon("find")), help, themeButton()), strip, body));
  document.addEventListener("keydown", P.keys = e => { if (P.dead) return document.removeEventListener("keydown", P.keys); if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); finder(P); } });
  P.show = x => body.replaceChildren(x);
  P.setTab = t => nav.querySelectorAll("button").forEach(b => b.dataset.tab === t ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  P.poll = async () => {
    if (P.dead || P.polling) return; P.polling = true;
    try {
      for (;;) {
        P.jobs = (await api("GET", `p/${id}/jobs`)).jobs; if (P.dead) return;
        const on = P.jobs.filter(j => /queued|running/.test(j.state)), now = on.find(j => j.state === "running") || on[0];
        work.hidden = !now; if (now) work.textContent = (now.kind === "compare" ? "Comparing " : "Reading ") + now.title + (on.length > 1 ? `, ${on.length - 1} more` : "");
        const ended = P.jobs.filter(j => !/queued|running/.test(j.state) && !P.told.has(j.id));
        if (ended.length) { ended.forEach(j => P.told.add(j.id)); await P.refresh(); }
        P.jobs.forEach(j => P.onjob?.(j)); if (ended.length) P.onended?.(ended);
        if (ended.length) ended.forEach(j => { if (j.state === "done" && j.kind !== "diagrams" && !P.quiet) toast(j.kind === "load" ? `${j.title} is in the database` : `Compared: ${j.title}`); });
        if (!on.length) return;
        await new Promise(r => setTimeout(r, 450));
      }
    } catch (e) { toast(e.message); } finally { P.polling = false; }
  };
  await openTab(P, tab, where); if (P.jobs.some(j => /queued|running/.test(j.state))) P.poll();
}

function openTab(P, tab, where = null, message = null, files = null) {
  P.onjob = P.onended = null; P.quiet = false; document.onkeydown = null; P.setTab(tab === "data" ? "specs" : tab);
  if (P.tab !== tab) { P.tab = tab; P.guide(tab, !!MODULES[tab] && !kept.get("seen." + tab) && where == null); }
  history.replaceState(null, "", `#p/${P.id}/${tab}${where != null ? "/" + where : ""}`); document.title = `${TABS[tab] || "Contents"}, ${P.name}`;
  if (tab === "overview") return overviewTab(P);
  if (tab === "diagrams") return diagramsTab(P, where == null ? null : String(where));
  if (tab === "data") return dataTab(P, where);
  if (tab === "ask") return askTab(P, where);
  if (tab === "compare") { const [c, n] = String(where ?? "").split("/"); return c ? results(P, +c, n ? +n : null) : compareTab(P, message); }
  return specsTab(P, message, files);
}

/* ================================================================ specs: adding files, versions */
async function upload(P, file, { spec, name, label, compare }) {
  const q = new URLSearchParams({ file: file.name, ...(spec ? { spec } : { name }), label: label || "", compare: compare ? "1" : "" });
  return api("POST", `p/${P.id}/files?${q}`, file, true);
}
async function specsTab(P, message, files) {
  await P.refresh().catch(() => {});
  const add = filePicker(prepare), area = el("div"), list = el("div", { class: "specs" }), says = el("p", { class: "bad" }, message || "");
  const drop = el("button", { class: "drop", onclick: () => add.click() }, el("b", {}, "Add a spec"), el("span", {}, "Choose files or drop them here. PDF, Excel (.xlsx, .xlsm) or a picture of a diagram."));
  const page = el("main", { class: "pad" }, drop, add, says, area, list, el("p", { class: "soft" }, "The database and the files are in ", el("button", { class: "btn plain", onclick: () => api("POST", `p/${P.id}/open`).catch(e => toast(e.message)) }, P.data.folder), "."), keyNote(P.data.ai));
  drops(page, prepare); P.show(page); P.onjob = progress; P.onended = () => draw(); draw(); if (files?.length) prepare(files);

  /* where each file belongs is guessed from its name; the person decides */
  async function prepare(files) {
    const bad = files.find(f => !KIND(f.name)); says.textContent = "";
    if (bad) { says.textContent = `${bad.name} can't be added. Choose PDF, Excel (.xlsx, .xlsm) or picture files.`; return; }
    if (!files.length) return; files.sort(natural); const rows = [];
    for (const f of files) {
      const g = await api("GET", `p/${P.id}/guess?file=${encodeURIComponent(f.name)}`).catch(e => { says.textContent = e.message; });
      if (!g) return;
      const before = g.spec ? -1 : rows.findIndex(r => !r.g.spec && r.g.kind === g.kind && r.g.name.toLowerCase() === g.name.toLowerCase());
      const n = rows.filter(r => g.spec ? r.g.spec === g.spec : r.g.name.toLowerCase() === g.name.toLowerCase()).length; if (n && /^v\d+$/.test(g.label) && rows.some(r => r.label.value === g.label)) g.label = "v" + (+g.label.slice(1) + n);
      const same = P.data.specs.filter(s => s.kind === g.kind);
      const where = el("select", { "aria-label": "Save as", onchange: () => state() }, el("option", { value: "" }, "A new spec"), rows.map((r, i) => r.g.kind === g.kind ? el("option", { value: "row:" + i }, `Another version of the new spec in ${r.f.name}`) : null), same.map(s => el("option", { value: s.id }, `Another version of ${s.name}`)));
      where.value = g.spec ? String(g.spec) : before >= 0 ? "row:" + before : "";
      const name = el("input", { value: g.name, "aria-label": "Name of the spec" }), label = el("input", { class: "label", value: g.label, "aria-label": "Version" }), cmp = el("input", { type: "checkbox", checked: true });
      const cmpBox = el("label", {}, cmp, "Compare with the version before it");
      const state = () => { name.parentElement.hidden = where.value !== ""; cmpBox.hidden = where.value === ""; };
      rows.push({ f, g, where, name, label, cmp, state, node: el("fieldset", {}, el("legend", {}, f.name + ", " + size(f.size)), el("label", {}, "Save as", where), el("label", {}, "Name", name), el("label", {}, "Version", label), cmpBox) }); state();
    }
    const go = el("button", { class: "btn main", onclick: async () => {
      go.disabled = true; go.textContent = "Copying the files…"; const ids = [];
      try {
        for (const r of rows) { const w = r.where.value, spec = w.startsWith("row:") ? ids[+w.slice(4)] : w; ids.push((await upload(P, r.f, { spec, name: r.name.value, label: r.label.value, compare: w && r.cmp.checked })).spec); }
        area.replaceChildren();
      } catch (e) { says.textContent = e.message; go.disabled = false; go.textContent = rows.length > 1 ? "Add to the database" : "Add to the database"; rows.splice(0, ids.length).forEach(r => r.node.remove()); }
      await P.refresh(); draw(); P.poll();
    } }, "Add to the database");
    area.replaceChildren(el("section", { class: "adding" }, rows.map(r => r.node), el("div", { class: "go" }, go, el("button", { class: "btn", onclick: () => area.replaceChildren() }, "Cancel")))); area.scrollIntoView({ block: "nearest" });
  }
  function draw() {
    const D = P.data; if (P.dead) return;
    const bad = P.jobs.filter(j => j.state === "failed" && j.kind !== "diagrams");
    list.replaceChildren(...bad.map(j => el("p", { class: "failed" }, el("b", {}, j.title + " "), j.error, " ", el("button", { class: "btn plain", onclick: async e => { const p = e.target.closest("p"); await api("POST", `p/${P.id}/jobs/${j.id}/forget`).catch(() => {}); P.jobs = P.jobs.filter(x => x !== j); p.remove(); } }, "Dismiss"))),
      ...(D.specs.length ? [] : [el("p", { class: "none" }, "Nothing in this project yet. Files you add are copied, the originals are never changed.")]),
      ...D.specs.map(s => el("section", { class: "spec" }, el("h2", {}, s.name, el("button", { class: "btn plain", onclick: async () => { const v = D.versions.find(v => v.spec_id === s.id), r = await askFor("Rename the spec", [["Name", s.name]], "Rename"); if (r && r[0]) { await api("PUT", `p/${P.id}/v/${v.id}`, { spec_name: r[0] }); await P.refresh(); draw(); } } }, "Rename")),
        el("ul", {}, D.versions.filter(v => v.spec_id === s.id).map(v => versionRow(v))))));
    P.jobs.forEach(progress);
  }
  function versionRow(v) {
    const done = v.state === "done", cs = P.data.comparisons.filter(c => c.new_id === v.id && c.state === "done");
    const facts = done ? [v.kind === "pdf" ? plural(v.page_count, "page") : null, plural(v.tables, v.kind === "pdf" ? "table" : "sheet"), v.connections ? plural(v.connections, "connection") + (v.check ? `, ${v.check} to check` : "") : null].filter(Boolean).join(", ") : "";
    return el("li", { "data-v": v.id }, el("div", { class: "what" }, el("b", { class: "ver" }, v.label), el("span", {}, v.file_name), el("small", {}, facts), ...(done ? v.warnings.map(w => el("small", { class: "note-line" }, w + (/[.?]$/.test(w) ? "" : "."))) : []),
      cs.map(c => el("button", { class: "btn plain", onclick: () => openTab(P, "compare", c.id) }, `Changes since ${P.version(c.old_id)?.label}: ${Object.values(c.counts).reduce((a, b) => a + b, 0) || "none"}`))),
      el("div", { class: "prog", hidden: done }), el("div", { class: "act" }, done ? [el("button", { class: "btn small", onclick: () => openTab(P, "data", v.id) }, "Contents"), v.kind === "pdf" ? el("button", { class: "btn small", onclick: () => openTab(P, "diagrams", v.id) }, "Diagrams") : null,
        menu([["Rename", async () => { const r = await askFor("Rename the version", [["Version", v.label]], "Rename"); if (r && r[0]) { await api("PUT", `p/${P.id}/v/${v.id}`, { label: r[0] }); await P.refresh(); draw(); } }],
        ["Download the file", () => download(`p/${P.id}/v/${v.id}/file`).catch(e => toast(e.message))],
        ["Delete", async () => { if (!confirm(`Delete ${P.title(v.id)} and its comparisons from the database?\n\n${v.file_name}`)) return; try { await api("DELETE", `p/${P.id}/v/${v.id}`); await P.refresh(); draw(); toast("Version deleted"); } catch (e) { toast(e.message); } }]])] : null));
  }
  function progress(j) {
    if (j.kind !== "load" || !/queued|running/.test(j.state)) return;
    const box = list.querySelector(`[data-v="${j.number}"] .prog`); if (!box) return;
    const what = j.state === "queued" ? "Waiting" : { text: "Reading text and tables", diagrams: "Reading diagrams", save: "Writing to the database" }[j.stage] || "Starting";
    if (!box.firstChild) box.append(el("progress"), el("span"), el("button", { class: "btn small", onclick: () => api("POST", `p/${P.id}/jobs/${j.id}/stop`).then(P.poll) }, "Stop"));
    const b = box.children[0]; if (j.total > 1) { b.max = j.total; b.value = j.done; } else b.removeAttribute("value");
    box.children[1].textContent = what + (j.total > 1 ? `, ${j.done} of ${j.total}` : "") + (j.elapsed ? `, ${Math.round(j.elapsed)} s` : "");
  }
}

/* ================================================================ contents of a version */
async function dataTab(P, where) {
  const [id, at] = String(where).split("/").map(decodeURIComponent), v = P.version(+id); if (!v) return openTab(P, "specs");
  const wait = el("p", { class: "none" }, "Loading…"); P.show(wait);
  let d; try { d = await api("GET", `p/${P.id}/v/${id}/contents`); } catch (e) { wait.textContent = e.message; return; }
  const body = el("div", { class: "reading" }), side = el("nav", { class: "list" }), find = el("input", { type: "search", placeholder: "Find in this version", "aria-label": "Find in this version" });
  let on; const choose = (b, f) => { on?.removeAttribute("aria-current"); on = b; b?.setAttribute("aria-current", "true"); f(); body.scrollTop = 0; };
  const item = (t, sub, f) => { const b = el("button", { class: "plainitem", onclick: () => choose(b, f) }, el("b", {}, t), sub ? el("small", {}, sub) : null); return b; };
  const pages = v.kind === "pdf" ? d.pages : [];
  async function table(t, loc) {
    body.replaceChildren(el("h2", {}, t.name), el("p", { class: "soft" }, plural(t.row_count, "row") + (t.source === "read from picture" ? ", read from a picture" : ""))); const r = await api("GET", `p/${P.id}/v/${id}/contents?table=${t.id}`);
    const n = Math.max(500, loc ? r.rows.findIndex(x => x.loc === loc) + 50 : 0), rows = k => r.rows.slice(0, k).map(x => el("tr", { class: loc && x.loc === loc ? "cited" : "" }, el("td", { class: "soft" }, x.loc.replace("p.", "p. ")), t.columns.map(c => el("td", {}, x.cells[c] ?? ""))));
    const tb = el("tbody", {}, rows(n)); body.append(el("div", { class: "scroll" }, el("table", { class: "fields" }, el("thead", {}, el("tr", {}, el("th", {}, "Place"), t.columns.map(c => el("th", {}, c)))), tb)));
    if (r.rows.length > n) { const m = el("button", { class: "btn", onclick: () => { tb.replaceChildren(...rows(1e9)); m.remove(); } }, `Show all ${r.rows.length} rows`); body.append(m); }
    tb.querySelector(".cited")?.scrollIntoView({ block: "center" });
  }
  function text(no) {
    const t = d.texts.filter(x => x.page === no || (no == null && x.page == null)), ts = d.tables.filter(x => x.page === no && no != null);
    body.replaceChildren(el("h2", {}, no == null ? "Notes and headers" : `Page ${no}`), no != null ? el("p", {}, el("button", { class: "btn small", onclick: () => openTab(P, "diagrams", `${id}/${no}`) }, "Show the page")) : "",
      ...t.map(x => x.kind === "heading" ? el("h3", {}, x.text) : el("p", { class: x.kind === "text" ? "" : "kind" }, x.kind === "text" ? null : el("span", { class: "soft" }, x.kind + ": "), x.text)), ...ts.map(x => el("p", {}, el("button", { class: "btn small", onclick: () => table(x) }, `${x.name}, ${plural(x.row_count, "row")}`))), t.length || ts.length ? "" : el("p", { class: "soft" }, "No text on this page."));
  }
  const tables = d.tables.map(t => [t, item(t.name, [t.page ? `p. ${t.page}` : "", plural(t.row_count, "row")].filter(Boolean).join(", "), () => table(t))]);
  const texts = [...(d.texts.some(t => t.page == null) ? [[null, item("Notes and headers", "", () => text(null))]] : []), ...pages.map(p => [p.page, item(`Page ${p.page}`, p.holds, () => text(p.page))])];
  side.append(...(tables.length ? [el("div", { class: "group" }, v.kind === "pdf" ? "Tables" : "Sheets", el("span", {}, tables.length)), ...tables.map(t => t[1])] : []), ...(texts.length ? [el("div", { class: "group" }, "Text", el("span", {}, "")), ...texts.map(t => t[1])] : []));
  find.oninput = () => { clearTimeout(find.t); find.t = setTimeout(async () => {
    if (!find.value.trim()) return; const q = find.value; const r = await api("GET", `p/${P.id}/v/${id}/contents?find=${encodeURIComponent(q)}`).catch(e => ({ found: [e.message] })); if (q !== find.value) return;
    choose(null, () => body.replaceChildren(el("h2", {}, `“${q}”`), ...r.found.map(l => { const m = l.match(/^\[([^\]]+)\] (.*)$/s); return el("p", {}, m ? [cite(P, m[1], true), " ", m[2]] : l); })));
  }, 250); };
  P.show(el("div", { class: "contents" }, el("header", { class: "bar" }, el("button", { class: "btn", onclick: () => openTab(P, "specs") }, "All specs"), el("b", {}, P.title(v.id)), el("span", { class: "soft" }, v.file_name)), el("aside", { class: "side" }, el("div", { class: "tools" }, find), side), body));
  const hit = at && tables.find(([t]) => at.startsWith(t.name.replaceAll("[", "(").replaceAll("]", ")") + " "));
  if (hit) choose(hit[1], () => table(hit[0], at.slice(hit[0].name.length + 1))); else (texts.find(t => t[0] != null) || tables[0] || texts[0])?.[1].click();
}

/* ================================================================ compare: two sheets on the light table */
async function compareTab(P, message) {
  await P.refresh().catch(() => {}); const picked = P.picked, sheets = {}, picks = {}, says = el("p"), go = el("button", { class: "btn main", onclick: run }, "Compare");
  for (const s of ["old", "new"]) if (picked[s]?.version && !P.version(picked[s].version)) picked[s] = null;
  const kind = p => !p ? null : p.file ? KIND(p.file.name) : P.version(p.version).kind, swap = el("button", { class: "btn plain", onclick: () => { [picked.old, picked.new] = [picked.new, picked.old]; draw(); } }, "Swap old and new");
  const versions = P.data.versions.filter(v => v.state === "done");
  function put(files, side) {
    const bad = files.find(f => !KIND(f.name)); if (bad) { message = `${bad.name} can't be compared. Choose PDF, Excel (.xlsx, .xlsm) or picture files.`; return draw(); }
    if (files.length > 1) { files.sort(natural); picked.old = { file: files[0] }; picked.new = { file: files[1] }; }          /* both at once: v1 before v2 */
    else if (files.length) picked[side || (picked.old ? "new" : "old")] = { file: files[0] };
    message = null; draw();
  }
  function draw() {
    for (const side of ["old", "new"]) {
      const p = picked[side], v = p?.version && P.version(p.version);
      sheets[side].replaceChildren(el("b", {}, side === "old" ? "Old version" : "New version"), el("span", { class: "pick" }, p ? "Choose another file" : "Choose a file or drop it here"),
        ...(p ? [el("span", { class: "file" }, v ? P.title(v.id) : p.file.name), el("span", { class: "size" }, v ? v.file_name : size(p.file.size))] : []));
      picks[side].value = v ? v.id : "";
    }
    const both = picked.old && picked.new, mixed = both && kind(picked.old) !== kind(picked.new), same = both && picked.old.version && picked.old.version === picked.new.version;
    go.disabled = !both || mixed || same; swap.hidden = !(picked.old || picked.new); const pic = [picked.old, picked.new].some(p => kind(p) === "pdf");
    says.className = message || mixed || same ? "bad" : ""; says.textContent = message || (mixed ? "Pick two PDFs or two Excel files. A PDF can't be compared with an Excel file." : same ? "These are the same version." : pic && !P.data.tesseract ? "Tesseract isn't installed, so labels inside pictures won't be compared. Text PDFs are fine." : "");
  }
  async function run() {
    go.disabled = true; says.className = ""; says.textContent = "Copying the files…";
    try {
      const ids = {}; let spec = null;
      for (const s of ["old", "new"]) {
        const p = picked[s]; if (p.version) { ids[s] = p.version; spec = P.version(p.version).spec_id; continue; }
        const g = await api("GET", `p/${P.id}/guess?file=${encodeURIComponent(p.file.name)}`); const known = spec || (s === "old" && picked.new.version ? P.version(picked.new.version).spec_id : g.spec);
        let label = g.label; if (s === "new" && picked.old.file && label === (picked.old.label || "")) label = "v2";
        const r = await upload(P, p.file, { spec: known, name: g.name, label }); p.label = label; ids[s] = r.version; spec = r.spec; picked[s] = { version: r.version };
        await P.refresh();
      }
      const { comparison, job } = await api("POST", `p/${P.id}/compare`, ids); picked.old = picked.new = null; await P.refresh();
      job ? running(P, comparison, ids) : openTab(P, "compare", comparison);
    } catch (e) { message = e.message; await P.refresh().catch(() => {}); compareTab(P, message); }
  }
  for (const side of ["old", "new"]) {
    const input = filePicker(f => put(f, side)); sheets[side] = el("button", { class: "sheet " + side, onclick: () => input.click() }); drops(sheets[side], f => put(f, side));
    picks[side] = el("select", { "aria-label": side === "old" ? "Old version from this project" : "New version from this project", onchange: e => { picked[side] = e.target.value ? { version: +e.target.value } : null; message = null; draw(); } }, el("option", { value: "" }, versions.length ? "or a version in this project" : "no versions in this project yet"), versions.map(v => el("option", { value: v.id }, `${P.title(v.id)} (${v.file_name})`)));
    sheets[side].input = input;
  }
  const active = P.jobs.find(j => j.kind === "compare" && /queued|running/.test(j.state));
  const page = el("main", { class: "start inner" }, el("h1", {}, "Compare two versions of a spec"), el("p", { class: "lead" }, "PDF with PDF, or Excel with Excel. New files are added to the project, and the comparison is kept for your questions."),
    el("div", { class: "table" }, sheets.old, sheets.new, sheets.old.input, sheets.new.input), el("div", { class: "picks" }, picks.old, picks.new), el("div", { class: "go" }, go, swap, says),
    active ? el("p", { class: "go" }, `Comparing ${active.title}.`, el("button", { class: "btn small", onclick: () => { const c = P.data.comparisons.find(c => c.id === active.number); c && running(P, c.id, { old: c.old_id, new: c.new_id }); } }, "Show progress")) : null, recent(P));
  drops(page, f => put(f)); P.show(page); draw();
}
function recent(P) {
  const done = P.data.comparisons.filter(c => c.state === "done"); if (!done.length) return null; const list = el("ul");
  for (const r of done) {
    const total = Object.values(r.counts).reduce((a, b) => a + b, 0);
    const li = el("li", {}, el("button", { class: "open", onclick: () => openTab(P, "compare", r.id) }, el("b", {}, `${P.title(r.old_id)} and ${P.title(r.new_id)}`), el("small", {}, `C${r.id}, ${when(r.created)}`)), el("span", { class: "count" }, total ? `${r.reviewed} of ${total} reviewed` : "No differences"),
      el("button", { class: "btn plain", onclick: async () => { if (!confirm(`Delete this comparison and its notes? Both versions stay in the project.\n\n${P.title(r.old_id)}\n${P.title(r.new_id)}`)) return; try { await api("DELETE", `p/${P.id}/c/${r.id}`); li.remove(); toast("Comparison deleted"); } catch (e) { toast(e.message); } } }, "Delete"));
    list.append(li);
  }
  return el("section", { class: "recent" }, el("h2", {}, "Comparisons in this project"), list);
}
/* the two films slide together while the files are read and compared */
function running(P, cid, ids) {
  P.quiet = true; document.title = "Comparing… " + BRAND.name;
  const films = el("div", { class: "films", "aria-hidden": "true" }, el("i", { class: "a" }), el("i", { class: "b" })), h = el("h1", {}, "Reading the old version"), p = el("p", {}, " "); films.style.setProperty("--at", 0);
  const cancel = el("button", { class: "btn", onclick: async () => { for (const j of P.jobs.filter(j => /queued|running/.test(j.state) && (j.kind === "compare" && j.number === cid))) await api("POST", `p/${P.id}/jobs/${j.id}/stop`).catch(() => {}); openTab(P, "compare"); } }, "Cancel");
  P.show(el("main", { class: "running" }, films, el("div", {}, h, p), cancel)); let shown = false;
  P.onended = () => {
    if (!h.isConnected || shown) return; const me = P.jobs.find(j => j.kind === "compare" && j.number === cid);
    if (me?.state === "done") { shown = true; return openTab(P, "compare", cid); }
    const bad = P.jobs.find(j => j.state === "failed" && (j === me || j.kind === "load" && [ids.old, ids.new].includes(j.number)));
    if (bad) { shown = true; films.remove(); document.title = BRAND.name; h.textContent = "The comparison didn't finish"; p.className = "wide"; p.textContent = bad.error || "It was stopped."; cancel.replaceWith(el("button", { class: "btn main", onclick: () => openTab(P, "compare") }, "Choose files again")); }
  };
  P.onjob = j => {
    if (!h.isConnected || shown || j.state !== "running") return; const part = j.total ? j.done / j.total : 0; let name, unit = "", from, to;
    if (j.kind === "load") { const old = j.number === ids.old; name = [ids.old, ids.new].includes(j.number) ? `Reading the ${old ? "old" : "new"} version` : `Reading ${j.title} first`; unit = j.stage === "text" ? "page" : j.stage === "diagrams" ? "diagram page" : ""; [from, to] = old ? [0, .35] : [.35, .7]; if (j.stage === "diagrams") from = (from + to) / 2; else to = (from + to) / 2; }
    else if (j.kind === "compare" && j.number === cid) { const f = j.stage === "figures"; name = f ? "Comparing diagrams" : "Matching text and tables"; unit = f ? "diagram" : ""; [from, to] = f ? [.8, 1] : [.7, .8]; }
    else { name = `Finishing ${j.title} first`; from = to = 0; }
    films.style.setProperty("--at", from + (to - from) * part); h.textContent = name; p.textContent = (unit && j.total > 1 ? `${j.done} of ${plural(j.total, unit)}, ` : "") + `${Math.round(j.elapsed)} s so far`;
  };
  P.poll();
}

/* ================================================================ ask */
/* A citation: V2 p.14 opens the page, V3 Clocks row 7 the sheet, C1 #12 the change. */
function cite(P, ref, ok, open, near = "") {
  let m, text = ref, act = null, gone = false;
  if (m = ref.match(/^V(\d+) p\.(\d+)$/)) { const v = P.version(+m[1]); gone = !v; text = v ? `${P.title(v.id)}, p. ${m[2]}` : ref; act = () => { if (open) return open(+m[1], +m[2], near); P.point = names(near); openTab(P, "diagrams", `${m[1]}/${m[2]}`); }; }
  else if (m = ref.match(/^V(\d+) (.+)$/)) { const v = P.version(+m[1]); gone = !v; text = v ? `${P.title(v.id)}, ${m[2]}` : ref; act = () => openTab(P, "data", `${m[1]}/${encodeURIComponent(m[2])}`); }
  else if (m = ref.match(/^C(\d+) #(\d+)$/)) { const c = P.data.comparisons.find(c => c.id === +m[1]); gone = !c; text = c ? `Change ${m[2]}, ${P.version(c.old_id)?.label} to ${P.version(c.new_id)?.label}` : ref; act = () => openTab(P, "compare", `${m[1]}/${m[2]}`); }
  return el("button", { class: "cite" + (ok ? "" : " unsure"), disabled: gone, title: gone ? "This is no longer in the project" : ok ? ref : `${ref}: this place was not looked up for the answer. Check it yourself`, onclick: act }, text, ok ? "" : " (not verified)");
}
/* names such as GPU_DIV and values such as 1400 MHz near the source */
const names = t => [...new Set([...t.replace(/[`*|]/g, " ").matchAll(/\b[A-Z][A-Z0-9]*(?:_[A-Za-z0-9]+)+\b|\b(?=\w*[A-Z]\w*[A-Z0-9])[A-Z][A-Z0-9]{2,}\b|\b0x[0-9A-Fa-f]+\b|\b\d[\d.]* ?[kMG]?Hz\b|\b\d+ (?:ns|us|ms|mV|V|mA)\b/g)].map(m => m[0]))].slice(0, 8);
/* Markdown to elements. Text is only ever set as text. */
function markdown(src, chip) {
  const inline = t => { const out = []; const re = /\[((?:V\d+ [^\[\]\n]{1,90})|(?:C\d+ #\d+))\]|`([^`\n]+)`|\*\*([^\n]+?)\*\*|\*([^*\s][^*\n]*?)\*/g; let i = 0, m;
    while (m = re.exec(t)) { if (m.index > i) out.push(t.slice(i, m.index)); out.push(m[1] ? chip(m[1], t.slice(0, m.index).replace(/\[[VC]\d+ [^\]]*\]/g, "\u0001").split("\u0001").filter(x => /\w{2}/.test(x)).pop() || t) : m[2] ? el("code", {}, m[2]) : m[3] ? el("strong", {}, inline(m[3])) : el("em", {}, inline(m[4]))); i = re.lastIndex; }
    if (i < t.length) out.push(t.slice(i)); return out; };
  const L = src.replace(/\r/g, "").split("\n"), out = []; let i = 0;
  const cells = l => l.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, "|")), item = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/;
  function list(depth) {
    const first = L[i].match(item), n = parseInt(first[2]), box = el(/\d/.test(first[2]) ? "ol" : "ul", n > 1 ? { start: n } : {});
    while (i < L.length) {
      const m = L[i].match(item);
      if (m && m[1].length >= depth) { if (m[1].length > depth + 1 && box.lastChild) { box.lastChild.append(list(m[1].length)); continue; } box.append(el("li", {}, inline(m[3]))); i++; }
      else if (!m && L[i].trim() && /^\s{2,}/.test(L[i]) && box.lastChild) { box.lastChild.append(" ", ...inline(L[i].trim())); i++; }
      else if (!L[i].trim() && L[i + 1]?.match(item) && L[i + 1].match(item)[1].length >= depth) i++; else break;
    } return box;
  }
  while (i < L.length) {
    const l = L[i]; let m;
    if (!l.trim()) i++;
    else if (/^\s*```/.test(l)) { const c = []; i++; while (i < L.length && !/^\s*```/.test(L[i])) c.push(L[i++]); i++; out.push(el("pre", {}, c.join("\n"))); }
    else if (m = l.match(/^(#{1,6})\s+(.*)$/)) { out.push(el(m[1].length < 3 ? "h3" : "h4", {}, inline(m[2]))); i++; }
    else if (/^\s*([-*_])\s*(\1\s*){2,}$/.test(l)) { out.push(el("hr")); i++; }
    else if (l.includes("|") && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(L[i + 1] || "") && L[i + 1].includes("-")) { const h = cells(l); i += 2; const r = []; while (i < L.length && L[i].includes("|") && L[i].trim()) r.push(cells(L[i++]));
      out.push(el("div", { class: "scroll" }, el("table", { class: "fields" }, el("tr", {}, h.map(c => el("th", {}, inline(c)))), r.map(x => el("tr", {}, h.map((_, k) => el("td", {}, inline(x[k] || "")))))))); }
    else if (item.test(l)) out.push(list(l.match(item)[1].length));
    else { const p = []; while (i < L.length && L[i].trim() && !/^\s*```|^#{1,6}\s/.test(L[i]) && !(p.length && item.test(L[i])) && !(p.length && L[i].includes("|") && /^\s*\|?\s*:?-+/.test(L[i + 1] || ""))) p.push(L[i++].trim()); out.push(el("p", {}, inline(p.join(" ")))); }
  }
  return out;
}
async function askTab(P, where) {
  await P.refresh().catch(() => {}); let cid = +where || null, timer; const C = P.data.ai, done = P.data.versions.filter(v => v.state === "done");
  if (cid && !P.data.chats.some(c => c.id === cid)) cid = null;
  const talk = el("div", { class: "talk", "aria-live": "polite" }), box = el("textarea", { rows: 1, placeholder: "Ask anything about the specs in this project", "aria-label": "Question", oninput: grow, onkeydown: e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); } } });
  const go = el("button", { class: "btn main", onclick: () => busy ? api("POST", `p/${P.id}/chats/${cid}/stop`) : send() }, "Ask"), says = el("p", { class: "bad" }), side = el("nav", { class: "list" }), look = el("section", { class: "lookup", hidden: true }); let busy = false, view = null;
  const root = el("div", { class: "ask" }, el("aside", { class: "side" }, el("div", { class: "tools" }, el("button", { class: "btn", onclick: () => openTab(P, "ask") }, "New chat")), side),
    el("section", { class: "chat" }, talk, el("form", { class: "asking", onsubmit: e => { e.preventDefault(); } }, says, el("div", { class: "boxrow" }, box, go), el("small", { class: "soft" }, C.ready ? `Your question, this chat and the parts of the specs ${C.name} looks up${C.images ? ", page pictures included," : ""} are sent to the ${C.name} API.` + (C.provider === "gemini" ? " On the free tier Google may use them to improve its products: no confidential specs." : C.provider === "nvidia" ? " Check NVIDIA's terms for your key before you ask about confidential specs." : ` Model: ${C.model}.`) : ""), keyNote(C))), look);
  function grow() { box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight + 2, 220) + "px"; }
  function chats() { side.replaceChildren(...P.data.chats.map(c => el("div", { class: "chatrow" }, el("button", { class: "plainitem", "aria-current": c.id === cid ? "true" : null, onclick: () => openTab(P, "ask", c.id) }, el("b", {}, c.title), el("small", {}, when(c.created))),
    el("button", { class: "btn plain", "aria-label": `Delete chat ${c.title}`, onclick: async () => { if (!confirm("Delete this chat?")) return; await api("DELETE", `p/${P.id}/chats/${c.id}`).catch(e => toast(e.message)); c.id === cid ? openTab(P, "ask") : (await P.refresh(), chats()); } }, "Delete")))); }
  async function openPage(v, n, near = "") {
    look.hidden = false; view = new PageView({}); view.toggle(false); const t = el("b", {}, `${P.title(v)}, page ${n}`), found = el("input", { type: "checkbox", onchange: () => view.toggle(found.checked) });
    look.replaceChildren(el("div", { class: "row" }, t, el("span", { class: "gap" }), el("label", {}, found, "Show what was found"), el("button", { class: "btn small", onclick: () => view.fit() }, "Fit"), el("button", { class: "btn small", onclick: () => openTab(P, "diagrams", `${v}/${n}`) }, "Open in Diagrams"), el("button", { class: "btn small", onclick: () => { look.hidden = true; } }, "Close")), view.root);
    try { const i = await api("GET", `p/${P.id}/v/${v}/page/${n}`); found.disabled = !i.graph; view.show(i.size, pagePicture(P, v, n), i.graph); const q = names(near); if (q.length) view.spots((await api("GET", `p/${P.id}/v/${v}/page/${n}/places?terms=${encodeURIComponent(q.join("|"))}`)).places); } catch (e) { t.textContent = e.message; }
  }
  const mine = t => el("div", { class: "msg user" }, t), steps = s => el("ul", { class: "lookups" }, s.map(x => el("li", {}, x)));
  const theirs = m => { const d = el("div", { class: "msg reply" }, m.steps?.length ? el("details", {}, el("summary", {}, `Looked up ${plural(m.steps.length, "thing")}`), steps(m.steps)) : null, markdown(m.text, (r, near) => cite(P, r, m.cites ? m.cites[r] : true, openPage, near)));
    if (m.cites) d.append(m.model ? el("span", { class: "by" }, "Answered by " + m.model.split("/").pop()) : "", el("button", { class: "btn plain copy", onclick: () => navigator.clipboard.writeText(m.text).then(() => toast("Answer copied"), () => toast("The browser didn't allow copying")) }, "Copy")); return d; };
  function empty() {
    const pdf = done.find(v => v.connections), c = P.data.comparisons.find(c => c.state === "done"), t = done.at(-1);
    const ideas = [c && `What changed between ${P.title(c.old_id)} and ${P.title(c.new_id)}, and which changes matter most?`, pdf && `Which blocks are in the diagrams of ${P.title(pdf.id)}, and what feeds each of them?`, t && `Give me an overview of ${P.title(t.id)}.`].filter(Boolean);
    talk.replaceChildren(el("div", { class: "hello" }, el("h1", {}, done.length ? "Ask about your specs" : "Add a spec first"), el("p", { class: "soft" }, done.length ? `${C.name} looks things up in this project's database: ${plural(done.length, "version")} and ${plural(P.data.comparisons.filter(c => c.state === "done").length, "comparison")}. Each fact links to its place in the spec.` : "Questions are answered from the specs in this project."),
      done.length ? ideas.map(q => el("button", { class: "idea", onclick: () => { box.value = q; grow(); box.focus(); } }, q)) : el("button", { class: "btn main", onclick: () => openTab(P, "specs") }, "Go to Specs")));
  }
  async function load() {
    clearTimeout(timer); if (!cid) return empty();
    let d; try { d = await api("GET", `p/${P.id}/chats/${cid}`); } catch (e) { says.textContent = e.message; return; }
    if (!root.isConnected) return; const low = talk.scrollHeight - talk.scrollTop - talk.clientHeight < 90, L = d.live, was = busy; busy = L?.state === "running";
    const out = d.messages.map(m => m.role === "user" ? mine(m.text) : theirs(m));
    if (busy) out.push(el("div", { class: "msg reply live" }, L.steps.length ? steps(L.steps) : null, L.text ? markdown(L.text, r => cite(P, r, true, openPage)) : el("p", { class: "soft thinking" }, L.steps.length ? "Working on it…" : "Thinking…")));
    if (!d.messages.length && !busy) empty(); else talk.replaceChildren(...out); if (low || !was) talk.scrollTop = talk.scrollHeight;
    if (L?.state === "failed" && was) { says.textContent = L.error; if (!box.value) { box.value = L.question || ""; grow(); } }
    go.textContent = busy ? "Stop" : "Ask"; if (busy) timer = setTimeout(load, 350);
  }
  async function send() {
    const text = box.value.trim(); if (!text || busy) return; says.textContent = ""; go.disabled = true;
    try {
      if (!cid) { cid = (await api("POST", `p/${P.id}/chats`)).id; history.replaceState(null, "", `#p/${P.id}/ask/${cid}`); }
      await api("POST", `p/${P.id}/chats/${cid}/ask`, { text }); box.value = ""; grow(); busy = true; await load(); await P.refresh(); chats();
    } catch (e) { says.textContent = e.message; } go.disabled = false;
  }
  P.show(root); chats(); await load(); if (matchMedia("(min-width: 800px)").matches) box.focus();
}

/* ================================================================ open what the address says */
window.addEventListener("dragover", e => e.preventDefault()); window.addEventListener("drop", e => e.preventDefault());
(() => { const m = location.hash.match(/^#p\/([0-9a-f]{12})(?:\/(\w+))?(?:\/(.+))?$/); m ? openProject(m[1], TABS[m[2]] || m[2] === "data" ? m[2] : "overview", m[3] ?? null) : home(); })();
