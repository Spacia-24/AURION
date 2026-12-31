"""Join signals that leave one page and continue on another, then list every connection
as: signal, source block + port, destination block + port."""
import re
from .gates import GATES


# "(sheet 2)", "to page 3", "from pg. 1", "(Sh 2)"; OCR may lose the spaces
NOTE = r"(?:^|(?<=[\s\])])|(?=[(\[<]))[(\[<]*\s*(?:to|from|see)?\s*(?:sheet|sht|sh|page|pg)\.?\s*\d+\s*[)\]>:,-]*"


def key(name):
    """Compare connector names without the parts OCR and drafting vary: sheet notes, separators, O/0, I/l/1."""
    n = re.sub(NOTE, " ", name, flags=re.I)
    n = re.sub(r"[^A-Za-z0-9\[\]:]", "", n).upper()
    return n.translate(str.maketrans("OIL", "011"))


def plain(name):
    return re.sub(NOTE, " ", name, flags=re.I).strip()


def facing(ends):
    """On a wire shared by many: the one block that stands opposite all the others, or None."""
    if len(ends) < 4 or any("block" not in t or t.get("role") for _, t in ends) or len({p for p, _ in ends}) > 1:
        return None
    other = {"left": "right", "right": "left", "top": "bottom", "bottom": "top"}
    for e in ends:
        if all(t["side"] == other[e[1]["side"]] for _, t in ends if t is not e[1]):
            return e
    return None


