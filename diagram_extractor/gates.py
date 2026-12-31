"""Logic gates by their shape. No part of this looks at names or at one drawing program: an outline is turned so that its
output side is on the right, and then its left and right edges are compared with those of the standard symbols.
"""
import math
import numpy as np
from .model import bbox

GATES = ("and", "or", "xor", "buffer", "nand", "nor", "xnor", "not")
INVERSE = {"and": "nand", "or": "nor", "xor": "xnor", "buffer": "not"}
LEVELS = np.array([.04, .1, .2, .3, .4, .5, .6, .7, .8, .9, .96])
ROUND = .5 - np.sqrt(.25 - (LEVELS - .5) ** 2)             # how far a half circle of height 1 falls back at each level


def _profile(P):
    """Left and right edge of an outline at each level, as shares of its width and height."""
    (x0, y0), (x1, y1) = P.min(0), P.max(0)
    Q = (P - (x0, y0)) / (x1 - x0, y1 - y0)
    A, B = Q, np.roll(Q, -1, 0)
    left, right = [], []
    for t in LEVELS:
        hit = (np.minimum(A[:, 1], B[:, 1]) <= t) & (np.maximum(A[:, 1], B[:, 1]) >= t) & (np.abs(A[:, 1] - B[:, 1]) > 1e-9)
        if not hit.any():
            return None
        x = A[hit, 0] + (B[hit, 0] - A[hit, 0]) * (t - A[hit, 1]) / (B[hit, 1] - A[hit, 1])
        left.append(x.min())
        right.append(x.max())
    return np.array(left), np.array(right)


def classify(poly):
    """("and" | "or" | "buffer", direction of the output) if the outline is that of a gate, otherwise None."""
    P = np.array(poly, float)
    (x0, y0), (x1, y1) = P.min(0), P.max(0)
    w, h = x1 - x0, y1 - y0
    if min(w, h) < 6 or not .45 < w / h < 2.2:
        return None
    best = None
    for u, Q, a in (((1, 0), P, w / h), ((-1, 0), P * (-1, 1), w / h), ((0, 1), P[:, ::-1], h / w), ((0, -1), P[:, ::-1] * (-1, 1), h / w)):
        # a = length along the output direction / height across it
        q = _profile(Q)
        if q is None or not .55 < a < 2.2:
            continue
        left, right = q
        even = np.abs(right - right[::-1]).max() < .09 and np.abs(left - left[::-1]).max() < .07
        if not even or right[5] < .97 or (np.diff(right[:6]) < -.02).any():
            continue
        fall = (1 - right) * a                             # in units of the height
        flat, hollow = left.max() < .05, left[5] - left[0] > .05 and left[0] < .06 and (np.diff(left[:6]) > -.02).all()
        straight = np.abs(right - 2 * np.minimum(LEVELS, 1 - LEVELS)).max()       # how far from the two sides of a triangle
        if flat and straight < .06:
            cand = straight, "buffer"
        elif flat and straight > .1 and right[0] > .15:
            k = fall[0] / ROUND[0]                         # a half circle, or one that is pressed flat or drawn out a little
            err = np.abs(fall - k * ROUND).max()
            if not .55 < k < 2.6 or err > .07:
                continue
            cand = err, "and"
        elif hollow and .02 < fall[3] < .38 * fall[0] and .2 < fall[0] < .97 * a:
            cand = .01, "or"                               # the back bends in, the sides bend out and meet in a tip
        else:
            continue
        if best is None or cand < best[0]:
            best = cand, u
    return (best[0][1], best[1]) if best else None


def bent(pts):
    """Is this row of points a curve? Not if it is straight or just has corners."""
    if len(pts) < 4:
        return False
    a, b = pts[0], pts[-1]
    L = math.dist(a, b)
    if L < 3:
        return False
    off = max(abs((q[0] - a[0]) * (b[1] - a[1]) - (q[1] - a[1]) * (b[0] - a[0])) / L for q in pts)
    turns = []
    for p, q, r in zip(pts, pts[1:], pts[2:]):
        if math.dist(p, q) > .05 and math.dist(q, r) > .05:
            t = math.atan2(r[1] - q[1], r[0] - q[0]) - math.atan2(q[1] - p[1], q[0] - p[0])
            turns.append(abs((t + math.pi) % (2 * math.pi) - math.pi))
    return off > .04 * L and bool(turns) and max(turns) < .9 and sum(turns) > .25


