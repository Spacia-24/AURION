"""Eight drawings in the styles real specs use. Each takes a random generator, so names and spacing can be varied."""
import random
import pymupdf as fitz
from .draw import K, Sheet, Clash

GREY = (.93, .93, .93)


def _names(rnd, pool, n):
    return rnd.sample(pool, n)


def soc(doc, key, rnd):
    """Subsystems inside subsystems, a tall crossbar, and wires that cross subsystem edges."""
    s = Sheet(doc, 1560, 1040, key)
    j = lambda a=14: rnd.randint(-a, a)
    s.pg.insert_text((560, 34), "Figure 1. SoC top level", fontsize=15)
    cpu = s.box("CPU_SS", 60, 60, 560, 560, L=["ext_irq_i"], style="frame", fs=12, fill=None)
    s.box("DEBUG_SS", 90, 430, 500, 165, style="dashedframe", fs=10)
    c0 = s.box("CORE_0", 150, 100 + j(8), 130, 100, L=["irq_i"], R=["ibus_o", "dbus_o"], style="round")
    c1 = s.box("CORE_1", 150, 250 + j(8), 130, 100, L=["irq_i"], R=["ibus_o", "dbus_o"], style="round")
    l2 = s.box("L2_CACHE", 400, 120 + j(8), 140, 210, L=["s0_i", "s1_i", "s2_i", "s3_i"], R=["axi_m", "snoop_m"], fill=GREY)
    dtm = s.box("DTM", 130, 480 + j(5), 100, 70, L=["tck_i"], R=["dmi_o"])
    dm = s.box("DM", 320, 465 + j(5), 100, 90, L=["dmi_i"], R=["sba_o", "ndmreset_o"])
    x = s.box("AXI_XBAR", 760, 70, 90, 880, L=["s0", "s1", "s2", "s3", "s4", "s5"], R=[f"m{i}" for i in range(7)], style="dark")
    s.box("MEM_SS", 960, 60, 520, 330, style="frame", fs=12)
    ddr = s.box("DDR_CTRL", 1010, 100 + j(8), 140, 100, L=["axi_i"], R=["dfi_o"], style="shadow")
    phy = s.box("DDR_PHY", 1280, 105 + j(8), 140, 90, L=["dfi_i"], style="shadow")
    ram = s.box("SRAM_CTRL", 1010, 240 + j(8), 140, 100, L=["axi_i"], R=["req_o", "we_o"], style="shadow")
    mac = s.box("SRAM_64K", 1280, 250 + j(8), 140, 90, L=["req_i", "we_i"], style="dark", fill=(.4, .4, .4))
    s.box("PERIPH_SS", 960, 430, 520, 500, style="frame", fs=12)
    br = s.box("AXI2APB", 1000, 600 + j(10), 110, 110, L=["axi_i"], R=["apb_o"])
    per = [s.box(n, 1280, 460 + 115 * i, 130, 85, L=["apb_i"], R=["irq_o"], style=st) for i, (n, st) in
           enumerate(zip(_names(rnd, ["UART_0", "SPI_0", "I2C_1", "GPIO_0", "TIMER_1", "WDT_0", "PWM_2"], 4), ["plain", "round", "double", "shadow"]))]
    dma = s.box("DMA\nCONTROLLER", 330, 720 + j(10), 150, 110, L=["dreq_i"], R=["axi_rd_m", "axi_wr_m"])
    gpu = s.box("NPU", 330, 870 + j(4), 150, 80, R=["axi_m"], L=["start_i"])
    plic = s.box("PLIC", 100, 720 + j(10), 110, 110, R=["irq0_o", "irq1_o"], B=["src_i"])
    A = "inside a subsystem"
    s.net("c0_ibus", (c0, "ibus_o"), (l2, "s0_i"), A, [330])
    s.net("c0_dbus", (c0, "dbus_o"), (l2, "s1_i"), A, [350])
    s.net("c1_ibus", (c1, "ibus_o"), (l2, "s2_i"), A, [365])
    s.net("c1_dbus", (c1, "dbus_o"), (l2, "s3_i"), A, [380])
    s.net("dmi", (dtm, "dmi_o"), (dm, "dmi_i"), A, [280])
    s.net("dfi", (ddr, "dfi_o"), (phy, "dfi_i"), A, [1215], back=True)
    s.net("sram_req", (ram, "req_o"), (mac, "req_i"), A, [1200])
    s.net("sram_we", (ram, "we_o"), (mac, "we_i"), A, [1230])
    E_ = "crosses a subsystem edge"
    s.net("l2_axi", (l2, "axi_m"), (x, "s0"), E_, [700], slash="128")
    s.net("l2_snoop", (l2, "snoop_m"), (x, "s1"), E_, [680], slash="64")
    s.net("dbg_sba", (dm, "sba_o"), (x, "s2"), "crosses two nested edges", [660], slash="32")
    s.net("dma_rd", (dma, "axi_rd_m"), (x, "s3"), "simple bend", [560], slash="64")
    s.net("dma_wr", (dma, "axi_wr_m"), (x, "s4"), "simple bend", [600], slash="64")
    s.net("npu_axi", (gpu, "axi_m"), (x, "s5"), "simple bend", [630], slash="128")
    s.net("m_ddr", (x, "m0"), (ddr, "axi_i"), E_, [930])
    s.net("m_sram", (x, "m1"), (ram, "axi_i"), E_, [910])
    s.net("m_periph", (x, "m4"), (br, "axi_i"), E_, [900])
    s.net("apb_bus", (br, "apb_o"), [(p, "apb_i") for p in per], "one to four with dots", [1200])
    s.net("irq_periph", (per[3], "irq_o"), (plic, "src_i"), "long way round the page", [1520, 1000])
    s.net("irq_c0", (plic, "irq0_o"), (c0, "irq_i"), "long way round the page", [235, 690, 110])
    s.net("irq_c1", (plic, "irq1_o"), (c1, "irq_i"), "long way round the page", [255, 670, 125])
    s.net("ext_irq", (s.box("PAD", 8, 880, 36, 40, T=["~t"], fs=8), "~t"), (cpu, "ext_irq_i"), "wire ends on a subsystem port", [340])
    s.check()


