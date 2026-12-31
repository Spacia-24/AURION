"""The comparison sees the connections the diagram extractor sees, checked against the answer keys of the test pack."""
import pymupdf
import pytest
from specgpt import netlist, wiring
from testpack.sheets import SHEETS, build


@pytest.mark.parametrize("name", list(SHEETS))
def test_pack(name, tmp_path):
    doc, key = build(name, 3)
    doc.save(tmp_path / "a.pdf")
    got = set()
    with pymupdf.open(tmp_path / "a.pdf") as pdf:
        for p in pdf:
            p.remove_rotation()
            g = wiring.read_page.__wrapped__(str(tmp_path / "a.pdf"), p.number)
            words = [(w[4], tuple(w[:4])) for w in p.get_text("words")]
            n = wiring.to_netlist(g, tuple(p.rect), words, p.get_drawings())
            got |= {(t.rpartition(".")[0].split(" #")[0], b.split(" #")[0]) for (b, pin), (src, _) in n.wires.items() for t in src}
    want = {(str(r["from_block"]), str(r["to_block"])) for r in key if r["from_page"] == r["to_page"] and r["direction"] == "forward"
            and r["from_block"] and r["to_block"] and "external" not in (r["from_block"] + r["to_block"])}
    lost = want - got
    print(name, len(want), "lost", len(lost), sorted(lost)[:5])
    assert len(lost) <= .05 * len(want)
