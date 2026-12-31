"""Turn primitives into blocks and nets. Works on the whole page at once."""
import math
import re
import numpy as np
from . import cells, gates, texts as T
from .model import bbox, is_axis, median, merge_collinear
from .names import GUESS
from .texts import WIDTH, box_dist, phrases, points_at, size as _size, turned as _turned

TOUCH = 1.6     # pt: two wires meet
ATTACH = 3.0    # pt: a wire end meets a block edge
CAPTION = r"\s*(fig(ure)?|table)\b\.?\s*\d"
SHEET = r"\b(sheet|sht|sh|page|pg)\.?\s*\d+"
LABEL = 14.0    # pt: furthest a signal name sits from its wire


def _dist(px, py, S):
    """Distance from a point to every segment in S."""
    d = S[:, 2:] - S[:, :2]
    L = np.maximum((d ** 2).sum(1), 1e-9)
    t = np.clip(((px - S[:, 0]) * d[:, 0] + (py - S[:, 1]) * d[:, 1]) / L, 0, 1)
    return np.hypot(S[:, 0] + t * d[:, 0] - px, S[:, 1] + t * d[:, 1] - py)


def _edges(poly):
    return np.array([(*a, *b) for a, b in zip(poly, poly[1:] + poly[:1])], float)


def _arrowheads(f, BL, S):
    """Solid marks sitting on the last few points of this wire, with no other wire through them."""
    c = np.stack([(BL[:, 0] + BL[:, 2]) / 2 - f["x"], (BL[:, 1] + BL[:, 3]) / 2 - f["y"]], 1)
    along, side = c @ f["u"], np.abs(c[:, 0] * f["u"][1] - c[:, 1] * f["u"][0])
    out = []
    behind = min(10, .5 * math.dist(S[f["seg"], :2], S[f["seg"], 2:]))      # and not at the other end of a short piece
    for k in np.nonzero((along <= 10) & (along >= -behind) & (side <= 2))[0]:
        d = _dist((BL[k, 0] + BL[k, 2]) / 2, (BL[k, 1] + BL[k, 3]) / 2, S)
        d[f["seg"]] = 99
        if d.min() > TOUCH:
            out.append(int(k))
    return out


def _inside(b, x, y, pad=0):
    return b[0] - pad <= x <= b[2] + pad and b[1] - pad <= y <= b[3] + pad


def _area(b):
    return (b[2] - b[0]) * (b[3] - b[1])


def find_rectangles(segs, words=(), tol=2.0):
    """Four lines meeting at four clean corners make a block. Loops formed by
    crossing wires do not, because their lines carry on past the corner."""
    H = [i for i, s in enumerate(segs) if abs(s[1] - s[3]) < .5 and s[2] - s[0] >= 4.5]
    V = [i for i, s in enumerate(segs) if abs(s[0] - s[2]) < .5 and s[3] - s[1] >= 4.5]
    if not H or not V:
        return [], set()
    A, B = np.array([segs[i] for i in H]), np.array([segs[i] for i in V])
    near = lambda a, b: np.abs(a - b) <= tol
    rects, used = [], set()
    for k, (x0, y, x1, _) in enumerate(A):
        for l in np.nonzero(near(B[:, 0], x0) & near(B[:, 1], y))[0]:
            yb = B[l, 3]
            r = np.nonzero(near(B[:, 0], x1) & near(B[:, 1], y) & near(B[:, 3], yb))[0]
            b = np.nonzero(near(A[:, 0], x0) & near(A[:, 2], x1) & near(A[:, 1], yb))[0]
            if len(r) and len(b):
                x2, tall = B[r[0], 0], yb - y
                if min(x2 - x0, tall) < 8 and (max(x2 - x0, tall) < 8 or not any(
                        x0 < (w[0] + w[2]) / 2 < x2 and y < (w[1] + w[3]) / 2 < yb for w in words)):
                    continue                               # that small it needs a text inside to be a block
                xl, xr, yy = B[l, 0], B[r[0], 0], A[b[0], 1]
                rects.append([(xl, y), (xr, y), (xr, yy), (xl, yy)])
                used |= {H[k], V[l], V[r[0]], H[b[0]]}
    return rects, used


def find_slashes(segs):
    """The short stroke across a wire that marks a bus is not a wire. Returns the other lines and (x, y) of each stroke."""
    A = np.array([s for s in segs if min(abs(s[0] - s[2]), abs(s[1] - s[3])) < .5], float).reshape(-1, 4)
    keep, out = [], []
    for s in segs:
        L = math.dist(s[:2], s[2:])
        if 3 <= L <= 16 and min(abs(s[0] - s[2]), abs(s[1] - s[3])) > .2 * L and len(A):
            s = np.array(s)
            hit = [at for at in (_cross(s, a, .2 * L, -1.5) for a in A) if at]
            if 1 <= len(hit) <= 2:                         # two when it stands right at a corner of the wire
                mid = (s[0] + s[2]) / 2, (s[1] + s[3]) / 2
                out.append(min(hit, key=lambda at: math.dist(at, mid)))
                continue
            s = tuple(s)
        keep.append(s)
    return keep, out


def simplify(poly, tol=1.0):
    """Drop repeated points and points on a straight side."""
    p = [q for i, q in enumerate(poly) if math.dist(q, poly[i - 1]) > tol] or list(poly)
    out = []
    for i, q in enumerate(p):
        a, b = p[i - 1], p[(i + 1) % len(p)]
        L = math.dist(a, b)
        if L < tol or abs((b[0] - a[0]) * (a[1] - q[1]) - (a[0] - q[0]) * (b[1] - a[1])) / L > tol:
            out.append(q)
    return out


def find_polygons(segs, tol=3.0):
    """Closed outlines with at least one slanted side: muxes, buffers, off-page flags."""
    ends = np.array([(s[0], s[1], s[2], s[3]) for s in segs], float).reshape(-1, 4)
    slant = [i for i, s in enumerate(segs) if min(abs(s[0] - s[2]), abs(s[1] - s[3])) > 1.5]
    done, out = set(), []

    def nxt(i, e):
        x, y = ends[i, 2 * e:2 * e + 2]
        hit = []
        for k in (0, 1):
            d = np.hypot(ends[:, 2 * k] - x, ends[:, 2 * k + 1] - y)
            hit += [(float(d[j]), int(j), k) for j in np.nonzero(d <= tol)[0] if j != i]
        return [(j, k) for _, j, k in sorted(hit)]

    for i in slant:
        if i in done:
            continue
        queue, best = [[(i, 0)]], None                     # each step: (segment, end we came in by)
        while queue and best is None:
            path = queue.pop(0)
            j, came = path[-1]
            for m, k in nxt(j, 1 - came):
                if m == i and k == 0 and len(path) >= 3:
                    best = path
                    break
                if len(path) < 7 and m not in [q[0] for q in path] and m not in done:
                    queue.append(path + [(m, k)])
            if len(queue) > 400:
                break
        if best:
            pts = []
            for (a, ca), (b, cb) in zip(best, best[1:] + best[:1]):
                p, q = ends[a, 2 * (1 - ca):4 - 2 * ca], ends[b, 2 * cb:2 * cb + 2]
                pts.append((float(p[0] + q[0]) / 2, float(p[1] + q[1]) / 2))
            x0, y0, x1, y1 = bbox(pts)
            if min(x1 - x0, y1 - y0) >= 4.5 and max(x1 - x0, y1 - y0) >= 11:
                out.append(pts)
                done |= {q[0] for q in best}
    return out, done


def _kind(poly):
    """mux: four sides, two of them parallel and two slanted. offpage: the five-sided flag."""
    if is_circle(poly):
        return "circle"
    p = simplify(poly)
    gate = gates.classify(poly) if len(p) == 3 or len(poly) > 6 else None
    if gate:
        return gate[0]
    if len(p) < 3:
        return "block"
    sides = list(zip(p, p[1:] + p[:1]))
    slanted = [1 for a, b in sides if min(abs(a[0] - b[0]), abs(a[1] - b[1])) > 1.5]
    x0, y0, x1, y1 = bbox(p)
    if len(p) == 5 and len(slanted) == 2 and min(x1 - x0, y1 - y0) < 40:
        return "offpage"
    if len(p) == 4 and len(slanted) in (1, 2) and max(x1 - x0, y1 - y0) >= 12:
        return "mux"
    return "block"


def mux_sides(poly):
    """(long side, short side, slanted sides) of a mux outline, or None if its two parallel sides are equally long."""
    p = simplify(poly)
    if len(p) != 4:
        return None
    s = list(zip(p, p[1:] + p[:1]))
    turn = lambda a, b: abs(math.sin(math.atan2(a[1][1] - a[0][1], a[1][0] - a[0][0]) - math.atan2(b[1][1] - b[0][1], b[1][0] - b[0][0])))
    k = 0 if turn(s[0], s[2]) < turn(s[1], s[3]) else 1
    a, b = sorted((s[k], s[k + 2]), key=lambda q: -math.dist(*q))
    return (a, b, [s[k + 1], s[(k + 3) % 4]]) if math.dist(*a) > 1.12 * math.dist(*b) else None


def mux_roles(b, ends):
    """What each wire does at a mux: the long side takes the inputs, the short side gives the output and the slanted
    sides take the select. Turned round if arrows go in at the short side only: that is a demux."""
    sides = mux_sides(b["poly"])
    if not sides:
        return
    long_, short, slanted = sides
    E = np.array([(*q[0], *q[1]) for q in (long_, short, *slanted)], float)
    for f in ends:
        f["role"] = ("input", "output", "select", "select")[int(_dist(f["x"], f["y"], E).argmin())]
    into = {f["role"] for f in ends if f["arrow"]}
    if "output" in into and "input" in into:               # arrows go in on both sides: a crossbar or the like, drawn in this shape
        for f in ends:
            del f["role"]
        b["kind"] = "block"
        return
    if "output" in into and "input" not in into:
        for f in ends:
            f["role"] = {"input": "output", "output": "input"}.get(f["role"], f["role"])
    b["long"] = long_


def is_circle(poly):
    if len(poly) < 12:
        return False
    x0, y0, x1, y1 = bbox(poly)
    r = [math.hypot(x - (x0 + x1) / 2, y - (y0 + y1) / 2) for x, y in poly]
    return max(r) - min(r) < .12 * max(r) and max(max(x1 - x0, y1 - y0) / 2, 1) > .9 * max(r) and .85 < (x1 - x0) / (y1 - y0) < 1.18


def _uneven(poly):
    """Is the outline anything but an upright rectangle?"""
    return len(poly) > 4 or any(min(abs(a[0] - b[0]), abs(a[1] - b[1])) > 1.5 for a, b in zip(poly, poly[1:] + poly[:1]))


