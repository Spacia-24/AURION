"""Second look at the names read from a scan, using the rest of the page.

A name is usually written more than once and in the same lettering as its neighbours. Both help where a single
label cannot be decided on its own: vco_o or VCO_0, bus_io or bus_10, lck1 or Ick1.
"""
import re
from collections import Counter, defaultdict
from pathlib import Path

GUESS = .4                 # confidence of a mark that is only plausible as a 1
SAME = str.maketrans("OoIl|", "00111")      # misread for each other whatever the case of the name
BOTH = "cosuvwxz"          # capitals of these letters only differ in size


def skeleton(name):
    """The same for all spellings that OCR mixes up."""
    return re.sub(r"[^A-Za-z0-9\[\]:]", "", name).lower().translate(str.maketrans("oil|", "0111"))


def _letters(text, heights):
    """Pairs of letter and height, if the two can be matched up."""
    t = re.sub(r"[_ .\-]", "", text)
    return list(zip(t, heights)) if len(t) == len(heights) else []


def _case(words):
    """Settle capitals by the size of clearly small and clearly tall letters in the labels around."""
    known = []
    for k, w in enumerate(words):
        q = _letters(w[4], w[6])
        low = sorted(h for ch, h in q if ch in "aemnr")
        high = sorted(h for ch, h in q if ch in "bdfhkl" or ch in "ABDEFGHKLMNPRT")
        for v, size in ((low, 0), (high, 1)):
            if v:
                known.append((k, (w[0] + w[2]) / 2, (w[1] + w[3]) / 2, v[len(v) // 2], size))
    out = []
    for k, w in enumerate(words):
        text, sure = w[4], w[5]
        q = _letters(text, w[6])
        open_ = [i for i, (ch, _) in enumerate(q) if ch.lower() in BOTH or ch == "0"]
        fixed = [ch for ch, _ in q if ch.isalpha() and ch.lower() not in BOTH and ch not in "lI"]
        if open_ and not fixed and len([1 for ch, _ in q if ch.lower() in BOTH and ch.isalpha()]):
            x, y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
            near = sorted((abs(a - x) + abs(b - y), h, size) for j, a, b, h, size in known if j != k)[:14]
            marks, i = list(text), -1
            for p, ch in enumerate(text):
                if re.match(r"[_ .\-]", ch):
                    continue
                i += 1
                if i not in open_ or not near:
                    continue
                gap = {s: min((abs(h - q[i][1]) for _, h, size in near if size == s), default=9) for s in (0, 1)}
                tall = gap[1] < gap[0]
                if ch in "oO0":
                    marks[p] = ("0" if ch == "0" or q_lower(text) else "O") if tall else "o"
                elif ch.isalpha():
                    marks[p] = ch.upper() if tall else ch.lower()
            if "".join(marks) != text:
                text, sure = "".join(marks), min(sure, .5)
        if not q and len(w[6]) == 1 and near_letters(known, w, k) and re.fullmatch("[acemnrsuvwxz][oO0]", text):
            text = text[0] + "0" if near_letters(known, w, k)(w[6][0]) else text[0] + "o"      # two letters that touch
            sure = min(sure, .5)
        if re.fullmatch(r"I[a-z0-9]*_[a-z0-9_\[\]:]*", text) or re.fullmatch(r"I[aeiou0-9][a-z0-9\[\]:]*", text):
            text = "l" + text[1:]                          # a lone capital I in a name in small letters is an l
        text = re.sub(r"(?<![A-Za-z0-9_])ln(?=[a-z]{2,}(?![a-z0-9]*_))", "In", text)       # but Interrupt, Interface, Input
        text = re.sub(r"(?<=[a-z])O(?![A-Za-z])", "0", text)
        if len(re.findall("[A-Z]", text)) >= 2:            # and between capitals it is a capital I
            text = re.sub(r"(?<=[A-Z])l(?=[A-Z0-9]|$)", "I", text)
            text = "".join(t.replace("l", "I") if re.fullmatch(r"[A-Z0-9l\[\]:()]+", t) and (re.search("[A-Z]", t) or re.search("l", t[1:-1])) else t for t in re.split("([_ ])", text))
        if re.search("[a-z]0[a-z]", text):                 # a zero between two small letters is an o
            text, sure = re.sub("(?<=[a-z])0(?=[a-z])", "o", text), min(sure, .5)
        if "O" in text and q_lower(text) and not re.search("[A-NP-Z]", text):
            text, sure = text.replace("O", "o"), min(sure, .5)
        out.append((*w[:4], text, sure))
    return out


def near_letters(known, w, k):
    """A test for "is this height that of a tall letter", judged by the labels around."""
    x, y = (w[0] + w[2]) / 2, (w[1] + w[3]) / 2
    near = sorted((abs(a - x) + abs(b - y), h, size) for j, a, b, h, size in known if j != k)[:14]
    if not near:
        return None
    return lambda t: min((abs(h - t) for _, h, z in near if z), default=9) < min((abs(h - t) for _, h, z in near if not z), default=9)


def q_lower(text):
    return bool(re.search("[a-z]", text))


def agree(words):
    """Where the same name was read in several spellings, take the one read most surely."""
    words = _case(words)
    # the parts of a name are written alike in all names they stand in: MCAN0 in MCAN0_CLK and in CTRL_MCAN0_SEL
    part = defaultdict(Counter)
    for w in words:
        for t in set(re.split(r"[_ \[\]:()]", w[4])):
            if len(t) > 2 and re.search("[A-Za-z]", t):
                part[t.translate(SAME)][t] += w[5]

    def usual(m):
        c = part.get(m[0].translate(SAME))
        best = max(c, key=c.get) if c else m[0]
        if sum(c.values()) < 2 if c else True:             # a thin I is easily lost: CSSG0 where the others say ICSSG0
            whole = {t for q in part.values() for t, v in q.items() if v >= 2 and len(t) == len(m[0]) + 1 and any(t[:i] + t[i + 1:] == m[0] for i, ch in enumerate(t) if ch in "Il1")}
            if len(whole) == 1:
                return whole.pop()
        return best if c and len(best) == len(m[0]) and c[best] >= 2 and c[best] > 1.5 * c[m[0]] else m[0]
    fixed = [re.sub(r"[^_ \[\]:()]{3,}", usual, w[4]) for w in words]
    words = [w if t == w[4] else (*w[:4], t, min(w[5], .5)) for w, t in zip(words, fixed)]
    group = defaultdict(lambda: defaultdict(float))
    for w in words:
        group[skeleton(w[4])][w[4]] += w[5] ** 2 + .01
    # a last letter that was lost, if the page has just one name that fits
    seen = Counter(w[4] for w in words if w[5] > .5)
    whole = {n for n, k in seen.items() if k > 1}
    words = [w if not w[4].endswith("_") or len(c := {n for n in whole if n[:-1] == w[4]}) != 1 else (*w[:4], c.pop(), .5) for w in words]
    trusted = defaultdict(set)
    for w in words:
        if w[5] > .5:
            trusted[skeleton(w[4])].add(w[4])
    out = []
    for w in words:
        if len(trusted[skeleton(w[4])]) > 1:               # two spellings, both read clearly: a person has to look
            w = (*w[:5], min(w[5], .5))
        g = group[skeleton(w[4])]
        best = max(g, key=g.get)
        if len(skeleton(w[4])) >= 2 and best != w[4] and g[best] > 1.5 * g[w[4]]:
            out.append((*w[:4], best, min(w[5], .5)))
        else:
            out.append(w)
    return out



# --- names in small pictures, where one reading is not enough ---------------

ALIKE = str.maketrans("0QD1LJT|5398G64", "OOOIIIIISSSBCCA")  # letters that a small picture cannot tell apart


def own_words(path=Path(__file__).parent.parent / "words.txt"):
    """The reader has no words of its own. Signal names of a project can be put into words.txt; an empty file is fine."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {w for t in lines if not t.lstrip().startswith("#") for w in re.split(r"[\s,;_]+", t.strip().upper()) if len(w) > 1}


def _split(text, words):
    """Put a lost "_" back between two known words: I2CISDA is I2C_SDA."""
    def cut(m):
        t = m[0]
        found = {f"{t[:i]}_{t[k:]}" for i in range(2, len(t) - 1) if t[:i] in words for k in (i, i + 1) if t[k:] in words and (k == i or t[i] in "I1JL")}
        return found.pop() if t not in words and len(found) == 1 else t
    return re.sub(r"[A-Z0-9]+", cut, text)


def tidy(text):
    """Remove the ends of the wire and stray marks from around a name."""
    text = re.sub(r"^[^A-Za-z0-9(\[/#+]+|[^A-Za-z0-9)\]#+]+$", "", text)
    if not re.search(r"\[[\d: ]+\]", text):               # square brackets only stand around bit numbers
        text = text.replace("[", "(").replace("]", ")")
    while text.count(")") > text.count("(") and text.endswith(")"):
        text = text[:-1]
    if text.count("(") == text.count(")") + 1:
        text += ")"
    return text


def _known(word, words):
    """The known word this one stands for: itself, or the only one that looks like it. None if there is none."""
    m = re.fullmatch(r"(.*[A-Za-z])(\d+)", word)
    for whole, tail in [(word, "")] + ([m.groups()] if m else []):
        if whole in words:
            return word
    for whole, tail in [(word, "")] + ([m.groups()] if m else []):
        same = {w for w in words if w.translate(ALIKE) == whole.translate(ALIKE)}
        if len(same) == 1 and re.search("[A-Z]", whole):
            return same.pop() + tail
    return "I" + word if "I" + word in words else None     # a thin I in front is easily lost


def settle(readings, on_wire):
    """Choose one text from the readings of each strip: [(text, sure)].
    For names on a wire, a reading made of words that stand elsewhere on the page too counts more than one that is not."""
    readings = [[tidy(t) for t in v] for v in readings]
    letters = "".join(t for v, w in zip(readings, on_wire) if w for t in v)
    letters = re.sub("[^A-Za-z]", "", letters)
    capitals = letters and sum(c.isupper() for c in letters) > .7 * len(letters)
    under = sum("_" in "".join(v) for v, w in zip(readings, on_wire) if w) >= 3
    out = [None] * len(readings)
    words = given = own_words()
    for turn in (0, 1):
        for i, v in enumerate(readings):
            if on_wire[i] and capitals:
                t, sure = _signal([t.upper() for t in v], words, given, under)
                if re.match(r"[01568]\w*[A-Z]", t):         # no signal name begins with a digit
                    t, sure = t[0].translate(str.maketrans("01568", "OISGB")) + t[1:], False
                out[i] = t, sure
        again = Counter(w for o in out if o for w in set(o[0].split("_")) if len(w) > 1)
        words = words | {w for w, n in again.items() if n > 1}    # what stands in two names of this page is usual here
    for i, v in enumerate(readings):
        if out[i] is None:
            same = Counter(re.sub("[ _]", "", t) for t in v)      # spaces and "_" are easily missed and do not count here
            text, n = same.most_common(1)[0]
            out[i] = max((t for t in v if re.sub("[ _]", "", t) == text), key=lambda t: (t.count("_"), t.count(" "))), n == len(v)
    rest = [i for i in range(len(readings)) if not (on_wire[i] and capitals)]
    bare = lambda t: t.replace(" ", "")
    votes = [Counter(bare(t) for t in v) for v in readings]
    for i in rest:                                         # the same words elsewhere on the page may have been read better
        a = bare(out[i][0])
        for j in rest:
            b = bare(out[j][0])
            if a != b and len(a) == len(b) and votes[i][b] and votes[j][b] > votes[i][a] and out[j][1] and \
                    all(p == q or p.islower() and q.islower() for p, q in zip(a, b)):
                out[i] = out[j][0], votes[i][b] > 1
                break
    names = {o[0].replace("_", ""): o[0] for o in out if "_" in o[0]}
    for i in range(len(out)):                              # ACCELINT2 beside ACCEL_INT has lost its "_"
        t, sure = out[i]
        m = re.fullmatch(r"([A-Z]+)(\d)", t)
        if on_wire[i] and m and m[1] in names:
            out[i] = names[m[1]] + m[2], sure
    return out


def _signal(v, words, given, under):
    votes, good, added = Counter(), {}, set()
    for t in v:
        t = _split(t, words) if under else t
        parts = [p for p in (re.split(r"[^A-Z0-9\[\]:/]+", t) if under else re.split(r"[^A-Z0-9\[\]:/_]+", t)) if p]
        if not parts:
            continue
        found = [_known(p, words) for p in parts]
        name = ("_" if under else " ").join(f or p for f, p in zip(found, parts))
        votes[name] += 1
        if any(f and len(f) > len(p) for f, p in zip(found, parts)):
            added.add(name)
        long = [f for f, p in zip(found, parts) if len(p) > 1]
        good[name] = sum(f is not None for f in long) / max(len(long), 1)
    if not votes:
        return "", False
    name = max(votes, key=lambda t: votes[t] / len(v) + .8 * good[t])
    if votes[name] > 1 and votes[name] / len(v) + .4 * good[name] >= .6 and name not in added and good[name] > .5 or votes[name] >= .8 * len(v):
        return name, True
    # unclear: one letter away from just one known word is the best guess, but stays marked as a guess
    for t in sorted(votes, key=votes.get, reverse=True):
        near = {w for w in given if len(w) == len(t) > 3 and sum(a != b for a, b in zip(w, t)) == 1}
        if len(near) == 1:
            return near.pop(), False
    return name, False
