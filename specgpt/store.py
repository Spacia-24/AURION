"""One project = one folder with one SQLite database (project.db) and the files it was made from.

    specs -> versions -> pages, texts, tables, table_rows, blocks, connections
    comparisons (two versions) -> changes
    chats -> messages
    search: full-text index over everything a question can be about"""
import json
import os
import re
import secrets
import shutil
import sqlite3
import time
import zlib
from pathlib import Path

HOME = Path(os.environ.get("SPECGPT_HOME", Path.home() / ".specgpt")) / "projects"

SCHEMA = """
CREATE TABLE IF NOT EXISTS specs (id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS versions (id INTEGER PRIMARY KEY AUTOINCREMENT, spec_id INTEGER NOT NULL REFERENCES specs(id) ON DELETE CASCADE,
  label TEXT, file_name TEXT, path TEXT, kind TEXT, page_count INTEGER DEFAULT 0, created REAL, state TEXT, warnings TEXT DEFAULT '[]', seconds REAL, doc BLOB);
CREATE TABLE IF NOT EXISTS pages (version_id INTEGER REFERENCES versions(id) ON DELETE CASCADE, page INTEGER, holds TEXT, layout TEXT, graph BLOB, sheet TEXT,
  PRIMARY KEY (version_id, page));
CREATE TABLE IF NOT EXISTS texts (id INTEGER PRIMARY KEY, version_id INTEGER REFERENCES versions(id) ON DELETE CASCADE, seq INTEGER, page INTEGER, kind TEXT, section TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS tables (id INTEGER PRIMARY KEY, version_id INTEGER REFERENCES versions(id) ON DELETE CASCADE, name TEXT, page INTEGER, columns TEXT, row_count INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS table_rows (id INTEGER PRIMARY KEY, table_id INTEGER REFERENCES tables(id) ON DELETE CASCADE, seq INTEGER, page INTEGER, loc TEXT, cells TEXT);
CREATE TABLE IF NOT EXISTS blocks (version_id INTEGER REFERENCES versions(id) ON DELETE CASCADE, page INTEGER, block_id TEXT, name TEXT, key TEXT, kind TEXT, text_inside TEXT);
CREATE TABLE IF NOT EXISTS connections (id INTEGER PRIMARY KEY, version_id INTEGER REFERENCES versions(id) ON DELETE CASCADE, signal TEXT, signal_key TEXT,
  from_page INTEGER, from_block TEXT, from_id TEXT, from_port TEXT, to_page INTEGER, to_block TEXT, to_id TEXT, to_port TEXT,
  width TEXT, direction TEXT, status TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS diagrams (version_id INTEGER PRIMARY KEY REFERENCES versions(id) ON DELETE CASCADE, result BLOB);
CREATE TABLE IF NOT EXISTS comparisons (id INTEGER PRIMARY KEY AUTOINCREMENT, old_id INTEGER REFERENCES versions(id) ON DELETE CASCADE, new_id INTEGER REFERENCES versions(id) ON DELETE CASCADE,
  created REAL, state TEXT, seconds REAL, counts TEXT DEFAULT '{}', reviewed INTEGER DEFAULT 0, result BLOB, marks TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS changes (comparison_id INTEGER REFERENCES comparisons(id) ON DELETE CASCADE, nr INTEGER, status TEXT, scope TEXT, part TEXT, label TEXT,
  old_ref TEXT, new_ref TEXT, what TEXT, PRIMARY KEY (comparison_id, nr));
CREATE TABLE IF NOT EXISTS chats (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, created REAL);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, chat_id INTEGER REFERENCES chats(id) ON DELETE CASCADE, role TEXT, text TEXT, cites TEXT DEFAULT '{}', steps TEXT DEFAULT '[]', created REAL, model TEXT DEFAULT '');
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(text, kind UNINDEXED, version_id UNINDEXED, comparison_id UNINDEXED, cite UNINDEXED, title, tokenize='unicode61');
CREATE INDEX IF NOT EXISTS i_texts ON texts(version_id, page); CREATE INDEX IF NOT EXISTS i_tables ON tables(version_id);
CREATE INDEX IF NOT EXISTS i_rows ON table_rows(table_id, seq); CREATE INDEX IF NOT EXISTS i_blocks ON blocks(version_id, key);
CREATE INDEX IF NOT EXISTS i_conn ON connections(version_id);
"""


def key(name):
    """CLK_IN, clk_in and CLKIN are the same name."""
    return re.sub(r"[^A-Z0-9]", "", str(name or "").upper())


def pack(data):
    return zlib.compress(json.dumps(data, ensure_ascii=False, default=str).encode(), 6)


def unpack(blob):
    return json.loads(zlib.decompress(blob)) if blob else None


def folder(pid):
    if not re.fullmatch(r"[0-9a-f]{12}", pid or "") or not (HOME / pid / "project.json").is_file():
        raise KeyError("This project no longer exists.")
    return HOME / pid