def block_arrow(poly):
    """A hollow arrow used as a bus: (tail, tip, is the tail a tip too), or None."""
    x0, y0, x1, y1 = bbox(poly)
    fine = min(1, max(x1 - x0, y1 - y0) / 30)              # a short arrow has small steps
    p = simplify(poly, fine)
    n = len(p)
    if n not in (7, 10):
        return None
    slant = [min(abs(p[i][0] - p[i - 1][0]), abs(p[i][1] - p[i - 1][1])) > 1.5 * fine for i in range(n)]      # side from i-1 to i
    tips = [p[i] for i in range(n) if slant[i] and slant[(i + 1) % n]]
    if sum(slant) != 2 * len(tips) or len(tips) != (1 if n == 7 else 2):
        return None
    if n == 10:
        return (*tips, True) if min(abs(tips[0][0] - tips[1][0]), abs(tips[0][1] - tips[1][1])) < 2 else None
    k = p.index(tips[0])
    a, b = p[(k + 3) % n], p[(k + 4) % n]                  # the far end of the shaft
    tail = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    if min(abs(tail[0] - tips[0][0]), abs(tail[1] - tips[0][1])) > 2:
        return None
    return tail, tips[0], False


def _cross(a, b, past_a=2, past_b=2):
    """Point where two wires cross, both going on past it; None otherwise."""
    d, e = a[2:] - a[:2], b[2:] - b[:2]
    det = d[0] * e[1] - d[1] * e[0]
    if abs(det) < 1e-6:
        return None
    w = b[:2] - a[:2]
    t, u = (w[0] * e[1] - w[1] * e[0]) / det, (w[0] * d[1] - w[1] * d[0]) / det
    m, k = past_a / max(np.hypot(*d), 1e-6), past_b / max(np.hypot(*e), 1e-6)
    return (float(a[0] + t * d[0]), float(a[1] + t * d[1])) if m < t < 1 - m and k < u < 1 - k else None


def _passes(S, i, j, x, y, u):
    """The end of i lies on j. If i goes on beyond j after a gap, its dashes or its break only pass j here."""
    if max(abs(u)) < .99 or min(math.dist((x, y), S[j, :2]), math.dist((x, y), S[j, 2:])) < 3:
        return False
    k = 0 if abs(u[0]) > .5 else 1                         # i runs along x or along y
    if abs(S[j, k] - S[j, k + 2]) > 1:
        return False
    at, d = (x, y)[k], u[k]
    near = np.where(d > 0, S[:, k], S[:, k + 2])           # the end of the other piece that faces this one
    gap = (near - at) * d
    level = (np.abs(S[:, 1 - k] - (x, y)[1 - k]) < 1) & (np.abs(S[:, 3 - k] - (x, y)[1 - k]) < 1)
    return bool((level & (gap > 1) & (gap <= 12)).any())


def _hugs(t, b, texts):
    """Does this text sit against one edge of the block, as a port name does?"""
    l, r, u, d = t[0] - b["bbox"][0], b["bbox"][2] - t[2], t[1] - b["bbox"][1], b["bbox"][3] - t[3]
    if min(l, r) < 14 and max(l, r) > 2 * min(l, r) + 6:
        return True
    # the first line of a name can be near the top too, so there the letters must also be smaller
    return min(u, d) < 14 and max(u, d) > 2 * min(u, d) + 6 and _size(t) < .85 * max(_size(o) for o in texts)


def _belongs(t, blocks, wire, ends):
    """Is this a remark written beside a block, rather than the name of a wire that is `wire` away? `ends` are the ends
    of all wires: a text right above or below the place where a wire leaves the block is the name of that wire."""
    if _turned(t) or wire < 3.5:
        return False
    for b in blocks:
        if b["kind"] in ("container", "port") and not b.get("only_ports") and not b.get("divided"):
            continue
        x0, y0, x1, y1 = b["bbox"]
        gap = T.apart(t, b["bbox"])
        if gap > 10 or _inside(b["bbox"], (t[0] + t[2]) / 2, (t[1] + t[3]) / 2):
            continue
        shared = min(t[2], x1) - max(t[0], x0)
        if shared > .6 * (t[2] - t[0]):                    # above or below it
            if gap < .7 * wire or gap < wire and abs(t[0] + t[2] - x0 - x1) < .3 * (x1 - x0):
                return True
        elif shared <= 0 and y0 < (t[1] + t[3]) / 2 < y1 and gap < .7 * wire:
            edge, high = x1 if t[0] >= x1 else x0, t[3] - t[1]
            if not any(abs(x - edge) < 3 and t[1] - high < y < t[3] + high for x, y in ends):
                return True
    return False


def _behind(b, q):
    """Do these lines run round a corner of the block, close to it, as the outline of a copy behind it does?"""
    x0, y0, x1, y1 = b["bbox"]
    X, Y = q[:, [0, 2]], q[:, [1, 3]]
    if X.min() < x0 - 40 or X.max() > x1 + 40 or Y.min() < y0 - 40 or Y.max() > y1 + 40:
        return False
    beside = X.min() < x0 - 1 or X.max() > x1 + 1
    return beside and (Y.min() < y0 - 1 or Y.max() > y1 + 1) and np.ptp(X) > .5 * (x1 - x0)


def _title(texts, b, blocks):
    """Of several texts that stand in a subsystem, the one that is its name: near its frame, in a corner or in the middle of a side."""
    x0, y0, x1, y1 = b["bbox"]
    texts = [t for t in texts if re.search(r"\w", t[4])] or texts
    if len(texts) < 2 or b.get("only_ports"):
        return texts
    def off(t):
        side = min(t[0] - x0, x1 - t[2], abs(t[0] + t[2] - x0 - x1) / 2)
        return min(t[1] - y0, y1 - t[3]) + .3 * max(side, 0) + 8 * bool(re.fullmatch(WIDTH, t[4])) * _size(t)
    return [min(texts, key=off)]


def _peeks_out(b, blocks):
    """An outline in the shape of an L whose inner corner is the corner of another block: the visible rest of a copy behind it."""
    p = simplify(b["poly"])
    if len(p) != 6 or any(min(abs(a[0] - c[0]), abs(a[1] - c[1])) > 1.5 for a, c in zip(p, p[1:] + p[:1])):
        return False
    x0, y0, x1, y1 = b["bbox"]
    inner = [q for q in p if x0 + 2 < q[0] < x1 - 2 and y0 + 2 < q[1] < y1 - 2]
    return len(inner) == 1 and any(math.dist(inner[0], (o["bbox"][i], o["bbox"][j])) < 4 for o in blocks if o is not b for i in (0, 2) for j in (1, 3))


def _uncovered(edges, box):
    """The pieces of the outline of a copy that show behind the front one; a wire may end there."""
    out = []
    for e in edges:
        k = max(1, int(math.dist(e[:2], e[2:]) / 3))
        pts = [(e[0] + (e[2] - e[0]) * t / k, e[1] + (e[3] - e[1]) * t / k) for t in range(k + 1)]
        out += [(*a, *b) for a, b in zip(pts, pts[1:]) if not (_inside(box, *a, -1) or _inside(box, *b, -1))]
    return np.array(out, float).reshape(-1, 4)


