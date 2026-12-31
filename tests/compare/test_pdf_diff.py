import random, shutil, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent))
from make_spec import base, build
from specgpt.diff import compare
from specgpt.pdf_parser import parse_pdf
from specgpt.report import write_excel, write_json


@pytest.fixture
def run(tmp_path):
    def go(old, new):
        return compare(build(tmp_path / "a.pdf", old), build(tmp_path / "b.pdf", new), tmp_path / "fig")
    return go


def show(res):
    return [c.to_dict() for c in res[0]]


def edit(s, old, new):
    for h, ps in s["sections"]:
        for i, p in enumerate(ps):
            if old in p:
                ps[i] = p.replace(old, new); return
    raise AssertionError(old)


def test_parse_shape(tmp_path):
    d = parse_pdf(build(tmp_path / "a.pdf", base()))
    assert [t.name for t in d.tables] == ["Table 1. Clock Registers"]
    assert len(d.tables[0].rows) == 70                       # joined across pages
    assert [f.name for f in d.figures] == ["Figure 1. Clock Tree"]
    assert [i.fields["Text"].value for i in d.text if i.kind == "heading"] == \
        ["1 Clock Architecture", "2 Reset Behaviour"]


def test_identical(run):
    assert show(run(base(), base())) == []


def test_reflow_is_not_a_change(run):
    n = base(); n["gap"] = 330; n["size"] = (560, 800)       # other page breaks and line breaks
    assert show(run(base(), n)) == []


def test_text_number(run):
    n = base(); edit(n, "1200 MHz", "1400 MHz")
    res = run(base(), n); assert len(res[0]) == 1, show(res)
    c = res[0][0]
    assert c.scope == "text" and c.label == "1 Clock Architecture" and "1400" in c.fields[0].new


def test_not_removed_from_sentence(run):
    n = base(); edit(n, "does not reset", "does reset")
    assert [c.status for c in run(base(), n)[0]] == ["modified"]


def test_new_section_renumbers(run):
    n = base(); n["sections"].insert(1, ("Low Power Modes", ["The clock gate closes in standby."]))
    s = sorted((c.status, c.scope) for c in run(base(), n)[0])
    assert s == [("added", "text")] * 2 + [("renumbered", "text")]


def test_header_revision(run):
    n = base(); n["rev"] = "SPRS999B - REVISED JUNE 2026"
    ch = run(base(), n)[0]
    assert {c.label for c in ch} == {"Header/footer"} and len(ch) <= 2


def test_table_changes_on_later_page(run):
    n = base(); n["regs"][60][2] = "0xBEEF"; n["regs"].insert(11, ["CLKNEW", "0x900", "0x0", "New branch"])
    got = {(c.status, c.label, c.fields[0].new if c.fields else None) for c in run(base(), n)[0]}
    assert got == {("modified", "CLKCTRL_59", "0xBEEF"), ("added", "CLKNEW", None)}


@pytest.mark.parametrize("raster", [False, True])
def test_rerouted_wire_same_labels(run, raster):
    o, n = base(), base(); o["raster"] = n["raster"] = raster
    n["wires"][4] = ("PLL0", "DIV")
    res = run(o, n)
    assert [(c.scope, c.status) for c in res[0]] == [("figure", "modified")], show(res)
    assert Path(res[0][0].image).exists()


def test_missing_wire(run):
    n = base(); del n["wires"][5]
    assert [c.scope for c in run(base(), n)[0]] == ["figure"]


def test_block_label(run):
    n = base(); n["blocks"]["DIV"] = (360, 150, "DIV4")
    c, = run(base(), n)[0]
    assert any("DIV2" in str(f.old) and "DIV4" in str(f.new) for f in c.fields)


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs tesseract")
def test_block_label_in_picture(run):
    o, n = base(), base(); o["raster"] = n["raster"] = True
    n["blocks"]["DIV"] = (360, 150, "DIV4")
    c, = run(o, n)[0]
    assert any("DIV4" in str(f.new) for f in c.fields) and "OCR" in c.review