def connect(where):
    db = sqlite3.connect(Path(where) / "project.db", timeout=60)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def create(name):
    pid = secrets.token_hex(6)
    d = HOME / pid
    (d / "files").mkdir(parents=True, mode=0o700)
    db = connect(d)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    db.close()
    write_json(d / "project.json", {"name": name, "created": time.time()})
    return pid


def write_json(path, data):
    tmp = path.with_suffix(f".{secrets.token_hex(4)}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
    tmp.replace(path)


def info(pid):
    return json.loads((folder(pid) / "project.json").read_text("utf-8"))


def projects():
    out = []
    for d in HOME.glob("*") if HOME.is_dir() else []:
        try:
            meta = info(d.name)
            with_db = connect(d)
            meta["specs"] = [r["name"] for r in with_db.execute("SELECT name FROM specs ORDER BY id")]
            meta["versions"], = with_db.execute("SELECT count(*) FROM versions WHERE state='done'").fetchone()
            meta["comparisons"], = with_db.execute("SELECT count(*) FROM comparisons WHERE state='done'").fetchone()
            with_db.close()
            out.append({"id": d.name, **meta})
        except (KeyError, ValueError, OSError, sqlite3.Error):
            continue
    return sorted(out, key=lambda m: -m["created"])


def tidy(pid):
    """What was still being read when the program ended was not kept."""
    db = connect(folder(pid))
    with db:
        if "model" not in [r["name"] for r in db.execute("PRAGMA table_info(messages)")]:
            db.execute("ALTER TABLE messages ADD COLUMN model TEXT DEFAULT ''")
        for r in db.execute("SELECT id FROM versions WHERE state!='done'").fetchall():
            drop_version(folder(pid), db, r["id"])
        db.execute("DELETE FROM comparisons WHERE state!='done'")
    db.close()


def drop_version(where, db, vid):
    r = db.execute("SELECT * FROM versions WHERE id=?", (vid,)).fetchone()
    if not r:
        return
    pairs = [c["id"] for c in db.execute("SELECT id FROM comparisons WHERE old_id=? OR new_id=?", (vid, vid))]
    for c in pairs:
        drop_comparison(where, db, c)
    db.execute("DELETE FROM search WHERE version_id=?", (vid,))
    db.execute("DELETE FROM versions WHERE id=?", (vid,))
    db.execute("DELETE FROM specs WHERE id=? AND NOT EXISTS (SELECT 1 FROM versions WHERE spec_id=specs.id)", (r["spec_id"],))
    shutil.rmtree(Path(where) / "files" / f"V{vid}", ignore_errors=True)


def drop_comparison(where, db, cid):
    db.execute("DELETE FROM search WHERE comparison_id=?", (cid,))
    db.execute("DELETE FROM comparisons WHERE id=?", (cid,))
    shutil.rmtree(Path(where) / f"C{cid}", ignore_errors=True)


# ---------------------------------------------------------------- is this file another version of a spec we have?
_VERSION = re.compile(r"(?:^|[\s_.\-(])(?:v|ver|version|rev|r|revision)[\s_.\-]?(\d+(?:[._]\d+)*[a-z]?|[a-z])(?=$|[\s_.\-)])", re.I)
_WORDS = re.compile(r"(?:^|(?<=[\s_.\-(]))(old|new|final|draft|copy|latest|updated)(?=$|[\s_.\-)])", re.I)


def plain_name(file_name):
    s = _VERSION.sub(" ", Path(file_name).stem)
    s = re.sub(r"\b(19|20)\d\d[-_.]?\d\d[-_.]?\d\d\b|\(\d+\)", " ", _WORDS.sub(" ", s))
    return re.sub(r"[\s_.\-()]+", " ", s).strip() or Path(file_name).stem


def label_of(file_name, count):
    m = _VERSION.search(Path(file_name).stem)
    if m:
        return ("v" if m[1][0].isdigit() else "rev ") + m[1].replace("_", ".").upper().replace("V", "v")
    return f"v{count + 1}"


def guess(db, file_name, kind):
    """(spec id or None, its name, version label), from the file name alone."""
    from difflib import SequenceMatcher
    mine, best = plain_name(file_name).lower(), (0, None)
    for r in db.execute("SELECT * FROM specs WHERE kind=?", (kind,)):
        s = SequenceMatcher(None, mine, plain_name(r["name"]).lower()).ratio()
        a, b = (re.findall(r"\d+", v) for v in (mine, plain_name(r["name"]).lower()))
        if s >= .85 and a == b and s > best[0]:            # AM62 and AM64 are different specs
            best = (s, r)
    r = best[1]
    n = db.execute("SELECT count(*) FROM versions WHERE spec_id=?", (r["id"],)).fetchone()[0] if r else 0
    return (r["id"] if r else None), (r["name"] if r else plain_name(file_name)), label_of(file_name, n)
