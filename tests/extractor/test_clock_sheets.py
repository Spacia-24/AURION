"""Clock trees: flags as sources, sheets that follow each other, names above the boxes, and drawings that are no block diagrams."""
import math
import cv2
import fitz
import numpy as np
from diagram_extractor import extract_page
from diagram_extractor.link import by_block, connections
from .test_drawing_styles import head


def flag(p, x, y, name, w=90):
    p.draw_polyline([(x, y - 9), (x + w - 9, y - 9), (x + w, y), (x + w - 9, y + 9), (x, y + 9)], closePath=True)
    p.insert_text((x + 6, y + 3), name, fontsize=8)
    return x + w, y


def mux(p, x, y, name, n=2):
    p.draw_polyline([(x, y), (x + 34, y + 9), (x + 34, y + 20 * n - 1), (x, y + 20 * n + 8)], closePath=True)
    p.insert_text((x + 17 - 2.2 * len(name), y - 4), name, fontsize=8)
    ins = [(x, y + 14 + 20 * k) for k in range(n)]
    for k, q in enumerate(ins):
        p.insert_text((x + 4, q[1] + 3), str(k), fontsize=7)
    return ins, (x + 34, y + 10 * n + 4)


def wire(p, *pts, arrow=True):
    p.draw_polyline(pts)
    if arrow:
        head(p, *pts[-1])


def rows(*pages):
    got = connections([dict(extract_page(p), page=k + 1) for k, p in enumerate(pages)])
    return {(r["from_block"], r["from_port"], r["to_block"], r["to_port"], r["direction"], r["status"]) for r in got}


def sheet(w=600, h=400):
    return fitz.open().new_page(width=w, height=h)


def test_a_flag_is_the_source_of_all_it_leads_to():
    p = sheet()
    x, y = flag(p, 40, 100, "OSC0 25 MHz")
    for k, name in enumerate(("MUX_A", "MUX_B", "MUX_C")):
        ins, _ = mux(p, 300, 80 + 90 * k, name)
        wire(p, (200, ins[0][1]), ins[0])
        p.draw_circle((200, ins[0][1]), 1.6, fill=(0, 0, 0))
    p.draw_line((x, y), (200, y))
    p.draw_line((200, min(y, 94)), (200, 274))
    assert rows(p) == {("(external)", "OSC0 25 MHz", f"MUX_{c}", "0", "forward", "ok") for c in "ABC"}


def test_sheets_that_follow_each_other():
    a, b = sheet(), sheet()
    _, out = mux(a, 100, 100, "SEL_X")
    wire(a, out, (400, out[1]), arrow=False)
    flag(a, 400, out[1], "CLK_X (Sh 2)")
    x, y = flag(b, 40, 120, "CLK_X (Sh 1)")
    b.draw_rect((300, 100, 380, 150))
    b.insert_text((325, 128), "UART", fontsize=9)
    wire(b, (x, y), (300, y))
    assert rows(a, b) == {("SEL_X", "(output)", "UART", "(left #1)", "forward", "ok")}


def test_the_same_input_on_two_sheets_is_no_wire_between_them():
    pages = []
    for name in ("CPU", "DMA"):
        p = sheet()
        x, y = flag(p, 40, 120, "OSC0")
        p.draw_rect((300, 100, 380, 150))
        p.insert_text((325, 128), name, fontsize=9)
        wire(p, (x, y), (300, y))
        pages.append(p)
    assert {(q[0], q[1], q[2]) for q in rows(*pages)} == {("(external)", "OSC0", "CPU"), ("(external)", "OSC0", "DMA")}


def test_name_above_a_box_with_its_function_inside():
    p = sheet()
    for k, n in enumerate((4, 5, 8)):
        y = 80 + 80 * k
        p.draw_rect((200, y, 240, y + 24))
        p.insert_text((215, y + 16), f"/{n}", fontsize=9, fontname="hebo")
        p.insert_text((203, y - 4), f"DIV_{k}", fontsize=8)
        p.draw_rect((400, y - 6, 480, y + 30))
        p.insert_text((430, y + 15), f"IP{k}", fontsize=9)
        wire(p, (240, y + 12), (400, y + 12))
    g = dict(extract_page(p), page=1)
    e = connections([g])
    assert {(r["from_block"], r["to_block"]) for r in e} == {(f"DIV_{k}", f"IP{k}") for k in range(3)}
    assert {(r["block"], r["text_inside"]) for r in by_block([g], e) if r["block"].startswith("DIV")} == {("DIV_0", "/4"), ("DIV_1", "/5"), ("DIV_2", "/8")}


