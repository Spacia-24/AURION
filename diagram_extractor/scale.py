"""How large is this drawing? Every distance used later is counted in letters, never in points or pixels.

A drawing can be printed small in a column of text, fill a wall-sized sheet, or be scanned at any resolution. What
stays the same is how the lettering relates to wires, gaps and arrowheads. So the lettering is measured first, the
drawing is read as if its letters were EM high, and positions are turned back at the end.
"""
import math
import cv2
import numpy as np
import pymupdf as fitz
from .survey import pick_threshold

EM = 7.0        # letters of a drawing are brought to this size before it is read
CAP = .72       # height of a capital or digit, in units of the letter size
LOW = .53       # height of a small letter such as an x


class Sheet:
    """A page seen f times as large. It offers what the pixel reader needs from a page, and enlarges coarse
    pictures smoothly."""

    def __init__(self, page, f, dpi=None):
        self.page, self.f, self.dpi = page, f, dpi         # dpi: resolution of the picture, if the page is only a picture
        self.rect = fitz.Rect(0, 0, page.rect.width * f, page.rect.height * f)

    def get_pixmap(self, matrix, clip=None, **options):
        clip = fitz.Rect(clip) / self.f if clip is not None else None
        return self.page.get_pixmap(matrix=fitz.Matrix(matrix.a * self.f, matrix.d * self.f), clip=clip, **options)

    def smooth(self, zoom, clip):
        """The clip in grey at this zoom, read at the picture's own resolution and enlarged; None if there is no need to."""
        own = (self.dpi or 0) / 72
        up = zoom * self.f / own if own else 0
        if up < 1.25:
            return None
        clip = (fitz.Rect(clip) / self.f + (-4 / own, -4 / own, 4 / own, 4 / own)) & self.page.rect
        pix = self.page.get_pixmap(matrix=fitz.Matrix(own, own), clip=clip, colorspace=fitz.csGRAY, alpha=False)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w]
        big = cv2.resize(img, None, fx=up, fy=up, interpolation=cv2.INTER_CUBIC)
        return big, int(round(pix.x * up)), int(round(pix.y * up))


def _middle(pairs):
    """Median of (value, weight)."""
    pairs = sorted(pairs)
    half, n = sum(w for _, w in pairs) / 2, 0
    for v, w in pairs:
        n += w
        if n >= half:
            return v
    return None


def _letter_size(heights):
    """The size of the lettering, in the unit of the heights. Capitals, digits and tall letters are CAP high, the other
    small letters LOW, so one size shows as two heights; the size that explains most letters is taken."""
    h = np.sort(np.asarray(heights, float)) - .7           # a letter is a little thicker in a picture
    h = h[h > 2]
    if not len(h):
        return None
    at = lambda c: int((np.abs(h - c) <= .06 * c + .5).sum())
    return float(max(np.unique(h), key=lambda c: (at(c) + at(c * LOW / CAP), c))) / CAP


