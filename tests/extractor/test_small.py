"""Small pictures (6 to 9 pixel letters) with names in gaps of the wires and shared lines. Every wrong row must be marked."""
import pytest
from diagram_extractor import extract_file
from tests.extractor.make_small import make


@pytest.mark.parametrize("seed,dpi,quality", [(1, 96, 85), (21, 120, 85), (23, 150, 92), (24, 90, 85), (25, 96, 75)])
def test_small_picture(tmp_path, seed, dpi, quality):
    way = lambda s, a, b, d: (s, *sorted((a, b)), d) if d != "forward" else (s, a, b, d)
    want = {way(*t) for t in make(tmp_path / "a.jpg", seed, dpi, quality)}
    rows = extract_file(tmp_path / "a.jpg")["connections"]
    got = {way(r["signal"], r["from_block"], r["to_block"], r["direction"]): r["status"] for r in rows}
    assert len(want & set(got)) >= .8 * len(want), sorted(want - set(got))
    assert not [k for k, status in got.items() if k not in want and status == "ok"]
    assert len(rows) == len(want)
