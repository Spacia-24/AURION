"""Words to names: words on one line, lines of one text, and what a text says about a bus.

A text is (x0, y0, x1, y1, string, sureness, letter height, turned, boxes of its words); turned is 0 for level text,
1 if it reads up the page and 2 if it reads down.
"""
import math
import re
import numpy as np

WIDTH = r"[/ ]*\d{1,4}"
BITS = r"\b(\d{1,4})\s*-?\s*bits?\b"                      # "32 Bit", "64-bit"


def turned(t):
    if len(t) > 7:
        return t[7]
    return int(t[3] - t[1] > 1.5 * (t[2] - t[0]) and len(t[4]) > 2)


def size(t):
    """Height of the letters, also of text turned by 90 degrees."""
    if len(t) > 6:
        return t[6]
    return t[2] - t[0] if turned(t) else t[3] - t[1]


def _line(t):
    """From where to where the line of a text reaches across its reading direction, and its height. The box of a text
    read from pixels ends at the ink, so there it depends on which letters occur in it."""
    v = 1 if turned(t) else 0
    lo, hi = t[1 - v], t[3 - v]
    if len(t) < 10 or not t[9]:
        return lo, hi, size(t)
    above = .72 if re.search(r"[A-Z0-9bdfhkl\[\](){}/|]", t[4]) else .65 if re.search("[ijt]", t[4]) else .52
    below = .21 if re.search(r"[gjpqy\[\](){}|]", t[4]) else .12 if re.search("[_,;Q]", t[4]) else 0
    em = (hi - lo) / (above + below)
    if turned(t) == 2:                                     # reading down the page the foot of the letters is on the left
        return lo - (.21 - below) * em, hi + (.9 - above) * em, 1.1 * em
    return lo - (.9 - above) * em, hi + (.21 - below) * em, 1.1 * em


def glue(parts):
    """Lines of one name after each other. A name broken at an underscore, a slash or before a hyphen has no space there."""
    out = ""
    for p in parts:
        out += p if not out or out[-1] in "_/" or p[0] in "_" or (p[0] == "-" and len(p) > 1 and p[1].isalnum()) else " " + p
    return out


def _wall(walls, a, b, c, up):
    """Does the edge of a block stand between two words of a line? The words end at a and begin at b, at height c."""
    if walls is None or not len(walls):
        return False
    k = 1 if up else 0
    flat = np.abs(walls[:, k] - walls[:, k + 2]) < 1
    at = (walls[:, k] + walls[:, k + 2]) / 2
    lo, hi = np.minimum(walls[:, 1 - k], walls[:, 3 - k]), np.maximum(walls[:, 1 - k], walls[:, 3 - k])
    return bool((flat & (at > a - 1.5) & (at < b + 1.5) & (lo < c) & (hi > c)).any())


