"""Decide which old thing corresponds to which new thing."""
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from .excel_parser import norm
from .model import Cell

EMPTY = Cell()


def text_sim(a, b):
    a, b = a.lower(), b.lower()
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def cell_text(c):
    return norm(c.value) if c.value not in (None, "") else (c.formula or "")


def _number(s):
    try:
        float(s)
        return True
    except ValueError:
        return False


def is_serial(values):
    """1,2,3,... style numbering."""
    try:
        v = [int(x) for x in values if x != ""]
    except ValueError:
        return False
    return len(v) >= 3 and all(b - a == 1 for a, b in zip(v, v[1:]))


def _greedy(scored):
    out, ua, ub = [], set(), set()
    for s, i, j in sorted(scored, key=lambda t: (-t[0], abs(t[1] - t[2]), t[1], t[2])):
        if i not in ua and j not in ub:
            ua.add(i); ub.add(j); out.append((i, j, s))
    return out


def _bag(table):
    return Counter(cell_text(c) for r in table.rows for c in r.fields.values())


def _overlap(a, b):
    total = max(sum(a.values()), sum(b.values()))
    return sum((a & b).values()) / total if total else 0.0


NUMBER = re.compile(r"^((table|figure|fig)\b\.?\s*[A-Z]?[\d.\-]*\d[.:]?|"
                    r"\d{1,2}(\.\d+)+\.?|\d{1,2}\.?(?=\s+[A-Z]))\s+", re.I)


def strip_number(s):
    """'Table 5-1. Clocks' and 'Table 5-2. Clocks' -> 'Clocks'."""
    return NUMBER.sub("", s)


def match_sheets(old, new):
    pairs, a, b = [], list(old), list(new)
    for name in (lambda t: t.name, lambda t: strip_number(t.name).lower()):
        ca, cb = Counter(map(name, a)), Counter(map(name, b))
        bn = {name(t): t for t in b}
        hit = [(t, bn[name(t)]) for t in a if ca[name(t)] == cb[name(t)] == 1]
        pairs += hit
        a = [t for t in a if all(t is not x for x, _ in hit)]
        b = [t for t in b if all(t is not y for _, y in hit)]
    ba, bb = [_bag(t) for t in a], [_bag(t) for t in b]
    sc = []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            s = 0.3 * text_sim(x.name, y.name) + 0.7 * _overlap(ba[i], bb[j])
            if s >= 0.5:
                sc.append((s, i, j))
    m = _greedy(sc)
    pairs += [(a[i], b[j]) for i, j, _ in m]
    return (pairs, [t for i, t in enumerate(a) if i not in {x[0] for x in m}],
            [t for j, t in enumerate(b) if j not in {x[1] for x in m}])


def match_columns(old, new):
    """Returns {old column: new column}; header first, then header + content."""
    low = defaultdict(list)
    for c in new.columns:
        low[c.lower()].append(c)
    out = {}
    for c in old.columns:
        if c in new.columns:
            out[c] = c
    for c in old.columns:
        if c not in out:
            free = [x for x in low[c.lower()] if x not in out.values()]
            if free:
                out[c] = free[0]
    a = [c for c in old.columns if c not in out]
    b = [c for c in new.columns if c not in out.values()]

    def col(t, c):
        return Counter(cell_text(r.fields[c]) for r in t.rows if c in r.fields)
    sc = []
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            s = 0.5 * text_sim(x, y) + 0.5 * _overlap(col(old, x), col(new, y))
            if s >= 0.6:
                sc.append((s, i, j))
    for i, j, _ in _greedy(sc):
        out[a[i]] = b[j]
    return out


def _keys(rows, cols):
    return [tuple(cell_text(r.fields.get(c, EMPTY)) for c in cols) for r in rows]


def _uniq(keys):
    full = [k for k in keys if all(k)]
    return len(set(full)) / len(keys) if keys else 0


