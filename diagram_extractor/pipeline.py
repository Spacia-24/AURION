import csv, json, math, re, time
from pathlib import Path
import cv2
import numpy as np
import pymupdf as fitz
from .gates import GATES
from . import graph, link, raster, scale, smallprint, survey, tables, vector
from .model import Primitives, bbox

SIZES = .8, 1.25     # a picture that makes little sense is read again this much smaller and larger


def _tilt(page, ds, regions):
    """How far the drawing is turned, in degrees."""
    if regions and not ds:
        r, _ = max(regions, key=lambda q: q[0].get_area())
        return survey.look(page, r)["tilt"]
    q = [(it[1].x, it[1].y, it[2].x, it[2].y) for d in ds for it in d["items"] if it[0] == "l"]
    q = [s for s in q if math.dist(s[:2], s[2:]) > .02 * max(page.rect.width, page.rect.height)]
    straight = sum(math.dist(s[:2], s[2:]) for s in q if min(abs(s[0] - s[2]), abs(s[1] - s[3])) < .002 * math.dist(s[:2], s[2:]))
    straight += sum(d["rect"].width + d["rect"].height for d in ds for it in d["items"] if it[0] == "re")
    if straight > .3 * sum(math.dist(s[:2], s[2:]) for s in q):
        return 0.0                                         # a turned drawing has no line that is exactly level
    H = [(s[1], s[0], s[3], s[2]) if s[0] < s[2] else (s[3], s[2], s[1], s[0]) for s in q if abs(s[2] - s[0]) > abs(s[3] - s[1])]
    V = [(s[0], s[1], s[2], s[3]) if s[1] < s[3] else (s[2], s[3], s[0], s[1]) for s in q if abs(s[2] - s[0]) <= abs(s[3] - s[1])]
    return survey.tilt_of_lines(H, V)


def _regions(page):
    """The pictures on a page and their resolution."""
    R, out = page.rect, []
    for info in page.get_image_info():
        r, m = fitz.Rect(info["bbox"]) & R, info["transform"]
        if not r.is_empty and r.get_area() > .02 * R.get_area():
            out.append((r, info["width"] / math.hypot(m[0], m[1]) * 72))
    return out


def _signed(g, mode, t0, turned):
    g["mode"], g["seconds"], g["straightened_deg"], g["page"] = "+".join(mode) or "empty", round(time.time() - t0, 2), round(turned, 2), 1
    return g


def _figures(g, lines, em, more):
    """Leave out the drawings that are no block diagrams: timing diagrams, circuits, package outlines. In a block diagram the
    wires lead from one named thing to another; in those, most lines end nowhere, `more` times as many."""
    W, H = g["page_size_pt"]
    if not lines or not g["nets"]:
        return g
    cell = max(em, math.sqrt(W * H / 4e6))
    ink = np.zeros((int(H / cell) + 3, int(W / cell) + 3), np.uint8)
    for s in lines:
        cv2.line(ink, tuple(int(v / cell) for v in s[:2]), tuple(int(v / cell) for v in s[2:]), 1)
    _, lab, st, _ = cv2.connectedComponentsWithStats(cv2.dilate(ink, np.ones((3, 3), np.uint8), iterations=1), connectivity=8)
    at = lambda x, y: int(lab[min(max(int(y / cell), 0), lab.shape[0] - 1), min(max(int(x / cell), 0), lab.shape[1] - 1)])
    named = {b["id"] for b in g["blocks"] if b["kind"] != "port" and (re.search("[A-Za-z0-9]", b["name"]) or b["kind"] in GATES or b["pins"])}
    good, loose, home = {}, {}, {}
    for n in g["nets"]:
        home[n["id"]] = k = at(*n["segments"][0][:2]) if n["segments"] else 0
        T = n["terminals"]
        good[k] = good.get(k, 0) + (len(T) > 1 and any(t.get("block") in named for t in T) and all(t.get("block") in named or "port" in t for t in T))
    for i in g["issues"]:
        if i["type"] in ("dangling_wire", "arrow_without_wire"):
            k = home.get(i.get("net")) or at(i["x"], i["y"])
            loose[k] = loose.get(k, 0) + 1
    out = {k for k in {*good, *loose} if k and loose.get(k, 0) >= 3 and loose[k] > more * good.get(k, 0)}
    if not out:
        return g
    gone = {b["id"] for b in g["blocks"] if at(b["bbox"][0], b["bbox"][1]) in out}
    busy = {t.get("block") for n in g["nets"] if home[n["id"]] not in out for t in n["terminals"]}
    gone -= busy
    g["blocks"] = [b for b in g["blocks"] if b["id"] not in gone]
    for b in g["blocks"]:
        b["parent"] = None if b["parent"] in gone else b["parent"]
    g["nets"] = [n for n in g["nets"] if home[n["id"]] not in out]
    g["issues"] = [i for i in g["issues"] if (home.get(i.get("net")) or at(i["x"], i["y"])) not in out and i.get("block") not in gone] + [
        {"type": "not_a_block_diagram", "x": round(float(st[k][0] * cell), 1), "y": round(float(st[k][1] * cell), 1),
         "detail": f"drawing left out: {loose[k]} lines end nowhere, {good.get(k, 0)} join named blocks"} for k in sorted(out)]
    g["others"] = len(out)
    return g


