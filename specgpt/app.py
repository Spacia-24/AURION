"""Local web app. Listens on this computer only and needs the key in the opening link."""
import hmac
import io
import json
import os
import queue
import re
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import zipfile
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
import cv2
import numpy as np
import pymupdf
from . import chat, ingest, store
from .diff import KINDS, PICTURES
from .model import Change, FieldChange
from .report import write_excel

WEB = Path(__file__).parent / "web"
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
         ".woff2": "font/woff2", ".svg": "image/svg+xml", ".txt": "text/plain"}
RED, BLUE = (200, 50, 31), (11, 107, 184)
JOBS = {}                          # id -> what is being done or was done in this session
QUEUE = queue.Queue()              # one job at a time, in order: a comparison comes after the files it needs
DRAW = threading.Lock()            # MuPDF is not thread safe
SAVE = threading.Lock()


class Problem(Exception):
    def __init__(self, text, code=400):
        super().__init__(text); self.code = code


# ---------------------------------------------------------------- jobs
def enqueue(pid, kind, number, title, *more, **extra):
    j = {"id": secrets.token_hex(6), "project": pid, "kind": kind, "number": number, "title": title, "more": more, "state": "queued", "stage": "", "done": 0, "total": 1,
         "page": None, "error": "", "created": time.time(), "started": None, "result": None, "proc": None, **extra}
    JOBS[j["id"]] = j
    QUEUE.put(j)
    return j["id"]


def shown_job(j):
    return {k: j.get(k) for k in ("id", "kind", "number", "title", "state", "stage", "done", "total", "page", "error", "result", "old", "new")} | {
        "elapsed": (j.get("ended") or time.time()) - j["started"] if j["started"] else 0}


def worker():
    while True:
        j = QUEUE.get()
        if j["state"] != "queued":
            continue
        try:
            perform(j)
        except Exception as e:
            traceback.print_exc()
            j.update(state="failed", error=f"{type(e).__name__}: {e}")
        j["ended"], j["proc"] = time.time(), None
        if j["state"] != "done":
            try:
                undo(j)
            except (KeyError, sqlite3.Error):
                pass


def perform(j):
    where = store.folder(j["project"])
    j.update(state="running", started=time.time())
    extra = {"start_new_session": True} if os.name == "posix" else {}
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": os.pathsep.join([str(Path(__file__).parent.parent), os.environ.get("PYTHONPATH", "")])}
    with open(where / "log.txt", "a", encoding="utf-8") as log:
        proc = j["proc"] = subprocess.Popen([sys.executable, "-m", "specgpt.job", j["kind"], str(where), str(j["number"]), *j["more"]],
                                            stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", env=env, **extra)
        end = None
        for line in proc.stdout:
            try:
                m = json.loads(line)
                what = m["kind"]
            except (ValueError, KeyError, TypeError):
                continue
            if what == "progress":
                j.update(stage=m["stage"], done=m["done"], total=m["total"], page=m.get("page"))
            else:
                end = m
        proc.wait()
    if j["state"] == "stopped":
        return
    if end and end["kind"] == "done":
        j.update(state="done", result=end.get("result"))
    else:
        j.update(state="failed", error=end["text"] if end else f"This stopped unexpectedly. A very large page may need more memory than is free. Details are in {where / 'log.txt'}")


def undo(j):
    """Nothing half-read is kept."""
    if j["kind"] == "diagrams":
        return
    where = store.folder(j["project"])
    db = store.connect(where)
    with db:
        if j["kind"] == "load":
            store.drop_version(where, db, j["number"])
        else:
            store.drop_comparison(where, db, j["number"])
    db.close()


def stop(j):
    if j["state"] == "queued":
        j["state"] = "stopped"
        undo(j)
    elif j["state"] == "running" and j["proc"]:
        j["state"] = "stopped"
        try:
            if os.name == "posix":
                os.killpg(j["proc"].pid, signal.SIGTERM)
            else:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(j["proc"].pid)], capture_output=True)
        except ProcessLookupError:
            pass


def busy(pid):
    return [j for j in JOBS.values() if j["project"] == pid and j["state"] in ("queued", "running")]


# ---------------------------------------------------------------- the project
def rows(db, sql, *a):
    return [dict(r) for r in db.execute(sql, a)]


