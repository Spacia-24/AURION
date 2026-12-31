"""Tables, register maps and rules, so that a page without a drawing does not produce connections.

A table is told from a drawing by its lines alone: they form a closed grid in which every line runs from side to side
or from one such line to another, and no arrowhead or dot touches it.
"""
import re
import numpy as np
from .model import bbox, merge_collinear
from .scale import EM


def _dist(x, y, S):
    """Distance of a point from each line."""
    d = S[:, 2:] - S[:, :2]
    t = np.clip(((x - S[:, 0]) * d[:, 0] + (y - S[:, 1]) * d[:, 1]) / np.maximum((d ** 2).sum(1), 1e-9), 0, 1)
    return np.hypot(S[:, 0] + t * d[:, 0] - x, S[:, 1] + t * d[:, 1] - y)


def _lines(prim):
    """All level (False) and upright (True) lines, box outlines included, as (position, start, end)."""
    segs = [s for s in prim.segments if min(abs(s[0] - s[2]), abs(s[1] - s[3])) < .5]
    for i, p in enumerate(prim.shapes):
        x0, y0, x1, y1 = bbox(p)
        if len(p) == 4 and all(min(abs(a[0] - b[0]), abs(a[1] - b[1])) < .5 for a, b in zip(p, p[1:] + p[:1])):
            segs += [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]
    out = []
    for x0, y0, x1, y1 in merge_collinear(segs, 1.0, 2.0):
        if abs(y1 - y0) < 1:
            out.append((False, y0, min(x0, x1), max(x0, x1)))
        elif abs(x1 - x0) < 1:
            out.append((True, x0, min(y0, y1), max(y0, y1)))
    return out


def _groups(lines, near=2.0):
    """Lines that touch each other."""
    n = len(lines)
    up = np.array([q[0] for q in lines], bool)
    A = np.array([q[1:] for q in lines], float).reshape(-1, 3)
    link = list(range(n))

    def find(i):
        while link[i] != i:
            link[i] = link[link[i]]
            i = link[i]
        return i
    for i in range(n):
        c, a, b = A[i]
        cross = (up != up[i]) & (A[:, 0] >= a - near) & (A[:, 0] <= b + near) & (A[:, 1] - near <= c) & (A[:, 2] + near >= c)
        for j in np.nonzero(cross)[0]:
            link[find(i)] = find(int(j))
    out = {}
    for i in range(n):
        out.setdefault(find(i), []).append(lines[i])
    return list(out.values())


def _apart(v):
    v = sorted(v)
    return [c for i, c in enumerate(v) if not i or c - v[i - 1] > 2]


def _filled(xs, ys, words):
    """The share of rows that have text in at least two columns, or one text over several."""
    rows = [{int(np.searchsorted(xs, (w[0] + w[2]) / 2)) for w in words if a < (w[1] + w[3]) / 2 < b and xs[0] < (w[0] + w[2]) / 2 < xs[-1]} for a, b in zip(ys, ys[1:])]
    return sum(len(r) >= 2 for r in rows) / max(len(rows), 1)


def _wired(x0, y0, x1, y1, prim):
    """Do lines from outside end at the edge of this area, more than one by chance?"""
    n = 0
    for s in prim.segments:
        for (x, y), (u, v) in ((s[:2], s[2:]), (s[2:], s[:2])):
            edge = min(abs(x - x0), abs(x - x1)) < 1.5 and y0 - 1 < y < y1 + 1 or min(abs(y - y0), abs(y - y1)) < 1.5 and x0 - 1 < x < x1 + 1
            n += bool(edge and not (x0 - 1.5 < u < x1 + 1.5 and y0 - 1.5 < v < y1 + 1.5))
    return n > 1