def assemble(pieces, least=8, most=110, tol=1.6):
    """Outlines that were drawn in separate strokes, at least one of them a curve. `pieces` are rows of points.
    Returns [(outline, indices of the pieces)] and the indices of the curves that are left over."""
    curve = [i for i, p in enumerate(pieces) if bent(p)]
    if not curve or len(curve) > 3000:
        return [], curve
    ends = np.array([(*p[0], *p[-1]) for p in pieces], float).reshape(-1, 4)
    length = np.hypot(ends[:, 2] - ends[:, 0], ends[:, 3] - ends[:, 1])
    out, done = [], set()

    def nxt(i, e, path):
        x, y = ends[i, 2 * e:2 * e + 2]
        hit = []
        for k in (0, 1):
            d = np.hypot(ends[:, 2 * k] - x, ends[:, 2 * k + 1] - y)
            hit += [(float(d[j]), int(j), k) for j in np.nonzero(d <= tol)[0] if j != i and j not in path and j not in done and length[j] <= most]
        return sorted(hit)

    for i in curve:
        if i in done or length[i] > most:
            continue
        if math.dist(pieces[i][0], pieces[i][-1]) <= tol:
            continue
        queue, best, tried = [[(i, 0)]], None, 0
        while queue and best is None and tried < 600:
            path = queue.pop(0)
            j, came = path[-1]
            if len(path) > 1 and math.dist(ends[j, 2 * (1 - came):4 - 2 * came], ends[i, :2]) <= tol:
                best = path
                break
            if len(path) < 6:
                for _, m, k in nxt(j, 1 - came, [q[0] for q in path]):
                    queue.append(path + [(m, k)])
                    tried += 1
        if not best:
            continue
        pts = []
        for j, came in best:
            pts += pieces[j] if came == 0 else pieces[j][::-1]
        b = bbox(pts)
        if not (least <= min(b[2] - b[0], b[3] - b[1]) and max(b[2] - b[0], b[3] - b[1]) <= most):
            continue
        out.append((pts, [j for j, _ in best]))
        done |= {j for j, _ in best}
    return out, [i for i in curve if i not in done]


def behind(box, out, q):
    """Is this curve the second stroke that stands close behind the back of an OR and makes it an XOR?"""
    x0, y0, x1, y1 = bbox(q)
    a0, c0, a1, c1 = box
    across, own = (y1 - y0, c1 - c0) if out[0] else (x1 - x0, a1 - a0)
    gap = {(1, 0): a0 - x0, (-1, 0): x1 - a1, (0, 1): c0 - y0, (0, -1): y1 - c1}[tuple(out)]
    mid = abs((y0 + y1 - c0 - c1) if out[0] else (x0 + x1 - a0 - a1)) / 2
    return .7 * own < across < 1.35 * own and mid < .1 * own and .02 * own < gap < .4 * own


def sides(b, ends):
    """What each wire does at a gate: one leaves at the tip, the others go in. Not if an arrow says otherwise."""
    (ux, uy), (x0, y0, x1, y1) = b["out"], b["bbox"]
    for f in ends:
        along = ((f["x"] - (x0 + x1) / 2) * ux + (f["y"] - (y0 + y1) / 2) * uy) / ((x1 - x0) * abs(ux) + (y1 - y0) * abs(uy))
        side = abs((f["x"] - (x0 + x1) / 2) * uy - (f["y"] - (y0 + y1) / 2) * ux) / ((x1 - x0) * abs(uy) + (y1 - y0) * abs(ux))
        f["role"] = "output" if along > .3 and side < .3 else "input" if along < 0 else "control"
    if any(f["role"] == "output" and f["arrow"] for f in ends):
        for f in ends:
            f["role"] = None
