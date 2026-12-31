"""Does every signal come out with the right source block and port, and the right destination block and port?"""
import pymupdf as fitz
import pytest
from diagram_extractor import extract_file, extract_page
from tests.extractor.make_full import make, scan
from tests.extractor.test_extractor import same_nets

KEYS = ("signal", "from_block", "from_port", "to_block", "to_port")


def rows(r):
    return [tuple(e[k] for k in KEYS) + (e["status"],) for e in r["connections"]
            if e["direction"] == "forward" and e["to_block"] != "(external)"]


def check(r, truth, least):
    got, want = rows(r), set(truth)
    exact = {g[:5] for g in got} & want
    silent = [g for g in got if g[:5] not in want and g[5] == "ok"]
    assert len(exact) >= least * len(want), sorted(want - exact)
    assert len(silent) <= .02 * len(want), silent             # wrong answers must be marked for review


@pytest.fixture(scope="module", params=[1, 2, 3])
def spec(request, tmp_path_factory):
    d = tmp_path_factory.mktemp("spec")
    truth, where = make(d / "a.pdf", seed=request.param)
    return d, truth, where


def test_vector_every_port_exact(spec):
    d, truth, where = spec
    r = extract_file(d / "a.pdf")
    assert sorted(g[:5] for g in rows(r)) == sorted(truth)
    page = {n: p for n, (p, _, _) in where.items()}            # and on the right page
    for e in r["connections"]:
        if e["to_block"] != "(external)":
            assert (page[e["from_block"]], page[e["to_block"]]) == (e["from_page"], e["to_page"])
    assert sum(e["from_page"] != e["to_page"] for e in r["connections"]) == 5


def test_scan(spec):
    scan(spec[0] / "a.pdf", spec[0] / "b.pdf")
    check(extract_file(spec[0] / "b.pdf"), spec[1], .95)


def test_tilted_scan(spec):
    scan(spec[0] / "a.pdf", spec[0] / "c.pdf", tilt=1.7)
    r = extract_file(spec[0] / "c.pdf")
    assert abs(r["pages"][0]["straightened_deg"] - 1.7) < .05
    check(r, spec[1], .88)


@pytest.mark.parametrize("only", ["solid", "dashed", "slanted"])
def test_scan_one_wire_style(tmp_path, only):
    truth, _ = make(tmp_path / "a.pdf", rows=(8,), nets=14, seed=5, styles=(only,), blocks=("plain",))
    scan(tmp_path / "a.pdf", tmp_path / "b.pdf")
    check(extract_file(tmp_path / "b.pdf"), truth, .9)


@pytest.mark.parametrize("only", ["mux", "dark"])
def test_scan_one_block_style(tmp_path, only):
    truth, _ = make(tmp_path / "a.pdf", rows=(8,), nets=14, seed=6, styles=("solid",), blocks=(only,))
    scan(tmp_path / "a.pdf", tmp_path / "b.pdf")
    r = extract_file(tmp_path / "b.pdf")
    check(r, truth, .95)
    assert len(r["pages"][0]["blocks"]) == 24
    if only == "mux":
        assert all(b["kind"] == "mux" for b in r["pages"][0]["blocks"])


def test_unanswered_connector_is_reported(spec):
    r = extract_file(spec[0] / "a.pdf")
    e = [e for e in r["connections"] if e["to_block"] == "(external)"]
    assert len(e) == 1 and e[0]["to_port"] == "orphan_x" and e[0]["status"] == "review"


def test_tilted_vector_page(tmp_path):
    truth, _ = make(tmp_path / "a.pdf", rows=(8,), nets=16, seed=4, turned=0)
    from diagram_extractor.survey import straighten
    straighten(fitz.open(tmp_path / "a.pdf")[0], -2.0).save(tmp_path / "t.pdf")
    r = extract_file(tmp_path / "t.pdf")
    assert abs(abs(r["pages"][0]["straightened_deg"]) - 2) < .02
    check(r, truth, .95)


def test_tile_size_changes_nothing(tmp_path):
    make(tmp_path / "a.pdf", rows=(10,), seed=2)
    scan(tmp_path / "a.pdf", tmp_path / "b.pdf")
    run = lambda t: extract_page(fitz.open(tmp_path / "b.pdf")[0], tile=t, ocr=False)
    whole = run(100000)
    for t in (900, 1777):
        assert same_nets(run(t), whole), t