def choose_key(a, b, cmap):
    """Try every column (then pairs) as the row key; keep the one that explains
    the new version with the fewest differences. () means no usable key."""
    if not a or not b or not cmap:
        return ()
    cols = list(cmap)
    grid_a = {c: [k[0] for k in _keys(a, [c])] for c in cols}
    grid_b = {c: [k[0] for k in _keys(b, [cmap[c]])] for c in cols}

    def cost(key):
        ka = list(zip(*(grid_a[c] for c in key)))
        kb = list(zip(*(grid_b[c] for c in key)))
        pos = {}
        for j, k in enumerate(kb):
            if all(k):
                pos.setdefault(k, j)
        used, total = set(), 0
        for i, k in enumerate(ka):
            j = pos.get(k)
            if j is None or j in used:
                total += len(cols)
            else:
                used.add(j)
                total += sum(grid_a[c][i] != grid_b[c][j] for c in cols)
        return total + len(cols) * (len(b) - len(used)), len(used)

    def best(cands):
        res = []
        for n, key in enumerate(cands):
            ka = list(zip(*(grid_a[c] for c in key)))
            kb = list(zip(*(grid_b[c] for c in key)))
            if min(_uniq(ka), _uniq(kb)) < 0.9:
                continue
            c, hits = cost(key)
            if hits >= 0.3 * min(len(a), len(b)):
                res.append((c, n, key))
        return min(res)[2] if res else ()

    serial = {c for c in cols if is_serial(grid_a[c]) or is_serial(grid_b[c])}
    plain = [c for c in cols if c not in serial]
    return (best([(c,) for c in plain]) or best(list(combinations(plain[:12], 2)))
            or best([(c,) for c in serial]))


def _row_sim(x, y, cols):
    tot = n = 0
    for ca, cb in cols:
        p, q = cell_text(x.fields.get(ca, EMPTY)), cell_text(y.fields.get(cb, EMPTY))
        if not p and not q:
            continue
        n += 1
        if p == q:
            tot += 1
        elif p and q and not (_number(p) and _number(q)):
            tot += 0.8 * text_sim(p[:300], q[:300])
    return tot / n if n else 0


def align_rows(a, b, cmap, key=(), min_sim=0.6):
    """Returns [(old index, new index, guess?)], removed indexes, added indexes."""
    cols = list(cmap.items())
    pairs, ua, ub = [], set(), set()

    def exact(ka, kb):
        slots = defaultdict(list)
        for j, k in enumerate(kb):
            if j not in ub and any(k):
                slots[k].append(j)
        for i, k in enumerate(ka):
            if i not in ua and slots.get(k):
                j = slots[k].pop(0)
                pairs.append((i, j, False)); ua.add(i); ub.add(j)

    full_a, full_b = _keys(a, list(cmap)), _keys(b, list(cmap.values()))
    if key:
        ka, kb = _keys(a, key), _keys(b, [cmap[c] for c in key])
        ca, cb = Counter(ka), Counter(kb)
        # A repeated key is ambiguous: pair its identical rows before the rest.
        dup = {k for k in ka + kb if ca[k] > 1 or cb[k] > 1}
        exact([f if k in dup else () for f, k in zip(full_a, ka)],
              [f if k in dup else () for f, k in zip(full_b, kb)])
        exact([k if all(k) else () for k in ka], [k if all(k) else () for k in kb])
    exact(full_a, full_b)

    ra = [i for i in range(len(a)) if i not in ua]
    rb = [j for j in range(len(b)) if j not in ub]
    if len(ra) * len(rb) <= 100_000:
        cand = [(i, j) for i in ra for j in rb]
    else:                                   # large inputs: only items sharing a rare word
        idx = defaultdict(list)
        for j in rb:
            for v in {w for t in full_b[j] for w in t.split()}:
                idx[v].append(j)
        cand = {(i, j) for i in ra for v in {w for t in full_a[i] for w in t.split()}
                if 0 < len(idx.get(v, ())) <= 20 for j in idx[v]}
    sc = [(s, i, j) for i, j in cand if (s := _row_sim(a[i], b[j], cols)) >= min_sim]
    for i, j, _ in _greedy(sc):
        pairs.append((i, j, True)); ua.add(i); ub.add(j)
    pairs.sort()
    return (pairs, [i for i in range(len(a)) if i not in ua],
            [j for j in range(len(b)) if j not in ub])


def moved_pairs(pairs):
    """Old indexes that broke order (everything outside the longest rising run)."""
    tails, idx, prev = [], [], {}
    for n, (_, j, _g) in enumerate(pairs):
        p = bisect_left(tails, j)
        if p == len(tails):
            tails.append(j); idx.append(n)
        else:
            tails[p] = j; idx[p] = n
        prev[n] = idx[p - 1] if p else None
    keep, n = set(), idx[-1] if idx else None
    while n is not None:
        keep.add(n); n = prev[n]
    return {pairs[n][0] for n in range(len(pairs)) if n not in keep}