def phrases(words, walls=None):
    """Join words on one text line, but not through the edge of a block."""
    out, last = [], None
    up = [w for w in words if turned(w)]                   # and short words in line with them, which are not taller than wide
    up = [w for w in words if turned(w) or len(w[4]) <= 3 and any(
        abs(w[0] - o[0]) + abs(w[2] - o[2]) < .4 * (o[2] - o[0]) and -1 < max(w[1] - o[3], o[1] - w[3]) < .6 * (o[2] - o[0]) for o in up)]
    seen = [w for w in up if w[5] < 1 or len(w) > 6]       # from a picture: in no special order, and nearly always reading up
    up = [w for w in up if w not in seen] + sorted(seen, key=lambda w: (round((w[0] + w[2]) / 6), -w[1]))
    for w in up:                                           # these come in reading order, up or down the page
        h = w[2] - w[0]
        if last and abs(w[0] - last[0]) < .25 * h and abs(w[2] - last[2]) < .25 * h and -1 <= max(w[1] - last[3], last[1] - w[3]) < .6 * h and \
                not _wall(walls, min(last[3], w[3]), max(last[1], w[1]), (w[0] + w[2]) / 2, True):
            last[7] = 2 if w[1] > last[1] else 1
            last[:4] = min(last[0], w[0]), min(last[1], w[1]), max(last[2], w[2]), max(last[3], w[3])
            last[4] += " " + w[4]
            last[5] = min(last[5], w[5])
            last[8].append(tuple(w[:5]))
        else:
            last = [*w[:6], h, 0, [tuple(w[:5])], len(w) > 6]
            out.append(last)
    down = sum(t[7] == 2 for t in out) > sum(t[7] == 1 for t in out)
    for t in out:
        t[7] = t[7] or (2 if down else 1)
    level = []
    for w in sorted([w for w in words if w not in up], key=lambda w: (round(w[1] / 3), w[0])):
        for p in reversed(level[-40:]):
            h = min(p[3] - p[1], w[3] - w[1])
            if h < .9 * max(p[3] - p[1], w[3] - w[1]) and p[5] == w[5] == 1:
                continue                                   # another font size: a port name next to a block name
            if min(p[3], w[3]) - max(p[1], w[1]) > .6 * h and -1 <= w[0] - p[2] < .6 * h and not _wall(walls, p[2], w[0], (w[1] + w[3]) / 2, False):
                p[2], p[1], p[3] = w[2], min(p[1], w[1]), max(p[3], w[3])
                p[4] += " " + w[4]
                p[5] = min(p[5], w[5])
                p[6] = min(p[6], w[3] - w[1])
                p[8].append(tuple(w[:5]))
                break
        else:
            level.append([*w[:6], w[3] - w[1], 0, [tuple(w[:5])], len(w) > 6])
    for s in [t for t in level if len(t[4]) <= 2]:         # a small raised or lowered letter belongs into the word around it: I2C, V2
        for p in level:
            if p is not s and p[6] > 1.2 * s[6] and p[5] == s[5] == 1 and p[0] - .1 * p[6] < s[0] < p[2] + .12 * p[6] and p[1] - .4 * p[6] < s[1] and s[3] < p[3] + .4 * p[6]:
                parts = sorted([*p[8], *s[8]], key=lambda q: q[0])
                p[4] = parts[0][4]
                for a, b in zip(parts, parts[1:]):
                    p[4] += ("" if b[0] - a[2] < .15 * p[6] and s[8][0] in (a, b) else " ") + b[4]
                p[8], p[2] = parts, max(p[2], s[2])
                level = [t for t in level if t is not s]
                break
    return [tuple(t) for t in out + level]


def split(t, places, k):
    """One text whose words belong to different wires, as one text per place. `places`: positions along the line, k: 0 along x."""
    boxes = [next((b for b in t[8] if b[k] - 1.5 <= c <= b[k + 2] + 1.5), None) for c in places]
    if None in boxes or len(set(boxes)) != len(t[8]) or len(places) != len(t[8]):
        return None
    return [(*b, t[5], t[6], t[7], [b], *t[9:]) for b in t[8]]


def points_at(f, t, reach=30):
    """How far the text lies straight ahead of a wire end; None if it does not."""
    horiz = abs(f["u"][0]) > .7
    k = 0 if horiz else 1
    ahead = min((t[k] - f["xy"[k]]) * f["u"][k], (t[k + 2] - f["xy"[k]]) * f["u"][k])
    return float(ahead) if t[1 - k] - 1 <= f["xy"[1 - k]] <= t[3 - k] + 1 and -2 <= ahead <= reach else None


