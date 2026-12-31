"""Small drawing kit for the test pack. Every wire is drawn from the same call that writes its row in the
answer key, so the key cannot disagree with the picture. Shares no code with the extractor."""
import csv
import math
import pymupdf as fitz

K = (0, 0, 0)
WHITE = (1, 1, 1)
COLS = ["signal", "from_page", "from_block", "from_port", "to_page", "to_block", "to_port", "direction", "case", "width"]


class Box:
    def __init__(self, name, x, y, w, h, page):
        self.name, self.x, self.y, self.w, self.h, self.page = name.replace("\n", " "), x, y, w, h, page
        self.pins = {}


class Clash(Exception):
    """The layout drew something ambiguous, so it is not a fair test."""


class Sheet:
    def __init__(self, doc, w, h, key):
        doc.new_page(width=w, height=h)
        self.doc, self.no, self.key = doc, len(doc), key
        self.wires, self.boxes, self.frames, self.n = [], [], [], 0

    @property
    def pg(self):
        return self.doc[self.no - 1]

    # --- text and shapes ----------------------------------------------------
    def text(self, x, y, t, size=7, align=0, color=K, turn=False, font="helv"):
        w = fitz.get_text_length(t, fontname=font, fontsize=size)
        if turn:
            self.pg.insert_text((x, y + w * align), t, fontsize=size, rotate=90, color=color, fontname=font)
        else:
            self.pg.insert_text((x - w * align, y), t, fontsize=size, color=color, fontname=font)
        return w

    def box(self, name, x, y, w, h, L=(), R=(), T=(), B=(), style="plain", fs=10, fill=None, pin=7, name_at=None, line=1.1, face="R"):
        pg, ink = self.pg, K
        b = Box(name, x, y, w, h, self.no)
        b.slack = 2 + (h * .1 if style == 'mux' else h * .25 if style == 'alu' else 0)      # a mux has slanted top and bottom sides
        b.inset = 2 + (w * .1 if style == "mux" and face in "DU" else 0)
        if style == "shadow":
            pg.draw_rect((x + 4, y + 4, x + w + 4, y + h + 4), color=(.75, .75, .75), fill=(.75, .75, .75), width=0)
            pg.draw_rect((x, y, x + w, y + h), color=K, fill=WHITE, width=line)
        elif style == "round":
            pg.draw_rect((x, y, x + w, y + h), color=K, fill=fill, width=line, radius=.15)
        elif style == "double":
            pg.draw_rect((x, y, x + w, y + h), color=K, width=.8)
            pg.draw_rect((x + 3, y + 3, x + w - 3, y + h - 3), color=K, width=.8)
        elif style == "dark":
            pg.draw_rect((x, y, x + w, y + h), color=fill or (.15, .2, .4), fill=fill or (.15, .2, .4), width=line)
            ink = WHITE
        elif style == "mux":
            u, v = w * .16, h * .16                        # the short side, where the output leaves, points to `face`
            pg.draw_polyline({"R": [(x, y), (x + w, y + v), (x + w, y + h - v), (x, y + h)], "L": [(x, y + v), (x + w, y), (x + w, y + h), (x, y + h - v)],
                              "D": [(x, y), (x + w, y), (x + w - u, y + h), (x + u, y + h)],
                              "U": [(x + u, y), (x + w - u, y), (x + w, y + h), (x, y + h)]}[face], color=K, width=line, closePath=True)
        elif style == "buf":
            pg.draw_polyline([(x, y), (x + w, y + h / 2), (x, y + h)], color=K, width=line, closePath=True)
        elif style == "alu":
            pg.draw_polyline([(x, y), (x + w, y + h * .25), (x + w, y + h * .75), (x, y + h), (x, y + h * .6), (x + w * .2, y + h * .5),
                              (x, y + h * .4)], color=K, width=line, closePath=True)
        elif style == "circle":
            pg.draw_circle((x + w / 2, y + h / 2), w / 2, color=K, width=line)
        elif style == "and":
            s = pg.new_shape()
            s.draw_line((x + w / 2, y + h), (x, y + h))
            s.draw_line((x, y + h), (x, y))
            s.draw_line((x, y), (x + w / 2, y))
            c = .5523
            s.draw_bezier((x + w / 2, y), (x + w / 2 + w / 2 * c, y), (x + w, y + h / 2 - h / 2 * c), (x + w, y + h / 2))
            s.draw_bezier((x + w, y + h / 2), (x + w, y + h / 2 + h / 2 * c), (x + w / 2 + w / 2 * c, y + h), (x + w / 2, y + h))
            s.finish(color=K, width=line, closePath=True)
            s.commit()
        elif style == "dashedframe":
            pg.draw_rect((x, y, x + w, y + h), color=(.3, .3, .3), width=.9, dashes="[5 3] 0")
        else:
            pg.draw_rect((x, y, x + w, y + h), color=K, fill=fill, width=line)
        frame = style in ("frame", "dashedframe")
        inset = 4 if style == "double" else 0
        lines = name.split("\n") if name else []
        for i, t in enumerate(lines):
            if isinstance(name_at, tuple):
                self.text(*name_at, t, fs)
            elif frame:
                self.text(x + 8, y + 14, t, fs, color=ink)
            elif name_at == "above":
                self.text(x + w / 2, y - 6, t, fs, .5)
            elif name_at == "below":
                self.text(x + w / 2, y + h + 11, t, fs, .5)
            else:
                self.text(x + w / 2, y + h / 2 + fs * .35 + (i - (len(lines) - 1) / 2) * (fs + 2), t, fs, .5, ink)
        for side, names in (("L", L), ("R", R), ("T", T), ("B", B)):
            for i, p in enumerate(names):
                f = (i + 1) / (len(names) + 1)
                show = p[0] not in "~="
                if side in "LR":
                    px, py = (x if side == "L" else x + w), y + h * f
                    if style == "mux" and face in "DU":
                        px += w * .16 * (f if face == "D" else 1 - f) * (1 if side == "L" else -1)
                    if show:
                        self.text(px + (4 + inset) * (1 if side == "L" else -1), py + pin * .35, p, pin, 0 if side == "L" else 1, ink)
                else:
                    px, py = x + w * f, (y if side == "T" else y + h)
                    if style == "mux" and face in "RL":
                        py += h * .16 * (f if face == "R" else 1 - f) * (1 if side == "T" else -1)
                    if style == "alu":
                        py = y + h * (1 - .25 * f)
                    if show:
                        self.text(px, py + (pin + 2 + inset if side == "T" else -4 - inset - (h * .08 if style == "mux" else 0)), p, pin, .5, ink)
                b.pins[p] = (px, py, side)
        (self.frames if frame else self.boxes).append(b)
        return b

    def ext(self, t, x, y, side, size=7):
        """A signal name at the open end of a wire. `side` is where the wire leaves the name."""
        b = Box("(external)", x, y, 0, 0, self.no)
        b.slack = 0
        b.pins[t] = (x, y, side)
        if side in "LR":
            self.text(x + (-4 if side == "R" else 4), y + size * .35, t, size, 1 if side == "R" else 0)
        else:
            self.text(x, y + (-4 if side == "B" else size + 2), t, size, .5)
        return b, t

    # --- wires ----------------------------------------------------------------
    def head(self, x, y, dx, dy, style="solid", size=8, color=K, width=1):
        a = (x - size * dx - size * .44 * dy, y - size * dy + size * .44 * dx)
        b = (x - size * dx + size * .44 * dy, y - size * dy - size * .44 * dx)
        if style == "open":
            self.pg.draw_line((x, y), a, color=color, width=width)
            self.pg.draw_line((x, y), b, color=color, width=width)
        else:
            self.pg.draw_polyline([(x, y), a, b], color=color, fill=color, width=.3, closePath=True)

    def dot(self, x, y, r=2.8, color=K):
        self.pg.draw_circle((x, y), r, color=color, fill=color)

    def _route(self, a, b, via, up):
        """Corner points from a to b. `via` alternates x, y, x ... (y, x, y ... when the wire leaves upwards or downwards)."""
        pts, along_x = [a[:2]], not up
        for v in via:
            x, y = pts[-1]
            pts.append((v, y) if along_x else (x, v))
            along_x = not along_x
        x, y = pts[-1]
        if abs(x - b[0]) > .01 and abs(y - b[1]) > .01:
            pts.append((b[0], y) if along_x else (x, b[1]))
        pts.append(b[:2])
        return [p for i, p in enumerate(pts) if i == 0 or math.dist(p, pts[i - 1]) > .01]

    def _hops(self, p, q):
        """x or y positions where this straight run crosses a wire already drawn."""
        out = []
        for segs, _ in self.wires:
            for (ax, ay), (bx, by) in segs:
                if abs(p[1] - q[1]) < .01 and abs(ax - bx) < .01 and min(p[0], q[0]) + 6 < ax < max(p[0], q[0]) - 6 and \
                        min(ay, by) + .5 < p[1] < max(ay, by) - .5:
                    out.append(ax)
        return sorted(set(out))

    def line(self, pts, color=K, width=1, dash=None, hop=False):
        for p, q in zip(pts, pts[1:]):
            cuts = self._hops(p, q) if hop else []
            cuts = [c for i, c in enumerate(cuts) if i == 0 or c - cuts[i - 1] > 9]
            if q[0] < p[0]:
                cuts = cuts[::-1]
            d, at = (4 if q[0] > p[0] else -4), p
            for c in cuts:
                y = p[1]
                self.pg.draw_line(at, (c - d, y), color=color, width=width)
                self.pg.draw_bezier((c - d, y), (c - d, y - 5.4), (c + d, y - 5.4), (c + d, y), color=color, width=width)
                at = (c + d, y)
            self.pg.draw_line(at, q, color=color, width=width, dashes=dash)

    def net(self, signal, src, dsts, case, via=(), arrow="solid", back=False, dash=None, color=K, width=1, label="src", hop=False,
            dots=True, slash=None, key=True, size=7, gap=5, says=None, small=False):
        """One signal from src=(box, pin) to one or more (box, pin). Several sinks share a trunk at x = via[0]."""
        dsts = [dsts] if isinstance(dsts, tuple) else dsts
        a, ends = src[0].pins[src[1]], [d[0].pins[d[1]] for d in dsts]
        up = a[2] in "TB"
        segs = []
        if len(ends) == 1:
            pts = self._route(a, ends[0], list(via), up)
            segs = list(zip(pts, pts[1:]))
            paths = [pts]
        else:
            tx = via[0]
            ys = sorted([a[1]] + [e[1] for e in ends])
            paths = [[a[:2], (tx, a[1])], [(tx, ys[0]), (tx, ys[-1])]] + [[(tx, e[1]), e[:2]] for e in ends]
            segs = [(p[0], p[1]) for p in paths]
            if dots:
                for y in sorted({a[1], *(e[1] for e in ends)}):
                    if ys[0] < y < ys[-1]:
                        self.dot(tx, y, color=color)
        for p in paths:
            self.line(p, color, width, dash, hop)
        tails = [p for p in paths if p[-1] in [e[:2] for e in ends]]
        if arrow:
            for p in tails:
                L = math.dist(p[-2], p[-1])
                self.head(*p[-1], (p[-1][0] - p[-2][0]) / L, (p[-1][1] - p[-2][1]) / L, arrow, 4.5 if small else 8 if width < 2 else 12, color, width)
            if back:
                p, q = paths[0][0], paths[0][1]
                L = math.dist(p, q)
                self.head(*p, (p[0] - q[0]) / L, (p[1] - q[1]) / L, arrow, 8 if width < 2 else 12, color, width)
        p, q = paths[0][0], paths[0][1]
        name = signal
        if label == "src":
            if up:
                self.text(p[0] + 4, p[1] + (-9 if q[1] < p[1] else 15), signal, size)
            else:
                self.text(p[0] + (gap + 10 * back) * (1 if q[0] > p[0] else -1), p[1] - 3.5 - (width - 1) / 2, signal, size, 0 if q[0] > p[0] else 1)
        elif label == "dst":
            p, q = tails[0][-1], tails[0][-2]
            self.text(p[0] + (-12 if q[0] < p[0] else 12), p[1] - 4.5, signal, size, 1 if q[0] < p[0] else 0)
        elif label == "inline":                             # name sits in a white gap in the wire
            i = max(range(len(paths[0]) - 1), key=lambda i: abs(paths[0][i][0] - paths[0][i + 1][0]))
            (x0, y), (x1, _) = paths[0][i], paths[0][i + 1]
            w, m = fitz.get_text_length(signal, fontsize=size), (x0 + x1) / 2
            self.pg.draw_rect((m - w / 2 - 2, y - 5, m + w / 2 + 2, y + 5), color=WHITE, fill=WHITE, width=0)
            self.text(m, y + 2.5, signal, size, .5)
        elif label is None:
            name = ""
        # label "end": the signal is named by the text at the open end of its wire
        if slash:
            m = p[0] + (q[0] - p[0]) * .72
            self.pg.draw_line((m - 3, p[1] + 5), (m + 3, p[1] - 5), color=color, width=.8)
            self.text(m + 4, p[1] + 9, slash, 6)
        for t in tails if small else ():                   # dense style: slash right behind the arrowhead, number up and left of it
            (ax, ay), (x, y) = t[-2], t[-1]
            x -= 9 if x > ax else -9
            self.pg.draw_line((x - 2, y + 3.2), (x + 2, y - 3.2), color=color, width=.6)
            self.text(x - 2, y - 2, small, 4.8, 1)
        if min(math.dist(*q) for q in segs) < 4:
            raise Clash(f"{signal} {src[0].name} to {dsts[0][0].name} has a kink too small to see: {segs}")
        self.wires.append((segs, signal or f"~{len(self.wires)}"))
        if key:
            for d in dsts:
                self.row(name, src, d, says or ("both ways" if back else "forward" if arrow else "unknown"), case, slash or small)
        return paths

    def row(self, signal, src, dst, direction, case, width=None):
        port = lambda p: "" if p.startswith("~") else f"({p[1:]})" if p.startswith("=") else p     # "=select": no name printed
        self.key.append(dict(zip(COLS, [signal, src[0].page, src[0].name, port(src[1]), dst[0].page, dst[0].name, port(dst[1]), direction, case, width or ""])))

    def stub(self, box, pin, length, arrow_out=True, dy=0):
        """A wire leaving a block towards a connector. Returns where the connector goes."""
        x, y, side = box.pins[pin]
        e = x + length if side == "R" else x - length
        self.line([(x, y), (e, y)])
        if arrow_out:
            self.head(e, y, 1 if side == "R" else -1, 0)
        else:
            self.head(x, y, 1 if side == "L" else -1, 0)
        self.wires.append(([((x, y), (e, y))], f"~{len(self.wires)}"))
        return e, y

    def flag(self, x, y, t, left=False):
        w = fitz.get_text_length(t, fontsize=7) + 18
        x0 = x - w if left else x
        self.pg.draw_polyline([(x0, y - 8), (x0 + w - 8, y - 8), (x0 + w, y), (x0 + w - 8, y + 8), (x0, y + 8)], color=K, width=1, closePath=True)
        self.text(x0 + 5, y + 2.5, t, 7)

    # --- is the drawing itself unambiguous? -------------------------------------
    def check(self):
        T = 5.0
        flat = [(s, n) for segs, n in self.wires for s in segs]
        for i, (s, n) in enumerate(flat):
            for t, m in flat[i + 1:]:
                if n == m:
                    continue
                for p in (*s, *t):
                    u = t if p in s else s
                    if _far(p, u) < T:
                        raise Clash(f"page {self.no}: {n} touches {m} at {p}")
            for b in self.boxes:
                (x0, y0), (x1, y1) = s
                if min(x0, x1) < b.x + b.w - b.inset and max(x0, x1) > b.x + b.inset and min(y0, y1) < b.y + b.h - b.slack and max(y0, y1) > b.y + b.slack:
                    raise Clash(f"page {self.no}: {n} runs through {b.name}")


def _far(p, s):
    (x0, y0), (x1, y1) = s
    L = (x1 - x0) ** 2 + (y1 - y0) ** 2 or 1e-9
    t = max(0, min(1, ((p[0] - x0) * (x1 - x0) + (p[1] - y0) * (y1 - y0)) / L))
    return math.hypot(x0 + t * (x1 - x0) - p[0], y0 + t * (y1 - y0) - p[1])


def write_key(path, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, COLS)
        w.writeheader()
        w.writerows(rows)