def overview(pid):
    where = store.folder(pid)
    db = store.connect(where)
    versions = rows(db, "SELECT id, spec_id, label, file_name, kind, page_count, created, state, warnings, seconds FROM versions ORDER BY id")
    n = lambda sql: {r[0]: r[1] for r in db.execute(sql)}
    count = {"tables": n("SELECT version_id, count(*) FROM tables GROUP BY 1"), "connections": n("SELECT version_id, count(*) FROM connections GROUP BY 1"),
             "check": n("SELECT version_id, sum(status!='ok') FROM connections GROUP BY 1"), "blocks": n("SELECT version_id, count(*) FROM blocks GROUP BY 1")}
    read = {}
    for v, p, holds in db.execute("SELECT version_id, page, holds FROM pages WHERE graph IS NOT NULL ORDER BY page"):
        read.setdefault(v, []).append({"page": p, "holds": holds})
    for v in versions:
        v["warnings"] = json.loads(v["warnings"])
        v["read"] = read.get(v["id"], [])
        v.update({k: q.get(v["id"], 0) for k, q in count.items()})
    out = {"id": pid, **store.info(pid), "folder": str(where), "specs": rows(db, "SELECT * FROM specs ORDER BY id"), "versions": versions,
           "comparisons": [{**r, "counts": json.loads(r["counts"])} for r in rows(db, "SELECT id, old_id, new_id, created, state, seconds, counts, reviewed FROM comparisons ORDER BY id DESC")],
           "chats": rows(db, "SELECT * FROM chats ORDER BY id DESC"), "jobs": [shown_job(j) for j in JOBS.values() if j["project"] == pid],
           "ai": chat.state(), "tesseract": bool(shutil.which("tesseract"))}
    db.close()
    return out


def add_file(pid, handler, q):
    """A new version. `spec` is the id of a known spec, or empty for a new one called `name`."""
    where, file = store.folder(pid), clean_name(q.get("file", ""))
    kind = "pdf" if Path(file).suffix.lower() in PICTURES else KINDS.get(Path(file).suffix.lower())
    if not kind:
        raise Problem("Choose a .pdf, .xlsx, .xlsm or picture file (.png, .jpg, .svg, .tif, .bmp).")
    db = store.connect(where)
    with SAVE, db:
        if q.get("spec"):
            r = db.execute("SELECT * FROM specs WHERE id=?", (int(q["spec"]),)).fetchone()
            if not r:
                raise Problem("This spec no longer exists.", 404)
            if r["kind"] != kind:
                raise Problem(f"{r['name']} is {'a PDF' if r['kind'] == 'pdf' else 'an Excel'} spec. A PDF can't be compared with an Excel file, so add this file as a separate spec.")
            sid, name = r["id"], r["name"]
        else:
            name = q.get("name", "").strip()[:120] or store.plain_name(file)
            sid = db.execute("INSERT INTO specs(name, kind) VALUES (?,?)", (name, kind)).lastrowid
        n = db.execute("SELECT count(*) FROM versions WHERE spec_id=?", (sid,)).fetchone()[0]
        label = q.get("label", "").strip()[:40] or store.label_of(file, n)
        vid = db.execute("INSERT INTO versions(spec_id,label,file_name,path,kind,created,state) VALUES (?,?,?,'',?,?,'queued')", (sid, label, file, kind, time.time())).lastrowid
        db.execute("UPDATE versions SET path=? WHERE id=?", (f"files/V{vid}/{file}", vid))
    d = where / "files" / f"V{vid}"
    d.mkdir(parents=True)
    try:
        handler.save_body(d / file)
    except Exception:
        with db:
            store.drop_version(where, db, vid)
        raise
    before = db.execute("SELECT id FROM versions WHERE spec_id=? AND id<? ORDER BY id DESC LIMIT 1", (sid, vid)).fetchone()
    db.close()
    job = enqueue(pid, "load", vid, f"{name} {label}")
    cid = compare(pid, before[0], vid)["comparison"] if q.get("compare") == "1" and before else None
    return {"version": vid, "spec": sid, "job": job, "comparison": cid}


def sample():
    """A project with two versions of a made-up SoC clock spec, to try everything out."""
    files = [Path(__file__).parent.parent / "samples" / f"soc_v{n}.pdf" for n in (1, 2)]
    if not all(f.is_file() for f in files):
        raise Problem("The sample files are missing from the folder samples.", 404)
    pid = store.create("Sample: SoC clocking")
    where = store.folder(pid)
    db = store.connect(where)
    with db:
        sid = db.execute("INSERT INTO specs(name, kind) VALUES ('Demo SoC clocks','pdf')").lastrowid
        ids = []
        for n, f in enumerate(files, 1):
            vid = db.execute("INSERT INTO versions(spec_id,label,file_name,path,kind,created,state) VALUES (?,?,?,'','pdf',?,'queued')", (sid, f"v{n}", f.name, time.time())).lastrowid
            db.execute("UPDATE versions SET path=? WHERE id=?", (f"files/V{vid}/{f.name}", vid))
            (where / "files" / f"V{vid}").mkdir(parents=True)
            shutil.copyfile(f, where / "files" / f"V{vid}" / f.name)
            ids.append(vid)
    db.close()
    for n, vid in enumerate(ids, 1):
        enqueue(pid, "load", vid, f"Demo SoC clocks v{n}")
    compare(pid, *ids)
    return pid


