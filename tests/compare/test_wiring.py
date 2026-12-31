"""Connections must be read exactly, whatever the drawing style."""
import copy, shutil, sys
from pathlib import Path
import pymupdf
import pytest
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent / "diagrams")]
from design import Edit, ROOTS, chain, sheet1, sheet2, small
from engine import render
from make_spec import WIRES, base, build
from specgpt import netlist as N
from specgpt.diff import compare


def read(page):
    words = [(w[4], tuple(w[:4])) for w in page.get_text("words")]
    return N.build(N.from_drawings(page.get_drawings(), words))


def truth(s):
    fix = lambda p: {"Z": "out", "O": "out", "I": "in"}.get(p, p[1:] if p[:1] == "I" and p[1:].isdigit() else p)
    out = {}
    for d, (src, st) in s.wires.items():
        (a, p), (b, q) = src.rsplit(".", 1), d.rsplit(".", 1)
        out[s.node(b).title, fix(q)] = (frozenset([f"{s.node(a).title}.{fix(p)}"]), st == "dash")
    return out


def wires(n):
    return {k: v for k, v in n.wires.items() if k[1] not in ("bottom", "label")}


def make(tmp_path, *pairs):
    out = []
    for v in (0, 1):
        p = str(tmp_path / f"v{v}.pdf"); render(p, list(pairs), v, {"doc": "D", "rev": "A"}); out.append(p)
    return out


@pytest.mark.parametrize("seed", range(25))
def test_random_sheets_read_exactly(tmp_path, seed):
    s = small("Sheet", [f"IP{seed}_{k}" for k in range(4 + seed % 9)], ROOTS, seed, 4 + seed % 12)
    got = wires(read(pymupdf.open(make(tmp_path, (s, s))[0])[0])); want = truth(s)
    assert {k: v[0] for k, v in got.items()} == {k: v[0] for k, v in want.items()}


@pytest.mark.parametrize("s", [sheet1(), sheet2()], ids=["plls", "distribution"])
def test_dense_sheets(tmp_path, s):
    got = wires(read(pymupdf.open(make(tmp_path, (s, s))[0])[0]))
    assert {k: v[0] for k, v in got.items()} == {k: v[0] for k, v in truth(s).items()}


def draw(style, scale=1.0, skip=None):
    """A -> C, B -> C, C -> D in different drawing habits; the A and B wires cross."""
    d = pymupdf.open(); p = d.new_page(width=600 * scale, height=400 * scale); k = scale
    P = lambda x, y: pymupdf.Point(x * k, y * k)
    box = {"AAA": (40, 60), "BBB": (40, 200), "CCC": (260, 120), "DDD": (440, 130)}
    for t, (x, y) in box.items():
        a, b, c, e = P(x, y), P(x + 80, y), P(x + 80, y + 60), P(x, y + 60)
        if style == "four_lines":
            for q, r in ((a, b), (b, c), (c, e), (e, a)):
                p.draw_line(q, r)
        elif style == "polyline":
            p.draw_polyline([a, b, c, e, a])
        else:
            p.draw_rect(pymupdf.Rect(a, c))
        p.insert_text(P(x + 28, y + 14), t, fontsize=9 * k)
    p.insert_text(P(264, 143), "I0", fontsize=7 * k); p.insert_text(P(264, 163), "I1", fontsize=7 * k)
    paths = {"a": [(120, 90), (200, 90), (200, 160), (260, 160)], "b": [(120, 230), (170, 230), (170, 140), (260, 140)],
             "c": [(340, 150), (440, 150)]}
    for name, pts in paths.items():
        if name == skip:
            continue
        end = pts[-1]
        if style == "arrow_gap":                          # line stops where the arrowhead starts
            p.draw_polyline([P(*end), P(end[0] - 6, end[1] - 3), P(end[0] - 6, end[1] + 3)], fill=(0, 0, 0), closePath=True)
            pts = pts[:-1] + [(end[0] - 6, end[1])]
        if style == "thin_bars":
            for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
                p.draw_rect(pymupdf.Rect(P(min(x0, x1) - .4, min(y0, y1) - .4), P(max(x0, x1) + .4, max(y0, y1) + .4)), color=None, fill=(0, 0, 0))
        elif style == "polyline":
            p.draw_polyline([P(*q) for q in pts])
        else:
            for q, r in zip(pts, pts[1:]):
                p.draw_line(P(*q), P(*r))
    return pymupdf.open("pdf", d.tobytes())[0]


@pytest.mark.parametrize("style", ["rect", "four_lines", "polyline", "arrow_gap", "thin_bars"])
@pytest.mark.parametrize("scale", [0.6, 1.0, 3.0])
def test_drawing_styles(style, scale):
    n = read(draw(style, scale))
    assert {k: set(v[0]) for k, v in n.wires.items()} == {
        ("CCC", "I1"): {"AAA.out"}, ("CCC", "I0"): {"BBB.out"}, ("DDD", "in"): {"CCC.out"}}


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs tesseract")
def test_same_text_check():
    """5 against 6 must never pass as equal; a sub-pixel shift must."""
    import cv2, numpy as np
    from specgpt.raster import same_picture

    def crop(t, d):
        p = pymupdf.open().new_page(width=160, height=30); p.insert_text((10 + d, 18 + d), t, fontsize=5)
        x = p.get_pixmap(dpi=300); a = cv2.cvtColor(np.frombuffer(x.samples, np.uint8).reshape(x.h, x.w, 3), cv2.COLOR_RGB2GRAY)
        ys, xs = np.nonzero(a < 150); return a[ys.min() - 2:ys.max() + 3, xs.min() - 2:xs.max() + 3]
    for a, b in ("56", "68", "08", "38", "17", "PR"):
        assert not same_picture(crop(f"IP{a}_SEL", 0), crop(f"IP{b}_SEL", .3))
        assert same_picture(crop(f"IP{a}_SEL", 0), crop(f"IP{a}_SEL", .3))


