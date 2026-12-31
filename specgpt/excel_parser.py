"""Excel -> Table. No sheet names, headers or layouts are assumed."""
import re
from openpyxl import load_workbook
from openpyxl.formula.translate import Translator
from openpyxl.utils import get_column_letter
from .model import Cell, Document, Item, Table

ORIGIN = "ZZ50000"   # formulas are re-based here so row/column shifts don't matter


def norm(v):
    """Whitespace- and number-type-insensitive form of a value."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)):
        return str(int(v)) if float(v).is_integer() else repr(float(v))
    return re.sub(r"\s+", " ", str(v)).strip()


def _formula(raw, ref):
    text = getattr(raw, "text", raw)          # ArrayFormula carries .text
    if not (isinstance(text, str) and text.startswith("=")):
        return None
    try:
        return Translator(text, origin=ref).translate_formula(ORIGIN)
    except Exception:
        return text


def _grid(ws_f, ws_v):
    grid = {}
    for row in ws_f.iter_rows():
        for c in row:
            if c.value is None and c.comment is None:
                continue
            raw = c.value
            f = _formula(raw, c.coordinate) if c.data_type == "f" else None
            val = ws_v[c.coordinate].value if f else raw
            cell = Cell(val, f, bool(c.font and c.font.strike),
                        c.comment.text if c.comment else None, c.coordinate)
            if not cell.blank:
                grid[c.row, c.column] = cell
    n = len(grid)
    hmerge = set()
    for m in ws_f.merged_cells.ranges:
        top = grid.get((m.min_row, m.min_col))
        if m.max_col > m.min_col:
            hmerge.add(m.min_row)
        if top is None:
            continue
        for r in range(m.min_row, m.max_row + 1):
            for c in range(m.min_col, m.max_col + 1):
                if (r, c) != (m.min_row, m.min_col):
                    grid[r, c] = Cell(top.value, top.formula, top.strike,
                                      None, top.ref, True)
    return grid, n, hmerge


def _header_rows(rows, hmerge):
    """First row (of the top 40) that is nearly as wide as the widest row,
    with distinct text labels. Returns 1 or 2 row numbers, or []."""
    def distinct(cells):
        return len({norm(x.value) for x in cells.values()})
    width = max((distinct(c) for c in rows.values()), default=0)
    for r in sorted(rows)[:40]:
        cells = rows[r]
        text = [x for x in cells.values() if isinstance(x.value, str) and not x.formula]
        d = len({norm(x.value) for x in text})
        if len(text) < 0.9 * len(cells):
            continue
        nxt = rows.get(r + 1)
        if r in hmerge and d >= 2 and nxt and distinct(nxt) > d and \
                all(isinstance(x.value, str) for x in nxt.values()):
            return [r, r + 1]                       # group header + sub header
        if d >= max(1, 0.7 * width) and (d >= 2 or width == 1):
            return [r]
    return []


def parse_excel(path):
    wb_f, wb_v = load_workbook(path), load_workbook(path, data_only=True)
    tables = []
    for ws in wb_f.worksheets:
        grid, n, hmerge = _grid(ws, wb_v[ws.title])
        rows = {}
        for (r, c), cell in grid.items():
            rows.setdefault(r, {})[c] = cell
        head = _header_rows(rows, hmerge)
        names, used = {}, {}
        for c in sorted({c for r in rows.values() for c in r}):
            parts = []
            for r in head:
                t = norm(rows[r][c].value) if c in rows[r] else ""
                if t and t not in parts:
                    parts.append(t)
            name = " / ".join(parts) or f"Column {get_column_letter(c)}"
            used[name] = used.get(name, 0) + 1
            names[c] = name if used[name] == 1 else f"{name} #{used[name]}"
        first = head[0] if head else 0
        data, notes = [], []
        for r in sorted(rows):
            if r in head:
                continue
            if r < first:
                own = {f"Column {get_column_letter(c)}": x
                       for c, x in sorted(rows[r].items()) if not x.merged}
                if own:
                    notes.append(Item("note", f"row {r}", own))
            else:
                data.append(Item("row", f"row {r}", {names[c]: x for c, x in sorted(rows[r].items())}))
        table = Table(ws.title, list(names.values()), data, notes, n)
        # Coverage guarantee: every non-blank cell must be represented.
        seen = {x.ref for i in data + notes for x in i.fields.values()}
        seen |= {x.ref for r in head for x in rows[r].values()}
        if len(seen) != n:
            raise RuntimeError(f"{ws.title}: parsed {len(seen)} of {n} cells")
        tables.append(table)
    warnings = []
    if n := sum(1 for t in tables for r in t.rows + t.notes for c in r.fields.values()
                if c.formula and c.value is None):
        warnings.append(f"{n} formula cells have no saved result, "
                        "so formulas were compared instead of values")
    return Document(str(path), "excel", tables, warnings=warnings)