def compare(pid, old, new):
    where = store.folder(pid)
    db = store.connect(where)
    a, b = (db.execute("SELECT v.*, s.name FROM versions v JOIN specs s ON s.id=v.spec_id WHERE v.id=?", (v,)).fetchone() for v in (old, new))
    if not a or not b or old == new:
        raise Problem("Pick two different versions.")
    if a["kind"] != b["kind"]:
        raise Problem("Pick two PDFs or two Excel files. A PDF can't be compared with an Excel file.")
    r = db.execute("SELECT id FROM comparisons WHERE old_id=? AND new_id=?", (old, new)).fetchone()
    if r:                                                  # compared before: open that one, with its notes
        job = next((j["id"] for j in busy(pid) if j["kind"] == "compare" and j["number"] == r["id"]), None)
        db.close()
        return {"comparison": r["id"], "job": job}
    with db:
        cid = db.execute("INSERT INTO comparisons(old_id,new_id,created,state) VALUES (?,?,?,'queued')", (old, new, time.time())).lastrowid
    db.close()
    name = lambda r: f"{r['name']} {r['label']}"
    return {"comparison": cid, "job": enqueue(pid, "compare", cid, f"{name(a)} and {name(b)}", old=a["file_name"], new=b["file_name"])}


def clean_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(name.replace("\\", "/")).name)[-150:]


def version(where, vid):
    db = store.connect(where)
    r = db.execute("SELECT v.*, s.name AS spec FROM versions v JOIN specs s ON s.id=v.spec_id WHERE v.id=?", (int(vid),)).fetchone()
    db.close()
    if not r:
        raise Problem("This version no longer exists.", 404)
    return r


def contents(where, vid, q):
    """What was read from a version, a part at a time."""
    db, v = store.connect(where), version(where, vid)
    out = {"tables": [{**t, "columns": json.loads(t["columns"])} for t in rows(db, "SELECT id, name, page, columns, row_count, source FROM tables WHERE version_id=? ORDER BY id", v["id"])]}
    if q.get("table"):
        r = rows(db, "SELECT r.* FROM table_rows r JOIN tables t ON t.id=r.table_id WHERE t.version_id=? AND t.id=? ORDER BY r.seq", v["id"], int(q["table"]))
        out = {"rows": [{"loc": x["loc"], "page": x["page"], "cells": json.loads(x["cells"])} for x in r]}
    elif q.get("find"):
        t = chat.Tools(where, DRAW)
        try:
            out = {"found": t.search(q["find"], v["id"], "any", 60).splitlines()}
        finally:
            t.close()
    else:
        out["texts"] = rows(db, "SELECT page, kind, section, text FROM texts WHERE version_id=? ORDER BY seq", v["id"])
        out["pages"] = rows(db, "SELECT page, holds FROM pages WHERE version_id=? ORDER BY page", v["id"])
    db.close()
    return out


# ---------------------------------------------------------------- diagrams
def sheet(where, v, no):
    """(file, page index) of a page as the diagram extractor saw it: straightened if it was tilted."""
    if not 1 <= no <= v["page_count"]:
        raise Problem("No such page.", 404)
    db = store.connect(where)
    r = db.execute("SELECT sheet FROM pages WHERE version_id=? AND page=?", (v["id"], no)).fetchone()
    db.close()
    return (where / r["sheet"], 0) if r and r["sheet"] else (where / v["path"], no - 1)


def page_info(where, vid, no):
    v = version(where, vid)
    f, i = sheet(where, v, no)
    db = store.connect(where)
    g = db.execute("SELECT graph FROM pages WHERE version_id=? AND page=?", (v["id"], no)).fetchone()
    db.close()
    g = store.unpack(g["graph"]) if g and g["graph"] else None
    with DRAW, pymupdf.open(f) as pdf:
        r = pdf[i].rect
    return {"size": [r.width, r.height], "graph": g and {"blocks": [{k: b.get(k) for k in ("id", "name", "kind", "bbox", "outline")} for b in g["blocks"]],
                                                         "nets": [{"id": n["id"], "segments": n["segments"]} for n in g["nets"]], "kinds": g["kinds"], "issues": g["issues"]}}