def _front(blocks, words):
    """A drop shadow, or a pile of copies that says "several of these", is the same outline drawn again a little to
    the side, and again. Of such a pile only the front one counts: the one whose text is centred best, or else the last drawn."""
    size = lambda b: (b["bbox"][2] - b["bbox"][0], b["bbox"][3] - b["bbox"][1])
    pile = list(range(len(blocks)))
    for i, b in enumerate(blocks):
        for j in range(i):
            o = blocks[j]
            if math.dist(size(b), size(o)) < 2 and all(2 <= abs(u - v) <= 14 for u, v in zip(b["bbox"], o["bbox"])):
                a, c = pile[i], pile[j]
                pile = [c if q == a else q for q in pile]
    out = []
    for i, b in enumerate(blocks):
        same = [j for j in range(len(blocks)) if pile[j] == pile[i]]
        if len(same) > 1:
            boxes = [blocks[j]["bbox"] for j in same]
            inside = [w for w in words if all(_inside(q, (w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for q in boxes)]
            if inside:
                x, y = (min(w[0] for w in inside) + max(w[2] for w in inside)) / 2, min(w[1] for w in inside)
                off = lambda j: (round(abs((blocks[j]["bbox"][0] + blocks[j]["bbox"][2]) / 2 - x) + .2 * abs(y - blocks[j]["bbox"][1])), -j)
                front = min(same, key=off)
            else:
                front = same[-1]
            if front != i:
                continue
            b = {**b, "edges": np.concatenate([b["edges"]] + [_uncovered(blocks[j]["edges"], b["bbox"]) for j in same if j != i])}
        out.append(b)
    return out


def _bent_dashes(segs):
    """Dashed lines that run at an angle or in a slight curve: every piece points at the next one."""
    short = [s for s in segs if .5 < math.dist(s[:2], s[2:]) <= 20]
    if not 3 <= len(short) <= 6000 or all(is_axis(s, .5) for s in short):
        return segs
    A = np.array([(*s, *s[2:], *s[:2]) for s in short], float).reshape(-1, 4)        # each piece in both directions: 2i and 2i + 1
    L = np.hypot(A[:, 2] - A[:, 0], A[:, 3] - A[:, 1])
    U = (A[:, 2:] - A[:, :2]) / L[:, None]
    after = {}
    for i in range(len(A)):
        gx, gy = A[:, 0] - A[i, 2], A[:, 1] - A[i, 3]
        gap = np.hypot(gx, gy)
        ok = (U @ U[i] > .92) & (gap <= 9) & ((gap <= .4) | (gx * U[i, 0] + gy * U[i, 1] > .94 * gap))      # a curved dash is itself in pieces
        ok[i ^ 1] = False
        if ok.any():
            after[i] = int(np.where(ok, gap, 99).argmin())
    after = {i: j for i, j in after.items() if after.get(j ^ 1) == i ^ 1}            # both must agree
    out, used = [], set()
    for i in range(len(A)):
        if i // 2 in used or i ^ 1 in after:                                          # not the first piece
            continue
        chain = [i]
        while chain[-1] in after and len(chain) <= len(short):
            chain.append(after[chain[-1]])
        holes = [math.dist(A[a, 2:], A[b, :2]) for a, b in zip(chain, chain[1:])]
        holes = [h for h in holes if h > .4]
        if len(holes) < 2 or max(holes) > 1.8 * min(holes) + 1 or all(is_axis(short[j // 2], .5) for j in chain):
            continue
        used.update(j // 2 for j in chain)
        P = [tuple(A[chain[0], :2])] + [tuple(A[j, 2:]) for j in chain]
        a, b = np.array(P[0]), np.array(P[-1])
        d = (b - a) / max(np.hypot(*(b - a)), 1e-9)
        if max(abs((q[0] - a[0]) * d[1] - (q[1] - a[1]) * d[0]) for q in P) < 1:
            P = [P[0], P[-1]]
        out += [tuple(float(v) for v in (*p, *q)) if (p[0], p[1]) <= (q[0], q[1]) else tuple(float(v) for v in (*q, *p)) for p, q in zip(P, P[1:])]
    gone = {id(short[j]) for j in used}
    return [s for s in segs if id(s) not in gone] + out


def _dashes(segs, blocks):
    """Rows of short pieces with even gaps, drawn one by one, are dashed lines. Returns the lines and the set of those that were dashed."""
    out, dashed, rows = [], set(), {}
    for s in segs:
        k = 0 if abs(s[1] - s[3]) < .5 else 1 if abs(s[0] - s[2]) < .5 else None
        if k is None or s[k + 2] - s[k] > 20:
            out.append(s)
        else:
            rows.setdefault((k, round(s[1 - k])), []).append(s)
    for (k, c) in sorted(rows):                            # the same line may be rounded to two neighbouring numbers
        if (k, c + 1) in rows:
            rows[k, c + 1] += rows.pop((k, c))
    for (k, _), row in rows.items():
        row.sort(key=lambda s: s[k])
        chain, long = [], lambda q: q[k + 2] - q[k]
        for at, s in enumerate(row + [None]):
            if s and chain:
                gap, size = s[k] - chain[-1][k + 2], median([long(q) for q in chain])
                first = chain[1][k] - chain[0][k + 2] if len(chain) > 1 else gap
                even = 0 < gap <= min(12, 1.6 * max(long(q) for q in (*chain, s)) + 2) and abs(gap - first) < .35 * first + .3
                # pieces can be hidden behind the edge of a block
                lost = round((gap - first) / (size + first)) if len(chain) > 1 and first > 0 and .7 * size < long(s) < 1.4 * size else 0
                even = even or 1 <= lost <= 2 and abs(gap - first - lost * (size + first)) < .35 * first + .3
                # in a dash-dot line there are two lengths, and both come again
                alike = lambda v: any(.7 * long(q) < v < 1.4 * long(q) for q in chain)
                fits = .4 * size < long(s) < 2.2 * size or alike(long(s)) or \
                    all(.6 * long(chain[0]) < long(q) < 1.4 * long(chain[0]) for q in chain) and any(alike(long(q)) for q in row[at + 1:at + 4])
                mid = (s[k] + chain[-1][k + 2]) / 2, s[1 - k]
                if abs(s[1 - k] - chain[-1][1 - k]) < 1 and even and fits and \
                        not any(b["kind"] != "container" and _inside(b["bbox"], *(mid if k == 0 else mid[::-1])) for b in blocks):
                    chain.append(s)
                    continue
            if len(chain) >= 3:
                q = (*chain[0][:2], *chain[-1][2:])
                out.append(q)
                dashed.add(q)
            else:
                out += chain
            chain = [s] if s else []
    return out, dashed


def _ends_at_edge(segs, blocks):
    """A wire is sometimes drawn on into the block it belongs to, hidden under it or not. It counts up to the edge."""
    leaf = [b for b in blocks if b["kind"] not in ("container", "table")]
    out = []
    for s in segs:
        for b in leaf:
            x0, y0, x1, y1 = b["bbox"]
            if not is_axis(s, .5) or min(x1 - x0, y1 - y0) < 8:
                continue
            k = 0 if s[2] - s[0] > s[3] - s[1] else 1      # along x or along y
            if not b["bbox"][1 - k] + 1 < s[1 - k] < b["bbox"][3 - k] - 1:
                continue
            hits = [e[k] + (e[k + 2] - e[k]) * (s[1 - k] - e[1 - k]) / (e[3 - k] - e[1 - k]) for e in _edges(b["poly"])
                    if min(e[1 - k], e[3 - k]) <= s[1 - k] <= max(e[1 - k], e[3 - k]) and e[1 - k] != e[3 - k]]
            if len(hits) < 2:
                continue
            lo, hi = float(min(hits)), float(max(hits))
            a, c = s[k], s[k + 2]
            if a < lo - 1.6 and lo + 1.6 < c < hi - 1.6:
                s = (*s[:2], lo, s[3]) if k == 0 else (*s[:3], lo)
            elif c > hi + 1.6 and lo + 1.6 < a < hi - 1.6:
                s = (hi, *s[1:]) if k == 0 else (s[0], hi, *s[2:])
        out.append(s)
    return out


RING = [(math.cos(k * math.pi / 6), math.sin(k * math.pi / 6)) for k in range(12)]


def _bubbles(blocks, prim):
    """The small circle at the edge of a block inverts the signal there; the wire ends at the circle. At the tip of a gate
    it makes the gate an inverting one. A second curve behind the back of an OR makes it an XOR."""
    small = [b for b in blocks if b["kind"] == "circle" and b["bbox"][2] - b["bbox"][0] < 14 and
             not any(_inside(b["bbox"], (w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for w in prim.words)]
    rings = [(r, None) for r in prim.rings] + [(b["bbox"], b) for b in small]
    for b in blocks:
        if b["kind"] in gates.GATES:
            found = gates.classify(b["poly"])
            b["out"] = found[1] if found else (1, 0)
    for r, own in rings:
        x, y, d = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2, (r[2] - r[0]) / 2
        best = None
        for b in blocks:
            if b is own or b["kind"] in ("circle", "container") or min(b["bbox"][2] - b["bbox"][0], b["bbox"][3] - b["bbox"][1]) < 4.4 * d:
                continue
            gap = abs(_dist(x, y, b["edges"]).min() - d)
            if gap < 1.6 and not _inside(b["bbox"], x, y, -1) and (best is None or gap < best[0]):
                best = gap, b
        if not best:
            continue
        b = best[1]
        ring = _edges([(x + d * c, y + d * s) for c, s in RING])
        b["edges"] = np.concatenate([b["edges"], ring])
        if own:
            blocks.remove(own)
        if b["kind"] in gates.INVERSE:
            (ux, uy), (x0, y0, x1, y1) = b["out"], b["bbox"]
            if ((x - (x0 + x1) / 2) * ux + (y - (y0 + y1) / 2) * uy) > .45 * ((x1 - x0) * abs(ux) + (y1 - y0) * abs(uy)):
                b["kind"] = gates.INVERSE[b["kind"]]
    for q in prim.behind:
        for b in blocks:
            if b["kind"] in ("or", "nor") and gates.behind(b["bbox"], b["out"], q):
                b["kind"] = {"or": "xor", "nor": "xnor"}[b["kind"]]
                b["edges"] = np.concatenate([b["edges"], np.array([(*p, *o) for p, o in zip(q, q[1:])], float)])
                break


def _in_line(marks, segs):
    """A small outline without a name that sits in a wire (a resistor, a packet on a bus) does not end the wire. Returns
    the pieces of wire that run through such marks, or the outline of a mark if it is not one of these."""
    out = []
    E = np.array([e for s in segs for e in (s[:2], s[2:])], float).reshape(-1, 2)
    for x0, y0, x1, y1 in marks:
        if x1 - x0 > y1 - y0:
            a, b = (x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)
        else:
            a, b = ((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)
        E2 = np.concatenate([E, np.array([e for s in out for e in (s[:2], s[2:])], float).reshape(-1, 2),
                             np.array([p for m in marks if m != (x0, y0, x1, y1) for p in ((m[0], (m[1] + m[3]) / 2), (m[2], (m[1] + m[3]) / 2))]).reshape(-1, 2)])
        if len(E) and all(np.hypot(*(E2 - p).T).min() < 2.5 for p in (a, b)):
            out.append((*a, *b))
        else:
            out += [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]
    return out


def _bars(S, words, EB, marks):
    """A free-standing line where several wires begin, with a name for each of them on its other side: the edge of a chip,
    not a wire. Returns {index of the line: ends of the wires}."""
    out = {}
    M = np.array([((m[0] + m[2]) / 2, (m[1] + m[3]) / 2) for m in marks], float).reshape(-1, 2)
    for i, s in enumerate(S):
        k = 0 if abs(s[1] - s[3]) < .5 else 1 if abs(s[0] - s[2]) < .5 else None
        if k is None or s[k + 2] - s[k] < 30:
            continue
        others = np.delete(S, i, 0)
        if any(len(others) and _dist(*e, others).min() < 3 or len(EB) and _dist(*e, EB).min() < 3 or len(M) and np.hypot(*(M - e).T).min() < 12 for e in (s[:2], s[2:])):
            continue
        ends = []
        for o in others:
            for a, b in ((o[:2], o[2:]), (o[2:], o[:2])):
                if abs(a[1 - k] - s[1 - k]) <= 2.5 and s[k] + 3 < a[k] < s[k + 2] - 3:
                    ends.append((float(a[0]), float(a[1]), 1 if b[1 - k] > a[1 - k] else -1, abs(a[k] - b[k]) < 1))
        if len(ends) < 2 or len({q[2] for q in ends}) > 1 or not all(q[3] for q in ends):
            continue
        way, names = -ends[0][2], set()
        for q in ends:
            c, at = q[1 - k], q[k]
            near = [w for w in words if w[k] - 1 <= at <= w[k + 2] + 1 and -1 < ((w[1 - k] - c) if way > 0 else (c - w[3 - k])) < 18]
            names.add(tuple(near[0][:4]) if near else None)
        if None not in names and len(names) == len(ends):
            out[i] = [q[:2] for q in ends]
    return out


def build(prim, W, H):
    issues, buses = [], []
    # boxes drawn side by side first, line by line as they are: merging would run their sides together
    segs = [(min(a, c), min(b, d), max(a, c), max(b, d)) if min(abs(a - c), abs(b - d)) < .5 else (a, b, c, d) for a, b, c, d in prim.segments]
    segs += _in_line(prim.marks, segs)
    rects, used = find_rectangles(segs, prim.words)
    segs = merge_collinear([s for i, s in enumerate(segs) if i not in used])
    more, used = find_rectangles(segs, prim.words)
    rects += more
    segs = [s for i, s in enumerate(segs) if i not in used]
    polys, used = find_polygons(segs)
    segs = [s for i, s in enumerate(segs) if i not in used]

    # --- blocks -----------------------------------------------------------
    blocks = []
    heads, pads = [], set(prim.pads)
    for poly in prim.shapes + rects + polys:
        b = bbox(poly)
        bus = block_arrow(poly)
        if bus:                                            # a hollow block arrow is a wire, not a block
            a, tip, both = bus
            k = 0 if abs(a[0] - tip[0]) > abs(a[1] - tip[1]) else 1
            q = [min(a[0], tip[0]), min(a[1], tip[1]), max(a[0], tip[0]), max(a[1], tip[1])]
            q[1 - k] = q[3 - k] = (q[1 - k] + q[3 - k]) / 2
            q[k], q[k + 2] = q[k] - 2, q[k + 2] + 2        # it is often drawn a little short of the blocks
            segs.append(tuple(q))
            buses.append((*q, min(b[2] - b[0], b[3] - b[1]) / 2))
            for p, q in ((tip, a), (a, tip))[:1 + both]:
                L = math.dist(p, q)
                x, y = p[0] + (q[0] - p[0]) * 4 / L, p[1] + (q[1] - p[1]) * 4 / L
                heads.append((x - 2, y - 2, x + 2, y + 2))
            continue
        if b[2] - b[0] > .9 * W and b[3] - b[1] > .9 * H:
            continue
        if any(max(abs(u - v) for u, v in zip(b, o["bbox"])) < 2 for o in blocks):
            continue
        blocks.append({"bbox": b, "edges": _edges(poly), "poly": poly})
    blocks = _front([b for b in blocks if not _peeks_out(b, blocks)], prim.words)
    # an outline drawn as two lines is one block
    blocks = [b for b in blocks if not any(all(0 < d <= 7 for d in (b["bbox"][0] - o["bbox"][0], b["bbox"][1] - o["bbox"][1],
                                                                    o["bbox"][2] - b["bbox"][2], o["bbox"][3] - b["bbox"][3])) for o in blocks)]
    blocks.sort(key=lambda b: (round(b["bbox"][1]), b["bbox"][0]))
    for i, b in enumerate(blocks):
        b["id"] = f"B{i + 1}"
    for b in blocks:
        x0, y0, x1, y1 = b["bbox"]
        outer = [o for o in blocks if o is not b and _area(o["bbox"]) > _area(b["bbox"]) and
                 _inside(o["bbox"], x0, y0, 1) and _inside(o["bbox"], x1, y1, 1)]
        b["parent"] = min(outer, key=lambda o: _area(o["bbox"]))["id"] if outer else None
    parents = {b["parent"] for b in blocks}
    for b in blocks:
        b["kind"] = "container" if b["id"] in parents else _kind(b["poly"])
    _bubbles(blocks, prim)
    parts, segs = cells.divide(blocks, segs, prim.words, [*prim.blobs, *prim.tips, *heads])
    for box, edges, i in parts:
        blocks[i]["kind"], blocks[i]["divided"] = "container", True
        blocks.append({"bbox": box, "edges": edges, "poly": [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])],
                       "id": f"B{len(blocks) + 1}", "parent": blocks[i]["id"], "kind": "block", "part": True})

    # the soft edge of a drop shadow can look like a line beside the block
    def shadow(s):
        for b in blocks:
            x0, y0, x1, y1 = b["bbox"]
            if abs(s[1] - s[3]) < 1 and .8 < s[1] - y1 < 7 and abs(s[0] - x0) < 14 and abs(s[2] - x1) < 9:
                return True
            if abs(s[0] - s[2]) < 1 and .8 < s[0] - x1 < 7 and abs(s[1] - y0) < 14 and abs(s[3] - y1) < 9:
                return True
        return False
    segs = [s for s in segs if not shadow(s)]

    segs, rows = _dashes(_ends_at_edge(_bent_dashes(segs), blocks), blocks)
    # a frame in dashes: it holds blocks, and wires go through it
    more, used = find_rectangles(segs, prim.words, 4.0)
    for r in more:
        b = bbox(r)
        if all(tuple(segs[i]) in rows for i in used if _inside(b, *segs[i][:2], 5) and _inside(b, *segs[i][2:], 5)) and \
                not any(max(abs(u - v) for u, v in zip(b, o["bbox"])) < 5 for o in blocks):
            held = [o for o in blocks if _inside(b, *o["bbox"][:2], 1) and _inside(b, *o["bbox"][2:], 1)]
            new = {"bbox": b, "edges": _edges(r), "poly": r, "id": f"B{len(blocks) + 1}", "kind": "container" if held else "block",
                   "parent": min((o for o in blocks if _area(o["bbox"]) > _area(b) and _inside(o["bbox"], *b[:2], 1) and _inside(o["bbox"], *b[2:], 1)),
                                 key=lambda o: _area(o["bbox"]), default={"id": None})["id"]}
            for o in held:
                if o["parent"] == new["parent"]:
                    o["parent"] = new["id"]
            blocks.append(new)
    segs = [s for i, s in enumerate(segs) if i not in used or s not in rows]
    # the outline of a block, drawn or read a second time, is no wire
    along = lambda s, b: max(_dist(*q, b["edges"]).min() for q in (s[:2], s[2:], ((s[0] + s[2]) / 2, (s[1] + s[3]) / 2)))
    segs = [s for s in segs if not is_axis(s, .5) or not any(
        _inside(b["bbox"], *s[:2], 2) and _inside(b["bbox"], *s[2:], 2) and along(s, b) < 2.2 for b in blocks)]
    segs, slashes = find_slashes(segs)

    # --- open arrowheads: short slanted strokes at a wire end ---------------
    blobs = [tuple(b) for b in prim.blobs] + heads
    slanted = [s for s in segs if min(abs(s[0] - s[2]), abs(s[1] - s[3])) > 1 and math.dist(s[:2], s[2:]) < 14]
    if slanted:
        rest = [s for s in segs if s not in set(slanted)]
        ends = np.array([e for s in rest for e in (s[:2], s[2:])]) if rest else np.zeros((0, 2))
        R = np.array(rest, float).reshape(-1, 4)
        keep = []
        for s in slanted:
            near = [e for e in (s[:2], s[2:]) if len(ends) and np.hypot(*(ends - e).T).min() < 1.5]
            tip = near[0] if len(near) == 1 else None      # with a wire at both ends it is a cut corner
            if tip and _dist(*(s[2:] if tip == s[:2] else s[:2]), R).min() < .3:
                tip = None                                 # a branch between two wires
            if tip and not any(o is not s and any(math.dist(e, q) < 1.5 for q in (o[:2], o[2:])) for o in slanted
                               for e in (s[:2], s[2:]) if math.dist(e, tip) > 1.5):
                blobs.append((tip[0] - 1, tip[1] - 1, tip[0] + 1, tip[1] + 1))
            else:
                keep.append(s)
        segs = rest + keep

    # --- nets ---------------------------------------------------------------
    S = np.array(segs, float).reshape(-1, 4)
    bars = _bars(S, prim.words, np.concatenate([b["edges"] for b in blocks]) if blocks else np.zeros((0, 4)), blobs) if len(S) < 5000 else {}
    pinned = [q for v in bars.values() for q in v]
    segs = [s for i, s in enumerate(segs) if i not in bars]
    n = len(segs)
    S = np.array(segs, float).reshape(-1, 4)

    def hollow(i):
        """Half the width of the hollow arrow whose middle line this is, or 0."""
        s, k = S[i], 0 if abs(S[i, 1] - S[i, 3]) < 1 else 1
        return next((q[4] for q in buses if abs(q[1 - k] - s[1 - k]) < 1 and abs(q[3 - k] - s[3 - k]) < 1 and min(q[k + 2], s[k + 2]) - max(q[k], s[k]) > 2), 0)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        parent[find(int(a))] = find(int(b))

    free = []
    for i in range(n):
        for e in (0, 1):
            x, y = S[i, 2 * e:2 * e + 2]
            hit = np.nonzero(_dist(x, y, S) <= TOUCH)[0]
            hit = hit[hit != i]
            u = S[i, 2 * e:2 * e + 2] - S[i, 2 - 2 * e:4 - 2 * e]
            hit = np.array([j for j in hit if not _passes(S, i, j, x, y, u / max(np.hypot(*u), 1e-9))], int)
            for j in hit:
                union(i, j)
            free.append({"seg": i, "end": e, "x": x, "y": y, "u": u / max(np.hypot(*u), 1e-9), "open": not len(hit)})

    # the end of a thick wire sticks out a little past the wire it meets at a corner
    for f in free:
        if f["open"]:
            L = math.dist(S[f["seg"], :2], S[f["seg"], 2:])
            for g in free:
                if g["seg"] != f["seg"] and abs(g["x"] - f["x"]) <= 3.5 and abs(g["y"] - f["y"]) <= 3.5 and L > 8 and \
                        _dist(g["x"], g["y"], S[f["seg"]:f["seg"] + 1])[0] <= TOUCH:
                    f["open"] = False
                    break

    # wire end -> block edge (looking through an arrowhead if there is one)
    EB = np.concatenate([b["edges"] for b in blocks]) if blocks else np.zeros((0, 4))
    owner = [i for i, b in enumerate(blocks) for _ in b["edges"]]
    arrow_blobs = set()
    dots = len(blobs)
    blobs = blobs + [tuple(t) for t in prim.tips]
    BL = np.array(blobs, float).reshape(-1, 4)
    for f in free:
        f["block"], f["arrow"] = None, False
        x, y, u = f["x"], f["y"], f["u"]
        near = _arrowheads(f, BL, S)
        # a slanted wire may stop a little short, and an arrowhead covers the last few points
        reach = 0 if not f["open"] else 14 if near else 5 if min(abs(u)) > .05 else 0
        steps = np.arange(0, reach + 1, 1.0)
        if reach and near:                                 # first where the arrowhead has its tip
            far = max(max((c[0] - x) * u[0] + (c[1] - y) * u[1] for c in ((BL[k, i], BL[k, j]) for i in (0, 2) for j in (1, 3))) for k in near)
            steps = sorted(steps, key=lambda t: abs(t - min(far, reach)))
        tries = [(x + u[0] * t, y + u[1] * t) for t in steps]
        if not len(EB):
            continue
        for tx, ty in tries:
            d = _dist(tx, ty, EB)
            m = d.min()
            if m <= ATTACH:
                # a small mark right on the edge is only the wire meeting the outline; an arrowhead's body sits behind its tip
                near = [k for k in near if k < dots or
                        _dist((BL[k, 0] + BL[k, 2]) / 2, (BL[k, 1] + BL[k, 3]) / 2, EB).min() > 2.2]
                f["x"], f["y"] = tx, ty
                cand = {owner[j] for j in np.nonzero(d <= m + .3)[0]}
                f["block"] = min(cand, key=lambda i: _area(blocks[i]["bbox"]))
                b = blocks[f["block"]]
                if b.get("part") and any(o.get("part") and o["parent"] == b["parent"] and o is not b and _dist(tx, ty, o["edges"]).min() < m + 1.5 for o in blocks):
                    f["block"] = next(i for i, o in enumerate(blocks) if o["id"] == b["parent"])
                if len(near):
                    f["arrow"] = any(k >= dots or blobs[k] not in pads for k in near)
                    arrow_blobs |= set(int(q) for q in near)
                break
        if f["block"] is None and f["open"] and near:      # arrow pointing at a name or off the page
            f["arrow"] = True
            arrow_blobs |= {k for k in near if k < dots}

    # dots connect everything that passes through them; bare crossings do not connect
    for k, b in enumerate(blobs):
        if k >= dots or k in arrow_blobs or not n:
            continue
        r = max(b[2] - b[0], b[3] - b[1]) / 2
        hit = np.nonzero(_dist((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, S) <= max(r * .8, TOUCH))[0]
        for j in hit[1:]:
            union(hit[0], j)
        if len(hit) > 1:
            for f in free:
                if f["open"] and _inside(b, f["x"], f["y"], 1):
                    f["open"] = False

    # nothing may vanish quietly: an arrowhead that no wire reaches means a wire was not read
    for k in range(dots):
        cx, cy = (BL[k, 0] + BL[k, 2]) / 2, (BL[k, 1] + BL[k, 3]) / 2
        if k not in arrow_blobs and (not n or _dist(cx, cy, S).min() > 3):
            issues.append({"type": "arrow_without_wire", "x": cx, "y": cy, "detail": "an arrowhead or dot here belongs to no wire that was read"})

    # --- text ---------------------------------------------------------------
    texts = phrases([w for w in prim.words if w[5] != GUESS or any(
        b["kind"] == "mux" and _inside(b["bbox"], (w[0] + w[2]) / 2, (w[1] + w[3]) / 2) for b in blocks)], EB)
    for b in blocks:
        b["texts"], b["pins"] = [], []
    loose = []
    for t in texts:
        cx, cy = (t[0] + t[2]) / 2, (t[1] + t[3]) / 2
        cont = [i for i, b in enumerate(blocks) if _inside(b["bbox"], cx, cy)]
        home = min(cont, key=lambda i: _area(blocks[i]["bbox"])) if cont else None
        if home is not None and blocks[home]["kind"] != "container":
            blocks[home]["texts"].append(t)
        else:
            loose.append((t, home))

    # small boxes at the edge of a block, with a letter or a short name in them, are its ports
    port = cells.ports(blocks, [b["texts"] for b in blocks], [_size(b["texts"][0]) if b["texts"] else 0 for b in blocks])
    for i, j in port.items():
        blocks[i]["kind"], blocks[i]["parent"] = "port", blocks[j]["id"]
        blocks[j]["ports"] = blocks[j].get("ports", []) + [i]
        blocks[j]["pins"].append(blocks[i]["texts"][0])
        if blocks[j]["kind"] == "container" and not any(o["parent"] == blocks[j]["id"] and o["kind"] != "port" for o in blocks):
            blocks[j]["only_ports"] = True                 # apart from its ports it is a block like any other
    for f in free:
        if f["block"] in port:
            t = blocks[f["block"]]["texts"][0]
            f["box"], f["pin"], f["pin_sure"], f["block"] = f["block"], t[4], t[5] == 1, port[f["block"]]
        elif f["block"] is not None:                       # it ends at the outline of the block, just in front of the box
            for i in blocks[f["block"]].get("ports", []):
                if _inside(blocks[i]["bbox"], f["x"], f["y"], 3):
                    t = blocks[i]["texts"][0]
                    f["box"], f["pin"], f["pin_sure"] = i, t[4], t[5] == 1
                    break

    # bus widths: each slash takes the nearest number, and each number belongs to one slash
    near = []
    for i, (x, y) in enumerate(slashes):
        for t, _ in loose:
            if re.fullmatch(WIDTH, t[4]):
                gap = math.hypot(max(t[0] - x, x - t[2], 0), max(t[1] - y, y - t[3], 0))
                if gap <= 14:
                    near.append((gap, i, t))
    widths = {}
    for _, i, t in sorted(near, key=lambda q: q[:2]):
        if i not in widths and not any(t is o for o in widths.values()):
            widths[i] = t
    loose = [(t, h) for t, h in loose if not any(t is o for o in widths.values())]

    aims = [f for f in free if "box" not in f and (f["open"] or f["block"] is not None)]
    loose = T.stacked(loose, S, EB, aims)
    captions = [t for t, _ in loose if re.match(CAPTION, t[4], re.I)]
    loose = [(t, h) for t, h in loose if not any(t is c for c in captions)]
    for b in blocks:                                       # a name on several lines inside a block, but not a column of port names
        if b["kind"] not in ("container", "port", "offpage") and len(b["texts"]) > 1:
            only = T.stacked([(t, None) for t in b["texts"]], S, EB, [])
            if len(only) == 1:                             # all there is in the block, set as one text
                b["texts"] = [only[0][0]]
                continue
            lines = [t for t, _ in T.stacked([(t, None) for t in b["texts"]], S, EB, aims)]
            x0, y0, x1, y1 = b["bbox"]
            whole = [t for t in lines if t in b["texts"] or abs(t[0] + t[2] - x0 - x1) < .3 * (x1 - x0) + 4 and abs(t[1] + t[3] - y0 - y1) < .3 * (y1 - y0) + 4]
            if len(whole) == len(lines):
                b["texts"] = lines
    # an arrow that leaves its subsystem and points at a name outside, but is drawn only up to the frame
    for f in free:
        b = blocks[f["block"]] if f["block"] is not None else None
        if b and b["kind"] == "container" and "box" not in f and not b.get("divided") and \
                not _inside(b["bbox"], f["x"] + 4 * f["u"][0], f["y"] + 4 * f["u"][1]) and \
                any(h != f["block"] and points_at(f, t, 30 if f["arrow"] else 12) is not None and
                    not _inside(b["bbox"], (t[0] + t[2]) / 2, (t[1] + t[3]) / 2) for t, h in loose):
            f["block"], f["open"] = None, True
    # a wire that begins at such a line belongs to the name on the other side of it, and to the block that name stands at
    for f in free:
        if f["block"] is None and f["open"] and any(math.dist((f["x"], f["y"]), q) < 1 for q in pinned):
            near = [(points_at(f, t, 24), t, i) for i, b in enumerate(blocks) if b["kind"] not in ("container", "port") for t in b["texts"]] + \
                   [(points_at(f, t, 24), t, None) for t, _ in loose]
            near = [q for q in near if q[0] is not None]
            if near:
                _, t, i = min(near, key=lambda q: q[0])
                if i is None:
                    i = next((j for j, b in enumerate(blocks) if b["kind"] not in ("container", "port") and
                              min(t[2], b["bbox"][2]) - max(t[0], b["bbox"][0]) > 0 and min(t[3], b["bbox"][3]) - max(t[1], b["bbox"][1]) > 0), None)
                if i is not None:
                    f["block"], f["open"], f["pin"], f["pin_sure"], f["box"] = i, False, t[4], t[5] == 1, i
                    blocks[i]["pins"].append(t)
                    if t not in blocks[i]["texts"]:
                        blocks[i]["texts"].append(t)
                        loose = [(q, h) for q, h in loose if q is not t]
    open_ends = [f for f in free if f["block"] is None and f["open"]]
    # several wires that each point at one word of a line: every word is a name
    for way in {tuple(np.round(f["u"])) for f in open_ends if max(abs(f["u"])) > .99}:
        for k, (t, h) in enumerate(list(loose)):
            aim = [f for f in open_ends if tuple(np.round(f["u"])) == way and points_at(f, t) is not None]
            if len(aim) > 1 and len(aim) == len(t[8]):
                apart = T.split(t, sorted(f["xy"[0 if way[0] == 0 else 1]] for f in aim), 0 if way[0] == 0 else 1)
                if apart:
                    loose.remove((t, h))
                    loose += [(q, h) for q in apart]
    # an arrowhead on another wire: it joins it there
    for f in open_ends:
        if f["arrow"] and n:
            for t in np.arange(0, 10, 1.0):
                d = _dist(f["x"] + f["u"][0] * t, f["y"] + f["u"][1] * t, S)
                d[[i for i in range(n) if find(i) == find(f["seg"])]] = 99
                j = int(d.argmin())
                v = S[j, 2:] - S[j, :2]
                if d[j] <= TOUCH:
                    if abs(np.dot(v / max(np.hypot(*v), 1e-9), f["u"])) < .3 and not hollow(j):
                        union(f["seg"], j)
                        f["open"] = False
                        free[2 * f["seg"] + 1 - f["end"]]["feeds"] = True
                    break
    open_ends = [f for f in open_ends if f["open"]]

    # a name written in a gap of its own wire
    gap_of = {}
    for a in open_ends:
        for b in open_ends:
            if a["seg"] >= b["seg"] or not (a["open"] and b["open"]) or find(a["seg"]) == find(b["seg"]) or a["block"] or b["block"]:
                continue
            k = 0 if abs(a["u"][0]) > .99 else 1 if abs(a["u"][1]) > .99 else None
            if k is None or np.dot(a["u"], b["u"]) > -.98 or abs(a["xy"[1 - k]] - b["xy"[1 - k]]) > 1.5:
                continue
            lo, hi = sorted((a["xy"[k]], b["xy"[k]]))
            if (b["xy"[k]] - a["xy"[k]]) * a["u"][k] <= 0 or not 6 < hi - lo < 200:
                continue
            c = (a["xy"[1 - k]] + b["xy"[1 - k]]) / 2
            inside = [t for t, _ in loose if t[k] >= lo - 2 and t[k + 2] <= hi + 2 and t[1 - k] < c < t[3 - k] and
                      (t[5] == 1 and not (len(t) > 9 and t[9]) or len(re.findall(r"\w", t[4])) > 1)]       # in a picture, one sign may be a piece of a wire
            if inside and sum(t[k + 2] - t[k] for t in inside) > .6 * (hi - lo) and hi - lo - sum(t[k + 2] - t[k] for t in inside) < 24:
                union(a["seg"], b["seg"])
                gap_of.update((id(t), a["seg"]) for t in inside)
                a["open"] = b["open"] = False

    # bridge small breaks between two open ends that face each other
    breaks = []
    for a in open_ends:
        for b in open_ends:
            if a["seg"] >= b["seg"] or not (a["open"] and b["open"]) or find(a["seg"]) == find(b["seg"]):
                continue
            d = np.array([b["x"] - a["x"], b["y"] - a["y"]])
            g = np.hypot(*d)
            if g <= 12 and np.dot(a["u"], b["u"]) < -.98 and (g < 1 or np.dot(d / g, a["u"]) > .98):
                union(a["seg"], b["seg"])
                a["open"] = b["open"] = False
                mid = _dist((a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2, S)
                if mid.min() <= max(g / 2 - .5, TOUCH) and mid.min() < g / 2 - .5:
                    continue                               # another wire passes through the gap: a drawn jump-over
                breaks.append((0 if abs(a["u"][0]) > .99 else 1 if abs(a["u"][1]) > .99 else 2, a, b, g))
    # several even breaks in a row are the dashes of a dashed line, and no reason to doubt it
    dashed = {i for i, s in enumerate(segs) if s in rows}
    for way, a, b, g in breaks:
        row = [q for q in breaks if q[0] == way < 2 and abs(q[1]["xy"[1 - way]] - a["xy"[1 - way]]) < 1.5 and find(q[1]["seg"]) == find(a["seg"]) and
               abs(q[3] - g) < .5 * g + 1]
        if len(row) >= 2:
            dashed |= {a["seg"], b["seg"]}
        else:
            issues.append({"type": "gap_bridged", "x": a["x"], "y": a["y"], "seg": a["seg"], "detail": "a small break in a line was joined"})
    # two open ends that would meet at a corner, and the end of a dashed line that would meet another wire
    for a in open_ends:
        if not a["open"] or max(abs(a["u"])) < .99 or a["arrow"]:
            continue
        best = None
        for b in open_ends:
            if b is not a and b["open"] and not b["arrow"] and abs(np.dot(a["u"], b["u"])) < .1 and max(abs(b["u"])) > .99 and find(a["seg"]) != find(b["seg"]):
                x, y = (b["x"], a["y"]) if abs(a["u"][0]) > .5 else (a["x"], b["y"])
                ta, tb = np.dot((x - a["x"], y - a["y"]), a["u"]), np.dot((x - b["x"], y - b["y"]), b["u"])
                far = 12 if {a["seg"], b["seg"]} & dashed else 4
                if -1 <= ta <= far and -1 <= tb <= far and (best is None or ta + tb < best[0]):
                    best = ta + tb, b
        if best:
            b = best[1]
            union(a["seg"], b["seg"])
            a["open"] = b["open"] = False
            if best[0] > 5 and not {a["seg"], b["seg"]} & dashed:
                issues.append({"type": "gap_bridged", "x": a["x"], "y": a["y"], "seg": a["seg"], "detail": "an open corner was closed"})
        elif a["seg"] in dashed:
            for t in np.arange(1, 13):
                d = _dist(a["x"] + a["u"][0] * t, a["y"] + a["u"][1] * t, S)
                d[[i for i in range(n) if find(i) == find(a["seg"])]] = 99
                if d.min() <= TOUCH:
                    union(a["seg"], int(d.argmin()))
                    a["open"] = False
                    break
    # a wire that stops just short of the block it points at
    for f in open_ends:
        if f["open"] and not f["arrow"] and len(EB) and max(abs(f["u"])) > .99:
            for t in np.arange(0, 6.5, .5):
                d = _dist(f["x"] + f["u"][0] * t, f["y"] + f["u"][1] * t, EB)
                if d.min() <= TOUCH:
                    f["x"], f["y"] = f["x"] + f["u"][0] * t, f["y"] + f["u"][1] * t
                    f["block"], f["open"] = min((owner[j] for j in np.nonzero(d <= d.min() + .3)[0]), key=lambda i: _area(blocks[i]["bbox"])), False
                    issues.append({"type": "gap_bridged", "x": f["x"], "y": f["y"], "seg": f["seg"], "detail": "the wire stops just short of the block"})
                    break
    open_ends = [f for f in open_ends if f["open"]]

    for b in range(len(blocks)):
        if blocks[b]["kind"] == "mux":
            mux_roles(blocks[b], [f for f in free if f["block"] == b])
        elif blocks[b]["kind"] in gates.GATES:
            gates.sides(blocks[b], [f for f in free if f["block"] == b])

    inner = set()
    # port names: text just inside the block, in line with the wire that arrives there
    for f in sorted(free, key=lambda f: f.get("role") == "select"):       # a select must not take the 0 or 1 of an input
        if f["block"] is None:
            continue
        b = blocks[f["block"]]
        x0, y0, x1, y1 = b["bbox"]
        horiz = abs(f["u"][0]) > .7 if min(abs(f["u"])) < .05 else min(abs(f["x"] - x0), abs(f["x"] - x1)) < 4
        side = ("left" if abs(f["x"] - x0) < abs(f["x"] - x1) else "right") if horiz else \
            ("top" if abs(f["y"] - y0) < abs(f["y"] - y1) else "bottom")
        f["side"] = side
        inward = {"left": f["u"][0] > 0, "right": f["u"][0] < 0, "top": f["u"][1] > 0, "bottom": f["u"][1] < 0}[side]
        if b["kind"] in ("offpage", *gates.GATES) or not inward or "box" in f:
            continue
        own = [(t, None) for t in b["texts"]] if b["kind"] != "container" else \
              [(t, k) for k, (t, h) in enumerate(loose) if h == f["block"]]
        best = None
        if len(own) == 1 and (b["kind"] == "container" or b.get("part") or b["kind"] == "block" and own[0][0][2] - own[0][0][0] > .7 * (x1 - x0)):
            continue                                       # the only text, as wide as the block: its name
        for t, k in own:
            if k is None and len(t) > 8 and (t[2] - t[0] if _turned(t) else t[3] - t[1]) > 1.7 * _size(t):
                continue                                   # a text of several lines is no port name
            if b["kind"] == "mux" and (_turned(t) if horiz else t[2] - t[0] > .45 * (x1 - x0)):
                continue                                   # written across the wires: the name of the mux
            if b["kind"] == "mux" and len(t[4]) > 2 and abs(t[0] + t[2] - x0 - x1) < .2 * (x1 - x0) and abs(t[1] + t[3] - y0 - y1) < .5 * (y1 - y0):
                continue                                   # in its middle
            if f.get("role") == "select" and (t in b["pins"] or re.fullmatch(r"\d{1,2}", t[4])):
                continue                                   # that names a data input
            if horiz:
                past = _size(t) if _turned(t) else 1.5     # a name along the side of the block may be shorter than its wires reach
                level = t[1] - past <= f["y"] <= t[3] + past
                near_, far = (t[0] - f["x"], x1 - t[2]) if side == "left" else (f["x"] - t[2], t[0] - x0)
                off = abs((t[1] + t[3]) / 2 - f["y"])
            else:
                level = t[0] - 1.5 <= f["x"] <= t[2] + 1.5
                near_, far = (t[1] - f["y"], y1 - t[3]) if side == "top" else (f["y"] - t[3], t[1] - y0)
                off = abs((t[0] + t[2]) / 2 - f["x"])
            # text midway between two edges is the block's name, unless it hugs this edge
            if level and -3 <= near_ < (18 if b["kind"] == "mux" else 14) and (far > 2 * near_ + 6 or b["kind"] == "mux") and (best is None or near_ + 2 * off < best[0]):
                best = (near_ + 2 * off, t, k)
        if best:
            f["pin"], f["pin_sure"] = best[1][4], best[1][5] == 1
            if best[1] not in b["pins"]:
                b["pins"].append(best[1])
            if best[2] is not None:
                inner.add(best[2])

    # numbers of the inputs of a mux that could not be read in a picture follow from the ones that could
    for i, b in enumerate(blocks):
        ins = [f for f in free if f["block"] == i and f.get("role") == "input"] if b["kind"] == "mux" and any(len(t) > 9 and t[9] for t in b["pins"]) else []
        k = 1 if len({round(f["x"]) for f in ins}) <= len({round(f["y"]) for f in ins}) else 0
        ins.sort(key=lambda f: f["xy"[k]])
        got = [(j, int(f["pin"])) for j, f in enumerate(ins) if re.fullmatch(r"\d", f.get("pin") or "")]
        if len(got) == len(ins) or not got or 2 * len(got) < len(ins) or any(f.get("pin") and j not in dict(got) for j, f in enumerate(ins)):
            continue
        for way in (1, -1):
            first = {v - way * j for j, v in got}
            if len(first) == 1 and min(first.copy().pop(), first.copy().pop() + way * (len(ins) - 1)) == 0:
                for j, f in enumerate(ins):
                    if not f.get("pin"):
                        f["pin"], f["pin_sure"] = str(min(first) + way * j), False
                break

    # names that stand in one column with other port names are port names too, also a little off their wires
    for b in blocks:
        if b["kind"] in ("container", "port", "offpage", "mux", *gates.GATES) or len(b["pins"]) < 3:
            continue
        for t in [t for t in b["texts"] if t not in b["pins"]]:
            k = next((k for k in (0, 2) if sum(abs(o[k] - t[k]) < 1.5 for o in b["pins"]) >= 3), None)
            if k is None:
                continue
            b["pins"].append(t)
            y, side = (t[1] + t[3]) / 2, "left" if k == 0 else "right"
            near = [f for f in free if f["block"] is not None and blocks[f["block"]] is b and f.get("side") == side and "pin" not in f and abs(f["y"] - y) < _size(t)]
            if near:
                f = min(near, key=lambda f: abs(f["y"] - y))
                f["pin"], f["pin_sure"] = t[4], t[5] == 1

    # a small or narrow block has its name written just above or below it
    taken = set(inner)
    above = lambda t, b: max(b["bbox"][1] - t[3], t[1] - b["bbox"][3])

    def titled(b):
        """The name just above or below a block whose own text is a function (/4, x2, ICG) and not a name."""
        near = [(above(t, b), k) for k, (t, _) in enumerate(loose) if k not in taken and not _turned(t) and -2 <= above(t, b) <= 8 and
                abs(t[0] + t[2] - b["bbox"][0] - b["bbox"][2]) < max(6, .35 * (b["bbox"][2] - b["bbox"][0])) and re.search("[A-Za-z][A-Za-z0-9]", t[4]) and not re.fullmatch(WIDTH, t[4]) and
                t[2] - t[0] < 2 * (b["bbox"][2] - b["bbox"][0]) + 28 and not (n and box_dist(t, S, _dist).min() < max(above(t, b), 2))]
        return min(near)[1] if near else None
    alike = {}
    for b in blocks:
        own = [t for t in b["texts"] if t not in b["pins"]]
        if b["kind"] not in ("container", "port", "offpage", "mux", "circle") and not b.get("part") and len(own) == 1 and len(b["texts"]) == 1:
            alike.setdefault(own[0][4], []).append((b, titled(b)))
    for text, group in alike.items():
        named = [(b, k) for b, k in group if k is not None]
        if named and (re.fullmatch(r"[^A-Za-z]+|[xX]\s*\d+|\d+\s*[xX]", text) or len(named) >= max(2, .8 * len(group)) and len({loose[k][0][4] for _, k in named}) == len(named)):
            for b, k in named:
                taken.add(k)
                b["inside"], b["texts"], b["outside"] = text, [loose[k][0]], loose[k][0]
    for b in blocks:
        if b["kind"] == "container" and any(h is not None and blocks[h] is b for _, h in loose):
            continue
        if b["kind"] in ("offpage", "port", "mux") or "outside" in b or any(t not in b["pins"] and not _hugs(t, b, b["texts"]) for t in b["texts"]):
            continue
        x0, y0, x1, y1 = b["bbox"]
        best = None
        for k, (t, _) in enumerate(loose):
            gap = max(y0 - t[3], t[1] - y1)
            if k in taken or _turned(t) or not -2 <= gap <= 14 or abs((t[0] + t[2] - x0 - x1) / 2) > max(5, .15 * (x1 - x0)) or \
                    t[2] - t[0] > x1 - x0 + 16 * _size(t):         # a paragraph
                continue
            if n and box_dist(t, S, _dist).min() < max(gap, 2):
                continue                                   # it names a wire
            if best is None or gap < best[0]:
                best = gap, k
        if best:
            taken.add(best[1])
            b["texts"].append(loose[best[1]][0])
            b["outside"] = loose[best[1]][0]
    # or anywhere along its upper or lower side, if no other block or wire is as near
    for b in blocks:
        if b["kind"] not in ("container", "block", *gates.GATES) or b.get("part") or b["texts"] or any(h is not None and blocks[h] is b for _, h in loose):
            continue
        x0, y0, x1, y1 = b["bbox"]
        near = []
        for k, (t, h) in enumerate(loose):
            gap = max(y0 - t[3], t[1] - y1)
            within = t[0] > x0 - 2 and t[2] < x1 + 2 or min(abs(t[0] - x0), abs(t[2] - x1)) < 4 and t[2] - t[0] < 2.2 * (x1 - x0)      # or flush with one of its corners
            if k in taken or _turned(t) or not -2 <= gap <= 11 or not within or re.fullmatch(WIDTH, t[4]):
                continue
            if n and box_dist(t, S, _dist).min() < gap + 3 or any(
                    o is not b and T.apart(t, o["bbox"]) < gap + 1 and not _inside(o["bbox"], *t[:2]) for o in blocks):
                continue
            near.append((gap, k))
        if len(near) == 1:
            taken.add(near[0][1])
            b["texts"].append(loose[near[0][1]][0])
            b["outside"] = loose[near[0][1]][0]

    for f in open_ends:
        best = None
        for k, (t, _) in enumerate(loose):
            if k in inner or (slashes and re.fullmatch(WIDTH, t[4])):
                continue
            cx, cy = (t[0] + t[2]) / 2, (t[1] + t[3]) / 2
            horiz = abs(f["u"][0]) > .7
            ahead = min((t[0] - f["x"]) * f["u"][0], (t[2] - f["x"]) * f["u"][0]) if horiz else \
                min((t[1] - f["y"]) * f["u"][1], (t[3] - f["y"]) * f["u"][1])
            side = (t[1] - 1 <= f["y"] <= t[3] + 1) if horiz else (t[0] - 1 <= f["x"] <= t[2] + 1)
            if side and -2 <= ahead <= (30 if f["arrow"] else 20) and (best is None or ahead < best[0]):
                best = (ahead, k)
        f["port"] = None
        if best:
            t = loose[best[1]][0]
            f["port"], f["sure"], f["text"] = t[4], t[5] == 1, t
            # text that runs across the end, some way off or to one side of it, may be a caption
            k = 1 if abs(f["u"][0]) > .7 else 0
            aside = abs((t[k] + t[k + 2]) / 2 - f["xy"[k]]) > .3 * (t[k + 2] - t[k])
            long = t[k + 2] - t[k] > 3 * (t[3 - k] - t[1 - k])
            f["weak"], f["far"] = long and aside and best[0] > 5, long and best[0] > 6
            if f["weak"]:
                f["sure"] = False
            taken.add(best[1])
        elif min(f["x"], f["y"], W - f["x"], H - f["y"]) < 12:
            f["port"] = "(page edge)"
    # several wires that end in a row beside one text all belong to it, also those a little past its ends
    for f in open_ends:
        k = 0 if abs(f["u"][0]) > .7 else 1
        row = [o for o in open_ends if o["port"] and o["port"] != "(page edge)" and np.dot(o["u"], f["u"]) > .98 and
               abs(o["xy"[k]] - f["xy"[k]]) < 1.5 and abs(o["xy"[1 - k]] - f["xy"[1 - k]]) < 50]
        if not f["port"] and len({o["port"] for o in row}) == 1 and len(row) > 1:
            f["port"], f["sure"] = row[0]["port"], False
    used = [f["port"] for f in open_ends if f["port"]]
    for f in open_ends:                                    # what several wires point at is no caption
        f["far"] = f.get("far", False) and used.count(f["port"]) == 1

    # A name near a mux: what stands at the end of a wire is a signal (already taken above), the rest can be the mux's name.
    for b in blocks:
        if b["kind"] != "mux":
            continue
        digits = [t for t in b["texts"] if re.fullmatch(r"\d{1,2}", t[4]) and t not in b["pins"]]
        b["pins"] += digits                                # 0, 1, ... are its inputs even where no wire arrives
        if any(t not in b["pins"] and not _hugs(t, b, b["texts"]) for t in b["texts"]):
            continue
        x0, y0, x1, y1 = b["bbox"]
        best = None
        for k, (t, _) in enumerate(loose):
            if k in taken or _turned(t):
                continue
            named = bool(re.search(r"mux|\bmx", t[4], re.I))
            gap = math.hypot(max(x0 - t[2], t[0] - x1, 0), max(y0 - t[3], t[1] - y1, 0))
            across = min(x1, t[2]) - max(x0, t[0])         # above or below the mux, not beside its wires
            if gap > (20 if named else 14) or across <= 0 or max(y0 - t[3], t[1] - y1) < -(t[3] - t[1]) or \
                    abs(t[0] + t[2] - x0 - x1) / 2 > (x1 - x0) / 2 + 4 * _size(t):       # a caption of the whole figure is further off
                continue
            d = box_dist(t, S, _dist).min() if n else 99
            if not named and d < max(gap, 2):
                continue                                   # written along a wire: it names that wire
            rank = (not named, gap)
            if best is None or rank < best[0]:
                best = rank, k
        if best:
            taken.add(best[1])
            b["texts"].append(loose[best[1]][0])
            b["outside"] = loose[best[1]][0]

    # Several branches that all end in arrows need something to drive them. If just one wire with a source crosses
    # them, the crossing was meant as a connection even though no dot is drawn.
    sink = lambda f: f["arrow"] or f.get("role") in ("input", "select")
    joined = {}
    ends_of = {}
    for f in free:
        if f["block"] is not None or f["open"]:
            ends_of.setdefault(find(f["seg"]), []).append(f)
    for r, ends in list(ends_of.items()):
        if len(ends) < 2 or not all(f["arrow"] for f in ends) or any(np.dot(f["u"], ends[0]["u"]) < .9 for f in ends):
            continue
        mine = [i for i in range(n) if find(i) == find(r)]
        found = {}
        for i in mine:
            for j in range(n):
                q = find(j)
                if q != find(r) and q in ends_of and any(not sink(f) for f in ends_of[q]):
                    at = _cross(S[i], S[j])
                    if at:
                        found.setdefault(q, at)
        if len(found) == 1:
            q, at = next(iter(found.items()))
            union(r, q)
            joined[find(q)] = at

    comp = {}
    for i in range(n):
        comp.setdefault(find(i), []).append(i)
    nets, called = {r: {"segs": m, "labels": [], "blocks": [], "ports": [], "dangling": []} for r, m in comp.items()}, set()
    thick = np.array([hollow(i) for i in range(n)])
    for f in free:
        N = nets[find(f["seg"])]
        if f["block"] is not None:
            N["blocks"].append(f)
        elif f["open"]:
            N["ports" if f.get("port") else "dangling"].append(f)
    # a text with an arrow to a hollow bus arrow is the name of that bus
    for r in list(nets):
        N = nets[r]
        tip = [f for f in N["dangling"] + N["ports"] if f["arrow"]]
        if len(N["segs"]) == 1 and not N["blocks"] and len(tip) == 1 and len(N["ports"]) == 1 and not N["ports"][0]["arrow"]:
            f = tip[0]
            for step in range(12):                         # the line ends at the back of its arrowhead
                d = _dist(f["x"] + step * f["u"][0], f["y"] + step * f["u"][1], S)
                d[[i for i in range(n) if find(i) == r]] = 99
                j = int(d.argmin())
                if d[j] <= hollow(j) + 1:
                    break
            if hollow(j) and d[j] <= hollow(j) + 1:
                nets[find(j)]["labels"].append((0.0, N["ports"][0]["text"]))
                called.add(r)
    for r in called:
        del nets[r]

    roots = np.array([find(i) for i in range(n)])
    bus = {}
    for i, t in widths.items():
        bus.setdefault(int(roots[_dist(*slashes[i], S).argmin()]), []).append(t)
    notes, doubtful, remarks, second = captions, [], [], {}
    ends_of = S[:, :4].reshape(-1, 2) if n else []
    for k, (t, home) in enumerate(loose):
        if k in taken:
            continue
        if id(t) in gap_of:
            nets[roots[gap_of[id(t)]]]["labels"].append((0.0, t))
            continue
        if n:
            # nearest wire to the text box, sampled along its middle line and edges
            d = np.maximum(box_dist(t, S, _dist) - thick, 0)
            d[[i for i in range(n) if roots[i] in called]] = 99
            if home is not None:                           # what stands in a block does not name a wire outside
                q = blocks[home]["bbox"]
                d = np.where((np.maximum(S[:, 0], S[:, 2]) < q[0] + 1.6) | (np.minimum(S[:, 0], S[:, 2]) > q[2] - 1.6) |
                             (np.maximum(S[:, 1], S[:, 3]) < q[1] + 1.6) | (np.minimum(S[:, 1], S[:, 3]) > q[3] - 1.6), 99, d)
            if _belongs(t, blocks, d.min(), ends_of):
                remarks.append((t, home))
                continue
            # a name runs along its wire: one that crosses its reading direction has to be clearly closer
            flat = np.abs(S[:, 2] - S[:, 0]) > np.abs(S[:, 3] - S[:, 1])
            reads_up = t[3] - t[1] > 1.5 * (t[2] - t[0])
            D = S[:, 2:] - S[:, :2]
            along = (((t[0] + t[2]) / 2 - S[:, 0]) * D[:, 0] + ((t[1] + t[3]) / 2 - S[:, 1]) * D[:, 1]) / np.maximum((D ** 2).sum(1), 1e-9)
            lo, hi = np.where(flat, t[0], t[1]), np.where(flat, t[2], t[3])
            a, b = np.where(flat, S[:, 0], S[:, 1]), np.where(flat, S[:, 2], S[:, 3])
            beside = np.minimum(hi, np.maximum(a, b)) - np.maximum(lo, np.minimum(a, b)) > .6 * np.minimum(hi - lo, np.abs(b - a))
            d = d + 5.0 * (flat if reads_up else ~flat) + 6.0 * (((along < 0) | (along > 1)) & ~beside)
            if not reads_up:                               # between two wires, a name belongs to the one it stands on
                d = d + 1.5 * (flat & ((S[:, 1] + S[:, 3]) / 2 < (t[1] + t[3]) / 2))
            j = int(d.argmin())
            if d[j] <= LABEL and re.search(r"\w", t[4]):
                nets[roots[j]]["labels"].append((float(d[j]), t))
                other = np.where(roots == roots[j], 99, d)
                second[id(t)] = float(other.min()), int(roots[other.argmin()])
                close = {int(q) for q in roots[d < d[j] + 2.5]} - {int(roots[j])}
                doubtful.append((t, j, close))
                continue
        (blocks[home]["texts"] if home is not None and blocks[home]["kind"] != "port" else notes).append(t)
    for b in blocks:
        if b["kind"] == "container" and not b.get("outside"):
            own = [t for t in b["texts"] if t not in b["pins"]]
            own = own if any(re.search(r"\w", t[4]) for t in own) else own + [t for t, h in remarks if h is not None and blocks[h] is b]       # a title close above a block inside
            keep = _title(own, b, blocks)
            remarks = [(t, h) for t, h in remarks if t not in keep]
            b["texts"] += [t for t in keep if t not in b["texts"]]
            notes += [t for t in own if t not in keep and t in b["texts"]]
            b["texts"] = [t for t in b["texts"] if t in b["pins"] or t in keep]

    # a wire that leaves the drawing has its name written along it, and nothing at its end
    for N in nets.values():
        ends = N["dangling"] + N["ports"]
        if len(ends) == 1 and len(N["blocks"]) == 1 and N["labels"] and (
                N["dangling"] or ends[0].get("weak") or ends[0].get("far")):
            f = ends[0]
            N["dangling"], N["ports"] = [], []
            t = min(N["labels"], key=lambda q: q[0])[1]
            f["port"], f["sure"] = t[4], t[5] == 1 and (f["arrow"] or any(o["arrow"] for o in N["blocks"]))
            N["ports"].append(f)

    for t, j, close in doubtful:                           # the other wire is no candidate if it has a name of its own
        if any(not nets[q]["labels"] for q in close):
            issues.append({"type": "ambiguous_label", "x": t[0], "y": t[1], "seg": j, "detail": f"'{t[4]}' is about as close to another wire"})

    notes += [t for t, _ in remarks]
    # of two names on one wire, one belongs to the next wire if that has none and is nearly as close
    for N in list(nets.values()):
        names = [q for q in N["labels"] if not re.fullmatch(WIDTH, q[1][4])]
        while len(names) > 1:
            free_to_go = [(second[id(q[1])][0] - q[0], k, q) for k, q in enumerate(names) if id(q[1]) in second and
                          second[id(q[1])][0] < 1.6 * q[0] + 2 and not nets[second[id(q[1])][1]]["labels"]]
            if not free_to_go:
                break
            _, _, q = min(free_to_go)
            names.remove(q)
            N["labels"].remove(q)
            nets[second[id(q[1])][1]]["labels"].append((second[id(q[1])][0], q[1]))
            doubtful = [o for o in doubtful if o[0] is not q[1]]
    for b in blocks:
        # port names with no wire on them: they hug an edge while the name does not
        side = [t for t in b["texts"] if t not in b["pins"] and t is not b.get("outside") and _hugs(t, b, b["texts"])]
        if b["kind"] != "offpage" and len(side) + len(b["pins"]) >= 2 and \
                any(t not in side and t not in b["pins"] for t in b["texts"]):
            b["pins"] += side
        name = [t for t in T.in_order(b["texts"]) if t not in b["pins"] or b["kind"] == "port"]
        b["name"] = T.glue([t[4] for t in name])
        b["sure"] = all(t[5] == 1 for t in name)
    for b in blocks:
        if not b["name"] and b.get("divided"):             # known by the names of its parts
            own = [o for o in blocks if o["parent"] == b["id"] and o["kind"] != "port" and o["name"]]
            own.sort(key=lambda o: (round(o["bbox"][1] / 3), o["bbox"][0]))
            b["name"], b["sure"] = " + ".join(o["name"] for o in own[:4]), all(o["sure"] for o in own)
    for b in blocks:
        if not b["name"] and b["kind"] not in ("mux", "container", *gates.GATES):
            issues.append({"type": "unnamed_block", "x": b["bbox"][0], "y": b["bbox"][1], "block": b["id"], "detail": ""})
        for t in b["texts"]:
            if t[5] < 1:
                issues.append({"type": "uncertain_text", "x": t[0], "y": t[1], "block": b["id"], "detail": t[4]})

    # --- output ---------------------------------------------------------------
    out_nets, seg_net = [], {}
    for r in list(nets):                                   # clock notches and other marks drawn inside one block
        N, q = nets[r], S[nets[r]["segs"]]
        own = {f["block"] for f in N["blocks"]}
        size = max(q[:, [0, 2]].max() - q[:, [0, 2]].min(), q[:, [1, 3]].max() - q[:, [1, 3]].min())
        if len(own) == 1 and size < 16 and not N["ports"] and \
                all(_inside(blocks[next(iter(own))]["bbox"], *e, 1) for e in q.reshape(-1, 2)):
            for k in N["segs"]:
                seg_net[k] = None
            del nets[r]
            continue
        bare = not N["ports"] and not N["labels"] and not any(f["arrow"] for f in N["blocks"] + N["dangling"])
        straight = len(N["segs"]) == 1 or all(np.ptp(q[:, [k, k + 2]]) < 1 for k in (0, 1) if np.ptp(q[:, [1 - k, 3 - k]]) > 1)
        if bare and (
                # a line that ends nowhere on both sides and is dashed, or runs across several wires, divides the drawing
                not own and len(N["dangling"]) == 2 and straight and (any(i in dashed for i in N["segs"]) or len(q) == 1 and size > 30 and sum(
                    _cross(q[0], S[j]) is not None for j in range(n) if j not in N["segs"]) > 1) or
                # lines that lead round a corner of a block and back to it are the copies behind it
                len(own) == 1 and len(N["segs"]) >= 2 and _behind(blocks[next(iter(own))], q) or
                # and a plain line from a block to itself says nothing
                len(own) == 1 and len(N["blocks"]) > 1 and not N["dangling"]):
            for k in N["segs"]:
                seg_net[k] = None
            del nets[r]
            continue
        uniq = []                                          # the same wire end drawn twice counts once
        for f in sorted(N["blocks"], key=lambda f: not f["arrow"]):
            if not any(f["block"] == o["block"] and math.hypot(f["x"] - o["x"], f["y"] - o["y"]) < 6 for o in uniq):
                uniq.append(f)
        front = lambda f: _dist(f["x"], f["y"], _edges(blocks[f["block"]]["poly"])).min() < 4
        N["blocks"] = [f for f in uniq if front(f) or not any(o is not f and o["block"] == f["block"] and front(o) for o in uniq)]
        if len(N["blocks"]) + len(N["ports"]) > 1:         # a bar with an arrowhead at both ends just goes on
            heads_ = [f for f in N["dangling"] if f["arrow"]]
            N["dangling"] = [f for f in N["dangling"] if not (f["arrow"] and any(o is not f and np.dot(o["u"], f["u"]) < -.99 and
                                                                                 abs((o["x"] - f["x"]) * f["u"][1] - (o["y"] - f["y"]) * f["u"][0]) < 1 for o in heads_))]
    order = sorted(nets, key=lambda r: (round(S[nets[r]["segs"], 1].min()), S[nets[r]["segs"], 0].min()))
    for k, r in enumerate(order):
        N, nid = nets[r], f"N{k + 1}"
        for s in N["segs"]:
            seg_net[s] = nid
        review = bool(N["dangling"])
        if r in joined:
            review = True
            issues.append({"type": "crossing_joined", "x": joined[r][0], "y": joined[r][1], "net": nid,
                           "detail": "crossing without a dot taken as a connection, because the branches have no other source"})
        for f in N["dangling"]:
            issues.append({"type": "dangling_wire", "x": f["x"], "y": f["y"], "net": nid,
                           "detail": "wire end touches no block, junction, label or page edge"})
        terms = []
        for f in N["blocks"]:
            b = blocks[f["block"]]
            at = [round(float(f["x"]), 1), round(float(f["y"]), 1)]
            if b["kind"] == "offpage":
                terms.append({"port": b["name"], "offpage": True, "flag": b["id"], "arrow": f["arrow"], "sure": b["sure"], "at": at})
            else:
                terms.append({"block": b["id"], "name": b["name"], "pin": f.get("pin"), "side": f["side"], "arrow": f["arrow"], "role": f.get("role"), "feeds": f.get("feeds", False),
                              "sure": b["sure"] and f.get("pin_sure", True), "at": at,
                              **({"box": blocks[f["box"]]["id"]} if "box" in f else {})})
        for f in N["ports"]:
            terms.append({"port": f["port"], "feeds": f.get("feeds", False), "offpage": bool(re.search(SHEET, f["port"], re.I)) or f["port"] == "(page edge)",
                          "arrow": f["arrow"], "sure": f.get("sure", True), "shared": used.count(f["port"]) > 1,
                          "at": [round(float(f["x"]), 1), round(float(f["y"]), 1)]})
        labels = [t for _, t in sorted(N["labels"], key=lambda q: q[0])]
        found = sorted({t[4].strip(" /"): t for t in bus.get(r, [])}.items())
        width = "/".join(w for w, _ in found) or next((t[4].strip(" /") for t in labels if re.fullmatch(WIDTH, t[4])), None)
        if len(found) > 1:
            review = True
            issues.append({"type": "two_widths", "x": found[0][1][0], "y": found[0][1][1], "net": nid, "detail": f"widths {width} on one wire"})
        if any(t[5] < 1 for _, t in found):
            review = True
            issues.append({"type": "uncertain_text", "x": found[0][1][0], "y": found[0][1][1], "net": nid, "detail": f"width {width}"})
        labels = [t for t in labels if not re.fullmatch(WIDTH, t[4])]
        for t in labels:
            if t[5] < 1:
                issues.append({"type": "uncertain_text", "x": t[0], "y": t[1], "net": nid, "detail": t[4]})
        if len(terms) < 2 and not N["dangling"]:
            review = True
            issues.append({"type": "single_ended_net", "x": float(S[N["segs"][0], 0]), "y": float(S[N["segs"][0], 1]),
                           "net": nid, "detail": "net has fewer than two terminals"})
        read = [T.bits(t[4]) for t in labels]              # "32 Bit AXI" gives a width and a name
        width = width or next((w for _, w in read if w), None)
        read = [name for name, _ in read if name]
        out_nets.append({"id": nid, "label": read[0] if read else None, "width": width, "other_labels": read[1:], "terminals": terms,
                         "label_sure": not labels or labels[0][5] == 1, "status": "review" if review else "ok",
                         "segments": [[round(float(v), 1) for v in S[s]] for s in N["segs"]]})
    for i in issues:
        if "seg" in i:
            i["net"] = seg_net.get(i.pop("seg"))
        i["x"], i["y"] = round(float(i["x"]), 1), round(float(i["y"]), 1)
    by_id = {x["id"]: x for x in out_nets}
    for i in issues:
        if i["type"] in ("gap_bridged", "ambiguous_label") and i["net"]:
            by_id[i["net"]]["status"] = "review"
    # position of every connection along its side of the block, for ports with no printed name
    for b in blocks:
        for side in ("left", "right", "top", "bottom"):
            k = 1 if side in ("left", "right") else 0
            here = sorted((t for n_ in out_nets for t in n_["terminals"] if t.get("block") == b["id"] and t["side"] == side),
                          key=lambda t: t["at"][k])
            for i, t in enumerate(here):
                t["slot"] = f"{side} #{i + 1}"
        for role in ("input", "output", "select", "control"):
            here = sorted((t for n_ in out_nets for t in n_["terminals"] if t.get("block") == b["id"] and t["role"] == role),
                          key=lambda t: (t["at"][1], t["at"][0]) if abs(b.get("long", ((0, 0), (0, 1)))[0][0] - b.get("long", ((0, 0), (0, 1)))[1][0]) < 2 else t["at"])
            for i, t in enumerate(here):
                t["slot"] = role if len(here) == 1 else f"{role} #{i + 1}"
                if not t["pin"] and any(re.fullmatch(r"\d{1,2}", o["pin"] or "") for o in here):
                    t["sure"] = False                      # its neighbours are numbered, so its own number was not read
        # two ports with the same letter on one block are told apart by their place
        letters = [blocks[i]["texts"][0][4] for i in b.get("ports", [])]
        for n_ in out_nets:
            for t in n_["terminals"]:
                if t.get("block") == b["id"] and "box" in t and letters.count(t["pin"]) > 1:
                    t["pin"] = f"{t['pin']} ({t['slot']})"
    # an empty box without a name and without a wire says nothing (a logo, a frame, the box of a remark)
    busy = {t.get("block") for n_ in out_nets for t in n_["terminals"]} | {b["parent"] for b in blocks}
    empty = {b["id"] for b in blocks if not b["name"] and b["id"] not in busy}
    issues = [i for i in issues if i["type"] != "unnamed_block" or i["block"] not in empty]
    blocks = [b for b in blocks if b["id"] not in empty]
    return {"page_size_pt": [W, H],
            "blocks": [{k: b[k] for k in ("id", "name", "kind", "parent")} |
                       {"bbox": [round(float(v), 1) for v in b["bbox"]], "pins": sorted({t[4] for t in b["pins"]})} |
                       ({"inside": b["inside"]} if b.get("inside") else {}) |
                       ({"outline": [[round(float(x), 1), round(float(y), 1)] for x, y in b["poly"]]} if _uneven(b["poly"]) else {})
                       for b in blocks],
            "nets": out_nets, "issues": issues, "other_text": [t[4] for t in notes]}
