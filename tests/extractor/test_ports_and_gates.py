"""Small boxes that are ports, blocks divided into parts, names on several lines, and logic gates by their shape."""
import math
import pymupdf as fitz
import pytest
from diagram_extractor import extract_page
from diagram_extractor.link import connections

BLACK = (0, 0, 0)


def page():
    return fitz.open().new_page(width=700, height=420)


def box(p, x0, y0, x1, y1, *lines, size=9, at=None):
    p.draw_rect((x0, y0, x1, y1))
    x = at or (x0 + x1) / 2
    for i, t in enumerate(lines):
        p.insert_text((x - fitz.get_text_length(t, fontsize=size) / 2, (y0 + y1) / 2 + 3 + (i - (len(lines) - 1) / 2) * 1.2 * size), t, fontsize=size)


def tip(p, x, y, d=1):
    p.draw_polyline([(x - 8 * d, y - 3.5), (x, y), (x - 8 * d, y + 3.5)], color=BLACK, fill=BLACK, closePath=True)


def rows(p):
    return connections([dict(extract_page(p), page=1)])


def ends(p):
    return sorted((r["from_block"], r["from_port"], r["to_block"], r["to_port"]) for r in rows(p))


@pytest.mark.parametrize("letters", ["M S", "S M", "A B", "AR AW"])
def test_a_small_box_at_the_edge_is_a_port_of_its_block(letters):
    a, b = letters.split()
    p = page()
    box(p, 60, 100, 160, 180, "UART", at=95)
    box(p, 142, 130, 160, 146, a)
    box(p, 300, 60, 340, 300, "XBAR", size=8, at=325)
    box(p, 300, 130, 318, 146, b)
    p.draw_line((160, 138), (300, 138))
    tip(p, 300, 138)
    assert ends(p) == [("UART", a, "XBAR", b)]


def test_ports_with_the_same_letter_are_told_apart():
    p = page()
    box(p, 60, 60, 160, 300, "XBAR", at=95)
    for i, n in enumerate(("RAM", "ROM")):
        y = 100 + 100 * i
        box(p, 142, y, 160, y + 16, "M")
        box(p, 300, y - 12, 380, y + 28, n)
        p.draw_line((160, y + 8), (300, y + 8))
        tip(p, 300, y + 8)
    assert ends(p) == [("XBAR", "M (right #1)", "RAM", "(left #1)"), ("XBAR", "M (right #2)", "ROM", "(left #1)")]


def test_a_letter_in_front_of_a_name_in_one_frame():
    p = page()
    box(p, 60, 100, 140, 140, "CPU")
    box(p, 300, 110, 400, 130, "I2C", at=360)
    box(p, 300, 110, 320, 130, "S")
    p.draw_line((140, 120), (300, 120))
    tip(p, 300, 120)
    assert ends(p) == [("CPU", "(right #1)", "I2C", "S")]


def test_blocks_inside_a_subsystem_are_no_ports():
    p = page()
    box(p, 60, 60, 420, 300)
    p.insert_text((70, 76), "SUBSYSTEM", fontsize=9)
    box(p, 100, 120, 200, 180, "FETCH")
    box(p, 280, 120, 380, 180, "DECODE")
    p.draw_line((200, 150), (280, 150))
    tip(p, 280, 150)
    assert ends(p) == [("FETCH", "(right #1)", "DECODE", "(left #1)")]


def test_a_divided_block_has_a_name_in_every_part():
    p = page()
    box(p, 300, 100, 400, 220)
    p.draw_line((300, 160), (400, 160))
    for y, t in ((133, "STATUS"), (193, "CONTROL")):
        p.insert_text((350 - fitz.get_text_length(t, fontsize=9) / 2, y), t, fontsize=9)
    box(p, 60, 120, 140, 200, "HOST")
    for y in (130, 190):
        p.draw_line((140, y), (300, y))
        tip(p, 300, y)
    assert {(a, c) for a, _, c, _ in ends(p)} == {("HOST", "CONTROL"), ("HOST", "STATUS")}


def test_names_on_several_lines_and_the_width_in_them():
    p = page()
    box(p, 60, 100, 160, 180, "Interrupt", "Control and", "Pacing Logic")
    box(p, 380, 100, 480, 180, "MEM")
    p.draw_line((160, 140), (380, 140))
    tip(p, 380, 140)
    for i, t in enumerate(("64 Bit", "AXI4", "SYSCLK")):
        p.insert_text((270 - fitz.get_text_length(t, fontsize=7) / 2, 118 + 8.4 * i), t, fontsize=7)
    r = rows(p)
    assert [(q["signal"], q["width"], q["from_block"], q["to_block"]) for q in r] == [("AXI4 SYSCLK", "64", "Interrupt Control and Pacing Logic", "MEM")]