def places(where, vid, no, terms):
    """Where these names or values stand on a page: [[x0, y0, x1, y1]] in points, blocks of the diagram first."""
    v = version(where, vid)
    f, i = sheet(where, v, no)
    db = store.connect(where)
    g = db.execute("SELECT graph FROM pages WHERE version_id=? AND page=?", (v["id"], no)).fetchone()
    db.close()
    blocks = store.unpack(g["graph"])["blocks"] if g and g["graph"] else []
    out = []
    with DRAW, pymupdf.open(f) as pdf:
        for t in terms[:12]:
            hit = [b["bbox"] for b in blocks if b["name"] and store.key(b["name"]) == store.key(t)] if store.key(t) else []
            out += (hit or [list(r) for r in pdf[i].search_for(t)])[:4]
    return out


def page_picture(where, vid, no, q):
    """The page, or the part x,y,w,h of it (in points), z pixels per point."""
    v = version(where, vid)
    f, i = sheet(where, v, no)
    with DRAW, pymupdf.open(f) as pdf:
        p = pdf[i]; r = p.rect; clip = r
        if "w" in q:
            x, y, w, h = (float(q[k]) for k in "xywh")
            clip = pymupdf.Rect(x, y, x + w, y + h) & r
            if clip.is_empty:
                raise Problem("Outside the page.")
        z = min(max(float(q.get("z", 1)), .02), 14)
        z = min(z, (24e6 / (clip.width * clip.height)) ** .5, 16000 / max(clip.width, clip.height))
        return p.get_pixmap(matrix=pymupdf.Matrix(z, z), clip=clip, alpha=False).tobytes("png")


def save_diagrams(where, vid, pages):
    """The files of the diagram extractor, for the pages given or all that were read. Returns (folder, its name)."""
    from diagram_extractor import pipeline
    v = version(where, vid)
    db = store.connect(where); graphs = ingest.graphs_of(db, v["id"]); db.close()
    if pages != "all":
        graphs = {n: g for n, g in graphs.items() if n in set(pipeline.parse_pages(pages, v["page_count"]))}
    if not graphs:
        raise Problem("Nothing was read on these pages yet. Press Find connections first.")
    name = f"{Path(v['file_name']).stem}_{'all' if pages == 'all' else 'p' + '_'.join(re.sub(',', ' ', pages).split())}"
    to = where / "exports" / clean_name(name)
    with DRAW:
        docs = [pymupdf.open(sheet(where, v, n)[0]) for n in sorted(graphs)]
        try:
            shutil.rmtree(to, ignore_errors=True)
            pipeline.save(ingest.joined(graphs), [d[sheet(where, v, n)[1]] for d, n in zip(docs, sorted(graphs))], to)
        finally:
            for d in docs:
                d.close()
    return to


def zipped(d):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(d.iterdir()):
            z.write(f, f"{d.name}/{f.name}")
    return b.getvalue()


def show_folder(path):
    if sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- results of a comparison
def comparison(where, cid):
    db = store.connect(where)
    r = db.execute("""SELECT c.*, a.file_name AS old, b.file_name AS new, a.path AS old_path, b.path AS new_path, a.label AS old_label, b.label AS new_label, a.kind AS kind,
                      sa.name AS old_spec, sb.name AS new_spec FROM comparisons c JOIN versions a ON a.id=c.old_id JOIN versions b ON b.id=c.new_id
                      JOIN specs sa ON sa.id=a.spec_id JOIN specs sb ON sb.id=b.spec_id WHERE c.id=?""", (int(cid),)).fetchone()
    db.close()
    if not r or r["state"] != "done":
        raise Problem("This comparison has no result.", 404)
    return r


def source(where, r, side):
    return where / r[f"{side}_path"]


def pieces(a, b):
    """[[same | cut | new, words], ...] for two texts."""
    x, y = re.findall(r"\s+|[^\s]+", a), re.findall(r"\s+|[^\s]+", b)
    if len(x) * len(y) > 4_000_000:
        return [["cut", a], ["new", b]]
    out = []
    for op, i, j, k, l in SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(["same", "".join(x[i:j])]); continue
        if i < j:
            out.append(["cut", "".join(x[i:j])])
        if k < l:
            out.append(["new", "".join(y[k:l])])
    return out


def result(where, row):
    r = store.unpack(row["result"])
    for c in r["changes"]:
        c.pop("image", None)
        for f in c["fields"]:
            if isinstance(f["old"], str) and isinstance(f["new"], str) and c["scope"] != "figure":
                f["pieces"] = pieces(f["old"], f["new"])
    return {**r, "run": {k: row[k] for k in ("id", "old", "new", "old_id", "new_id", "old_label", "new_label", "old_spec", "new_spec", "created", "seconds", "kind", "reviewed")}, "marks": json.loads(row["marks"])}