def test_no_arrows_no_dots(tmp_path):
    """The simple clock tree from make_spec: wires only."""
    n = read(pymupdf.open(build(tmp_path / "a.pdf", base()))[0])
    name = {k: v[2] for k, v in base()["blocks"].items()}
    links = {(t.rpartition(".")[0], b) for (b, _), (src, _) in n.wires.items() for t in src}
    assert links == {(name[a], name[b]) for a, b in WIRES}


def shifted():
    import random
    a = small("Sheet", [f"IP{k}" for k in range(8)], ROOTS, 4, 6, stable=False); b = copy.deepcopy(a); new = []
    chain(new, b.wires, "IPNEW", "IPNEW", "FCLK", ["HFOSC0.O", "EXT.O", "RCOSC.O"], random.Random(1), "BUS.O", 0)
    for n in new:
        b.nodes.insert(1 + next(i for i, m in enumerate(b.nodes) if m.col == n.col and "IP3" in m.id), n)
    log = []; Edit(b, "", log).reroute("IPIP6.ICLK", "RST.O")
    return a, b


def test_inserted_row_reports_only_the_row(tmp_path):
    p = make(tmp_path, shifted())
    c = [c for c in compare(*p, tmp_path / "f")[0] if len(c.fields) > 1][0]
    what = {f.column for f in c.fields}
    assert what == {"block IPNEW", "block IPNEW_CLKSEL", "block IPNEW_DIV", "block IPNEW_ICG", "wire into IP6.ICLK", "layout", "labels"}
    assert all("IPNEW" in w for f in c.fields if f.column == "labels" for w in f.new.split() if len(w) > 6)


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs tesseract")
def test_inserted_row_in_a_picture(tmp_path):
    out = []
    for p in make(tmp_path, shifted()):
        page = pymupdf.open(p)[0]; d = pymupdf.open()
        d.new_page(width=page.rect.width, height=page.rect.height).insert_image(
            page.rect, stream=page.get_pixmap(dpi=250).tobytes("png"))
        out.append(p.replace(".pdf", "_pic.pdf")); d.save(out[-1])
    c, = compare(*out, tmp_path / "f")[0]
    what = [f.column for f in c.fields]
    assert sum(w.startswith("block") for w in what) == 4 and sum(w.startswith("wire") for w in what) == 1 and len(what) == 6, what


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs tesseract")
@pytest.mark.parametrize("seed,dpi", [(0, 200), (1, 250), (2, 300), (9, 200)])
def test_random_pictures(tmp_path, seed, dpi):
    """Unseen sheets, pixels only. Look-alike letters are not counted as errors."""
    import numpy as np
    from specgpt import raster
    s = small("Sheet", [f"IP{seed}_{k}" for k in range(5 + seed % 5)], ROOTS, seed + 50, 5 + seed)
    page = pymupdf.open(make(tmp_path, (s, s))[0])[0]; d = pymupdf.open()
    d.new_page(width=page.rect.width, height=page.rect.height).insert_image(page.rect, stream=page.get_pixmap(dpi=dpi).tobytes("png"))
    x = d[0].get_pixmap(dpi=300)
    shapes, _, w = raster.from_picture(np.frombuffer(x.samples, np.uint8).reshape(x.h, x.w, 3).copy())
    z = lambda t: "".join(c for c in t.upper().replace("O", "0").replace("I", "1").replace("L", "1") if c.isalnum())
    got = {(z(a), z(b)): {z(q) for q in v[0]} for (a, b), v in wires(N.build(shapes, tol=1.6 * w)).items()}
    want = {(z(a), z(b)): {z(q) for q in v[0]} for (a, b), v in truth(s).items()}
    assert sum(got.get(k) == v for k, v in want.items()) >= 0.93 * len(want)


def test_explained_figure_keeps_its_picture(tmp_path):
    """Areas explained by wiring lines must not drop the before/after picture."""
    a = small("Sheet", [f"IP{k}" for k in range(6)], ROOTS, 4, 6); b = copy.deepcopy(a)
    e = Edit(b, "", []); e.text("DIP3", "sub", "/24", "ratio"); e.reroute("IPIP2.ICLK", "RST.O")
    c = [c for c in compare(*make(tmp_path, (a, b)), tmp_path / "f")[0] if c.scope == "figure"][0]
    assert Path(c.image).is_file() and c.view["areas"]
    f = next(f for f in c.fields if f.column == "wire into IP2.ICLK")
    assert len(f.spot["old"]) == len(f.spot["new"]) == 2 and f.spot["old"][0] == pytest.approx(f.spot["new"][0], abs=.002)
    assert f.spot["old"][1] != f.spot["new"][1]              # a different source block
