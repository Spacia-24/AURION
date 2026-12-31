"""Drawing -> blocks and connections ("MUX.0 is fed by PLL0.FOUTVCO").

Works on plain shapes, so any source that can supply them will do. All sizes are
relative to the drawing's own text height; no block names or symbols are assumed."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import numpy as np


@dataclass
class Shapes:
    segs: list = field(default_factory=list)       # (x0, y0, x1, y1, dashed)
    boxes: list = field(default_factory=list)      # polygons: [(x, y), ...]
    dots: list = field(default_factory=list)       # (x, y, radius)
    arrows: list = field(default_factory=list)     # small filled triangles: [(x, y) * 3]
    words: list = field(default_factory=list)      # (text, (x0, y0, x1, y1))


@dataclass
class Block:
    name: str
    values: list
    bbox: tuple
    pins: dict = field(default_factory=dict)       # pin name -> (side, point)


@dataclass
class Netlist:
    blocks: dict = field(default_factory=dict)
    wires: dict = field(default_factory=dict)      # (block, pin) -> (frozenset of sources, dashed)
    untraced: int = 0
    nets: int = 0
    places: dict = field(default_factory=dict)     # name of a source outside every block -> where it is written

    @property
    def usable(self):
        return len(self.wires) >= 3 and self.untraced <= 0.15 * max(1, self.nets)


def _bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def unit(words):
    return float(np.median([b[3] - b[1] for _, b in words])) if words else 7.0


def from_drawings(drawings, words):
    """Vector PDF paths -> Shapes."""
    s, u = Shapes(words=words), unit(words)
    for d in drawings:
        polys, cur = [], []
        for it in d["items"]:
            if it[0] == "re":
                r = it[1]; polys.append(([(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)], False, True)); continue
            if it[0] == "qu":
                q = it[1]; polys.append(([tuple(q.ul), tuple(q.ur), tuple(q.lr), tuple(q.ll)], False, True)); continue
            if it[0] == "l":
                pts, curve = [tuple(it[1]), tuple(it[2])], False
            else:
                p = np.array([tuple(x) for x in it[1:5]]); t = np.linspace(0, 1, 9)[:, None]
                pts = [tuple(map(float, x)) for x in (1-t)**3*p[0] + 3*(1-t)**2*t*p[1] + 3*(1-t)*t*t*p[2] + t**3*p[3]]
                curve = True
            if cur and np.hypot(cur[0][-1][0] - pts[0][0], cur[0][-1][1] - pts[0][1]) < 0.05:
                cur = (cur[0] + pts[1:], cur[1] or curve)
            else:
                if cur:
                    polys.append((*cur, None))
                cur = (pts, curve)
        if cur:
            polys.append((*cur, None))
        filled, dashed = "f" in d["type"], bool(d.get("dashes")) and d["dashes"] not in ("[] 0", "")
        for pts, curve, closed in polys:
            x0, y0, x1, y1 = _bbox(pts); w, h = x1 - x0, y1 - y0
            if closed is None:
                closed = len(pts) > 2 and (d["closePath"] or np.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 0.05 or d["type"] == "f")
            dark = filled and d.get("fill") and sum(d["fill"]) < 1.5
            if dark and max(w, h) <= 1.5 * u:
                corners = [p for i, p in enumerate(pts) if p not in pts[:i]]
                if not curve and len(corners) == 3:
                    s.arrows.append(corners); continue
                if min(w, h) > 0.6 * max(w, h):
                    s.dots.append(((x0 + x1) / 2, (y0 + y1) / 2, max(w, h) / 2)); continue
            if filled and min(w, h) <= 0.25 * u and max(w, h) > min(w, h) * 3:      # line drawn as a thin bar
                mx, my = (x0 + x1) / 2, (y0 + y1) / 2
                s.segs.append((x0, my, x1, my, False) if w > h else (mx, y0, mx, y1, False)); continue
            if closed and min(w, h) >= u:
                s.boxes.append(pts); continue
            for a, b in zip(pts, pts[1:]):
                if a != b:
                    s.segs.append((*a, *b, dashed))
    _boxes_from_lines(s, u)
    return s


def _boxes_from_lines(s, u):
    """Boxes drawn as four separate lines."""
    k = lambda *v: tuple(round(x) for x in v)
    H, V = {}, defaultdict(list)
    for i, (x0, y0, x1, y1, _) in enumerate(s.segs):
        if abs(y0 - y1) < .05 and abs(x1 - x0) >= u:
            H[i] = (min(x0, x1), y0, max(x0, x1))
        elif abs(x0 - x1) < .05 and abs(y1 - y0) >= u:
            V[k(x0, min(y0, y1), max(y0, y1))].append(i)
    rows, used = defaultdict(list), set()
    for i, (a, y, b) in H.items():
        rows[k(a, b)].append((y, i, a, b))
    for lst in rows.values():
        lst.sort()
        for (y0, i, a, b), (y1, j, _, _) in zip(lst, lst[1:]):
            l, r = V.get(k(a, y0, y1)), V.get(k(b, y0, y1))
            if l and r and not used & {i, j, l[0], r[0]}:
                used |= {i, j, l[0], r[0]}
                s.boxes.append([(a, y0), (b, y0), (b, y1), (a, y1)])
    s.segs = [g for i, g in enumerate(s.segs) if i not in used]


def text_lines(words, u):
    """Join words that sit next to each other."""
    out = []
    for t, b in sorted(words, key=lambda w: (round((w[1][1] + w[1][3]) / u), w[1][0])):
        for ln in reversed(out[-6:]):
            q = ln[1]
            if abs((q[1] + q[3]) - (b[1] + b[3])) < 0.5 * u and -0.2 * u <= b[0] - q[2] < 0.6 * u:
                ln[0] += " " + t; ln[1] = (q[0], min(q[1], b[1]), b[2], max(q[3], b[3])); break
        else:
            out.append([t, tuple(b)])
    return [tuple(x) for x in out]


def _seg_dist(p, s):
    """Distances: points (n, 2) to segments (m, 4) -> (n, m)."""
    a, d = s[:, :2], s[:, 2:4] - s[:, :2]
    L = np.maximum((d ** 2).sum(1), 1e-9)
    v = p[:, None] - a[None]
    t = np.clip((v * d[None]).sum(2) / L, 0, 1)
    return np.hypot(*np.moveaxis(v - t[..., None] * d[None], 2, 0))


def build(s, tol=None):
    n = Netlist()
    u = unit(s.words)
    tol = tol or 0.12 * u
    if not s.segs or not s.boxes:
        return n
    # frames: shapes that hold other shapes are not blocks
    bb = [_bbox(p) for p in s.boxes]
    order = sorted({tuple(round(v, 1) for v in b): i for i, b in enumerate(bb)}.values())
    B = np.array([bb[i] for i in order])
    keep = [i for i, b in zip(order, B) if not np.any(
        (B[:, 0] > b[0] + tol) & (B[:, 1] > b[1] + tol) & (B[:, 2] < b[2] - tol) & (B[:, 3] < b[3] - tol))]
    polys, bb = [s.boxes[i] for i in keep], [bb[i] for i in keep]
    if not polys:
        return n

    lines = text_lines(s.words, u)
    # lines ruled across a single box (title blocks, tables) are not wires
    def ruled(g):
        m = ((g[0] + g[2]) / 2, (g[1] + g[3]) / 2)
        return any(q[0] + tol < m[0] < q[2] - tol and q[1] + tol < m[1] < q[3] - tol and
                   all(q[0] - tol <= g[i] <= q[2] + tol and q[1] - tol <= g[i + 1] <= q[3] + tol for i in (0, 2))
                   for q in bb)
    s = Shapes([g for g in s.segs if not ruled(g)], s.boxes, s.dots, s.arrows, s.words)
    if not s.segs:
        return n
    # ---- wires -> nets
    S = np.array([g[:4] for g in s.segs], float)
    parent = list(range(len(S)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]; i = parent[i]
        return i
    ends = np.vstack([S[:, :2], S[:, 2:4]])
    touch = _seg_dist(ends, S) <= tol
    for e, j in zip(*np.nonzero(touch)):
        parent[find(e % len(S))] = find(int(j))
    if s.dots:
        D = np.array(s.dots, float)
        near = _seg_dist(D[:, :2], S) <= np.maximum(D[:, 2:3] * 0.6, tol)
        for row in near:
            js = np.nonzero(row)[0]
            for j in js[1:]:
                parent[find(int(j))] = find(int(js[0]))
    # ---- where nets meet blocks
    edges, owner = [], []
    for k, p in enumerate(polys):
        for a, b in zip(p, p[1:] + p[:1]):
            if a != b:
                edges.append((*a, *b)); owner.append(k)
    E, owner = np.array(edges, float), np.array(owner)
    dist = _seg_dist(ends, E)
    hit = dist.min(1) <= 2 * tol
    pins = defaultdict(dict)                       # net -> {(block, rounded point): [point, arrow]}

    def add(net, k, pt, arrow):
        for (kk, q), rec in pins[net].items():
            if kk == k and abs(q[0] - pt[0]) + abs(q[1] - pt[1]) < 0.4 * u:
                rec[1] |= arrow; return
        pins[net][k, tuple(pt)] = [tuple(pt), arrow]
    arrow_end = np.zeros(len(ends), bool)
    for tri in s.arrows:
        T = np.array(tri, float)
        x0, y0, x1, y1 = *(T.min(0) - tol), *(T.max(0) + tol)
        inside = np.nonzero((ends[:, 0] >= x0) & (ends[:, 0] <= x1) & (ends[:, 1] >= y0) & (ends[:, 1] <= y1))[0]
        if not len(inside):
            continue
        arrow_end[inside] = True
        d = _seg_dist(T, E); c, e = np.unravel_index(d.argmin(), d.shape)
        if d[c, e] <= 3 * tol:
            add(find(int(inside[0]) % len(S)), int(owner[e]), T[c], True)
    for e in np.nonzero(hit)[0]:
        add(find(int(e) % len(S)), int(owner[dist[e].argmin()]), ends[e], False)

    # ---- names
    def inside(b, box):
        x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return box[0] < x < box[2] and box[1] < y < box[3]
    home, held = {}, defaultdict(list)
    for i, (_, b) in enumerate(lines):
        ks = [k for k, q in enumerate(bb) if inside(b, q)]
        if ks:
            home[i] = min(ks, key=lambda k: (bb[k][2] - bb[k][0]) * (bb[k][3] - bb[k][1])); held[home[i]].append(i)
    free = [i for i in range(len(lines)) if i not in home]
    # a text line used as a wire-end label must not also be a block title
    stub = {}
    lone = touch.sum(1) - 1 == 0                   # touches only its own segment
    if s.dots:
        lone &= _seg_dist(ends, np.hstack([D[:, :2], D[:, :2]])).min(1) > D[:, 2].max()
    lone &= ~hit & ~arrow_end
    for e in np.nonzero(lone)[0]:
        x, y = ends[e]
        o = S[e % len(S)][[2, 3]] if e < len(S) else S[e % len(S)][[0, 1]]
        dx, dy = np.sign(np.round(x - o[0], 1)), np.sign(np.round(y - o[1], 1))
        best = None
        for i in free:
            b = lines[i][1]
            gx, gy = max(b[0] - x, x - b[2], 0), max(b[1] - y, y - b[3], 0)
            ahead = ((b[0] + b[2]) / 2 - x) * dx >= 0 and ((b[1] + b[3]) / 2 - y) * dy >= 0
            if ahead and gx + gy <= u and (best is None or gx + gy < best[0]):
                best = (gx + gy, i)
        if best:
            stub[int(e)] = best[1]
    taken = set(stub.values())
    above = {}
    for i in free:
        if i in taken:
            continue
        b = lines[i][1]; cx = (b[0] + b[2]) / 2
        for k, q in enumerate(bb):
            gap = q[1] - (b[1] + b[3]) / 2
            if abs(cx - (q[0] + q[2]) / 2) <= max(0.25 * (q[2] - q[0]), 0.5 * u) and 0 <= gap <= 1.7 * u:
                if k not in above or gap < above[k][0]:
                    above[k] = (gap, i)
    side_of, pin_text, pin_lines = {}, {}, set()
    for net, ps in pins.items():
        for (k, q), (pt, _) in ps.items():
            b = bb[k]
            side = min((("left", abs(pt[0] - b[0])), ("right", abs(pt[0] - b[2])),
                        ("top", abs(pt[1] - b[1])), ("bottom", abs(pt[1] - b[3]))), key=lambda t: t[1])[0]
            side_of[k, q] = side
            best = None
            for i in held[k] if len(held[k]) > 1 or k in above else []:    # a lone text is the name
                t = lines[i][1]
                m = {"left": t[0] - b[0], "right": b[2] - t[2], "top": t[1] - b[1], "bottom": b[3] - t[3]}
                other = m[{"left": "right", "right": "left", "top": "bottom", "bottom": "top"}[side]]
                if side in ("left", "right"):
                    off = abs((t[1] + t[3]) / 2 - pt[1])
                else:
                    off = abs((t[0] + t[2]) / 2 - pt[0])
                if off <= 0.6 * u and m[side] < 0.6 * other and m[side] < 2 * u and (best is None or off < best[0]):
                    best = (off, i)
            if best:
                pin_text[k, q] = lines[best[1]][0]; pin_lines.add(best[1])
    names, count = {}, Counter()
    blocks = {}
    for k in sorted(range(len(bb)), key=lambda k: (round(bb[k][1] / u), bb[k][0])):
        txt = [lines[i][0] for i in sorted(held[k], key=lambda i: (lines[i][1][1], lines[i][1][0])) if i not in pin_lines]
        first = [lines[i][1] for i in held[k] if i not in pin_lines and lines[i][0] == (txt or [None])[0]]
        titled = first and (first[0][1] + first[0][3]) / 2 < bb[k][1] + 0.35 * (bb[k][3] - bb[k][1])
        name = lines[above[k][1]][0] if k in above and not titled else (txt.pop(0) if txt else "(unnamed)")
        count[name] += 1
        names[k] = name if count[name] == 1 else f"{name} #{count[name]}"
        blocks[k] = Block(names[k], txt, bb[k])
    # unnamed pins: in / out / in1, in2 ... by position
    groups = defaultdict(list)
    for (k, q), side in side_of.items():
        if (k, q) not in pin_text:
            groups[k, side].append(q)
    word = {"left": "in", "right": "out", "top": "top", "bottom": "bottom"}
    for (k, side), qs in groups.items():
        qs.sort(key=lambda q: q[1] if side in ("left", "right") else q[0])
        for i, q in enumerate(qs):
            pin_text[k, q] = word[side] + (str(i + 1) if len(qs) > 1 else "")
    # ---- direction
    label = defaultdict(list)
    for e, i in stub.items():
        label[find(e % len(S))].append(lines[i][0])
    dashed = defaultdict(list)
    length = np.hypot(S[:, 2] - S[:, 0], S[:, 3] - S[:, 1])
    total = Counter()
    for i, g in enumerate(s.segs):
        dashed[find(i)].append(g[4]); total[find(i)] += length[i]
    for net in {find(i) for i in range(len(S))}:
        ps, src, dst = pins.get(net, {}), [], []
        for key, (_, arrow) in ps.items():
            (dst if arrow or side_of[key] != "right" else src).append(key)
        if not src and not label[net] and len(dst) > 1:     # no clear driver: use one without an arrow
            loose = [k for k in dst if not ps[k][1]]
            if len(loose) == 1:
                src = loose; dst.remove(loose[0])
        if total[net] > 2 * u and ps:
            n.nets += 1
            if not (src or label[net]) or not (dst or label[net]):
                n.untraced += 1
        for k, q in ps:
            blocks[k].pins[pin_text[k, q]] = side_of[k, q]
        src = [(k, q) for k, q in src if not any(k == j and pin_text[k, q] == pin_text[j, r] for j, r in dst)]
        sources = frozenset([f"{names[k]}.{pin_text[k, q]}" for k, q in src] or label[net])
        for k, q in dst:
            n.wires[names[k], pin_text[k, q]] = (sources, any(dashed[net]))
        if src and label[net]:
            for t in label[net]:
                n.wires[t, "label"] = (sources, any(dashed[net]))
    n.blocks = {b.name: b for b in blocks.values()}
    return n


# ---------------------------------------------------------------- comparing two netlists
def _rename_map(a, b):
    """Old block name -> new name, for blocks whose surroundings stayed the same."""
    gone = [x for x in a.blocks if x not in b.blocks]
    new = [x for x in b.blocks if x not in a.blocks]
    if not gone or not new:
        return {}

    def around(n, names):
        out = {x: Counter() for x in names}
        for (k, pin), (src, _) in n.wires.items():
            for t in src:
                f, _, fp = t.rpartition(".")
                if k in out:
                    out[k][pin, t] += 1
                if f in out:
                    out[f][fp, k, pin] += 1
        return out
    wa, wb, sc = around(a, gone), around(b, new), []
    for i, x in enumerate(gone):
        for j, y in enumerate(new):
            top = max(sum(wa[x].values()), sum(wb[y].values()))
            if top and (v := sum((wa[x] & wb[y]).values()) / top) >= 0.5:
                sc.append((v, i, j))
    out, ui, uj = {}, set(), set()
    for v, i, j in sorted(sc, reverse=True):
        if i not in ui and j not in uj:
            ui.add(i); uj.add(j); out[gone[i]] = new[j]
    return out


def compare(a, b):
    """[(what, old, new)] in plain words."""
    out, ren = [], _rename_map(a, b)
    for x, y in ren.items():
        out.append((f"block {y}", f"named {x}", f"named {y}"))

    def fix(t):
        f, dot, p = t.rpartition(".")
        return f"{ren[f]}.{p}" if f in ren else t
    old = {(ren.get(k, k), p): (frozenset(map(fix, src)), d) for (k, p), (src, d) in a.wires.items()}
    blocks = {ren.get(k, k): v for k, v in a.blocks.items()}
    say = lambda src: " + ".join(sorted(src)) or "(no source)"

    def links(n, k):
        i = [f"{p} from {say(s)}" for (x, p), (s, _) in n.wires.items() if x == k]
        o = [f"to {x}.{p}" for (x, p), (s, _) in n.wires.items() if any(t.rpartition(".")[0] == k for t in s)]
        return "; ".join(i + o) or "not connected"
    for k in blocks:
        if k not in b.blocks:
            out.append((f"block {k}", "present: " + links(a, k), "removed"))
    for k in b.blocks:
        if k not in blocks:
            out.append((f"block {k}", "", "added: " + links(b, k)))
    for k, v in blocks.items():
        if k in b.blocks and Counter(v.values) != Counter(b.blocks[k].values):
            pins = set(v.pins) | set(b.blocks[k].pins)      # a pin that lost its wire is told below
            x, y = (Counter(t for t in w if t not in pins) for w in (v.values, b.blocks[k].values))
            if x != y:
                out.append((f"text in {k}", ", ".join((x - y).elements()), ", ".join((y - x).elements())))
    for key in list(old) + [k for k in b.wires if k not in old]:
        k, p = key
        x, y = old.get(key), b.wires.get(key)
        if x == y or (x is None and k not in blocks and k in b.blocks) or (y is None and k in blocks and k not in b.blocks):
            continue                                       # already told with the block itself
        what = f"wire into {k}.{p}" if p != "label" else f"wire to {k}"
        if x is None or y is None or x[0] != y[0]:
            out.append((what, "from " + say(x[0]) if x else "not connected", "from " + say(y[0]) if y else "not connected"))
        elif x[1] != y[1]:
            st = lambda d: "dashed" if d else "solid"
            out.append((what, f"{st(x[1])} line from {say(x[0])}", f"{st(y[1])} line from {say(y[0])}"))
    return out
