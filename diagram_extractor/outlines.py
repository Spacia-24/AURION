"""Find block outlines in a scan by the white area they enclose.

A line-based search loses a block when its corners are round or a wire breaks one side. The white area inside
is still whole, and its shape tells what it is: box, rounded box, circle, gate, mux, triangle, ALU or block arrow.
"""
import math
import cv2
import numpy as np
from .gates import classify
from .graph import block_arrow, simplify

LEAST = 9.0          # smaller white areas are the holes in letters
FLAT = 6.5           # but a box just as tall as its text may be this low


def ink_map(page, region, zoom, threshold, render, most=60e6, tile=4096, cleaned=False, k=2):
    """Ink of the whole region in one picture, reduced by k so that thin lines survive. Returns (map, px per pt, origin)."""
    import pymupdf as fitz
    while region.width * region.height * (zoom / k) ** 2 > most:
        k += 1
    tile -= tile % k
    X0, Y0 = int(region.x0 * zoom) // k * k, int(region.y0 * zoom) // k * k
    W, H = int(math.ceil(region.x1 * zoom)) - X0, int(math.ceil(region.y1 * zoom)) - Y0
    out = np.zeros((H // k + 1, W // k + 1), np.uint8)
    for y in range(0, H, tile):
        for x in range(0, W, tile):
            clip = fitz.Rect((X0 + x) / zoom, (Y0 + y) / zoom, min(X0 + x + tile, X0 + W) / zoom, min(Y0 + y + tile, Y0 + H) / zoom)
            if clip.is_empty:
                continue
            img, ox, oy = render(page, zoom, clip)
            ink = ink_of(img, threshold, zoom, cleaned)
            full = np.zeros((tile + 2 * k, tile + 2 * k), np.uint8)
            dx, dy = max(ox - X0 - x, 0), max(oy - Y0 - y, 0)
            ink = ink[:tile + k - dy, :tile + k - dx]
            full[dy:dy + ink.shape[0], dx:dx + ink.shape[1]] = ink
            small = full.reshape(full.shape[0] // k, k, full.shape[1] // k, k).max((1, 3))
            r, c = y // k, x // k
            part = out[r:r + small.shape[0], c:c + small.shape[1]]
            np.maximum(part, small[:part.shape[0], :part.shape[1]], out=part)
    return out, zoom / k, (X0 / zoom, Y0 / zoom)


def ink_of(img, threshold, zoom, cleaned=False):
    """Ink is what is dark, plus thin pale lines: narrow streaks clearly darker than the paper right beside them.
    In a cleaned picture the lines are dark already, and what is pale is their rim."""
    ink = (img < threshold).astype(np.uint8)
    rim = cv2.dilate((img < threshold - 30).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0      # the soft rim of dark ink is not a line of its own

    def streaks(width, thick, least, long):
        """Pale marks up to `width` wide and at least `long`, less dark than `least`."""
        k = int(width * zoom) | 1
        paler = cv2.subtract(cv2.morphologyEx(img, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)), img)
        if least is None:                                  # on clean paper even a hairline counts, on a grainy scan it does not
            least = min(45, 22 + 4 * float(np.percentile(paler[::3, ::3], 75)))
        weak = (paler > least).astype(np.uint8)
        weak[rim] = 0
        if not weak.any():
            return
        solid = np.ones((int(thick * zoom),) * 2, np.uint8)
        weak &= 1 - cv2.dilate(cv2.morphologyEx(weak, cv2.MORPH_OPEN, solid), solid)      # a strip of shadow, not a line
        n, lab, st, _ = cv2.connectedComponentsWithStats(weak, connectivity=8)
        keep = np.maximum(st[:, 2], st[:, 3]) > long * zoom
        keep[0] = False
        np.maximum(ink, keep[lab].astype(np.uint8), out=ink)
    streaks(2.6, 1.8, 45, 1.5)
    if not cleaned:
        streaks(4.2, 3.4, None, 9)                         # fainter ones only if they are too long to be the edge of a letter
    return ink


def _same(mask, draw):
    want = np.zeros_like(mask)
    draw(want)
    return (mask & want).sum() / max((mask | want).sum(), 1)


def _arc(cx, cy, rx, ry, a, b, n=9):
    return [(cx + rx * math.cos(math.radians(t)), cy + ry * math.sin(math.radians(t))) for t in np.linspace(a, b, n)]


def _round_shape(m, z):
    """Circle, rounded box or gate with one curved end, as a polygon in pixels; None if it is none of these."""
    h, w = m.shape
    fill = lambda P: lambda img: cv2.fillPoly(img, [np.round(np.array(P) * 16).astype(np.int32)], 1, shift=4)
    W, H = w - 1, h - 1
    tries = []
    if .85 < w / h < 1.18:
        tries.append(_arc(W / 2, H / 2, W / 2, H / 2, 0, 345, 24))
    q = min(w, h) // 2
    miss = [int((m[a, b] == 0).sum()) for a in (slice(0, q), slice(-q, None)) for b in (slice(0, q), slice(-q, None))]
    empty = not (m[0, 0] or m[0, -1] or m[-1, 0] or m[-1, -1])
    if empty and min(miss) > .3 * max(miss) and max(miss) > 0:       # all four corners are cut alike
        r = math.sqrt(sum(miss) / (4 - math.pi))
        if 2 * z < r <= .5 * min(w, h) + 1:
            r = min(r, W / 2, H / 2)
            tries.append(_arc(W - r, r, r, r, -90, 0) + _arc(W - r, H - r, r, r, 0, 90) + _arc(r, H - r, r, r, 90, 180) + _arc(r, r, r, r, 180, 270))
    if not tries and m.sum() > .985 * w * h:
        return None
    box = list(tries)
    a, b = W / 2, H / 2
    tries += [[(0, 0), *_arc(a, b, a, b, -90, 90, 15), (0, H)], [(W, H), *_arc(a, b, a, b, 90, 270, 15), (W, 0)],
              [(0, H), *_arc(a, b, a, b, 180, 360, 15), (W, H)], [(W, 0), *_arc(a, b, a, b, 0, 180, 15), (0, 0)]]
    best = max(tries, key=lambda P: _same(m, fill(P)))
    return best if _same(m, fill(best)) > (.955 if best in box else .975) else None


def find(ink, z, origin, small=()):
    """Polygons in page points, for every enclosed white area with the shape of a block. `small`: letter boxes; an area
    as high as the letter box beside it is the rest of the same block."""
    closed = cv2.dilate(ink, np.ones((2, 2), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(1 - closed, connectivity=4)
    H, W = ink.shape
    out = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if min(w, h) < 2.5 * z or max(w, h) < LEAST * z or x <= 1 or y <= 1 or x + w >= W - 1 or y + h >= H - 1:
            continue
        if min(w, h) < 14 * z and max(w, h) > 1.5 * min(w, h):
            arrow = _small_arrow((lab[y:y + h, x:x + w] == i).astype(np.uint8), z)
            if arrow:
                out.append([(origin[0] + (x + a + .5) / z, origin[1] + (y + b + .5) / z) for a, b in _widen(arrow, 1)])
                continue
        if min(w, h) < FLAT * z:
            continue
        m = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
        c, _ = cv2.findContours(np.pad(m, 1), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        c = max(c, key=cv2.contourArea)
        m = np.zeros((h, w), np.uint8)                     # letters and wires inside do not matter
        cv2.drawContours(m, [c - 1], -1, 1, -1)
        if m.sum() < .3 * w * h or min(w, h) < LEAST * z and area > m.sum() * .97:
            continue
        P = _round_shape(m, z)
        if P is None and m.sum() < .985 * w * h:           # a gate has a curved side
            fine = [tuple(map(float, q)) for q in cv2.approxPolyDP(c - 1, max(.7, .15 * z), True)[:, 0]]
            kind = classify([(a / z, b / z) for a, b in fine]) if len(fine) >= 7 else None
            P = fine if kind and kind[0] in ("and", "or") else None
        if P is None and .4 * w * h < m.sum() < .985 * w * h and _framed(ink, x, y, w, h, z):
            P = [(0., 0.), (w - 1., 0.), (w - 1., h - 1.), (0., h - 1.)]          # boxes stand at its edge from inside
            if not _clean_corners(_widen(P, 1.0 + .5 * z), ink, x, y, z):
                P = None
        if P is None:
            P = [tuple(map(float, q)) for q in cv2.approxPolyDP(c - 1, max(1.6, .9 * z), True)[:, 0]]
            P = _square_up(simplify(P, 1.2), 1.5 * z)
            if len(P) == 4 and not _leans(P) and area > m.sum() - 6:
                continue                                   # an empty rectangle is more likely the space between wires
            letter = max(w, h) < 18 * z and area < m.sum() - 8 * z
            if not _is_block(P, z) or not (block_arrow(P) or _clean_corners(_widen(P, 1.0 + .5 * z), ink, x, y, z, letter) or
                                            len(P) == 4 and _in_strip((x, y, x + w, y + h), z, origin, small)):
                continue
        cx, cy = (w - 1) / 2, (h - 1) / 2
        grow = .5 + _border(P, ink, x, y, z) / 2           # from the inside of the line to its middle
        if len(P) < 12:
            out.append([(origin[0] + (x + a + .5) / z, origin[1] + (y + b + .5) / z) for a, b in _widen(P, grow)])
            continue
        kx, ky = 1 + 2 * grow / w, 1 + 2 * grow / h
        out.append([(origin[0] + (x + cx + (a - cx) * kx) / z, origin[1] + (y + cy + (b - cy) * ky) / z) for a, b in P])
    return out


def _in_strip(b, z, origin, small):
    b = [origin[k % 2] + v / z for k, v in enumerate(b)]
    for P in small:
        s = (*P[0], *P[2])
        for k in (0, 1):
            if abs(s[1 - k] - b[1 - k]) < 2.6 and abs(s[3 - k] - b[3 - k]) < 2.6 and min(abs(s[k + 2] - b[k]), abs(s[k] - b[k + 2])) < 2.6:
                return True
    return False


def letter_boxes(ink, z, origin):
    """Small boxes with a letter in them, which nearly fills the box. They need the picture in its full size."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(1 - ink, connectivity=4)
    H, W = ink.shape
    out = []
    for i in np.nonzero((st[:, 2:4].min(1) > .8 * FLAT * z) & (st[:, 2:4].max(1) < 14 * z))[0]:
        x, y, w, h, area = st[i]
        if i == 0 or x <= 1 or y <= 1 or x + w >= W - 1 or y + h >= H - 1 or not .6 < w / h < 1.7:
            continue
        m = (lab[y:y + h, x:x + w] == i).astype(np.uint8)
        c, _ = cv2.findContours(np.pad(m, 1), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        m = np.zeros((h, w), np.uint8)
        cv2.drawContours(m, [max(c, key=cv2.contourArea) - 1], -1, 1, -1)
        held = ink[y:y + h, x:x + w] & m
        r, q = np.nonzero(held)
        if m.sum() < .96 * w * h or len(r) < 5 or np.ptp(r) + 1 < .4 * h or np.ptp(q) + 1 > .95 * w or not _framed(ink, x, y, w, h, z):
            continue
        g = .5 + _border([(0., 0.), (w - 1., 0.), (w - 1., h - 1.), (0., h - 1.)], ink, x, y, z) / 2
        x0, y0, x1, y1 = (origin[0] + (x + .5 - g) / z, origin[1] + (y + .5 - g) / z, origin[0] + (x + w - .5 + g) / z, origin[1] + (y + h - .5 + g) / z)
        out.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    return out


def _small_arrow(m, z):
    """The outline of a slim hollow arrow, or None."""
    h, w = m.shape
    c, _ = cv2.findContours(np.pad(m, 1), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    c = max(c, key=cv2.contourArea) - 1
    v = w < h
    flat = m.T if v else m
    rows = flat.sum(0).astype(float)                       # height of the area along the arrow
    n, tall = len(rows), rows.max()
    body = float(np.median(rows))
    if not body or tall < 1.4 * body or tall < 3 * z:
        return None
    thick = rows >= .5 * (body + tall)
    ends = [k for k in (0, 1) if thick[:n // 2].any() and k == 0 or thick[n // 2:].any() and k == 1]
    size = [int(np.nonzero(thick[:n // 2])[0].max()) + 1 if 0 in ends else 0, n - (n // 2 + int(np.nonzero(thick[n // 2:])[0].min())) if 1 in ends else 0]
    if max(size) > 1.6 * tall or thick[size[0]:n - size[1]].any():
        return None
    mid = np.array([np.average(np.arange(flat.shape[0]), weights=col) if col.any() else np.nan for col in flat.T])
    if np.nanstd(mid) > .12 * tall:
        return None
    for k in ends:                                         # it has to run to a point there
        head = rows[:size[0]] if k == 0 else rows[::-1][:size[1]]
        if len(head) < 3 or head[0] > .55 * tall or np.diff(head).min() < -1.5 - .1 * tall:
            return None
    y, a, b = float(np.nanmean(mid)), body / 2, tall / 2
    left = [(size[0], y - a), (size[0], y - b), (0, y), (size[0], y + b), (size[0], y + a)] if 0 in ends else [(0, y - a), (0, y + a)]
    right = [(n - size[1], y + a), (n - size[1], y + b), (n - 1, y), (n - size[1], y - b), (n - size[1], y - a)] if 1 in ends else [(n - 1, y + a), (n - 1, y - a)]
    P = [(float(p), float(q)) for p, q in left + right]
    P = [(q, p) for p, q in P][::-1] if v else P
    return P if block_arrow(P) else None


def _framed(ink, x, y, w, h, z):
    """Is there a line all along the four sides of this rectangle?"""
    r = max(2, int(1.2 * z))
    a, b, c, d = max(x - r, 0), max(y - r, 0), x + w + r, y + h + r
    runs = (ink[b:y + 1, x:x + w].max(0), ink[y + h - 1:d, x:x + w].max(0), ink[y:y + h, a:x + 1].max(1), ink[y:y + h, x + w - 1:c].max(1))
    return min(float(q.mean()) if q.size else 0 for q in runs) > .97


def _border(P, ink, x, y, z):
    """Usual thickness in pixels of the line around an enclosed area."""
    n, found = len(P), []
    turn = sum(P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1] for i in range(n))
    for a, b in zip(P, P[1:] + P[:1]):
        L = math.dist(a, b)
        if L < 1:
            continue
        nx, ny = (b[1] - a[1]) / L * (1 if turn > 0 else -1), -(b[0] - a[0]) / L * (1 if turn > 0 else -1)
        for t in np.linspace(.08, .92, max(3, min(15, int(L / z / 4)))):
            px, py, k = x + a[0] + (b[0] - a[0]) * t, y + a[1] + (b[1] - a[1]) * t, 0
            for d in range(1, int(9 * z)):
                u, v = int(round(px + nx * d)), int(round(py + ny * d))
                if not (0 <= v < ink.shape[0] and 0 <= u < ink.shape[1]):
                    break
                if ink[v, u]:
                    k = d
                elif d > k + 2:
                    break
            if k:
                found.append(k)
    return min(max(float(np.median(found)), 1.0), 6 * z) if found else 1.0 + z


def _widen(P, by):
    """Move every side outwards by the same distance."""
    n = len(P)
    turn = sum(P[i - 1][0] * P[i][1] - P[i][0] * P[i - 1][1] for i in range(n))
    sides = []
    for a, b in zip(P, P[1:] + P[:1]):
        L = math.dist(a, b)
        nx, ny = (b[1] - a[1]) / L, -(b[0] - a[0]) / L
        k = by if turn > 0 else -by
        sides.append(((a[0] + nx * k, a[1] + ny * k), ((b[0] - a[0]) / L, (b[1] - a[1]) / L)))
    out = []
    for i in range(n):
        (p, u), (q, v) = sides[i - 1], sides[i]
        det = u[0] * v[1] - u[1] * v[0]
        if abs(det) < 1e-3:
            out.append(q)
            continue
        t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / det
        out.append((p[0] + u[0] * t, p[1] + u[1] * t))
    return out


def _square_up(P, tol):
    """Make nearly flat and nearly upright sides exactly so."""
    P = [list(q) for q in P]
    for k in (0, 1):
        for i in range(len(P)):
            a, b = P[i - 1], P[i]
            if abs(a[k] - b[k]) <= tol < abs(a[1 - k] - b[1 - k]):
                a[k] = b[k] = (a[k] + b[k]) / 2
    return [tuple(q) for q in P]


def _is_block(P, z):
    if len(P) < 3 or len(P) > 10:
        return False
    if block_arrow(P):
        return True
    slant = sum(min(abs(a[0] - b[0]), abs(a[1] - b[1])) > 1.5 * z for a, b in zip(P, P[1:] + P[:1]))
    turn = [(b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0]) for a, b, c in zip(P, P[1:] + P[:1], P[2:] + P[:2])]
    dents = min(sum(t > 0 for t in turn), sum(t < 0 for t in turn))
    return (dents == 0 and len(P) <= 5 and (slant == 0) == (len(P) == 4 and slant == 0)) or (len(P) == 7 and dents == 1 and slant == 4)


def _clean_corners(P, ink, x, y, z, letter=False):
    """The sides of a block stop at its corners. Where wires merely enclose an area, their lines carry on.
    One corner of a box may be spoilt by an arrowhead that ends there, and a small box with a letter in it may stand on
    the side of a larger one."""
    spoilt = set()
    for i, q in enumerate(P):
        for o in (P[i - 1], P[(i + 1) % len(P)]):
            L = math.dist(q, o)
            if L < 1:
                return False
            ux, uy = (q[0] - o[0]) / L, (q[1] - o[1]) / L
            hits = 0
            steps = np.arange(4 * z, 8 * z)
            for t in steps:
                a, b = int(round(x + q[0] + ux * t)), int(round(y + q[1] + uy * t))
                hits += bool(ink[max(b - 1, 0):b + 2, max(a - 1, 0):a + 2].any())
            if hits > .8 * len(steps):
                spoilt.add(i)
    if letter and len(P) == 4 and not _leans(P) and len(spoilt) == 2 and max(spoilt) - min(spoilt) in (1, 3):
        return True
    return len(spoilt) <= (1 if len(P) == 4 and not _leans(P) else 0)


def _leans(P):
    return len(P) < 12 and any(min(abs(a[0] - b[0]), abs(a[1] - b[1])) > 1.5 for a, b in zip(P, P[1:] + P[:1]))


def without(segments, shapes):
    """Drop the line pieces that are only the outline of a shape found here."""
    if not shapes or not segments:
        return segments
    S = np.array(segments, float)
    keep = np.ones(len(S), bool)
    T = np.linspace(0, 1, 7)
    for P in shapes:
        tol = 3.6 if block_arrow(P) else 3.0 if len(P) < 12 and len(P) != 4 or _leans(P) else 2.4               # the short strokes of an arrowhead are read less exactly
        P = np.array(P)
        lo, hi = P.min(0) - tol, P.max(0) + tol
        near = np.nonzero(keep & (np.minimum(S[:, 0], S[:, 2]) >= lo[0]) & (np.maximum(S[:, 0], S[:, 2]) <= hi[0]) &
                          (np.minimum(S[:, 1], S[:, 3]) >= lo[1]) & (np.maximum(S[:, 1], S[:, 3]) <= hi[1]))[0]
        A, d = P, np.roll(P, -1, 0) - P
        LL = np.maximum((d ** 2).sum(1), 1e-9)
        for i in near:
            pts = S[i, :2] + T[:, None] * (S[i, 2:] - S[i, :2])
            v = pts[:, None] - A[None]
            t = np.clip((v * d).sum(2) / LL, 0, 1)
            if np.hypot(*np.moveaxis(v - t[..., None] * d, 2, 0)).min(1).max() <= tol:
                keep[i] = False
    return [q for q, k in zip(segments, keep) if k]