def clocks(doc, key, rnd):
    """Clock and reset tree: dividers, muxes with a select from below, gates, buffers with the name underneath."""
    s = Sheet(doc, 1350, 960, key)
    j = lambda a=8: rnd.randint(-a, a)
    s.pg.insert_text((470, 30), "Figure 2. Clock and reset tree", fontsize=14)
    osc = s.box("OSC_24M", 40, 130 + j(), 100, 60, R=["clk_o"], style="round")
    pll = [s.box(f"PLL_{n}", 220, 90 + 160 * i, 110, 90, L=["ref_i"], R=["vco_o", "lock_o"]) for i, n in enumerate(_names(rnd, ["SYS", "DDR", "USB", "PER"], 2))]
    div = [s.box(f"DIV{n}", 440, 70 + 105 * i, 80, 50, L=["d_i"], R=["d_o"], fs=9) for i, n in enumerate((2, 3, 4, 8))]
    mux = [s.box(f"CKMUX{i}", 640, 80 + 210 * i, 80, 110, L=["i0", "i1"], R=["z_o"], B=["sel"], style="mux", fs=8) for i in range(2)]
    icg = [s.box(f"ICG_{n}", 850, 70 + 115 * i, 95, 65, L=["ck_i", "en_i"], R=["ck_o"], fs=9) for i, n in enumerate(_names(rnd, ["CPU", "BUS", "NPU", "DMA", "SEC"], 4))]
    buf = [s.box(f"CTS_{i}", 1030, icg[i].pins["ck_o"][1] - 17, 34, 34, L=["~a"], R=["~z"], style="buf", fs=7, name_at="below") for i in range(4)]
    snk = [s.box(n, 1170, icg[i].y - 20, 120, 70, L=["clk_i"]) for i, n in enumerate(["CPU_CLUSTER", "AXI_FABRIC", "NPU_CORE", "DMA_ENGINE"])]
    ctl = s.box("CLK_CTRL", 420, 640 + j(), 170, 170, L=["lock0_i", "lock1_i"], R=["en0_o", "en1_o", "en2_o", "en3_o"], T=["sel0_o", "sel1_o"])
    rst = s.box("RST_GEN", 840, 840 + j(), 120, 80, L=["por_ni"], R=["rst_no"])
    gate = s.box("AND2", 1040, 715, 70, 60, L=["~a", "~b"], R=["~z"], style="and", fs=8)
    por = s.box("POR", 640, rst.y + 15, 80, 50, R=["~q"], fs=9)
    wd = s.box("WDOG", 840, 640, 100, 50, R=["bite_o"], fs=9)
    s.net("clk_ref", (osc, "clk_o"), [(p, "ref_i") for p in pll], "one to many with dots", [180])
    s.net("vco_a", (pll[0], "vco_o"), [(div[0], "d_i"), (div[1], "d_i")], "one to many with dots", [385])
    s.net("vco_b", (pll[1], "vco_o"), [(div[2], "d_i"), (div[3], "d_i")], "one to many with dots", [385])
    s.net("ck_d2", (div[0], "d_o"), (mux[0], "i0"), "into a mux", [600])
    s.net("ck_d3", (div[1], "d_o"), (mux[0], "i1"), "into a mux", [580])
    s.net("ck_d4", (div[2], "d_o"), (mux[1], "i0"), "into a mux", [580])
    s.net("ck_d8", (div[3], "d_o"), (mux[1], "i1"), "into a mux", [600])
    s.net("ck_sys", (mux[0], "z_o"), [(icg[0], "ck_i"), (icg[1], "ck_i")], "one to many with dots", [780])
    s.net("ck_aux", (mux[1], "z_o"), [(icg[2], "ck_i"), (icg[3], "ck_i")], "one to many with dots", [765])
    for i in range(4):
        s.net(f"gck{i}", (icg[i], "ck_o"), (buf[i], "~a"), "into a small buffer named below", [])
        s.net(f"lck{i}", (buf[i], "~z"), (snk[i], "clk_i"), "out of a small buffer named below", [1110])
        s.net(f"cg_en{i}", (ctl, f"en{i}_o"), (icg[i], "en_i"), "dashed control", [795 + 12 * i], dash="[4 3] 0")
    s.net("sel_sys", (ctl, "sel0_o"), (mux[0], "sel"), "select from below", [596, 620, 235], dash="[4 3] 0")
    s.net("sel_aux", (ctl, "sel1_o"), (mux[1], "sel"), "select from below", [615], dash="[4 3] 0")
    s.net("lock_a", (pll[0], "lock_o"), (ctl, "lock0_i"), "simple bend", [352])
    s.net("lock_b", (pll[1], "lock_o"), (ctl, "lock1_i"), "simple bend", [370])
    s.net("por_n", (por, "~q"), (rst, "por_ni"), "unnamed port", [])
    s.net("sys_rst_n", (rst, "rst_no"), (gate, "~b"), "logic gate with a curved side", [1000])
    s.net("wd_bite", (wd, "bite_o"), (gate, "~a"), "logic gate with a curved side", [1000])
    rs = s.box("RST_SYNC", 1180, 705, 110, 80, L=["arst_ni"])
    s.net("rst_all_n", (gate, "~z"), (rs, "arst_ni"), "logic gate with a curved side", [1145])
    s.check()


def datapath(doc, key, rnd):
    """Processor pipeline: thin registers, ALU, adder circle, feedback over the top, dashed control, no dots at T joins."""
    s = Sheet(doc, 1560, 820, key)
    j = lambda a=6: rnd.randint(-a, a)
    s.pg.insert_text((560, 28), "Figure 3. Pipeline data path", fontsize=14)
    pc = s.box("PC", 60, 330, 36, 100, L=["d"], R=["q"], fs=9)
    imem = s.box("IMEM", 190, 330 + j(), 120, 120, L=["addr"], R=["rdata"], fill=(.85, .92, 1))
    add = s.box("+", 200, 200, 36, 36, L=["~a"], R=["~z"], T=["~b"], style="circle", fs=14)
    four = s.box("4", 205, 100, 26, 24, B=["~k"], fs=9)
    fd = s.box("IF_ID", 370, 180, 50, 330, L=["~i", "ins_d"], R=["ins_q"], fs=9, name_at="above")
    rf = s.box("REGFILE", 500, 220 + j(), 130, 190, L=["raddr", "waddr", "wdata"], R=["rs1", "rs2"], fill=(1, .95, .8))
    imm = s.box("IMM_GEN", 500, 450 + j(), 130, 60, L=["ins"], R=["imm"])
    dx = s.box("ID_EX", 700, 180, 40, 370, L=["a_d", "b_d", "i_d"], R=["a_q", "b_q", "i_q"], fs=9, name_at="above")
    bm = s.box("B_SEL", 830, 370, 60, 120, L=["0", "1"], R=["y"], B=["s"], style="mux", fs=7)
    alu = s.box("ALU", 980, 240, 90, 200, L=["~a", "~b"], R=["res"], B=["op"], style="alu", fs=11)
    xm = s.box("EX_MEM", 1134, 180, 40, 330, L=["r_d"], R=["r_q", "w_q"], fs=9, name_at="above")
    dm = s.box("DMEM", 1250, 200 + j(), 120, 130, L=["addr"], R=["rdata"], fill=(.85, .92, 1))
    wb = s.box("WB_SEL", 1410, 250, 50, 210, L=["0", "1"], R=["y"], style="mux", fs=6)
    ctl = s.box("CONTROL", 640, 680, 200, 80, L=["opcode"], T=["bsel_o"], R=["aluop_o"], style="round")
    s.net("pc_q", (pc, "q"), (imem, "addr"), "simple bend", [130])
    s.net("instr", (imem, "rdata"), (fd, "ins_d"), "thin pipeline register", [345], slash="32")
    s.net("const4", (four, "~k"), (add, "~b"), "adder circle", [], label="src")
    s.net("pc_inc", (add, "~z"), (fd, "~i"), "adder circle", [300])
    s.net("ins_d", (fd, "ins_q"), [(rf, "raddr"), (rf, "waddr"), (imm, "ins")], "T joins without dots", [450], dots=False)
    s.net("rs1_d", (rf, "rs1"), (dx, "a_d"), "thin pipeline register", [665])
    s.net("rs2_d", (rf, "rs2"), (dx, "b_d"), "thin pipeline register", [680])
    s.net("imm_d", (imm, "imm"), (dx, "i_d"), "thin pipeline register", [675])
    s.net("op_a", (dx, "a_q"), (alu, "~a"), "ALU outline", [780])
    s.net("op_b0", (dx, "b_q"), (bm, "0"), "into a mux", [790])
    s.net("op_imm", (dx, "i_q"), (bm, "1"), "into a mux", [770])
    s.net("op_b", (bm, "y"), (alu, "~b"), "ALU outline", [940])
    s.net("alu_res", (alu, "res"), (xm, "r_d"), "ALU outline", [1105])
    s.net("ex_addr", (xm, "r_q"), (dm, "addr"), "simple bend", [1210])
    s.net("ld_data", (dm, "rdata"), (wb, "0"), "into a mux", [1390])
    s.net("ex_byp", (xm, "w_q"), (wb, "1"), "into a mux", [1230])
    s.net("wb_data", (wb, "y"), (rf, "wdata"), "feedback over the top", [1515, 60, 470])
    s.net("b_sel", (ctl, "bsel_o"), (bm, "s"), "dashed control", [600], dash="[5 3] 0")
    s.net("alu_op", (ctl, "aluop_o"), (alu, "op"), "dashed control", [1025], dash="[5 3] 0")
    s.check()