def test_an_arrow_drawn_up_to_the_frame_goes_to_the_name_outside():
    p = page()
    box(p, 60, 60, 420, 300)
    p.insert_text((70, 290), "CONTROLLER", fontsize=9)
    box(p, 200, 120, 300, 180, "ERROR")
    p.draw_line((250, 180), (250, 294))
    p.draw_polyline([(246, 291), (250, 300), (254, 291)], color=BLACK, fill=BLACK, closePath=True)
    p.insert_text((226, 316), "ERRINT", fontsize=9)
    assert ends(p) == [("ERROR", "(bottom #1)", "(external)", "ERRINT")]


# --- gates ---------------------------------------------------------------------------------------------------------

def arc(cx, cy, rx, ry, a, b, n=12):
    return [(cx + rx * math.cos(math.radians(a + (b - a) * i / n)), cy + ry * math.sin(math.radians(a + (b - a) * i / n))) for i in range(n + 1)]


def strokes(kind, w=44, h=36):
    """The outline of a gate with its output on the right, as rows of points around (0, 0)."""
    l, r, t, b = -w / 2, w / 2, -h / 2, h / 2
    if kind == "buffer":
        return [[(l, t), (r, 0), (l, b), (l, t)]]
    if kind == "and":
        return [[(r - h / 2, b), (l, b), (l, t), (r - h / 2, t)], arc(r - h / 2, 0, h / 2, h / 2, -90, 90)]
    front = [(l + w * .35 + (w * .65) * math.sin(math.radians(a)), t + (h / 2) * (1 - math.cos(math.radians(a)))) for a in range(0, 91, 9)]
    back = [(l + .16 * w * math.cos(math.asin(y / (h / 2)) if abs(y) < h / 2 else math.pi / 2), y) for y in [t + h * i / 12 for i in range(13)]]
    return [[(l, t), front[0]], front, [(x, -y) for x, y in front[::-1]], [(front[0][0], b), (l, b)], back[::-1]]


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
@pytest.mark.parametrize("one_path", [True, False])
@pytest.mark.parametrize("inverted", [False, True])
@pytest.mark.parametrize("kind", ["buffer", "and", "or", "xor"])
def test_gates(kind, inverted, one_path, turn):
    p = page()
    c, s = round(math.cos(math.radians(turn))), round(math.sin(math.radians(turn)))
    at = lambda x, y: (350 + x * c - y * s, 210 + x * s + y * c)
    parts = strokes("or" if kind == "xor" else kind)
    if one_path:
        parts = [[q for part in parts for q in part]]
    for q in parts:
        p.draw_polyline([at(*v) for v in q])
    if kind == "xor":
        p.draw_polyline([at(x - 5, y) for x, y in strokes("or")[4]])
    if inverted:
        p.draw_circle(at(22 + 3, 0), 3)
    reach = 100
    for y, n in ((-9, "alpha"), (9, "beta")) if kind != "buffer" else ((0, "alpha"),):
        x = -22 + (.16 * 44 * math.cos(math.asin(y / 18)) if kind in ("or", "xor") else 0)
        p.draw_line(at(x, y), at(-reach, y))
        q = at(-reach - 45, y * 4)
        p.draw_line(at(-reach, y), at(-reach, y * 4))
        p.draw_line(at(-reach, y * 4), q)
        box(p, q[0] - 25, q[1] - 12, q[0] + 25, q[1] + 12, n)
    p.draw_line(at(22 + 6 * inverted, 0), at(reach, 0))
    q = at(reach + (25 if c else 12), 0)
    box(p, q[0] - 25, q[1] - 12, q[0] + 25, q[1] + 12, "gamma")
    got = {(r["from_block"].split("_")[0], r["to_block"].split("_")[0], r["direction"]) for r in rows(p)}
    name = {"buffer": "not", "and": "nand", "or": "nor", "xor": "xnor"}[kind] if inverted else kind
    want = {("alpha", name, "forward"), (name, "gamma", "forward")} | ({("beta", name, "forward")} if kind != "buffer" else set())
    assert got == want


def test_a_bar_chart_gives_no_connections():
    p = page()
    p.draw_line((100, 60), (100, 300))
    p.draw_line((100, 300), (500, 300))
    for i in range(6):
        p.insert_text((70, 303 - 40 * i), f"{20 * i}", fontsize=8)
        p.draw_line((96, 300 - 40 * i), (100, 300 - 40 * i))
    for i, v in enumerate((60, 120, 200, 180)):
        p.draw_rect((130 + 90 * i, 300 - v, 180 + 90 * i, 300), fill=(.3, .4, .7))
        p.insert_text((145 + 90 * i, 296 - v), str(v // 2), fontsize=8)
    g = extract_page(p)
    assert not connections([dict(g, page=1)]) and "chart" in g["kinds"]
