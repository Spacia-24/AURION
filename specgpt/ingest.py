"""Reads a spec into the project database, reads diagrams, and stores comparisons.

Text, ruled tables, Excel sheets: pdf_parser.py and excel_parser.py. Diagrams, scanned pages: diagram_extractor."""
import copy
import json
import os
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
import pymupdf as fitz
from . import store
from .diff import PICTURES, compare_documents, parse
from .model import Cell, Document, Figure, Item, Table
from .store import key, pack, unpack


# ---------------------------------------------------------------- a Document in the database
def document_to(doc):
    d = asdict(doc)
    d.pop("graphs")
    return pack(d)


def document_from(blob, path, graphs):
    d = unpack(blob)
    item = lambda i: Item(i["kind"], i["loc"], {k: Cell(**c) for k, c in i["fields"].items()}, i["label"])
    return Document(str(path), d["kind"], [Table(t["name"], t["columns"], [item(r) for r in t["rows"]], [item(r) for r in t["notes"]], t["n_cells"]) for t in d["tables"]],
                    [item(i) for i in d["text"]],
                    [Figure(f["name"], f["page"], tuple(f["bbox"]), [(w, tuple(b)) for w, b in f["words"]], f["captioned"]) for f in d["figures"]], d["warnings"], graphs)


# ---------------------------------------------------------------- diagrams
def _one(path, no):
    """(what was read on the page, the page as a PDF if it had to be straightened)."""
    from diagram_extractor.pipeline import _extract
    with fitz.open(path) as doc:
        try:
            g, page = _extract(doc[no - 1])
            sheet = page.parent.tobytes() if g["straightened_deg"] else None
        except Exception as e:                             # one damaged page must not stop the others
            page = doc[no - 1]
            g = {"page_size_pt": list(page.rect.br), "blocks": [], "nets": [], "other_text": [], "tables": [], "text": [], "mode": "failed", "seconds": 0,
                 "straightened_deg": 0, "kinds": ["could not be read"], "issues": [{"type": "page_failed", "x": 20, "y": 20, "detail": f"{type(e).__name__}: {e}"}]}
            sheet = None
    g["page"] = no
    return json.loads(json.dumps(g, default=float)), sheet


def read_diagrams(path, pages, tick):
    out, cores = {}, min(4, os.cpu_count() or 1)           # each may hold a large picture
    tick(pages[0] if pages else 0, 0, len(pages))
    if len(pages) < 6 or cores < 2:
        for i, no in enumerate(pages):
            tick(no, i, len(pages))
            out[no] = _one(path, no)
    else:
        with ProcessPoolExecutor(cores) as pool:
            for i, (no, got) in enumerate(zip(pages, pool.map(_one, [path] * len(pages), pages))):
                out[no] = got
                tick(no, i + 1, len(pages))
    return out


def joined(graphs):
    """The connections of these pages, signals that continue on another page included."""
    from diagram_extractor import link
    pages = [copy.deepcopy(graphs[n]) for n in sorted(graphs)]
    r = {"pages": pages, "connections": link.connections(pages)}
    r["blocks"] = link.by_block(pages, r["connections"])
    return r


def graphs_of(db, vid):
    return {r["page"]: unpack(r["graph"]) for r in db.execute("SELECT page, graph FROM pages WHERE version_id=? AND graph IS NOT NULL", (vid,))}


