"""Small pictures from the web or a slide: letters 6 to 10 pixels tall, wires one pale pixel wide and a few pixels apart.

Two things differ from a scan. The picture is cleaned by comparing every pixel with the colour around it and then
enlarged, so that wires, dots and arrowheads get their usual size. And the names are read first, as whole strips: at
this size letters run into each other and into the wires, so they cannot be picked out one by one. The strips are
wiped before the wires are read.
"""
import math
import re
from collections import Counter
import cv2
import numpy as np
import pymupdf as fitz
from . import graph, names, raster, scale

TO = 300           # dpi of the enlarged picture
WIDEST = 2000      # pixels; anything larger is a scan and not a small picture
SMALL = 10         # height of capitals in pixels, up to which a picture counts as small
WIRE = .9, 1.0, 1.1   # and the thickness of its wires, in points


def pixels(page, dpi):
    pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), colorspace=fitz.csRGB, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w * 3].reshape(pix.h, pix.w, 3)


def letter_height(img):
    """Usual height of the letters in pixels; None if there are hardly any."""
    ink = (clean(img, 8) < 150).astype(np.uint8)
    for shape in ((1, 25), (25, 1)):
        ink &= 1 - cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(shape, np.uint8))
    _, _, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    st = st[1:].astype(float)
    st = st[(st[:, 3] >= 4) & (st[:, 3] <= 60) & (st[:, 2] <= 1.5 * st[:, 3]) & (st[:, 2] >= .12 * st[:, 3])]
    if len(st) < 20:
        return None
    st = st[:4000]
    x0, y1, h = st[:, 0], st[:, 1] + st[:, 3], st[:, 3]
    gap = x0[None] - (x0 + st[:, 2])[:, None]              # letters stand close beside letters of the same height
    near = (np.abs(y1[None] - y1[:, None]) <= 2) & (np.abs(h[None] - h[:, None]) <= 2) & (gap > -2) & (gap < h[:, None])
    np.fill_diagonal(near, False)
    good = near.any(0) | near.any(1)
    if good.sum() < 20:
        return None
    guess = float(np.median(h[good]))
    # titles and block names are often larger; what counts is the size of the names on the wires
    pic, own = clean(img, guess), []
    for x0, y0, x1, y1, wire in strips(pic, guess):
        if wire:
            _, _, st, _ = cv2.connectedComponentsWithStats((pic[y0:y1, x0:x1] < 150).astype(np.uint8), connectivity=8)
            own += [q[3] for q in st[1:] if q[3] >= 4]
    return float(np.percentile(own, 75)) if len(own) >= 20 else guess


def clean(img, letters):
    """Dark strokes on white, whatever the fills were; light text on a dark block comes out dark on white too."""
    k = max(9, int(2.4 * letters)) | 1
    diff = np.abs(img.astype(np.int16) - cv2.medianBlur(img, k)).max(2).astype(np.float32)
    # a wide area of one colour is a fill, also in its corners, where the colour around it is another one
    three = np.ones((3, 3), np.uint8)
    flat = ((cv2.dilate(img, three) - cv2.erode(img, three)).max(2) <= 16).astype(np.uint8)
    _, lab, st, _ = cv2.connectedComponentsWithStats(flat, connectivity=4)
    wide = st[:, 4] > 3 * letters ** 2
    n = max(3, int(.45 * letters))                         # the inside of a thick line is flat too, but narrow
    wide &= np.isin(np.arange(len(st)), lab[cv2.morphologyEx(flat, cv2.MORPH_OPEN, np.ones((n, n), np.uint8)) > 0])
    wide[0] = False
    wide = wide[lab]
    diff[wide] = 0
    for d in range(1, 5):                                  # the rim of such an area is compared with the area itself
        for dy, dx in ((0, d), (0, -d), (d, 0), (-d, 0)):
            m = np.float32([[1, 0, dx], [0, 1, dy]])
            size = img.shape[1], img.shape[0]
            there = cv2.warpAffine(wide.astype(np.uint8), m, size, flags=cv2.INTER_NEAREST) > 0
            colour = cv2.warpAffine(img, m, size, flags=cv2.INTER_NEAREST)
            other = np.abs(img.astype(np.int16) - colour).max(2)
            diff = np.where(there, np.minimum(diff, other), diff)
    strong = diff[diff > 60]
    return (255 - 255 * np.clip(diff / (np.percentile(strong, 80) if len(strong) else 255), 0, 1)).astype(np.uint8)


