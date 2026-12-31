import copy, random
from engine import Node, Sheet


def mux(i, col, title, n, sel, net=""):
    return Node(i, col, "mux", title, ins=[f"I{k}" for k in range(n)], outs=["Z"], sel=sel, net={"Z": net})


def div(i, col, title, r, net=""):
    return Node(i, col, "div", title, f"/{r}", ["I"], ["Z"], {"Z": net})


def icg(i, col, title, en, net=""):
    return Node(i, col, "icg", title, "", ["I"], ["Z"], {"Z": net}, sel=en)


ROOTS = [("HFOSC0", "HFOSC0 25 MHz"), ("HFOSC1", "HFOSC1 27 MHz"), ("RCOSC", "RCOSC 12.5 MHz"),
         ("LFX", "LFXOSC 32.768 kHz"), ("EXT", "EXT_REFCLK1 100 MHz"), ("CPTS", "CPTS_RFT_CLK 200 MHz"),
         ("MCUEXT", "MCU_EXT_REFCLK0"), ("TEST", "DFT_TEST_CLK")]
PLLS = [("0", "MAIN", 2000, (4, 5, 8)), ("1", "PER0", 1920, (10, 12, 20)), ("2", "PER1", 1800, (6, 9, 18)),
        ("3", "CPSW", 2000, (8, 16)), ("8", "ARM", 2500, (1, 2)), ("12", "DDR", 1866, (1, 4)),
        ("15", "AUDIO", 2359, (12, 24, 48)), ("16", "DSS", 2376, (8, 16, 32))]


def sheet1():
    N, W = [], {}
    for i, t in ROOTS:
        N.append(Node(i, 0, "in", t, outs=["O"]))
    third = ["EXT", "MCUEXT", "CPTS", "EXT", "MCUEXT", "EXT", "CPTS", "LFX"]
    for j, (p, name, vco, divs) in enumerate(PLLS):
        N.append(mux(f"RM{p}", 1, f"PLL{p}_REFMUX", 4, f"PLL{p}_REF_SEL[1:0]", f"PLL{p}_REFCLK"))
        for k, r in enumerate(("HFOSC0", "HFOSC1", third[j], "TEST")):
            W[f"RM{p}.I{k}"] = (f"{r}.O", "")
        N.append(Node(f"PLL{p}", 2, "block", f"PLL{p}_{name}", f"VCO {vco} MHz", ["REF", "BYP"], ["FOUTVCO", "FOUTPD"],
                      {"FOUTVCO": f"PLL{p}_VCO", "FOUTPD": f"PLL{p}_POSTDIV"}))
        W[f"PLL{p}.REF"] = (f"RM{p}.Z", ""); W[f"PLL{p}.BYP"] = ("RCOSC.O", "")
        for k, r in enumerate(divs):
            N.append(div(f"D{p}_{k}", 3, f"HSDIV{p}_{k}", r, f"PLL{p}_HSDIV{k}"))
            W[f"D{p}_{k}.I"] = (f"PLL{p}.FOUTVCO" if k % 2 == 0 else f"PLL{p}.FOUTPD", "")
            N.append(mux(f"B{p}_{k}", 4, f"BYPMUX{p}_{k}", 2, f"PLL{p}_BYP_EN{k}", f"MAIN_PLL{p}_CLK{k}"))
            W[f"B{p}_{k}.I0"] = (f"D{p}_{k}.Z", ""); W[f"B{p}_{k}.I1"] = ("HFOSC0.O", "")
            N.append(Node(f"O{p}_{k}", 5, "out", f"PLL{p}_CLK{k} (Sh 2)", ins=["I"]))
            W[f"O{p}_{k}.I"] = (f"B{p}_{k}.Z", "")
    return Sheet("Sheet 1: PLL and Reference Clock Generation", N, W,
                 ["REFERENCES", "REF MUX", "PLL", "HSDIV", "BYPASS", "TO SHEET 2"], gap=5)


IPS = [("A53SS", "ARM_CLK", 1), ("DDRSS", "DDR_CLK", 1), ("GPU", "GPU_FCLK", 1), ("MCAN0", "MCAN_CLK", 0),
       ("UART0", "UART_FCLK", 0), ("SPI0", "SPI_FCLK", 0), ("I2C0", "I2C_FCLK", 0), ("CPSW3G", "GMII_RFT", 1),
       ("DSS0", "VP1_CLK", 1), ("CSI_RX", "MAIN_CLK", 1), ("MCASP0", "AUXCLK", 0), ("EMMC0", "XIN_CLK", 0),
       ("GPMC0", "FUNC_CLK", 0), ("EHRPWM0", "PWM_CLK", 0), ("PCIE0", "PCIE_REF", 1), ("USB0", "USB2_REF", 1),
       ("SA2UL", "PKA_CLK", 1), ("PRU_ICSSG0", "CORE_CLK", 1), ("ADC0", "ADC_CLK", 0), ("GTC0", "GTC_CLK", 0),
       ("MMCSD1", "SD_CLK", 0), ("FSS0", "OSPI_RCLK", 0)]


