"""Build a two-page spec whose first page is 15,000 px tall, extract it as vector, scan and tilted scan,
and score every row: signal, source block, source port, destination block, destination port."""
import sys
from collections import Counter
from pathlib import Path
from diagram_extractor import extract_file
from tests.extractor.make_full import make, scan
from tests.extractor.test_connections import rows

out = Path(sys.argv[1] if len(sys.argv) > 1 else "demo")
out.mkdir(exist_ok=True)
truth, where = make(out / "spec_vector.pdf", rows=(30, 10), nets=30, seed=11)
print("page sizes in px:", scan(out / "spec_vector.pdf", out / "spec_scan.pdf"), " true connections:", len(truth))
scan(out / "spec_vector.pdf", out / "spec_tilted.pdf", tilt=1.5)
for k in ("vector", "scan", "tilted"):
    r = extract_file(out / f"spec_{k}.pdf", out / f"result_{k}")
    got, want = rows(r), set(truth)
    right = {g[:5] for g in got} & want
    wrong = [g for g in got if g[:5] not in want]
    wires = Counter((g[1], g[3]) for g in got) & Counter((t[1], t[3]) for t in truth)
    print(f"{k:7} fully right {len(right)}/{len(want)}  block-to-block right {sum(wires.values())}/{len(want)}  "
          f"wrong rows {len(wrong)}, of which not marked for review {sum(g[5] == 'ok' for g in wrong)}  "
          f"marked ok {sum(g[5] == 'ok' for g in got)}  across pages {sum(e['from_page'] != e['to_page'] for e in r['connections'])}  "
          f"{sum(p['seconds'] for p in r['pages']):.0f}s")