def buses(doc, key, rnd):
    """Two-way arrows, thick buses, hollow block arrows, names written inside the wire, wires with no arrow."""
    s = Sheet(doc, 1250, 940, key)
    j = lambda a=8: rnd.randint(-a, a)
    s.pg.insert_text((430, 30), "Figure 4. Bus styles", fontsize=14)
    hub = s.box("NOC_ROUTER", 540, 80, 150, 800, L=[f"w{i}" for i in range(8)], R=[f"e{i}" for i in range(8)], fs=11)
    left = _names(rnd, ["CPU_A", "CPU_B", "GPU_0", "DSP_0", "ISP_1", "VPU_0", "SEC_0", "MCU_2"], 8)
    right = _names(rnd, ["DDR_0", "DDR_1", "SRAM_0", "PCIE_0", "USB_3", "ETH_1", "SDIO_0", "UFS_0"], 8)
    ys = [hub.pins[f"w{i}"][1] for i in range(8)]
    wire = [dict(case="arrow at both ends", back=True), dict(case="arrow at both ends", back=True, slash="64"),
            dict(case="thick bus", width=3), dict(case="thick bus, arrow at both ends", width=3, back=True),
            dict(case="name written inside the wire", label="inline"), dict(case="name written inside the wire", label="inline", back=True),
            dict(case="no arrow at all", arrow=None), dict(case="open arrowhead", arrow="open")]
    for i, o in enumerate(wire):
        b = s.box(left[i], 120, ys[i] - 32 + j(), 130, 64, R=["bus_io"], style=["plain", "round", "shadow", "double"][i % 4])
        c = o.pop("case")
        s.net(f"west_{i}[{31 + 8 * i}:0]", (b, "bus_io"), (hub, f"w{i}"), c, [440], **o)
    for i in range(8):
        y = ys[i]
        b = s.box(right[i], 960, y - 32, 130, 64, L=["port"] if i not in (0, 1, 2) else ["~f"], style=["plain", "round"][i % 2])
        if i < 3:                                           # hollow block arrow between the two blocks
            x0, x1, both = 692, 958, i == 1
            p = [(x0, y - 7), (x1 - 16, y - 7), (x1 - 16, y - 14), (x1, y), (x1 - 16, y + 14), (x1 - 16, y + 7), (x0, y + 7)]
            if both:
                p = [(x0, y), (x0 + 16, y - 14), (x0 + 16, y - 7)] + p[1:6] + [(x0 + 16, y + 7), (x0 + 16, y + 14)]
            s.pg.draw_polyline(p, color=K, fill=[None, None, (.85, .9, 1)][i], width=1, closePath=True)
            s.text((x0 + x1) / 2, y + 2.5, f"east_{i}", 7, .5)
            s.row(f"east_{i}", (hub, f"e{i}"), (b, "~f"), "both ways" if both else "forward",
                  "hollow block arrow" + (", both ways" if both else ""))
        elif i < 6:
            s.net(f"east_{i}", (hub, f"e{i}"), (b, "port"), "coloured wire", [], color=[(.8, .1, .1), (.1, .3, .8), (0, .55, .3)][i - 3])
        else:
            s.net(f"east_{i}", (hub, f"e{i}"), (b, "port"), "pale grey wire", [], color=(.62, .62, .62))
    s.check()