def stacked(loose, S, walls, ends):
    """Join the lines of a text that is set on several lines: centred, or flush on one side. A row of names is something
    else: wires run between them, or each has a wire end of its own pointing at it."""
    T = [t for t, _ in loose]
    n = len(T)
    L = np.concatenate([q for q in (S, walls) if q is not None and len(q)]) if (len(S) or walls is not None and len(walls)) else np.zeros((0, 4))
    below, lines = {}, [_line(t) for t in T]
    for i in range(n):
        t = T[i]
        v = 1 if turned(t) else 0                          # reading direction: 0 along x, 1 along y
        best = None
        for j in range(n):
            o = T[j]
            if i == j or loose[i][1] != loose[j][1] or turned(o) != turned(t) or re.fullmatch(WIDTH, o[4]) or \
                    re.fullmatch(WIDTH, t[4]) and not re.match(r"bits?\b", o[4], re.I):
                continue
            (t0, t1, ht), (o0, o1, ho) = lines[i], lines[j]
            h, gap = min(ht, ho), o0 - t1
            if abs(ht - ho) > .15 * h or not -.45 * h < gap < .45 * h or o0 + o1 - t0 - t1 < h:
                continue
            lo, hi = max(t[v], o[v]), min(t[v + 2], o[v + 2])
            edge = min(abs(t[v] + t[v + 2] - o[v] - o[v + 2]) / 2 / .35, abs(t[v] - o[v]) / .25, abs(t[v + 2] - o[v + 2]) / .25)
            if hi - lo < .5 * h or edge > h:
                continue
            a, b, m = (t0 + t1) / 2, (o0 + o1) / 2, (lo + hi) / 2
            if len(L):
                p, q = np.minimum(L[:, v], L[:, v + 2]), np.maximum(L[:, v], L[:, v + 2])
                at = L[:, 1 - v] + (L[:, 3 - v] - L[:, 1 - v]) * np.clip((m - L[:, v]) / np.where(q - p < .01, 1, L[:, v + 2] - L[:, v]), 0, 1)
                if ((p <= hi) & (q >= lo) & (q - p > 1) & (at > a + .15 * h) & (at < b - .15 * h)).any():
                    continue                               # a line runs between them: two names
            if best is None or gap < best[0]:
                best = gap, j
        if best and best[1] not in below.values():
            below[i] = best[1]
    out, used = [], set()
    for i in range(n):
        if i in used or i in below.values():
            continue
        chain = [i]
        while chain[-1] in below:
            chain.append(below[chain[-1]])
        used |= set(chain)
        while chain:                                       # as many lines as are set in the same way
            v = 1 if turned(T[chain[0]]) else 0
            m = 1
            for way in (lambda t: (t[v] + t[v + 2]) / 2, lambda t: t[v], lambda t: t[v + 2]):
                k = 1
                while k < len(chain) and abs(way(T[chain[k]]) - way(T[chain[0]])) <= .4 * size(T[chain[0]]):
                    k += 1
                m = max(m, k)
            part, chain = chain[:m], chain[m:]
            flush = any(max(way(T[k]) for k in part) - min(way(T[k]) for k in part) < .3 * size(T[part[0]]) for way in (lambda t: t[v], lambda t: t[v + 2]))
            count = [f for f in ends if (abs(f["u"][0]) > .7) != bool(v) and (flush or f["block"] is None)]       # port names stand flush in a column
            aimed = {k for k in part for f in count if points_at(f, T[k]) is not None}
            aims = sum(any(points_at(f, T[k]) is not None for k in part) for f in count)
            if len(part) == 1 or len(aimed) > 1 and aims > 1:
                out += [loose[k] for k in part]
                continue
            t = [T[k] for k in part]
            read = t[::-1] if turned(t[0]) == 2 else t
            out.append(((min(q[0] for q in t), min(q[1] for q in t), max(q[2] for q in t), max(q[3] for q in t), glue([q[4] for q in read]),
                         min(q[5] for q in t), min(size(q) for q in t), turned(t[0]), [b for q in read for b in q[8]], *t[0][9:]), loose[i][1]))
    return out


def in_order(texts):
    """The texts of a block in the order they are read."""
    down = any(turned(t) == 2 for t in texts)
    return sorted(texts, key=lambda t: (1, -t[0] if down else t[0], 0) if turned(t) else (0, round(t[1] / 3), t[0]))


def bits(label):
    """("AXI", "32") for "32 Bit AXI"; the width is None if the label gives none."""
    m = re.search(BITS, label, re.I)
    if not m:
        return label, None
    return re.sub(r"\s+", " ", (label[:m.start()] + " " + label[m.end():])).strip(" ,;:/-") or None, m[1]


def box_dist(t, S, dist):
    """Distance from a text box to every wire."""
    xs, ys = np.linspace(t[0], t[2], max(3, int((t[2] - t[0]) / 5))), np.linspace(t[1], t[3], max(3, int((t[3] - t[1]) / 5)))
    pts = [(x, y) for x in xs for y in (ys[0], ys[len(ys) // 2], ys[-1])] + [(x, y) for y in ys for x in (xs[0], xs[-1])]
    return np.min([dist(x, y, S) for x, y in pts], axis=0)


def apart(t, b):
    """Distance between a text and a block."""
    return math.hypot(max(b[0] - t[2], t[0] - b[2], 0), max(b[1] - t[3], t[1] - b[3], 0))
