"""PDF -> Document. Every word on a page lands in exactly one of: text, table, figure."""
import inspect
import os
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pymupdf as fitz
import pymupdf.table
from .align import strip_number
from .excel_parser import norm
from .model import Cell, Document, Figure, Item, Table

CAPTION = re.compile(r"^(table|figure|fig)\b\.?\s*[A-Z]?[\d.\-]*\d", re.I)
NUM_HEAD = re.compile(r"^\d{1,2}(\.\d+)*\.?\s+[A-Za-z]")
TITLE = re.compile(CAPTION.pattern + r"[.:]?\s+(?!(shows?|lists?|gives?|describes?|summari[sz]es|illustrates?|is|and|for)\b)", re.I)
TOC = re.compile(r"(\.\s?){4,}\s*\d+$")
BULLET = re.compile(r"^([•▪●○■\-–*]|\(?[a-z0-9]{1,2}\))\s")
CONT = re.compile(r"\s*\(?\bcontinued\b\)?\.?\s*$", re.I)
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


# Newer PyMuPDF runs an AI layout model per page by default: slow, and not needed for ruled tables.
_FAST = {"use_layout": False} if "use_layout" in inspect.signature(fitz.Page.find_tables).parameters \
    or "use_layout" in inspect.signature(fitz.table.find_tables).parameters else {}


def _center_in(b, r):
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]


def _area(r):
    return max(0, r[2] - r[0]) * max(0, r[3] - r[1])


def _join(r, s):
    return (min(r[0], s[0]), min(r[1], s[1]), max(r[2], s[2]), max(r[3], s[3]))


def _near(r, s, gap):
    return (r[0] - gap <= s[2] and s[0] - gap <= r[2] and
            r[1] - gap <= s[3] and s[1] - gap <= r[3])


def _cluster(rects, gap):
    out = []
    for r in rects:
        r, rest = tuple(r), []
        grew = True
        while grew:
            grew, rest = False, []
            for s in out:
                if _near(r, s, gap):
                    r, grew = _join(r, s), True
                else:
                    rest.append(s)
            out = rest
        out.append(r)
    return out


def _lines(page):
    out = []
    for b in page.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]:
        for l in b.get("lines", []):
            spans = [s for s in l["spans"] if s["text"].strip()]
            if not spans:
                continue
            big = max(spans, key=lambda s: len(s["text"]))
            out.append({"text": norm("".join(s["text"] for s in l["spans"])),
                        "bbox": l["bbox"], "size": round(big["size"], 1), "page": page.number,
                        "bold": bool(big["flags"] & 16) or "bold" in big["font"].lower(),
                        "block": (page.number, b["number"])})
    return out


def _holds_drawing(t, draws):
    """True if shapes sit inside the cells; a real table's lines are on cell edges."""
    x0, y0, x1, y1 = t.bbox
    inside = [d for d in draws if _center_in(d, t.bbox) and _area(d) < 0.9 * _area(t.bbox)]
    xs = np.array(sorted({c[k] for c in t.cells if c for k in (0, 2)}))
    ys = np.array(sorted({c[k] for c in t.cells if c for k in (1, 3)}))

    def on(v, grid):
        return np.abs(grid - v).min() <= 3
    odd = sum(not ((on(d[0], xs) and on(d[2], xs)) or (on(d[1], ys) and on(d[3], ys))) for d in inside)
    return odd > max(3, 0.1 * len(inside))


