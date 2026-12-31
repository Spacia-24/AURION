"""Schematic layout: columns of blocks, orthogonal nets, no two nets ever share a line."""
import copy, heapq
from dataclasses import dataclass, field
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth as sw

PITCH, TRACK = 10, 6
FONT, BOLD = "Helvetica", "Helvetica-Bold"


@dataclass
class Node:
    id: str
    col: int
    kind: str                     # block | mux | div | icg | in | out | pll
    title: str
    sub: str = ""
    ins: list = field(default_factory=list)
    outs: list = field(default_factory=list)
    net: dict = field(default_factory=dict)       # output pin -> net name
    sel: str = ""                 # select / enable signal
    y: float = 0

    @property
    def top(self):
        return {"mux": 12, "div": 9, "icg": 9, "in": 0, "out": 0}.get(self.kind, 21 if self.sub else 15)

    @property
    def h(self):
        n = max(len(self.ins), len(self.outs), 1)
        return {"in": 14, "out": 14, "div": self.top + 22, "icg": self.top + 24}.get(
            self.kind, self.top + n * PITCH + 4)

    @property
    def foot(self):               # room for the select label below the shape
        return 13 if self.sel else 3

    @property
    def w(self):
        if self.kind in ("in", "out"):
            return max(74, sw(self.title, FONT, 6) + 20)
        return {"mux": 30, "div": 36, "icg": 40}.get(
            self.kind, max(96, sw(self.title, BOLD, 7) + 14, sw(self.sub, FONT, 5.4) + 10))

    @property
    def span(self):              # shape plus the labels above and below it
        t = sw(self.title, BOLD, 5.6) if self.kind in ("mux", "div", "icg") else 0
        return max(self.w, t + 6, sw(self.sel, FONT, 4.8) + 6 if self.sel else 0)

    def pin(self, name, out):
        pins = self.outs if out else self.ins
        i, n, m = pins.index(name), len(pins), max(len(self.ins), len(self.outs))
        if self.kind in ("in", "out"):
            return self.y + 7
        if self.kind in ("div", "icg"):
            return self.y + self.top + 11
        return self.y + self.top + PITCH / 2 + 2 + (i + (m - n) / 2) * PITCH


@dataclass
class Sheet:
    title: str
    nodes: list
    wires: dict                   # "node.pin" (input) -> ("node.pin" (output), style)
    heads: list
    gap: float = 8
    height: float = 0
    top_cols: tuple = ()          # columns packed at the top instead of spread
    stable: bool = True           # False: v2 is re-laid-out, so things shift

    def node(self, i):
        return next(n for n in self.nodes if n.id == i)


def union(a, b):
    nodes = list(copy.deepcopy(b.nodes)); have = {n.id for n in nodes}
    for k, n in enumerate(a.nodes):
        if n.id not in have:
            prev = a.nodes[k - 1].id if k else None
            at = next((i + 1 for i, m in enumerate(nodes) if m.id == prev), 0)
            nodes.insert(at, copy.deepcopy(n)); have.add(n.id)
    return nodes


class Cycle(Exception):
    pass


def layout(nodes, versions, sheet):
    """Retry with small nudges until every channel can be routed without shared lines."""
    nudge = {}
    for n in range(400):
        try:
            return _layout(copy.deepcopy(nodes), versions, sheet, nudge)
        except Cycle as e:
            k = e.args[0][n % len(e.args[0])]
            nudge[k] = nudge.get(k, 0) + 3.2
            if nudge[k] > 8:
                nudge[k] = -3.2 if nudge[k] < 11 else 0
    raise RuntimeError("could not route " + sheet.title)


