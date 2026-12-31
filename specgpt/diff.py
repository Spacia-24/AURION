"""Compare two versions. Pure code: no LLM decides whether something changed."""
import re
import zipfile
from pathlib import Path
from .align import (EMPTY, align_rows, cell_text, choose_key, is_serial,
                    match_columns, match_sheets, moved_pairs)
from .align import strip_number
from .excel_parser import norm, parse_excel
from .model import Change, FieldChange

RANK = ["value", "formula", "format", "renumbered", "cosmetic"]
STATUS = {"value": "modified", "formula": "modified", "format": "modified",
          "renumbered": "renumbered", "cosmetic": "cosmetic"}


def _show(c):
    return c.value if c.value not in (None, "") else c.formula


def compare_cell(name, x, y, serial=False):
    out = []

    def add(kind, old, new):
        out.append(FieldChange(name, old, new, kind, x.ref, y.ref))
    if cell_text(x) != cell_text(y):
        add("renumbered" if serial else "value", _show(x), _show(y))
    elif x.value != y.value or type(x.value) is not type(y.value):
        if x.value not in (None, "") or y.value not in (None, ""):
            add("cosmetic", x.value, y.value)
    if x.formula != y.formula and not any(f.kind == "value" for f in out):
        add("formula", x.formula or "constant", y.formula or "constant")
    if x.strike != y.strike and not (x.blank or y.blank):
        add("format", "struck out" if x.strike else "normal",
            "struck out" if y.strike else "normal")
    if norm(x.comment) != norm(y.comment):
        add("value", f"comment: {x.comment}", f"comment: {y.comment}")
    return out


def _content(item):
    return {c: _show(x) for c, x in item.fields.items() if not x.blank}


def _label(item, key):
    if item.label:
        return item.label[:120]
    parts = [cell_text(item.fields.get(c, EMPTY)) for c in key]
    if not any(parts):
        parts = [cell_text(x) for x in item.fields.values() if not x.blank][:2]
    elif parts[0][:1].isdigit():         # numeric key: add the first name-like field
        parts += [t for c, x in item.fields.items() if c not in key
                  and (t := cell_text(x)) and not t[0].isdigit()][:1]
    return " | ".join(p for p in parts if p)[:120]


def _diff_items(a, b, cmap, key, sheet, scope):
    out = []
    col_a = {c: [cell_text(r.fields.get(c, EMPTY)) for r in a] for c in cmap}
    col_b = {c: [cell_text(r.fields.get(cmap[c], EMPTY)) for r in b] for c in cmap}
    serial = {c for c in cmap if is_serial(col_a[c]) and is_serial(col_b[c])}
    pairs, gone, fresh = align_rows(a, b, cmap, key, 0.5 if scope in ("note", "text") else 0.6)
    moved = moved_pairs(pairs)
    for i, j, guess in pairs:
        x, y = a[i], b[j]
        mv = i in moved
        fs = [f for c, d in cmap.items() for f in
              compare_cell(d, x.fields.get(c, EMPTY), y.fields.get(d, EMPTY),
                           c in serial and not mv)]
        if not fs and not mv:
            continue
        top = min((RANK.index(f.kind) for f in fs), default=None)
        status = STATUS[RANK[top]] if top is not None else "moved"
        if mv and status in ("renumbered", "cosmetic"):
            status = "moved"
        note = "Matched by similarity, may be a remove + add" if guess and key else ""
        out.append(Change(status, scope, sheet, _label(x, key), x.loc,
                          y.loc, fs, moved=mv, review=note))
    new_key = [cmap[c] for c in key]
    out += [Change("removed", scope, sheet, _label(a[i], key), a[i].loc,
                   detail=_content(a[i])) for i in gone]
    out += [Change("added", scope, sheet, _label(b[j], new_key), "", b[j].loc,
                   detail=_content(b[j])) for j in fresh]
    return out