def _keep_diagrams(where, db, vid, found):
    for no, (g, sheet) in found.items():
        name = None
        if sheet:
            name = f"files/V{vid}/sheet_{no}.pdf"
            (Path(where) / name).write_bytes(sheet)
        db.execute("UPDATE pages SET graph=?, sheet=?, holds=? WHERE version_id=? AND page=?", (pack(g), name, ", ".join(g["kinds"]), vid, no))
    r = joined(graphs_of(db, vid))
    for t in ("blocks", "connections"):
        db.execute(f"DELETE FROM {t} WHERE version_id=?", (vid,))
    db.execute("DELETE FROM search WHERE version_id=? AND kind IN ('block','connection')", (vid,))
    names = {(b["page"], b["block_id"]): b["block"] for b in r["blocks"]}
    for g in r["pages"]:
        for b in g["blocks"]:
            if b["kind"] in ("port", "offpage"):
                continue
            name = b["name"] or names.get((g["page"], b["id"])) or f"{b['kind']}_{b['id']}"
            db.execute("INSERT INTO blocks VALUES (?,?,?,?,?,?,?)", (vid, g["page"], b["id"], name, key(name), b["kind"], b.get("inside")))
            db.execute("INSERT INTO search VALUES (?,?,?,?,?,?)", (f"{name} {b.get('inside') or ''}", "block", vid, None, f"V{vid} p.{g['page']}", "Block in a diagram"))
    for e in r["connections"]:
        db.execute("INSERT INTO connections VALUES (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
            vid, e["signal"], key(e["signal"]), e["from_page"], e["from_block"], e["from_id"], e["from_port"],
            e["to_page"], e["to_block"], e["to_id"], e["to_port"], e["width"], e["direction"], e["status"], e["check"]))
        db.execute("INSERT INTO search VALUES (?,?,?,?,?,?)", (
            f"{e['signal'] or ''}: {e['from_block']} {e['from_port'] or ''} to {e['to_block']} {e['to_port'] or ''}", "connection", vid, None,
            f"V{vid} p.{e['from_page']}", "Connection in a diagram"))
    db.execute("INSERT OR REPLACE INTO diagrams VALUES (?,?)", (vid, pack({"connections": r["connections"], "blocks": r["blocks"], "pages": [
        {"page": g["page"], "kinds": g["kinds"], "blocks": len(g["blocks"])} for g in r["pages"]]})))
    return r


# ---------------------------------------------------------------- jobs
def prepare(path):
    """Pictures become a PDF, turned pages get their coordinates the right way up. Returns the file to work with."""
    path = Path(path)
    if path.suffix.lower() in PICTURES:
        to = path.with_suffix(".pdf")
        try:
            with fitz.open(path) as d:
                to.write_bytes(d.convert_to_pdf())
        except Exception as e:
            raise ValueError(f"{path.name} couldn't be opened. It may be damaged or not really a picture") from e
        return to
    if path.suffix.lower() == ".pdf":
        try:
            d = fitz.open(path)
        except RuntimeError as e:
            raise ValueError(f"{path.name} couldn't be opened. It may be damaged or not really a PDF") from e
        with d:
            if d.needs_pass:
                raise ValueError(f"{path.name} is password protected. Save a copy without the password and try again")
            if not len(d):
                raise ValueError(f"{path.name} has no pages")
            if any(p.rotation for p in d):
                for p in d:
                    p.remove_rotation()
                to = path.with_name("upright_" + path.name)
                d.save(to)
                return to
    return path


def shown(c):
    return c.value if c.value not in (None, "") else (c.formula or "")