def pages(doc, key, rnd):
    """Three pages. Signals leave and come back by flag, by sheet note, by lettered circle, and to two pages at once."""
    S = [Sheet(doc, 900, 760, key) for _ in range(3)]
    for i, s in enumerate(S):
        s.pg.insert_text((330, 28), f"Figure 5{'abc'[i]}. Audio subsystem, sheet {i + 1} of 3", fontsize=13)
    j = lambda a=8: rnd.randint(-a, a)
    n = _names(rnd, ["I2S_RX", "PDM_RX", "TDM_RX", "SPDIF_RX"], 3)
    a = [S[0].box(n[i], 260, 80 + 210 * i + j(), 170, 150, R=["pcm_o", "vld_o", "err_o"], L=["sck_i"]) for i in range(3)]
    b = [S[1].box(m, 360, 80 + 210 * i + j(), 170, 150, L=["din_i", "vld_i"], R=["dout_o", "irq_o"]) for i, m in enumerate(["ASRC", "MIXER", "EQ_FIR"])]
    c = [S[2].box(m, 460, 80 + 210 * i + j(), 170, 150, L=["d_i", "v_i", "x_i"], R=["q_o"]) for i, m in enumerate(["AUDIO_FIFO", "DMA_IF", "IRQ_COMB"])]
    dac = S[2].box("I2S_TX", 720, 100, 120, 110, L=["pcm_i"])
    clk = S[0].box("SCK_DIV", 60, 300, 110, 80, R=["sck_o"])
    S[0].net("sck", (clk, "sck_o"), [(q, "sck_i") for q in a], "one to many with dots", [215])

    def across(sig, src, dsts, how, case):
        s = S[src[0].page - 1]
        for k, (box, pin) in enumerate([src] + dsts):
            q, out = S[box.page - 1], k == 0
            if how == "circle":
                e, y = q.stub(box, pin, 90, out)
                x = e + 11 if box.pins[pin][2] == "R" else e - 11
                q.pg.draw_circle((x, y), 11, color=K, width=1)
                q.text(x, y + 3.5, sig, 10, .5)
                if out:
                    q.text(box.pins[pin][0] + 5, y - 3.5, "pcm_mix", 7)
                continue
            e, y = q.stub(box, pin, 90, out)
            left = box.pins[pin][2] == "L"
            if how == "flag":
                q.flag(e, y, sig, left)
            else:
                other = dsts[0][0].page if out else src[0].page
                t = {"note": f"{sig} (sheet {other})", "to": f"{sig} {'to' if out else 'from'} page {other}", "bare": sig}[how]
                q.text(e + (-5 if left else 5), y + 2.5, t, 7, 1 if left else 0)
        for d in dsts:
            s.row("pcm_mix" if how == "circle" else sig, src, d, "forward", case)
    across("pcm_l[23:0]", (a[0], "pcm_o"), [(b[0], "din_i")], "flag", "flag, name with [23:0]")
    across("vld[0]", (a[0], "vld_o"), [(b[0], "vld_i")], "note", "names that differ only in [n]")
    across("vld[1]", (a[1], "vld_o"), [(b[1], "vld_i")], "note", "names that differ only in [n]")
    across("pcm_r[23:0]", (a[1], "pcm_o"), [(b[1], "din_i")], "to", "note 'to page n'")
    across("err_any", (a[2], "err_o"), [(b[2], "vld_i"), (c[2], "x_i")], "flag", "one signal to two other pages")
    across("aux_pcm", (a[2], "pcm_o"), [(c[1], "d_i")], "bare", "same bare name on both pages")
    across("A", (b[0], "dout_o"), [(c[0], "d_i")], "circle", "lettered circle")
    across("mix_out", (b[1], "dout_o"), [(c[0], "v_i")], "flag", "flag")
    across("irq_src", (b[0], "irq_o"), [(c[2], "d_i")], "flag", "flag")
    across("irq_mix", (b[1], "irq_o"), [(c[2], "v_i")], "note", "sheet note")
    S[2].net("fifo_q", (c[0], "q_o"), (dac, "pcm_i"), "simple bend", [680])
    for s in S:
        s.check()


