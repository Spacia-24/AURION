"""Read exact geometry and text from the PDF itself. No rendering, so page size is irrelevant.

Distances are in the units of scale.py: the page is read f times as large, so that its letters are EM high.
"""
import math
from .gates import assemble, behind, bent, classify
from .graph import block_arrow, simplify
from .model import Primitives, bbox
from .scale import EM

SMALL = 16      # a filled mark smaller than this is a dot or an arrowhead
THIN = 2.5      # a filled rectangle thinner than this is really a line


def drawings(page):
    """The visible drawing commands of a page, each with a rectangle, a fill and a stroke colour."""
    out = []
    W, H = page.rect.width, page.rect.height
    for d in page.get_drawings():
        fill, stroke = d.get("fill"), d.get("color")
        if d.get("fill_opacity") is not None and d["fill_opacity"] < .02:
            fill = None                                    # transparent text boxes and click areas
        if d.get("stroke_opacity") is not None and d["stroke_opacity"] < .02:
            stroke = None
        if stroke is None and (fill is None or min(fill) > 0.97):
            continue                                       # invisible / white mask
        if stroke is not None and min(stroke) > .97 and (fill is None or min(fill) > .97) and not any(d["rect"] in o["rect"] for o in out if o["fill"] and min(o["fill"]) < .97):
            continue                                       # white on white, the ground under a text
        r = d["rect"]
        if r.x1 < 0 or r.y1 < 0 or r.x0 > W or r.y0 > H:
            continue
        out.append({"rect": r, "fill": fill, "stroke": stroke, "items": d["items"], "closed": d.get("closePath")})
    return out


def _dot(d):
    r = d["rect"]
    return len(d["items"]) <= 8 and all(i[0] == "c" for i in d["items"]) and .8 < r.width / max(r.height, .01) < 1.25


def is_letter(d):
    """Text is sometimes drawn as filled outlines. Such a path is small, has no stroke, and has curves or many corners."""
    if d["fill"] is None or d["stroke"] not in (None, d["fill"]) or any(i[0] in ("re", "qu") for i in d["items"]):
        return False
    curves = sum(i[0] == "c" for i in d["items"])
    return (curves >= 2 or len(d["items"]) >= 8) and not _dot(d)


def letters(ds, page):
    """The paths that look like letters, if there are enough of them to be a text."""
    most = min(page.rect.width, page.rect.height) / 12
    q = [d for d in ds if d["rect"].height < most and is_letter(d)]
    return q if len(q) >= 6 else []


def _corner(q):
    """Where the two straight parts joined by a rounded corner would meet; None if the curve is not a corner."""
    a, b, c, d = q
    b = b if math.dist(a, b) > .01 else c
    c = c if math.dist(c, d) > .01 else b
    u, v = (b[0] - a[0], b[1] - a[1]), (c[0] - d[0], c[1] - d[1])
    det = v[0] * u[1] - u[0] * v[1]
    lu, lv = math.hypot(*u), math.hypot(*v)
    if lu < .01 or lv < .01 or abs(det) < .85 * lu * lv:
        return None
    t = (v[0] * (d[1] - a[1]) - v[1] * (d[0] - a[0])) / det
    x = a[0] + t * u[0], a[1] + t * u[1]
    return x if 0 < t * lu < 1.5 * math.dist(a, d) else None