def save_marks(where, cid, marks):
    clean = {}
    for k, m in marks.items():
        if re.fullmatch(r"\d+(\.\d+)?", k) and isinstance(m, dict):
            m = {"done": bool(m.get("done")), "flag": bool(m.get("flag")), "note": str(m.get("note") or "")[:4000]}
            if any(m.values()):
                clean[k] = m
    db = store.connect(where)
    with SAVE, db:
        db.execute("UPDATE comparisons SET marks=?, reviewed=? WHERE id=?", (json.dumps(clean), sum(m["done"] for m in clean.values()), int(cid)))
    db.close()


def export(where, row):
    r = store.unpack(row["result"])
    changes = [Change(**{**c, "fields": [FieldChange(**f) for f in c["fields"]]}) for c in r["changes"]]
    for c in changes:                                      # a picture that is gone must not stop the report
        c.image = c.image if c.image and Path(c.image).is_file() else ""
    path = where / f"C{row['id']}" / "export.xlsx"
    path.parent.mkdir(exist_ok=True)
    write_excel(path, changes, r["sheets"], r["warnings"], json.loads(row["marks"]) or None)
    return path, f"{Path(row['old']).stem} vs {Path(row['new']).stem}.xlsx"


# ---------------------------------------------------------------- pictures, drawn from the PDFs on request
def _png(img, color):
    """color: tint for the overlay. Black ink becomes the colour, white stays white."""
    if color is None:
        ok, b = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_PNG_COMPRESSION, 3])
    else:
        g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
        t = np.stack([255 - (1 - g) * (255 - c) for c in color[::-1]], 2).astype(np.uint8)
        ok, b = cv2.imencode(".png", t, [cv2.IMWRITE_PNG_COMPRESSION, 3])
    return b.tobytes()


def _pixels(page, dpi, clip=None):
    p = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
    return np.frombuffer(p.samples, np.uint8).reshape(p.h, p.stride)[:, :p.w * 3].reshape(p.h, p.w, 3)


def picture(where, r, side, tint, view=None, page=0):
    """A figure on its shared canvas, or a whole page."""
    d = where / f"C{r['id']}" / "cache"; d.mkdir(parents=True, exist_ok=True)
    name = f"{side}_{int(tint)}_" + (f"f{view[0]}" if view else f"p{page}")
    f = d / f"{name}.png"
    if f.is_file():
        return f.read_bytes()
    with DRAW, pymupdf.open(source(where, r, side)) as pdf:
        if view:
            v = view[1]; W, H = v["size"]; s = v.get(side)
            if not s:
                raise Problem("Not in this version.", 404)
            k = min(1, (26e6 / (W * H)) ** .5, 15000 / max(W, H))
            dpi = max(20, int(v["dpi"] * k)); k = dpi / v["dpi"]
            got = _pixels(pdf[s["page"]], dpi, pymupdf.Rect(s["bbox"]))
            img = np.full((round(H * k), round(W * k), 3), 255, np.uint8)
            x, y = round(s["off"][0] * k), round(s["off"][1] * k)
            h, w = min(got.shape[0], img.shape[0] - y), min(got.shape[1], img.shape[1] - x)
            img[y:y + h, x:x + w] = got[:h, :w]
        else:
            if not 0 <= page < len(pdf):
                raise Problem("No such page.", 404)
            r = pdf[page].rect
            img = _pixels(pdf[page], int(min(170, 72 * (12e6 / (r.width * r.height)) ** .5)))
    out = _png(img, (RED if side == "old" else BLUE) if tint else None)
    f.write_bytes(out)
    return out


def locate(where, pair, i):
    """Pages to show for a text or table change, with the changed place marked."""
    c = store.unpack(pair["result"])["changes"][i]; out = {}
    for side in ("old", "new"):
        ref = c[f"{side}_ref"]
        if not ref or not (ref.startswith("p.") or ref == "every page"):
            continue
        n = int(ref[2:]) - 1 if ref.startswith("p.") else 0
        with DRAW, pymupdf.open(source(where, pair, side)) as pdf:
            page = pdf[n]; r = page.rect; hits = []
            if c["scope"] in ("text", "note") or c["scope"] == "table":
                f = c["fields"][0] if c["fields"] else None
                text = str(f[side]) if f else str((c["detail"] or {}).get("Text", "")) if isinstance(c["detail"], dict) else c["label"]
                hits = page.search_for(text[:600]) if text else []
                if not hits:                               # e.g. a sentence that runs onto the next page
                    w = text.split()
                    hits = page.search_for(" ".join(w[:7])) if w else []
            elif c["scope"] in ("row", "column"):
                key = c["label"].split(" | ")[0]
                want = [str(f[side]) for f in c["fields"] if f[side]] or [str(v) for v in c["detail"].values()][:3] \
                    if c["scope"] == "row" else []
                words = page.get_text("words"); best = None
                for h in page.search_for(key):
                    row = [w for w in words if abs((w[1] + w[3]) - (h.y0 + h.y1)) < h.height]
                    line = " ".join(w[4] for w in row)
                    score = sum(v in line for v in want)
                    if row and (best is None or score > best[0]):
                        best = (score, pymupdf.Rect(min(w[0] for w in row), min(w[1] for w in row),
                                                    max(w[2] for w in row), max(w[3] for w in row)))
                hits = [best[1]] if best else []
            hits = [h * page.rotation_matrix for h in hits]
            out[side] = {"page": n, "size": [r.width, r.height], "boxes":
                         [[(h.x0 - 3) / r.width, (h.y0 - 2) / r.height, (h.x1 + 3) / r.width, (h.y1 + 2) / r.height] for h in hits]}
    return out


