"""Ways of drawing found in published specs: every program that makes PDFs draws the same thing differently."""
import pymupdf as fitz
import pytest
from diagram_extractor import extract_page
from diagram_extractor.link import connections


def sheet(names=("CPU", "MEM")):
    p = fitz.open().new_page(width=600, height=400)
    for n, x in zip(names, (80, 400)):
        p.draw_rect((x, 120, x + 100, 220))
        p.insert_text((x + 35, 172), n, fontsize=10)
    return p


def rows(p):
    return [(c["signal"], c["from_block"], c["to_block"], c["direction"], c["status"]) for c in connections([dict(extract_page(p), page=1)])]


def head(p, x, y, fill=(0, 0, 0)):
    p.draw_polyline([(x - 9, y - 4), (x, y), (x - 9, y + 4)], color=None, fill=fill, closePath=False)


@pytest.mark.parametrize("size", [.4, 1, 3])
def test_wires_drawn_as_thin_filled_shapes(size):
    p = sheet()
    p.draw_polyline([(180, 159.6), (392, 159.6), (392, 160.4), (180, 160.4)], color=None, fill=(0, 0, 0), closePath=False)
    head(p, 400, 160)
    p.insert_text((270, 156), "req", fontsize=9)
    d = fitz.open()
    q = d.new_page(width=600 * size, height=400 * size)
    q.show_pdf_page(q.rect, p.parent, 0)
    assert rows(q) == [("req", "CPU", "MEM", "forward", "ok")]


def test_dash_dot_frame_is_no_wire():
    p = sheet()
    p.draw_line((180, 160), (400, 160))
    head(p, 400, 160)
    p.insert_text((200, 156), "req", fontsize=9)
    for a in range(0, 248, 16):                            # long and short pieces in turn, as a program without dash patterns draws them
        for b, c in ((a, a + 8), (a + 11, a + 13)):
            for y in (90, 258):
                p.draw_line((60 + min(b, 240), y), (60 + min(c, 240), y))
            for x in (60, 300):
                if b < 168:
                    p.draw_line((x, 90 + b), (x, 90 + min(c, 168)))
    assert [r for r in rows(p) if r[1] == "CPU" and r[2] == "MEM"] == [("req", "CPU", "MEM", "forward", "ok")]


def test_wire_to_the_outside_takes_the_name_along_it():
    p = sheet()
    p.draw_line((500, 170), (560, 170))
    head(p, 560, 170)
    p.insert_text((512, 166), "INT_O", fontsize=9)
    p.insert_text((80, 330), "Figure 3: a caption that is not the name of anything", fontsize=10)
    p.draw_line((130, 220), (130, 300))
    p.draw_polyline([(126, 291), (130, 300), (134, 291)], color=None, fill=(0, 0, 0))
    p.insert_text((134, 262), "scan", fontsize=9)
    c = {r["signal"]: (r["from_block"], r["to_port"]) for r in connections([dict(extract_page(p), page=1)])}
    assert c == {"INT_O": ("MEM", "INT_O"), "scan": ("CPU", "scan")}


def test_slanted_dashed_wire():
    p = sheet()
    n = 24
    for i in range(n):
        t, u = i / n, (i + .6) / n
        p.draw_line((180 + 220 * t, 140 + 60 * t), (180 + 220 * u, 140 + 60 * u))
    assert [(a, b) for _, a, b, *_ in rows(p)] == [("CPU", "MEM")]


def test_boxes_on_top_of_each_other_are_no_table():
    p = fitz.open().new_page(width=600, height=400)
    for i, n in enumerate(("TX_FIFO", "RX_FIFO")):
        p.draw_rect((250, 150 + 30 * i, 340, 180 + 30 * i))
        p.insert_text((270, 169 + 30 * i), n, fontsize=9)
    p.draw_rect((60, 120, 140, 240))
    p.insert_text((85, 182), "BUS", fontsize=9)
    for y in (165, 195):
        p.draw_line((140, y), (250, y))
        head(p, 250, y)
    assert sorted((a, b) for _, a, b, *_ in rows(p)) == [("BUS", "RX_FIFO"), ("BUS", "TX_FIFO")]


def test_timing_diagram_gives_no_connections():
    p = fitz.open().new_page(width=600, height=400)
    for k, (name, step) in enumerate((("clk", 20), ("req", 45), ("ack", 60))):
        x, y, up = 100, 100 + 50 * k, False
        p.insert_text((60, y - 4), name, fontsize=9)
        while x < 540:
            p.draw_line((x, y - 18 * up), (x + step - 3, y - 18 * up))
            p.draw_line((x + step - 3, y - 18 * up), (x + step, y - 18 * (not up)))
            x, up = x + step, not up
    g = extract_page(p)
    assert not connections([dict(g, page=1)]) and "timing diagram" in g["kinds"]


def test_slim_arrowheads():
    p = sheet()
    p.draw_line((180, 160), (394, 160))
    p.draw_polyline([(392, 158.9), (400, 160), (392, 161.1)], color=None, fill=(0, 0, 0), closePath=True)
    p.insert_text((270, 156), "req", fontsize=9)
    assert rows(p) == [("req", "CPU", "MEM", "forward", "ok")]


def test_a_wire_ends_at_the_block_its_arrowhead_touches():
    """The line itself stops at the frame around the block, and only the arrowhead goes on."""
    p = fitz.open().new_page(width=600, height=400)
    p.draw_rect((100, 60, 500, 300))
    p.insert_text((108, 76), "CHIP", fontsize=9)
    p.draw_rect((106, 160, 200, 220))
    p.insert_text((140, 193), "JTAG", fontsize=9)
    p.draw_line((40, 190), (99, 190))
    head(p, 106, 190)
    p.insert_text((18, 193), "tck", fontsize=9)
    assert [(a, b) for _, a, b, *_ in rows(p)] == [("(external)", "JTAG")]


def test_the_same_name_outside_twice_is_not_one_wire():
    """Two blocks that both send to the host are not connected to each other."""
    a, b = sheet(), sheet(("DMA", "USB"))
    for p in (a, b):
        p.draw_line((500, 170), (560, 170))
        head(p, 560, 170)
        p.insert_text((564, 173), "HOST", fontsize=9)
    got = connections([dict(extract_page(a), page=1), dict(extract_page(b), page=2)])
    assert [(r["from_block"], r["to_block"], r["to_port"]) for r in got] == [("MEM", "(external)", "HOST"), ("USB", "(external)", "HOST")]


def test_name_below_a_rising_wire_beside_the_block():
    p = fitz.open().new_page(width=600, height=400)
    for x, y, name in ((100, 220, "CPU"), (400, 60, "MEM")):
        p.draw_rect((x, y, x + 100, y + 80))
        p.insert_text((x + 38, y + 43), name, fontsize=11)
    p.draw_line((200, 260), (400, 100))
    p.draw_polyline([(400, 100), (393, 108.6), (389.6, 104.6)], color=None, fill=(0, 0, 0), closePath=True)
    p.insert_text((203, 270), "req_o", fontsize=8)
    assert rows(p) == [("req_o", "CPU", "MEM", "forward", "ok")]