def _sober(g, prim):
    """Pages are full of marks that are no drawing: bullets, ornaments, photographs. Report them once or not at all."""
    lines = prim.segments + [(*a, *b) for q in prim.shapes for a, b in zip(q, q[1:] + q[:1])]
    if any(len(n["terminals"]) > 1 for n in g["nets"]):
        def lost(i):
            return i["type"] == "arrow_without_wire" and min(
                max(min(s[0], s[2]) - i["x"], i["x"] - max(s[0], s[2]), 0) + max(min(s[1], s[3]) - i["y"], i["y"] - max(s[1], s[3]), 0)
                for s in lines) > 3 * scale.EM
        g["issues"] = [i for i in g["issues"] if not lost(i)]
        return g
    open_ = [i for i in g["issues"] if i["type"] in ("dangling_wire", "arrow_without_wire", "single_ended_net", "gap_bridged")]
    g["issues"] = [i for i in g["issues"] if i not in open_ and i.get("net") is None]
    g["nets"] = []
    if open_ and lines:
        g["issues"].append({"type": "no_connection_read", "x": open_[0]["x"], "y": open_[0]["y"],
                            "detail": f"{len(open_)} loose line ends or marks here, but no connection"})
    return g


def _sense(g):
    """How well a reading holds together, as (points, share of them that is good): wires that lead from one named block to another speak for it, loose
    ends, arrowheads without a wire and nameless blocks against it."""
    named = {b["id"] for b in g["blocks"] if b["name"] or b["kind"] in ("mux", "container", *GATES)}
    good = sum(len(n["terminals"]) > 1 and all(t.get("block") in named or t.get("port") for t in n["terminals"]) for n in g["nets"])
    bad = sum(i["type"] in ("dangling_wire", "arrow_without_wire", "single_ended_net", "unnamed_block", "no_connection_read") for i in g["issues"]) + \
        sum(len(n["other_labels"]) for n in g["nets"])
    return good - bad, good / max(good + bad, 1)


def _best(tries):
    """The reading that makes most sense. One that lost the arrowheads another one saw is out, however tidy it looks."""
    share = [sum(any(t.get("arrow") for t in n["terminals"]) for n in g["nets"]) / max(len(g["nets"]), 1) for g in tries]
    sense = [_sense(g) for g in tries]
    top = max(q[0] for q in sense)
    seen = max(a for a, q in zip(share, sense) if q[0] >= top - max(10, .4 * abs(top)))       # by a reading that is not much worse
    return tries[max((k for k, a in enumerate(share) if a >= .5 * seen), key=lambda k: sense[k])]


def _kinds(g):
    """What the page holds, in words."""
    out = ["diagram"] if any(len(n["terminals"]) > 1 for n in g["nets"]) else []
    out += ["blocks without connections"] if g["blocks"] and not out else []
    out += ["table"] if g["tables"] else []
    out += ["timing diagram"] if g.get("waves") else []
    out += ["chart"] if g.get("charts") else []
    out += ["other drawing"] if g.get("others") else []
    return out + (["text"] if sum(len(t.split()) for t in g["text"]) >= 20 else []) or ["nothing readable"]