def load(where, vid, say):
    """A new file: read everything in it into the database."""
    t0 = time.time()
    where = Path(where)
    db = store.connect(where)
    row = db.execute("SELECT * FROM versions WHERE id=?", (vid,)).fetchone()
    try:
        path = prepare(where / row["path"])
    except RuntimeError as e:
        raise ValueError(f"{row['file_name']} couldn't be opened. It may be damaged") from e
    doc = parse(path, lambda n, of: say("text", n, of))
    clean = lambda s: str(s).replace("[", "(").replace("]", ")")
    found, pages, notes = {}, 0, list(doc.warnings)
    if doc.kind == "pdf":
        with fitz.open(path) as pdf:
            pages = len(pdf)
            layout = [p.get_text(sort=True) for p in pdf]
            big = [p.rect.get_area() for p in pdf]
            blank = [n + 1 for n, p in enumerate(pdf) if not layout[n].strip()]
        drawn = {f.page + 1 for f in doc.figures if (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]) > .02 * big[f.page]}
        found = read_diagrams(str(path), sorted(drawn | set(blank)), lambda no, n, of: say("diagrams", n, of))
        if blank:
            notes.append(f"{len(blank)} page{'s have' if len(blank) > 1 else ' has'} no text layer. The text was read from the picture, so check important values on the page")
    say("save", 0, 1)
    with db:
        if doc.kind == "pdf":
            db.executemany("INSERT INTO pages VALUES (?,?,?,?,NULL,NULL)", [(vid, n + 1, "text" if layout[n].strip() else "", layout[n]) for n in range(pages)])
        seq = 0

        def text(page, kind, section, value, cite, search=True):
            nonlocal seq
            seq += 1
            db.execute("INSERT INTO texts VALUES (NULL,?,?,?,?,?,?)", (vid, seq, page, kind, section, value))
            if search:
                db.execute("INSERT INTO search VALUES (?,?,?,?,?,?)", (value, kind, vid, None, cite, section))

        def table(name, page, columns, rows, source):
            """rows: [(page, where, {column: value})]"""
            tid = db.execute("INSERT INTO tables VALUES (NULL,?,?,?,?,?,?)", (vid, name, page, json.dumps(columns, ensure_ascii=False), len(rows), source)).lastrowid
            for i, (p, loc, cells) in enumerate(rows):
                db.execute("INSERT INTO table_rows VALUES (NULL,?,?,?,?,?)", (tid, i, p, loc, json.dumps(cells, ensure_ascii=False, default=str)))
                cite = f"V{vid} p.{p}" if doc.kind == "pdf" else f"V{vid} {clean(name)} {loc}"
                db.execute("INSERT INTO search VALUES (?,?,?,?,?,?)", (" | ".join(f"{k}: {v}" for k, v in cells.items()), "table row", vid, None, cite, f"{name} (table {tid})"))
        at = lambda loc: int(loc[2:]) if loc.startswith("p.") else None
        for i in doc.text:
            text(at(i.loc), "header" if i.loc == "every page" else i.kind, i.label, str(i.fields["Text"].value), f"V{vid} {i.loc if at(i.loc) else 'p.1'}")
        for f in doc.figures:
            words = " ".join(w for w, _ in f.words)
            text(f.page + 1, "figure", f.name, f"{f.name}. Labels in the drawing: {words or '(none readable as text)'}", f"V{vid} p.{f.page + 1}")
        for t in doc.tables:
            for n in t.notes:
                text(None, "note", t.name, " | ".join(str(shown(c)) for c in n.fields.values()), f"V{vid} {clean(t.name)} {n.loc}")
            rows = [(at(r.loc), r.loc, {c: str(shown(x)) + (" (struck out)" if x.strike else "") + (f" (comment: {x.comment})" if x.comment else "")
                                        for c, x in r.fields.items() if not x.blank}) for r in t.rows]
            table(t.name, rows[0][0] if rows else None, t.columns, rows, "ruled table" if doc.kind == "pdf" else "sheet")
        for no in [n for n in found if doc.kind == "pdf" and n in blank]:      # only a picture: text and tables as the diagram extractor read them
            g = found[no][0]
            for line in g["text"]:
                if line.strip():
                    text(no, "read from picture", "", " ".join(line.split()), f"V{vid} p.{no}")
            db.execute("UPDATE pages SET layout=? WHERE version_id=? AND page=?", ("\n".join(g["text"]), vid, no))
            for k, t in enumerate(g["tables"], 1):
                head = [c or f"Column {n + 1}" for n, c in enumerate(t["rows"][0])] if t["rows"] else []
                head = [c if head.index(c) == n else f"{c} #{n + 1}" for n, c in enumerate(head)]
                table(f"Table {k} on page {no}", no, head, [(no, f"p.{no}", {c: v for c, v in zip(head, r) if v}) for r in t["rows"][1:]], "read from picture")
        if doc.kind == "pdf":
            _keep_diagrams(where, db, vid, found)
        notes += _related(db, vid, doc)
        db.execute("UPDATE versions SET state='done', path=?, kind=?, page_count=?, warnings=?, doc=?, seconds=? WHERE id=?",
                   (str(path.relative_to(where)).replace("\\", "/"), doc.kind, pages, json.dumps(notes), document_to(doc), round(time.time() - t0, 1), vid))
    db.close()


def _related(db, vid, doc):
    """Does this file really belong to the spec it was filed under? Told from the content, not the name."""
    def lines(v):
        q = "SELECT text FROM texts WHERE version_id=? AND kind IN ('text','heading','caption')"
        r = "SELECT cells FROM table_rows JOIN tables ON tables.id=table_id WHERE version_id=?"
        return {x[0] for x in db.execute(q, (v,)) if len(x[0]) > 15} | {x[0] for x in db.execute(r, (v,)) if len(x[0]) > 15}
    mine = lines(vid)
    if len(mine) < 12:
        return []
    spec = db.execute("SELECT spec_id FROM versions WHERE id=?", (vid,)).fetchone()[0]
    out, same = [], {}
    for r in db.execute("SELECT v.id, v.label, v.spec_id, s.name FROM versions v JOIN specs s ON s.id=v.spec_id WHERE v.id!=? AND v.state='done' AND v.kind=?", (vid, doc.kind)).fetchall():
        theirs = lines(r["id"])
        if len(theirs) >= 12:
            same[r["id"]] = (len(mine & theirs) / min(len(mine), len(theirs)), r)
    own = [s for s, r in same.values() if r["spec_id"] == spec]
    other = max(((s, r) for s, r in same.values() if r["spec_id"] != spec), key=lambda q: q[0], default=None)
    if own and max(own) < .1:
        out.append("This file shares almost no text with the other versions of this spec. Is it filed under the right one?")
    if other and other[0] > .5 and (not own or other[0] > max(own)):
        out.append(f"{other[0]:.0%} of the text is also in {other[1]['name']} {other[1]['label']}. If this is another version of it, compare the two")
    return out