def _runs(ink, n, upright):
    """Straight strokes at least n long, as a mask and as (position, start, end)."""
    m = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((n, 1) if upright else (1, n), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    _, _, st, c = cv2.connectedComponentsWithStats(m, connectivity=8)
    q = [(c[i][0], st[i][1], st[i][1] + st[i][3]) if upright else (c[i][1], st[i][0], st[i][0] + st[i][2]) for i in range(1, len(st))
         if (st[i][2] if upright else st[i][3]) <= max(4, .8 * n)]
    return m, q


def wire_width(pic, letters):
    """Usual thickness of the wires in pixels, counting a grey pixel as part of one."""
    ink = (pic < 150).astype(np.uint8)
    dark, out = (255 - pic.astype(np.float32)) / 255, []
    for v, d in ((False, dark), (True, dark.T)):
        for c, a, b in _runs(ink, int(5 * letters), v)[1]:
            y = int(round(c))
            out += [float(np.median(d[max(y - 3, 0):y + 4, a:b].sum(0)))] * int(b - a)
    return max(1.0, float(np.median(out))) if out else 1.0


def strips(pic, letters):
    """Boxes (x0, y0, x1, y1, wire) in pixels that hold one line of text each. `wire` is the height of the wire
    on both sides if the text stands in a gap of a wire, or None."""
    ink = (pic < 150).astype(np.uint8)
    n = max(8, int(round(2.6 * letters)))
    flat, F = _runs(ink, n, False)
    up, _ = _runs(ink, n, True)
    text = ink & (1 - cv2.dilate(flat, np.ones((3, 1), np.uint8))) & (1 - cv2.dilate(up, np.ones((1, 3), np.uint8)))
    out = []

    def end(y, x, step):
        """The run may go on into a letter with a stroke at the same height. Go back to where only the wire is left."""
        r, back = int(round(y)), int(round(2.2 * letters))
        tall = lambda q: ink[max(r - int(.6 * letters), 0):r + int(.6 * letters) + 1, q].sum() > ink[max(r - 1, 0):r + 2, q].sum()
        far = [q for q in range(back) if 0 <= x - step * q < ink.shape[1] and tall(x - step * q)]
        last = -1
        for q in far:                                      # letters that follow each other, not a dot further along
            if q - last > 3:
                break
            last = q
        return x - step * (last + 1)
    F = sorted((y, a, b) for y, a, b in F)
    for y, a0, a1 in F:                                    # the next wire to the right at the same height
        ahead = [(b0 - a1, b0, yb) for yb, b0, b1 in F if abs(yb - y) <= 1.2 and b0 > a1]
        if not ahead:
            continue
        gap, b0, yb = min(ahead)
        a1, b0 = end(y, a1 - 1, 1) + 1, end(yb, b0, -1)
        gap = b0 - a1
        if not 1.5 * letters <= gap <= 30 * letters:
            continue
        c = (y + yb) / 2
        top, low = int(round(c - .68 * letters)), int(round(c + .72 * letters)) + 1
        part = text[max(top, 0):low, a1:b0]
        used = np.nonzero(part.any(0))[0]
        if len(used) and np.ptp(used) > .55 * gap and part.any(0).mean() > .45 and not up[max(top, 0):low, a1 + 2:b0 - 2].all(0).any():
            out.append((a1, max(top, 0), b0, low, (int(y), int(yb))))
    rest = text.copy()
    for x0, y0, x1, y1, _ in out:
        rest[y0:y1, max(x0 - 1, 0):x1 + 1] = 0
    joined = cv2.morphologyEx(rest, cv2.MORPH_CLOSE, np.ones((1, max(3, int(round(1.1 * letters)))), np.uint8), borderType=cv2.BORDER_CONSTANT, borderValue=0)
    joined &= 1 - cv2.dilate(up, np.ones((1, 3), np.uint8))    # never across the side of a block
    _, _, st, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)
    for i, (x, y, w, h, area) in enumerate(st):
        if i and .5 * letters <= h <= 4 * letters and w >= 1.4 * h and w >= 1.4 * letters:
            side = lambda c: up[y:y + h, min(c, up.shape[1] - 1)].any()       # do not take the side of a block along
            out.append((x if side(max(x - 1, 0)) else max(x - 1, 0), y, x + w if side(x + w) else x + w + 1, y + h, None))
    return out


