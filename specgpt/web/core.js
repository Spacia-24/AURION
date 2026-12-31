"use strict";
/* Spec text is never inserted as HTML: everything goes through el(), which sets text only. */
const app = document.getElementById("app");
const still = matchMedia("(prefers-reduced-motion: reduce)");

function el(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k in e && k !== "list") e[k] = v;
    else e.setAttribute(k, v === true ? (k.startsWith("aria-") ? "true" : "") : v);
  }
  e.append(...kids.flat(3).filter(k => k != null && k !== false).map(k => k instanceof Node ? k : String(k)));
  return e;
}
async function api(method, path, body, raw) {
  let r;
  try {
    r = await fetch("/api/" + path, { method, body: raw ? body : body && JSON.stringify(body) });
  } catch { throw new Error("AURION isn't running. Start it again from the terminal, then open the new link."); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || "Something went wrong (" + r.status + ").");
  return data;
}
let toastTimer;
function toast(text) {
  const t = document.getElementById("toast"); t.textContent = text; t.classList.add("on");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("on"), 4200);
}
const plural = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const mark = () => [el("img", { src: "icon.svg", alt: "" }), BRAND.name];

const size = b => b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB";
const when = t => new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const KIND = n => /\.(pdf|png|jpe?g|svg|tiff?|bmp)$/i.test(n) ? "pdf" : /\.(xlsx|xlsm)$/i.test(n) ? "excel" : null;
const ACCEPT = ".pdf,.xlsx,.xlsm,.png,.jpg,.jpeg,.svg,.tif,.tiff,.bmp";
const natural = (a, b) => a.name.localeCompare(b.name, undefined, { numeric: true });

function filePicker(done, multiple = true) {
  const input = el("input", { type: "file", accept: ACCEPT, multiple, hidden: true, onchange: () => { done([...input.files]); input.value = ""; } });
  return input;
}
/* Files can be dropped anywhere on `target`. */
function drops(target, done) {
  target.addEventListener("dragover", e => { e.preventDefault(); e.stopPropagation(); target.classList.add("over"); });
  target.addEventListener("dragleave", e => { if (!target.contains(e.relatedTarget)) target.classList.remove("over"); });
  target.addEventListener("drop", e => { e.preventDefault(); e.stopPropagation(); target.classList.remove("over"); done([...e.dataTransfer.files]); });
}
async function download(path) {
  const r = await fetch("/api/" + path);
  if (!r.ok) throw new Error((await r.json()).error);
  const name = decodeURIComponent(r.headers.get("Content-Disposition").split("''")[1]);
  const a = el("a", { href: URL.createObjectURL(await r.blob()), download: name });
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 9e3);
  return name;
}
/* A small window for a question. fields: [[label, value]] Returns the values or null. */
function askFor(title, fields, yes) {
  return new Promise(done => {
    const inputs = fields.map(([label, value]) => el("input", { value, "aria-label": label }));
    const d = el("dialog", { onclose: () => { d.remove(); done(d.returnValue === "yes" ? inputs.map(i => i.value.trim()) : null); } },
      el("form", { method: "dialog", onsubmit: e => { e.preventDefault(); d.close("yes"); } }, el("h2", {}, title), fields.map(([label], n) => el("label", {}, label, inputs[n])),
        el("div", { class: "go" }, el("button", { class: "btn main" }, yes), el("button", { class: "btn", type: "button", onclick: () => d.close() }, "Cancel"))));
    document.body.append(d); d.showModal(); inputs[0]?.select();
  });
}
/* "⋯" with the things needed less often. items: [[text, what to do]] */
function menu(items) {
  const d = el("details", { class: "menu", onfocusout: e => { if (!d.contains(e.relatedTarget)) d.open = false; }, onkeydown: e => { if (e.key === "Escape") { d.open = false; d.firstChild.focus(); } } },
    el("summary", { class: "btn small", "aria-label": "More", title: "More" }, "⋯"), el("div", {}, items.map(([t, f]) => el("button", { onclick: () => { d.open = false; f(); } }, t))));
  return d;
}
/* Long names may break after _ and nowhere else. */
const brk = t => String(t ?? "").split(/(?<=_)/).flatMap((x, i) => i ? [el("wbr"), x] : [x]);