def chain(N, W, key, ip, pin, srcs, rng, bus, k, gated=True, pulse="TBCLK", rst="RST_N"):
    N.append(mux(f"M{key}", 1, f"{ip}_CLKSEL", len(srcs), f"CTRL_{ip}_SEL[1:0]", f"{ip}_MUXCLK"))
    for q, s in enumerate(srcs):
        W[f"M{key}.I{q}"] = (s, "dash" if "TEST" in s else "")
    N.append(div(f"D{key}", 2, f"{ip}_DIV", rng.choice([1, 2, 3, 4, 6, 8]), f"{ip}_DIVCLK"))
    W[f"D{key}.I"] = (f"M{key}.Z", "")
    src = f"D{key}.Z"
    if gated:
        N.append(icg(f"G{key}", 3, f"{ip}_ICG", f"LPSC_{ip}_EN", f"{ip}_GCLK"))
        W[f"G{key}.I"] = (src, ""); src = f"G{key}.Z"
    N.append(Node(f"IP{key}", 4, "block", ip, "", [pin, "ICLK", rst], [], {}))
    W[f"IP{key}.{pin}"] = (src, ""); W[f"IP{key}.ICLK"] = (bus, ""); W[f"IP{key}.{rst}"] = ("RST.O", "")


def sheet2():
    rng, N, W = random.Random(7), [], {}
    outs = [(f"{p}_{k}", f"PLL{p}_CLK{k} (Sh 1)") for p, _, _, d in PLLS for k in range(len(d))]
    for i, t in outs:
        N.append(Node(f"C{i}", 0, "in", t, outs=["O"]))
    N += [Node("BUS4", 0, "in", "SYSCLK0_DIV4", outs=["O"]), Node("BUS2", 0, "in", "SYSCLK0_DIV2", outs=["O"]),
          Node("RST", 0, "in", "MAIN_RST_N", outs=["O"])]
    ids = [i for i, _ in outs]
    for k, (ip, pin, fast) in enumerate(IPS):
        at = min(len(ids) - 1, int(k * len(ids) / len(IPS)))
        pick = [ids[(at + d) % len(ids)] for d in rng.sample(range(-3, 5), 4)]
        for i in ids[at:at + 1]:                    # every incoming clock is used at least once
            if i not in pick:
                pick[k % 4] = i
        chain(N, W, str(k), ip, pin, [f"C{i}.O" for i in pick], rng, "BUS2.O" if fast else "BUS4.O", k, gated=k % 5 != 3)
    return Sheet("Sheet 2: Main Domain Clock Distribution", N, W,
                 ["FROM SHEET 1", "CLOCK MUX", "DIVIDER", "CLOCK GATE", "IP BLOCK"], gap=5)


def small(title, ips, roots, seed, gap, top=(), stable=True, k_in=3):
    rng, N, W = random.Random(seed), [], {}
    for i, t in roots:
        N.append(Node(i, 0, "in", t, outs=["O"]))
    N += [Node("BUS", 0, "in", "PERI_BUS_CLK", outs=["O"]), Node("RST", 0, "in", "PERI_RST_N", outs=["O"])]
    for k, ip in enumerate(ips):
        srcs = [f"{i}.O" for i, _ in rng.sample(roots[:-1], k_in)]
        if k % 4 == 1:
            srcs[-1] = roots[-1][0] + ".O"
        chain(N, W, ip, ip, "FCLK", srcs, rng, "BUS.O", k, gated=k % 4 != 2)
    return Sheet(title, N, W, ["SOURCE", "CLOCK MUX", "DIVIDER", "CLOCK GATE", "IP BLOCK"], gap=gap, top_cols=top, stable=stable)


def sheet3():
    return small("Sheet 3: MCU and Wakeup Domain", ["MCU_R5", "WKUP_UART", "MCU_ADC0", "MCU_ADC1", "MCU_CAN0",
                 "MCU_SPI0", "MCU_I2C0", "WKUP_GPIO", "MCU_WDT", "MCU_TIMER0", "MCU_FSS"], ROOTS, 3, 5, stable=False)


TALL = [f"{n}{i}" for n, c in (("UART", 8), ("SPI", 6), ("I2C", 6), ("TIMER", 12), ("EPWM", 6), ("EQEP", 3),
                               ("ECAP", 3), ("MCASP", 4), ("MCAN", 8), ("GPIO", 4), ("RTI", 4)) for i in range(c)]


def tall():
    return small("Peripheral Clock Tree (single tall page)", TALL, ROOTS, 11, 6, top=(0,), k_in=4)