def of_picture(page, region, dpi):
    """[(area, letter size in points or None)] of a picture, from its pixels: one entry for each drawing in it, or the
    whole picture if there is none. A drawing is where the marks are far larger than letters."""
    zoom = min(dpi / 72, math.sqrt(5e7 / max(region.get_area(), 1)))
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=region, colorspace=fitz.csGRAY, alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w]
    ink = (img < pick_threshold(img)).astype(np.uint8)
    every = cv2.connectedComponentsWithStats(ink, connectivity=8)[2][1:].astype(int)
    # letters are strokes that differ from what is right around them, dark on light or light on dark
    k = np.ones((max(9, int(.075 * dpi)) | 1,) * 2, np.uint8)
    st = np.concatenate([cv2.connectedComponentsWithStats((q > 70).astype(np.uint8), connectivity=8)[2][1:] for q in (
        cv2.subtract(cv2.morphologyEx(img, cv2.MORPH_CLOSE, k), img), cv2.subtract(img, cv2.morphologyEx(img, cv2.MORPH_OPEN, k)))]).astype(int)
    w, h = st[:, 2], st[:, 3]
    bar = (st[:, 4] > .8 * w * h) & (w < .6 * h)           # an l or a 1, but also every dash of an upright dashed wire
    st = st[(h >= 4) & (h <= img.shape[0] / 6) & (w <= 1.6 * h) & (w >= .08 * h) & (st[:, 4] > .12 * w * h) & ~bar]
    if len(st) < 8:
        return [(region, None)]
    st = st[np.lexsort((st[:, 0], st[:, 1] + st[:, 3]))]
    x, base, w, h = st[:, 0], st[:, 1] + st[:, 3], st[:, 2], st[:, 3]
    good = np.zeros(len(st), bool)
    for i in range(len(st)):                               # letters stand close beside others on the same line
        j = np.arange(i + 1, min(i + 200, len(st)))
        near = (base[j] - base[i] <= .12 * h[i] + 1) & (np.abs(x[j] - x[i]) < 1.5 * h[i] + w[i]) & (np.abs(x[j] - x[i]) > 1) & \
               (np.maximum(h[j], h[i]) < 1.7 * np.minimum(h[j], h[i]))
        if near.any():
            good[i] = True
            good[j[near]] = True
    if good.sum() < 8:
        return [(region, None)]
    st, usual = st[good], float(np.median(h[good]))
    size = _letter_size(st[:, 3])
    if size is None:
        return [(region, None)]
    whole = [(region, size / zoom)]
    # the drawings: line work close together
    big = every[(np.maximum(every[:, 2], every[:, 3]) > 6 * usual) & (np.minimum(every[:, 2], every[:, 3]) > 1.2 * usual)]
    if not len(big) or big[:, 2:4].prod(1).max() > .5 * img.size and len(big) < 3 and big[:, 4].max() < 4:
        return whole
    cell = max(1, int(1.5 * usual))
    grid = np.zeros((img.shape[0] // cell + 2, img.shape[1] // cell + 2), np.uint8)
    for bx, by, bw, bh, _ in big:
        grid[by // cell:(by + bh) // cell + 1, bx // cell:(bx + bw) // cell + 1] = 1
    _, _, parts, _ = cv2.connectedComponentsWithStats(cv2.dilate(grid, np.ones((3, 3), np.uint8)), connectivity=8)
    out, cx, cy = [], st[:, 0] + st[:, 2] / 2, st[:, 1] + st[:, 3] / 2
    for px, py, pw, ph, _ in parts[1:]:
        x0, y0, x1, y1 = (px + 1) * cell, (py + 1) * cell, (px + pw - 1) * cell, (py + ph - 1) * cell
        own = st[(cx > x0) & (cx < x1) & (cy > y0) & (cy < y1)]
        if len(own) >= 8 or min(x1 - x0, y1 - y0) > 5 * usual:
            r = fitz.Rect((x0 + pix.x) / zoom, (y0 + pix.y) / zoom, (x1 + pix.x) / zoom, (y1 + pix.y) / zoom) & region
            out.append((r, (_letter_size(own[:, 3]) if len(own) >= 40 else size) / zoom))        # a handful of letters may mislead
    return out or whole


def of_page(page, marks, glyphs):
    """[(area, letter size or None)] for every separate figure among the marks of a page."""
    if not marks:
        return []
    spans = [(fitz.Rect(s["bbox"]), s["size"], len(s["text"].split())) for b in page.get_text("dict")["blocks"] for l in b.get("lines", [])
             for s in l["spans"] if s["text"].strip()]
    usual = _middle([(z, n) for _, z, n in spans]) or 10
    cell = max(1.25 * usual, math.sqrt(page.rect.get_area() / 4e6))
    grid = np.zeros((int(page.rect.height / cell) + 3, int(page.rect.width / cell) + 3), np.uint8)
    boxes = [(max(int(r.x0 / cell), 0), max(int(r.y0 / cell), 0), int(r.x1 / cell) + 1, int(r.y1 / cell) + 1) for r in marks]
    for x0, y0, x1, y1 in boxes:
        grid[y0:y1 + 1, x0:x1 + 1] = 1
    _, lab = cv2.connectedComponents(cv2.dilate(grid, np.ones((3, 3), np.uint8)), connectivity=8)
    areas = {}
    for r, (x0, y0, _, _) in zip(marks, boxes):
        k = lab[min(y0, lab.shape[0] - 1), min(x0, lab.shape[1] - 1)]
        areas[k] = areas[k] | r if k in areas else fitz.Rect(r)
    out = []
    for a in areas.values():
        inside = [(z, n) for r, z, n in spans if a.contains(fitz.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))]
        drawn = [(g.height, 1) for g in glyphs if a.contains(fitz.Point((g.x0 + g.x1) / 2, (g.y0 + g.y1) / 2))]
        words = sum(n for _, n in inside)
        size = _middle(inside) if words >= 3 and 3 * words >= len(drawn) / 5 else _middle(drawn) / CAP if len(drawn) >= 8 else _middle(inside) if inside else None
        out.append((a, size))
    return out


def factors(areas):
    """Groups of figures that can be read together: [(factor, areas)]. Without any letters the size is left as it is."""
    known = [s for _, s in areas if s]
    rest = _middle([(s, a.get_area()) for a, s in areas if s]) if known else EM
    groups = []
    for a, s in sorted(((a, s or rest) for a, s in areas), key=lambda q: -q[1]):
        if groups and groups[-1][0] < 1.5 * s:             # that much difference does no harm
            groups[-1][1].append((a, s))
        else:
            groups.append((s, [(a, s)]))
    return [(EM / _middle([(s, a.get_area() ** .5) for a, s in g]), [a for a, _ in g]) for _, g in groups]


def back(g, f):
    """Turn the positions in a result into positions on the page itself."""
    r = lambda q: [round(float(v) / f, 2) for v in q]
    g["page_size_pt"] = r(g["page_size_pt"])
    for t in g.setdefault("tables", []):
        t["bbox"] = r(t["bbox"])
    for b in g["blocks"]:
        b["bbox"] = r(b["bbox"])
        if b.get("outline"):
            b["outline"] = [r(q) for q in b["outline"]]
    for n in g["nets"]:
        n["segments"] = [r(q) for q in n["segments"]]
        for t in n["terminals"]:
            t["at"] = r(t["at"])
    for i in g["issues"]:
        i["x"], i["y"] = r((i["x"], i["y"]))
    return g


def together(graphs):
    """One result for the page from the results of its figures."""
    out = graphs[0]
    for g in graphs[1:]:
        nb, nn = len(out["blocks"]), len(out["nets"])
        block = lambda i: i and f"B{int(i[1:]) + nb}"
        net = lambda i: i and f"N{int(i[1:]) + nn}"
        for b in g["blocks"]:
            b["id"], b["parent"] = block(b["id"]), block(b["parent"])
        for n in g["nets"]:
            n["id"] = net(n["id"])
            for t in n["terminals"]:
                if "block" in t:
                    t["block"] = block(t["block"])
        for i in g["issues"]:
            if "block" in i:
                i["block"] = block(i["block"])
            if "net" in i:
                i["net"] = net(i["net"])
        for k in ("waves", "charts", "others"):
            out[k] = out.get(k, 0) + g.get(k, 0)
        for k in ("blocks", "nets", "issues", "tables", "other_text"):
            out[k] = out[k] + g[k]
    return out