def connections(pages):
    nets = [(g["page"], n) for g in pages for n in g["nets"]]
    # a small circle with a letter or number in it, used twice, is a connector and not a block
    kind, uses, circles = {(g["page"], b["id"]): b["kind"] for g in pages for b in g["blocks"]}, {}, {}
    for p, n in nets:
        for t in n["terminals"]:
            if kind.get((p, t.get("block"))) == "circle" and re.fullmatch(r"[A-Za-z0-9]{1,3}", t["name"]):
                uses.setdefault((p, t["block"]), []).append(t)
    for ts in uses.values():
        if len(ts) == 1:
            circles.setdefault(key(ts[0]["name"]), []).append(ts[0])
    for ts in circles.values():
        if len(ts) > 1:
            for t in ts:
                t["port"], t["offpage"], t["circle"] = t["name"], True, t["block"]
                del t["block"]
    mode = {g["page"]: g.get("mode", "") for g in pages}
    group = list(range(len(nets)))

    def find(i):
        while group[i] != i:
            i = group[i]
        return i
    seen, plain_text = {}, {}
    for i, (_, n) in enumerate(nets):
        for t in n["terminals"]:
            if "port" in t and not (t.get("shared") and n["label"] and not t["offpage"]):      # one text beside many wires names a place, not a signal
                name = t["port"] if t["port"] != "(page edge)" else (n["label"] or "")
                if key(name) and not re.fullmatch(r"\d+", name.strip()):
                    t["key"] = key(name)
                    plain_text.setdefault(t["key"], []).append(not t.get("offpage"))
                    seen.setdefault(t["key"], []).append(i)
    joined = {k for k, v in seen.items() if len(set(v)) > 1}
    # the same words twice on one page need not be the same signal, unless they are drawn as connectors
    loose = {k for k in joined if all(plain_text[k]) and len({nets[i][0] for i in seen[k]}) == 1}
    def driven(i):
        """What the wire does at the name it ends at: True if it drives the name, False if it is driven by it, None if not known."""
        ts = nets[i][1]["terminals"]
        own = [t for t in ts if "port" in t]
        if len(own) == 1 and not own[0]["arrow"]:          # a block that drives the wire says it without an arrowhead
            if any(t.get("role") == "output" or t.get("feeds") for t in ts if t is not own[0]):
                return True
        if len(own) > 1 and all("flag" in t and not t["arrow"] for t in own) and all(t["arrow"] or t.get("role") == "input" for t in ts if t not in own):
            return False                                   # two inputs that meet on one wire
        return None if len(own) != 1 or own[0]["arrow"] == any(t.get("arrow") or t.get("role") == "input" for t in ts if t is not own[0]) else own[0]["arrow"]
    for k in [k for k in joined if not all(plain_text[k])]:                   # one input drawn as a flag at several places is no wire between them
        if {driven(i) for i in seen[k]} == {False}:
            joined.discard(k)
    for k in [k for k in joined if all(plain_text[k])]:    # two wires to one thing outside, or one wire in two parts?
        ways, at = {driven(i) for i in seen[k]}, [nets[i][0] for i in set(seen[k])]
        if {True, False} <= ways:
            continue                                       # it goes in at one place and comes out at another
        if k in loose or None not in ways or len(at) > len(set(at)):
            joined.discard(k)
            loose.discard(k)
    for k in joined:
        for i in seen[k][1:]:
            group[find(i)] = find(seen[k][0])
    sets = {}
    for i in range(len(nets)):
        sets.setdefault(find(i), []).append(i)

    # flags without a sheet number: do they lead to other pages in this document, or are they its inputs and outputs?
    lone = lambda t: "flag" in t and not re.search(NOTE, t["port"], re.I)
    leads_on = any(lone(t) and t.get("key") in joined for _, n in nets for t in n["terminals"])

    issues, edges = {g["page"]: g["issues"] for g in pages}, []
    # where more is left open than was read, the drawing was not understood, and no row of it can be called sure
    lost = {g["page"] for g in pages if sum(i["type"] in ("dangling_wire", "arrow_without_wire") for i in g["issues"]) >
            max(4, sum(len(n["terminals"]) > 1 for n in g["nets"]))}
    for members in sets.values():
        ends, why, label, ports = [], [], None, []
        width = next((nets[i][1]["width"] for i in members if nets[i][1]["width"]), None)
        for i in members:
            page, n = nets[i]
            if n["status"] != "ok":
                crossing = any(q["type"] == "crossing_joined" and q["net"] == n["id"] for q in issues[page])
                why.append("crossing without a dot taken as a connection" if crossing else "wire")
            if n["label"] and not label:
                label = n["label"]
                if not n["label_sure"]:
                    why.append("signal name")
            if any(x != n["label"] for x in n["other_labels"]):
                why.append("two names on one wire")
            if n["width"] and "raster" in mode[page] and n["width"].isdigit() and int(n["width"]) % 8:
                why.append("bus width may be misread")
            if page in lost:
                why.append("many loose ends in this drawing")
            for t in n["terminals"]:
                if t.get("key") in joined:
                    ports.append(plain(t["port"]) if t["port"] != "(page edge)" else n["label"])
                    if not t["sure"]:
                        why.append("connector name")
                    if t["key"] in loose:
                        why.append("joined only because the same name stands twice on this page")
                    continue
                if t.get("offpage") and lone(t) and not leads_on and driven(i) is not None:
                    pass                                   # an input or output of the drawing, drawn as a flag
                elif t.get("offpage"):
                    why.append("connector has no match")
                    issues[page].append({"type": "unmatched_offpage", "x": t["at"][0], "y": t["at"][1], "net": n["id"],
                                         "detail": f"'{t['port']}' was not found on any other page"})
                elif kind.get((page, t.get("block"))) == "circle" and re.fullmatch(r"[A-Za-z0-9]{0,3}", t["name"]):
                    why.append("a circle that may be a connector has no match")
                ends.append((page, t))
        if len(set(ports)) > 1:
            why.append("connector names differ slightly")
        signal = label or (ports[0] if ports else next((plain(t["port"]) for _, t in ends if "port" in t and t["port"] != "(page edge)"), None))
        # a mux says which way its wires go, with or without arrowheads: inputs and select in, output out
        drives = [e for e in ends if e[1].get("role") == "output"]
        fed = any(t.get("feeds") for _, t in ends)         # one end is seen to drive this wire, whatever arrowheads it has itself
        takes = lambda t: not t.get("feeds") if fed else t.get("role") != "output" and bool(t["arrow"] or t.get("role") or drives)
        src, dst = [e for e in ends if not takes(e[1])], [e for e in ends if takes(e[1])]
        hub = facing(ends) if len(dst) > 1 else None
        if hub and len(src) == 1:
            if src[0] is not hub and any("raster" in mode[nets[i][0]] for i in members):
                why.append("only one end of this shared wire has no arrow, it may not have been seen")
            hub = None
        if hub:                                            # a shared wire: say what each block has to do with the one they all face
            why.append(f"shared wire, read as going between {hub[1]['name'] or 'one block'} and each of the others")
            pairs = []
            for e in ends:
                if e is not hub:
                    pairs.append((hub, e, "unknown" if not takes(e[1]) else "both ways" if takes(hub[1]) else "forward"))
        elif src and dst:
            pairs = [(a, b, "forward") for a in src for b in dst]
            if len(src) > 1:
                why.append("more than one source")
                issues[src[0][0]].append({"type": "many_sources", "x": src[0][1]["at"][0], "y": src[0][1]["at"][1],
                                          "net": nets[members[0]][1]["id"], "detail": f"{len(src)} ends without an arrow"})
        else:
            how = "both ways" if dst else "unknown"
            pairs = [(a, b, how) for i, a in enumerate(ends) for b in ends[i + 1:]]
            if dst and len(ends) > 2:
                why.append("every end has an arrow, source unknown")
            if not dst:
                why.append("no arrow, direction unknown")
        notes = []
        if signal is None:                                 # in a scan a name may have been there and not been read
            (why if any("raster" in mode[nets[i][0]] for i in members) else notes).append("no signal name found")
        name = "+".join(f"P{nets[i][0]}.{nets[i][1]['id']}" for i in members)
        for (pa, a), (pb, b), how in pairs:
            blank = any("block" in t and not t["name"] and kind[p, t["block"]] not in ("mux", *GATES) for p, t in ((pa, a), (pb, b)))
            w = list(dict.fromkeys(why + (["block has no name"] if blank else []) + (["block or port name"] if not (a["sure"] and b["sure"]) else [])))
            side = lambda p, t, k: {f"{k}_page": p, f"{k}_block": (t["name"] or None) if "block" in t else "(external)",
                                    f"{k}_id": t.get("block"), f"{k}_role": t.get("role"),
                                    f"{k}_port": (t["pin"] or f"({t.get('slot')})") if "block" in t else t["port"]}
            edges.append({"signal": signal, **side(pa, a, "from"), **side(pb, b, "to"), "width": width, "direction": how,
                          "status": "review" if w else "ok", "check": "; ".join(w + notes), "net": name})
    # give unnamed muxes and boxes a usable name; by_block() uses the same one
    for e in edges:
        for k in ("from", "to"):
            if e[f"{k}_block"] is None:
                e[f"{k}_block"] = f"{kind[e[f'{k}_page'], e[f'{k}_id']]}_{e[f'{k}_id']}"
    return edges