def _regions(page):
    """(tables, figure rectangles) for one page."""
    pr = page.rect
    draws = []
    for d in page.get_drawings():
        r = d["rect"]
        if d.get("fill") in (None, (1, 1, 1)) and d.get("color") in (None, (1, 1, 1)):
            continue                                       # invisible
        r = (max(r.x0, 0), max(r.y0, 0), min(r.x1, pr.x1), min(r.y1, pr.y1))
        if len(d["items"]) <= 4 and _area(r) > 0.8 * _area(pr):
            continue                                       # page border / background
        draws.append(r)
    tight = _cluster(draws, 3)
    tables = []
    if draws:
        for t in page.find_tables(**_FAST).tables:
            data = t.extract()
            full = sum(bool(c and c.strip()) for r in data for c in r)
            if _holds_drawing(t, draws):
                continue                                   # a framed diagram, not a table
            home = next((c for c in tight if _center_in(t.bbox, c)), t.bbox)
            if (t.row_count >= 2 and t.col_count >= 2 and
                    full >= 0.4 * t.row_count * t.col_count and
                    _area(home) <= 1.15 * _area(t.bbox)):   # else: boxes in a diagram
                tables.append((tuple(t.bbox), data))
    boxes = [b for b, _ in tables]
    rest = [d for d in draws if not any(_center_in(d, (b[0]-2, b[1]-2, b[2]+2, b[3]+2)) for b in boxes)]
    pics = [tuple(i["bbox"]) for i in page.get_image_info()]
    figs = [c for c in _cluster(rest + pics, 14)
            if c[2] - c[0] >= 15 and c[3] - c[1] >= 15]
    return tables, figs


def _furniture(pages, heights):
    """Repeated header/footer lines. Returns (ids of lines, one text per line kind)."""
    groups = defaultdict(list)
    for p, lines in enumerate(pages):
        for l in lines:
            y0, y1 = l["bbox"][1], l["bbox"][3]
            if y1 < 0.1 * heights[p] or y0 > 0.9 * heights[p]:
                groups[re.sub(r"\d+", "#", l["text"]), y0 > heights[p] / 2].append(l)
    ids, texts = set(), []
    for ls in groups.values():
        if len({l["page"] for l in ls}) < max(2, 0.4 * len(pages)):
            continue
        ids |= {id(l) for l in ls}
        # Keep numbers that stay constant (revision, date); mask the page number.
        nums = [re.findall(r"\d+", l["text"]) for l in ls]
        keep = [len(set(c)) == 1 for c in zip(*nums)]
        it = iter(zip(nums[0], keep))
        texts.append(re.sub(r"\d+", lambda m: (lambda v: v[0] if v[1] else "#")(next(it)),
                            ls[0]["text"]))
    return ids, texts


def _glue(a, b):
    return a + b if re.search(r"[A-Za-z]-$", a) and re.match(r"[a-z]", b) else a + " " + b


def _header(data):
    """Column names, number of header rows. Merged group headers become 'Group / Sub'."""
    a = [norm(c) for c in data[0]]
    if None in data[0] and len(data) > 2 and all(
            not re.match(r"^[\d.\-+]+$", norm(c)) for c in data[1]):
        last, top = "", []
        for raw, c in zip(data[0], a):
            last = c if raw is not None else last
            top.append(last)
        sub = [norm(c) for c in data[1]]
        return [" / ".join(dict.fromkeys(x for x in (t, s) if x)) for t, s in zip(top, sub)], 2
    return a, 1


def _unique(names):
    seen, out = Counter(), []
    for n in names:
        seen[n] += 1
        out.append(n if seen[n] == 1 else f"{n} #{seen[n]}")
    return out


def _read(path, start, stop):
    """The slow, per-page part. Runs in worker processes for long documents."""
    out = []
    with fitz.open(path) as pdf:
        for n in range(start, stop):
            p = pdf[n]
            out.append((_lines(p), p.rect.height, _regions(p),
                        [(w[4], tuple(w[:4])) for w in p.get_text("words")]))
    return out


