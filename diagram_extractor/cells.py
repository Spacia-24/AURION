"""Blocks that are divided by lines into parts with names of their own, and small boxes that are the ports of a block."""
import numpy as np


def _cut(s, b, tol=2.0):
    """The part of a line that runs through a block from edge to edge, and what is left of the line outside; or None."""
    x0, y0, x1, y1 = b
    k = 0 if abs(s[1] - s[3]) < .5 else 1 if abs(s[0] - s[2]) < .5 else None
    if k is None:
        return None
    lo, hi, c0, c1 = (x0, x1, y0, y1) if k == 0 else (y0, y1, x0, x1)
    if not c0 + tol < s[1 - k] < c1 - tol:
        return None
    a, c = s[k], s[k + 2]
    if a < lo - tol and c > hi + tol or c < lo + tol or a > hi - tol:
        return None                                        # it only passes, or does not enter
    part = lambda p, q: (p, s[1], q, s[3]) if k == 0 else (s[0], p, s[2], q)
    rest = ([part(a, lo)] if a < lo - tol else []) + ([part(hi, c)] if c > hi + tol else [])
    return part(max(a, lo), min(c, hi)), rest


def divide(blocks, segs, words, marks):
    """Find the parts of divided blocks. `marks`: arrowheads and dots; a line that has one is a wire. Returns the new
    blocks [(outline, edges, index of the block they are part of)] and the lines that are left."""
    found, segs = [], list(segs)
    M = np.array(marks, float).reshape(-1, 4)
    order = sorted(range(len(blocks)), key=lambda i: (blocks[i]["bbox"][2] - blocks[i]["bbox"][0]) * (blocks[i]["bbox"][3] - blocks[i]["bbox"][1]))
    for i in order:
        b = blocks[i]["bbox"]
        if blocks[i]["kind"] not in ("block", "container") or min(b[2] - b[0], b[3] - b[1]) < 8:
            continue
        kids = [o["bbox"] for o in blocks if o["parent"] == blocks[i]["id"]]
        cuts = {}
        for k, s in enumerate(segs):
            if max(s[0], b[0]) > min(s[2], b[2]) + 1 or max(s[1], b[1]) > min(s[3], b[3]) + 1:
                continue
            c = _cut(s, b)
            if c:
                x0, y0, x1, y1 = c[0]
                if len(M) and ((M[:, 0] < x1 + 1) & (M[:, 2] > x0 - 1) & (M[:, 1] < y1 + 1) & (M[:, 3] > y0 - 1)).any():
                    continue
                cuts[k] = c
        # every end has to stand on the outline, on a box that touches the outline, or on another such line
        flush = [q for q in kids if min(abs(u - v) for u, v in zip(q, b)) < 2]
        solid = [(b[0], b[1], b[2], b[1]), (b[0], b[3], b[2], b[3]), (b[0], b[1], b[0], b[3]), (b[2], b[1], b[2], b[3])]
        for q in flush:
            solid += [(q[0], q[1], q[2], q[1]), (q[0], q[3], q[2], q[3]), (q[0], q[1], q[0], q[3]), (q[2], q[1], q[2], q[3])]
        good = {}
        while True:
            lines = solid + [cuts[k][0] for k in good]
            more = [k for k in cuts if k not in good and all(any(
                q[0] - 2.2 <= x <= q[2] + 2.2 and q[1] - 2.2 <= y <= q[3] + 2.2 for q in lines) for x, y in (cuts[k][0][:2], cuts[k][0][2:]))]
            if not more:
                break
            good.update((k, 1) for k in more)
        if not good or len(good) > 200:
            continue
        lines = [cuts[k][0] for k in good]
        faces = _faces(b, flush, lines)
        inside = [w for w in words if b[0] < (w[0] + w[2]) / 2 < b[2] and b[1] < (w[1] + w[3]) / 2 < b[3] and
                  not any(q[0] < (w[0] + w[2]) / 2 < q[2] and q[1] < (w[1] + w[3]) / 2 < q[3] for q in kids)]
        named = [f for f in faces if any(q[0] < (w[0] + w[2]) / 2 < q[2] and q[1] < (w[1] + w[3]) / 2 < q[3] for q in f for w in inside)]
        if len(named) < 2 and (kids or len(good) == 1):
            continue                                       # a wire
        if len(named) >= 2:
            for f in named:
                edges = _outline(f)
                box = (min(q[0] for q in f), min(q[1] for q in f), max(q[2] for q in f), max(q[3] for q in f))
                found.append((box, edges, i))
        left = []
        for k, s in enumerate(segs):
            left += cuts[k][1] if k in good else [s]
        segs = left
    return found, segs


