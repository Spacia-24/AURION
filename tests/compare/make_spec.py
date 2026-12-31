"""Builds small datasheet-style PDFs so tests can plant known changes."""
import copy, io
import pymupdf
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle as PS
from reportlab.platypus import (Flowable, Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table)

BODY = PS("b", fontName="Helvetica", fontSize=10, leading=13, spaceAfter=8)
HEAD = PS("h", fontName="Helvetica-Bold", fontSize=15, leading=19, spaceBefore=10, spaceAfter=6)
CAP = PS("c", fontName="Helvetica-Bold", fontSize=9, leading=12, spaceAfter=4)

BLOCKS = {"OSC": (0, 100, "OSC 24MHz"), "PLL0": (120, 150, "PLL0"), "PLL1": (120, 50, "PLL1"),
          "MUX": (240, 100, "CLK_MUX"), "DIV": (360, 150, "DIV2"), "CPU": (360, 50, "CPU_CLK")}
WIRES = [("OSC", "PLL0"), ("OSC", "PLL1"), ("PLL0", "MUX"), ("PLL1", "MUX"), ("MUX", "DIV"), ("MUX", "CPU")]


class Tree(Flowable):
    def __init__(self, blocks, wires):
        super().__init__(); self.blocks, self.wires = blocks, wires
        self.width, self.height = 450, max(y for _, y, _ in blocks.values()) + 50

    def draw(self):
        c = self.canv; c.setFont("Helvetica", 9)
        for x, y, t in self.blocks.values():
            c.rect(x, y, 80, 34); c.drawCentredString(x + 40, y + 13, t)
        for n, (s, d) in enumerate(self.wires):
            sx, sy, _ = self.blocks[s]; dx, dy, _ = self.blocks[d]
            x0, y0, x1, y1 = sx + 80, sy + 17, dx, dy + 17
            mid = (x0 + x1) / 2 + (n % 2) * 4
            c.lines([(x0, y0, mid, y0), (mid, y0, mid, y1), (mid, y1, x1, y1)])


def base():
    return {
        "rev": "SPRS999A - REVISED MARCH 2026",
        "sections": [
            ("Clock Architecture", [
                "The device has two on-chip PLLs. Each PLL is fed from the 24 MHz main oscillator. "
                "The maximum output frequency of PLL0 is 1200 MHz and it must be locked before the "
                "clock mux is switched to it. Software must wait at least 50 us after enabling a PLL.",
                "The bypass path is selected after reset. It stays selected until the PLL control "
                "register is written."]),
            ("Reset Behaviour", [
                "All dividers return to their default ratio on a warm reset. The watchdog does not "
                "reset the PLL configuration. A cold reset clears every register in the module.",
                "Reset release is synchronised to the peripheral clock."]),
        ],
        "regs": [["Register", "Offset", "Reset", "Description"]] + [
            [f"CLKCTRL_{i}", f"0x{i*4:03X}", f"0x{i*17:04X}", f"Control for clock branch {i}"] for i in range(70)],
        "blocks": copy.deepcopy(BLOCKS), "wires": list(WIRES), "raster": False, "gap": 0,
        "size": A4, "bodysize": 10,
    }


def build(path, s):
    body = PS("x", parent=BODY, fontSize=s["bodysize"], leading=s["bodysize"] * 1.3)
    flow = []
    if s["gap"]:
        flow.append(Spacer(1, s["gap"]))
    for n, (h, paras) in enumerate(s["sections"], 1):
        flow += [Paragraph(f"{n} {h}", HEAD)] + [Paragraph(p, body) for p in paras]
    tree = Tree(s["blocks"], s["wires"])
    if s["raster"]:
        tree = _raster(tree)
    flow += [tree, Spacer(1, 6), Paragraph("Figure 1. Clock Tree", CAP), PageBreak(),
             Paragraph("Table 1. Clock Registers", CAP),
             Table(s["regs"], repeatRows=1, style=[("GRID", (0, 0), (-1, -1), .5, colors.black),
                                                  ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                                                  ("FONTSIZE", (0, 0), (-1, -1), 8)])]

    def deco(c, d):
        c.setFont("Helvetica", 8); W, H = s["size"]
        c.drawString(50, H - 30, s["rev"]); c.line(50, H - 34, W - 50, H - 34)
        c.drawRightString(W - 50, 25, f"Page {d.page}")
    SimpleDocTemplate(str(path), pagesize=s["size"], topMargin=60, bottomMargin=60).build(
        flow, onFirstPage=deco, onLaterPages=deco)
    return str(path)


def _raster(tree):
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=(500, 300), topMargin=10, bottomMargin=10,
                      leftMargin=10, rightMargin=10).build([tree])
    png = pymupdf.open(stream=buf.getvalue())[0].get_pixmap(dpi=200).tobytes("png")
    return Image(io.BytesIO(png), 450, 270)
