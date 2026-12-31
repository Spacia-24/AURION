"""The same drawing has to give the same rows however large it is, and whatever its letters are made of.
Pages without a drawing must not give any."""
import csv
import pymupdf as fitz
import pytest
from diagram_extractor import extract_file
from testpack.run import compare
from testpack.sheets import build


def drawing(tmp_path, name="01_nested_subsystems", seed=5):
    """One sheet of the test pack: (its path, its answer key)."""
    doc, key = build(name, seed)
    doc.save(tmp_path / "a.pdf")
    return tmp_path / "a.pdf", key


@pytest.mark.parametrize("factor", [.25, .6, 2, 5])
def test_size_does_not_matter(tmp_path, factor):
    path, key = drawing(tmp_path)
    src, out = fitz.open(path), fitz.open()
    p = out.new_page(width=src[0].rect.width * factor, height=src[0].rect.height * factor)
    p.show_pdf_page(p.rect, src, 0)
    out.save(tmp_path / "b.pdf")
    rows = compare(key, extract_file(tmp_path / "b.pdf")["connections"])
    assert all(r["result"] == "correct" for r in rows)


def test_a_drawing_beside_large_text(tmp_path):
    path, key = drawing(tmp_path)
    src, out = fitz.open(path), fitz.open()
    p = out.new_page(width=595, height=842)
    for i in range(14):
        p.insert_text((50, 60 + 16 * i), "This paragraph is set much larger than the lettering in the figure below.", fontsize=12)
    w = 500
    p.show_pdf_page(fitz.Rect(50, 400, 50 + w, 400 + w * src[0].rect.height / src[0].rect.width), src, 0)
    out.save(tmp_path / "b.pdf")
    rows = compare(key, extract_file(tmp_path / "b.pdf")["connections"])
    assert sum(r["result"] == "correct" for r in rows) >= .95 * len(key)


def test_letters_drawn_as_shapes(tmp_path):
    path, key = drawing(tmp_path)
    svg = fitz.open(path)[0].get_svg_image(text_as_path=True)
    fitz.open("pdf", fitz.open("svg", svg.encode()).convert_to_pdf()).save(tmp_path / "b.pdf")
    assert not fitz.open(tmp_path / "b.pdf")[0].get_text().strip()
    r = extract_file(tmp_path / "b.pdf")
    rows = compare(key, r["connections"])
    assert sum(q["result"] != "missed" for q in rows) >= len(key)
    assert sum(q["result"] == "correct" for q in rows) >= .6 * len(key)
    assert not [q for q in rows if q["result"] in ("wrong", "extra") and q["marked"] == "ok"]


@pytest.mark.parametrize("scan", [False, True])
def test_pages_without_a_drawing(tmp_path, scan):
    doc = fitz.open()
    p = doc.new_page()
    p.insert_text((60, 60), "3 Registers", fontsize=16)
    p.draw_line((60, 70), (530, 70))
    for i in range(8):
        p.insert_text((60, 100 + 14 * i), "Each register is 32 bits wide and is reset by the main reset.", fontsize=10)
    cells = [["Offset", "Name", "Access", "Reset"], ["0x00", "CTRL", "RW", "0"], ["0x04", "STATUS", "RO", "1"], ["0x08", "MASK", "RW", "0"]]
    for i in range(5):
        p.draw_line((60, 260 + 20 * i), (460, 260 + 20 * i))
    for j in range(5):
        p.draw_line((60 + 100 * j, 260), (60 + 100 * j, 340))
    for i, row in enumerate(cells):
        for j, t in enumerate(row):
            p.insert_text((68 + 100 * j, 274 + 20 * i), t, fontsize=10)
    if scan:
        img = p.get_pixmap(dpi=200).tobytes("jpg")
        doc = fitz.open()
        p = doc.new_page()
        p.insert_image(p.rect, stream=img)
    doc.save(tmp_path / "a.pdf")
    r = extract_file(tmp_path / "a.pdf", tmp_path / "out")
    assert r["connections"] == [] and r["pages"][0]["kinds"] == ["table", "text"]
    low = lambda rows: [[c.lower() for c in q] for q in rows]     # capitals are not always told from small letters in a scan
    assert low(r["pages"][0]["tables"][0]["rows"]) == low(cells)
    with open(tmp_path / "out" / "tables.csv", encoding="utf-8-sig") as fh:
        assert low(csv.reader(fh))[2][2:] == low(cells)[1]
    assert "main reset" in (tmp_path / "out" / "text.txt").read_text(encoding="utf-8")


def test_an_empty_page(tmp_path):
    doc = fitz.open()
    doc.new_page()
    doc.save(tmp_path / "a.pdf")
    r = extract_file(tmp_path / "a.pdf", tmp_path / "out")
    assert r["connections"] == [] and r["pages"][0]["kinds"] == ["nothing readable"]