def _read_all(path, count, tick):
    cores = os.cpu_count() or 1
    if count < 40 or cores < 2:
        out = _read(path, 0, count)
        tick(count, count)
        return out
    step = max(8, count // (cores * 4))
    jobs = [(n, min(n + step, count)) for n in range(0, count, step)]
    with ProcessPoolExecutor(cores) as pool:
        out = []
        for part in pool.map(_read, [path] * len(jobs), *zip(*jobs)):
            out += part
            tick(len(out), count)
        return out


def parse_pdf(path, tick=None):
    path = str(path)
    with fitz.open(path) as pdf:
        if pdf.needs_pass:
            raise ValueError(f"{os.path.basename(path)} is password protected. Save a copy without the password and try again")
        count = len(pdf)
    data = _read_all(path, count, tick or (lambda n, of: None))
    pages, heights, regions, page_words = (list(x) for x in zip(*data))
    skip, furniture = _furniture(pages, heights)
    sizes = Counter()
    for ls, (tables, figs) in zip(pages, regions):          # running text only
        for l in ls:
            if not any(_center_in(l["bbox"], r) for r in [b for b, _ in tables] + figs):
                sizes[l["size"]] += len(l["text"])
    body = sizes.most_common(1)[0][0] if sizes else 10

    raw_tables, figures, stream, warnings = [], [], [], []
    section, flow_since_table = "Start", True
    raw_after = [False]                                    # something drawn after the last text line
    for pno in range(count):
        tables, figs = regions[pno]
        words = page_words[pno]
        used_caps = set()
        free = [l for l in pages[pno] if id(l) not in skip
                and not any(_center_in(l["bbox"], b) for b, _ in tables)
                and not any(_center_in(l["bbox"], f) for f in figs)]

        def caption(box, kind):
            best = None
            for l in free:
                m = CAPTION.match(l["text"])
                if m and m[1].lower().startswith(kind) and id(l) not in used_caps:
                    gap = max(box[1] - l["bbox"][3], l["bbox"][1] - box[3], 0)
                    if gap < 72 and (best is None or gap < best[0]):
                        best = (gap, l)
            if best:
                used_caps.add(id(best[1]))
                return best[1]["text"]

        def carried(box):
            """Caption left at the foot of the previous page."""
            if stream and stream[-1][0]["page"] == pno - 1 and not raw_after[0] and \
                    not any(l["bbox"][1] < box[1] for l in free):
                m = CAPTION.match(stream[-1][0]["text"])
                if m and m[1].lower() == "table":
                    return stream.pop()[0]["text"]

        events = []
        for n, (box, data) in enumerate(sorted(tables, key=lambda t: t[0][1])):
            events.append((box[1], "table", box, data, caption(box, "tab") or (carried(box) if n == 0 else None)))
        for box in figs:
            events.append((box[1], "figure", box, None, caption(box, "fig")))
        for n, l in enumerate(free):
            if id(l) not in used_caps:
                events.append((None, "line", l, None, None))
        # Lines keep the PDF's own reading order; tables/figures slot in by height.
        blocks = sorted((e for e in events if e[1] != "line"), key=lambda e: e[0])
        order = []
        for e in (e for e in events if e[1] == "line"):
            while blocks and blocks[0][0] < e[2]["bbox"][1]:
                order.append(blocks.pop(0))
            order.append(e)
        for _, kind, x, data, cap in order + blocks:
            if kind == "line":
                head = (len(x["text"]) < 120 and not TOC.search(x["text"]) and
                        re.search(r"[A-Za-z]", x["text"]) and
                        (x["size"] >= 1.15 * body or x["bold"] and NUM_HEAD.match(x["text"])))
                if head:
                    section = x["text"]
                stream.append((x, bool(head), section)); raw_after[0] = False
                flow_since_table = True
                continue
            raw_after[0] = True
            if kind == "table":
                inside = Counter("".join(w for w, b in words if _center_in(b, x)).replace(" ", ""))
                got = Counter(re.sub(r"\s", "", "".join(c or "" for r in data for c in r)))
                if sum((inside - got).values()) > 0.02 * sum(inside.values()):
                    warnings.append(f"p.{pno+1}: some text in a table could not be placed in a cell")
                clean = CONT.sub("", cap) if cap else None
                prev = raw_tables[-1] if raw_tables else None
                if (prev and prev["last"] == pno - 1 and len(prev["data"][0][1]) == len(data[0])
                        and (clean == prev["cap"] if clean else not flow_since_table)):
                    head = [r for _, r in prev["data"][:prev["nhead"]]]
                    drop = len(head) if [list(map(norm, r)) for r in data[:len(head)]] == \
                        [list(map(norm, r)) for r in head] else 0
                    prev["data"] += [(pno, r) for r in data[drop:]]
                    prev["last"] = pno
                else:
                    raw_tables.append({"cap": clean, "last": pno, "nhead": _header(data)[1],
                                       "name": clean or (f"Table in {strip_number(section)}" if section != "Start" else "Table"),
                                       "data": [(pno, r) for r in data]})
                flow_since_table = False
            else:
                figures.append(Figure(cap or (f"Figure in {strip_number(section)}" if section != "Start" else f"Figure on page {pno + 1}"), pno, x,
                                      [w for w in words if _center_in(w[1], x)], bool(cap)))
                flow_since_table = True

    out_tables = []
    for t, name in zip(raw_tables, _unique([t["name"] for t in raw_tables])):
        cols, nhead = _header([r for _, r in t["data"]])
        cols = _unique([c or f"Column {n+1}" for n, c in enumerate(cols)])
        rows = []
        for pno, r in t["data"][nhead:]:
            fields = {c: Cell(norm(v), ref=f"p.{pno+1}") for c, v in zip(cols, r) if norm(v)}
            if fields:
                rows.append(Item("row", f"p.{pno+1}", fields))
        out_tables.append(Table(name, cols, rows, [], sum(len(r.fields) for r in rows)))
    for f, n in zip(figures, _unique([f.name for f in figures])):
        f.name = n
    text = _sentences(stream, body)
    text += [Item("text", "every page", {"Text": Cell(t, ref="every page")}, "Header/footer")
             for t in dict.fromkeys(furniture)]
    return Document(str(path), "pdf", out_tables, text, figures, warnings)


def _sentences(stream, body):
    """Rebuild paragraphs across line and page breaks, then split into sentences,
    so re-flowed text compares as unchanged."""
    items, buf = [], None

    def flush():
        nonlocal buf
        if buf:
            for s in SENTENCE.split(buf["text"]):
                items.append(Item("text", buf["loc"], {"Text": Cell(s, ref=buf["loc"])}, buf["sec"]))
        buf = None
    prev_head = None
    for l, head, sec in stream:
        loc = f"p.{l['page']+1}"
        if head or TOC.search(l["text"]):
            flush()
            if head and prev_head and prev_head[0] == l["block"] and prev_head[1] == l["size"]:
                c = items[-1].fields["Text"]                # heading wrapped over two lines
                c.value = _glue(c.value, l["text"]); items[-1].label = c.value
            else:
                items.append(Item("heading" if head else "toc", loc,
                                  {"Text": Cell(l["text"], ref=loc)}, l["text"] if head else sec))
            prev_head = (l["block"], l["size"]) if head else None
            continue
        prev_head = None
        if TITLE.match(l["text"]) and (l["bold"] or re.match(CAPTION.pattern + r"[.:]", l["text"], re.I)):
            flush()
            items.append(Item("caption", loc, {"Text": Cell(l["text"], ref=loc)}, sec))
            continue
        joined = buf and not BULLET.match(l["text"]) and buf["size"] == l["size"] and (
            l["block"] == buf["block"] or
            (not re.search(r"[.!?:;]$", buf["text"]) and re.match(r"[a-z(]", l["text"])))
        if joined:
            buf["text"] = _glue(buf["text"], l["text"]); buf["block"] = l["block"]
        else:
            flush()
            buf = {"text": l["text"], "block": l["block"], "size": l["size"], "loc": loc, "sec": sec}
    flush()
    return items
