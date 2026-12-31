import pymupdf as fitz
import pytest
from diagram_extractor import extract_page
from tests.extractor.make_spec import make, rasterise


def score(g, truth, where):
    """Compare connections by which box they join, so an OCR slip is not counted as a wiring error."""
    ident = {b["id"]: next((n for n, (x, y) in where.items() if abs(b["bbox"][0] - x) + abs(b["bbox"][1] - y) < 4), None)
             for b in g["blocks"]}
    got = {(ident.get(e["from_id"]), ident.get(e["to_id"])) for e in g["connections"] if e["direction"] == "forward"}
    want = {(a, b) for a, b, _ in truth}
    ok = len(got & want)
    return ok / max(len(got), 1), ok / len(want), got ^ want


def text_accuracy(g, truth, where):
    """Share of true block and signal names that were read exactly."""
    want = set(where) | {s for _, _, s in truth}
    got = {b["name"] for b in g["blocks"]} | {n["label"] for n in g["nets"]}
    return len(want & got) / len(want)


def same_nets(a, b, tol=1.0):
    """Same nets with the same ends in the same places."""
    ends = lambda g: sorted(sorted(tuple(t["at"]) for t in n["terminals"]) for n in g["nets"])
    a, b = ends(a), ends(b)
    left = list(b)
    for n in a:
        m = next((k for k in left if len(k) == len(n) and
                  all(any(abs(x - u) < tol and abs(y - v) < tol for u, v in k) for x, y in n)), None)
        if m is None:
            return False
        left.remove(m)
    return not left


@pytest.mark.parametrize("seed", range(5))
def test_vector_exact(tmp_path, seed):
    truth, where = make(tmp_path / "a.pdf", rows=8, nets=26, seed=seed)
    g = extract_page(fitz.open(tmp_path / "a.pdf")[0])
    p, r, diff = score(g, truth, where)
    assert (p, r) == (1, 1), diff
    assert text_accuracy(g, truth, where) == 1
    assert [i["type"] for i in g["issues"]].count("dangling_wire") >= 1


@pytest.mark.parametrize("seed", range(5))
def test_raster_connectivity(tmp_path, seed):
    truth, where = make(tmp_path / "a.pdf", rows=8, nets=26, seed=seed)
    rasterise(tmp_path / "a.pdf", tmp_path / "b.pdf")
    g = extract_page(fitz.open(tmp_path / "b.pdf")[0])
    assert text_accuracy(g, truth, where) >= .95
    p, r, diff = score(g, truth, where)
    assert (p, r) == (1, 1), diff


def test_result_does_not_depend_on_tile_size(tmp_path):
    make(tmp_path / "a.pdf", rows=30, nets=60)
    rasterise(tmp_path / "a.pdf", tmp_path / "b.pdf")
    run = lambda t: extract_page(fitz.open(tmp_path / "b.pdf")[0], tile=t, ocr=False)
    whole = run(100000)
    for t in (900, 1777, 4096):
        assert same_nets(run(t), whole), t


def _page(draw):
    d = fitz.open()
    p = d.new_page(width=400, height=300)
    for x, y, n in ((20, 120, "L"), (320, 120, "R"), (170, 10, "T"), (170, 230, "B")):
        p.draw_rect((x, y, x + 60, y + 60))
        p.insert_text((x + 25, y + 35), n)
    draw(p)
    return extract_page(d[0])


def _nets(g):
    return sorted("".join(sorted(t["name"] for t in n["terminals"])) for n in g["nets"])


def test_crossing_without_dot_is_two_nets():
    def d(p):
        p.draw_line((80, 150), (320, 150)); p.draw_line((200, 70), (200, 230))
    assert _nets(_page(d)) == ["BT", "LR"]


def test_crossing_with_dot_is_one_net():
    def d(p):
        p.draw_line((80, 150), (320, 150)); p.draw_line((200, 70), (200, 230))
        p.draw_circle((200, 150), 3, fill=(0, 0, 0))
    assert _nets(_page(d)) == ["BLRT"]


def test_small_break_is_bridged_but_flagged():
    def d(p):
        p.draw_line((80, 150), (195, 150)); p.draw_line((201, 150), (320, 150))
    g = _page(d)
    assert _nets(g) == ["LR"] and g["nets"][0]["status"] == "review"


def test_label_hidden_by_a_wire_is_flagged(tmp_path):
    truth, where = make(tmp_path / "a.pdf", rows=8, nets=26, seed=1, first=22)
    rasterise(tmp_path / "a.pdf", tmp_path / "b.pdf")
    g = extract_page(fitz.open(tmp_path / "b.pdf")[0])
    flagged = {i["detail"] for i in g["issues"] if i["type"] == "uncertain_text"}
    wrong = {n["label"] for n in g["nets"] if n["label"]} - {s for _, _, s in truth}
    assert wrong and wrong <= flagged


def test_wire_broken_at_a_crossing_is_one_net_in_a_scan(tmp_path):
    d = fitz.open()
    p = d.new_page(width=400, height=300)
    for x, y, n in ((20, 120, "L"), (320, 120, "R"), (170, 10, "T"), (170, 230, "B")):
        p.draw_rect((x, y, x + 60, y + 60))
    p.draw_line((80, 150), (320, 150))
    p.draw_line((200, 70), (200, 145)); p.draw_line((200, 155), (200, 230))
    d.save(tmp_path / "a.pdf")
    rasterise(tmp_path / "a.pdf", tmp_path / "b.pdf")
    g = extract_page(fitz.open(tmp_path / "b.pdf")[0], ocr=False)
    assert len(g["nets"]) == 2 and all(len(n["terminals"]) == 2 for n in g["nets"])