def _layout(nodes, versions, sheet, nudge):
    """versions: list of wire dicts that must all fit the same geometry."""
    ncol = max(n.col for n in nodes) + 1
    cols = [[n for n in nodes if n.col == c] for c in range(ncol)]
    need = [sum(n.h + n.foot + (4 if n.kind in ("mux", "div", "icg") else 0) + sheet.gap for n in c) for c in cols]
    H = max(sheet.height, max(need))
    by = {n.id: n for n in nodes}
    blocked = []
    for c, ns in enumerate(cols):
        extra = 0 if c in sheet.top_cols else (H - need[c]) / max(1, len(ns))
        y, b = 0, []
        for n in ns:
            y += extra / 2 + sheet.gap / 2
            n.y = round(y + nudge.get(n.id, 0), 2)
            b.append((n.y - 2.5, n.y + n.h + n.foot))
            y += n.h + n.foot + sheet.gap / 2 + extra / 2 + (4 if n.kind in ("mux", "div", "icg") else 0)
        blocked.append(b)
    # straighten: line a block up with the block that drives it, when there is room
    fan = {}
    for wires in versions[-1:]:
        for s, _ in wires.values():
            fan[s] = fan.get(s, 0) + 1
    for c in range(1, ncol):
        ns = cols[c]
        for i, n in enumerate(ns):
            for q in n.ins:
                s = versions[-1].get(f"{n.id}.{q}", ("",))[0]
                if not s or n.id in nudge:
                    continue
                m, o = s.rsplit(".", 1)
                if by[m].col == c - 1 and fan[s] == 1:
                    y = n.y + by[m].pin(o, True) - n.pin(q, False)
                    lo = blocked[c][i - 1][1] + 5 if i else -20
                    hi = blocked[c][i + 1][0] - 5 if i + 1 < len(ns) else H + 20
                    y = min(max(y, lo + 2.5), hi - n.h - n.foot)
                    n.y = round(y, 2); blocked[c][i] = (n.y - 2.5, n.y + n.h + n.foot)
                    break
    nets = {}
    for v, wires in enumerate(versions):
        for dst, (src, _) in wires.items():
            nets.setdefault(src, []).append((dst, v))

    def pos(p, out):
        i, q = p.rsplit(".", 1)
        return by[i].col, by[i].pin(q, out)
    lanes, taken = {}, [[] for _ in cols]
    order = sorted(nets, key=lambda s: pos(s, True))
    for s in order:
        c0, y0 = pos(s, True)
        ds = [pos(d, False) for d, _ in nets[s]]
        last = max(c for c, _ in ds)
        for c in range(c0 + 1, last):
            ahead = sorted(y for k, y in ds if k > c)
            goal = lanes.get((s, c - 1), y0) * .5 + ahead[len(ahead) // 2] * .5 + nudge.get((s, c), 0)
            best = None
            k = 0
            while best is None:
                for y in {goal + k, goal - k}:
                    if y < -30 or y > H + 30:
                        continue
                    if all(not (a - 3 < y < b + 3) for a, b in blocked[c]) and all(abs(y - t) >= 5 for t in taken[c]):
                        best = y; break
                k += .5
                if k > H + 100:
                    raise RuntimeError(f"no lane for {s} in column {c}")
            lanes[s, c] = round(best, 2); taken[c].append(best)
    # channels
    chans = []
    for c in range(ncol - 1):
        items = {}
        for s in order:
            c0, y0 = pos(s, True)
            if c0 > c:
                continue
            outs = {}
            for d, v in nets[s]:
                k, y = pos(d, False)
                if k == c + 1:
                    outs.setdefault(y, set()).add(v)
                elif k > c + 1:
                    outs.setdefault(lanes[s, c + 1], set()).add(v)
            if outs:
                items[s] = (y0 if c0 == c else lanes[s, c], outs)
        names = list(items)
        succ = {s: set() for s in names}; deg = dict.fromkeys(names, 0)
        for a in names:
            for b in names:
                if a != b and any(abs(items[a][0] - y) < 3 for y in items[b][1]) and b not in succ[a]:
                    succ[a].add(b); deg[b] += 1
        span = lambda s: (min(items[s][0], *items[s][1]), max(items[s][0], *items[s][1]))
        heap = [(span(s)[1] - span(s)[0], s) for s in names if not deg[s]]; heapq.heapify(heap)
        low, tracks, at, done = dict.fromkeys(names, 0), [], {}, 0
        while heap:
            _, s = heapq.heappop(heap); done += 1
            y0, y1 = span(s)
            if y1 - y0 > .01:
                t = low[s]
                while t < len(tracks) and any(y0 - 6 < b and a < y1 + 6 for a, b in tracks[t]):
                    t += 1
                while t >= len(tracks):
                    tracks.append([])
                tracks[t].append((y0, y1)); at[s] = t
            for b in succ[s]:
                low[b] = max(low[b], at.get(s, low[s] - 1) + 1)
                deg[b] -= 1
                if not deg[b]:
                    heapq.heappush(heap, (span(b)[1] - span(b)[0], b))
        if done != len(names):
            raise Cycle([s.rsplit(".", 1)[0] if pos(s, True)[0] == c else (s, c) for s in names if deg[s]])
        label = max([sw(n.net.get(o, ""), FONT, 5) for n in cols[c] for o in n.outs] or [0])
        chans.append((items, at, label + 6, label + 6 + len(tracks) * TRACK + 12))
    x, cx = 0, []
    for c in range(ncol):
        w = max(n.span for n in cols[c]); cx.append((x, w)); x += w + (chans[c][3] if c < ncol - 1 else 0)
    return dict(by=by, cx=cx, chans=chans, lanes=lanes, W=x, H=H, cols=cols)


def draw(c, sheet, L, v, meta, size):
    W, Hp = size
    ox = (W - L["W"]) / 2; oy = 74
    Y = lambda y: Hp - oy - y
    c.setPageSize(size)
    # frame + title block
    c.setLineWidth(1.2); c.rect(18, 18, W - 36, Hp - 36)
    c.setFont(BOLD, 12); c.drawString(32, Hp - 38, sheet.title)
    c.setFont(FONT, 6.5); c.drawString(32, Hp - 49, "Synthetic sample for tool testing. Not a real device.")
    tb = W - 18 - 330
    c.setLineWidth(.8); c.rect(tb, 18, 330, 30); c.line(tb + 190, 18, tb + 190, 48); c.line(tb + 265, 18, tb + 265, 48)
    c.setFont(FONT, 7)
    c.drawString(tb + 6, 36, "XC900 Demo SoC"); c.drawString(tb + 6, 25, meta["doc"])
    c.drawString(tb + 196, 36, "Revision"); c.drawString(tb + 196, 25, meta["rev"])
    c.drawString(tb + 271, 36, "Sheet"); c.drawString(tb + 271, 25, meta["sheet"])
    X = lambda k: (ox + L["cx"][k][0], ox + L["cx"][k][0] + L["cx"][k][1])
    c.setFont(BOLD, 7)
    for k, h in enumerate(sheet.heads):
        c.drawCentredString(sum(X(k)) / 2, Hp - 62, h)
    live = {n.id: n for n in sheet.nodes}
    used = {}
    for d, (s, st) in sheet.wires.items():
        used.setdefault(s, []).append((d, st))
    dash = {s for s, ds in used.items() if any(st == "dash" for _, st in ds)}
    pen = lambda s: (c.setDash(4, 2) if s in dash else c.setDash(), c.setLineWidth(.6))
    for k, (items, at, lab, width) in enumerate(L["chans"]):
        xl, xr = X(k)[1], X(k + 1)[0]
        for s, (yin, outs) in items.items():
            ys = [y for y, vs in outs.items() if v in vs]
            if not ys:
                continue
            pen(s)
            far = [y for y in ys if abs(y - yin) > .01]
            if not far:
                c.line(xl, Y(yin), xr, Y(yin)); continue
            t = xl + lab + 6 + at[s] * TRACK
            lo, hi = min(yin, *ys), max(yin, *ys)
            c.line(xl, Y(yin), t, Y(yin)); c.line(t, Y(lo), t, Y(hi))
            for y in ys:
                c.line(t, Y(y), xr, Y(y))
            for y in {yin, *ys}:
                arms = (y > lo) + (y < hi) + (y == yin) + (y in ys)
                if arms > 2:
                    c.setDash(); c.circle(t, Y(y), 1.5, stroke=0, fill=1); pen(s)
    by = L["by"]
    for (s, k), y in L["lanes"].items():
        if any(by[d.rsplit(".", 1)[0]].col > k for d, _ in used.get(s, [])):
            pen(s); c.line(X(k)[0], Y(y), X(k)[1], Y(y))
    c.setDash()
    for n in sheet.nodes:
        n.y = by[n.id].y
        xl, xr = X(n.col); x0 = (xl + xr) / 2 - n.w / 2; x1 = x0 + n.w; y0, y1 = Y(n.y), Y(n.y + n.h)
        top = n.y + n.top
        in_x, out_x = x0, x1
        c.setLineWidth(.9)
        if n.kind in ("in", "out"):
            p = c.beginPath(); m = (y0 + y1) / 2
            p.moveTo(x0, y0); p.lineTo(x1 - 7, y0); p.lineTo(x1, m); p.lineTo(x1 - 7, y1); p.lineTo(x0, y1); p.close()
            c.drawPath(p); c.setFont(FONT, 6); c.drawCentredString((x0 + x1) / 2 - 3, m - 2.2, n.title)
        elif n.kind == "mux":
            t0, t1 = Y(top - 2), y1
            p = c.beginPath(); p.moveTo(x0, t0); p.lineTo(x1, t0 - 7); p.lineTo(x1, t1 + 7); p.lineTo(x0, t1); p.close()
            c.drawPath(p); c.setFont(BOLD, 5.6); c.drawCentredString((x0 + x1) / 2, y0 - 6, n.title)
            c.setFont(FONT, 5)
            for i, q in enumerate(n.ins):
                c.drawString(x0 + 3, Y(n.pin(q, False)) - 1.8, str(i))
        elif n.kind == "div":
            c.rect(x0, y1, n.w, 22); c.setFont(BOLD, 5.6); c.drawCentredString((x0 + x1) / 2, y0 - 6, n.title)
            c.setFont(BOLD, 7.5); c.drawCentredString((x0 + x1) / 2, y1 + 8, n.sub)
        elif n.kind == "icg":
            t0 = Y(top)
            p = c.beginPath(); p.moveTo(x0, t0); p.lineTo(x1 - 12, t0); p.curveTo(x1, t0, x1, y1, x1 - 12, y1); p.lineTo(x0, y1); p.close()
            c.drawPath(p); c.setFont(BOLD, 5.6); c.drawCentredString((x0 + x1) / 2, y0 - 6, n.title)
            c.setFont(FONT, 6); c.drawCentredString((x0 + x1) / 2 - 3, (t0 + y1) / 2 - 2, "ICG"); out_x = x1 - 3
        else:
            c.rect(x0, y1, n.w, n.h); c.setFont(BOLD, 7); c.drawCentredString((x0 + x1) / 2, y0 - 8, n.title)
            if n.sub:
                c.setFont(FONT, 5.4); c.drawCentredString((x0 + x1) / 2, y0 - 15.5, n.sub)
            c.setFont(FONT, 5)
            for q in n.ins:
                c.drawString(x0 + 3, Y(n.pin(q, False)) - 1.8, q)
            for q in n.outs:
                c.drawRightString(x1 - 3, Y(n.pin(q, True)) - 1.8, q)
        if n.sel:
            c.setLineWidth(.6); mx = (x0 + x1) / 2
            up = 3.5 if n.kind == "mux" else 0
            c.line(mx, y1 + up, mx, y1 - 5); c.setFont(FONT, 4.8); c.drawCentredString(mx, y1 - 10, n.sel)
        for q in n.ins:
            if f"{n.id}.{q}" in sheet.wires:
                y = Y(n.pin(q, False)); src = sheet.wires[f"{n.id}.{q}"][0]
                pen(src); c.line(xl, y, in_x, y); c.setDash()
                if n.kind not in ("in", "out"):
                    p = c.beginPath(); p.moveTo(in_x, y); p.lineTo(in_x - 4, y + 1.8); p.lineTo(in_x - 4, y - 1.8); p.close()
                    c.drawPath(p, stroke=0, fill=1)
        for q in n.outs:
            y = Y(n.pin(q, True)); name = n.net.get(q)
            if f"{n.id}.{q}" in used:
                pen(f"{n.id}.{q}"); c.line(out_x, y, xr, y); c.setDash()
                if name:
                    c.setFont(FONT, 5); c.drawString(xr + 3, y + 1.6, name)
    c.showPage()


def render(path, pairs, v, meta):
    """pairs: [(sheet v1, sheet v2)], v: 0 or 1."""
    c = canvas.Canvas(path, invariant=1); c.setTitle(meta["doc"] + " " + meta["rev"])
    for k, (a, b) in enumerate(pairs):
        s = copy.deepcopy((a, b)[v])
        if a.stable:
            L = layout(union(a, b), [a.wires, b.wires], a)
            Ls = [L]
        else:
            Ls = [layout(copy.deepcopy(x.nodes), [x.wires], x) for x in (a, b)]
            L = Ls[v]
        size = (max(l["W"] for l in Ls) + 90, max(l["H"] for l in Ls) + 74 + 84)
        draw(c, s, L, v if a.stable else 0, {**meta, "sheet": f"{k+1} of {len(pairs)}"}, size)
    c.save()