def _extract(page, tile=4096, force_raster=False, ocr=True):
    """Pick the best source for each part of the page, read each part at the size of its letters, and join the results."""
    t0 = time.time()
    page.remove_rotation()
    turned, keep = 0.0, []
    for _ in range(4):                                     # straighten first; refine until nothing is left
        ds, regions, R = [] if force_raster else vector.drawings(page), _regions(page), page.rect
        if force_raster:
            regions = [(R, 200)]
        a = _tilt(page, ds, regions)
        if abs(a) < .01:
            break
        turned += a
        keep.append(survey.straighten(page, a))
        page = keep[-1][0]
    ds = [d for d in ds if not (d["rect"].width > .9 * R.width and d["rect"].height > .9 * R.height and d["stroke"] is None)]
    has_text = not force_raster and bool(page.get_text("words"))
    if ocr and not force_raster and not ds and not has_text:
        g = smallprint.extract(page)
        if g:
            return _signed(g, ["raster"], t0, turned), page
    drawn = vector.letters(ds, page) if ocr else []
    mode = (["vector"] if ds else []) + (["raster"] if regions else []) + (["ocr"] if drawn else [])

    letter = {id(d) for d in drawn}
    areas = scale.of_page(page, [d["rect"] for d in ds if id(d) not in letter], [d["rect"] for d in drawn])
    pictures = {tuple(r): scale.of_picture(page, r, min(dpi, 400)) for r, dpi in regions}
    areas += [q for v in pictures.values() for q in v]
    groups = scale.factors(areas) or [(1.0, [])]
    def marks(f, own, words=None):
        """Everything drawn or written in the areas `own`, read f times as large. `words`: read before, in page units."""
        mine = lambda q, by=0: len(groups) == 1 or any(a.x0 * f - by <= (q[0] + q[2]) / 2 <= a.x1 * f + by and
                                                        a.y0 * f - by <= (q[1] + q[3]) / 2 <= a.y1 * f + by for a in own)
        extra = []
        boxes = [d["rect"] for d in drawn if mine(tuple(d["rect"] * f), 1)]
        if boxes:
            r = boxes[0]
            for b in boxes:
                r = r | b
            r = (r + (-3, -3, 3, 3)) & R
            sheet = scale.Sheet(page, f)
            extra = raster.extract(sheet, r * f, dpi=300, tile=tile, lines=False, dark=survey.look(sheet, r * f)["dark"]).words
            real = [fitz.Rect(w[:4]) * f for w in page.get_text("words")]
            extra = [w for w in extra if not any(fitz.Rect(w[:4]).intersects(o) for o in real)]
        prim = Primitives() if force_raster else vector.extract(page, f, ds, extra)
        for r, dpi in regions:
            here = [a for a in own if any(a == q for q, _ in pictures[tuple(r)])]
            if len(groups) > 1 and not here:
                continue
            if len(groups) > 1:                            # only the drawings of this size, with the names around them
                m = 6 * scale.EM / f
                whole, r = r, here[0]
                for a in here[1:]:
                    r = r | a
                r = (r + (-m, -m, m, m)) & whole
            sheet = scale.Sheet(page, f, dpi if not ds and not has_text else None)
            seen = survey.look(sheet, r * f)
            q = raster.extract(sheet, r * f, dpi=min(400, dpi / f if dpi / f > 165 else 200), tile=tile, ocr=ocr and words is None,
                               threshold=seen["threshold"], dark=seen["dark"])
            prim.segments += q.segments
            prim.shapes += q.shapes
            prim.blobs += q.blobs
            prim.tips += q.tips
            prim.stubs += q.stubs
            prim.words += [w for w in q.words if not any(
                fitz.Rect(w[:4]).intersects(fitz.Rect(o[:4])) for o in prim.words if o[5] == 1.0)]
        if words is not None:
            prim.words = [(*(v * f for v in w[:4]), *w[4:]) for w in words]
        for a, b, c, d in prim.stubs:                      # a short stroke that leads from a block to a name is a wire
            k = 1 if abs(c - a) < abs(d - b) else 0
            way = 1 if (c, d)[k] > (a, b)[k] else -1
            if any(w[0] - 1 < (a + c) / 2 < w[2] + 1 and w[1] - 1 < (b + d) / 2 < w[3] + 1 for w in prim.words):
                continue                                   # it is an I
            if any(w[1 - k] - 1 < (c, d)[1 - k] < w[3 - k] + 1 and -2 < (w[k] - (c, d)[k] if way > 0 else (c, d)[k] - w[k + 2]) < 9 for w in prim.words):
                prim.segments.append((min(a, c), min(b, d), max(a, c), max(b, d)))
        if len(groups) > 1:
            for k in ("segments", "blobs", "tips", "pads"):
                setattr(prim, k, [q for q in getattr(prim, k) if mine(q, 1)])
            prim.shapes = [q for q in prim.shapes if mine(bbox(q), 1)]
            prim.words = [w for w in prim.words if mine(w, 5 * scale.EM)]
        return prim, [(*(v / f for v in w[:4]), *w[4:]) for w in prim.words]

    def result(prim, f):
        grids = tables.take_out(prim)
        g = graph.build(prim, R.width * f, R.height * f)
        g["tables"], g["waves"], g["charts"] = grids, prim.waves, prim.charts
        g = scale.back(_sober(g, prim), f)
        lines[id(g)] = [tuple(v / f for v in s) for s in prim.segments + [(*a, *b) for q in prim.shapes for a, b in zip(q, q[1:] + q[:1])]]
        return g

    graphs, seen_words, lines = [], [], {}
    for f, own in groups:
        prim, words = marks(f, own)
        seen_words += words
        tries = [result(prim, f)]
        if any(len(groups) == 1 or any(a == q for a in own for q, _ in pictures[tuple(r)]) for r, _ in regions):
            # Pixels are read differently at every size. Take the size at which the drawing makes most sense.
            tries += [result(marks(f * k, own, words)[0], f * k) for k in SIZES if R.get_area() * f * f < 1.2e7 and _sense(tries[0])[1] < .97]
        g = _best(tries)
        graphs.append(_figures(g, lines[id(g)], scale.EM / f, 1.5 if ds else 4))         # a picture is read with more loose ends
    g = scale.together(graphs)
    if has_text:
        g["text"] = page.get_text(sort=True).splitlines()
    else:
        if regions and ocr and len(groups) > 1:            # what stands beside the drawings
            for r, dpi in regions:
                q = pictures[tuple(r)]
                f = scale.EM / (scale._middle([(v, 1) for _, v in q if v]) or scale.EM)
                more = raster.extract(scale.Sheet(page, f, dpi), r * f, dpi=max(200, min(300, dpi / f)), tile=tile, lines=False).words
                seen_words += [(*(v / f for v in w[:4]), w[4]) for w in more if not any(
                    o[0] < (w[0] + w[2]) / 2 / f < o[2] and o[1] < (w[1] + w[3]) / 2 / f < o[3] for o in seen_words)]
        g["text"] = tables.joined_text(seen_words)
    g["kinds"] = _kinds(g)
    g["letters_pt"] = [round(scale.EM / f, 1) for f, _ in groups]
    return _signed(g, mode, t0, turned), page