# (how much more to take above and below, height of the strip for the reader, cleaned picture or not)
VIEWS = ((.0, 40, 1), (.1, 32, 1), (.1, 48, 1), (.2, 40, 1), (.05, 36, 1), (.05, 40, 0), (.1, 48, 0))


def read(pic, grey, boxes):
    """[(text, sure)] for the boxes: every strip is read in several sizes, and the readings are compared."""
    if not boxes:
        return []
    raw, big = (cv2.resize(p, None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC) for p in (grey, pic))
    readings = [[] for _ in boxes]
    for more, height, cleaned in VIEWS:
        crops = []
        for x0, y0, x1, y1, _ in boxes:
            m = more * (y1 - y0)
            c = (big if cleaned else raw)[int(max(0, y0 - m) * 6):int((y1 + m) * 6), x0 * 6:x1 * 6]
            c = cv2.resize(c, None, fx=height / c.shape[0], fy=height / c.shape[0], interpolation=cv2.INTER_AREA)
            crops.append(cv2.copyMakeBorder(c, 3, 3, 8, 8, cv2.BORDER_REPLICATE))
        for v, (t, _) in zip(readings, raster._recognise(crops)):
            v.append(t)
    out = names.settle(readings, [b[4] is not None for b in boxes])
    for i, (x0, y0, x1, y1, wire) in enumerate(boxes):
        if wire is None:
            out[i] = _spaced(out[i][0], big[y0 * 6:y1 * 6, x0 * 6:x1 * 6]), out[i][1]
    return out


def _spaced(text, strip):
    """Compare the spaces in the text with the gaps in the picture: two words are often run together (NearField)."""
    ink = np.r_[False, (strip < 140).any(0), False].astype(np.int8)
    a, b = np.nonzero(np.diff(ink) == -1)[0], np.nonzero(np.diff(ink) == 1)[0]
    gaps = [(s, e) for s, e in zip(a[:-1], b[1:]) if e - s > 3]
    usual = np.median([e - s for s, e in gaps]) if gaps else 0
    wide = [(s + e) / 2 / strip.shape[1] * len(text) for s, e in gaps if e - s > 1.6 * usual]
    if usual:                                              # and where a space was read but the gap is not empty, there is a "_"
        text = "".join("_" if c == " " and not any(abs(i + .5 - at) < 2.5 for at in wide) else c for i, c in enumerate(text))
    for s, e in reversed(gaps):
        if e - s > 2 * usual:
            at = (s + e) / 2 / strip.shape[1] * len(text)
            near = [m.start() + 1 for m in re.finditer("[a-z][A-Z]", text) if abs(m.start() + 1 - at) < 2]
            if near and " " not in text[max(int(at) - 1, 0):int(at) + 2]:
                text = text[:near[0]] + " " + text[near[0]:]
    return text