def by_block(pages, edges):
    """The same connections seen from each block: one row per block and connection, so every connection
    between two blocks appears under both. A block without any connection gets one row with only its name."""
    ways = {"forward": ("out", "in"), "both ways": ("in/out", "in/out"), "unknown": ("unknown", "unknown")}
    rows = {}
    for e in edges:
        for k, (me, other) in enumerate((("from", "to"), ("to", "from"))):
            if e[f"{me}_id"]:
                rows.setdefault((e[f"{me}_page"], e[f"{me}_id"]), []).append({
                    "page": e[f"{me}_page"], "block": e[f"{me}_block"], "port": e[f"{me}_port"], "direction": ways[e["direction"]][k],
                    "signal": e["signal"], "width": e["width"], "connected_block": e[f"{other}_block"],
                    "port_type": e[f"{me}_role"], "connected_port": e[f"{other}_port"], "connected_page": e[f"{other}_page"], "status": e["status"], "check": e["check"],
                    "block_id": e[f"{me}_id"], "connected_id": e[f"{other}_id"], "net": e["net"]})
    for g in pages:                                        # the function written in a block that has its name outside: /4, ICG
        for b in g["blocks"]:
            for r in rows.get((g["page"], b["id"]), []):
                r["text_inside"] = b.get("inside")
    joined = {(g["page"], t["circle"]) for g in pages for n in g["nets"] for t in n["terminals"] if t.get("circle")}
    out = []
    for g in pages:
        for b in g["blocks"]:
            at = g["page"], b["id"]
            if b["kind"] in ("offpage", "port") or at in joined:
                continue
            side = {"in": 0, "out": 1}
            out += sorted(rows.get(at, []), key=lambda r: side.get(r["direction"], 2)) or \
                [{"page": g["page"], "block": b["name"] or f"{b['kind']}_{b['id']}", "check": "no connection found", "block_id": b["id"]}]
    return out