def extract_page(page, **options):
    """One page on its own, with its connections. Use extract_file to follow signals across pages."""
    g, _ = _extract(page, **options)
    g["connections"] = link.connections([g])
    return g


COL = [(.85, .1, .1), (.1, .45, .9), (.1, .6, .25), (.8, .4, 0), (.55, .2, .8), (0, .6, .65), (.8, .1, .55)]


def overlay(page, g):
    """Draw what was understood on top of the original page, one colour per net."""
    sh = page.new_shape()
    for i, n in enumerate(g["nets"]):
        for x0, y0, x1, y1 in n["segments"]:
            sh.draw_line((x0, y0), (x1, y1))
        if n["segments"]:
            sh.finish(color=COL[i % len(COL)], width=2.4, stroke_opacity=.6, closePath=False)
    for b in g["blocks"]:
        if b.get("outline"):
            sh.draw_polyline([fitz.Point(*q) for q in (*b["outline"], b["outline"][0])])
        else:
            sh.draw_rect(fitz.Rect(b["bbox"]))
        sh.finish(color=(.95, .55, 0) if b["kind"] == "port" else (0, .55, .2), width=2, stroke_opacity=.7, closePath=False)
    for i in g["issues"]:
        sh.draw_circle((i["x"], i["y"]), 9)
        sh.finish(color=(1, 0, 0), width=2)
    sh.commit()


