"""A harder two-page spec: port names, muxes, dark blocks, slanted and dashed wires, turned labels and
signals that continue on the other page. Returns the true list (signal, block, port, block, port).
Uses only PyMuPDF drawing calls; shares no code with the extractor."""
import math
import random
import cv2
import numpy as np
import pymupdf as fitz

BW, BH, GX, GY, PITCH = 150, 90, 230, 90, 14
BASE = "UART SPI I2C DMA GPIO TIMER ADC PWM CAN USB ETH SRAM ROM INTC PLL RTC WDT MMC AES SHA".split()
OUT = "tx_o irq_o clk_o data_o ack_o valid_o rdata_o gnt_o".split()
IN = "rx_i en_i rst_ni req_i addr_i wdata_i sel_i ready_i".split()
K = (0, 0, 0)


def make(path, rows=(10, 10), nets=24, seed=1, styles=("solid", "solid", "dashed", "slanted"), blocks=("plain", "plain", "dark", "mux"),
         turned=.4, cross=5):
    rnd = random.Random(seed)
    doc, truth, where, sig = fitz.open(), [], {}, 0
    P, n = [], 0
    X = lambda c: GX + c * (BW + GX)
    Y = lambda r: 90 + r * (BH + GY)
    py_out, py_in = (lambda r, k: Y(r) + 17 + 26 * k), (lambda r, k: Y(r) + 27 + 26 * k)
    for R in rows:
        doc.new_page(width=4 * GX + 3 * BW, height=60 + R * (BH + GY) + 60)
        names, ports = {}, {}
        for r in range(R):
            for c in range(3):
                names[r, c] = f"{BASE[n % len(BASE)]}_{n // len(BASE)}"
                ports[r, c] = rnd.sample(OUT, 3), rnd.sample(IN, 3)
                where[names[r, c]] = (len(P) + 1, X(c), Y(r))
                n += 1
        P.append({"names": names, "ports": ports, "R": R, "points": [], "boxes": [],
                  "out": [(r, c, k) for r in range(R) for c in range(3) for k in range(3)],
                  "in": [(r, c, k) for r in range(R) for c in range(3) for k in range(3)], "use": {}})

    def text(pg, x, y, t, size, turn=False, color=K, align=0):
        w = fitz.get_text_length(t, fontsize=size)
        x -= w * align
        pg.insert_text((x, y), t, fontsize=size, rotate=90 if turn else 0, color=color)
        return (x - size, y - w, x + 2, y) if turn else (x, y - size, x + w, y + 2)

    for i, q in enumerate(P):
        pg = doc[i]
        for (r, c), nm in q["names"].items():
            x, y, kind = X(c), Y(r), rnd.choice(blocks)
            ink = K
            if kind == "mux":
                pg.draw_polyline([(x, y), (x + BW, y + 10), (x + BW, y + BH - 10), (x, y + BH)], color=K, width=1.2, closePath=True)
            elif kind == "dark":
                fill, ink = rnd.choice([((.1, .2, .45), (1, 1, 1)), ((.35, .35, .35), (1, 1, 1)), ((.55, .6, .65), K)])
                pg.draw_rect((x, y, x + BW, y + BH), color=fill, fill=fill, width=1)
            else:
                pg.draw_rect((x, y, x + BW, y + BH), color=K, width=1.2)
            text(pg, x + BW / 2, y + BH / 2 + 4, nm, 11, color=ink, align=.5)
            for k in range(3):
                text(pg, x + 5, py_in(r, k) + 2.5, q["ports"][r, c][1][k], 7, color=ink)
                text(pg, x + BW - 5, py_out(r, k) + 2.5, q["ports"][r, c][0][k], 7, color=ink, align=1)

    def arrow(pg, x, y, dx=1, dy=0):
        a, b = (x - 8 * dx - 3.5 * dy, y - 8 * dy + 3.5 * dx), (x - 8 * dx + 3.5 * dy, y - 8 * dy - 3.5 * dx)
        pg.draw_polyline([(x, y), a, b], color=K, fill=K, width=.3, closePath=True)

    def add(sname, si, s, di, d):
        a, b = P[si], P[di]
        truth.append((sname, a["names"][s[:2]], a["ports"][s[:2]][0][s[2]], b["names"][d[:2]], b["ports"][d[:2]][1][d[2]]))

    def name():
        nonlocal sig
        sig += 1
        return rnd.choice(["bus", "sig", "ctl", "mem"]) + f"_{sig:03d}"

    def orth(i, s, sinks, style):
        q, pg = P[i], doc[i]
        ys, yts = py_out(s[0], s[2]), [py_in(d[0], d[2]) for d in sinks]
        lo, hi = min(yts + [ys]), max(yts + [ys])
        tracks = [X(s[1]) + BW + 40 + PITCH * j for j in range(12)]
        rnd.shuffle(tracks)
        x = next((t for t in tracks if all(hi + 8 < a or lo - 8 > b for a, b in q["use"].get(t, []))), None)
        if x is None:
            return False
        q["use"].setdefault(x, []).append((lo, hi))
        dash = "[6 4] 0" if style == "dashed" else None
        line = lambda a, b: pg.draw_line(a, b, color=K, width=1, dashes=dash)
        nm = name()
        line((X(s[1]) + BW, ys), (x, ys))
        line((x, lo), (x, hi))
        for d, yt in zip(sinks, yts):
            line((x, yt), (X(d[1]), yt))
            arrow(pg, X(d[1]), yt)
            q["points"] += [(x, yt), (X(d[1]) - 5, yt)]
            add(nm, i, s, i, d)
        for y in {ys, *yts}:
            if lo < y < hi:
                pg.draw_circle((x, y), 3, color=K, fill=K)
        q["points"] += [(x, ys)]
        # a turned label sits beside the vertical run, in the gap between two rows
        spots = [Y(r) + BH + 65 for r in range(q["R"]) if lo + 4 < Y(r) + BH + 30 and Y(r) + BH + 70 < hi - 4]
        if spots and rnd.random() < turned:
            q["boxes"].append(text(pg, x - 3, rnd.choice(spots), nm, 7, turn=True))
        else:
            q["boxes"].append(text(pg, X(s[1]) + BW + 4, ys - 3.5, nm, 7))
        return True

    def slant(i, s, d):
        q, pg = P[i], doc[i]
        a, b = (X(s[1]) + BW, py_out(s[0], s[2])), (X(d[1]), py_in(d[0], d[2]))
        L = math.dist(a, b)
        u = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        away = lambda p: abs((p[0] - a[0]) * u[1] - (p[1] - a[1]) * u[0]) if a[0] < p[0] < b[0] else 99
        if abs(u[1]) < .12 or any(away(p) < 7 for p in q["points"]) or \
                any(away((x, y)) < 5 for bx in q["boxes"] for x in (bx[0], (bx[0] + bx[2]) / 2, bx[2]) for y in (bx[1], (bx[1] + bx[3]) / 2, bx[3])):
            return False
        nm = name()
        pg.draw_line(a, (b[0] - 6 * u[0], b[1] - 6 * u[1]), color=K, width=1)
        arrow(pg, *b, *u)
        q["boxes"].append(text(pg, a[0] + 4, a[1] + (-3.5 if u[1] > 0 else 10), nm, 7))
        q["points"] += [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b]
        add(nm, i, s, i, d)
        return True

    def flag(i, x, y, t, left):
        pg = doc[i]
        w = 62
        pg.draw_polyline([(x, y - 8), (x + w - 9, y - 8), (x + w, y), (x + w - 9, y + 8), (x, y + 8)], color=K, width=1, closePath=True)
        text(pg, x + 5, y + 2.5, t, 7)

    # signals that continue on another page: a flag, or a name with a sheet note
    m = len(P)
    if m > 1:
        for j in range(cross):
            i, o = (1, 0) if j == 1 else (0, 1)
            s = next(q for q in rnd.sample(P[i]["out"], len(P[i]["out"])) if q[1] == 2)
            d = next(q for q in rnd.sample(P[o]["in"], len(P[o]["in"])) if q[1] == 0 and q[0] >= 2)
            P[i]["out"].remove(s), P[o]["in"].remove(d)
            nm, ys, yd, xs, xd = name(), py_out(s[0], s[2]), py_in(d[0], d[2]), X(2) + BW, X(0)
            doc[i].draw_line((xs, ys), (xs + 80, ys), color=K, width=1)
            arrow(doc[i], xs + 80, ys)
            doc[o].draw_line((xd - 100, yd), (xd, yd), color=K, width=1)
            arrow(doc[o], xd, yd)
            if j % 2 == 0:
                flag(i, xs + 80, ys, nm, False), flag(o, xd - 162, yd, nm, True)
            else:
                text(doc[i], xs + 85, ys + 2.5, f"{nm} (sheet {o + 1})", 7)
                text(doc[o], xd - 105, yd + 2.5, f"{nm} (sheet {i + 1})", 7, align=1)
            add(nm, i, s, o, d)
        s = next(q for q in P[0]["out"] if q[1] == 2)              # a flag nobody answers
        P[0]["out"].remove(s)
        ys = py_out(s[0], s[2])
        doc[0].draw_line((X(2) + BW, ys), (X(2) + BW + 80, ys), color=K, width=1)
        arrow(doc[0], X(2) + BW + 80, ys)
        flag(0, X(2) + BW + 80, ys, "orphan_x", False)

    for i, q in enumerate(P):
        R = q["R"]
        first = [((0, 0, 0), [(R - 1, 1, 2)]), ((0, 1, 0), [(R // 2, 2, 1), (R - 1, 2, 2)])]     # first row to last row
        for s, ds in first:
            if s in q["out"] and all(d in q["in"] for d in ds) and orth(i, s, ds, "solid"):
                q["out"].remove(s)
                for d in ds:
                    q["in"].remove(d)
        todo = [rnd.choice(styles) for _ in range(nets - 2)]
        for style in sorted(todo, key=lambda t: t == "slanted"):    # slanted last, so they can keep clear of the rest
            for s in rnd.sample([o for o in q["out"] if o[1] < 2], len([o for o in q["out"] if o[1] < 2])):
                span = 1 if style == "slanted" else rnd.choice([2, 4, R])
                pool = [d for d in q["in"] if d[1] == s[1] + 1 and abs(d[0] - s[0]) <= span]
                rnd.shuffle(pool)
                if style == "slanted":
                    d = next((d for d in pool if slant(i, s, d)), None)
                    ds = [d] if d else []
                else:
                    ds = pool[:rnd.choice([1, 1, 2, 3])]
                    ds = ds if ds and orth(i, s, ds, style) else []
                if ds:
                    q["out"].remove(s)
                    for d in ds:
                        q["in"].remove(d)
                    break
    doc.save(path)
    return truth, where


def scan(src, dst, dpi=200, tilt=0.0, noise=0):
    """Every page becomes one picture, optionally laid crooked on the scanner."""
    d, out, sizes = fitz.open(src), fitz.open(), []
    for i, page in enumerate(d):
        pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w).copy()
        a = tilt * (1 if i % 2 == 0 else -.6)
        if a:
            h, w = img.shape
            M = cv2.getRotationMatrix2D((w / 2, h / 2), -a, 1)      # clockwise for a > 0
            W, H = int(w + h * abs(math.sin(math.radians(a)))) + 4, int(h + w * abs(math.sin(math.radians(a)))) + 4
            M[:, 2] += (W - w) / 2, (H - h) / 2
            img = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=255)
        if noise:
            z = np.zeros(img.shape, np.int16)
            cv2.setRNGSeed(i + 1)
            cv2.randn(z, 0, noise)
            img = np.clip(cv2.GaussianBlur(img, (3, 3), 0) + z, 0, 255).astype(np.uint8)
        sizes.append(img.shape)
        p = out.new_page(width=img.shape[1] * 72 / dpi, height=img.shape[0] * 72 / dpi)
        p.insert_image(p.rect, stream=cv2.imencode(".jpg" if noise else ".png", img, [cv2.IMWRITE_JPEG_QUALITY, 90] if noise else [])[1].tobytes())
    out.save(dst, deflate=True)
    return sizes