def extract(page):
    """The graph of a page that is one small picture, or None if it is not one.
    So few pixels leave doubt about where an arrowhead or a dot begins. The wires are therefore read at several
    sizes, the reading with the fewest contradictions is kept, and a wire that no other reading confirms is marked."""
    info = page.get_image_info()
    if len(info) != 1 or fitz.Rect(info[0]["bbox"]).get_area() < .5 * page.rect.get_area():
        return None
    m = info[0]["transform"]
    dpi = info[0]["width"] / math.hypot(m[0], m[1]) * 72
    if dpi * max(page.rect.width, page.rect.height) / 72 > WIDEST:
        return None
    img = pixels(page, dpi)
    letters = letter_height(img)
    if not letters or letters > SMALL:
        return None
    pic = clean(img, letters)
    boxes = strips(pic, letters)
    if sum(b[4] is not None for b in boxes) < 4:
        return None                                        # names stand clear of the wires: the usual way reads them better
    words = [(b, *t) for b, t in zip(boxes, read(pic, cv2.cvtColor(img, cv2.COLOR_RGB2GRAY), boxes)) if t[0]]
    wires, thick = without_names(pic, [w[0] for w in words], letters), wire_width(pic, letters)
    graphs = [_graph(page, wires, words, letters, dpi, size / thick * dpi / 72) for size in WIRE]
    g = _best(graphs)
    for n in g["nets"]:
        ends = [(t, has_arrowhead(pic, t["at"][0] * dpi / 72, t["at"][1] * dpi / 72, t["side"], letters)) for t in n["terminals"] if t.get("side")]
        if any(seen for _, seen in ends) or not any(t["arrow"] for t in n["terminals"]):
            for t, seen in ends:
                if seen is not None and seen != bool(t["arrow"]):
                    t["arrow"] = seen
                    _doubt(g, n, t["at"], "the arrowhead here was read differently at another size")
    g["tables"], g["text"] = [], [" ".join(w[1].split()) for w in sorted(words, key=lambda w: (w[0][1], w[0][0]))]
    g["kinds"], g["letters_pt"] = ["diagram" if g["nets"] else "blocks without connections" if g["blocks"] else "nothing readable"], [round(letters * 72 / dpi / scale.CAP, 1)]
    return g


def _doubt(g, net, at, why):
    net["status"] = "review"
    g["issues"].append({"type": "read_once", "x": at[0], "y": at[1], "net": net["id"], "detail": why})


def has_arrowhead(pic, x, y, side, letters):
    """Look at the pixels where a wire meets a block: does the wire get clearly thicker there? None if it cannot be told."""
    dark = (255 - pic.astype(np.float32)) / 255
    if side in ("top", "bottom"):
        dark, x, y = dark.T, y, x
    step, most = 1 if side in ("right", "bottom") else -1, max(4, int(.8 * letters))
    x, y, far = int(x), int(round(y - .5)), max(18, int(2.5 * letters))
    if not (most < y < dark.shape[0] - most - 1 and 0 <= x + step * far < dark.shape[1]):
        return None
    y = max((y - 1, y, y + 1), key=lambda r: dark[r, x + step * (far - 2)])
    width = []
    for t in range(far):                                   # thickness of the ink around the wire, column by column outwards
        c, h, ends = dark[:, x + step * t], dark[y, x + step * t], 0
        for s in (-1, 1):
            q = y + s
            while abs(q - y) <= most and c[q] > .25:
                h, q = h + c[q], q + s
            ends += abs(q - y) > most
        width.append(99 if ends == 2 and t > 3 else float(h))
    wire = float(np.median(width[-6:]))
    if wire > 4:
        return None
    edge = int(np.argmax(width[:4]))
    first = next((t for t in range(edge + 1, 8) if width[t] <= .75 * width[edge]), 8)      # the outline ends here
    best = 0
    for w in width[first + 1:first + 2 + int(1.3 * letters)]:
        if w == 99:                                        # another wire crosses
            break
        best = max(best, w - wire)
    return best > 2.7


def without_names(pic, boxes, letters):
    wiped = pic.copy()
    keep = _runs((pic < 150).astype(np.uint8), max(8, int(round(2.6 * letters))), True)[0]
    for x0, y0, x1, y1, wire in boxes:
        y0, y1 = max(y0 - 1, 0), y1 + 1
        part = wiped[y0:y1, x0:x1]
        part[cv2.dilate(keep[y0:y1, x0:x1], np.ones((1, 3), np.uint8)) == 0] = 255
        if wire:                                           # and the wire goes on where its name stood
            mid = (x0 + x1) // 2
            wiped[wire[0], max(x0 - 1, 0):mid + 1] = wiped[wire[1], mid:x1 + 1] = 0
    return wiped


