"use strict";
/* Name, icons, animations and descriptions. To rename the tool, change BRAND. */
const BRAND = { name: "AURION", line: "Read, compare and question your chip specs" };
/* Only the fixed drawings in this file go through here, never text from a spec. */
const drawing = (svg, cls) => { const t = document.createElement("template"); t.innerHTML = svg; const e = t.content.firstElementChild; if (cls) e.setAttribute("class", cls); return e; };
const svg24 = body => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
const ICONS = {
  overview: svg24('<path d="M4 11 12 4l8 7v8.5a.5.5 0 0 1-.5.5h-15a.5.5 0 0 1-.5-.5z"/><path d="M9.5 20v-6h5v6"/>'),
  specs: svg24('<path d="M12 3 3.5 7 12 11l8.5-4z"/><path d="m3.5 12 8.5 4 8.5-4"/><path d="m3.5 17 8.5 4 8.5-4"/>'),
  diagrams: svg24('<rect x="2.5" y="4" width="7" height="5.5" rx="1"/><rect x="14.5" y="4" width="7" height="5.5" rx="1"/><rect x="14.5" y="14.5" width="7" height="5.5" rx="1"/><path d="M9.5 6.7h5M12 6.7v10.5h2.5"/><circle cx="12" cy="6.7" r=".9" fill="currentColor"/>'),
  compare: '<svg viewBox="0 0 24 24" fill="none" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3.5" width="11.5" height="13" rx="1.2" stroke="var(--old-line)"/><rect x="9.5" y="7.5" width="11.5" height="13" rx="1.2" stroke="var(--new-line)"/><path d="M12.6 12h5.3M12.6 15.6h3.4" stroke="currentColor" stroke-linecap="round"/></svg>',
  ask: svg24('<path d="M4 5.5h16a1 1 0 0 1 1 1V16a1 1 0 0 1-1 1h-8.5L7 20.5V17H4a1 1 0 0 1-1-1V6.500a1 1 0 0 1 1-1z"/><path d="M12 8.200l.9 2.100 2.100.9-2.100.9-.9 2.100-.9-2.100-2.100-.9 2.100-.9z" fill="currentColor" stroke-width="1"/>'),
  find: svg24('<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5.500 5.500"/>'), help: svg24('<circle cx="12" cy="12" r="8.500"/><path d="M9.700 9.500a2.400 2.400 0 1 1 3.300 2.300c-.7.300-1 .8-1 1.700"/><path d="M12 16.600v.1"/>'),
  dark: svg24('<path d="M20 14.500A8 8 0 0 1 9.500 4a8 8 0 1 0 10.500 10.500z"/>'), done: svg24('<path d="m5 12.500 4.500 4.500L19 7.500"/>')
};
const icon = (k, cls = "ico") => drawing(ICONS[k], cls);