def _path(items, f):
    """Flatten one path into runs of connected points. Each run comes twice: with rounded corners made sharp, as for a
    wire, and with curves followed closely, as for an outline."""
    runs, curve = [], None                                 # curve: where the present row of curves began in the sharp run
    for it in items:
        if it[0] in "lc":
            q = [(v.x * f, v.y * f) for v in it[1:5 if it[0] == "c" else 3]]
            if not runs or math.dist(runs[-1][1][-1], q[0]) >= .05:
                runs.append(([q[0]], [q[0]]))
                curve = None
            sharp, fine = runs[-1]
            if it[0] == "l":
                sharp.append(q[1])
                fine.append(q[1])
                curve = None
                continue
            near = [tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d for a, b, c, d in zip(*q))
                    for t in (.17, .33, .5, .67, .83, 1)]
            fine += near
            curve = len(sharp) - 1 if curve is None else curve
            a = sharp[curve]
            if .5 < math.dist(a, q[3]) < 3 * EM and min(abs(a[0] - q[3][0]), abs(a[1] - q[3][1])) < .5:
                sharp[curve + 1:] = [q[3]]                 # a bump that ends level with its beginning: a jump over another wire
                continue
            x = _corner(q) if math.dist(q[0], q[3]) < 4 * EM else None
            sharp += [x, q[3]] if x else near
    return runs


def _thin(poly):
    """The middle line of a filled outline that is only as wide as a line; None for anything else."""
    n = len(poly)
    area = abs(sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(n))) / 2
    a, b = max(((p, q) for p in poly for q in poly), key=lambda e: math.dist(*e)) if n <= 12 else (poly[0], poly[0])
    L = math.dist(a, b)
    if L < 3 or area > THIN * L or area > .3 * L * L:
        return None
    u = (b[0] - a[0]) / L, (b[1] - a[1]) / L
    if n <= 12 and any(abs((q[0] - a[0]) * u[1] - (q[1] - a[1]) * u[0]) > THIN for q in poly):
        return None                                        # bent
    ends = [[q for q in poly if math.dist(q, e) <= min(THIN * 1.5, .5 * L)] for e in (a, b)]
    (x0, y0), (x1, y1) = (((min(q[0] for q in e) + max(q[0] for q in e)) / 2, (min(q[1] for q in e) + max(q[1] for q in e)) / 2) for e in ends)
    if abs(y1 - y0) < .05 * L and abs(y1 - y0) < THIN:
        y0 = y1 = (y0 + y1) / 2
    elif abs(x1 - x0) < .05 * L and abs(x1 - x0) < THIN:
        x0 = x1 = (x0 + x1) / 2
    return x0, y0, x1, y1


def _head(poly):
    """(tip, middle of the back) if this solid outline is an arrowhead: a triangle, with or without a notch in its back."""
    p = simplify(poly, .05 * max(b - a for a, b in ((min(v), max(v)) for v in zip(*poly))))
    if len(p) not in (3, 4):
        return None
    best = None
    for i in range(len(p)):
        a, b = p[i - 1], p[(i + 1) % len(p)]
        la, lb, back = math.dist(p[i], a), math.dist(p[i], b), math.dist(a, b)
        if max(la, lb) < 1.2 * min(la, lb) and (best is None or back / max(la, lb) < best[0]):
            best = back / max(la, lb), p[i], ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), p[(i + 2) % len(p)]
    if not best or best[0] > 1.93:
        return None
    _, tip, back, notch = best
    if len(p) == 4 and math.dist(tip, notch) >= .97 * math.dist(tip, back):
        return None                                        # a diamond, not a notch
    return tip, back


def _joined(shapes):
    """One outline for areas of the same colour that belong together: a box made of two crossing ones for the sake of
    round corners, or a bar with arrow points at its ends. Returns the outlines, and (from, to) for points that touch
    another block."""
    out, links = [], []
    boxes = [bbox(p) for p, _, _ in shapes]
    area = lambda b: (b[2] - b[0]) * (b[3] - b[1])
    gone = set()
    for i, (p, fill, stroke) in enumerate(shapes):
        if fill is None or stroke not in (None, fill) or i in gone:
            continue
        for j, (o, fill2, stroke2) in enumerate(shapes):
            if j == i or j in gone or fill2 != fill or stroke2 not in (None, fill):
                continue
            a, b = boxes[i], boxes[j]
            both = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
            if both[0] > both[2] + 1 or both[1] > both[3] + 1:
                continue
            head = _head(o)
            if head and area(b) < area(a):
                tip, back = head
                k = 0 if abs(tip[0] - back[0]) > abs(tip[1] - back[1]) else 1
                if abs(max(a[k] - back[k], back[k] - a[k + 2])) < 2 and a[1 - k] - 2 < tip[1 - k] < a[3 - k] + 2:
                    gone.add(j)
                    links.append((i, back, tip))
            elif both[0] < both[2] and both[1] < both[3] and len(p) == len(o) == 4 and area(both) > .7 * max(area(a), area(b)):
                gone.add(j)
                boxes[i] = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])
                x0, y0, x1, y1 = boxes[i]
                shapes[i] = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], fill, stroke
    for i, (p, _, _) in enumerate(shapes):
        if i not in gone:
            out.append(p)
    return out, [(back, tip) for i, back, tip in links if i not in gone]