def _graph(page, wires, words, letters, dpi, f):
    """Read the wires with the picture made f times as large; positions in the result are those on the page."""
    W, H, k = page.rect.width * f, page.rect.height * f, 72 / dpi * f
    big = cv2.resize(wires, (int(round(W * TO / 72)), int(round(H * TO / 72))), interpolation=cv2.INTER_CUBIC)
    doc = fitz.open()
    p = doc.new_page(width=W, height=H)
    p.insert_image(p.rect, stream=cv2.imencode(".png", big)[1].tobytes())
    prim = raster.extract(p, p.rect, dpi=TO, ocr=False, cleaned=True)
    prim.segments = without_echoes(prim.segments, prim.shapes)
    for (x0, y0, x1, y1, wire), text, sure in words:
        if wire:                                           # just around its own wire, clear of the next one
            y0, y1 = (sum(wire) + 1 - .8 * letters) / 2, (sum(wire) + 1 + .8 * letters) / 2
        prim.words.append((x0 * k, y0 * k, x1 * k, y1 * k, text, 1.0 if sure else .5))
    prim.shapes = [P for P in prim.shapes if not _loop(P, prim)]
    g = graph.build(prim, W, H)
    return scale.back(g, f)


def _loop(P, prim):
    """The white area between a few wires has corners like a block, but no name in it, and its sides run on."""
    x0, y0, x1, y1 = min(q[0] for q in P), min(q[1] for q in P), max(q[0] for q in P), max(q[1] for q in P)
    if any(x0 < (w[0] + w[2]) / 2 < x1 and y0 + 3 < (w[1] + w[3]) / 2 < y1 - 3 for w in prim.words):
        return False
    past = lambda lo, hi, a, b: min(hi, b) - max(lo, a) > 5 and (a < lo - 6 or b > hi + 6)
    return any(abs(q[1] - q[3]) < 1 and min(abs(q[1] - y0), abs(q[1] - y1)) < 2 and past(x0, x1, q[0], q[2]) or
               abs(q[0] - q[2]) < 1 and min(abs(q[0] - x0), abs(q[0] - x1)) < 2 and past(y0, y1, q[1], q[3]) for q in prim.segments)


def _best(graphs):
    def sign(n):
        """What a wire says, in a form that can be compared between readings."""
        return n["label"], tuple(sorted((t.get("name") or t.get("port") or "", t.get("side") or "", bool(t["arrow"])) for t in n["terminals"]))
    signs = [Counter(sign(n) for n in g["nets"]) for g in graphs]

    def faults(i):
        g = graphs[i]
        return 3 * sum(len(n["other_labels"]) for n in g["nets"]) + \
            sum(q["type"] in ("dangling_wire", "single_ended_net", "arrow_without_wire", "unnamed_block") for q in g["issues"]) + \
            sum(sum(not o[s] for o in signs) for s in signs[i])
    best = min(range(len(graphs)), key=faults)
    for n in graphs[best]["nets"]:
        if len(graphs) > 1 and sum(s[sign(n)] > 0 for s in signs) < 2:
            _doubt(graphs[best], n, n["terminals"][0]["at"] if n["terminals"] else n["segments"][0][:2], "this wire was read differently at another size")
    return graphs[best]


def without_echoes(segments, shapes, off=4):
    """Drop a short piece that runs close beside a much longer line, such as the coloured rim of a block."""
    sides = [(*a, *b) for P in shapes for a, b in zip(P, P[1:] + P[:1])] + list(segments)
    out = []
    for q in segments:
        v = 1 if abs(q[0] - q[2]) < 1 else 0 if abs(q[1] - q[3]) < 1 else None
        n = math.dist(q[:2], q[2:])
        if v is None or n > 25 or not any(
                abs(o[1 - v] - o[3 - v]) < 1 and .3 < abs(o[1 - v] - q[1 - v]) < off and math.dist(o[:2], o[2:]) > 2 * n and
                min(o[v], o[v + 2]) < min(q[v], q[v + 2]) + 1 and max(o[v], o[v + 2]) > max(q[v], q[v + 2]) - 1 for o in sides):
            out.append(q)
    return out
