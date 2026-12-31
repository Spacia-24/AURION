"""Read geometry from pixels, for scans and embedded images.

The page is processed in overlapping tiles only to bound memory. Tiles return
raw pieces in whole-page coordinates; no tile ever decides what is connected.
"""
import re
from collections import Counter, OrderedDict
import cv2
import pymupdf as fitz
import numpy as np
from . import names, outlines
from .graph import _dist
from .model import Primitives, is_axis, join_dashes, merge_collinear, merge_slanted, snap_slanted


def _render(page, zoom, clip):
    if hasattr(page, "smooth"):
        img = page.smooth(zoom, clip)
        if img:
            return img
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, colorspace=fitz.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w].copy(), pix.x, pix.y


def _cutter(page, zoom, size=2048, keep=12):
    """Cut small pictures out of the page without rendering it again each time."""
    R, cache = page.rect, OrderedDict()
    W, H = int(np.ceil(R.width * zoom)), int(np.ceil(R.height * zoom))

    def tile(i, j):
        if (i, j) not in cache:
            img, ox, oy = _render(page, zoom, fitz.Rect(j * size / zoom, i * size / zoom,
                                                        min((j + 1) * size, W) / zoom, min((i + 1) * size, H) / zoom))
            full = np.full((size, size), 255, np.uint8)
            y, x = oy - i * size, ox - j * size
            img = img[max(-y, 0):, max(-x, 0):][:size - max(y, 0), :size - max(x, 0)]
            full[max(y, 0):max(y, 0) + img.shape[0], max(x, 0):max(x, 0) + img.shape[1]] = img
            cache[i, j] = full
            if len(cache) > keep:
                cache.popitem(last=False)
        cache.move_to_end((i, j))
        return cache[i, j]

    def cut(x0, y0, x1, y1):
        out = np.full((y1 - y0, x1 - x0), 255, np.uint8)
        for i in range(max(y0, 0) // size, (y1 - 1) // size + 1):
            for j in range(max(x0, 0) // size, (x1 - 1) // size + 1):
                a, b, c, d = max(y0, i * size), min(y1, (i + 1) * size), max(x0, j * size), min(x1, (j + 1) * size)
                out[a - y0:b - y0, c - x0:d - x0] = tile(i, j)[a - i * size:b - i * size, c - j * size:d - j * size]
        return out
    return cut


def _steps(sub, least):
    """A level line that shifts by its own thickness is one piece of ink: cut it where its middle jumps."""
    h, w = sub.shape
    if h < 4 or w < 2 * least:
        return [(0, w)]
    n = np.maximum(sub.sum(0), 1)
    mid = (sub * np.arange(h)[:, None]).sum(0) / n
    d = np.abs(mid[4:] - mid[:-4])                         # over four columns; a slanted line moves by one pixel at a time
    at = [i + 2 for i in np.nonzero(d >= 1.6)[0]]
    cuts = [int(np.mean(v)) for v in np.split(np.array(at), np.nonzero(np.diff(at) > 3)[0] + 1)] if at else []
    edges = [0] + cuts + [w]
    if any(b - a < least for a, b in zip(edges, edges[1:])):
        return [(0, w)]
    return list(zip(edges, edges[1:]))


def _lines(ink, min_len, max_thick, vertical):
    """Straight runs of ink: (centre at start, start, centre at end, end)."""
    src = ink.T.copy() if vertical else ink
    # pad with white: OpenCV otherwise treats the area past a tile border as ink and invents lines there
    m = cv2.copyMakeBorder(src, 0, 0, min_len, min_len, cv2.BORDER_CONSTANT, value=0)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((1, min_len), np.uint8))[:, min_len:-min_len].copy()
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if area / w > max_thick:
            continue
        sub = lab[y:y + h, x:x + w] == i
        # one step of a shallow slant is thinner than the ink it was cut from
        deep = []
        for cx in np.linspace(0, w - 1, 9).astype(int)[1:-1]:
            r = np.nonzero(sub[:, cx])[0]
            if len(r):
                a = b = y + int(r[len(r) // 2])
                while a > 0 and src[a - 1, x + cx] and b - a < 40:
                    a -= 1
                while b < src.shape[0] - 1 and src[b + 1, x + cx] and b - a < 40:
                    b += 1
                deep.append(b - a + 1)
        if deep and w < 12 * min_len and np.percentile(deep, 25) > 1.7 * area / w + .5:
            continue
        for a, b in _steps(sub, min_len):
            k = min(5, b - a)
            c0 = y + np.nonzero(sub[:, a:a + k])[0].mean() + .5
            c1 = y + np.nonzero(sub[:, b - k:b])[0].mean() + .5
            out.append((c0, x + a, c1, x + b))
    return out


def _dotted_lines(lab, st, small, s):
    """Lines drawn as a row of dots. A dot is too small to be a letter, and there are many of them, evenly spaced."""
    dot = small & (np.maximum(st[:, 2], st[:, 3]) <= 7 * s) & (np.minimum(st[:, 2], st[:, 3]) <= 4.5 * s)
    out = []
    if dot.sum() < 10:
        return out
    x, y = st[:, 0] + st[:, 2] / 2, st[:, 1] + st[:, 3] / 2
    for v in (False, True):
        at, along = (x, y) if v else (y, x)
        ids = np.nonzero(dot)[0]
        ids = ids[np.lexsort((along[ids], np.round(at[ids] / max(1.5 * s, 1))))]
        row = []
        for i in list(ids) + [None]:
            if i is not None and row:
                gap = along[i] - along[row[-1]]
                usual = np.median(np.diff(along[row])) if len(row) > 1 else gap
                if abs(at[i] - at[row[-1]]) <= 1.2 * s + .5 and 0 < gap <= 9 * s and abs(gap - usual) <= .4 * usual + 1:
                    row.append(i)
                    continue
            long = np.mean((st[row, 3] if v else st[row, 2]) / np.maximum(st[row, 2] if v else st[row, 3], 1)) >= 1.4 if row else False
            if len(row) >= (4 if long else 8) and along[row[-1]] - along[row[0]] >= (12 if long else 24) * s:
                c = float(np.median(at[row]))
                a, b = (float(along[i] + d * (st[i, 3] if v else st[i, 2]) / 2) for i, d in ((row[0], -1), (row[-1], 1)))
                out.append((c, a, c, b) if v else (a, c, b, c))
                small[row] = False                         # these are no letters
            row = [i] if i is not None else []
    return out


def _slants(rest, s):
    """Straight strokes at any other angle. Yields (x0, y0, x1, y1), the piece's box, share of it explained."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(rest, connectivity=8)
    need = 14 * s
    for i in np.nonzero(np.maximum(st[:, 2], st[:, 3]) >= .7 * need)[0]:
        x, y, w, h, area = st[i]
        if i == 0 or area < need:
            continue
        m = np.pad((lab[y:y + h, x:x + w] == i).astype(np.uint8), 2)
        for _ in range(12):
            found = cv2.HoughLinesP(m * 255, 1, np.pi / 360, max(8, int(9 * s)), minLineLength=need * .8, maxLineGap=2)
            if found is None or not len(found):            # None or empty, depending on the OpenCV version
                break
            found = found.reshape(-1, 4).astype(float)
            a = found[np.argmax(np.hypot(found[:, 2] - found[:, 0], found[:, 3] - found[:, 1]))]
            pts = np.argwhere(m)[:, ::-1].astype(float)
            c, u = a[:2], (a[2:] - a[:2]) / np.hypot(*(a[2:] - a[:2]))
            for reach in (3 * s + 1, 2.5 * s + 1, 2.5 * s + 1):           # refit on all ink along the line
                r = pts - c
                t, d = r @ u, r[:, 0] * u[1] - r[:, 1] * u[0]
                on = np.abs(d) <= reach
                bins = np.unique(np.round(t[on]).astype(int))
                cuts = np.split(bins, np.nonzero(np.diff(bins) > 3)[0] + 1)
                run = max(cuts, key=len)
                on &= (t >= run[0] - .5) & (t <= run[-1] + .5)
                q = pts[on]
                c = q.mean(0)
                u = np.linalg.svd(q - c, full_matrices=False)[2][0]
            t = (q - c) @ u
            L = t.max() - t.min()
            for px, py in q.astype(int):
                m[py, px] = 0
            tilt = np.degrees(np.arctan2(abs(u[1]), abs(u[0])))
            if L < need or len(q) / L > 10 * s or not 3 < tilt < 87:
                continue
            half = len(q) / L / 2
            e0, e1 = c + u * (t.min() + half / 2), c + u * (t.max() - half / 2)
            off = np.array([x - 2 + .5, y - 2 + .5])
            yield (*(e0 + off), *(e1 + off)), (x, y, x + w, y + h), len(q) / area


def extract(page, region, dpi=200, tile=4096, threshold=170, ocr=True, lines=True, dark=(), cleaned=False):
    zoom, s = dpi / 72, dpi / 200
    min_len, glyph, overlap = int(22 * s), int(60 * s), int(300 * s)
    tile = max(tile, 3 * overlap)
    p, glyphs, touching, bits, dashes, bends_raw, strokes, heads = Primitives(), [], [], [], [], [], [], []
    p.shapes = [poly for poly, _ in dark]
    X0, Y0 = int(region.x0 * zoom), int(region.y0 * zoom)
    X1, Y1 = int(np.ceil(region.x1 * zoom)), int(np.ceil(region.y1 * zoom))
    step = tile - overlap
    for ty in range(Y0, max(Y0 + 1, Y1 - overlap), step):
        for tx in range(X0, max(X0 + 1, X1 - overlap), step):
            bx1, by1 = min(tx + tile, X1), min(ty + tile, Y1)
            img, ox, oy = _render(page, zoom, fitz.Rect(tx / zoom, ty / zoom, bx1 / zoom, by1 / zoom))
            ink = outlines.ink_of(img, threshold, zoom, cleaned)
            for poly, level in dark:                       # inside a filled block, ink is whatever differs from the fill
                q = np.array(poly) * zoom - (ox, oy)
                if q[:, 0].max() < 0 or q[:, 1].max() < 0 or q[:, 0].min() > img.shape[1] or q[:, 1].min() > img.shape[0]:
                    continue
                m = np.zeros_like(ink)
                q = np.round(q).astype(np.int32)
                cv2.fillPoly(m, [q], 1)
                cv2.polylines(m, [q], True, 2, int(9 * s) | 1)
                ink[m > 0] = 0
                body = m == 1
                ink[body] = np.abs(img[body].astype(np.int16) - level) > 40
            if not ink.any():
                continue
            h, w = ink.shape
            n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
            # Small isolated marks are characters. Anything long is line work.
            small = np.maximum(st[:, 2], st[:, 3]) < glyph
            small[0] = False
            k = int(9 * s) | 1
            disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
            k = int(15 * s) | 1                            # larger, for arrowheads on a thick bus
            wide = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
            k = int(6 * s) | 1                             # smaller, for arrowheads that sit on a wire
            tip = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
            core = cv2.morphologyEx(ink, cv2.MORPH_OPEN, disc, borderType=cv2.BORDER_CONSTANT, borderValue=0)
            mass = np.bincount(lab[core > 0], minlength=n)
            # a small solid mark standing alone is an arrowhead or a dot, not a letter
            small &= ~((mass > .55 * st[:, 4]) & (st[:, 4] > 90 * s * s))
            l, t = st[:, 0], st[:, 1]
            cut = ((l == 0) & (tx > X0)) | ((t == 0) & (ty > Y0)) | \
                  ((l + st[:, 2] == w) & (bx1 < X1)) | ((t + st[:, 3] == h) & (by1 < Y1))
            for i in np.nonzero(small & ~cut & (st[:, 4] >= 3))[0]:   # cut ones are whole in the next tile
                glyphs.append((l[i] + ox, t[i] + oy, l[i] + st[i, 2] + ox, t[i] + st[i, 3] + oy))
                gw, gh = st[i, 2], st[i, 3]                # a straight sliver may be a piece of broken wire
                if max(gw, gh) >= 5 * min(gw, gh) and min(gw, gh) <= 8 * s and max(gw, gh) >= 10 * s:
                    bits.append(glyphs[-1])
                bend = _strokes(lab[t[i]:t[i] + gh, l[i]:l[i] + gw] == i) if min(gw, gh) >= 4.5 * s else None
                if bend:
                    bends_raw.append((glyphs[-1], bend))
                elif max(gw, gh) >= 1.8 * min(gw, gh) and min(gw, gh) <= 8 * s and max(gw, gh) >= 5 * s:
                    dashes.append(glyphs[-1])
            if not lines:
                continue
            for q in _dotted_lines(lab, st, small, s):
                p.segments.append(tuple((v + o) / zoom for v, o in zip(q, (ox, oy, ox, oy))))
            big = ~small
            big[0] = False
            work = big[lab].astype(np.uint8)
            dense = (cv2.medianBlur(img, 3) < threshold).astype(np.uint8)     # marks are solid; a soft shadow is not
            rest = work.copy()
            for v in (False, True):
                for c0, a, c1, b in _lines(work, min_len, 10 * s, v):
                    if abs(c1 - c0) > 1.3 + .004 * (b - a):
                        continue                           # a shallow slant; read below at its true angle
                    r = int(2 * s)
                    ya, yb, xa, xb = (a - r, b + r, min(c0, c1) - r, max(c0, c1) + r) if v else \
                                     (min(c0, c1) - r, max(c0, c1) + r, a - r, b + r)
                    rest[max(int(ya), 0):int(yb) + 1, max(int(xa), 0):int(xb) + 1] = 0
                    q = (c0 + ox, a + oy, c1 + ox, b + oy) if v else (a + ox, c0 + oy, b + ox, c1 + oy)
                    p.segments.append(tuple(k / zoom for k in q))
            for shape, keep, least in ((disc, p.blobs, 0), (wide, heads, 0), (tip, p.tips, 8 * s)):
                solid = cv2.morphologyEx(work & dense, cv2.MORPH_OPEN, shape, borderType=cv2.BORDER_CONSTANT, borderValue=0)
                _, _, bs, _ = cv2.connectedComponentsWithStats(solid)
                for x, y, bw, bh, _a in bs[1:]:
                    edge = (x == 0 and tx > X0) or (y == 0 and ty > Y0) or \
                           (x + bw == w and bx1 < X1) or (y + bh == h and by1 < Y1)
                    if least <= max(bw, bh) < 45 * s and not edge:
                        if keep is not p.tips:             # a tip may be just a slanted crossing, so leave its ink
                            rest[max(y - 6, 0):y + bh + 6, max(x - 8, 0):x + bw + 8] = 0
                        # a square mark is a port drawn on a block edge, not an arrowhead
                        if keep is not p.tips and _a > .9 * bw * bh and .75 < bw / bh < 1.33:
                            p.pads.append(((x + ox) / zoom, (y + oy) / zoom, (x + bw + ox) / zoom, (y + bh + oy) / zoom))
                        keep.append(((x + ox) / zoom, (y + oy) / zoom, (x + bw + ox) / zoom, (y + bh + oy) / zoom))
            for (a, b, c, d), box, share in _slants(rest, s):
                strokes.append((tuple(v / zoom for v in (a + ox, b + oy, c + ox, d + oy)),
                                (box[0] + ox, box[1] + oy, box[2] + ox, box[3] + oy), share))
            # what is left after removing lines and dots may be a character that touched a wire
            _, _, rs, _ = cv2.connectedComponentsWithStats(rest)
            for x, y, bw, bh, a in rs[1:]:
                if min(bw, bh) <= 5 * s and 6 * s <= max(bw, bh) <= min_len + 6 * s and max(bw, bh) >= 2 * min(bw, bh) and a > .8 * bw * bh:
                    q = (x + bw / 2, y, x + bw / 2, y + bh) if bh > bw else (x, y + bh / 2, x + bw, y + bh / 2)
                    p.stubs.append(tuple(v / zoom for v in (q[0] + ox, q[1] + oy, q[2] + ox, q[3] + oy)))
                if 5 * s <= bh < glyph and bw < glyph and a >= 12 and 0 < x and 0 < y and x + bw < w and y + bh < h:
                    touching.append((x + ox, y + oy, x + bw + ox, y + bh + oy))
    p.segments = merge_collinear(p.segments)
    # overlapping tiles see the same mark twice, sometimes a pixel apart
    same = _same_marks(glyphs)
    glyphs, bits, dashes = (sorted({same[q] for q in v}) for v in (glyphs, bits, dashes))
    bends_raw = list({same[q]: (same[q], b) for q, b in bends_raw}.values())
    touching = sorted(set(_same_marks(touching).values()))
    mid_of = lambda q: ((q[0] + q[2]) / 2, (q[1] + q[3]) / 2)
    p.blobs += [q for q in heads if not any(o[0] - 1 <= mid_of(q)[0] <= o[2] + 1 and o[1] - 1 <= mid_of(q)[1] <= o[3] + 1 for o in p.blobs)]
    for marks in (p.blobs, p.tips):
        px = {tuple(int(round(v * zoom)) for v in q): q for q in marks}
        marks[:] = sorted(px[q] for q in set(_same_marks(px).values()))
    p.tips = [q for q in p.tips if not any(abs(q[0] + q[2] - o[0] - o[2]) < 8 and abs(q[1] + q[3] - o[1] - o[3]) < 8 for o in p.blobs)]
    letters = _beside(glyphs, touching)
    known = set(letters)
    # slanted strokes: keep those that are not part of a letter
    p.segments += [q for q, box, share in strokes
                   if (box not in known or (share > .9 and max(box[2] - box[0], box[3] - box[1]) > 24 * s))]
    # the sides of an arrowhead are not wires
    B = np.array(p.blobs + p.tips, float).reshape(-1, 4)
    mid, half = (B[:, :2] + B[:, 2:]) / 2, (B[:, 2:] - B[:, :2]).max(1) / 2 if len(B) else 0

    def base(q):
        """The back edge of an arrowhead: short, beside the solid part and not through its middle."""
        if not len(B) or max(q[2] - q[0], q[3] - q[1]) > 10:
            return False
        dx, dy = np.abs((q[0] + q[2]) / 2 - mid[:, 0]), np.abs((q[1] + q[3]) / 2 - mid[:, 1])
        off, along = (dx, dy) if q[3] - q[1] > q[2] - q[0] else (dy, dx)
        return bool(((off > 1.5) & (off < half + 4) & (along < 2)).any())
    p.segments = [q for q in p.segments if not (is_axis(q) and base(q))]
    p.segments = [q for q in p.segments if is_axis(q) or np.hypot(q[2] - q[0], q[3] - q[1]) > 13 or not
                  ((B[:, 0] - 5 < (q[0] + q[2]) / 2) & ((q[0] + q[2]) / 2 < B[:, 2] + 5) &
                   (B[:, 1] - 5 < (q[1] + q[3]) / 2) & ((q[1] + q[3]) / 2 < B[:, 3] + 5)).any()]
    p.segments = merge_slanted(p.segments)
    walls, found = [], []
    if lines:
        small = outlines.letter_boxes(*outlines.ink_map(page, region, zoom, threshold, _render, cleaned=cleaned, k=1)) if region.get_area() * zoom ** 2 < 60e6 else []
        found = outlines.find(*outlines.ink_map(page, region, zoom, threshold, _render, cleaned=cleaned), small)
        B = np.array([(*np.min(P, 0), *np.max(P, 0)) for P in found], float).reshape(-1, 4)
        found += [P for P in small if not len(B) or np.abs(B - (*P[0], *P[2])).max(1).min() > 2.5]
        p.segments = outlines.without(p.segments, found)
        p.shapes += found
        for P in found:                                    # still needed as the place where dashed wires end
            xs, ys = [q[0] for q in P], [q[1] for q in P]
            walls += [(min(xs), y, max(xs), y) for y in (min(ys), max(ys))] + [(x, min(ys), x, max(ys)) for x in (min(xs), max(xs))]

    # a short wire from one block to the next touches nothing else and looks like a tall thin letter
    E = np.array([(*a, *b) for P in p.shapes for a, b in zip(P, P[1:] + P[:1])], float).reshape(-1, 4)
    # one that is shorter still leads from a block to a name; whether there is one is seen later
    L = np.concatenate([E, np.array([q for q in p.segments if np.hypot(q[2] - q[0], q[3] - q[1]) > 12], float).reshape(-1, 4)])
    near = lambda x, y: len(L) > 0 and _dist(x, y, L).min() < 2.5
    p.stubs = [q if near(*q[:2]) else (*q[2:], *q[:2]) for q in sorted(set(p.stubs)) if near(*q[:2]) != near(*q[2:])]
    for q in sorted(set(bits)):
        x0, y0, x1, y1 = (v / zoom for v in q)
        ends = (((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)) if y1 - y0 > x1 - x0 else ((x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2))
        if max(x1 - x0, y1 - y0) >= 7 and min(x1 - x0, y1 - y0) < 2.5 and len(E) and all(_dist(*e, E).min() < 5 for e in ends):
            p.segments.append((*ends[0], *ends[1]))
            bits = [o for o in bits if o != q]
            glyphs = [o for o in glyphs if o != q]

    # dashes bent round a corner, and pairs of dashes that cross
    turn, bends, crossed, centre = [], [], [], {}
    for q, (r, c, t) in sorted(set(bends_raw)):
        if len(_not_letters([(q[0], q[1], q[2], q[3])], glyphs, s, any_way=True)) == 0:
            continue
        (x0, y0, x1, y1), cy, cx = q, q[1] + r + t / 2, q[0] + c + t / 2
        centre[q] = cx / zoom, cy / zoom
        at_x, at_y = min(c, x1 - x0 - c - t) <= 1.5 * s, min(r, y1 - y0 - r - t) <= 1.5 * s
        if at_x and at_y:
            turn.append(tuple(v / zoom for v in (cx, cy, x0 if c > (x1 - x0) / 2 else x1, y0 if r > (y1 - y0) / 2 else y1)))
            bends.append(q)
        else:
            crossed += [(q, (x0, cy - t / 2, x1, cy + t / 2)), (q, (cx - t / 2, y0, cx + t / 2, y1))]
    slim = lambda q: np.degrees(np.arctan2(min(abs(q[2] - q[0]), abs(q[3] - q[1])), max(abs(q[2] - q[0]), abs(q[3] - q[1]))))
    # short, nearly straight strokes that joined nothing are scraps from where two wires cross
    p.segments = [q for q in p.segments if is_axis(q) or np.hypot(q[2] - q[0], q[3] - q[1]) > 16 or slim(q) > 14]
    p.segments = _without_echoes(p.segments, mid)
    dashes = _not_letters(dashes, glyphs, s)
    owner = dashes + [q for q, _ in crossed]
    dashes = dashes + [q for _, q in crossed]
    line = lambda q: ((q[0] / zoom, (q[1] + q[3]) / 2 / zoom, q[2] / zoom, (q[1] + q[3]) / 2 / zoom)
                      if q[2] - q[0] > q[3] - q[1] else
                      ((q[0] + q[2]) / 2 / zoom, q[1] / zoom, (q[0] + q[2]) / 2 / zoom, q[3] / zoom))
    short = [q for q in p.segments if is_axis(q) and max(q[2] - q[0], q[3] - q[1]) < 40 and _alone(q, p.segments)]
    made, used, bent = join_dashes([line(q) for q in dashes] + short, turn, [q for q in p.segments if q not in short] + walls, p.blobs)
    gone = {owner[i] for i in used if i < len(dashes)}
    gone |= {bends[i] for i in bent}
    away = {short[i - len(dashes)] for i in used if i >= len(dashes)}
    p.segments = merge_collinear([q for q in p.segments if q not in away] + made)
    glyphs = [q for q in glyphs if q not in gone]

    wires = _recover(p.segments, [q for q in sorted(set(bits)) if q not in gone and not _in_word(q, glyphs, s)], zoom)
    glyphs = [q for q in glyphs if q not in wires]
    cut = _cutter(page, zoom)
    p.segments = _jump_overs(_close_shapes(snap_slanted(p.segments), cut, zoom, threshold), cut, zoom, threshold)
    p.segments = _short_steps(p.segments, cut, zoom, threshold)
    glyphs = _off_wires(glyphs, p.segments, zoom, centre)
    p.blobs = sorted(set(p.blobs))
    if ocr:
        p.words = [(*w[:6], True) for w in _ocr(page, sorted(set(glyphs + letters)), zoom, s, p.segments, dark, found)]
    return p


def _same_marks(boxes, slack=2):
    """Map every box to one representative of the boxes that differ from it by at most a pixel or two."""
    grid, out = {}, {}
    for q in sorted(set(boxes)):
        cx, cy = (q[0] + q[2]) // 2 // 8, (q[1] + q[3]) // 2 // 8
        for o in (o for i in (-1, 0, 1) for j in (-1, 0, 1) for o in grid.get((cx + i, cy + j), ())):
            if max(abs(a - b) for a, b in zip(q, o)) <= slack:
                out[q] = o
                break
        else:
            out[q] = q
            grid.setdefault((cx, cy), []).append(q)
    return out


def _is_bar(m, t):
    """A plain bar with rough edges is not a bent stroke."""
    return m.shape[0] - t < 2 or m.shape[1] - t < 2


def _strokes(m):
    """Is this mark just one flat and one upright stroke (an L, T or +)? Returns their positions and thickness."""
    h, w = m.shape
    t = max(1, round(m.sum() / (h + w)))
    if t > .7 * min(h, w) or _is_bar(m, t):
        return None
    box = np.ones(t)
    r, c = int(np.argmax(np.convolve(m.sum(1), box, "valid"))), int(np.argmax(np.convolve(m.sum(0), box, "valid")))
    ideal = np.zeros_like(m)
    ideal[r:r + t, :] = True
    ideal[:, c:c + t] = True
    return (r, c, t) if (m ^ ideal).sum() <= .3 * m.sum() else None


def _close_shapes(segments, cut, zoom, threshold):
    """A short side of a mux is easily broken by the wire that enters it. Where three sides are
    found, look at the picture and add the fourth if it is really drawn there."""
    made = []
    ends = [(q, (q[0], q[1]), (q[2], q[3])) for q in segments if is_axis(q)]
    for q in segments:
        n = np.hypot(q[2] - q[0], q[3] - q[1])
        if is_axis(q) or n < 5:
            continue
        near = lambda p: [(b if np.hypot(a[0] - p[0], a[1] - p[1]) < 3 else a, o) for o, a, b in ends
                          if min(np.hypot(a[0] - p[0], a[1] - p[1]), np.hypot(b[0] - p[0], b[1] - p[1])) < 3]
        for far1, s1 in near(q[:2]):
            for far2, s2 in near(q[2:]):
                (xa, ya), (xb, yb) = far1, far2
                L = np.hypot(xb - xa, yb - ya)
                upright = [abs(o[0] - o[2]) < 1 for o in (s1, s2)]
                if s1 is s2 or upright[0] != upright[1] or L > 1.6 * n or L < .6 * n or \
                        any(min(np.hypot(o[0] - xa, o[1] - ya) + np.hypot(o[2] - xb, o[3] - yb),
                                np.hypot(o[2] - xa, o[3] - ya) + np.hypot(o[0] - xb, o[1] - yb)) < 5 for o in segments + made):
                    continue
                x0, y0, x1, y1 = min(xa, xb) - 2, min(ya, yb) - 2, max(xa, xb) + 2, max(ya, yb) + 2
                if max(x1 - x0, y1 - y0) > 400:
                    continue
                ox, oy = int(x0 * zoom), int(y0 * zoom)
                ink = cut(ox, oy, int(x1 * zoom) + 1, int(y1 * zoom) + 1) < threshold
                r = max(1, int(.5 * zoom))
                hit = []
                for t in np.linspace(.06, .94, max(8, int(L * zoom / 2))):
                    x, y = int((xa + t * (xb - xa)) * zoom) - ox, int((ya + t * (yb - ya)) * zoom) - oy
                    hit.append(ink[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1].any())
                if np.mean(hit) > .93:
                    made.append((xa, ya, xb, yb))
    return segments + made


def _inked(cut, zoom, threshold, a, b):
    """Share of the straight way from a to b that is really drawn."""
    r = max(1, int(.4 * zoom))
    x0, y0 = int((min(a[0], b[0]) - 2) * zoom), int((min(a[1], b[1]) - 2) * zoom)
    x1, y1 = int((max(a[0], b[0]) + 2) * zoom) + 1, int((max(a[1], b[1]) + 2) * zoom) + 1
    ink = cut(x0, y0, x1, y1) < threshold
    hit = []
    for t in np.linspace(0, 1, max(6, int(np.hypot(b[0] - a[0], b[1] - a[1]) * zoom / 2))):
        x, y = int((a[0] + t * (b[0] - a[0])) * zoom) - x0, int((a[1] + t * (b[1] - a[1])) * zoom) - y0
        hit.append(ink[max(y - r, 0):y + r + 1, max(x - r, 0):x + r + 1].any())
    return float(np.mean(hit))


def _short_steps(segments, cut, zoom, threshold, most=10):
    """A wire that shifts sideways by a few points has a middle piece too short to be read as a line. Look for it in the picture."""
    made = []
    for v in (0, 1):                                       # v = 0: flat wires joined by a short upright piece
        ends = []
        for q in segments:
            if abs(q[1 - v] - q[3 - v]) < 1 and abs(q[2 + v] - q[v]) > 4:
                ends += [(q[v], q[1 - v], -1), (q[2 + v], q[3 - v], 1)]
        ends.sort()
        for i, (a, c, d) in enumerate(ends):
            for a2, c2, d2 in ends[i + 1:]:
                if a2 - a > 4:
                    break
                if d == d2 or not 1.7 < abs(c - c2) <= most:
                    continue
                m = (a + a2) / 2
                lo, hi = min(c, c2), max(c, c2)
                if any(abs(o[v] - m) < 1.5 and abs(o[2 + v] - m) < 1.5 and o[1 - v] < lo + 1.5 and o[3 - v] > hi - 1.5 for o in segments):
                    continue                               # it was read as part of a longer line
                p, q = ((m, c), (m, c2)) if v == 0 else ((c, m), (c2, m))
                if _inked(cut, zoom, threshold, p, q) > .95:
                    made.append((*min(p, q), *max(p, q)))
    return segments + made


def _jump_overs(segments, cut, zoom, threshold):
    """A little bridge drawn where one wire passes over another. Its curve is read as scraps that can touch the
    neighbouring wires, so find each bridge from the wire end in front of it, check the curve in the picture,
    and put a straight piece in its place."""
    made, boxes = [], []
    for v in (0, 1):                                       # v = 0: a flat wire passes over an upright one
        run = np.array([q for q in segments if abs(q[1 - v] - q[3 - v]) < 1 and q[2 + v] - q[v] > 4], float).reshape(-1, 4)
        wall = np.array([q for q in segments if abs(q[v] - q[2 + v]) < 1 and q[3 - v] - q[1 - v] > 14], float).reshape(-1, 4)
        if not len(run) or not len(wall):
            continue
        ends = [(q[v], (q[1 - v] + q[3 - v]) / 2, -1) for q in run] + [(q[2 + v], (q[1 - v] + q[3 - v]) / 2, 1) for q in run]
        while ends:
            e, c, d = ends.pop()
            for w in wall[(np.abs(wall[:, v] - e - d * 4.5) < 3) & (wall[:, 1 - v] < c - 3) & (wall[:, 3 - v] > c + 3)]:
                x = (w[v] + w[2 + v]) / 2
                r = abs(x - e)
                point = lambda a, b: (a, b) if v == 0 else (b, a)
                far = x + d * r
                if any(abs(m[v] - min(e, far)) < 1.5 and abs(m[1 - v] - c) < 1 for m in made):
                    continue
                for side in (-1, 1):
                    arc = [point(x - d * r * np.cos(t), c + side * r * np.sin(t)) for t in np.linspace(.25, np.pi - .25, 9)]
                    if min(_inked(cut, zoom, threshold, a, b) for a, b in zip(arc, arc[1:])) > .6 and \
                            _inked(cut, zoom, threshold, point(x - r * .55, c), point(x - r * .45, c)) < .5:
                        stop = far                         # carry on to whatever comes next: a wire, a corner, another bridge
                        while abs(stop - far) < 12 and _inked(cut, zoom, threshold, point(stop, c), point(stop + d, c)) > .9:
                            stop += d
                        near = wall[(np.abs(wall[:, v] - stop) < 2) & (wall[:, 1 - v] < c + 2) & (wall[:, 3 - v] > c - 2)]
                        if len(near):
                            stop = near[0][v]
                        a, b = sorted((e, stop))
                        made.append((*point(a, c), *point(b, c)))
                        boxes.append((*np.minimum(point(x - r - 2, c - r - 3), point(x - r - 2, c + r + 3)),
                                      *np.maximum(point(x + r + 2, c - r - 3), point(x + r + 2, c + r + 3))))
                        if not len(near) and abs(stop - far) < 12:
                            ends.append((stop, c, d))
                        break
    if not made:
        return segments
    B = np.array(boxes)
    scrap = lambda q: np.hypot(q[2] - q[0], q[3] - q[1]) < 18 and not is_axis(q) and bool(
        ((B[:, 0] < (q[0] + q[2]) / 2) & ((q[0] + q[2]) / 2 < B[:, 2]) & (B[:, 1] < (q[1] + q[3]) / 2) & ((q[1] + q[3]) / 2 < B[:, 3])).any())
    return merge_collinear([q for q in segments if not scrap(q)] + made)


def _without_echoes(segments, marks):
    """A shallow or 45 degree stroke also leaves short flat or upright runs behind; remove those."""
    slant = np.array([q for q in segments if not is_axis(q) and np.hypot(q[2] - q[0], q[3] - q[1]) > 15], float).reshape(-1, 4)
    if not len(slant):
        return segments
    d = slant[:, 2:] - slant[:, :2]
    L = np.hypot(d[:, 0], d[:, 1])

    def off(x, y):
        t = np.clip(((x - slant[:, 0]) * d[:, 0] + (y - slant[:, 1]) * d[:, 1]) / L ** 2, 0, 1)
        return np.hypot(slant[:, 0] + t * d[:, 0] - x, slant[:, 1] + t * d[:, 1] - y)
    tips = np.concatenate([slant[:, :2], slant[:, 2:]])
    heads = [m for m in marks if np.hypot(*(tips - m).T).min() < 14] if len(marks) else []
    out = []
    for q in segments:
        n = max(q[2] - q[0], q[3] - q[1])
        if is_axis(q) and n < 45:
            both = np.maximum(off(*q[:2]), off(*q[2:]))
            c = np.array([(q[0] + q[2]) / 2, (q[1] + q[3]) / 2])
            if both.min() < 3 or (n < 16 and any(np.hypot(*(c - m)) < 5 for m in heads)):
                continue
        out.append(q)
    return out


def _off_wires(glyphs, segments, zoom, centre):
    """A small mark lying right on a wire is a scrap of that wire, not a letter."""
    if not glyphs or not segments:
        return glyphs
    S = np.array(segments, float)
    d = S[:, 2:] - S[:, :2]
    L = np.maximum((d ** 2).sum(1), 1e-9)
    out = []
    for q in glyphs:
        x, y = centre.get(q, ((q[0] + q[2]) / 2 / zoom, (q[1] + q[3]) / 2 / zoom))
        t = np.clip(((x - S[:, 0]) * d[:, 0] + (y - S[:, 1]) * d[:, 1]) / L, 0, 1)
        flat = min(q[2] - q[0], q[3] - q[1]) / zoom < 2
        if np.hypot(S[:, 0] + t * d[:, 0] - x, S[:, 1] + t * d[:, 1] - y).min() > (.8 if flat else 2):
            out.append(q)
    return out


def _alone(q, segments):
    """True if neither end of this short piece meets another line."""
    for o in segments:
        if o is q:
            continue
        for x, y in (q[:2], q[2:]):
            if min(o[0], o[2]) - 1.5 <= x <= max(o[0], o[2]) + 1.5 and min(o[1], o[3]) - 1.5 <= y <= max(o[1], o[3]) + 1.5:
                return False
    return True


def _not_letters(marks, glyphs, s, any_way=False):
    """Drop slivers that stand in a word (i, l, 1, _, -) and keep candidate dashes."""
    if not marks:
        return []
    g, own = np.array(glyphs, float), set(marks)
    is_mark = np.array([q in own for q in glyphs])
    out = []
    for q in marks:
        tall = q[3] - q[1] > q[2] - q[0]
        dx = np.maximum(g[:, 0] - q[2], q[0] - g[:, 2])
        dy = np.maximum(g[:, 1] - q[3], q[1] - g[:, 3])
        if tall or any_way:
            near = (dy < 0) & (dx > -(q[2] - q[0])) & (dx < 6 * s) & (g[:, 3] - g[:, 1] > .5 * (q[3] - q[1]))
        else:
            near = (dy < 3 * s) & (dx < 5 * s) & (dx > -(q[2] - q[0])) & ~is_mark
        # letters of turned text stand above and below each other
        near |= (dx < 0) & (dy < (6 if any_way else 4) * s) & (dy > -min(q[3] - q[1], 3 * s)) & ~is_mark
        near &= ~((g == np.array(q, float)).all(1))
        if not near.any():
            out.append(q)
    if any_way:
        return out
    # a dash with a label close beside it still belongs to the row of dashes it stands in
    left, grew = [q for q in marks if q not in set(out)], True
    while grew:
        grew = False
        for q in list(left):
            k = 1 if q[3] - q[1] > q[2] - q[0] else 0
            n = q[k + 2] - q[k]
            for o in out:
                gap = max(o[k] - q[k + 2], q[k] - o[k + 2])
                if 2 * s < gap <= 1.5 * n and abs((o[1 - k] + o[3 - k]) - (q[1 - k] + q[3 - k])) <= 2 and \
                        .75 * n < o[k + 2] - o[k] < 1.35 * n and abs((o[3 - k] - o[1 - k]) - (q[3 - k] - q[1 - k])) <= 1:
                    out.append(q)
                    left.remove(q)
                    grew = True
                    break
    return out


def _in_word(q, glyphs, s):
    """An I in the middle of a word is no piece of a wire, even if there is a wire dead ahead of it."""
    g = np.array(glyphs, float).reshape(-1, 4)
    k = 0 if q[3] - q[1] > q[2] - q[0] else 1              # upright strokes have their neighbours left and right
    high = q[3 - k] - q[1 - k]
    beside = (np.minimum(g[:, 3 - k], q[3 - k]) - np.maximum(g[:, 1 - k], q[1 - k]) > .6 * high) & (g[:, 3 - k] - g[:, 1 - k] < 1.6 * high)
    return bool((beside & (np.abs(q[k] - g[:, k + 2] - 3 * s) < 4 * s)).any() and (beside & (np.abs(g[:, k] - q[k + 2] - 3 * s) < 4 * s)).any())


def _recover(segments, bits, zoom, reach=12):
    """Promote slivers that lie dead ahead of a wire end: pieces of a wire broken at crossings."""
    used, grew = set(), True
    while grew:
        grew = False
        for q in bits:
            if q in used:
                continue
            x0, y0, x1, y1 = (v / zoom for v in q)
            flat = x1 - x0 > y1 - y0
            c, a, b = ((y0 + y1) / 2, x0, x1) if flat else ((x0 + x1) / 2, y0, y1)
            for s in segments:
                sc, sa, sb = (s[1], s[0], s[2]) if flat else (s[0], s[1], s[3])
                straight = abs(s[1] - s[3]) < 1 if flat else abs(s[0] - s[2]) < 1
                if straight and abs(sc - c) < .8 and sb - sa > 5 and -.5 < max(a - sb, sa - b) <= reach:
                    segments.append((a, c, b, c) if flat else (c, a, c, b))
                    used.add(q)
                    grew = True
                    break
    return used


def _beside(glyphs, extra):
    """Keep leftovers only where they sit in line with a known character."""
    if not glyphs:
        return []
    g, out = np.array(glyphs, float), []
    for e in extra:
        h = np.minimum(g[:, 3] - g[:, 1], e[3] - e[1])
        dx = np.maximum(g[:, 0] - e[2], e[0] - g[:, 2])
        dy = np.maximum(g[:, 1] - e[3], e[1] - g[:, 3])
        if ((dx < .6 * h) & (dy < -.4 * h) & (h > 4)).any():
            out.append(e)
    return out


def _text_lines(glyphs, s):
    """Characters grouped into horizontal lines, and into vertical ones for text turned by 90 degrees."""
    g = np.array(glyphs, float)
    across = _cluster(g, s)
    down = _cluster(g[:, [1, 0, 3, 2]], s, .45)
    size = np.zeros(len(g), int)
    for c in across:
        size[c] = len(c)
    turned, taken = [], np.zeros(len(g), bool)
    for c in down:
        b = g[c]
        if len(c) >= 3 and len(c) > size[c].max() and np.ptp(b[:, [1, 3]]) > 1.5 * np.ptp(b[:, [0, 2]]):
            turned.append(b)
            taken[c] = True
    # turned text next to level text: its letters stand closer to each other than to anything beside them
    close = np.zeros(len(g), int)
    for c in _cluster(g, s, .2):
        close[c] = len(c)
    for c in _cluster(g[:, [1, 0, 3, 2]], s, .3):
        b, wide = g[c], np.median(g[c][:, 2] - g[c][:, 0])
        level = max((np.abs(b[:, k] - np.median(b[:, k])) < .15 * wide).mean() for k in (0, 2))
        if len(c) >= 5 and level > .75 and len(c) > 2 * np.median(close[c]) and not taken[c].any() and np.ptp(b[:, [1, 3]]) > 2.5 * np.ptp(b[:, [0, 2]]):
            turned.append(b)
            taken[c] = True
    flat = [q for c in across for q in _by_size(g, [i for i in c if not taken[i]])]
    return [(g[c], False) for c in flat if c] + [(b, True) for b in turned]


def _by_size(g, c):
    """Split a line where the letters change size: a port name written close to the block name."""
    c = sorted(c, key=lambda i: g[i, 0])
    ht = g[:, 3] - g[:, 1]
    for k in range(2, len(c) - 1):
        a, b = c[:k], c[k:]
        big = max(ht[c])
        if g[b, 0].min() - g[a, 2].max() > .25 * big and min(max(ht[a]), max(ht[b])) < .8 * big and \
                min(sum(ht[a] > .4 * big), sum(ht[b] > .4 * big)) >= 2:
            return _by_size(g, a) + _by_size(g, b)
    return [c]


def _cluster(g, s, space=.9):
    ht = g[:, 3] - g[:, 1]
    parent = list(range(len(g)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(g)):
        dx = np.maximum(g[:, 0] - g[i, 2], g[i, 0] - g[:, 2])
        dy = np.maximum(g[:, 1] - g[i, 3], g[i, 1] - g[:, 3])
        # two tall characters must share a line; a flat one (_ - . i-dot) may sit just off it
        hi, lo = np.maximum(ht, ht[i]), np.minimum(ht, ht[i])
        near = dx < np.clip(space * hi, 4 * s, 30 * s)
        for j in np.nonzero(near & (lo > .4 * hi) & (dy < -.3 * lo))[0]:
            parent[find(int(j))] = find(i)
        j = np.nonzero(near & (ht[i] <= .4 * ht) & (dy < .35 * hi))[0]
        if len(j):                                         # and it belongs to one line only: the dot of an i, not the p above it
            best = j[np.argmin(dy[j] + .1 * np.maximum(dx[j], 0))]
            for k in j[np.minimum(g[j, 3], g[best, 3]) - np.maximum(g[j, 1], g[best, 1]) > .3 * np.minimum(ht[j], ht[best])]:
                parent[find(int(k))] = find(i)
    out = {}
    for i in range(len(g)):
        out.setdefault(find(i), []).append(i)
    return list(out.values())


_engine = None


def _view(height, widen=1.0, blur=0.0):
    def f(c, h):
        k = height / h
        c = cv2.GaussianBlur(c, (0, 0), blur) if blur else c
        c = cv2.resize(c, None, fx=k * widen, fy=k, interpolation=cv2.INTER_CUBIC)
        return cv2.copyMakeBorder(c, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    return f


VIEWS = [_view(34), _view(44, blur=.8), _view(30, 1.2)]


def _recognise(crops):
    """PP-OCR text recogniser (ONNX, runs offline on CPU). Returns [(text, confidence)]."""
    global _engine
    if _engine is None:
        from rapidocr_onnxruntime import RapidOCR
        e = RapidOCR()
        _engine = getattr(e, "text_rec", None) or e.text_recognizer
    return [(str(r[0]).strip(), float(r[1])) for r in _engine([cv2.cvtColor(c, cv2.COLOR_GRAY2BGR) for c in crops])[0]]


def _dotted(crop, x0, y0, x1, y1):
    """Is this narrow letter an i whose dot has run into the stem? Then it is paler a little way below its top."""
    w, h = x1 - x0, y1 - y0
    if h < 8 or w > .45 * h:
        return False
    dark = 255.0 - crop[int(y0):int(y1), int(x0):max(int(x1), int(x0) + 1)].min(1)
    if len(dark) < 8:
        return False
    body, a, b = np.median(dark[len(dark) // 2:]), int(round(.12 * h)), int(round(.42 * h))
    k = a + int(np.argmin(dark[a:b]))
    return bool(dark[k] < .72 * body and dark[:k].max(initial=0) > dark[k] + .12 * body)


def _columns(c, rot, flipped, crop):
    """The characters of one label in reading order: (height, is it a low flat stroke, has it a dot above, width, height above the base line)."""
    if rot:                                                # turn the boxes the same way the picture was turned
        c = np.stack([c[:, 1], -c[:, 2], c[:, 3], -c[:, 0]], 1) if flipped else np.stack([-c[:, 3], c[:, 0], -c[:, 1], c[:, 2]], 1)
    cols, x, y = [], c[:, 0].min(), c[:, 1].min()
    for q in c[np.argsort(c[:, 0])]:
        o = cols[-1] if cols else None
        if o is not None and min(o[2], q[2]) - max(o[0], q[0]) > .5 * min(o[2] - o[0], q[2] - q[0]):
            o[4] = o[4] or min(o[3], q[3]) <= max(o[1], q[1])       # one part sits above the other
            o[:4] = [min(o[0], q[0]), min(o[1], q[1]), max(o[2], q[2]), max(o[3], q[3])]
        else:
            cols.append([*q, _dotted(crop, q[0] - x, q[1] - y, q[2] - x, q[3] - y)])
    top, tall = min(o[1] for o in cols), max(o[3] - o[1] for o in cols)
    base = min((o[3] for o in cols if o[3] - o[1] > .55 * tall), default=max(o[3] for o in cols))
    return [(o[3] - o[1], o[3] - o[1] < .25 * (base - top) and o[2] - o[0] > .3 * (base - top) and o[1] > base - 2, o[4], o[2] - o[0], min(o[3], base + 1) - o[1], o[0], o[2]) for o in cols]


def _spaced(text, cols):
    """Put back the spaces that the recogniser leaves out: they are measured, if every character has its own mark."""
    bare = text.replace(" ", "")
    if len(bare) != len(cols) or len(bare) < 4:
        return text
    tall = np.percentile([q[0] for q in cols], 80)
    out, k = "", 0
    for i, ch in enumerate(bare):
        if i and out[-1] != " " and "_" not in (ch, bare[i - 1]) and ch not in "[:" and bare[i - 1] not in "[:":
            gap = cols[i][5] - cols[i - 1][6]
            if text[k:k + 1] == " " or gap > (.36 + .17 * ((ch in "1Il.") + (bare[i - 1] in "1Il."))) * tall:
                out += " "
        while text[k:k + 1] == " ":
            k += 1
        out, k = out + ch, k + 1
    return re.sub(r" (?=\[)", "", out)


def _settle(text, cols):
    """Decide what the recogniser confuses by measuring: _ against space or dot, o against 0, i against l 1 !."""
    if any(ord(ch) > 126 for ch in text):
        return "", False
    # in a name in small letters, a narrow stroke no taller than those letters is an i whose dot is too faint to see
    lower = bool(re.search("[a-z]", text)) and not re.search("[A-HJ-Z]", re.sub("[OCSUVWXZ]", "", text))
    tall = max((q[4] for q in cols if not q[1]), default=0)
    small = [q[0] for q in cols if not q[1] and q[3] > .5 * q[0]]
    small = min(small, default=0)
    if small > .83 * tall and re.search(r"\d", text):
        small = 0                                          # touching letters look like one tall one
    cols = [(q[0], q[1], q[2] or (lower and not q[1] and q[3] < .33 * q[0] and (q[0] < .83 * tall or (len(cols) > 2 and q[0] <= 1.04 * small))), q[3], q[4]) for q in cols]
    sure, groups = True, [[]]
    for q in cols:
        if q[1]:
            groups.append([])
        else:
            groups[-1].append(q)
    text = re.sub(r"[ .]*_[ .]*", "_", text.replace("!", "i").replace("$", "s"))
    parts = text.split("_")
    if len(parts) != len(groups):                          # an underscore too faint to be measured: match letter by letter
        flat, sizes = [q for q in cols if not q[1]], [len(re.sub(r"[ .\-]", "", part)) for part in parts]
        if sum(sizes) == len(flat):
            groups = [flat[sum(sizes[:k]):sum(sizes[:k + 1])] for k in range(len(parts))]
    if len(parts) != len(groups):
        parts = re.split(r"[_ .\-]+", text)
        if len(parts) != len(groups):
            return text, not re.search("[oO0lI1i]", text)
    parts = [q.replace(" ", "") if len(groups) > 1 else q for q in parts]
    tallest = max((q[0] for g in groups for q in g), default=0)
    seen = [(ch, q) for part, g in zip(parts, groups) if len(part) == len(g) for ch, q in zip(part, g)]
    low = [q[0] for ch, q in seen if ch in "acemnrsuvwxz"]
    high = [q[0] for ch, q in seen if ch in "bdfhkl23456789" or (ch.isupper() and ch != "O")]
    low_ = np.median(low) if low else min((q[0] for q in cols if not q[1] and .5 * q[0] < q[3] < 1.1 * q[0]), default=0)
    out = []
    for part, g in zip(parts, groups):
        if len(part) == len(g) - 1 and (g[-1][2] or (not part and out and g[-1][3] < .4 * g[-1][0])) and part[-1:] != "i":
            sure = sure and g[-1][2]
            part += "i"                                    # a final i is easily dropped
        if len(part) == len(g):
            as_read = part
            part = "".join("i" if q[2] and ch in "l1!|I" else ch for ch, q in zip(part, g))
            sure = sure and part == as_read                # corrected by measuring, so worth a look
            new = ""
            for ch, (h, _, dot, wide, _) in zip(part, g):
                rest = re.sub("[oO0]", "", part)
                if ch in "o0O" and (rest.isdigit() or (not rest and len(part) > 1)):
                    ch = "0"                               # among digits it is a zero
                elif ch in "o0O" and not re.search(r"[\[\](){}/|]", text):
                    if low and high:
                        line = (np.median(low) + np.median(high)) / 2
                    else:
                        line = 1.25 * np.median(low) if low else .86 * np.median(high) if high else .9 * tallest
                    small, sure = h < line, sure and abs(h - line) > .05 * line
                    ch = "o" if small else "0" if wide < .84 * h else "O"     # a zero is narrower than a capital O
                elif ch in "l1!|I" and dot:
                    ch = "i"
                elif ch == "1" and wide < .24 * h:         # too narrow for a 1
                    ch, sure = "l", False
                elif ch in "l|" and wide > .3 * h and len(part) == 2 and new:
                    ch, sure = "1", False
                new += ch
            part = new
        elif len(part) == 2 and len(g) == 1 and part[0] in "acemnrsuvwxz" and part[1] in "oO0" and low_:
            part, sure = part[0] + ("0" if g[0][0] > 1.17 * low_ else "o"), False     # two letters that touch: 0 is the taller one
        elif part and g:                                   # some letters touch; the last one can still be measured
            h, _, dot, wide, _ = g[-1]
            if part[-1] in "o0O" and re.search("[a-z]", part[:-1]):
                sizes = sorted(q[0] for q in g)
                part, sure = part[:-1] + ("0" if wide < .84 * h else "o" if h < .5 * (sizes[0] + sizes[-1]) or sizes[0] > .85 * sizes[-1] else "O"), False
            elif part[-1] in "l1|I" and dot:
                part = part[:-1] + "i"
        if len(part) < len(g):
            sure = False                                   # a character was seen but not read
        out.append(part)
    return ("_".join(out) if len(groups) > 1 else out[0]), sure


def _apart(glyphs, shapes, zoom):
    """Characters in one block are never on one line with those outside it. An outline itself is no character."""
    g = np.array(glyphs, float)
    mid, home, size = (g[:, :2] + g[:, 2:]) / 2, np.full(len(g), -1), np.full(len(g), np.inf)
    keep = np.ones(len(g), bool)
    for k, P in enumerate(shapes):
        b = np.array((*np.min(P, 0), *np.max(P, 0))) * zoom
        keep &= np.abs(g - b).max(1) > 1.2 * zoom
        area = (b[2] - b[0]) * (b[3] - b[1])
        if len(P) == 4 and max(b[2:] - b[:2]) < 14 * zoom:                     # in a letter box, its own sides are close to the letter
            keep &= ~((mid > b[:2]).all(1) & (mid < b[2:]).all(1) & ((g[:, 3] - g[:, 1] > .85 * (b[3] - b[1])) |
                      (g[:, 2] - g[:, 0] < 1.2 * zoom) & (np.minimum(g[:, 0] - b[0], b[2] - g[:, 2]) < 1.2 * zoom)))
        for i in np.nonzero((mid > b[:2]).all(1) & (mid < b[2:]).all(1) & (area < size))[0]:
            if len(P) == 4 or cv2.pointPolygonTest(np.array(P, np.float32) * float(zoom), tuple(map(float, mid[i])), False) > 0:
                home[i], size[i] = k, area
    return [[glyphs[i] for i in np.nonzero(keep & (home == k))[0]] for k in np.unique(home[keep])]


def _leans(crop, col):
    """Is the first character of this crop a slash? Its ink is on the right at the top and on the left at the bottom."""
    ink = crop[:, :max(int(col[6] - col[5]) + 1, 2)] < 128
    top, low = (np.nonzero(part)[1] for part in np.array_split(ink, 4)[::3])
    return len(top) > 0 and len(low) > 0 and top.mean() - low.mean() > .12 * len(ink) and top.min() > low.mean()


def _ocr(page, glyphs, zoom, s, segments, dark=(), shapes=()):
    if not glyphs:
        return []
    boxes, crops, heights, cut = [], [], [], _cutter(page, zoom)
    up = np.array([q for q in segments if abs(q[0] - q[2]) < 1], float).reshape(-1, 4) * zoom
    side = np.array([(q[1], q[0], q[3], q[2]) for q in segments if abs(q[1] - q[3]) < 1], float).reshape(-1, 4) * zoom
    hidden, turned, shape = [], [], []
    for c, rot in [line for part in _apart(glyphs, shapes, zoom) for line in _text_lines(part, s)]:
        tall = (c[:, 2] - c[:, 0]) if rot else (c[:, 3] - c[:, 1])
        if tall.max() < 7 * s:
            continue
        x0, y0, x1, y1 = c[:, 0].min(), c[:, 1].min(), c[:, 2].max(), c[:, 3].max()
        ox, oy = int(x0), int(y0)
        img = cut(ox, oy, int(np.ceil(x1)), int(np.ceil(y1)))
        if min(img.shape) < 3:
            continue
        clean = np.full_like(img, 255)                     # characters only, never a passing wire
        for a, b, cc, d in c.astype(int):
            sl = np.s_[max(b - oy, 0):d - oy, max(a - ox, 0):cc - ox]
            clean[sl] = img[sl]
        level = next((lv for poly, lv in dark if cv2.pointPolygonTest(
            np.array(poly, np.float32) * float(zoom), (float(x0 + x1) / 2, float(y0 + y1) / 2), False) > 0), None)
        if level is not None:                              # light text on a dark fill: turn it into black on white
            full = np.full(img.shape, level, np.float32)
            for a, b, cc, d in c.astype(int):
                sl = np.s_[max(b - oy, 0):d - oy, max(a - ox, 0):cc - ox]
                full[sl] = img[sl]
            diff = np.abs(full - level)
            clean = (255 - 255 * np.clip(diff / max(diff.max(), 1), 0, 1)).astype(np.uint8)
        crops.append(np.ascontiguousarray(np.rot90(clean, -1)) if rot else clean)   # as if written bottom to top
        turned.append(rot)
        shape.append(c)
        heights.append(max(1, np.percentile(tall, 80)))
        # a wire running down through the end of a label may be hiding a character
        w, a, b, lo, hi = (side, y0, y1, x0, x1) if rot else (up, x0, x1, y0, y1)
        first, last = np.abs(w[:, 0] - a), np.abs(w[:, 0] - b)    # labels often start right at a block edge, so be stricter there
        hidden.append(bool((((first < .45 * heights[-1]) | (last < 1.3 * heights[-1])) & (w[:, 1] < hi) & (w[:, 3] > lo)).any()))
        boxes.append(tuple(float(v) / zoom for v in (x0, y0, x1, y1)))
    if not crops:
        return []
    # Turned text can run up or down the page: keep whichever way reads better.
    ids = [i for i, r in enumerate(turned) if r]
    flipped = set()
    if ids:
        up_ = _recognise([VIEWS[0](crops[i], heights[i]) for i in ids])
        dn_ = _recognise([VIEWS[0](np.ascontiguousarray(crops[i][::-1, ::-1]), heights[i]) for i in ids])
        for i, a, b in zip(ids, up_, dn_):
            if abs(a[1] - b[1]) < .06:
                hidden[i] = True                           # could be read either way up
            if b[1] > a[1] + .03:                          # bottom to top is the drafting convention
                flipped.add(i)
                crops[i] = np.ascontiguousarray(crops[i][::-1, ::-1])
    # The engine's own confidence does not separate right from wrong readings, so read
    # each label several ways instead. Confidence = share of readings that agree.
    reads = [_recognise([view(c, h) for c, h in zip(crops, heights)]) for view in VIEWS]
    cols = [_columns(c, r, i in flipped, crops[i]) for i, (c, r) in enumerate(zip(shape, turned))]
    reads = [[_settle(t, q) for (t, _), q in zip(r, cols)] for r in reads]
    out = []
    for i, b in enumerate(boxes):
        votes = Counter(r[i][0] for r in reads)
        # the engine returns nothing for a lone 1; keep it as a guess, which only counts inside a mux
        if not any(votes) and len(shape[i]) == 1 and not turned[i] and .2 < (b[2] - b[0]) / max(b[3] - b[1], .1) < .5:
            out.append((*b, "1", names.GUESS, [b[3] - b[1]]))
            continue
        text, n = max(votes.items(), key=lambda kv: (kv[1], -[r[i][0] for r in reads].index(kv[0])))
        if text:
            text, sure = _spaced(text, cols[i]), n / len(reads)
            if text[0] in "1Il" and re.fullmatch(r".\d+", text) and not turned[i] and _leans(crops[i], cols[i][0]):
                text = "/" + text[1:]                      # 14 that begins with a slanted stroke is /4
            if hidden[i] or not all(r[i][1] for r in reads) or re.search(r"\w[ .]\d+$|_$|^_", text):  # "sig 012" is usually a faint "sig_012"
                sure = min(sure, .5)
            out.append((*b, text, sure, [q[0] / zoom for q in cols[i] if not q[1]]))
    return names.agree(sorted(out))