def _grid(group, prim):
    """(xs, ys) if these lines are a table."""
    H, V = [q for q in group if not q[0]], [q for q in group if q[0]]
    if len(H) < 2 or not V:
        return None
    x0, x1 = min(q[2] for q in H), max(q[3] for q in H)
    y0, y1 = min(q[1] for q in H), max(q[1] for q in H)
    if min(v[2] for v in V) < y0 - 2 or max(v[3] for v in V) > y1 + 2 or x1 - x0 < 3 * EM or y1 - y0 < EM:
        return None                                        # an upright line sticks out
    full_h = [q for q in H if q[2] < x0 + 2 and q[3] > x1 - 2]
    full_v = [q for q in V if q[2] < y0 + 2 and q[3] > y1 - 2]
    if len(full_h) < 2 or max(len(full_h), len(full_v)) < 3:
        return None
    on = lambda c, qs: any(abs(c - q[1]) < 2 for q in qs)
    good = sum(on(q[2], V) and on(q[3], V) or q in full_h for q in H) + sum(on(q[2], H) and on(q[3], H) for q in V)
    if good < .95 * len(group):
        return None
    xs, ys = _apart([q[1] for q in V]), _apart([q[1] for q in H])
    if len(full_h) >= 4 and (len(xs) - 1) * (len(ys) - 1) >= 12 and _filled(xs, ys, prim.words) >= .8 and not _wired(x0, y0, x1, y1, prim):
        return xs, ys                                      # rows and columns of text: a table, whatever is drawn right beside it
    for b in prim.blobs + prim.tips:                       # an arrowhead or a dot on a line: a drawing
        x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if x0 - 8 < x < x1 + 8 and y0 - 8 < y < y1 + 8 and any(
                (abs(x - q[1]) < 5 and q[2] - 5 < y < q[3] + 5) if q[0] else (abs(y - q[1]) < 5 and q[2] - 5 < x < q[3] + 5) for q in group):
            return None
    edge = lambda x, y: x0 - 4 < x < x1 + 4 and y0 - 4 < y < y1 + 4 and not (x0 + 2 < x < x1 - 2 and y0 + 2 < y < y1 - 2)
    for q in [q for q in prim.segments if min(abs(q[0] - q[2]), abs(q[1] - q[3])) >= .5]:
        if edge(*q[:2]) != edge(*q[2:]):
            return None                                    # something is connected to it
    for p in prim.shapes:
        b = bbox(p)
        if any(edge(*q) for q in p) and not (x0 - 3 <= b[0] and b[2] <= x1 + 3 and y0 - 3 <= b[1] and b[3] <= y1 + 3):
            return None
    if (len(xs) + 1) * (len(ys) - 1) < 4:
        return None
    return ([x0] if xs[0] - x0 > 2 else []) + xs + ([x1] if x1 - xs[-1] > 2 else []), ys


def _grown(found, prim):
    """Everything drawn close to these areas belongs to the same figure."""
    marks = [(min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3])) for s in prim.segments] + [bbox(p) for p in prim.shapes] + \
        [tuple(b) for b in prim.blobs]
    grew = True
    while grew:
        grew = False
        for i, a in enumerate(found):
            b = a
            for m in marks:
                if m[0] < b[2] + 2 * EM and m[2] > b[0] - 2 * EM and m[1] < b[3] + 2 * EM and m[3] > b[1] - 2 * EM:
                    b = min(b[0], m[0]), min(b[1], m[1]), max(b[2], m[2]), max(b[3], m[3])
            if b != a:
                found[i], grew = b, True
    return found


def charts(prim):
    """The area of charts. Their upright axis has numbers beside it, evenly spaced, that rise by the same step each time."""
    N = [(w[0], (w[1] + w[3]) / 2, w[2], float(re.sub("[,%]", "", w[4])), w[3] - w[1], bool(re.search(r"[.%]", w[4]))) for w in prim.words
         if re.fullmatch(r"-?\d[\d,]*(\.\d+)?%?", w[4])]
    found, N = [], sorted(N, key=lambda q: -q[1])
    for i, a in enumerate(N):
        for b in N[i + 1:]:
            gap, step = a[1] - b[1], b[3] - a[3]
            if gap < 1.2 * a[4] or step <= 0 or min(abs(a[0] - b[0]), abs(a[2] - b[2])) > .6 * a[4]:
                continue
            row = [a, b]
            for c in N:
                k = round((a[1] - c[1]) / gap)
                if k == len(row) and abs(a[1] - c[1] - k * gap) < .12 * gap + .1 * a[4] and abs(c[3] - a[3] - k * step) < .02 * step * k + 1e-6 and \
                        min(abs(a[0] - c[0]), abs(a[2] - c[2])) <= .6 * a[4]:
                    row.append(c)
            if len(row) >= (3 if all(q[5] for q in row) else 4 if step != 1 else 6):
                found.append((min(q[0] for q in row), row[-1][1], max(q[2] for q in row) + 2 * EM, a[1]))
                break
    found = [q for k, q in enumerate(found) if not any(o is not q and o[0] <= q[0] + 1 and o[1] <= q[1] and o[3] >= q[3] and (o != q or m < k) for m, o in enumerate(found))]
    return _grown(found, prim) if found else []