def test_new_block_outside_old_area(run):
    n = base(); n["blocks"]["PLL2"] = (120, 250, "PLL2"); n["wires"].append(("OSC", "PLL2"))
    c, = run(base(), n)[0]
    assert any(f.column == "block PLL2" and "OSC 24MHz" in f.new for f in c.fields)


def test_mixed_types_refused(tmp_path):
    with pytest.raises(ValueError, match="not a mix"):
        compare("a.pdf", "b.xlsx")


def test_report(run, tmp_path):
    n = base(); edit(n, "50 us", "80 us"); n["blocks"]["DIV"] = (360, 150, "DIV4")
    res = run(base(), n)
    write_excel(tmp_path / "r.xlsx", *res); write_json(tmp_path / "r.json", *res)


@pytest.mark.parametrize("seed", range(40))
def test_random_planted(run, seed):
    """Random edits in every part at once, with re-flow. Nothing missed or invented."""
    R = random.Random(seed); n = base(); want = set()
    n["gap"] = R.choice([0, 40, 150, 330]); n["size"] = R.choice([(595, 842), (560, 800)])
    for a, b in R.sample([("1200 MHz", "1300 MHz"), ("50 us", "90 us"), ("warm reset", "cold reset"),
                          ("24 MHz", "25 MHz"), ("every register", "no register")], 2):
        edit(n, a, b); want.add(("text", b.split()[0]))
    rows = R.sample(range(1, 71), 4)
    for r in rows[:2]:
        n["regs"][r][2] = f"0xF{r:03d}"; want.add(("row", f"0xF{r:03d}"))
    names = [n["regs"][r][0] for r in rows[2:]]
    n["regs"] = [r for r in n["regs"] if r[0] not in names]
    want |= {("removed", x) for x in names}
    if R.random() < .5:
        n["wires"].pop(R.randrange(6)); want.add(("figure", ""))
    got = set()
    res = run(base(), n)
    for c in res[0]:
        if c.scope == "text":
            hit = [w for k, w in want if k == "text" and w in c.fields[0].new.split() and w not in c.fields[0].old.split()]
            got |= {("text", w) for w in hit} or {("text?", str(c.fields))}
        elif c.scope == "row":
            got.add(("removed", c.label) if c.status == "removed" else ("row", c.fields[0].new))
        else:
            got.add((c.scope, ""))
    assert got == want


@pytest.mark.parametrize("pair", ["08", "38", "17", "56", "68", "24", "0O", "1I", "9g", "PR", "CG"])
@pytest.mark.parametrize("size", [7, 9])
def test_one_character_in_a_picture(pair, size):
    """No text layer to help: the pixels alone must show it, even with a sub-pixel shift."""
    import numpy as np, pymupdf
    from specgpt.figures import DPI, _boxes, _place

    def pic(txt, d):
        p = pymupdf.open().new_page(width=200, height=60)
        p.insert_text((20 + d, 30 + d), txt, fontsize=size); p.draw_rect((10 + d, 10 + d, 150 + d, 45 + d))
        x = p.get_pixmap(dpi=DPI, clip=(5 + d, 5 + d, 160 + d, 50 + d))
        return np.frombuffer(x.samples, np.uint8).reshape(x.h, x.w, 3).copy()
    a, b = (f"CLK_DIV{c}" for c in pair)
    assert _boxes(_place(pic(a, 0), pic(b, .4))[3])
    assert not _boxes(_place(pic(a, 0), pic(a, .4))[3])


def test_very_tall_page(tmp_path):
    """One 100-inch page: a wire at the top going to the bottom, rerouted at the end."""
    import pymupdf

    def tall(path, x):
        d = pymupdf.open(); p = d.new_page(width=800, height=7200)
        for i in range(60):
            p.draw_rect((100, 60 + i * 118, 200, 100 + i * 118)); p.insert_text((110, 85 + i * 118), f"BLK_{i}")
        p.draw_polyline([(200, 80), (400, 80), (400, 7000), (x, 7000), (x, 7100)])
        p.draw_line((90, 50), (90, 7150)); d.save(path); return str(path)
    res = compare(tall(tmp_path / "a.pdf", 500), tall(tmp_path / "b.pdf", 560), tmp_path / "f")
    c, = res[0]
    assert c.scope == "figure" and all(f.column.startswith("area") for f in c.fields)