def diff_tables(old, new):
    changes, info = [], []
    pairs, gone, fresh = match_sheets(old, new)
    for status, ts in (("removed", gone), ("added", fresh)):
        for t in ts:
            at = t.rows[0].loc if t.rows and t.rows[0].loc.startswith("p.") else ""
            changes.append(Change(status, "table", t.name, t.name, at if ts is gone else "", at if ts is fresh else "",
                                  detail=[_content(r) for r in t.notes + t.rows]))
    for a, b in pairs:
        if a.name != b.name:
            kind = "renumbered" if strip_number(a.name) == strip_number(b.name) else "value"
            changes.append(Change(STATUS[kind], "table", b.name, b.name, fields=[
                FieldChange("name", a.name, b.name, kind)]))
        cmap = match_columns(a, b)
        for c, d in cmap.items():
            if c != d:
                kind = "cosmetic" if c.lower() == d.lower() else "value"
                changes.append(Change(STATUS[kind], "column", b.name, d, fields=[
                    FieldChange("header", c, d, kind)]))
        key = choose_key(a.rows, b.rows, cmap)
        for status, t, cols in (
                ("removed", a, [c for c in a.columns if c not in cmap]),
                ("added", b, [c for c in b.columns if c not in cmap.values()])):
            k = key if t is a else [cmap[c] for c in key]
            for c in cols:
                changes.append(Change(status, "column", b.name, c, detail={
                    f"{r.loc} {_label(r, k)}": _show(r.fields[c])
                    for r in t.rows if c in r.fields and not r.fields[c].blank}))
        ncols = {c: c for r in a.notes + b.notes for c in r.fields}
        changes += _diff_items(a.notes, b.notes, ncols, (), b.name, "note")
        changes += _diff_items(a.rows, b.rows, cmap, key, b.name, "row")
        info.append({"sheet": b.name, "key": list(key) or None,
                     "old_rows": len(a.rows), "new_rows": len(b.rows),
                     "old_cells": a.n_cells, "new_cells": b.n_cells})
    return changes, info


def _no_number(kind, s):
    return re.sub(r"[\d.\s]+", "", s) if kind == "toc" else strip_number(s)


def diff_text(a, b):
    """Sentence-level text diff. Section/contents renumbering is kept apart."""
    changes = _diff_items(a, b, {"Text": "Text"}, (), "Text", "text")
    kinds = {i.fields["Text"].value: i.kind for i in a + b if i.kind in ("heading", "toc", "caption")}
    for c in changes:
        for f in c.fields:
            k = kinds.get(f.old)
            if f.kind == "value" and k and k == kinds.get(f.new) and \
                    _no_number(k, f.old) == _no_number(k, f.new):
                f.kind = c.status = "renumbered"
            elif f.kind == "value" and re.sub(r"(?<=[A-Za-z])-(?=[a-z])", "", f.old) == \
                    re.sub(r"(?<=[A-Za-z])-(?=[a-z])", "", f.new):
                f.kind = c.status = "cosmetic"               # line-break hyphen
    return changes


KINDS = {".xlsx": "excel", ".xlsm": "excel", ".pdf": "pdf"}
PICTURES = {".png", ".jpg", ".jpeg", ".svg", ".tif", ".tiff", ".bmp"}      # the app turns these into one-page PDFs


def parse(path, tick=None):
    kind, name = KINDS.get(Path(path).suffix.lower()), Path(path).name
    if kind and not Path(path).is_file():
        raise ValueError(f"{path}: file not found")
    if kind == "excel":
        try:
            return parse_excel(path)
        except (zipfile.BadZipFile, KeyError) as e:
            raise ValueError(f"{name} couldn't be opened. It may be damaged, password protected or not really an Excel file") from e
    if kind == "pdf":
        import pymupdf
        from .pdf_parser import parse_pdf
        try:
            pymupdf.open(path).close()
        except RuntimeError as e:
            raise ValueError(f"{name} couldn't be opened. It may be damaged or not really a PDF") from e
        return parse_pdf(path, tick)
    raise ValueError(f"{path}: unsupported file type (use .pdf, .xlsx or .xlsm)")


def compare(old_path, new_path, image_dir="figures", progress=None):
    """The one entry point: PDF vs PDF or Excel vs Excel.
    progress(stage, done, total) is called as work advances."""
    say = progress or (lambda stage, done, total: None)
    ka, kb = (KINDS.get(Path(p).suffix.lower()) for p in (old_path, new_path))
    if ka and kb and ka != kb:
        raise ValueError("Compare PDF with PDF or Excel with Excel, not a mix")
    say("old", 0, 1)
    old = parse(old_path, lambda n, of: say("old", n, of))
    say("new", 0, 1)
    new = parse(new_path, lambda n, of: say("new", n, of))
    return compare_documents(old, new, image_dir, say)


def compare_documents(old, new, image_dir, say=lambda stage, done, total: None):
    """The comparison itself, for two documents that have been read already."""
    say("match", 0, 1)
    changes, info = diff_tables(old.tables, new.tables)
    warnings = [f"{n} file: {w}" for n, d in (("old", old), ("new", new)) for w in d.warnings]
    if old.kind == "pdf":
        from .figures import diff_figures
        words = diff_text(old.text, new.text)
        figs, warn = diff_figures(old, new, image_dir, lambda n, of: say("figures", n, of))
        changes = words + changes + figs
        warnings += warn
    return changes, info, warnings
