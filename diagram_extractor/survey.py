"""One quick low-resolution look at the whole page: its tilt, its grey levels and its dark blocks."""
import math
import cv2
import numpy as np
import pymupdf as fitz

MAX_TILT = 6       # degrees


def pick_threshold(img):
    """170 unless a fill colour sits right on it; then the nearest quiet grey level."""
    h = np.bincount(img.ravel(), minlength=256).astype(float) / img.size
    near = np.convolve(h, np.ones(25), "same")
    if near[170] < .02:
        return 170
    v = np.arange(110, 216)
    return int(v[np.argmin(near[v] + np.abs(v - 170) * 1e-5)])


def tilt_of_lines(H, V):
    """Common slope of near-horizontal and near-vertical lines, in degrees. Long lines decide:
    a short one only shifts by whole pixels and would pull the answer towards zero."""
    q = [(c1 - c0, b - a) for c0, a, c1, b in H] + [(c0 - c1, b - a) for c0, a, c1, b in V]
    q = np.array([(d, n) for d, n in q if n > 0 and abs(math.degrees(math.atan2(d, n))) <= MAX_TILT], float).reshape(-1, 2)
    if not len(q):
        return 0.0
    order = np.argsort(q[:, 0] / q[:, 1])
    w = np.cumsum(q[order, 1] ** 2)
    mid = (q[:, 0] / q[:, 1])[order[np.searchsorted(w, w[-1] / 2)]]
    q = q[np.abs(q[:, 0] - mid * q[:, 1]) <= 3 + .003 * q[:, 1]]
    return math.degrees(math.atan((q[:, 0] * q[:, 1]).sum() / (q[:, 1] ** 2).sum()))


def look(page, region):
    from .raster import _lines, _render
    dpi = min(120, 72 * math.sqrt(3e8 / max(1, region.get_area())))
    zoom = dpi / 72
    img, ox, oy = _render(page, zoom, region)
    thr = pick_threshold(img)
    ink = (img < thr).astype(np.uint8)

    k = np.ones((7, 7), np.uint8)
    core = cv2.erode(ink, k)
    dark = []
    for c in cv2.findContours(core, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[-2]:
        x, y, w, h = cv2.boundingRect(c)
        if min(w, h) + 6 < 9.5 * zoom:
            continue
        m = np.zeros((h + 12, w + 12), np.uint8)
        cv2.drawContours(m, [c], -1, 1, -1, offset=(6 - x, 6 - y))
        y0, x0 = max(y, 0), max(x, 0)
        body = m[6:6 + h, 6:6 + w] > 0
        if ink[y0:y0 + h, x0:x0 + w][body].mean() < .5:
            continue
        level = float(np.median(img[y0:y0 + h, x0:x0 + w][body]))
        m = cv2.dilate(m, k)
        c = max(cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[-2], key=cv2.contourArea)
        bx, by, bw, bh = cv2.boundingRect(c)
        if cv2.contourArea(c) > .93 * (bw - 1) * (bh - 1):
            pts = [(bx, by), (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)]
        else:
            pts = [tuple(q[0] + .5) for q in cv2.approxPolyDP(c, 2.5, True)]
        dark.append(([((px + x - 6 + ox) / zoom, (py + y - 6 + oy) / zoom) for px, py in pts], level))
        ink[y0:y0 + h, x0:x0 + w][body] = 0
    lines = [[q for q in _lines(ink, 16, 6, v) if q[3] - q[1] >= 60] for v in (False, True)]
    return {"tilt": tilt_of_lines(*lines), "threshold": thr, "dark": dark}


def straighten(page, degrees):
    """A copy of the page turned by -degrees. The content is not resampled; only its matrix changes."""
    doc = fitz.open()
    doc.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
    p = doc[0]
    a = math.radians(degrees)
    W, H = p.rect.width, p.rect.height
    px, py = H * abs(math.sin(a)) + 2, W * abs(math.sin(a)) + 2
    mb = p.mediabox
    cx, cy = (mb.x0 + mb.x1) / 2, (mb.y0 + mb.y1) / 2
    c, s = math.cos(a), math.sin(a)                       # PDF space has y up, so this undoes a clockwise tilt
    m = (c, s, -s, c, cx - c * cx + s * cy, cy - s * cx - c * cy)
    p.clean_contents()
    xref = p.get_contents()[0]
    body = b"q %f %f %f %f %f %f cm\n" % m + doc.xref_stream(xref) + b"\nQ"
    doc.update_stream(xref, body)
    p.set_mediabox(fitz.Rect(mb.x0 - px, mb.y0 - py, mb.x1 + px, mb.y1 + py))
    buf = doc.tobytes()
    return fitz.open("pdf", buf)
