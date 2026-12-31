"""Draw the pack, run the extractor on it and compare every row with the answer key.

    python -m testpack.run -o pack            # the pack as delivered (seed 1)
    python -m testpack.run -o other --seed 7  # same styles, other names and spacing
"""
import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path
from diagram_extractor import extract_file
from tests.extractor.make_full import scan
from .draw import write_key
from .sheets import SHEETS, build

FIELDS = ["signal", "from_page", "from_block", "from_port", "to_page", "to_block", "to_port", "width"]
FLIP = {"from_page": "to_page", "from_block": "to_block", "from_port": "to_port", "to_page": "from_page", "to_block": "from_block", "to_port": "from_port"}


def _same(f, want, got):
    if f.endswith("port") and not want:                    # no name printed: only a position may be given
        return bool(re.fullmatch(r"\((left|right|top|bottom|input|output|select)( #\d+)?\)", got))
    if f.endswith("block") and not want:                   # a mux with no name anywhere: numbered by the tool
        return bool(re.fullmatch(r"mux_B\d+", got))
    return want == got


def compare(key, found):
    """One result per key row: correct, wrong (with the fields that differ) or missed. Then the rows that should not exist."""
    out, left = [], [{k: "" if v is None else str(v) for k, v in e.items()} for e in found]
    key = [{k: str(v) for k, v in r.items()} for r in key]

    def fit(w, g):
        ways = [g] if w["direction"] == "forward" else [g, {**g, **{a: g[b] for a, b in FLIP.items()}}]
        best = max(ways, key=lambda q: sum(_same(f, w[f], q[f]) for f in FIELDS))
        bad = [f for f in FIELDS if not _same(f, w[f], best[f])]
        return bad + (["direction"] if g["direction"] != w["direction"] else []), best
    pairs = sorted(((len(fit(w, g)[0]), i, k) for i, w in enumerate(key) for k, g in enumerate(left)))
    pick, used = {}, set()
    for n, i, k in pairs:
        w, g = key[i], left[k]
        ends = {w["from_block"], w["to_block"]} & {g["from_block"], g["to_block"]}
        if i in pick or k in used or n > 4 or not (ends or w["signal"] == g["signal"]):
            continue
        pick[i] = k
        used.add(k)
    for i, w in enumerate(key):
        if i not in pick:
            out.append({**{f"key_{f}": w[f] for f in FIELDS}, "key_direction": w["direction"], "case": w["case"], "result": "missed"})
            continue
        bad, g = fit(w, left[pick[i]])
        out.append({**{f"key_{f}": w[f] for f in FIELDS}, "key_direction": w["direction"], "case": w["case"],
                    **{f"got_{f}": g[f] for f in FIELDS}, "got_direction": g["direction"], "result": "wrong" if bad else "correct",
                    "differs": ", ".join(bad), "marked": g["status"], "check": g["check"]})
    for k, g in enumerate(left):
        if k not in used:
            out.append({"case": "", **{f"got_{f}": g[f] for f in FIELDS}, "got_direction": g["direction"], "result": "extra",
                        "marked": g["status"], "check": g["check"]})
    return out


def main():
    a = argparse.ArgumentParser()
    a.add_argument("-o", "--out", default="pack")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--only", default="")
    a.add_argument("--kinds", default="vector,scan")
    a.add_argument("--dpi", type=int, default=200, help="resolution of the scans")
    o = a.parse_args()
    out, table = Path(o.out), []
    for d in ("pdf", "scan", "key", "result"):
        (out / d).mkdir(parents=True, exist_ok=True)
    for name in [n for n in SHEETS if n.startswith(tuple(o.only.split(",")))]:
        doc, key = build(name, o.seed)
        doc.save(out / "pdf" / f"{name}.pdf", garbage=3, deflate=True)
        write_key(out / "key" / f"{name}.csv", key)
        for kind in o.kinds.split(","):
            src = out / "pdf" / f"{name}.pdf"
            if kind == "scan":
                src = out / "scan" / f"{name}_scan.pdf"
                scan(out / "pdf" / f"{name}.pdf", src, dpi=o.dpi, noise=5, tilt=.4)
            r = extract_file(src, out / "result" / f"{name}_{kind}")
            rows = compare(key, r["connections"])
            table += [{"file": name, "input": kind, **q} for q in rows]
            n = lambda **w: sum(all(q.get(k) == v for k, v in w.items()) for q in rows)
            print(f"{name:24}{kind:8}correct {n(result='correct'):3}/{len(key):<4}wrong {n(result='wrong'):3}  missed {n(result='missed'):3}  "
                  f"extra {n(result='extra'):3}  wrong or extra but marked ok {n(result='wrong', marked='ok') + n(result='extra', marked='ok'):3}  "
                  f"correct and ok {n(result='correct', marked='ok'):3}  {sum(p['seconds'] for p in r['pages']):.0f}s", flush=True)
    cols = ["file", "input", "case", "result", "differs", "marked", "check"] + [f"{p}_{f}" for f in FIELDS + ["direction"] for p in ("key", "got")]
    with open(out / "comparison.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, cols, restval="")
        w.writeheader()
        w.writerows(table)
    by = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for q in table:
        if q["case"]:
            c = by[q["case"]][q["input"]]
            c[0] += q["result"] == "correct"
            c[1] += 1
    kinds = o.kinds.split(",")
    with open(out / "by_case.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["case", "connections"] + kinds)
        for c, v in by.items():
            w.writerow([c, v[kinds[0]][1]] + [v[k][0] for k in kinds])
            print(f"  {c:44}", *(f"{k} {v[k][0]}/{v[k][1]}   " for k in kinds))


if __name__ == "__main__":
    main()