def _faces(b, solid, lines):
    """The parts into which lines and boxes divide a box, each as a list of cells (x0, y0, x1, y1)."""
    def marks(k):
        v = sorted([b[k], b[k + 2]] + [q[j] for q in solid for j in (k, k + 2)] + [q[k] for q in lines if abs(q[k] - q[k + 2]) < .5])
        out = [v[0]]
        for x in v[1:]:
            if x - out[-1] > 2.2:
                out.append(x)
        return out
    X, Y = marks(0), marks(1)
    nx, ny = len(X) - 1, len(Y) - 1
    full = np.zeros((nx, ny), bool)
    for i in range(nx):
        for j in range(ny):
            cx, cy = (X[i] + X[i + 1]) / 2, (Y[j] + Y[j + 1]) / 2
            full[i, j] = any(q[0] < cx < q[2] and q[1] < cy < q[3] for q in solid)
    up = [q for q in lines if abs(q[0] - q[2]) < .5]
    flat = [q for q in lines if abs(q[1] - q[3]) < .5]
    group = {(i, j): (i, j) for i in range(nx) for j in range(ny) if not full[i, j]}

    def find(a):
        while group[a] != a:
            a = group[a]
        return a
    for i, j in list(group):
        cx, cy = (X[i] + X[i + 1]) / 2, (Y[j] + Y[j + 1]) / 2
        if (i + 1, j) in group and not any(abs(q[0] - X[i + 1]) < 2.3 and q[1] - 1 < cy < q[3] + 1 for q in up):
            group[find((i, j))] = find((i + 1, j))
        if (i, j + 1) in group and not any(abs(q[1] - Y[j + 1]) < 2.3 and q[0] - 1 < cx < q[2] + 1 for q in flat):
            group[find((i, j))] = find((i, j + 1))
    out = {}
    for a in group:
        out.setdefault(find(a), []).append((X[a[0]], Y[a[1]], X[a[0] + 1], Y[a[1] + 1]))
    return list(out.values())


def _outline(cells):
    """The edges of an area made of cells."""
    count = {}
    for x0, y0, x1, y1 in cells:
        for e in ((x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)):
            count[e] = count.get(e, 0) + 1
    return np.array([e for e, n in count.items() if n == 1], float)


def ports(blocks, texts, sizes):
    """Which small boxes are ports: {index: index of the block they belong to}. Such a box holds one short text, is hardly
    larger than it, and lies on the edge of a block that is much larger. `texts`: texts per block, `sizes`: their letter heights."""
    out = {}
    for i, b in enumerate(blocks):
        if b["kind"] != "block" or len(texts[i]) != 1 or any(o["parent"] == b["id"] for o in blocks):
            continue
        t, h = texts[i][0], sizes[i]
        x0, y0, x1, y1 = b["bbox"]
        w, tall = x1 - x0, y1 - y0
        if len(t[4]) > 12 or min(w, tall) > 3 * h or max(w, tall) > max(3.2 * h, max(t[2] - t[0], t[3] - t[1]) + 2.5 * h):
            continue
        best = None
        for j, o in enumerate(blocks):
            if o is b or o["kind"] not in ("block", "container") or j in out:
                continue
            q = o["bbox"]
            area = (q[2] - q[0]) * (q[3] - q[1])
            own = b["parent"] == o["id"]
            # side by side in one frame: a letter in front of a name
            strip = not own and len(t[4]) <= 2 and (abs(y0 - q[1]) < 2 and abs(y1 - q[3]) < 2 and min(abs(x1 - q[0]), abs(x0 - q[2])) < 2.5 or
                                                    abs(x0 - q[0]) < 2 and abs(x1 - q[2]) < 2 and min(abs(y1 - q[1]), abs(y0 - q[3])) < 2.5)
            if area < (2.2 if own or strip else 8) * w * tall:
                continue
            across = min(x1, q[2]) - max(x0, q[0]), min(y1, q[3]) - max(y0, q[1])
            if strip:
                pass
            elif own:                                      # inside, one side on the outline
                if min(abs(x0 - q[0]), abs(x1 - q[2]), abs(y0 - q[1]), abs(y1 - q[3])) > 2:
                    continue
                if not (len(t[4]) <= 4 or max(w, tall) <= 3.2 * h):
                    continue
            elif min(across) > 2 and (x0 < q[0] - 1 or x1 > q[2] + 1 or y0 < q[1] - 1 or y1 > q[3] + 1):
                if len(t[4]) > 6:                          # across the outline
                    continue
            elif -2 < min(across) <= 2 and max(across) > .9 * (w if across[0] > across[1] else tall) and max(w, tall) <= 3.2 * h and len(t[4]) <= 4:
                pass                                       # outside, against the outline
            else:
                continue
            if best is None or area < best[0]:
                best = area, j
        if best:
            out[i] = best[1]
    return out
