"""Choosing pages, and the CSV that lists connections under each block."""
import csv
import os
import re
import subprocess
import sys
from collections import Counter
import pymupdf as fitz
import pytest
from diagram_extractor import extract_file
from diagram_extractor.__main__ import ask_pages, parse_pages
from testpack.sheets import SHEETS, build


def test_page_numbers():
    assert parse_pages("", 4) == parse_pages(" ALL ", 4) == [1, 2, 3, 4]
    assert parse_pages("3", 4) == [3]
    assert parse_pages("4, 1-2,2", 4) == [1, 2, 4]
    for bad in ("0", "5", "3-9", "3-1", "x", "2-", "-2", ","):
        with pytest.raises(ValueError):
            parse_pages(bad, 4)


def test_asks_again_after_a_wrong_answer(monkeypatch):
    answers = iter(["9", "two", "2"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert ask_pages(3) == [2]


@pytest.mark.parametrize("name", SHEETS)
def test_every_connection_is_under_both_blocks(tmp_path, name):
    doc, key = build(name, 5)
    doc.save(tmp_path / "a.pdf")
    extract_file(tmp_path / "a.pdf", tmp_path / "out")
    with open(tmp_path / "out" / "blocks.csv", newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.DictReader(fh) if r["connected_block"]]
    a, b = {"forward": "out", "both ways": "in/out", "unknown": "unknown"}, {"forward": "in", "both ways": "in/out", "unknown": "unknown"}
    want = Counter()
    for k in key:
        if k["from_block"] != "(external)":
            want[k["from_page"], k["from_block"], a[k["direction"]], k["signal"], k["to_block"], k["to_page"]] += 1
        if k["to_block"] != "(external)":
            want[k["to_page"], k["to_block"], b[k["direction"]], k["signal"], k["from_block"], k["from_page"]] += 1
    named = lambda t: re.sub(r"^mux_B\d+$", "", t)              # a mux without a name is numbered by the tool
    got = Counter((int(r["page"]), named(r["block"]), r["direction"], r["signal"], named(r["connected_block"]), int(r["connected_page"])) for r in rows)
    assert got == want


def test_only_the_chosen_page_is_read(tmp_path):
    doc, key = build("05_three_pages", 1)
    doc.save(tmp_path / "a.pdf")
    r = extract_file(tmp_path / "a.pdf", tmp_path / "out", pages=[2])
    assert [g["page"] for g in r["pages"]] == [2]
    assert {b["page"] for b in r["blocks"]} == {2}
    assert {b["block"] for b in r["blocks"] if b["block"] in ("ASRC", "MIXER", "EQ_FIR")} == {"ASRC", "MIXER", "EQ_FIR"}
    with open(tmp_path / "out" / "connections.csv", newline="", encoding="utf-8-sig") as fh:
        assert {r["from_page"] for r in csv.DictReader(fh)} == {"2"}


def test_signs_outside_the_windows_code_page(tmp_path):
    """Datasheets use characters such as a true minus sign, which the default Windows encoding cannot store."""
    doc = fitz.open()
    page = doc.new_page(width=500, height=200)
    font = fitz.Font("cjk")
    for x, name in ((40, "A\u2212B"), (320, "\u03a9 REF")):
        page.draw_rect((x, 60, x + 120, 140), color=(0, 0, 0))
        w = fitz.TextWriter(page.rect)
        w.append((x + 40, 104), name, font=font, fontsize=10)
        w.write_text(page)
    page.draw_line((160, 100), (320, 100), color=(0, 0, 0))
    doc.save(tmp_path / "a.pdf")
    plain = {**os.environ, "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0", "LC_ALL": "C", "PYTHONIOENCODING": "cp1252"}
    subprocess.run([sys.executable, "-m", "diagram_extractor", tmp_path / "a.pdf", "-o", tmp_path / "out"], env=plain, check=True)
    text = (tmp_path / "out" / "blocks.csv").read_text(encoding="utf-8-sig")
    assert "A\u2212B" in text and "\u03a9 REF" in text


def test_mux_ports_have_a_type(tmp_path):
    doc, _ = build("09_mux_styles", 1)
    doc.save(tmp_path / "a.pdf")
    rows = [r for r in extract_file(tmp_path / "a.pdf")["blocks"] if r["block"] == "CLK_MUX"]
    assert sorted((r["port"], r["port_type"], r["direction"]) for r in rows) == [
        ("(output)", "output", "out"), ("(select)", "select", "in"), ("0", "input", "in"), ("1", "input", "in"), ("2", "input", "in")]
