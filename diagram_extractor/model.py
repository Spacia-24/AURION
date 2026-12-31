"""Shared data types. Every coordinate is in PDF points on the WHOLE page."""
import math
from dataclasses import dataclass, field


@dataclass
class Primitives:
    segments: list = field(default_factory=list)   # (x0, y0, x1, y1)
    shapes: list = field(default_factory=list)     # closed outlines: [(x, y), ...]
    blobs: list = field(default_factory=list)      # small solid marks (dots, arrowheads): bbox
    tips: list = field(default_factory=list)       # smaller solid marks: may be an arrowhead, never a junction dot
    rings: list = field(default_factory=list)      # small open circles: a bubble at a gate or a block, bbox
    behind: list = field(default_factory=list)     # curves behind the back of an OR, as rows of points
    marks: list = field(default_factory=list)      # small outlines without a text, which may sit in a wire: bbox
    pads: list = field(default_factory=list)       # those blobs that are square: a port drawn on a block edge, not an arrowhead
    charts: int = 0                                # charts found and left out
    stubs: list = field(default_factory=list)      # short strokes out of a block, wires if a name follows
    waves: int = 0                                 # timing diagrams found and left out
    words: list = field(default_factory=list)      # (x0, y0, x1, y1, text, confidence 0..1), and True if read from pixels


