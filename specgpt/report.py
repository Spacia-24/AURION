import json
from collections import Counter
from difflib import SequenceMatcher
from openpyxl.drawing.image import Image
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

FILL = {"added": "E2F0D9", "removed": "F8D7DA", "modified": "FFF2CC", "moved": "DDEBF7"}


def write_json(path, changes, info, warnings):
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"sheets": info, "warnings": warnings,
                   "changes": [c.to_dict() for c in changes]},
                  f, indent=2, default=str, ensure_ascii=False)


def highlight(a, b):
    """Only the words that differ, for long text."""
    if not (isinstance(a, str) and isinstance(b, str)) or min(len(a), len(b)) < 30:
        return ""
    x, y = a.split(), b.split()
    return "; ".join(f"{' '.join(x[i:j]) or '(nothing)'} → {' '.join(y[k:l]) or '(deleted)'}"
                     for op, i, j, k, l in SequenceMatcher(None, x, y, autojunk=False).get_opcodes()
                     if op != "equal")


def _text(v):
    if v is None:
        return ""
    if isinstance(v, dict):
        return "; ".join(f"{k}: {x}" for k, x in v.items())
    if isinstance(v, list):
        return "\n".join(_text(x) for x in v)
    return str(v)


def _put(ws, rows, widths):
    for row in rows:
        ws.append([""] * len(row))
        for n, v in enumerate(row, 1):
            c = ws.cell(ws.max_row, n)
            c.value = v if isinstance(v, int) else _text(v)[:32000]
            if isinstance(c.value, str):
                c.data_type = "s"           # never let spec text run as a formula
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for n, w in enumerate(widths):
        ws.column_dimensions["ABCDEFGHIJKLMN"[n]].width = w
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"


def _mark(marks, *keys):
    """Review state for a change, or for one line of it, as columns."""
    m = {}
    for k in keys:
        m.update({a: b for a, b in marks.get(k, {}).items() if b})
    return ["yes" if m.get("done") else "", "yes" if m.get("flag") else "", m.get("note", "")]


def write_excel(path, changes, info, warnings, marks=None):
    """marks: review notes from the app, {"3": {...}} per change or {"3.1": {...}} per line."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    n = Counter((c.sheet, c.status) for c in changes)
    st = ["added", "removed", "modified", "moved", "renumbered", "cosmetic"]
    rows = [["Part", "Row key", *[s.title() for s in st]]]
    keys = {i["sheet"]: " + ".join(i["key"] or ["none (matched by similarity)"]) for i in info}
    for s in dict.fromkeys([*keys, *(c.sheet for c in changes)]):
        rows.append([s, keys.get(s, "-"), *[n[s, x] for x in st]])
    rows += [["Warning", w] for w in warnings]
    _put(ws, rows, [24, 34] + [12] * 6)
    ws = wb.create_sheet("Changes")
    rows = [["Status", "Scope", "Part", "Item", "Field", "Old", "New", "What changed", "Old ref",
             "New ref", "Review"] + (["Reviewed", "Follow up", "Note"] if marks else [])]
    for n, c in enumerate(changes):
        base = [c.status, c.scope, c.sheet, c.label]
        note = "; ".join(x for x in (c.review, "row moved" if c.moved else "") if x)
        for k, f in enumerate(c.fields):
            rows.append([*base, f.column, f.old, f.new, highlight(f.old, f.new), f.old_ref or c.old_ref,
                         f.new_ref or c.new_ref, note] + (_mark(marks, str(n), f"{n}.{k}") if marks else []))
        if not c.fields:
            rows.append([*base, "", c.detail if c.status == "removed" else "",
                         c.detail if c.status == "added" else "", "", c.old_ref, c.new_ref, note]
                        + (_mark(marks, str(n)) if marks else []))
    _put(ws, rows, [12, 9, 22, 26, 14, 40, 40, 30, 10, 10, 30] + ([10, 10, 40] if marks else []))
    ws.auto_filter.ref = ws.dimensions
    for r in ws.iter_rows(min_row=2, max_col=1):
        if r[0].value in FILL:
            r[0].fill = PatternFill("solid", fgColor=FILL[r[0].value])
    pics = [c for c in changes if c.image]
    if pics:
        ws, row = wb.create_sheet("Figures"), 1
        for c in pics:
            side = {"added": "new only", "removed": "old only"}.get(c.status, "old (left) and new (right)")
            head = ws.cell(row, 1, "")
            head.value, head.data_type = f"{c.label}: {c.status}, {side}, {c.old_ref} {c.new_ref}", "s"
            head.font = Font(bold=True)
            img = Image(c.image)
            k = min(1, 1100 / img.width, 1600 / img.height)
            img.width, img.height = int(img.width * k), int(img.height * k)
            ws.add_image(img, f"A{row + 1}")
            row += img.height // 20 + 4
    wb.save(path)
