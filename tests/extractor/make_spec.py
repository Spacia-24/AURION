"""Generate a diagram page together with its true connection list.
Uses only PyMuPDF drawing calls; shares no code with the extractor."""
import random
import pymupdf as fitz

BW, BH, GX, GY = 150, 90, 230, 90      # block size and routing channels, pt
NAMES = "UART SPI I2C DMA GPIO TIMER ADC PWM CAN USB ETH SRAM ROM INTC PLL RTC WDT MMC AES SHA".split()


def make(path, rows=30, cols=3, nets=60, seed=1, faults=True, gap=3.5, first=32):
    rnd = random.Random(seed)
    W, H = 2 * GX + cols * BW + (cols - 1) * GX, 60 + rows * (BH + GY) + 60
    doc = fitz.open()
    pg = doc.new_page(width=W, height=H)
    X = lambda c: GX + c * (BW + GX)
    Y = lambda r: 90 + r * (BH + GY)
    line = lambda *p: pg.draw_polyline(p, color=(0, 0, 0), width=1)
    dot = lambda x, y: pg.draw_circle((x, y), 3, color=(0, 0, 0), fill=(0, 0, 0))

    def arrow(x, y, s):
        pg.draw_polyline([(x, y), (x - 8 * s, y - 3.5), (x - 8 * s, y + 3.5)], color=(0, 0, 0), fill=(0, 0, 0), width=.3, closePath=True)
    names = {}
    for r in range(rows):
        for c in range(cols):
            names[r, c] = f"{NAMES[(r * cols + c) % len(NAMES)]}_{(r * cols + c) // len(NAMES)}"
            pg.draw_rect((X(c), Y(r), X(c) + BW, Y(r) + BH), color=(0, 0, 0), width=1.2)
            pg.insert_textbox((X(c), Y(r) + 36, X(c) + BW, Y(r) + 60), names[r, c], fontsize=12, align=1)
    # every pin, vertical track and horizontal track is used once, so wires cross but never overlap
    out = [(r, c, k) for r in range(rows) for c in range(cols) for k in range(3)]
    inp = list(out)
    rnd.shuffle(out), rnd.shuffle(inp)
    vt = {c: rnd.sample([X(c) + BW + first + 7 * i for i in range(26)], 26) for c in range(-1, cols)}
    vuse = {}                                               # track x -> occupied y spans

    def track(ch, a, b):
        a, b = min(a, b) - 6, max(a, b) + 6
        for x in vt[ch]:
            if all(b < p or a > q for p, q in vuse.get(x, [])):
                vuse.setdefault(x, []).append((a, b))
                return x

    py_out = lambda r, k: Y(r) + 17 + 26 * k
    py_in = lambda r, k: Y(r) + 27 + 26 * k
    truth, sig = [], 0

    def wire(src, sinks):
        nonlocal sig
        r, c, k = src
        ys, yts = py_out(r, k), [py_in(s[0], s[2]) for s in sinks]
        x = track(c, min(yts + [ys]), max(yts + [ys]))      # sinks all sit in column c + 1
        if x is None:
            return
        name = f"sig_{sig:03d}"
        sig += 1
        line((X(c) + BW, ys), (x, ys))
        line((x, min(yts + [ys])), (x, max(yts + [ys])))
        lo, hi = min(yts + [ys]), max(yts + [ys])
        for (sr, sc, sk), yt in zip(sinks, yts):
            line((x, yt), (X(sc), yt))
            arrow(X(sc), yt, 1)
            if lo < yt < hi:
                dot(x, yt)
            truth.append((names[r, c], names[sr, sc], name))
        if lo < ys < hi:
            dot(x, ys)
        pg.insert_text((X(c) + BW + 3, ys - gap), name, fontsize=6)

    # the case that matters: first row to last row
    long = [((0, 0, 0), [(rows - 1, 1, 2)]), ((0, 1, 0), [(rows // 2, 2, 1), (rows - 1, 2, 2)]),
            ((rows - 1, 0, 2), [(0, 1, 0)])]
    for s, d in long:
        out.remove(s)
        for q in d:
            inp.remove(q)
        wire(s, d)
    for _ in range(nets - len(long)):
        s = next((o for o in out if o[1] < cols - 1), None)
        if not s:
            break
        out.remove(s)
        span = rnd.choice([2, 4, rows])
        pool = [i for i in inp if i[1] == s[1] + 1 and abs(i[0] - s[0]) <= span][:rnd.choice([1, 1, 2, 3])]
        for q in pool:
            inp.remove(q)
        if pool:
            wire(s, pool)
    if faults:                                             # one wire that really goes nowhere
        line((X(0), Y(1) + 45), (X(0) - 70, Y(1) + 45), (X(0) - 70, Y(1) + 70))
    doc.save(path)
    return truth, {n: (X(c), Y(r)) for (r, c), n in names.items()}


def rasterise(src, dst, dpi=200, noise=0, seed=0):
    """Turn the page into one picture inside a PDF, like a scan. No text or line data survives."""
    import cv2
    import numpy as np
    d = fitz.open(src)
    pix = d[0].get_pixmap(dpi=dpi, colorspace=fitz.csGRAY)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.w).copy()
    if noise:
        img = cv2.GaussianBlur(img, (3, 3), 0)
        n = np.zeros(img.shape, np.int16)
        cv2.setRNGSeed(seed + 1)
        cv2.randn(n, 0, noise)
        img = np.clip(img + n, 0, 255).astype(np.uint8)
    out = fitz.open()
    p = out.new_page(width=d[0].rect.width, height=d[0].rect.height)
    p.insert_image(p.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    out.save(dst, deflate=True)
    return img.shape
