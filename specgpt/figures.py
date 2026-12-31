"""Compare diagrams and pictures: match them, find changed areas, name the labels there."""
import os
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import cv2
import pymupdf as fitz
import numpy as np
from . import netlist, raster, wiring
from .align import _greedy, strip_number, text_sim
from .model import Change, FieldChange

# Chosen by measurement: catches one-digit label changes in pictures without false alarms.
DPI, MAX_PIXELS, INK = 300, 100_000_000, 40
LOW_DPI = 220                      # below this, tiny changes can be missed: warn


def render(pdf, fig, dpi):
    pix = pdf[fig.page].get_pixmap(dpi=dpi, clip=fitz.Rect(fig.bbox), alpha=False)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w * 3]
    return a.reshape(pix.h, pix.w, 3).copy()


def _dpi(*figs):
    area = max((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]) for f in figs) / 72 ** 2
    return int(min(DPI, (MAX_PIXELS / max(area, 0.01)) ** 0.5))


def _words(fig):
    return Counter(w for w, _ in fig.words)


def _thumb(pdf, fig):
    g = cv2.cvtColor(render(pdf, fig, min(40, _dpi(fig))), cv2.COLOR_RGB2GRAY)
    v = 255.0 - cv2.resize(g, (48, 48), interpolation=cv2.INTER_AREA)
    v = cv2.GaussianBlur(v, (0, 0), 1)
    return (v - v.mean()) / (v.std() + 1e-6)


def match_figures(pa, a, pb, b):
    ta, tb = [_thumb(pa, f) for f in a], [_thumb(pb, f) for f in b]
    sc = []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            parts = [(max(0.0, float((ta[i] * tb[j]).mean())), 0.3)]
            if x.captioned and y.captioned:
                parts.append((text_sim(strip_number(x.name), strip_number(y.name)), 0.4))
            wx, wy = _words(x), _words(y)
            if wx or wy:
                parts.append((sum((wx & wy).values()) / max(sum(wx.values()), sum(wy.values())), 0.4))
            s = sum(p * w for p, w in parts) / sum(w for _, w in parts)
            if s >= 0.45:
                sc.append((s, i, j))
    m = _greedy(sc)
    return ([(i, j) for i, j, _ in sorted(m)], [i for i in range(len(a)) if i not in {x[0] for x in m}],
            [j for j in range(len(b)) if j not in {x[1] for x in m}])


def _changed(a, b):
    """Pixels with no counterpart within 1 px in the other version."""
    k = np.ones((3, 3), np.uint8)
    out = np.zeros(a.shape[:2], bool)
    for y0 in range(0, a.shape[0], 2000):                  # strips, to limit memory
        lo, hi = max(0, y0 - 1), min(a.shape[0], y0 + 2001)
        for ch in range(3):
            x, y = a[lo:hi, :, ch], b[lo:hi, :, ch]
            hit = (cv2.subtract(cv2.erode(y, k), x) > INK) | (cv2.subtract(cv2.erode(x, k), y) > INK)
            out[y0:y0 + 2000] |= hit[y0 - lo:y0 - lo + 2000]
    return out