# ---- version 2 edits; each returns nothing and records itself in the answer key ----
class Edit:
    def __init__(self, sheet, where, log):
        self.s, self.where, self.log = sheet, where, log

    def note(self, kind, item, old, new):
        self.log.append((self.where, kind, item, old, new))

    def text(self, node, attr, new, kind):
        n = self.s.node(node); old = getattr(n, attr); assert old != new; setattr(n, attr, new)
        self.note(kind, n.title if attr != "title" else old, old, new)

    def pin(self, p):
        i, q = p.rsplit(".", 1); return f"{self.s.node(i).title}.{q}"

    def reroute(self, dst, src):
        old = self.s.wires[dst][0]; assert old != src; self.s.wires[dst] = (src, self.s.wires[dst][1])
        self.note("wire rerouted (labels unchanged)", self.pin(dst), "from " + self.pin(old), "from " + self.pin(src))

    def swap(self, a, b):
        w = self.s.wires; w[a], w[b] = w[b], w[a]
        self.note("mux inputs swapped", self.pin(a) + " and " + b.rsplit(".")[-1],
                  f"{self.pin(w[b][0])}, {self.pin(w[a][0])}", f"{self.pin(w[a][0])}, {self.pin(w[b][0])}")

    def cut(self, dst):
        src, _ = self.s.wires.pop(dst); self.note("wire removed", self.pin(dst), "from " + self.pin(src), "(unconnected)")

    def dash(self, src):
        for d, (s, _) in list(self.s.wires.items()):
            if s == src:
                self.s.wires[d] = (s, "dash")
        self.note("line style", self.pin(src), "solid", "dashed")

    def bypass(self, node):
        n = self.s.node(node); src = self.s.wires.pop(f"{node}.I")[0]
        for d, (s, st) in list(self.s.wires.items()):
            if s == f"{node}.Z":
                self.s.wires[d] = (src, st)
        self.s.nodes.remove(n); self.note("block removed", n.title, "present", f"gone; {self.pin(src)} goes straight through")


def v2_soc(s1, s2, s3):
    log = [("All sheets", "revision", "Title block", "Rev A", "Rev B")]
    s1, s2, s3 = map(copy.deepcopy, (s1, s2, s3))
    e = Edit(s1, "Sheet 1", log)
    e.text("PLL1", "sub", "VCO 1960 MHz", "text")
    e.text("D2_1", "sub", "/8", "divider ratio")
    e.reroute("RM12.I2", "CPTS.O")
    e.swap("RM3.I0", "RM3.I1")
    e.reroute("D16_1.I", "PLL16.FOUTVCO")
    e.text("B15_2", "sel", "PLL15_BYP_EN3", "select signal renamed")
    e = Edit(s2, "Sheet 2", log)
    e.bypass("G6")
    e.reroute("IP9.ICLK", "BUS4.O")
    e.text("IP3", "title", "MCAN1", "block renamed")
    e.text("D11", "sub", "/6" if s2.node("D11").sub != "/6" else "/8", "divider ratio")
    e.cut("M12.I3")
    e.dash("D2.Z")
    e = Edit(s3, "Sheet 3", log)
    rng = random.Random(5); N = []
    chain(N, s3.wires, "MCU_CAN1", "MCU_CAN1", "FCLK", ["HFOSC0.O", "EXT.O", "RCOSC.O"], rng, "BUS.O", 0)
    at = {}
    for n in N:                                     # new row goes in right after MCU_CAN0
        ref = next(i for i, m in enumerate(s3.nodes) if m.col == n.col and "MCU_CAN0" in m.id)
        s3.nodes.insert(ref + 1, n)
    e.note("row inserted (pushes the drawing down)", "MCU_CAN1", "(none)", "MCU_CAN1_CLKSEL, _DIV, _ICG and IP block")
    e.text("DMCU_WDT", "sub", "/16", "divider ratio")
    return (s1, s2, s3), log


def v2_tall(s):
    s, log = copy.deepcopy(s), [("Title block", "revision", "Title block", "Rev A", "Rev B")]
    n = lambda ip: TALL.index(ip)
    def at(ip):
        return f"{n(ip) + 1} of {len(TALL)} rows down"
    for ip, f in [("UART3", lambda e: e.text("DUART3", "sub", "/12", "divider ratio")),
                  ("I2C2", lambda e: e.swap("MI2C2.I0", "MI2C2.I1")),
                  ("TIMER5", lambda e: e.text("GTIMER5", "sel", "LPSC_TIMER15_EN", "enable signal renamed")),
                  ("EPWM4", lambda e: e.cut("IPEPWM4.RST_N")),
                  ("MCASP2", lambda e: e.reroute("MMCASP2.I1", next(f"{i}.O" for i, _ in ROOTS if f"{i}.O" not in [e.s.wires[f"MMCASP2.I{k}"][0] for k in range(4)])))]:
        f(Edit(s, at(ip), log))
    return s, log
