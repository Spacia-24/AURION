"""The drawings in testpack/ as vector PDFs: every row must match the answer key, direction included."""
import pymupdf as fitz
import pytest
from diagram_extractor import extract_file
from testpack.run import compare
from testpack.sheets import SHEETS, build


@pytest.mark.parametrize("name", SHEETS)
def test_vector_matches_key(tmp_path, name):
    doc, key = build(name, 3)
    doc.save(tmp_path / "a.pdf")
    rows = compare(key, extract_file(tmp_path / "a.pdf")["connections"])
    assert [r for r in rows if r["result"] != "correct"] == []


def test_boxes_drawn_as_four_lines(tmp_path, monkeypatch):
    """Some drawing tools write a box as four separate lines, and stacked boxes share theirs."""
    whole = fitz.Page.draw_rect

    def four_lines(self, r, color=None, fill=None, width=1, **more):
        if fill or more.get("dashes") or more.get("radius"):
            return whole(self, r, color=color, fill=fill, width=width, **more)
        r = fitz.Rect(r)
        for a, b in ((r.tl, r.tr), (r.tr, r.br), (r.br, r.bl), (r.bl, r.tl)):
            self.draw_line(a, b, color=color, width=width)
    monkeypatch.setattr(fitz.Page, "draw_rect", four_lines)
    test_vector_matches_key(tmp_path, "10_dense_interconnect")
