"use strict";
/* Start page and the overview of a project. */
async function home(message) {
  current && (current.dead = true); current = null; document.onkeydown = null; document.title = BRAND.name; history.replaceState(null, "", "/");
  let h = { projects: [], ai: {} }; try { h = await api("GET", "home"); } catch (e) { message = e.message; }
  const name = el("input", { placeholder: "Project name, for example AM62x clocking", "aria-label": "Project name", maxLength: 80 }), says = el("p", { class: message ? "bad" : "" }, message || "");
  const go = async f => { try { openProject((await f()).id); } catch (x) { says.className = "bad"; says.textContent = x.message; } };
  const list = el("ul", {}, h.projects.map(p => { const li = el("li", {}, el("button", { class: "open", onclick: () => openProject(p.id) }, el("b", {}, p.name), el("small", {}, p.specs.length ? p.specs.join(", ") : "No specs yet")),
    el("span", { class: "count" }, `${plural(p.versions, "version")}, ${plural(p.comparisons, "comparison")}`),
    el("button", { class: "btn plain", onclick: async () => { if (!confirm(`Delete the project "${p.name}" with its database, its copies of the files, its comparisons, notes and chats?`)) return; try { await api("DELETE", "p/" + p.id); li.remove(); toast("Project deleted"); } catch (e) { toast(e.message); } } }, "Delete")); return li; }));
  app.replaceChildren(el("div", { class: "welcome" },
    el("header", { class: "hero" }, el("div", { class: "hero-in" }, el("div", { class: "hero-top" }, el("div", { class: "mark" }, mark()), themeButton()), el("h1", {}, BRAND.line),
      el("p", { class: "lead" }, `${BRAND.name} turns specs into a database you can search, compare and ask. Each project keeps its own, on this computer.`),
      el("form", { class: "go new", onsubmit: e => { e.preventDefault(); if (!name.value.trim()) return name.focus(); go(() => api("POST", "projects", { name: name.value })); } }, name, el("button", { class: "btn gold" }, "Create project"),
        el("button", { class: "btn ghost", type: "button", title: "A made-up SoC clock spec in two versions", onclick: () => go(() => api("POST", "sample")) }, "Try it with a sample")), says)),
    el("div", { class: "wide-in" }, h.projects.length ? el("section", { class: "recent" }, el("h2", {}, "Your projects"), list) : null, keyNote(h.ai),
      el("section", { class: "parts" }, el("h2", {}, "Four tools, one database"), Object.entries(MODULES).map(([k, m], n) => el("article", { class: "part" + (n % 2 ? " flip" : "") }, el("div", { class: "part-pic" }, scene(k)),
        el("div", {}, el("h3", {}, icon(k), m.name), el("p", { class: "tag" }, m.tag), el("p", {}, m.text))))))));
  if (!h.projects.length && matchMedia("(min-width: 800px)").matches) name.focus({ preventScroll: true });
}
function keyNote(c) {
  if (!c || c.ready) return null;
  return el("p", { class: "keynote" }, c.problem || [`To use ${MODULES.ask.name}, put your ${c.name || ""} API key in `, el("code", {}, c.file || "config.json"), ". Everything else works without it."]);
}

async function overviewTab(P) {
  await P.refresh().catch(() => {}); const root = el("main", { class: "pad overview" }); P.show(root); P.onended = () => draw(); P.onjob = () => {}; draw();
  function draw() {
    if (!root.isConnected) return; const D = P.data, vs = D.versions.filter(v => v.state === "done"), cs = D.comparisons.filter(c => c.state === "done"), sum = (l, f) => l.reduce((a, b) => a + (f(b) || 0), 0);
    const busy = D.jobs.some(j => /queued|running/.test(j.state)), conns = sum(vs, v => v.connections), check = sum(vs, v => v.check), changes = sum(cs, c => Object.values(c.counts).reduce((a, b) => a + b, 0)), seen = sum(cs, c => c.reviewed), n = f => f.toLocaleString();
    const steps = [
      [vs.length > 0, "Add a spec", vs.length ? `${plural(vs.length, "version")} of ${plural(D.specs.length, "spec")}` : busy ? "Reading your files…" : "PDF, Excel or a picture", "specs"],
      [vs.length > 0 && conns > 0 && !check, "Check the diagrams", !vs.length ? "Opens after you add a spec" : !conns ? "No connections found yet" : check ? `${n(check)} of ${n(conns)} connections to check` : `${n(conns)} connections, none in doubt`, "diagrams"],
      [changes > 0 && seen >= changes, "Review the changes", !cs.length ? "Add a second version to compare" : !changes ? "The versions are the same" : `${n(seen)} of ${n(changes)} reviewed`, "compare"],
      [D.chats.length > 0, "Ask a question", !D.ai.ready ? "Needs an API key in config.json" : D.chats.length ? `${plural(D.chats.length, "chat")} so far` : "Answers link to their source", "ask"]];
    const next = steps.findIndex(s => !s[0]);
    root.replaceChildren(el("button", { class: "bigfind", onclick: () => finder(P) }, icon("find"), el("span", {}, "Find a signal, block, register or word in every spec"), el("kbd", {}, "Ctrl K")),
      el("ol", { class: "path" }, steps.map(([ok, t, sub, k], i) => el("li", { class: (ok ? "ok" : "") + (i === next ? " next" : "") }, el("button", { onclick: () => openTab(P, k) }, el("span", { class: "dot" }, ok ? icon("done") : String(i + 1)), el("b", {}, t), el("small", {}, sub))))),
      el("div", { class: "cards" }, Object.entries(MODULES).map(([k, m]) => el("button", { class: "card", onclick: () => openTab(P, k) }, el("div", { class: "card-pic" }, scene(k)), el("b", {}, icon(k), m.name), el("span", {}, m.tag)))),
      cs.length || D.chats.length ? el("div", { class: "lately" }, cs.length ? el("section", {}, el("h2", {}, "Latest comparisons"), cs.slice(0, 4).map(c => el("button", { class: "plainitem", onclick: () => openTab(P, "compare", c.id) }, el("b", {}, `${P.title(c.old_id)} and ${P.title(c.new_id)}`), el("small", {}, `${plural(Object.values(c.counts).reduce((a, b) => a + b, 0), "change")}, ${c.reviewed} reviewed`)))) : null,
        D.chats.length ? el("section", {}, el("h2", {}, "Latest questions"), D.chats.slice(0, 4).map(c => el("button", { class: "plainitem", onclick: () => openTab(P, "ask", c.id) }, el("b", {}, c.title), el("small", {}, when(c.created))))) : null) : "");
  }
}