def extract(page, f=1.0, ds=None, extra=()):
    """`extra` are words that were read from letters drawn as outlines; whatever was drawn there is not line work."""
    p, W, H, rounds = Primitives(), page.rect.width * f, page.rect.height * f, []
    words = [(*(v * f for v in w[:4]), w[4], 1.0) for w in dict.fromkeys(tuple(w[:5]) for w in page.get_text("words")) if w[4].strip()] + list(extra)

    def is_box(x0, y0, x1, y1):
        """Boxes on dense pages are only as tall as their text; anything that small must have text in it to count."""
        w, h = x1 - x0, y1 - y0
        return min(w, h) >= 8 or (min(w, h) >= 4.5 and max(w, h) >= 8 and any(
            x0 < (q[0] + q[2]) / 2 < x1 and y0 < (q[1] + q[3]) / 2 < y1 for q in words))
    shapes, big, pieces = [], [], []
    for d in drawings(page) if ds is None else ds:
        fill, stroke = d["fill"], d["stroke"]
        r = d["rect"] * f
        if extra and (is_letter(d) or any(w[0] - 1 < (r.x0 + r.x1) / 2 < w[2] + 1 and w[1] - 1 < (r.y0 + r.y1) / 2 < w[3] + 1 and
                                          r.height < 1.3 * (w[3] - w[1]) and r.width < 1.1 * (w[2] - w[0]) + 1 for w in extra)):
            continue
        solid = fill and min(fill) < 0.97
        if len(d["items"]) in (6, 7, 9, 10) and max(r.width, r.height) < 3 * SMALL and all(i[0] == "l" for i in d["items"]):
            run = _path(d["items"], f)[0][0]
            if block_arrow(run[:-1] if math.dist(run[0], run[-1]) < .5 else run):
                shapes.append((run[:-1] if math.dist(run[0], run[-1]) < .5 else run, fill, stroke))
                continue                                   # a hollow arrow, however short
        if solid and max(r.width, r.height) < SMALL and min(r.width, r.height) > THIN:
            if min(r.width, r.height) > 4 and .8 < r.width / r.height < 1.25 and len(d["items"]) >= 4 and all(it[0] == "c" for it in d["items"]):
                rounds.append(tuple(r))
                continue
            p.blobs.append(tuple(r))
            if all(it[0] in ("re", "qu") for it in d["items"]) and .7 < r.width / r.height < 1.4:
                p.pads.append(tuple(r))
            continue
        for it in d["items"]:
            if it[0] == "re":
                q = it[1] * f
                box = [(q.x0, q.y0), (q.x1, q.y0), (q.x1, q.y1), (q.x0, q.y1)]
            elif it[0] == "qu":
                q = it[1]
                box = [(v.x * f, v.y * f) for v in (q.ul, q.ur, q.lr, q.ll)]
            else:
                continue
            x0, y0, x1, y1 = bbox(box)
            w, h = x1 - x0, y1 - y0
            if w > 0.9 * W and h > 0.9 * H:
                continue                                   # page frame / background
            if min(w, h) <= THIN:
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                p.segments.append((x0, cy, x1, cy) if w > h else (cx, y0, cx, y1))
            elif is_box(x0, y0, x1, y1):
                shapes.append((box, fill, stroke))
        for run, fine in _path(d["items"], f):
            closed = len(run) > 3 and math.dist(run[0], run[-1]) < 0.5
            if not closed and (d["closed"] or d["stroke"] is None) and len(run) > 2:
                run, fine, closed = run + [run[0]], fine + [fine[0]], True
            x0, y0, x1, y1 = bbox(fine if closed else run)
            size = max(x1 - x0, y1 - y0)
            slim = _head(fine[:-1]) if closed and solid and 3 < size < SMALL else None
            if slim and min(x1 - x0, y1 - y0) > .15 * size and stroke in (None, fill):
                p.blobs.append((x0, y0, x1, y1))           # a slim arrowhead
                continue
            thin = _thin(fine) if closed and solid else None
            if thin:
                p.segments.append(thin)
                continue
            head = _head(fine[:-1]) if closed and solid and SMALL <= size < 6 * EM else None
            if head and stroke in (None, fill) and not any(x0 < (q[0] + q[2]) / 2 < x1 and y0 < (q[1] + q[3]) / 2 < y1 for q in words):
                big.append((head, fine[:-1], fill))
            elif closed and is_box(x0, y0, x1, y1):
                if not (x1 - x0 > 0.9 * W and y1 - y0 > 0.9 * H):
                    shapes.append((fine[:-1], fill, stroke))
            elif closed and stroke is not None and 2.5 < min(x1 - x0, y1 - y0) < 8 and 8 <= size < 40 and len(run) > 4 and not any(
                    x0 < (q[0] + q[2]) / 2 < x1 and y0 < (q[1] + q[3]) / 2 < y1 for q in words) and all(
                    min(abs(a[0] - b[0]), abs(a[1] - b[1])) < .5 or max(abs(a[0] - b[0]), abs(a[1] - b[1])) < .5 * min(x1 - x0, y1 - y0) for a, b in zip(run, run[1:])):
                p.marks.append((x0, y0, x1, y1))
            elif closed and size < SMALL:
                w, h = x1 - x0, y1 - y0
                if len(fine) > 8 and min(w, h) > 1.2 and .75 < w / h < 1.33:
                    p.rings.append((x0, y0, x1, y1))       # the small circle that inverts a signal
                continue                                   # outline of a dot or an arrowhead
            elif stroke is not None:
                pieces.append((run, fine))
    for x0, y0, x1, y1 in rounds:                          # a round terminal in a wire: the wire goes on behind it
        x, y, R = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0 + y1 - y0) / 4
        ends = [(u, v) for s in p.segments + [(*a, *b) for run, _ in pieces for a, b in zip(run, run[1:])] for (u, v), (q, w) in ((s[:2], s[2:]), (s[2:], s[:2]))
                if .5 * R < math.dist((u, v), (x, y)) < R + 1.5 and abs((q - u) * (y - v) - (w - v) * (x - u)) < 1.5 * max(math.dist((u, v), (q, w)), 1e-6) and
                math.dist((q, w), (x, y)) > math.dist((u, v), (x, y)) + 1]
        if len(ends) >= 2:
            p.segments += [(u, v, x, y) for u, v in ends]
        else:
            p.blobs.append((x0, y0, x1, y1))
    made, _ = assemble([fine for _, fine in pieces])       # gates and other outlines drawn in separate strokes
    gone = set()
    for poly, own in made:
        x0, y0, x1, y1 = bbox(poly)
        if classify(poly) or any(x0 < (q[0] + q[2]) / 2 < x1 and y0 < (q[1] + q[3]) / 2 < y1 for q in words):
            shapes.append((poly, None, (0, 0, 0)))
            gone |= set(own)
    tips = [(bbox(q), classify(q)) for q, _, _ in shapes if len(q) > 6]
    for i, (run, fine) in enumerate(pieces):
        if i in gone:
            continue
        if bent(fine) and any(g and g[0] == "or" and behind(b, g[1], fine) for b, g in tips):
            p.behind.append(fine)
            continue
        p.segments += [(*a, *b) for a, b in zip(run, run[1:]) if math.dist(a, b) > 0.2]
    # A large solid triangle is the end of a thick wire if a line runs into its back, and otherwise the end of a bar.
    for (tip, back), poly, fill in big:
        L = math.dist(tip, back)
        u = (tip[0] - back[0]) / L, (tip[1] - back[1]) / L
        axis = (back[0] - 2 * u[0], back[1] - 2 * u[1], *tip)
        if any(abs((s[2] - s[0]) * u[0] + (s[3] - s[1]) * u[1]) > .95 * math.dist(s[:2], s[2:]) and (_on(s[:2], axis) or _on(s[2:], axis) or _on(back, s))
               for s in p.segments):
            _arrow(p, back, tip)
        else:
            shapes.append((poly, fill, None))
    p.words = words = _underscores(words, p)
    # what was drawn in the same place before, and painted over since, is not to be seen
    box = [bbox(q) for q, _, _ in shapes]
    shapes = [q for i, q in enumerate(shapes) if not any(shapes[j][1] is not None and max(abs(u - v) for u, v in zip(box[i], box[j])) < 1
                                                         for j in range(i + 1, len(shapes)))]
    p.shapes, links = _joined(shapes)
    for back, tip in links:                                # a bar whose point touches a block is joined to it
        if any(_on(tip, (*a, *b), 3) for q in p.shapes if not _around(q, back) for a, b in zip(q, q[1:] + q[:1])):
            u = [(b - a) / math.dist(back, tip) for a, b in zip(back, tip)]
            _arrow(p, [c - 1 * v for c, v in zip(back, u)], [c + 2 * v for c, v in zip(tip, u)])
    return p