def reread(where, vid, pages, say):
    """"Find connections" on chosen pages."""
    db = store.connect(where)
    row = db.execute("SELECT * FROM versions WHERE id=?", (vid,)).fetchone()
    found = read_diagrams(str(Path(where) / row["path"]), pages, lambda no, n, of: say("diagrams", n, of, page=no))
    say("save", 0, 1)
    with db:
        r = _keep_diagrams(where, db, vid, found)
    db.close()
    mine = set(pages)
    c = [e for e in r["connections"] if mine & {e["from_page"], e["to_page"]}]
    holds = sorted({k for no in pages for k in found[no][0].get("kinds", [])} - {"diagram"})
    return {"connections": len(c), "check": sum(e["status"] != "ok" for e in c), "blocks": sum(len(found[no][0]["blocks"]) for no in pages), "holds": holds,
            "page": min(pages)}


def compare_versions(where, cid, say):
    t0 = time.time()
    where = Path(where)
    db = store.connect(where)
    row = db.execute("SELECT * FROM comparisons WHERE id=?", (cid,)).fetchone()
    if not row:
        raise ValueError("One of the two files could not be read, so there is nothing to compare")
    docs = []
    for v in (row["old_id"], row["new_id"]):
        r = db.execute("SELECT * FROM versions WHERE id=?", (v,)).fetchone()
        if not r or r["state"] != "done":
            raise ValueError("One of the two versions could not be read, so there is nothing to compare")
        docs.append(document_from(r["doc"], where / r["path"], graphs_of(db, v)))
    if docs[0].kind != docs[1].kind:
        raise ValueError("Compare PDF with PDF or Excel with Excel, not a mix")
    changes, info, warnings = compare_documents(docs[0], docs[1], str(where / f"C{cid}" / "figures"), say)
    result = json.loads(json.dumps({"sheets": info, "warnings": warnings, "changes": [c.to_dict() for c in changes]}, default=str, ensure_ascii=False))
    save_result(db, cid, result, round(time.time() - t0, 1))
    db.close()


def units(changes):
    """What a reviewer ticks off: each line of a figure, otherwise each change."""
    for i, c in enumerate(changes):
        if c["scope"] == "figure" and c["fields"]:
            yield from ((f"{i}.{k}", c["status"]) for k in range(len(c["fields"])))
        else:
            yield str(i), c["status"]


def say_value(v):
    if isinstance(v, list):
        return "; ".join(say_value(x) for x in v)
    if isinstance(v, dict):
        return ", ".join(f"{k}: {say_value(x)}" for k, x in v.items())
    return "" if v is None else str(v)


def say_change(c):
    """A change in one line of text, for questions and the search."""
    if c["fields"]:
        return "; ".join(f"{f['column']}: {say_value(f['old']) or '(empty)'} -> {say_value(f['new']) or '(empty)'}" for f in c["fields"])
    return say_value(c["detail"]) or ("same content, moved" if c["status"] == "moved" else "")


def save_result(db, cid, result, seconds):
    with db:
        for i, c in enumerate(result["changes"]):
            what = say_change(c)
            db.execute("INSERT INTO changes VALUES (?,?,?,?,?,?,?,?,?)", (cid, i, c["status"], c["scope"], c["sheet"], c["label"], c["old_ref"], c["new_ref"], what))
            db.execute("INSERT INTO search VALUES (?,?,?,?,?,?)", (f"{c['label']} {what}", "change", None, cid, f"C{cid} #{i}", f"{c['status']} {c['scope']} in {c['sheet']}"))
        db.execute("UPDATE comparisons SET state='done', seconds=?, counts=?, result=? WHERE id=?",
                   (seconds, json.dumps(Counter(s for _, s in units(result["changes"]))), pack(result), cid))