def test_wires_of_one_length_are_not_the_rules_of_a_table():
    p = sheet(600, 500)
    for k in range(6):
        y = 60 + 60 * k
        for x, name in ((100, "SRC"), (400, "DST")):
            p.draw_rect((x, y, x + 60, y + 30))
            p.insert_text((x + 18, y + 19), f"{name}{k}", fontsize=9)
        p.draw_line((160, y + 15), (400, y + 15))
        p.insert_text((200, y + 11), f"net_{k}", fontsize=8)
        p.insert_text((250, y + 11), f"bus_{k}", fontsize=8)
    got = connections([dict(extract_page(p), page=1)])
    assert {(r["from_block"], r["to_block"]) for r in got} == {(f"SRC{k}", f"DST{k}") for k in range(6)}


def test_a_timing_diagram_gives_no_rows():
    p = sheet(600, 700)
    for k, name in enumerate(("clk", "cmd", "data", "ready")):
        y, x, up = 100 + 50 * k, 120, False
        p.insert_text((60, y - 5), name, fontsize=9)
        for step in (70, 110, 90, 130)[k:] + (60,):
            a, b = (y - 20, y) if up else (y, y - 20)
            p.draw_polyline([(x, a), (x + step, a), (x + step + 6, b)])
            x, up = x + step + 6, not up
    for x in (190, 306):
        p.draw_line((x, 70), (x, 270), dashes="[4 3] 0")
    wire(p, (250, 72), (190, 72))
    wire(p, (250, 72), (306, 72))
    p.insert_text((240, 68), "T1", fontsize=8)
    g = extract_page(p)
    assert not g["connections"] and "diagram" not in g["kinds"]


def test_a_round_terminal_in_a_wire():
    p = sheet()
    for x, name in ((100, "TX"), (400, "RX")):
        p.draw_rect((x, 100, x + 60, 150))
        p.insert_text((x + 22, 128), name, fontsize=10)
    p.draw_line((160, 125), (246, 125))
    wire(p, (254, 125), (400, 125))
    p.draw_circle((250, 125), 4, color=(0, 0, 0), fill=(1, .8, .6))
    assert {(q[0], q[2], q[4], q[5]) for q in rows(p)} == {("TX", "RX", "forward", "ok")}


def test_picture_with_a_stepped_wire_and_a_short_control():
    """A wire that shifts by two pixels, and an enable that is only a few points long."""
    p = sheet(500, 300)
    p.draw_rect((60, 100, 120, 140))
    p.insert_text((78, 124), "DIV", fontsize=10)
    y = 120
    top = [(200 + 30 + 20 * math.sin(t), y - 20 * math.cos(t)) for t in np.linspace(0, math.pi, 25)]
    p.draw_polyline([(200, y - 20), *top, (200, y + 20)], closePath=True)
    p.insert_text((212, 124), "ICG", fontsize=9)
    p.draw_line((225, 140), (225, 146))
    p.insert_text((206, 154), "EN_GATE", fontsize=8)
    wire(p, (120, y), (200, y))
    p.draw_rect((400, 90, 470, 150))
    p.insert_text((420, 123), "UART", fontsize=10)
    wire(p, (250, y), (320, y), (320, y - 1), (400, y - 1))
    x = p.get_pixmap(dpi=250)
    q = fitz.open().new_page(width=500, height=300)
    img = np.frombuffer(x.samples, np.uint8).reshape(x.h, x.stride)[:, :x.w * 3].reshape(x.h, x.w, 3)
    q.insert_image(q.rect, stream=cv2.imencode(".png", img)[1].tobytes())
    got = {(r[0], r[1], r[2], r[4]) for r in rows(q)}
    assert ("DIV", "(right #1)", "ICG", "forward") in got
    assert ("ICG", "(output)", "UART", "forward") in got
    assert ("(external)", "EN_GATE", "ICG", "forward") in got