def waves(prim):
    """The area of timing diagrams. Their traces jump up and down between the same two levels, again and again."""
    jumps = {}
    for a, b, c, d in prim.segments:
        if 3 < abs(d - b) < 5 * EM and abs(c - a) < 1.2 * abs(d - b):
            jumps.setdefault((round(min(b, d) / 1.5), round(max(b, d) / 1.5)), []).append(((a + c) / 2, abs(c - a)))
    level = [(min(a, c), max(a, c), b) for a, b, c, d in prim.segments if abs(b - d) < .5]
    found = []
    for (hi, lo), xs in jumps.items():
        xs = sorted(x for x, _ in xs)
        if len(xs) < 5:
            continue
        side = []                                          # is the trace high or low between one jump and the next?
        for a, b in zip(xs, xs[1:]):
            at = [min((0, 1), key=lambda k: abs(y / 1.5 - (hi, lo)[k])) for p, q, y in level
                  if min(abs(y / 1.5 - hi), abs(y / 1.5 - lo)) < 1.4 and p > a - 6 and q < b + 6 and q - p > .4 * (b - a)]
            side.append(at[0] if len(at) == 1 else None)
        if sum(p is not None and q is not None and p != q for p, q in zip(side, side[1:])) >= 4:
            found.append((xs[0], hi * 1.5, xs[-1], lo * 1.5))
    # a trace that swings to and fro without a rest: many slanted strokes, each beginning where the last one ended
    at = {}
    for a, b, c, d in prim.segments:
        if abs(d - b) > 1 and abs(c - a) < abs(d - b):
            at.setdefault((round(min((a, b), (c, d))[0]), round(min((a, b), (c, d))[1])), []).append((a, b, c, d) if a <= c else (c, d, a, b))
    seen = set()
    for q in sorted(s for v in at.values() for s in v):
        run = [q]
        while q not in seen:
            seen.add(q)
            on = [o for dx in (-1, 0, 1) for dy in (-1, 0, 1) for o in at.get((round(q[2]) + dx, round(q[3]) + dy), [])
                  if o not in seen and (o[3] - o[1]) * (q[3] - q[1]) < 0 and o[2] >= q[2]]
            if not on:
                break
            q = on[0]
            run.append(q)
        if len(run) >= 12:
            found.append((run[0][0], min(min(s[1], s[3]) for s in run), run[-1][2], max(max(s[1], s[3]) for s in run)))
    if not found:
        return []
    return _grown(found, prim)


def _ruled(lines, words):
    """Tables that have level rules only: at least three of the same width above each other, with text between them."""
    H = sorted(q for q in lines if not q[0])
    out = []
    while H:
        first = H.pop(0)
        same = [first] + [q for q in H if abs(q[2] - first[2]) < 3 and abs(q[3] - first[3]) < 3]
        H = [q for q in H if q not in same]
        if len(same) < 3 or first[3] - first[2] < 10 * EM:
            continue
        ys = [q[1] for q in same]
        inside = [w for w in words if first[2] - 3 < (w[0] + w[2]) / 2 < first[3] + 3 and ys[0] < (w[1] + w[3]) / 2 < ys[-1]]
        if len(inside) >= 6 and sum(any(a < (w[1] + w[3]) / 2 < b for w in inside) for a, b in zip(ys, ys[1:])) >= .6 * (len(ys) - 1):
            out.append((first[2], ys, first[3], inside))
    return out


def _columns(words, x0, x1):
    """Column borders of a table without upright lines: the gaps that no text crosses."""
    width = int(x1 - x0) + 2
    used = np.zeros(width, bool)
    for w in words:
        used[max(int(w[0] - x0), 0):max(int(np.ceil(w[2] - x0)), 0) + 1] = True
    out, start = [x0], None
    for i in range(width):
        if not used[i] and start is None:
            start = i
        elif used[i] and start is not None:
            if start > 0 and i - start >= .9 * EM:
                out.append(x0 + (start + i) / 2)
            start = None
    return out + [x1]


def _cells(xs, ys, words):
    """Rows of text, one entry per cell."""
    rows = [[[] for _ in xs[1:]] for _ in ys[1:]]
    for w in sorted(words, key=lambda w: (round((w[1] + w[3]) / 2 / (.6 * EM)), w[0])):
        x, y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
        i, j = np.searchsorted(ys, y) - 1, np.searchsorted(xs, x) - 1
        if 0 <= i < len(rows) and 0 <= j < len(xs) - 1:
            rows[i][j].append(w[4])
    return [[" ".join(c) for c in r] for r in rows if any(r)]


