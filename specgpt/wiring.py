"""What the diagram extractor read on a page, in the form the comparison works with (netlist.Netlist).

The extractor is the better reader for vector drawings, so both the diagram view and the comparison use it.
Picture-only drawings are still compared with raster.py: it reads equal pixels the same way in both versions,
which keeps small OCR differences from being reported as changes."""
import copy
import re
from collections import Counter, defaultdict
from functools import lru_cache
import pymupdf as fitz
from . import netlist

SLOT = re.compile(r"\((left|right|top|bottom|input|output|select|control)(?: #(\d+))?\)")
WORD = {"left": "in", "input": "in", "right": "out", "output": "out"}


@lru_cache(maxsize=32)
def read_page(path, page):
    """The extractor's reading of one page (0-based). None if the page had to be straightened or could not be read."""
    from diagram_extractor.pipeline import _extract
    with fitz.open(path) as pdf:
        try:
            g, _ = _extract(pdf[page], ocr=False)
        except Exception:
            return None
    return g


def graph_of(doc_graphs, path, page):
    g = doc_graphs.get(page + 1) if doc_graphs else None
    g = g or read_page(path, page)
    return None if g is None or g.get("straightened_deg") or "vector" not in g.get("mode", "") else g


def _dashed(segments, dashes):
    for a, b, c, d in segments:
        for p, q, r, s in dashes:
            if abs(a - c) < 1 and abs(p - r) < 1 and abs(a - p) < 1 and min(max(b, d), max(q, s)) - max(min(b, d), min(q, s)) > 2:
                return True
            if abs(b - d) < 1 and abs(q - s) < 1 and abs(b - q) < 1 and min(max(a, c), max(p, r)) - max(min(a, c), min(p, r)) > 2:
                return True
    return False


def to_netlist(g, box, words, drawings):
    """The part of page graph g inside `box` as a Netlist."""
    from diagram_extractor import link
    g = copy.deepcopy(g)
    mid = lambda b: box[0] - 1 <= (b[0] + b[2]) / 2 <= box[2] + 1 and box[1] - 1 <= (b[1] + b[3]) / 2 <= box[3] + 1
    n = netlist.Netlist()
    u = netlist.unit(words)
    wired = {t.get("block") for q in g["nets"] for t in q["terminals"]}         # a frame around blocks counts only if a wire ends at it
    blocks = [b for b in g["blocks"] if mid(b["bbox"]) and b["kind"] not in ("table", "port", "offpage") and (b["kind"] != "container" or b["id"] in wired)]
    mine = {b["id"] for b in blocks}
    nets = {q["id"]: q for q in g["nets"] if q["segments"] and mid((min(min(s[0], s[2]) for s in q["segments"]), min(min(s[1], s[3]) for s in q["segments"]),
                                                                     max(max(s[0], s[2]) for s in q["segments"]), max(max(s[1], s[3]) for s in q["segments"])))}
    side = {(k, t.get("block"), t["pin"] or f"({t.get('slot')})"): t.get("side") for k, q in nets.items() for t in q["terminals"] if "block" in t}
    n.nets, n.untraced = len(nets), sum(len(q["terminals"]) < 2 for q in nets.values())
    edges = [e for e in link.connections([g]) if any(p.split(".")[1] in nets for p in e["net"].split("+"))]

    # a port without a printed name is known by its side; the number only where there are several
    slots = defaultdict(set)
    for (_, b, port) in side:
        m = SLOT.fullmatch(port)
        if m:
            slots[b, WORD.get(m[1], m[1])].add(int(m[2] or 1))

    def pin(b, port):
        m = SLOT.fullmatch(port or "")
        if not m:
            return port or ""
        w, many = WORD.get(m[1], m[1]), slots[b, WORD.get(m[1], m[1])]
        return w if len(many) < 2 else f"{w}{sorted(many).index(int(m[2] or 1)) + 1 if int(m[2] or 1) in many else m[2]}"
    # names, numbered from top to bottom where one is used twice
    names, count = {}, Counter()
    lines = netlist.text_lines(words, u)
    for b in sorted(blocks, key=lambda b: (round(b["bbox"][1] / u), b["bbox"][0])):
        name = b["name"] or "(unnamed)"
        count[name] += 1
        names[b["id"]] = name if count[name] == 1 else f"{name} #{count[name]}"
    held = defaultdict(list)
    for t, q in lines:
        x, y = (q[0] + q[2]) / 2, (q[1] + q[3]) / 2
        inside = [b for b in blocks if b["bbox"][0] < x < b["bbox"][2] and b["bbox"][1] < y < b["bbox"][3]]
        if inside:
            held[min(inside, key=lambda b: (b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1]))["id"]].append(t)
    ports = defaultdict(set)
    for _, b, port in side:
        ports[b].add(port)
    for b in blocks:
        own = set(b["name"].split())
        n.blocks[names[b["id"]]] = netlist.Block(names[b["id"]], [t for t in held[b["id"]] if not set(t.split()) <= own and t not in ports[b["id"]]],
                                                tuple(b["bbox"]), {pin(b["id"], p): side.get((k, i, p), "") for k, i, p in side if i == b["id"]})
    dashes = [s[:4] for s in netlist.from_drawings(drawings, words).segs if s[4]]
    dash = {k: bool(dashes) and _dashed(q["segments"], dashes) for k, q in nets.items()}

    flags = {b["name"]: tuple(b["bbox"]) for b in g["blocks"] if b["kind"] in ("port", "offpage") and b["name"]}
    for q in nets.values():
        for t in q["terminals"]:
            if "block" not in t and t.get("port"):
                x, y = t["at"]
                n.places[t["port"]] = flags.get(t["port"]) or next((w for s, w in lines if s == t["port"] and abs(w[0] - x) + abs(w[1] - y) < 40 * u),
                                                                   (x - u, y - u, x + u, y + u))
    feeds, how = defaultdict(set), {}
    for e in edges:
        ks = [p.split(".")[1] for p in e["net"].split("+")]
        ends = []
        for w in ("from", "to"):
            b = e[f"{w}_id"]
            ends.append((names[b], pin(b, e[f"{w}_port"]), next((side.get((k, b, e[f"{w}_port"])) for k in ks if (k, b, e[f"{w}_port"]) in side), None))
                        if b in mine else (None, e[f"{w}_port"] or e["signal"] or "", None))
        a, b = ends
        if e["direction"] == "unknown" and a[0] and b[0]:  # no arrowheads: two inputs on one wire do not feed each other, nor do two outputs
            sides = {side.get(q) == "right" for q in side if q[0] in ks}
            if (a[2] == "right") == (b[2] == "right") and len(sides) == 2:
                continue
        if e["direction"] == "unknown" and (b[2] == "right" and a[2] != "right" or a[0] is None and b[2] == "right" or b[0] is None and a[2] not in ("right", None)):
            a, b = b, a                                    # no arrowhead: what leaves on the right is the source
        source = f"{a[0]}.{a[1]}" if a[0] else a[1]
        key = (b[0], b[1]) if b[0] else (b[1], "label")
        feeds[key].add(source)
        how[key] = how.get(key, False) or any(dash.get(k) for k in ks)
    n.wires = {k: (frozenset(v), how[k]) for k, v in feeds.items()}
    return n