def _underscores(words, p):
    """Some programs draw the underscore of a name as a short line between two words."""
    out, short = list(words), [s for s in p.segments if abs(s[1] - s[3]) < .3 and .5 < abs(s[2] - s[0]) < EM]
    for s in sorted(short):
        x0, x1 = min(s[0], s[2]), max(s[0], s[2])
        fits = lambda w: w[1] + .6 * (w[3] - w[1]) < s[1] < w[3] + .1 * (w[3] - w[1])
        a = next((w for w in out if fits(w) and abs(w[2] - x0) < .25 * (w[3] - w[1])), None)
        b = next((w for w in out if fits(w) and abs(w[0] - x1) < .25 * (w[3] - w[1]) and w is not a), None)
        if a and b:
            out = [w for w in out if w is not a and w is not b] + [(a[0], min(a[1], b[1]), b[2], max(a[3], b[3]), f"{a[4]}_{b[4]}", min(a[5], b[5]))]
            p.segments.remove(s)
    return out


def _around(poly, q):
    x0, y0, x1, y1 = bbox(poly)
    return x0 < q[0] < x1 and y0 < q[1] < y1


def _on(q, s, tol=1.5):
    """Does the point lie on the line piece?"""
    L = math.dist(s[:2], s[2:])
    if L < .01:
        return False
    t = max(0, min(1, ((q[0] - s[0]) * (s[2] - s[0]) + (q[1] - s[1]) * (s[3] - s[1])) / L ** 2))
    return math.hypot(s[0] + t * (s[2] - s[0]) - q[0], s[1] + t * (s[3] - s[1]) - q[1]) < tol


def _arrow(p, a, tip):
    """A wire that ends in an ordinary arrowhead, in place of a large one."""
    L = math.dist(a, tip)
    p.segments.append((*a, *tip))
    x, y = tip[0] + (a[0] - tip[0]) * min(4 / L, .5), tip[1] + (a[1] - tip[1]) * min(4 / L, .5)
    p.blobs.append((x - 2, y - 2, x + 2, y + 2))