def take_out(prim):
    """Remove the tables and lone rules from the marks of a page. Returns [{"bbox", "rows"}]."""
    traces, plots = waves(prim), charts(prim)
    prim.waves, prim.charts = len(traces), len(plots)
    found, gone = [], traces + plots                       # gone: areas whose lines are no wires
    lines = _lines(prim)
    groups = _groups(lines)
    for g in groups:
        grid = _grid(g, prim)
        if grid:
            xs, ys = grid
            inside = [w for w in prim.words if xs[0] < (w[0] + w[2]) / 2 < xs[-1] and ys[0] < (w[1] + w[3]) / 2 < ys[-1]]
            if len(inside) >= 2:
                found.append({"bbox": [xs[0], ys[0], xs[-1], ys[-1]], "rows": _cells(xs, ys, inside)})
                gone.append((xs[0], ys[0], xs[-1], ys[-1]))
    alone = [g[0] for g in groups if len(g) == 1]
    marks = prim.blobs + prim.tips
    touched = lambda q: any((abs((b[1] + b[3]) / 2 - q[1]) < 5 and q[2] - 9 < (b[0] + b[2]) / 2 < q[3] + 9) if not q[0] else
                            (abs((b[0] + b[2]) / 2 - q[1]) < 5 and q[2] - 9 < (b[1] + b[3]) / 2 < q[3] + 9) for b in marks)
    slanted = [s for s in prim.segments if min(abs(s[0] - s[2]), abs(s[1] - s[3])) >= .5]
    alone = [q for q in alone if q[3] - q[2] > 20 and not touched(q)]         # shorter ones may be the dashes of a line
    E = np.array([(*a, *b) for p in prim.shapes for a, b in zip(p, p[1:] + p[:1])], float).reshape(-1, 4)

    def held(q):
        """Does this line end at an outline? Then it is a wire, however many of the same length there are."""
        return len(E) and any(_dist(x, y, E).min() < 2.5 for x, y in (((q[1], q[2]), (q[1], q[3])) if q[0] else ((q[2], q[1]), (q[3], q[1]))))
    for x0, ys, x1, inside in _ruled([q for q in alone if not held(q)], prim.words):
        found.append({"bbox": [x0, ys[0], x1, ys[-1]], "rows": _cells(_columns(inside, x0, x1), ys, inside)})
        gone.append((x0, ys[0], x1, ys[-1]))
    if not gone and not alone:
        return found
    out = lambda b: any(a[0] - 2 <= b[0] and a[1] - 2 <= b[1] and b[2] <= a[2] + 2 and b[3] <= a[3] + 2 for a in gone)
    norm = lambda s: (min(s[0], s[2]), min(s[1], s[3]), max(s[0], s[2]), max(s[1], s[3]))
    prim.segments = [s for s in prim.segments if not out(norm(s))]
    prim.shapes = [p for p in prim.shapes if not out(bbox(p))]
    prim.blobs, prim.tips = ([b for b in v if not out(b)] for v in (prim.blobs, prim.tips))
    prim.words = [w for w in prim.words if not any(a[0] < (w[0] + w[2]) / 2 < a[2] and a[1] < (w[1] + w[3]) / 2 < a[3] for a in gone)]
    # A single line that touches nothing is a rule under a heading or a header, unless there is a block for it to belong to.
    boxes = [bbox(p) for p in prim.shapes]
    ends = [e for s in slanted for e in (s[:2], s[2:])]
    for up, c, a, b in alone:
        pts = ((c, a), (c, b)) if up else ((a, c), (b, c))
        near = any(q[0] - 14 < x < q[2] + 14 and q[1] - 14 < y < q[3] + 14 for q in boxes for x, y in pts) or \
            any(abs(x - e[0]) + abs(y - e[1]) < 8 for e in ends for x, y in pts)
        if not near:
            q = (c, a, c, b) if up else (a, c, b, c)
            prim.segments = [s for s in prim.segments if not (q[0] - 1.5 <= norm(s)[0] and norm(s)[2] <= q[2] + 1.5 and
                                                               q[1] - 1.5 <= norm(s)[1] and norm(s)[3] <= q[3] + 1.5)]
    return found


def joined_text(words):
    """The text of a page in reading order, one string per line."""
    rows = []
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        h = w[3] - w[1]
        if rows and abs((w[1] + w[3]) / 2 - rows[-1][0]) < .4 * h:
            rows[-1][1].append(w)
        else:
            rows.append([(w[1] + w[3]) / 2, [w]])
    return [" ".join(q[4] for q in sorted(r, key=lambda q: q[0])) for _, r in rows]