def tall(doc, key, rnd):
    """A 7,200 pt tall page (20,000 px at 200 dpi) with parallel tracks 9 pt apart and drawn jump-overs."""
    s = Sheet(doc, 1150, 7200, key)
    s.pg.insert_text((380, 30), "Figure 6. Pad ring to pin mux", fontsize=14)
    R = 34
    base = ["PAD", "IOBUF", "ESD", "LVDS", "SCHMITT", "OPENDR"]
    A = [s.box(f"{rnd.choice(base)}_{i:02d}", 90, 60 + 208 * i, 150, 120, L=["~n"], R=["di_o", "ie_o", "pd_o"]) for i in range(R)]
    B = [s.box(f"PMX_{i:02d}", 800, 60 + 208 * i, 170, 120, L=["in0", "in1", "in2", "in3"], style=rnd.choice(["plain", "dark", "round"])) for i in range(R)]
    outs = [(b, p) for b in A for p in ("di_o", "ie_o", "pd_o")]
    ins = [(b, p) for b in B for p in ("in0", "in1", "in2", "in3")]
    tracks = {270 + 9 * k: [] for k in range(56)}

    def place(sig, o, d, case, hop):
        ys = [o[0].pins[o[1]][1]] + [q[0].pins[q[1]][1] for q in d]
        lo, hi = min(ys), max(ys)
        for x in rnd.sample(list(tracks), len(tracks)):
            if x > 330 and all(hi + 12 < a or lo - 12 > b for a, b in tracks[x]):
                tracks[x].append((lo, hi))
                s.net(sig, o, d if len(d) > 1 else d[0], case, [x], hop=hop)
                return True
    todo = [(outs[0], [ins[-1]], "first row to last row"), (outs[-1], [ins[0]], "last row to first row"),
            (outs[1], [ins[4], ins[70], ins[-3]], "fan-out over the whole height")]
    used_o, used_i = {0, 1, len(outs) - 1}, {0, 4, 70, len(ins) - 1, len(ins) - 3}
    for i in rnd.sample([k for k in range(len(outs)) if k not in used_o], 62):
        far = rnd.choice([6, 6, 40, 130])
        pool = [k for k in range(len(ins)) if k not in used_i and abs(k // 4 - i // 3) * 4 <= far]
        if pool:
            k = rnd.sample(pool, min(len(pool), rnd.choice([1, 1, 1, 2])))
            used_i |= set(k)
            todo.append((outs[i], [ins[q] for q in k], "jump-overs in dense tracks" if i % 2 else "plain crossings in dense tracks"))
    for n, (o, d, case) in enumerate(todo):
        place(f"pin_{n:03d}", o, d, case, "jump" in case)
    s.check()


TXT = ("The controller accepts commands on the register bus and moves data between the external memory and the internal buffer. "
       "Each channel holds one descriptor at a time. Software writes the descriptor, sets the start bit and waits for the done "
       "interrupt. The arbiter grants one channel per cycle, starting from the channel after the last one served.")


def datasheet(doc, key, rnd):
    """An ordinary A4 datasheet page: running text, two small figures, a register table, header and footer rules."""
    s = Sheet(doc, 595, 842, key)
    pg = s.pg
    pg.draw_line((50, 48), (545, 48), color=K, width=.8)
    pg.draw_line((50, 800), (545, 800), color=K, width=.8)
    s.text(50, 42, "XR7100 Technical Reference Manual", 8)
    s.text(545, 42, "Memory Controller", 8, 1)
    s.text(297, 814, f"{rnd.randint(100, 900)}", 8, .5)
    s.text(50, 75, "7.2  Functional Description", 13, font="hebo")
    pg.insert_textbox((50, 85, 545, 150), TXT, fontsize=9.5, fontname="tiro", align=3)
    j = lambda a=4: rnd.randint(-a, a)
    n = _names(rnd, ["CMD_Q", "DESC_RAM", "REG_IF", "ARBITER", "PHY_IF", "CRC_GEN", "WR_BUF"], 5)
    a = [s.box(n[0], 70, 165 + j(), 90, 52, L=["wr"], R=["full", "cmd"], fs=8, pin=6), s.box(n[1], 70, 245 + j(), 90, 52, L=["wr"], R=["dat"], fs=8, pin=6),
         s.box(n[2], 250, 195 + j(), 95, 70, L=["req0", "req1"], R=["gnt", "sel"], fs=8, pin=6),
         s.box(n[3], 430, 165 + j(), 90, 52, L=["start"], fs=8, pin=6), s.box(n[4], 430, 245 + j(), 90, 52, L=["mode"], fs=8, pin=6)]
    F = "small figure inside a text page"
    s.net("cmd_vld", (a[0], "cmd"), (a[2], "req0"), F, [205], size=6)
    s.net("desc_d", (a[1], "dat"), (a[2], "req1"), F, [205], size=6)
    s.net("grant", (a[2], "gnt"), (a[3], "start"), F, [385], size=6)
    s.net("phy_sel", (a[2], "sel"), (a[4], "mode"), F, [385], size=6)
    s.text(297, 322, "Figure 7-3. Command path", 9, .5, font="tibo")
    pg.insert_textbox((50, 334, 545, 392), TXT[::1], fontsize=9.5, fontname="tiro", align=3)
    s.text(50, 412, "Table 7-1. Channel registers", 9, font="tibo")
    rows = [("Offset", "Name", "Access", "Description"), ("0x00", "CH_CTRL", "RW", "Start, stop and channel priority"),
            ("0x04", "CH_STAT", "RO", "Busy, done and error flags"), ("0x08", "CH_ADDR", "RW", "Descriptor address, 64-byte aligned"),
            ("0x0C", "CH_IRQ", "W1C", "Interrupt status"), ("0x10", "CH_CRC", "RO", "Checksum of the last transfer")]
    xs, y0 = [50, 110, 200, 255, 545], 420
    for i in range(len(rows) + 1):
        pg.draw_line((50, y0 + 16 * i), (545, y0 + 16 * i), color=K, width=.6)
    for x in xs:
        pg.draw_line((x, y0), (x, y0 + 16 * len(rows)), color=K, width=.6)
    for i, r in enumerate(rows):
        for x, t in zip(xs, r):
            s.text(x + 4, y0 + 11.5 + 16 * i, t, 8, font="hebo" if i == 0 else "helv")
    pg.insert_textbox((50, 528, 545, 585), TXT, fontsize=9.5, fontname="tiro", align=3)
    d = [s.box("WR_PTR", 80, 610, 80, 45, R=["bin", "gray"], fs=8, pin=6), s.box("RD_PTR", 80, 690, 80, 45, R=["bin", "gray"], fs=8, pin=6),
         s.box("SYNC_2FF", 235, 610, 85, 45, L=["d"], R=["q"], fs=8, pin=6), s.box("SYNC_R", 235, 690, 85, 45, L=["d"], R=["q"], fs=8, pin=6),
         s.box("FLAGS", 420, 640, 90, 70, L=["wq", "rq"], fs=8, pin=6)]
    s.net("wgray", (d[0], "gray"), (d[2], "d"), F, [195], size=6)
    s.net("rgray", (d[1], "gray"), (d[3], "d"), F, [195], size=6)
    s.net("wq2", (d[2], "q"), (d[4], "wq"), F, [370], size=6)
    s.net("rq2", (d[3], "q"), (d[4], "rq"), F, [370], size=6)
    s.text(297, 768, "Figure 7-4. FIFO pointer synchronisers", 9, .5, font="tibo")
    s.check()


def styles(doc, key, rnd):
    """A landscape page stored sideways. Pins on top and bottom, a loop back to the same block, twin wires, port squares."""
    s = Sheet(doc, 1200, 820, key)
    j = lambda a=6: rnd.randint(-a, a)
    s.pg.insert_text((430, 28), "Figure 8. Crypto engine", fontsize=14)
    key_ = s.box("KEY\nEXPAND", 90, 90 + j(), 150, 110, R=["rk_o", "last_o"], L=["key_i"], fill=(1, .9, .85))
    rnd_ = s.box("ROUND\nLOGIC", 430, 90 + j(), 170, 130, L=["rk_i", "last_i", "st_i"], R=["st_o", "done_o"], fill=(.88, .95, .88))
    out = s.box("OUTPUT_REG", 860, 95 + j(), 150, 110, L=["d_i", "en_i"], R=["ct_o"], style="round", fill=(.9, .9, 1))
    fsm = s.box("CTRL_FSM", 430, 400, 170, 110, T=["go", "clr", "ack"], B=["dbg", "irq"], L=["start_i"], R=["busy_o"], style="shadow")
    cnt = s.box("RND_CNT", 90, 400 + j(), 150, 100, R=["tc_o"], L=["inc_i"])
    tr = s.box("TRNG", 430, 660, 170, 90, T=["seed", "hlt"], R=["rnd_o"], style="double")
    hm = s.box("HMAC", 860, 400, 150, 130, L=["st_i", "rn_i"], T=["ct_i"], R=["tag_o"], style="dark", fill=(.35, .1, .15))
    s.net("round_key", (key_, "rk_o"), (rnd_, "rk_i"), "two wires between the same two blocks", [330])
    s.net("key_last", (key_, "last_o"), (rnd_, "last_i"), "two wires between the same two blocks", [355])
    s.net("state_fb", (rnd_, "st_o"), (rnd_, "st_i"), "output back into the same block", [660, 60, 385], label="src")
    s.net("ct_en", (rnd_, "done_o"), (out, "en_i"), "simple bend", [740])
    s.net("tc", (cnt, "tc_o"), (fsm, "start_i"), "simple bend", [330])
    s.net("busy", (fsm, "busy_o"), (hm, "st_i"), "simple bend", [720])
    s.net("dbg_seed", (fsm, "dbg"), (tr, "seed"), "pins on top and bottom", [585])
    s.net("trng_hlt", (fsm, "irq"), (tr, "hlt"), "pins on top and bottom", [600])
    s.net("rand", (tr, "rnd_o"), (hm, "rn_i"), "simple bend", [780])
    s.net("cipher", (out, "ct_o"), (hm, "ct_i"), "enters from the top", [1080, 320])
    # small squares drawn on the block edge where the wire arrives
    bus = s.box("REG_BUS", 90, 640, 150, 110, R=["cfg_o", "tst_o"])
    pr = s.box("PROBE", 860, 640, 150, 110, L=["tst_i"])
    p, q = bus.pins["tst_o"], pr.pins["tst_i"]
    for (x, y, _), d in ((p, 0), (q, -6)):
        s.pg.draw_rect((x + d, y - 3, x + d + 6, y + 3), color=K, fill=K, width=.5)
    s.net("scan_tst", (bus, "tst_o"), (pr, "tst_i"), "port squares on the block edge", [300, 790, 820], arrow=None, gap=10)
    s.key[-1]["direction"] = "unknown"
    s.net("cfg_inc", (bus, "cfg_o"), (cnt, "inc_i"), "output wraps round the block", [270, 600, 50])
    s.check()


def muxes(doc, key, rnd):
    """Muxes with their name near them, select lines without arrowheads, a demux, and muxes facing other ways."""
    s = Sheet(doc, 1150, 900, key)
    j = lambda a=6: rnd.randint(-a, a)
    s.pg.insert_text((430, 26), "Figure 9. Multiplexers", fontsize=14)
    N = _names(rnd, ["CKIN", "OSCI", "TCK", "RCOUT", "FCLK", "SCLK", "XTAL"], 5)
    sel = _names(rnd, ["CLKMODE", "PLLEN", "TESTMODE", "BYPASS", "CKSRC", "MODE0", "SCANEN"], 6)
    E = dict(label="end")
    # PLL structure: no name on the muxes, control signals above them, one arrow missing, a trunk crossed without a dot
    y = 90 + j()
    a = s.box("", 130, y, 30, 80, L=["1", "0"], R=["=output"], T=["=select"], style="mux")
    s.net(N[0], s.ext(N[0], 85, a.pins["1"][1], "R"), (a, "1"), "signal name into a mux input", **E)
    s.net(N[1], s.ext(N[1], 85, a.pins["0"][1], "R"), (a, "0"), "signal name into a mux input", **E)
    s.net(sel[0], s.ext(sel[0], 145, y - 14, "B"), (a, "=select"), "control signal without an arrow", arrow=None, says="forward", **E)
    pll = s.box("PLL", 230, y + 20, 80, 40, L=["~i"], R=["~o"], fs=9)
    post = s.box("POSTDIV", 350, y + 20, 80, 40, L=["~i"], R=["~o"], fs=9)
    b = s.box("", 480, y + 20, 30, 80, L=["1", "0"], R=["=output"], T=["=select"], style="mux")
    byp = s.box("BPDIV", 350, y + 150, 80, 40, L=["~i"], R=["~o"], fs=9)
    s.net("pll_o", (pll, "~o"), (post, "~i"), "between blocks", [], label=None)
    s.net("post_o", (post, "~o"), (b, "1"), "between blocks", [450], label=None)
    s.net("ref_ck", (a, "=output"), [(pll, "~i"), (b, "0")], "mux output to several blocks", [195], key=False, arrow=None)
    e = b.pins["0"]                                        # the bypass runs under the PLL
    x, _, _ = pll.pins["~i"]
    s.head(x, pll.pins["~i"][1], 1, 0)
    s.head(e[0], e[1], 1, 0)
    for q in ((pll, "~i"), (b, "0")):
        s.row("ref_ck", (a, "=output"), q, "forward", "mux output to several blocks")
    t = byp.pins["~i"]
    s.line([(195, e[1]), (195, t[1]), t[:2]])
    s.dot(195, e[1])
    s.wires.append(([((195, e[1]), (195, t[1])), ((195, t[1]), t[:2])], "ref_ck"))
    s.row("ref_ck", (a, "=output"), (byp, "~i"), "forward", "arrow missing, but a mux drives the wire")
    s.net("SYSCLKBP", (byp, "~o"), s.ext("SYSCLKBP", 640, byp.pins["~o"][1], "L"), "out to a signal name", **E)
    s.net(sel[1], s.ext(sel[1], 495, y + 6, "B"), (b, "=select"), "control signal without an arrow", arrow=None, says="forward", **E)
    yo = b.pins["=output"][1]
    div = [s.box(f"DIV{i}", 600, yo - 15 + 50 * (i - 2), 80, 30, L=["~i"], R=["~o"], fs=9) for i in range(1, 4)]
    s.net("", (b, "=output"), (div[1], "~i"), "crossing without a dot", [], label=None)
    ys = [d.pins["~i"][1] for d in div]
    s.line([(560, ys[0]), (560, ys[2])])
    s.wires[-1][0].append(((560, ys[0]), (560, ys[2])))
    for k in (0, 2):
        s.line([(560, ys[k]), (600, ys[k])])
        s.head(600, ys[k], 1, 0)
        s.wires[-1][0].append(((560, ys[k]), (600, ys[k])))
        s.row("", (b, "=output"), (div[k], "~i"), "forward", "crossing without a dot")
    for i, d in enumerate(div):
        s.net(f"SYSCLK{i + 1}", (d, "~o"), s.ext(f"SYSCLK{i + 1}", 740, ys[i], "L"), "out to a signal name", **E)
    # name above and control below; name below and control above; name right beside the control wire
    y = 400 + j()
    src = s.box("CLKGEN", 40, y - 30, 100, 160, R=["ck_a", "ck_b", "ck_c"])
    sink = s.box("CORE", 380, y, 100, 100, L=["clk_i"])
    m = s.box("CLK_MUX", 230, y, 40, 100, L=["0", "1", "2"], R=["=output"], B=["=select"], style="mux", name_at="above", fs=8)
    for i, (p, v) in enumerate((("ck_a", 185), ("ck_b", 200), ("ck_c", 185))):
        s.net(f"{p}_src", (src, p), (m, str(i)), "mux named above it", [v])
    s.net("core_clk", (m, "=output"), (sink, "clk_i"), "mux named above it", [])
    s.net(sel[2], s.ext(sel[2], 250, y + 122, "T"), (m, "=select"), "name above, control signal below", **E)
    src2, ctl = s.box("RESET", 600, y, 90, 80, R=["por_n", "wdt_n"]), s.box("CTRL", 740, y - 110, 90, 40, B=["sel_o"])
    m2 = s.box("RST_MUX", 780, y - 20, 40, 90, L=["a", "b"], R=["y"], T=["=select"], style="mux", name_at="below", fs=8)
    out = s.box("DSP", 930, y, 100, 80, L=["rst_ni"])
    s.net("por", (src2, "por_n"), (m2, "a"), "mux named below it", [735])
    s.net("wdt", (src2, "wdt_n"), (m2, "b"), "mux named below it", [735])
    s.net("dsp_rst", (m2, "y"), (out, "rst_ni"), "mux named below it", [880])
    s.net("rst_sel", (ctl, "sel_o"), (m2, "=select"), "name below, control wire above", [y - 55], dash="[4 3] 0")
    y = 640 + j()
    m3 = s.box("DATA_MUX", 230, y, 40, 90, L=["=input #1", "=input #2"], R=["=output"], T=["=select"], style="mux", name_at=(256, y - 4), fs=8)
    s.net(sel[3], s.ext(sel[3], 250, y - 40, "B"), (m3, "=select"), "name beside the control wire", arrow=None, says="forward", **E)
    s.net("RXD", s.ext("RXD", 160, m3.pins["=input #1"][1], "R"), (m3, "=input #1"), "inputs without 0 and 1", **E)
    s.net("LOOP", s.ext("LOOP", 160, m3.pins["=input #2"][1], "R"), (m3, "=input #2"), "inputs without 0 and 1", **E)
    s.net("DOUT", (m3, "=output"), s.ext("DOUT", 340, m3.pins["=output"][1], "L"), "out to a signal name", **E)
    # demux: goes in at the short side
    d = s.box("", 480, y, 40, 90, L=["=input"], R=["0", "1"], B=["=select"], style="mux", face="L")
    s.net("DIN", s.ext("DIN", 410, d.pins["=input"][1], "R"), (d, "=input"), "demux", **E)
    s.net("CH0", (d, "0"), s.ext("CH0", 590, d.pins["0"][1], "L"), "demux", **E)
    s.net("CH1", (d, "1"), s.ext("CH1", 590, d.pins["1"][1], "L"), "demux", **E)
    s.net(sel[4], s.ext(sel[4], 500, y + 118, "T"), (d, "=select"), "demux", arrow=None, says="forward", **E)
    # output downwards, and output to the left
    v = s.box("", 690, y, 100, 40, T=["0", "1"], B=["=output"], L=["=select"], style="mux", face="D")
    s.net("VA", s.ext("VA", v.pins["0"][0], y - 35, "B"), (v, "0"), "mux facing down", **E)
    s.net("VB", s.ext("VB", v.pins["1"][0], y - 35, "B"), (v, "1"), "mux facing down", **E)
    s.net("VOUT", (v, "=output"), s.ext("VOUT", 740, y + 80, "T"), "mux facing down", **E)
    s.net(sel[5], s.ext(sel[5], 665, v.pins["=select"][1], "R"), (v, "=select"), "mux facing down", arrow=None, says="forward", **E)
    w = s.box("FB_MUX", 930, y, 40, 90, R=["0", "1"], L=["=output"], T=["=select"], style="mux", face="L", name_at="below", fs=8)
    s.net("FB_A", s.ext("FB_A", 1040, w.pins["0"][1], "L"), (w, "0"), "mux facing left", **E)
    s.net("FB_B", s.ext("FB_B", 1040, w.pins["1"][1], "L"), (w, "1"), "mux facing left", **E)
    s.net("FBCLK", (w, "=output"), s.ext("FBCLK", 860, w.pins["=output"][1], "R"), "mux facing left", **E)
    s.net("FBSEL", s.ext("FBSEL", 950, y - 30, "B"), (w, "=select"), "mux facing left", arrow=None, says="forward", **E)
    s.check()


def interconnect(doc, key, rnd):
    """A dense system interconnect: boxes as tall as their text, a slash with a bus width on every wire, no signal
    names, the same block name twice, and dashed wires that only differ in clock rate."""
    s = Sheet(doc, 612, 420, key)
    s.pg.insert_text((190, 408), "Figure 10. System interconnect", fontsize=9)
    per = _names(rnd, ["CF/ATA", "VLYNQ", "EMAC", "USB 2.0", "HPI", "PCIe", "SDIO", "MLB"], 5)
    reg = rnd.sample(["ATA Reg", "USB Reg", "EMAC Reg", "HPI", "Ctrl Mod RAM", "MDIO", "VPSS Reg", "SPI 0/1", "GPIO", "AINTC", "System Reg", "PSC",
                      "PLLC 0", "PLLC 1", "eFuse"], 14)
    low = ["UART0", "UART1", "UART2", "I2C", "PWM0", "PWM1", "Timer 0", "Timer 1"]
    B = dict(fs=4.8, line=.5, pin=4)
    D, DD = "[7 4] 0", "[1.5 3] 0"
    cross = lambda n, x, y, w, h, L, R: s.box(n, x, y, w, h, L=[f"~l{i}" for i in range(L)], R=[f"~r{i}" for i in range(R)], **B)
    tiny = lambda n, x, y, w=36, h=7.4: s.box(n, x, y, w, h, L=["~l"], R=["~r"], **B)
    y0 = 20 + rnd.randint(0, 6)

    def bus(a, p, b, q, width, case, via=(), name="", **o):
        s.net(name, (a, p), (b, q), case, via, small=width, label=None if not name else o.pop("label", "none"), width=o.pop("lw", .5), **o)
    x5 = cross("SCR5", 80, y0, 26, 50, 5, 1)
    for i, n in enumerate(per):
        y = x5.pins[f"~l{i}"][1]
        bus(tiny(n, 28, y - 3.7), "~r", x5, f"~l{i}", "32", "box as tall as its text")
    x1 = cross("SCR1", 170, y0, 26, 190, 8, 4)
    for i, d in enumerate((25, 52, 70, 78, 91, 99, 150, 166)):              # Read and Write wires run 8 pt apart
        x1.pins[f"~l{i}"] = (170, y0 + d, "L")
    b2 = tiny("Bridge2", 122, x5.pins["~r0"][1] - 6, 26, 12)
    bus(x5, "~r0", b2, "~l", "32", "slash with a width")
    bus(b2, "~r", x1, "~l0", "64", "slash with a width")
    y = x1.pins["~l2"][1]
    bus(tiny("VPSS", 28, x1.pins["~l1"][1] - 3.7), "~r", x1, "~l1", "64", "dashed bus", dash=D)
    for k in range(2):                                      # two wires from one box, each with its own small name above
        a, b = x1.pins[f"~l{2 + 2 * k}"][1], x1.pins[f"~l{3 + 2 * k}"][1]
        t = s.box(f"EDMA3TC{k}", 28, (a + b) / 2 - 9, 36, 18, R=["~r0", "~r1"], **B)
        t.pins = {"~r0": (64, a, "R"), "~r1": (64, b, "R")}
        for i, n in enumerate(("Read", "Write")):
            yy = t.pins[f"~r{i}"][1]
            bus(t, f"~r{i}", x1, f"~l{2 + 2 * k + i}", "64", "Read and Write between close wires", name=n, dash=D)
            s.text(100, yy - 1.8, n, 4.8, .5)
    ddr = s.box("DDR2 Ctrl\n(Mem/Reg)", 270, x1.pins["~r0"][1] - 18, 40, 36, L=["~l"], **B)
    bus(x1, "~r0", ddr, "~l", "64", "dashed bus", dash=D)
    tcm = s.box("ARM\nTCM", 270, x1.pins["~r1"][1] - 16, 28, 32, L=["~l"], **B)
    b3 = tiny("Bridge3", 222, x1.pins["~r1"][1] - 6, 26, 12)
    bus(x1, "~r1", b3, "~l", "64", "dashed bus", dash=D)
    bus(b3, "~r", tcm, "~l", "32", "dotted bus", dash=DD)
    x3 = cross("SCR3", 270, 175, 28, 150, 4, 3)
    b5 = tiny("Bridge5", 222, x1.pins["~r3"][1] - 6 + 8, 26, 12)
    bus(x1, "~r3", b5, "~l", "64", "slash with a width", [204])
    bus(b5, "~r", x3, "~l0", "32", "slash with a width", [255])
    # a processor with two sub-blocks whose names are turned, a box above and a box below it
    cpu = s.box("C64x+", 28, 245, 30, 40, T=["~t"], B=["~b"], **B)
    mdma, cfg = s.box("", 58, 245, 12, 20, R=["~r"], **B), s.box("", 58, 265, 12, 20, R=["~r"], **B)
    for q, n in ((mdma, "MDMA"), (cfg, "CFG")):
        q.name = n
        s.text(q.x + 7.7, q.y + 10, n, 4.8, .5, turn=True)
    l2, vicp = s.box("L2 Cache", 28, 222, 30, 7.4, B=["~b"], **B), s.box("VICP", 28, 312, 30, 7.4, T=["~t"], R=["~r"], **B)
    for a, b, w in ((("~t", cpu), ("~b", l2), "128"), (("~b", cpu), ("~t", vicp), "256")):
        (x, ya, _), (_, yb, _) = a[1].pins[a[0]], b[1].pins[b[0]]
        s.line([(x, ya), (x, yb)], width=.5, dash=DD)
        s.head(x, yb, 0, 1 if yb > ya else -1, size=4.5)
        m = (ya + yb) / 2
        s.pg.draw_line((x - 2, m + 3.2), (x + 2, m - 3.2), color=K, width=.6)
        s.text(x - 3, m - 1, w, 4.8, 1)
        s.wires.append(([((x, ya), (x, yb))], w))
        s.row("", (a[1], a[0]), (b[1], b[0]), "forward", "upright bus with a slash", w)
    bus(mdma, "~r", x1, "~l6", "64", "from a sub-block with a turned name", [150], dash=D)
    b6 = tiny("Bridge6", 222, 274, 26, 12)
    bus(cfg, "~r", b6, "~l", "64", "from a sub-block with a turned name", [90], dash=D)
    bus(b6, "~r", x3, "~l1", "32", "slash with a width", [255])
    bus(vicp, "~r", x3, "~l2", "32", "box as tall as its text", [262])
    arm, x2 = s.box("ARM", 28, 335, 28, 40, R=["~r0", "~r1"], **B), cross("SCR2", 80, 335, 26, 40, 2, 2)
    b1, b7 = tiny("Bridge1", 122, x2.pins["~r0"][1] - 6, 26, 12), tiny("Bridge7", 122, x2.pins["~r1"][1] - 6 + 4, 26, 12)
    for i, q in enumerate((b1, b7)):
        bus(arm, f"~r{i}", x2, f"~l{i}", "32", "dotted bus", dash=DD)
        bus(x2, f"~r{i}", q, "~l", "32", "dotted bus", [114] if i else [], dash=DD)
    bus(b1, "~r", x1, "~l7", "64", "dashed bus", [160], dash=D)
    bus(b7, "~r", x3, "~l3", "32", "slash with a width", [215])
    x6 = cross("SCR6", 345, 130, 28, 245, 2, 16)
    for i in range(2):
        x6.pins[f"~l{i}"] = (345, x3.pins[f"~r{i}"][1], "L")
        bus(x3, f"~r{i}", x6, f"~l{i}", "32", "two buses between the same blocks")
    x8, x7 = cross("SCR8", 480, 125, 28, 145, 1, 8), cross("SCR7", 480, 290, 28, 85, 1, 4)
    b9 = tiny("Bridge9", 400, x6.pins["~r0"][1] - 5, 28, 10)
    bus(x6, "~r0", b9, "~l", "32", "slash with a width")
    bus(b9, "~r", x8, "~l0", "32", "dashed bus", [458], dash="[7 2 1 2] 0")
    for i, n in enumerate(reg):
        bus(x6, f"~r{i + 1}", tiny(n, 400, x6.pins[f"~r{i + 1}"][1] - 3.7, 50), "~l", "32", "box as tall as its text")
    bus(x6, "~r15", x7, "~l0", "32", "slash with a width", [465])
    for i, n in enumerate(low):
        bus(x8, f"~r{i}", tiny(n, 540, x8.pins[f"~r{i}"][1] - 3.7), "~l", "32", "dashed bus", dash="[4 2] 0")
    for i, n in enumerate(["ASP", per[1], "MMC/SD", "EMIFA/NAND"]):
        bus(x7, f"~r{i}", tiny(n, 540, x7.pins[f"~r{i}"][1] - 3.7), "~l", "32", "same block name twice" if i == 1 else "box as tall as its text")
    x4 = cross("SCR4", 480, 60, 28, 40, 1, 1)
    b8 = tiny("Bridge8", 400, x4.pins["~l0"][1] - 6, 28, 12)
    bus(x3, "~r2", b8, "~l", "32", "slash with a width", [318])
    bus(b8, "~r", x4, "~l0", "32", "dashed bus", dash=D)
    cc = [s.box(n, 540, x4.pins["~r0"][1] - 11.1 + 7.4 * i, 36, 7.4, L=["~l"], **B) for i, n in enumerate(("EDMA3CC", "EDMA3TC2", "EDMA3TC3"))]
    bus(x4, "~r0", cc[1], "~l", "32", "stacked boxes that share a side")
    for i, (n, d) in enumerate((("CLK/2 rate", DD), ("CLK/3 rate", D), ("CLK/6 rate", None))):       # legend: lines that are no wires
        s.line([(505, 14 + 9 * i), (535, 14 + 9 * i)], width=.5, dash=d)
        s.text(540, 15.7 + 9 * i, n, 4.8)
    s.check()


SHEETS = {"01_nested_subsystems": soc, "02_clock_reset_tree": clocks, "03_pipeline_datapath": datapath, "04_bus_styles": buses,
          "05_three_pages": pages, "06_tall_page_20000px": tall, "07_datasheet_page": datasheet, "08_stored_sideways": styles, "09_mux_styles": muxes,
          "10_dense_interconnect": interconnect}


def sideways(src):
    """Store the pages turned, with a /Rotate flag that turns them back for the reader."""
    out = fitz.open()
    for p in src:
        q = out.new_page(width=p.rect.height, height=p.rect.width)
        q.show_pdf_page(q.rect, src, p.number, rotate=-90)
        q.set_rotation(270)
    return out


def build(name, seed):
    """Draw one sheet; layouts that turn out ambiguous are thrown away and drawn again with other spacing."""
    for k in range(200):
        doc, key = fitz.open(), []
        try:
            SHEETS[name](doc, key, random.Random(seed * 1000 + k))
        except Clash as e:
            last = e
            continue
        return (sideways(doc) if name.startswith("08") else doc), key
    raise RuntimeError(f"{name}: {last}")