def bbox(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def merge_collinear(segments, tol=1.0, gap=1.0):
    """Join pieces of the same straight line, wherever on the page they came from.

    This is what makes tiling safe: a wire cut by any number of tile borders
    comes back as one segment.
    """
    out, groups = [], ([], [])
    for x0, y0, x1, y1 in segments:
        if abs(y0 - y1) <= tol and abs(x1 - x0) > abs(y1 - y0):
            groups[0].append(((y0 + y1) / 2, min(x0, x1), max(x0, x1)))
        elif abs(x0 - x1) <= tol and abs(y1 - y0) > abs(x1 - x0):
            groups[1].append(((x0 + x1) / 2, min(y0, y1), max(y0, y1)))
        else:
            out.append((x0, y0, x1, y1))
    for vertical, items in enumerate(groups):
        items.sort()
        i = 0
        while i < len(items):
            j = i
            while j < len(items) and items[j][0] - items[i][0] <= tol:
                j += 1
            runs = []
            for c, a, b in sorted(items[i:j], key=lambda t: t[1]):
                if runs and a - runs[-1][1] <= gap:
                    r = runs[-1]
                    r[1] = max(r[1], b)
                    r[2] += c * (b - a)
                    r[3] += b - a
                else:
                    runs.append([a, b, c * (b - a), b - a])
            for a, b, wc, w in runs:
                c = wc / w
                out.append((c, a, c, b) if vertical else (a, c, b, c))
            i = j
    return out


def _slope(s):
    return math.atan2(s[3] - s[1], s[2] - s[0]) % math.pi


def is_axis(s, tol=1.0):
    return abs(s[0] - s[2]) <= tol or abs(s[1] - s[3]) <= tol


def merge_slanted(segments, gap=12, off=.9):
    """Rejoin pieces of the same slanted line (cut by tile borders or by the wires crossing it)."""
    axis = [s for s in segments if is_axis(s)]
    todo = sorted((s for s in segments if not is_axis(s)), key=lambda s: -math.dist(s[:2], s[2:]))
    out = []
    for s in todo:
        for k, o in enumerate(out):
            da = abs(_slope(s) - _slope(o))
            if min(da, math.pi - da) > (.03 if math.dist(s[:2], s[2:]) > 30 else .12):
                continue
            L = math.dist(o[:2], o[2:])
            ux, uy = (o[2] - o[0]) / L, (o[3] - o[1]) / L
            pr = [((x - o[0]) * ux + (y - o[1]) * uy, abs((y - o[1]) * ux - (x - o[0]) * uy)) for x, y in (s[:2], s[2:])]
            a, b = min(pr)[0], max(pr)[0]
            if max(pr[0][1], pr[1][1]) <= off and a <= L + (gap if max(L, math.dist(s[:2], s[2:])) < 30 else 2.2 * gap) and \
                    b >= -(gap if max(L, math.dist(s[:2], s[2:])) < 30 else 2.2 * gap):
                ends = sorted([(0, o[:2]), (L, o[2:]), (pr[0][0], s[:2]), (pr[1][0], s[2:])], key=lambda t: t[0])
                out[k] = (*ends[0][1], *ends[-1][1])
                break
        else:
            out.append(tuple(s))
    return axis + (out if len(out) == len(todo) else [s for s in merge_slanted(out, gap, off)])


def snap_slanted(segments, reach=9):
    """Run the ends of slanted lines on to the line they were heading for."""
    out = list(segments)
    for i, s in enumerate(segments):
        if is_axis(s):
            continue
        L = math.dist(s[:2], s[2:])
        ux, uy = (s[2] - s[0]) / L, (s[3] - s[1]) / L
        ends = []
        for (x, y), d in ((s[:2], -1), (s[2:], 1)):
            best = None
            for j, o in enumerate(segments):
                ol = math.dist(o[:2], o[2:])
                if j == i or ol < 5:
                    continue
                vx, vy = (o[2] - o[0]) / ol, (o[3] - o[1]) / ol
                det = ux * d * vy - uy * d * vx
                if abs(det) < .1:
                    continue
                t = ((o[0] - x) * vy - (o[1] - y) * vx) / det
                q = (x + ux * d * t, y + uy * d * t)
                along = (q[0] - o[0]) * vx + (q[1] - o[1]) * vy
                if -3 <= t <= reach and -4 <= along <= ol + 4 and (best is None or abs(t) < best[0]):
                    best = (abs(t), q)
            ends.append(best[1] if best else (x, y))
        out[i] = (*ends[0], *ends[1])
    return out


def join_dashes(pieces, corners, segments, blobs=()):
    """Turn rows of evenly spaced dashes into solid lines.

    pieces: (x0, y0, x1, y1) centre lines; corners: (cx, cy, hx, vy) dashes bent round a corner.
    Returns (new lines, indexes of the pieces used, indexes of the corners used).
    """
    lines, used, bent = [], set(), set()
    # Two dashes of different wires can touch by chance and look like a corner. If either carries straight on, split them.
    given, pieces, split = len(pieces), list(pieces), {}
    for i, (cx, cy, hx, vy) in enumerate(corners):
        dx, dy = (1 if cx > hx else -1), (1 if cy > vy else -1)
        flat = any(x1 - x0 > y1 - y0 and abs((y0 + y1) / 2 - cy) < .9 and 1 < ((x0 if dx > 0 else x1) - cx) * dx <= 7
                   for x0, y0, x1, y1 in pieces[:given])
        up = any(y1 - y0 > x1 - x0 and abs((x0 + x1) / 2 - cx) < .9 and 1 < ((y0 if dy > 0 else y1) - cy) * dy <= 7
                 for x0, y0, x1, y1 in pieces[:given])
        if flat or up:
            split[len(pieces)] = split[len(pieces) + 1] = i
            pieces += [(min(cx, hx), cy, max(cx, hx), cy), (cx, min(cy, vy), cx, max(cy, vy))]
            bent.add(i)
    rows = {}
    for vertical in (False, True):
        items = []
        for i, (x0, y0, x1, y1) in enumerate(pieces):
            if (y1 - y0 > x1 - x0) == vertical:
                items.append(((x0 + x1) / 2, y0, y1, i) if vertical else ((y0 + y1) / 2, x0, x1, i))
        items.sort()
        rows[vertical] = items
        k = 0
        while k < len(items):
            m = k
            while m < len(items) and (m == k or items[m][0] - items[m - 1][0] <= .3) and items[m][0] - items[k][0] <= 2:
                m += 1
            row = sorted(items[k:m], key=lambda t: t[1])
            k = m
            chain = []
            for it in row + [None]:
                if chain and it:
                    dash = median([c[2] - c[1] for c in chain])
                    space = median([b[1] - a[2] for a, b in zip(chain, chain[1:])] or [min(dash * 1.5, 8)])
                    gap, pitch = it[1] - chain[-1][2], dash + space
                    # one or two dashes may be hidden where other wires cross, but the rhythm must hold
                    missing = round((gap - space) / pitch) if pitch else 0
                    beat = gap <= space + 2 or (1 <= missing <= 2 and abs(gap - space - missing * pitch) < 1.5)
                    if beat and .4 * dash < it[2] - it[1] < 2.2 * dash:
                        chain.append(it)
                        continue
                if len(chain) >= 4:
                    gaps = [b[1] - a[2] for a, b in zip(chain, chain[1:])]
                    dash, space = median([c[2] - c[1] for c in chain]), median(gaps)
                    even = sum(abs(g - space) < .35 * space + .5 for g in gaps) / len(gaps)
                    if even >= .5 and space <= 2 * dash:
                        c = sum(q[0] for q in chain) / len(chain)
                        lines.append([vertical, c, chain[0][1], chain[-1][2], dash + space])
                        used |= {q[3] for q in chain}
                chain = [it] if it else []
    # Follow each dashed line outward: more dashes in step with it, and dashes that turn a corner.
    solid = [(abs(q[0] - q[2]) < 1, q) for q in segments if is_axis(q)]
    slanted = [q for q in segments if not is_axis(q)]

    def hidden(v, c, a, b):
        """How many other wires cross here? Each may be covering a dash."""
        n = 0
        for v2, q in solid:
            if v2 != v:
                n += (a <= q[1] <= b and q[0] - 1 <= c <= q[2] + 1) if v else (a <= q[0] <= b and q[1] - 1 <= c <= q[3] + 1)
        for x0, y0, x1, y1 in slanted:
            p0, p1, q0, q1 = (x0, x1, y0, y1) if v else (y0, y1, x0, x1)
            n += min(p0, p1) <= c <= max(p0, p1) and a - 2 <= q0 + (c - p0) * (q1 - q0) / (p1 - p0) <= b + 2
        for q in blobs:
            along, off = ((q[1] + q[3]) / 2, (q[0] + q[2]) / 2) if v else ((q[0] + q[2]) / 2, (q[1] + q[3]) / 2)
            n += abs(off - c) < 2 and a - 4 <= along <= b + 4
        return min(int(n), 3)
    k = 0
    while k < len(lines):
        grew = True
        while grew:
            grew = False
            v, c, a, b, pitch = lines[k]
            for d, e in ((-1, a), (1, b)):
                hits = []
                for c2, a2, b2, i in rows[v]:
                    gap = a2 - e if d > 0 else e - b2
                    if i not in used and abs(c2 - c) <= .9 and 0 < gap <= 4.1 * pitch and \
                            gap <= pitch * (1.1 + hidden(v, c, *sorted((e, e + d * gap)))):
                        hits.append((gap, "dash", i, b2 if d > 0 else a2))
                for i, (cx, cy, hx, vy) in enumerate(corners):
                    at, tail, off = (cy, vy, cx) if v else (cx, hx, cy)
                    if i not in bent and abs(off - c) <= 1.4 and (tail - at) * d < 0 and 0 < (tail - e) * d <= 4.1 * pitch and \
                            (tail - e) * d <= pitch * (1.1 + hidden(v, c, *sorted((e, tail)))):
                        hits.append(((tail - e) * d, "bend", i, at))
                if not hits:
                    continue
                _, what, i, to = min(hits)
                lines[k][3 if d > 0 else 2] = to
                if what == "dash":
                    used.add(i)
                    grew = True
                else:
                    bent.add(i)
                    cx, cy, hx, vy = corners[i]
                    q = sorted((cx, hx)) if v else sorted((cy, vy))
                    lines.append([not v, cy if v else cx, q[0], q[1], pitch])
                break
        k += 1
        if k == len(lines):
            # short dashed runs that leave the end of a known one, or leave it at a dot
            for v, c, a, b, pitch in list(lines):
                for c2, a2, b2, i in rows[not v]:
                    if i in used:
                        continue
                    tip = min(abs(c2 - a), abs(c2 - b)) <= 1.2 * pitch
                    dot = any(math.hypot((q[0] + q[2]) / 2 - (c if v else c2), (q[1] + q[3]) / 2 - (c2 if v else c)) < 2 for q in blobs)
                    side = 1 if (a2 + b2) / 2 > c else -1
                    gap = (a2 - c) if side > 0 else (c - b2)
                    if not (tip or (dot and a - 1 <= c2 <= b + 1)) or \
                            not -2.5 <= gap <= pitch * (1.1 + (bool(dot) + hidden(not v, c2, *sorted((c, c + side * abs(gap)))) if b2 - a2 < 1.6 * pitch else 0)):
                        continue
                    used.add(i)
                    lines.append([not v, c2, min(a2, c), max(b2, c), pitch])
    # two runs of the same wire that met at a hidden dash
    k = 0
    while k < len(lines):
        v, c, a, b, pitch = lines[k]
        for m, (v2, c2, a2, b2, p2) in enumerate(lines):
            if m != k and v2 == v and abs(c2 - c) <= 1.4 and 0 <= a2 - b <= max(pitch, p2) * (1.1 + hidden(v, c, b, a2)):
                lines[k][3] = b2
                del lines[m]
                k = -1
                break
        k += 1
    # The first and last dash usually touch something and were not seen as dashes: run the ends on to it.
    walls = [(abs(s[0] - s[2]) < 1, (s[0] + s[2]) / 2, s[1], s[3], 0) if abs(s[0] - s[2]) < 1 else
             (False, (s[1] + s[3]) / 2, s[0], s[2], 0) for s in segments if is_axis(s)]
    out = []
    for v, c, a, b, pitch in lines:
        ends = []
        for e, d in ((a, -1), (b, 1)):
            best = None
            for v2, c2, a2, b2, p2 in walls + [tuple(q) for q in lines]:
                t = (c2 - e) * d
                if v2 != v and -5 <= t <= pitch * (1.5 + (hidden(v, c, *sorted((e, c2))) if t > 0 else 0)) + 1 and a2 - 1.5 * p2 - 1.5 <= c <= b2 + 1.5 * p2 + 1.5:
                    # a line that also ends here makes a corner with this one; prefer that to one merely passing by
                    corner = p2 and min(abs(a2 - c), abs(b2 - c)) <= 1.5 * p2 + 1.5
                    dot = any(math.hypot((q[0] + q[2]) / 2 - (c if v else c2), (q[1] + q[3]) / 2 - (c2 if v else c)) < 2 and
                              abs((q[0] + q[2] if v else q[1] + q[3]) / 2 - c) < 1.1 for q in blobs)          # on this line, not on one close beside it
                    if t < -2 and not dot:
                        continue
                    t = abs(t) + (0 if corner else 2 * pitch) - (99 if dot else 0)
                    if best is None or t < best[0]:
                        best = (t, c2)
                # a longer solid piece of the same line
                elif v2 == v and p2 == 0 and abs(c2 - c) < .8 and 0 <= (n := (a2 - e if d > 0 else e - b2)) <= 1.5 * pitch:
                    if best is None or n < best[0]:
                        best = (n, a2 if d > 0 else b2)
            for q in blobs:                                # an arrowhead straight ahead
                along, off = (((q[1] + q[3]) / 2, (q[0] + q[2]) / 2) if v else ((q[0] + q[2]) / 2, (q[1] + q[3]) / 2))
                t = (along - e) * d
                if abs(off - c) < 1.5 and 0 < t <= 2.2 * pitch and (best is None or abs(best[1] - e) > t + 6):
                    best = (t, along)
            ends.append(best[1] if best else e)
        out.append((c, ends[0], c, ends[1]) if v else (ends[0], c, ends[1], c))
    bent = {i for i in bent if i not in split.values()} | {split[i] for i in used if i in split}
    return out, {i for i in used if i < given}, bent


def median(v):
    v = sorted(v)
    n = len(v)
    return (v[(n - 1) // 2] + v[n // 2]) / 2
