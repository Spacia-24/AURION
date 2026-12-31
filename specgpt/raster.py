"""Picture of a drawing -> Shapes (lines, boxes, dots, arrowheads, text), for netlist.build."""
import shutil
import subprocess
import cv2
import numpy as np
from .netlist import Shapes, _seg_dist


def _runs(mask, axis):
    """Median ink run length: the line width in pixels."""
    m = mask if axis else mask.T
    d = np.diff(np.pad(m.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    a, b = np.nonzero(d == 1), np.nonzero(d == -1)
    return b[1] - a[1]


def line_width(ink):
    r = np.concatenate([_runs(ink, 0), _runs(ink, 1)])
    r = r[r < 30]
    return int(np.bincount(r).argmax()) if len(r) else 3


def _find_boxes(ink, lines_only, w, gap):
    """Closed outlines whose corners all stop there. Areas merely enclosed by crossing
    wires fail that test, because the wires run on past the corner."""
    cs, _ = cv2.findContours((~ink).astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    H, W = ink.shape
    out = []
    for c in cs:
        x, y, bw, bh = cv2.boundingRect(c)
        if min(bw, bh) < gap or bw > 0.9 * W and bh > 0.5 * H or x == 0 or y == 0:
            continue
        lx, ly = c[c[:, 0, 0].argmin(), 0]
        if not lines_only[ly, max(0, lx - 2):lx].any():
            continue                                       # the hole of a large letter
        area = cv2.contourArea(c)
        if area < 0.55 * bw * bh:
            continue
        hull = cv2.convexHull(c)
        if area < 0.93 * cv2.contourArea(hull):
            continue                                       # boxes are convex; wire faces often not
        poly = cv2.approxPolyDP(hull, 0.5 * w, True)[:, 0].astype(float)
        if len(poly) < 4:
            continue
        mid = poly.mean(0)
        area2 = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(poly, np.roll(poly, -1, 0)))
        ok = True
        for i, p in enumerate(poly):
            nb = (poly[i - 1], poly[(i + 1) % len(poly)])
            for q, o in (nb, nb[::-1]):
                d = p - q
                L = np.hypot(*d)
                if L < 0.3 * min(bw, bh):            # part of a curve, not a corner
                    continue
                d /= L
                skip = np.hypot(*(p - o))                  # a clipped corner: start beyond it
                skip = skip if skip < 4 * w else 0
                nrm = np.array([d[1], -d[0]])
                if np.dot(nrm, p - mid) < 0:
                    nrm = -nrm
                # along the outline's own centre, past the corner
                pts = [p + nrm * w * 0.6 + d * t for t in np.linspace(2.6 * w, 4.5 * w, 6) + skip]
                got = [lines_only[int(round(b)), int(round(a))] for a, b in pts
                       if 0 <= int(round(b)) < H and 0 <= int(round(a)) < W]
                if got and np.mean(got) > 0.8:
                    ok = False
        if ok:
            out.append((poly, c))
    return out


def _grow(poly, by):
    c = (poly.min(0) + poly.max(0)) / 2
    half = (poly.max(0) - poly.min(0)) / 2
    return (poly - c) * ((half + by) / half) + c


def _segments(mask, w, shortest):
    """Horizontal and vertical strokes as centre lines."""
    out = []
    for horizontal in (True, False):
        k = np.ones((1, shortest) if horizontal else (shortest, 1), np.uint8)
        m = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)
        n, lab, st, _ = cv2.connectedComponentsWithStats(m)
        for i, (x, y, bw, bh, _) in enumerate(st[1:], 1):
            t = bh if horizontal else bw
            if t > 1.5 * w + 1:                            # a line with a tiny step in it
                part = lab[y:y + bh, x:x + bw] == i
                part = part if horizontal else part.T
                size = part.sum(0); mid = (part * np.arange(len(part))[:, None]).sum(0) / np.maximum(size, 1)
                size = size <= 1.5 * w + 1
                marks = [k for k in range(1, len(mid)) if abs(mid[k] - mid[k - 1]) > 0.8 or size[k] != size[k - 1]]
                for k0, k1 in zip([0] + marks, marks + [len(mid)]):
                    if k1 - k0 >= shortest and size[k0]:
                        c = float(np.median(mid[k0:k1]))
                        out.append([x + k0, y + c, x + k1 - 1, y + c, True] if horizontal
                                   else [x + c, y + k0, x + c, y + k1 - 1, False])
                continue
            out.append([x, y + (bh - 1) / 2, x + bw - 1, y + (bh - 1) / 2, True] if horizontal
                       else [x + (bw - 1) / 2, y, x + (bw - 1) / 2, y + bh - 1, False])
    return out


def _join_dashes(segs, gap, w, ink):
    """Merge pieces in line with each other; several short even pieces = a dashed line."""
    out = []
    for horizontal in (True, False):
        g = [s for s in segs if s[4] == horizontal]
        i, j, c = (0, 2, 1) if horizontal else (1, 3, 0)
        g.sort(key=lambda s: (round(s[c] / (w + 1)), s[i]))
        rows = []
        for s in g:
            for r in reversed(rows[-40:]):
                if abs(r[0][c] - s[c]) <= w and -2 <= s[i] - r[-1][j] <= gap:
                    r.append(s); break
            else:
                rows.append([s])
        for r in rows:
            a, b = r[0], r[-1]
            m = list(a); m[j] = b[j]
            m[c] = m[c + 2] = float(np.median([s[c] for s in r]))
            holes = 0                                      # gaps that are really empty, not a dot
            for p, q in zip(r, r[1:]):
                mid, k = int((p[j] + q[i]) / 2), int(m[c])
                holes += not (ink[k - 1:k + 2, mid] if horizontal else ink[mid, k - 1:k + 2]).any()
            m[4] = holes >= 2
            out.append(m)
    return out


def _tidy(segs, boxes, arrows, dots, ink, w, u):
    """Reach across what stroke-finding cannot see: tiny steps and the gap at a dash's end."""
    extra, short = [], max(5, int(2.4 * w)) + 2 * w
    for i, j, c in ((0, 2, 1), (1, 3, 0)):
        same = [s for s in segs if (abs(s[1] - s[3]) < .6) == (c == 1)]
        for a in same:
            for b in same:
                off = abs(a[c] - b[c])
                if a is not b and abs(a[j] - b[i]) <= 2 * w and 0 < off <= short:
                    at = int((a[j] + b[i]) / 2); lo, hi = sorted((int(a[c]), int(b[c])))
                    strip = ink[lo:hi + 1, max(0, at - w):at + w + 1] if c == 1 else ink[max(0, at - w):at + w + 1, lo:hi + 1].T
                    if strip.any(1).all():                 # really drawn, not just close
                        extra.append((at, lo, at, hi, False) if c == 1 else (lo, at, hi, at, False))
                        a[j] = b[i] = at
    heads = [[(a[1][0], a[1][1]), (a[2][0], a[1][1]), (a[2][0], a[2][1]), (a[1][0], a[2][1])] for a in arrows]
    walls = [(*p, *q) for b in boxes + heads for p, q in zip(b, b[1:] + b[:1])] + [tuple(s[:4]) for s in segs if s[4]]
    fixed = len(walls) - sum(1 for s in segs if s[4])      # the box and arrow edges
    for s in segs:
        piece = not s[4] and max(abs(s[2] - s[0]), abs(s[3] - s[1])) <= 1.8 * u     # maybe a single dash
        if not s[4] and not piece:
            continue
        for i, j, c in ((0, 2, 1),) if abs(s[1] - s[3]) < .6 else ((1, 3, 0),):
            for e, sign in ((i, -1), (j, 1)):
                best = None
                for q in [] if piece else walls:
                    lo, hi = sorted((q[c], q[c + 2]))
                    if tuple(s[:4]) == q or not lo - 0.7 * u <= s[c] <= hi + 0.7 * u or abs(q[c] - q[c + 2]) < 1:
                        continue
                    t = min(max((s[c] - q[c]) / (q[c + 2] - q[c]), 0), 1)
                    d = (q[i] + t * (q[j] - q[i]) - s[e]) * sign
                    if -1 <= d <= 0.9 * u and (best is None or d < best):
                        best = d
                for dot in dots:                           # a junction dot straight ahead
                    d = (dot[i] - s[e]) * sign
                    if abs(dot[c] - s[c]) <= 1.5 * w and 0 < d <= 0.9 * u + 0.6 * dot[2] and (best is None or d < best):
                        best = d
                if best:
                    s[e] += sign * best
    # a dashed corner can have gaps on both sides: bring two loose ends together
    every = np.array([list(map(float, g[:4])) for g in segs] + [list(map(float, g)) for g in walls[:fixed]], float)

    def loose(n, e):
        d = _seg_dist(np.array([[segs[n][e], segs[n][e + 1]]], float), every)[0]
        d[n] = 99
        same = np.abs(every - np.array(segs[n][:4], float)).max(1) < 1
        d[same] = 99
        return d.min() > 1.6 * w
    ends = [(n, e) for n in range(len(segs)) for e in (0, 2)]
    for n, e in ends:
        if not segs[n][4] or abs(segs[n][1] - segs[n][3]) >= .6 and abs(segs[n][0] - segs[n][2]) >= .6 or not loose(n, e):
            continue
        flat = abs(segs[n][1] - segs[n][3]) < .6
        for m, g in ends:
            if m == n or (abs(segs[m][1] - segs[m][3]) < .6) == flat:
                continue
            h, v = ((n, e), (m, g)) if flat else ((m, g), (n, e))
            hx, hy = segs[h[0]][h[1]], segs[h[0]][h[1] + 1]
            vx, vy = segs[v[0]][v[1]], segs[v[0]][v[1] + 1]
            if abs(hx - vx) <= 0.9 * u and abs(hy - vy) <= 0.9 * u and loose(m, g):
                segs[h[0]][h[1]] = vx; segs[v[0]][v[1] + 1] = hy
                break
    return [tuple(s) for s in segs] + extra


def text_boxes(stats, ids, shape, u):
    """Group character blobs into lines of text. Underscores count as full-height characters."""
    m = np.zeros(shape, np.uint8)
    for i in ids:
        x, y, a, b = stats[i][:4]
        m[max(0, y - (int(0.6 * u) if b < 0.35 * u and a > b else 0)):y + b, x:x + a] = 1
    m = cv2.morphologyEx(np.pad(m, 20), cv2.MORPH_CLOSE, np.ones((1, max(3, int(0.85 * u))), np.uint8))[20:-20, 20:-20]
    n, lab = cv2.connectedComponents(m)
    out = {}
    for i in ids:
        x, y, a, b = (int(v) for v in stats[i][:4])
        k = lab[y + b // 2, x + a // 2]
        q = out.get(k)
        out[k] = (x, y, x + a, y + b) if q is None else (min(q[0], x), min(q[1], y), max(q[2], x + a), max(q[3], y + b))
    return [q for q in out.values() if q[3] - q[1] >= 0.4 * u]


def read_lines(gray, boxes, cache=None):
    """OCR every text line once. cache: [(crop, text)] from the other version, so that
    identical pixels always give identical text."""
    out, todo = [None] * len(boxes), []
    crops = [gray[y0:y1, x0:x1] for x0, y0, x1, y1 in boxes]
    index = {}
    for c, t in cache or []:
        index.setdefault((c.shape[0] // 4, c.shape[1] // 6), []).append((c, t))
    for i, c in enumerate(crops):
        a, b = c.shape[0] // 4, c.shape[1] // 6
        for key in ((a + p, b + q) for p in (0, -1, 1) for q in (0, -1, 1)):
            for d, t in index.get(key, ()):
                if same_picture(c, d):
                    out[i] = t; break
            if out[i] is not None:
                break
        if out[i] is None:
            todo.append(i)
    # O/0 and l/I/1 cannot be told apart reliably: keep the other version's spelling
    look = lambda t: t.upper().translate(str.maketrans("OIL|{}()", "0111[][]", " _.,'"))
    known = {look(t): t for _, t in cache or [] if len(t) > 3}
    # identical pictures of text are read together and vote on one spelling
    groups, where = [], {}
    for i in todo:
        c = crops[i]; a, b = c.shape[0] // 4, c.shape[1] // 6
        g = next((g for p in (0, -1, 1) for q in (0, -1, 1) for g in where.get((a + p, b + q), ())
                  if same_picture(c, crops[groups[g][0]])), None)
        if g is None:
            g = len(groups); groups.append([]); where.setdefault((a, b), []).append(g)
        groups[g].append(i)
    if groups and shutil.which("tesseract"):
        ask = [i for g in groups for i in g[:4]]
        votes = {i: [] for i in ask}
        for s in range(0, len(ask), 60):
            part = ask[s:s + 60]
            for h in (40, 48, 34):
                for i, t in zip(part, _ocr_batch([crops[i] for i in part], h)):
                    votes[i].append(t)
        for g in groups:
            v = [t for i in g[:4] for t in votes[i] if t]
            best = max(v, key=v.count) if v else ""
            best = known.get(look(best), best)
            for i in g:
                out[i] = best
    return [t or "" for t in out], crops


def same_picture(a, b):
    """Same text, allowing for a sub-pixel shift. Measured on 4.8 to 9 pt labels: equal text
    scores 41 at most, one different character (even 6 against 8) 58 at least."""
    if abs(a.shape[0] - b.shape[0]) > 3 or abs(a.shape[1] - b.shape[1]) > 3:
        return False
    H, W = max(a.shape[0], b.shape[0]) + 8, max(a.shape[1], b.shape[1]) + 8
    A, B = np.zeros((H, W), np.float32), np.zeros((H, W), np.float32)
    A[4:4 + a.shape[0], 4:4 + a.shape[1]] = 255.0 - a
    B[4:4 + b.shape[0], 4:4 + b.shape[1]] = 255.0 - b
    A, B = cv2.GaussianBlur(A, (0, 0), 0.8), cv2.GaussianBlur(B, (0, 0), 0.8)
    (sx, sy), _ = cv2.phaseCorrelate(B, A)
    if abs(sx) > 4 or abs(sy) > 4:
        sx = sy = 0
    for ox in (0, -0.4, 0.4):
        for oy in (0, -0.4, 0.4):
            C = cv2.warpAffine(B, np.float32([[1, 0, sx + ox], [0, 1, sy + oy]]), (W, H))
            worst = float(cv2.blur(np.abs(A - C), (3, 3)).max())
            if worst < 48:
                return True
            if worst > 140:
                return False                               # clearly different, stop early
    return False


def _ocr_batch(crops, H=40):
    """Stack the lines on one page, one per row, and read them in a single call."""
    pad, W = 34, 0
    scaled = []
    for c in crops:
        k = H / c.shape[0]
        c = cv2.resize(c, (max(4, int(c.shape[1] * k)), H), interpolation=cv2.INTER_CUBIC)
        if c.shape[1] < 0.95 * H:                          # a single character: show it four times
            c = np.hstack([c, np.full((H, 34), 255, np.uint8)] * 4)
        scaled.append(c); W = max(W, c.shape[1])
    page = np.full(((H + pad) * len(crops) + pad, W + 80), 255, np.uint8)
    for n, c in enumerate(scaled):
        y = pad + n * (H + pad); page[y:y + H, 40:40 + c.shape[1]] = c
    ok, png = cv2.imencode(".png", page)
    r = subprocess.run(["tesseract", "-", "-", "--psm", "6", "--dpi", "300", "-c", "load_system_dawg=0",
                        "-c", "load_freq_dawg=0", "tsv"], input=png.tobytes(), capture_output=True)
    text = [[] for _ in crops]
    for ln in r.stdout.decode("utf-8", "ignore").splitlines()[1:]:
        f = ln.split("\t")
        if len(f) >= 12 and f[11].strip() and f[0] == "5":
            n = int((int(f[7]) + int(f[9]) / 2 - pad / 2) // (H + pad))
            if 0 <= n < len(crops):
                text[n].append((int(f[6]), f[11].strip()))
    out = []
    for c, x in zip(crops, text):
        x = [t for _, t in sorted(x)]
        if c.shape[1] < 0.95 * c.shape[0] and x:
            x = "".join(x); x = [max(x, key=x.count)]
        out.append(" ".join(x))
    return out


def from_picture(rgb, cache=None):
    """Returns (Shapes in pixels, cache for the other version)."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    ink = gray < 150
    w = max(2, line_width(ink))
    # characters: small separate blobs
    n, lab, st, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8), connectivity=8)
    hs = st[1:, 3][(st[1:, 3] > 3 * w) & (st[1:, 3] < 25 * w) & (st[1:, 2] < 25 * w)]
    if len(hs) < 5:
        return Shapes(), []
    u = float(np.median(hs)) * 1.35                        # letter height -> text height
    # small blobs are text, unless they lie in a row like the pieces of a dashed line
    small = np.zeros(n, bool)
    small[1:] = (st[1:, 2] < 4 * u) & (st[1:, 3] < 3.2 * u)
    boxes = _find_boxes(ink, ink & ~small[lab], w, 1.0 * u)
    flat = np.zeros(n, bool)
    flat[1:] = (np.minimum(st[1:, 2], st[1:, 3]) <= 1.6 * w + 1) & (np.maximum(st[1:, 2], st[1:, 3]) >= 3 * w)
    dash = np.zeros(n, bool)
    for hor in (True, False):
        ids = [i for i in np.nonzero(flat & small)[0] if (st[i, 2] > st[i, 3]) == hor]
        for i in ids:
            for j in ids:
                a, b = (0, 1) if hor else (1, 0)
                if i != j and abs(st[i, b] - st[j, b]) <= 1 and \
                        0 < st[j, a] - (st[i, a] + st[i, 2 + a]) < 0.8 * st[i, 2 + a] + w and \
                        abs(st[i, 2 + a] - st[j, 2 + a]) <= 3:
                    dash[i] = dash[j] = True
            # or in line with ink on both sides, even if that ink touches something else
            x, y, a, b = (int(v) for v in st[i, :4])
            reach = int(0.8 * max(a, b)) + 2 * w
            if hor:
                row = ink[y + b // 2]
                dash[i] |= row[max(0, x - reach):max(0, x - 1)].any() and row[x + a + 1:x + a + reach].any()
    # an underscore sits between letters; a dash has letters above it, or none near
    q = st[np.nonzero(small & (~flat | (st[:, 3] > st[:, 2])))[0]]         # 1, I and l are letters too
    for i in np.nonzero(dash & (st[:, 2] > st[:, 3]))[0]:
        x, y, a, b = (int(v) for v in st[i, :4])
        base = (y - (q[:, 1] + q[:, 3]) < 0.35 * u) & (q[:, 1] < y - 0.3 * u) & (q[:, 1] + q[:, 3] <= y + b + 0.35 * u)
        shared = np.minimum(q[:, 0] + q[:, 2], x + a) - np.maximum(q[:, 0], x)
        beside = base & (shared > -0.3 * u) & (shared <= 0.3 * a)
        left = q[:, 0] + q[:, 2] / 2 < x + a / 2
        if np.any(beside & left) and np.any(beside & ~left) and not np.any(base & (shared > 0.3 * a)):
            dash[i] = False
    long = flat & (np.maximum(st[:, 2], st[:, 3]) > 1.6 * u)
    txt = small & ~dash & ~long
    txt[0] = False
    # a lone thin stroke is a piece of a dashed line unless it is in a box or beside letters
    solid = np.nonzero(txt & ~flat)[0]
    for i in np.nonzero(txt & flat)[0]:
        x, y, a, b = st[i, :4]
        if any(cv2.pointPolygonTest(c, (float(x + a / 2), float(y + b / 2)), False) >= 0 for _, c in boxes):
            continue
        q = st[solid]
        dx = np.maximum(q[:, 0] - (x + a), x - (q[:, 0] + q[:, 2]))
        dy = np.maximum(q[:, 1] - (y + b), y - (q[:, 1] + q[:, 3]))
        if not np.any((dx < 0.7 * u) & (dy < 0.35 * u)):
            txt[i] = False
    letters = txt[lab].astype(np.uint8)
    lines = text_boxes(st, np.nonzero(txt)[0], ink.shape, u)
    clean = np.where(letters > 0, gray, 255).astype(np.uint8)
    pad = [(max(0, a - 2), max(0, b - 2), c + 2, d + 2) for a, b, c, d in lines]
    texts, crops = read_lines(clean, pad, cache)
    words = []
    for t, b in zip(texts, lines):
        mid = ((b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0)
        ids = np.unique(lab[b[1]:b[3], b[0]:b[2]]); ids = ids[(ids > 0) & txt[ids]]
        bars = flat[ids] & (st[ids, 2] > st[ids, 3])
        strokes = len(ids) == 1 or 1 < len(ids) <= 4 and bars.sum() * 2 >= len(ids) and \
            np.all(st[ids, 4] <= 1.25 * w * (st[ids, 2] + st[ids, 3]))     # a lone mark, or only dashes and a corner
        if any(ch.isalnum() for ch in t) and not strokes or any(cv2.pointPolygonTest(c, mid, False) >= 0 for _, c in boxes):
            if t:
                words.append((t, b))
        else:                                              # dashes that looked like text
            txt[ids] = False
    # wires: what is left without text and box outlines
    rest = (ink & ~txt[lab]).astype(np.uint8)
    shapes = Shapes(words=words)
    area = np.zeros(rest.shape, np.uint8)
    for p, c in boxes:
        cv2.drawContours(area, [c], -1, 1, -1)
        shapes.boxes.append([tuple(map(float, v)) for v in _grow(p, w * 0.5)])
    k = 2 * (2 * w) + 1
    rest[cv2.dilate(area, np.ones((k, k), np.uint8)) > 0] = 0
    # dots and arrowheads: ink thicker than a line
    k = int(1.7 * w) + 1
    thick = cv2.morphologyEx(rest, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n2, _, s2, cen = cv2.connectedComponentsWithStats(thick)
    edge = np.full(rest.shape, 1, np.uint8)
    for p in shapes.boxes:
        cv2.polylines(edge, [np.round(np.array(p)).astype(np.int32)], True, 0, 1)
    near = cv2.distanceTransform(edge, cv2.DIST_L2, 3)
    for (x, y, a, b, _), (cx, cy) in zip(s2[1:], cen[1:]):
        if max(a, b) > 1.6 * u:
            continue
        d = near[y:y + b, x:x + a]
        if d.min() < 1.1 * u * 0.6:
            ty, tx = np.unravel_index(d.argmin(), d.shape)
            # the arrow points at the closest box edge
            shapes.arrows.append([(x + tx, y + ty), (x - w, y - w), (x + a + w, y + b + w)])
        else:
            shapes.dots.append((float(cx), float(cy), (max(a, b) / 2 + w) / 0.6))
    joined = []                                            # line hidden between two neighbouring dots
    for i, (x, y, r) in enumerate(shapes.dots):
        for q, z, t in shapes.dots[i + 1:]:
            if np.hypot(x - q, y - z) < 0.8 * (r + t) and min(abs(x - q), abs(y - z)) <= w:
                path = [rest[int(round(y + k * (z - y))), int(round(x + k * (q - x)))] for k in np.linspace(0, 1, 30)]
                if np.mean(path) > 0.95:
                    joined.append((x, y, q, z, False))
    thin = _join_dashes(_segments(rest & ~thick, w, max(5, int(2.4 * w))), 0.55 * u, w, rest)
    shapes.segs = _tidy(thin, shapes.boxes, shapes.arrows, shapes.dots, rest, w, u) + joined
    return shapes, list(zip(crops, texts)), w