def _place(a, b):
    """Put both pictures on one canvas using the shift that agrees best."""
    ha, wa, hb, wb = *a.shape[:2], *b.shape[:2]
    H, W = max(ha, hb), max(wa, wb)
    s = max(1, int(max(H, W) / 1200))

    def small(x):
        c = np.zeros((H // s + 1, W // s + 1), np.float32)
        g = 255 - cv2.cvtColor(x, cv2.COLOR_RGB2GRAY)
        g = cv2.resize(g, (max(1, x.shape[1] // s), max(1, x.shape[0] // s)), interpolation=cv2.INTER_AREA)
        c[:g.shape[0], :g.shape[1]] = g
        return c
    (dx, dy), _ = cv2.phaseCorrelate(small(b), small(a))
    cands = {(0, 0), (wa - wb, ha - hb), (wa - wb, 0), (0, ha - hb), (round(dx * s), round(dy * s))}
    best = None
    for dx, dy in cands:
        if abs(dx) > W or abs(dy) > H:
            continue
        ox, oy = max(0, -dx), max(0, -dy)
        h, w = max(ha + oy, hb + oy + dy), max(wa + ox, wb + ox + dx)
        if h * w > 4 * H * W:
            continue
        ca, cb = np.full((h, w, 3), 255, np.uint8), np.full((h, w, 3), 255, np.uint8)
        ca[oy:oy + ha, ox:ox + wa] = a
        cb[oy + dy:oy + dy + hb, ox + dx:ox + dx + wb] = b
        d = _changed(ca, cb)
        n = int(d.sum())
        if best is None or n < best[0]:
            best = (n, ca, cb, d, (ox, oy), (ox + dx, oy + dy))
        if n == 0:
            break
    return best


def _boxes(mask):
    m = cv2.dilate(mask.astype(np.uint8), np.ones((41, 41), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    ink = np.bincount(lab[mask], minlength=n)
    return [(x, y, x + w, y + h) for i, (x, y, w, h, _) in enumerate(st) if i and ink[i] >= 4]


def _labels(fig, box, off, scale):
    out = []
    for w, b in fig.words:
        x0, x1 = ((v - fig.bbox[0]) * scale + off[0] for v in (b[0], b[2]))
        y0, y1 = ((v - fig.bbox[1]) * scale + off[1] for v in (b[1], b[3]))
        if x0 <= box[2] and x1 >= box[0] and y0 <= box[3] and y1 >= box[1]:
            out.append(w)
    return out


def _ocr(img):
    g = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    ink = ((g < 160) * 255).astype(np.uint8)
    for shape in ((90, 1), (1, 90)):                       # drop wires and box borders
        line = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(shape, np.uint8))
        g[cv2.dilate(line, np.ones((5, 5), np.uint8)) > 0] = 255
    g = cv2.copyMakeBorder(g, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)
    ok, png = cv2.imencode(".png", g)
    r = subprocess.run(["tesseract", "-", "-", "--psm", "11", "--dpi", "300"], input=png.tobytes(), capture_output=True)
    return [w for w in r.stdout.decode("utf-8", "ignore").split() if any(c.isalnum() for c in w)]


def _around(img, q):
    """Changed area plus room for the whole word it belongs to."""
    return img[max(0, q[1] - 30):q[3] + 30, max(0, q[0] - 150):q[2] + 150]


def _write_png(path, img):
    """cv2.imwrite fails silently on Windows when a folder name isn't plain English."""
    Path(path).write_bytes(cv2.imencode(".png", img)[1].tobytes())


def _shrink(img, width=1600):
    k = min(1, width / img.shape[1])
    return cv2.resize(img, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else img


def _save(path, a, b, boxes):
    k = min(1, 1600 / a.shape[1])
    a, b = _shrink(a).copy(), _shrink(b).copy()
    boxes = [tuple(int(v * k) for v in q) for q in boxes]
    for x0, y0, x1, y1 in boxes:
        for im in (a, b):
            cv2.rectangle(im, (x0, y0), (x1, y1), (220, 30, 30), 3)
    gap = np.full((a.shape[0], 24, 3), 120, np.uint8)
    both = np.hstack([a, gap, b])
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_png(path, cv2.cvtColor(both, cv2.COLOR_RGB2BGR))
    return str(path)


def _read_wiring(pdf, fig, img, cache):
    """Blocks and connections, from vector paths when there is text, else from pixels."""
    if len(fig.words) >= 5:
        x0, y0, x1, y1 = fig.bbox
        page = pdf[fig.page]
        inside = [d for d in page.get_drawings() if x0 - 1 <= (d["rect"].x0 + d["rect"].x1) / 2 <= x1 + 1
                  and y0 - 1 <= (d["rect"].y0 + d["rect"].y1) / 2 <= y1 + 1]
        n = netlist.build(netlist.from_drawings(inside, fig.words))
        if n.usable or not page.get_images():
            return n, None, False
    if not shutil.which("tesseract"):
        return netlist.Netlist(), None, True
    got = raster.from_picture(img, cache)
    return (netlist.build(got[0], tol=1.6 * got[2]) if len(got) == 3 else netlist.Netlist()), got[1], True


def _read_both(pa, x, ia, pb, y, ib, graphs):
    """Both drawings, always by the same reader: the diagram extractor where both have vector lines and text, else as before."""
    if len(x.words) >= 5 and len(y.words) >= 5:
        got = []
        for pdf, f, g in ((pa, x, graphs[0]), (pb, y, graphs[1])):
            g = wiring.graph_of(g, pdf.name, f.page)
            if g is None:
                break
            got.append(wiring.to_netlist(g, f.bbox, f.words, pdf[f.page].get_drawings()))
            if not got[-1].usable:
                break
        if len(got) == 2 and all(n.usable for n in got):
            return got[0], got[1], False, False
    na, cache, ocr_a = _read_wiring(pa, x, ia, None)
    nb, _, ocr_b = _read_wiring(pb, y, ib, cache)
    return na, nb, ocr_a, ocr_b


def _pair(job):
    """Compare one figure with its counterpart. Returns (Change or None, warnings)."""
    old_path, new_path, x, y, image, *graphs = job
    with fitz.open(old_path) as pa, fitz.open(new_path) as pb:
        warnings, review, fs = [], [], []
        rx, ry = f"p.{x.page+1}", f"p.{y.page+1}"
        if x.name != y.name and x.captioned and y.captioned:
            kind = "renumbered" if strip_number(x.name) == strip_number(y.name) else "value"
            fs.append(FieldChange("title", x.name, y.name, kind, rx, ry))
        dpi = _dpi(x, y)
        ia, ib = render(pa, x, dpi), render(pb, y, dpi)
        n, ca, cb, mask, oa, ob = _place(ia, ib)
        boxes = _boxes(mask) if n else []
        wa, wb = _words(x), _words(y)
        lost, came = sorted((wa - wb).elements()), sorted((wb - wa).elements())
        view = None
        if not boxes and not lost and not came:
            image = ""
        else:
            if dpi < LOW_DPI:
                warnings.append(f"{y.name}: very large drawing, compared at {dpi} DPI, "
                                "so one-character changes inside pictures may be missed")
            na, nb, ocr_a, ocr_b = _read_both(pa, x, ia, pb, y, ib, graphs)
            wired = na.usable and nb.usable
            told = netlist.compare(na, nb) if wired else []
            fs += [FieldChange(what, a, b, "value", rx, ry) for what, a, b in told]
            if wired and (ocr_a or ocr_b):
                review.append("Names read by OCR, spelling may be off")
            if wired:                                      # drop labels the lines above already name
                said = set(" ".join(f"{q} {a} {b}" for q, a, b in told).replace(".", " ").replace(";", " ").split())
                said |= {w for q in (na, nb) for b in _touched(told, q) for v in (b.name, *b.values, *b.pins) for w in v.split()}
                lost, came = ([w for w in v if w not in said] for v in (lost, came))
            if lost or came:
                fs.append(FieldChange("labels", " ".join(lost), " ".join(came), "value", rx, ry))
            _save(Path(image), ca, cb, boxes) if boxes else None
            H, W = mask.shape
            view = {"size": [W, H], "dpi": dpi, "old": _side(x, oa), "new": _side(y, ob),
                    "areas": [_part(q, W, H) for q in boxes]}
            _add_spots(fs, told, ((na, x, ocr_a, oa), (nb, y, ocr_b, ob)), dpi / 72, W, H)
            image = image if boxes else ""
            wide = sum((q[2]-q[0]) * (q[3]-q[1]) for q in boxes) > 0.3 * mask.size or len(boxes) > 25
            if boxes and wide and wired:
                fs.append(FieldChange("layout", "", f"drawing shifted, {len(boxes)} areas look different", "layout", rx, ry))
                review.append("The layout moved, so this was compared by connections and text. "
                              "Check the picture for purely graphic changes")
            elif boxes:
                every = len(boxes)
                if wired:
                    spots = [_on_canvas(b.bbox, f, ocr, o, dpi / 72) for n_, f, ocr, o in
                             ((na, x, ocr_a, oa), (nb, y, ocr_b, ob)) for b in _touched(told, n_)]
                    boxes = [q for q in boxes if not any(q[1] - 20 <= s[3] and q[3] + 20 >= s[1] and
                                                         q[0] <= s[2] + 40 for s in spots)]
                    if len(boxes) < every:
                        review.append(f"{every} areas boxed in the picture")
                more = _areas(x, y, ca, cb, boxes, oa, ob, dpi, rx, ry, review)
                for f, q in zip(more, sorted(boxes, key=lambda q: (q[1], q[0]))):
                    f.spot = {"old": [_part(q, W, H)], "new": [_part(q, W, H)]}
                fs += more
                if wide:
                    review.append("Layout shifted, so most of the drawing is marked. "
                                  "Use the label list and check wires by eye")
        if not fs:
            return None, warnings
        kinds = {f.kind for f in fs}
        status = "renumbered" if kinds == {"renumbered"} else "moved" if kinds <= {"layout", "renumbered"} else "modified"
        return Change(status, "figure", "Figures", y.name, rx, ry, fs, review="; ".join(review), image=image, view=view), warnings


def _part(q, W, H):
    """Box as fractions of the picture."""
    return [round(float(v) / d, 5) for v, d in zip(q, (W, H, W, H))]


def _side(fig, off):
    return {"page": fig.page, "bbox": [float(v) for v in fig.bbox], "off": [int(v) for v in off]}


def _add_spots(fs, told, sides, scale, W, H):
    """Attach to each wiring line the block it is about, then the blocks it is fed from."""
    was = {what.split(" ", 1)[1]: a[6:] for what, a, b in told
           if what.startswith("block ") and a.startswith("named ") and b.startswith("named ")}
    by = {(q, a, b): n for n, (q, a, b) in enumerate(told)}
    for f in fs:
        if (f.column, f.old, f.new) not in by:
            continue
        spot = {}
        for (net, fig, ocr, off), side, text in zip(sides, ("old", "new"), (f.old, f.new)):
            main = _touched([(f.column,)], net)
            name = f.column.split(" ", 1)[1].removeprefix("in ").removeprefix("into ").removeprefix("to ")
            if not main and side == "old":                 # renamed since
                main = [net.blocks[was[k]] for k in (name, name.rpartition(".")[0]) if was.get(k) in net.blocks]
            src = [net.blocks[t.rpartition(".")[0]].bbox if t.rpartition(".")[0] in net.blocks else net.places[t]
                   for t in str(text).split("from ", 1)[-1].split(" + ")
                   if t.rpartition(".")[0] in net.blocks or t in net.places] if f.column.startswith("wire") else []
            spot[side] = [_part(_on_canvas(b, fig, ocr, off, scale), W, H) for b in [m.bbox for m in main[:1]] + src]
        f.spot = spot


def _touched(told, n):
    """Blocks of netlist n that the reported wiring changes are about."""
    out = []
    for what, *_ in told:
        name = what.split(" ", 2)[-1] if what.startswith(("wire", "text")) else what.split(" ", 1)[-1]
        out += [n.blocks[k] for k in {name, name.rpartition(".")[0]} if k in n.blocks]
    return out


def _on_canvas(b, fig, pixels, off, scale):
    """Block rectangle in picture coordinates."""
    if pixels:
        return b[0] + off[0], b[1] + off[1], b[2] + off[0], b[3] + off[1]
    return tuple((v - fig.bbox[i % 2]) * scale + off[i % 2] for i, v in enumerate(b))


def _areas(x, y, ca, cb, boxes, oa, ob, dpi, rx, ry, review):
    out, ocr = [], shutil.which("tesseract")
    for k, q in enumerate(sorted(boxes, key=lambda q: (q[1], q[0])), 1):
        la, lb = _labels(x, q, oa, dpi / 72), _labels(y, q, ob, dpi / 72)
        if not x.words and not y.words and ocr:
            la, lb = (_ocr(_around(c, q)) for c in (ca, cb))
            if "Labels read by OCR" not in review:
                review.append("Labels read by OCR")
        lt, rt = " ".join(la), " ".join(lb)
        if lt == rt:
            lt, rt = "", f"drawing changed, same labels: {rt}" if rt else "drawing changed, no label here"
        out.append(FieldChange(f"area {k}", lt, rt, "value", rx, ry))
    if not x.words and not y.words and not ocr:
        review.append("Picture has no readable text (install tesseract to read it)")
    return out


def diff_figures(old, new, image_dir, tick=None):
    a, b = old.figures, new.figures
    image_dir, changes, warnings = Path(image_dir), [], []
    with fitz.open(old.path) as pa, fitz.open(new.path) as pb:
        pairs, gone, fresh = match_figures(pa, a, pb, b)
        for status, pdf, figs, ids in (("removed", pa, a, gone), ("added", pb, b, fresh)):
            for n in ids:
                f = figs[n]
                img = render(pdf, f, _dpi(f))
                side = "old" if status == "removed" else "new"
                path = image_dir / f"{status}_{n+1}.png"
                path.parent.mkdir(parents=True, exist_ok=True)
                _write_png(path, cv2.cvtColor(_shrink(img), cv2.COLOR_RGB2BGR))
                words = [w for w, _ in f.words] or (_ocr(img) if shutil.which("tesseract") else [])
                loc = f"p.{f.page+1}"
                changes.append(Change(status, "figure", "Figures", f.name, loc if status == "removed" else "",
                                      loc if status == "added" else "", detail="Labels: " + " ".join(words),
                                      image=str(path), view={"size": [img.shape[1], img.shape[0]], "dpi": _dpi(f),
                                                             side: _side(f, (0, 0)), "areas": []}))
    jobs = [(old.path, new.path, a[i], b[j], str(image_dir / f"changed_{i+1}.png"),
             *({f.page + 1: d.graphs[f.page + 1]} if f.page + 1 in d.graphs else {} for d, f in ((old, a[i]), (new, b[j])))) for i, j in pairs]
    cores = os.cpu_count() or 1
    tick = tick or (lambda n, of: None)
    tick(0, len(jobs))
    done = []
    pool = ProcessPoolExecutor(min(cores, 8)) if len(jobs) >= 4 and cores > 1 else None   # each may hold a large picture
    for r in pool.map(_pair, jobs) if pool else map(_pair, jobs):
        done.append(r)
        tick(len(done), len(jobs))
    if pool:
        pool.shutdown()
    for c, w in done:
        warnings += w
        changes += [c] if c else []
    return changes, warnings