/* Animations: one shared clock of 8 s. t1..t9 appear one after the other, d1..d5 are lines being drawn. */
const box = (x, y, w, h, t, c = "") => `<g class="${c}"><rect class="bx" x="${x}" y="${y}" width="${w}" height="${h}" rx="3"/><text x="${x + w / 2}" y="${y + h / 2 + 3.5}">${t}</text></g>`;
const row = (y, t, c) => `<g class="${c}"><rect class="rw" x="206" y="${y}" width="104" height="19" rx="3"/><text class="l" x="213" y="${y + 13}">${t}</text></g>`;
const SCENES = {
  specs: `<svg viewBox="0 0 320 170"><g class="fly f1"><path class="sheet" d="M22 18h32l10 10v36H22z"/><text x="43" y="50">PDF</text></g><g class="fly f2"><path class="sheet" d="M22 66h32l10 10v36H22z"/><text x="43" y="98">XLSX</text></g><g class="fly f3"><path class="sheet" d="M22 114h32l10 10v36H22z"/><text x="43" y="146">PNG</text></g>
    <g class="db"><path d="M116 48v74c0 9 16 16 36 16s36-7 36-16V48"/><ellipse cx="152" cy="48" rx="36" ry="14"/><path d="M116 73c0 9 16 16 36 16s36-7 36-16M116 98c0 9 16 16 36 16s36-7 36-16"/></g>
    ${row(27, "text, headings", "t3")}${row(52, "tables, registers", "t4")}${row(77, "blocks, signals", "t5")}${row(102, "versions", "t6")}${row(127, "changes, notes", "t7")}</svg>`,
  diagrams: `<svg viewBox="0 0 320 170"><rect class="page" x="6" y="8" width="190" height="154" rx="3"/><g class="ink"><path d="M62 47h24v31h22M62 47h24M62 124h24V96h22M154 87h16"/></g>
    <g class="wire"><path pathLength="1" class="d2" d="M62 47h24v31h22"/><path pathLength="1" class="d3" d="M62 124h24V96h22"/><path pathLength="1" class="d4" d="M154 87h16"/></g>
    ${box(16, 33, 46, 28, "PLL0", "k t1")}${box(16, 110, 46, 28, "OSC", "k t1")}${box(108, 66, 46, 42, "MUX", "k t1")}${box(170, 74, 22, 26, "/4", "k t1")}<rect class="scan" x="6" y="8" width="190" height="3"/>
    ${row(38, "PLL0 → MUX.0", "t4")}${row(66, "OSC → MUX.1", "t5")}${row(94, "MUX → DIV /4", "t6")}</svg>`,
  compare: `<svg viewBox="0 0 320 170"><g class="slide a"><rect class="old" x="92" y="16" width="130" height="138" rx="3"/></g><g class="slide b"><rect class="new" x="98" y="16" width="130" height="138" rx="3"/></g>
    <g class="t3">${box(112, 32, 42, 24, "PLL", "k")}${box(170, 32, 42, 24, "/8", "k")}${box(170, 84, 42, 24, "GPU", "k")}<path class="ln" d="M154 44h16M191 56v28"/><path class="cutln" d="M133 56v40h37"/></g>
    <rect class="spot t5" x="165" y="27" width="52" height="34" rx="4"/><g class="t5 l"><text class="l o" x="240" y="38">/9</text><text class="l" x="256" y="38">→</text><text class="l n" x="270" y="38">/8</text><text class="l soft" x="240" y="52">divider changed</text></g>
    <g class="t6"><text class="l" x="240" y="94">GPU.ICLK</text><text class="l soft" x="240" y="108">wire rerouted</text></g></svg>`,
  ask: `<svg viewBox="0 0 320 170"><g class="t1"><rect class="q" x="70" y="10" width="238" height="26" rx="5"/><text class="l" x="80" y="27">What feeds the GPU clock in v2?</text></g>
    <g class="look"><g class="t2"><circle cx="20" cy="56" r="3"/><text class="l soft" x="31" y="60">Finding the block GPU</text></g><g class="t3"><circle cx="20" cy="74" r="3"/><text class="l soft" x="31" y="78">Tracing upstream, 6 steps</text></g><g class="t4"><circle cx="20" cy="92" r="3"/><text class="l soft" x="31" y="96">Reading page 2</text></g></g>
    <g class="t6"><rect class="ans" x="12" y="108" width="262" height="52" rx="5"/><text class="l" x="22" y="128">PLL16 /16, then GPU_DIV /4: 37.125 MHz</text></g><g class="t7"><rect class="chip" x="22" y="137" width="74" height="16" rx="3"/><text class="l n" x="28" y="149">soc v2, p. 2</text></g></svg>`
};
const scene = k => { const s = drawing(SCENES[k], "scene s-" + k); s.setAttribute("aria-hidden", "true"); return s; };