# ---------------------------------------------------------------- web server
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AURION"

    def log_message(self, *a):
        pass

    def reply(self, body=b"", kind="application/json", code=200, headers=()):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("X-Content-Type-Options", "nosniff"),
                     ("Referrer-Policy", "no-referrer"), ("X-Frame-Options", "DENY"),
                     ("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; style-src 'self' 'unsafe-inline'"),
                     *headers):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, url):
        """Only pages opened with this session's key, and only through this computer's own address."""
        host = self.headers.get("Host", "")
        if host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return False
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != host:
            return False
        key = parse_qs(url.query).get("key", [""])[0]
        if url.path == "/" and key and hmac.compare_digest(key.encode(), self.server.key.encode()):
            self.reply(b"", "text/plain", 303, [("Location", "/"), ("Set-Cookie",
                       f"specgpt_{self.server.server_port}={self.server.key}; HttpOnly; SameSite=Strict; Path=/")])
            return None
        jar = dict(c.strip().split("=", 1) for c in self.headers.get("Cookie", "").split(";") if "=" in c)
        return hmac.compare_digest(jar.get(f"specgpt_{self.server.server_port}", "").encode(), self.server.key.encode())

    def handle_any(self):
        self.left = int(self.headers.get("Content-Length") or 0)
        try:
            url = urlparse(self.path)
            ok = self.allowed(url)
            if ok is None:
                return
            if not ok:
                raise Problem("Open AURION with the full link shown in the terminal.", 403)
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            self.route(self.command, [unquote(p) for p in url.path.strip("/").split("/")], q)
        except Problem as e:
            self.drain(); self.reply({"error": str(e)}, code=e.code)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (KeyError, ValueError) as e:
            self.drain(); self.reply({"error": str(e.args[0]) if e.args else "Not found."}, code=404 if isinstance(e, KeyError) else 400)
        except Exception as e:
            traceback.print_exc()
            self.drain(); self.reply({"error": f"{type(e).__name__}: {e}"}, code=500)

    do_GET = do_PUT = do_POST = do_DELETE = handle_any

    def drain(self):
        if self.left:                                      # unread upload: don't reuse the connection
            self.close_connection = True

    def body(self):
        if self.left > 20_000_000:
            raise Problem("Too much data.", 413)
        b = self.rfile.read(self.left); self.left = 0
        return json.loads(b or b"{}")

    def save_body(self, path):
        with open(path, "wb") as f:
            while self.left:
                part = self.rfile.read(min(1 << 20, self.left))
                if not part:
                    raise Problem("The upload was cut off. Try again.")
                f.write(part); self.left -= len(part)

    def file(self, data, name, kind):
        self.reply(data, kind, headers=[("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")])

    def png(self, data):
        self.reply(data, "image/png", headers=[("Cache-Control", "private, max-age=86400")])

    def route(self, method, p, q):
        if method == "GET" and p[0] != "api":
            f = WEB / (p[0] or "index.html")
            if len(p) > 1 or f.parent != WEB or not f.is_file():
                raise Problem("Not found.", 404)
            return self.reply(f.read_bytes(), TYPES[f.suffix], headers=[("Cache-Control", "no-cache")])
        match (method, *p[1:]):
            case ("GET", "home"):
                return self.reply({"projects": store.projects(), "ai": chat.state(), "folder": str(store.HOME)})
            case ("POST", "projects"):
                name = str(self.body().get("name") or "").strip()[:80]
                if not name:
                    raise Problem("Give the project a name.")
                return self.reply({"id": store.create(name)})
            case ("POST", "sample"):
                return self.reply({"id": sample()})
            case ("GET" | "POST" | "PUT" | "DELETE", "p", pid, *rest):
                return self.project(method, pid, store.folder(pid), rest, q)
        raise Problem("Not found.", 404)

    def project(self, method, pid, where, rest, q):
        match (method, *rest):
            case ("GET",):
                self.reply(overview(pid))
            case ("PUT",):
                name = str(self.body().get("name") or "").strip()[:80]
                if name:
                    store.write_json(where / "project.json", {**store.info(pid), "name": name})
                self.reply({})
            case ("DELETE",):
                for j in busy(pid):
                    stop(j)
                end = time.time() + 10
                while any(j["proc"] for j in JOBS.values() if j["project"] == pid) and time.time() < end:
                    time.sleep(.05)
                for k in [k for k, j in JOBS.items() if j["project"] == pid]:
                    JOBS.pop(k)
                (where / "project.json").unlink(); shutil.rmtree(where, ignore_errors=True); self.reply({})
            case ("GET", "guess"):
                file = clean_name(q.get("file", ""))
                kind = "pdf" if Path(file).suffix.lower() in PICTURES else KINDS.get(Path(file).suffix.lower())
                db = store.connect(where); spec, name, label = store.guess(db, file, kind); db.close()
                self.reply({"spec": spec, "name": name, "label": label, "kind": kind})
            case ("GET", "find"):
                t = chat.Tools(where, DRAW)
                try:
                    self.reply({"found": t.search(q.get("words", ""), None, "any", 60).splitlines()})
                finally:
                    t.close()
            case ("POST", "files"):
                self.reply(add_file(pid, self, q))
            case ("POST", "compare"):
                b = self.body(); self.reply(compare(pid, int(b["old"]), int(b["new"])))
            case ("GET", "jobs"):
                self.reply({"jobs": [shown_job(j) for j in JOBS.values() if j["project"] == pid]})
            case ("POST", "jobs", job, ("stop" | "forget") as what) if JOBS.get(job, {}).get("project") == pid:
                stop(JOBS[job]) if what == "stop" else JOBS.pop(job) if JOBS[job]["state"] not in ("queued", "running") else None
                self.reply({})
            case ("POST", "open"):
                show_folder(where / "exports" / clean_name(q["export"]) if q.get("export") else where); self.reply({})
            case (_, "v", vid, *more):
                self.one_version(method, pid, where, int(vid), more, q)
            case (_, "c", cid, *more):
                self.one_comparison(method, pid, where, int(cid), more, q)
            case (_, "chats", *more):
                self.chats(method, pid, where, more)
            case _:
                raise Problem("Not found.", 404)

    def one_version(self, method, pid, where, vid, rest, q):
        match (method, *rest):
            case ("PUT",):
                b, db = self.body(), store.connect(where)
                with SAVE, db:
                    if str(b.get("label") or "").strip():
                        db.execute("UPDATE versions SET label=? WHERE id=?", (str(b["label"]).strip()[:40], vid))
                    if str(b.get("spec_name") or "").strip():
                        db.execute("UPDATE specs SET name=? WHERE id=(SELECT spec_id FROM versions WHERE id=?)", (str(b["spec_name"]).strip()[:120], vid))
                db.close(); self.reply({})
            case ("DELETE",):
                db = store.connect(where)
                pairs = [r[0] for r in db.execute("SELECT id FROM comparisons WHERE old_id=? OR new_id=?", (vid, vid))]
                if any(j["kind"] != "compare" and j["number"] == vid or j["kind"] == "compare" and j["number"] in pairs for j in busy(pid)):
                    db.close(); raise Problem("This version is being worked on. Stop that first.")
                with SAVE, db:
                    store.drop_version(where, db, vid)
                db.close(); self.reply({})
            case ("GET", "contents"):
                self.reply(contents(where, vid, q))
            case ("GET", "file"):
                v = version(where, vid); self.file((where / v["path"]).read_bytes(), v["file_name"] if Path(v["file_name"]).suffix == Path(v["path"]).suffix else Path(v["path"]).name, "application/octet-stream")
            case ("GET", "diagrams"):
                db = store.connect(where); r = db.execute("SELECT result FROM diagrams WHERE version_id=?", (vid,)).fetchone(); db.close()
                self.reply(store.unpack(r["result"]) if r else {"connections": [], "blocks": [], "pages": []})
            case ("POST", "diagrams"):
                from diagram_extractor.pipeline import parse_pages
                v = version(where, vid)
                if v["kind"] != "pdf" or v["state"] != "done":
                    raise Problem("This version can't be read for diagrams now.")
                text = str(self.body().get("pages") or "")
                if not text.strip():
                    raise Problem("Type the page numbers first, for example 5 or 5,17,84-86.")
                try:
                    pages = parse_pages(text, v["page_count"])
                except ValueError as e:
                    raise Problem(f"{str(e)[0].upper()}{str(e)[1:]}.")
                self.reply({"job": enqueue(pid, "diagrams", vid, f"{v['spec']} {v['label']}", ",".join(map(str, pages)))})
            case ("GET", "page", no):
                self.reply(page_info(where, vid, int(no)))
            case ("GET", "page", no, "places"):
                self.reply({"places": places(where, vid, int(no), [t for t in q.get("terms", "").split("|") if len(t) > 1])})
            case ("GET", "page", no, "picture"):
                self.png(page_picture(where, vid, int(no), q))
            case ("GET", "export"):
                d = save_diagrams(where, vid, q.get("pages") or "all"); self.file(zipped(d), d.name + ".zip", "application/zip")
            case _:
                raise Problem("Not found.", 404)

    def one_comparison(self, method, pid, where, cid, rest, q):
        if method == "DELETE" and not rest:
            for j in busy(pid):
                if j["kind"] == "compare" and j["number"] == cid:
                    stop(j)
            db = store.connect(where)
            with SAVE, db:
                store.drop_comparison(where, db, cid)
            db.close(); return self.reply({})
        r = comparison(where, cid)
        match (method, *rest):
            case ("GET", "result"):
                self.reply(result(where, r))
            case ("PUT", "marks"):
                save_marks(where, cid, self.body()); self.reply({})
            case ("GET", "locate", i):
                self.reply(locate(where, r, int(i)))
            case ("GET", "figure", i, ("old" | "new") as side):
                self.png(picture(where, r, side, "tint" in q, (int(i), store.unpack(r["result"])["changes"][int(i)]["view"])))
            case ("GET", "page", n, ("old" | "new") as side):
                self.png(picture(where, r, side, "tint" in q, page=int(n)))
            case ("GET", "export"):
                f, name = export(where, r)
                self.file(f.read_bytes(), name, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            case _:
                raise Problem("Not found.", 404)

    def chats(self, method, pid, where, rest):
        db = store.connect(where)
        try:
            if method == "POST" and rest in ([], [""]):
                with db:
                    cid = db.execute("INSERT INTO chats(title,created) VALUES ('New chat',?)", (time.time(),)).lastrowid
                return self.reply({"id": cid})
            cid = int(rest[0])
            if not db.execute("SELECT 1 FROM chats WHERE id=?", (cid,)).fetchone():
                raise Problem("This chat no longer exists.", 404)
            live = chat.LIVE.get((pid, cid))
            match (method, *rest[1:]):
                case ("GET",):
                    m = [{**r, "cites": json.loads(r["cites"]), "steps": json.loads(r["steps"])} for r in rows(db, "SELECT role, text, cites, steps, model FROM messages WHERE chat_id=? ORDER BY id", cid)]
                    self.reply({"messages": m, "live": live and {k: live.get(k) for k in ("state", "steps", "text", "error", "question", "model")}})
                case ("POST", "ask"):
                    text = str(self.body().get("text") or "").strip()[:20000]
                    if not text:
                        raise Problem("Type a question first.")
                    if not chat.config()["api_key"]:
                        raise Problem(f"No API key yet. Put it in {chat.CONFIG}, next to \"api_key\".")
                    chat.ask(pid, cid, text, DRAW); self.reply({})
                case ("POST", "stop"):
                    if live:
                        live["stop"] = True
                    self.reply({})
                case ("DELETE",):
                    if live:
                        live["stop"] = True
                    with db:
                        db.execute("DELETE FROM chats WHERE id=?", (cid,))
                    self.reply({})
                case _:
                    raise Problem("Not found.", 404)
        finally:
            db.close()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"                  # on Windows this would let two copies share a port


def make_server(port=0, key=None):
    s = Server(("127.0.0.1", port), Handler)
    if not any(t.name == "jobs" for t in threading.enumerate()):
        threading.Thread(target=worker, daemon=True, name="jobs").start()
    s.key = key or secrets.token_urlsafe(18)
    return s


def serve(port=8765, browser=True):
    store.HOME.mkdir(parents=True, exist_ok=True)
    for p in store.projects():
        store.tidy(p["id"])
    try:
        s = make_server(port)
    except OSError:
        s = make_server(0)                                 # port taken: use any free one
    link = f"http://127.0.0.1:{s.server_port}/?key={s.key}"
    print(f"AURION is running. Open this link if your browser doesn't:\n  {link}\nPress Ctrl+C to stop.", flush=True)
    if browser:
        threading.Timer(0.4, webbrowser.open, [link]).start()
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for j in list(JOBS.values()):
            stop(j)