def parse_pages(text, count):
    """"all" or nothing means every page; otherwise numbers and ranges such as 3 or 2,5-7."""
    text = text.strip().lower()
    if text in ("", "all"):
        return list(range(1, count + 1))
    out = set()
    for part in text.replace(" ", ",").split(","):
        if part:
            a, _, b = part.partition("-")
            if not a.isdigit() or (b and not b.isdigit()) or part.endswith("-"):
                raise ValueError(f"'{part}' is not a page number or a range like 5-7")
            a, b = int(a), int(b or a)
            if not 1 <= a <= b <= count:
                raise ValueError(f"'{part}' is outside pages 1 to {count}")
            out |= set(range(a, b + 1))
    if not out:
        raise ValueError("no page number given")
    return sorted(out)


def read(path, tile=4096, force_raster=False, ocr=True, pages=None, progress=None):
    """Read the pages and join them. Returns the result and the pages themselves, straightened.
    `progress(page number, how many are done, how many in all)` is called before each page."""
    doc = fitz.open(path)
    if doc.needs_pass:
        raise ValueError("this PDF needs a password; save a copy without one first")
    if not doc.is_pdf:                                     # png, jpg, svg ...
        doc = fitz.open("pdf", doc.convert_to_pdf())
    pages = list(pages or range(1, len(doc) + 1))
    graphs, sheets = [], []
    for i, no in enumerate(pages):
        if progress:
            progress(no, i, len(pages))
        try:
            g, page = _extract(doc[no - 1], tile, force_raster, ocr)
        except Exception as e:                             # one damaged page must not stop the others
            if len(pages) == 1:
                raise
            page = doc[no - 1]
            g = {"page_size_pt": list(page.rect.br), "blocks": [], "nets": [], "other_text": [], "tables": [], "text": [], "mode": "failed", "seconds": 0,
                 "straightened_deg": 0, "kinds": ["could not be read"],
                 "issues": [{"type": "page_failed", "x": 20, "y": 20, "detail": f"{type(e).__name__}: {e}"}]}
        g["page"] = no
        graphs.append(g)
        sheets.append(page)
    result = {"pages": graphs, "connections": link.connections(graphs)}
    result["blocks"] = link.by_block(graphs, result["connections"])
    return result, sheets


def save(result, sheets, out):
    """Write connections.csv, blocks.csv, graph.json and overlay.pdf; also tables.csv and text.txt if there is anything for them."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "graph.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    cols = ["signal", "from_page", "from_block", "from_port", "to_page", "to_block", "to_port", "width", "direction", "status", "check",
            "from_id", "to_id", "net"]
    with open(out / "connections.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(result["connections"])
    cols = ["page", "block", "text_inside", "port", "port_type", "direction", "signal", "width", "connected_block", "connected_port", "connected_page", "status",
            "check", "block_id", "connected_id", "net"]
    with open(out / "blocks.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerows(result["blocks"])
    found = [(g["page"], k + 1, r) for g in result["pages"] for k, t in enumerate(g.get("tables", [])) for r in t["rows"]]
    if found:
        with open(out / "tables.csv", "w", newline="", encoding="utf-8-sig") as fh:
            csv.writer(fh).writerows([["page", "table"] + [f"column {i + 1}" for i in range(max(len(r) for *_, r in found))]] + [[p, k, *r] for p, k, r in found])
    if any(g.get("text") for g in result["pages"]):
        (out / "text.txt").write_text("\n".join(f"--- page {g['page']} ({', '.join(g['kinds'])}) ---\n" + "\n".join(g["text"]) + "\n"
                                                 for g in result["pages"]), encoding="utf-8")
    marked = fitz.open()
    for g, page in zip(result["pages"], sheets):
        marked.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
        overlay(marked[-1], g)
    marked.save(out / "overlay.pdf", garbage=3, deflate=True)


def extract_file(path, out=None, tile=4096, force_raster=False, ocr=True, pages=None):
    """Returns {"pages": [...], "connections": [...], "blocks": [...]}; also writes the files if `out` is given.
    `pages` is a list of page numbers starting at 1; leave it out for the whole document."""
    result, sheets = read(path, tile, force_raster, ocr, pages)
    if out is not None:
        save(result, sheets, out)
    return result