const MODULES = {
  specs: { name: "Library", tag: "Every spec, version and table in one database",
    text: "Drop in a PDF, an Excel file or a picture of a diagram. AURION reads the text, tables, blocks and signals and keeps them together. A new version is recognised by its name and compared with the one before it.",
    steps: ["Choose files or drop them on the page.", "Check the name and version that were guessed.", "Press Add. Reading starts, and you can keep working."],
    tips: ["Drop v1 and v2 together: the comparison is made for you.", "Contents shows exactly what was read, so you can judge what the answers are based on."] },
  diagrams: { name: "Diagram Extractor", tag: "Which signal goes from which block to which block",
    text: "Finds the blocks and wires in a drawing and lists every connection with its ports. It follows signals onto other pages, and marks in orange whatever it isn't sure of.",
    steps: ["Pick a spec and go to a page with a drawing.", "Click a wire or a block to see its connections.", "Press “What feeds this” to follow a signal back to its source."],
    tips: ["“Only those to check” lists the wires worth a second look.", "Save results gives you CSV files, the graph and a marked-up PDF."] },
  compare: { name: "Comparator", tag: "Every difference between two versions",
    text: "Lays the old version in red over the new one in blue and lists what differs: words, register values, dividers, and wires that were rerouted without any label changing. Plain code decides what changed, not an AI.",
    steps: ["Pick the old and the new version.", "Go through the list. Each change opens at its place.", "Mark it reviewed, flag it or add a note, then export to Excel."],
    tips: ["Keys: J and K for the next change, N for the next line of a drawing, R for reviewed.", "Notes and flags are visible to SpecGPT, so you can ask about them later."] },
  ask: { name: "SpecGPT", tag: "Ask in plain words, get answers with their source",
    text: "The AI part. It never gets the whole spec: it looks things up in your database, traces signals and reads the changes, then answers. Every fact links to its page, row or change.",
    steps: ["Type a question, as you would ask a colleague.", "Watch what it looks up.", "Click a source to see the place in the spec."],
    tips: ["Name the version if it matters. Otherwise the newest is used.", "A source marked “not verified” was not looked up. Check it yourself."] }
};
const TABS = { overview: "Overview", specs: MODULES.specs.name, diagrams: MODULES.diagrams.name, compare: MODULES.compare.name, ask: MODULES.ask.name };

/* small settings of this browser; nothing breaks when they can't be kept */
const kept = { get: k => { try { return localStorage.getItem("aurion." + k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem("aurion." + k, v); } catch { /* private window */ } } };
function theme(t) { document.documentElement.dataset.theme = t; kept.set("theme", t); }
document.documentElement.dataset.theme = kept.get("theme") || "light";
const themeButton = () => el("button", { class: "tool", title: "Light or dark", "aria-label": "Switch between light and dark", onclick: () => theme(document.documentElement.dataset.theme === "dark" ? "light" : "dark") }, icon("dark"));

/* The strip that explains a tab: open on the first visit, later behind the ? button. */
function guide(k, close) {
  const m = MODULES[k];
  return el("section", { class: "guide", "aria-label": "About " + m.name }, el("div", { class: "guide-pic" }, scene(k)),
    el("div", { class: "guide-text" }, el("h2", {}, icon(k), m.name), el("p", {}, m.text)), el("ol", {}, m.steps.map(s => el("li", {}, s))),
    el("div", { class: "guide-tips" }, el("b", {}, "Good to know"), m.tips.map(t => el("p", {}, t))), el("button", { class: "btn small", onclick: close }, "Got it"));
}

/* Search across every spec, diagram and comparison of the project. */
function finder(P) {
  if (document.querySelector("dialog.finder")) return;
  const input = el("input", { type: "search", placeholder: "Find a signal, block, register or word in every spec", "aria-label": "Find in the project" }), out = el("div", { class: "found", "aria-live": "polite" }, el("p", { class: "soft" }, "Searches text, tables, diagrams and changes of all versions. CLK_IN also finds clk_in and CLKIN."));
  const d = el("dialog", { class: "finder", onclose: () => d.remove(), onclick: e => { if (e.target === d || e.target.closest(".cite")) d.close(); } }, input, out); let timer;
  input.oninput = () => { clearTimeout(timer); timer = setTimeout(async () => {
    const q = input.value.trim(); if (q.length < 2) return; let r; try { r = (await api("GET", `p/${P.id}/find?words=${encodeURIComponent(q)}`)).found; } catch (e) { r = [e.message]; } if (q !== input.value.trim()) return;
    out.replaceChildren(...r.map(l => { const m = l.match(/^\[([^\]]+)\] ([^:]*): (.*)$/s); return m ? el("div", { class: "hit" }, cite(P, m[1], true, null, m[3]), el("span", { class: "soft" }, m[2].replace(/ \(table \d+\)$|^(block|connection), /g, "")), el("p", {}, m[3])) : el("p", { class: "soft" }, l); }));
  }, 220); };
  document.body.append(d); d.showModal(); input.focus();
}
