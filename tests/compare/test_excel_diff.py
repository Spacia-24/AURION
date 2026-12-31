import copy, random
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font
from specgpt.diff import compare
from specgpt.report import write_excel, write_json

HEAD = ["Offset", "Register", "Access", "Reset", "Description"]
REGS = [[f"0x{i*4:02X}", n, "RW" if i % 2 else "RO", i * 3, f"Controls the {n.lower()} block"]
        for i, n in enumerate(["CTRL", "STATUS", "CLK_DIV2", "CLK_DIV4", "IRQ_EN", "IRQ_CLR", "DMA_CFG", "TIMEOUT"])]


def book(path, sheets, edit=None):
    wb = Workbook(); wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    if edit:
        edit(wb)
    wb.save(path)
    return str(path)


@pytest.fixture
def run(tmp_path):
    def go(old, new, eo=None, en=None):
        old = old if isinstance(old, dict) else {"Regs": old}
        new = new if isinstance(new, dict) else {"Regs": new}
        return compare(book(tmp_path / "a.xlsx", old, eo), book(tmp_path / "b.xlsx", new, en))
    return go


def only(res):
    assert len(res[0]) == 1, [c.to_dict() for c in res[0]]
    return res[0][0]


def test_identical(run):
    assert run([HEAD, *REGS], [HEAD, *REGS])[0] == []


def test_value_change_has_location(run):
    n = copy.deepcopy(REGS); n[3][3] = 99
    c = only(run([HEAD, *REGS], [HEAD, *n]))
    f = c.fields[0]
    assert (c.status, f.column, f.old, f.new, f.old_ref) == ("modified", "Reset", 9, 99, "D5")


def test_inserted_row_is_one_change(run):
    n = copy.deepcopy(REGS); n.insert(2, ["0xF0", "NEW_REG", "RW", 7, "Fresh"])
    c = only(run([HEAD, *REGS], [HEAD, *n]))
    assert (c.status, c.new_ref) == ("added", "row 4")


def test_shifted_offsets_do_not_mispair_registers(run):
    n = [r[1:] for r in REGS]; n.insert(2, ["NEW_REG", "RW", 7, "Fresh"])
    n = [[f"0x{i*4:02X}", *r] for i, r in enumerate(n)]
    ch = run([HEAD, *REGS], [HEAD, *n])[0]
    assert [c.label for c in ch if c.status == "added"] == ["NEW_REG"]
    assert all([f.column for f in c.fields] == ["Offset"] for c in ch if c.status == "modified")


def test_serial_numbers_become_renumbered(run):
    num = lambda rs: [["S.No", *HEAD], *[[i, *r] for i, r in enumerate(rs, 1)]]
    n = copy.deepcopy(REGS); del n[1]
    s = [c.status for c in run(num(REGS), num(n))[0]]
    assert s.count("removed") == 1 and s.count("renumbered") == 6 and len(s) == 7


def test_reordered_columns_and_moved_row(run):
    o = [HEAD, *REGS]
    assert run(o, [[r[i] for i in (1, 4, 0, 3, 2)] for r in o])[0] == []
    n = copy.deepcopy(REGS); n.append(n.pop(1))
    c = only(run(o, [HEAD, *n]))
    assert (c.status, c.label) == ("moved", "0x04 | STATUS")


def test_columns_added_removed_renamed(run):
    n = [[*HEAD[:3], "Reset Value", "Owner"], *[[*r[:4], "digital"] for r in REGS]]
    got = {(c.status, c.label) for c in run([HEAD, *REGS], n)[0]}
    assert got == {("removed", "Description"), ("added", "Owner"), ("modified", "Reset Value")}


def test_sheets_added_removed_renamed(run):
    o = {"Regs": [HEAD, *REGS], "Pins": [["Pin", "Ball"], ["A", "B1"], ["C", "D2"]]}
    n = {"Registers": [HEAD, *REGS], "Power": [["Rail", "Volt"], ["VDD", 0.8], ["VIO", 1.8]]}
    got = {(c.status, c.label) for c in run(o, n)[0]}
    assert got == {("modified", "Registers"), ("removed", "Pins"), ("added", "Power")}


def test_title_and_metadata_rows(run):
    top = lambda v: [["Clock Spec"], ["Version", v], [], HEAD, *REGS]
    c = only(run(top("1.0"), top("2.0")))
    assert (c.scope, c.fields[0].old, c.fields[0].new) == ("note", "1.0", "2.0")


def test_merged_cells_and_two_row_header(run):
    rows = [["Signal", "Timing", None], [None, "Min", "Max"], ["A", 1, 5], ["B", 2, 6], ["C", 3, 7]]
    def m(wb):
        wb["Regs"].merge_cells("B1:C1"); wb["Regs"].merge_cells("A1:A2")
    n = copy.deepcopy(rows); n[3][2] = 60
    assert only(run(rows, n, m, m)).fields[0].column == "Timing / Max"


def test_formula_strike_comment(run):
    o = [["Name", "X", "Y"], *[[f"S{i}", i * i, f"=B{i+2}*2"] for i in range(5)]]
    ins = copy.deepcopy(o); ins.insert(1, ["NEW", 50, "=B2*2"])
    for i in range(5):
        ins[i + 2][2] = f"=B{i+3}*2"
    assert only(run(o, ins)).status == "added"          # shifted refs are not changes
    n = copy.deepcopy(o); n[2][2] = "=B3*4"
    assert only(run(o, n)).fields[0].column == "Y"
    def strike(wb): wb["Regs"]["A3"].font = Font(strike=True)
    assert only(run(o, o, None, strike)).fields[0].new == "struck out"
    def com(wb): wb["Regs"]["B3"].comment = Comment("TBD", "x")
    assert "TBD" in only(run(o, o, None, com)).fields[0].new


def test_cosmetic_is_reported_separately(run):
    n = copy.deepcopy(REGS); n[0][4] += "  "; n[2][3] = str(n[2][3])
    assert [c.status for c in run([HEAD, *REGS], [HEAD, *n])[0]] == ["cosmetic"] * 2


def test_renamed_row_is_flagged(run):
    o = [HEAD[1:], *[[r[1], r[2], i % 3, r[4]] for i, r in enumerate(REGS)]]; n = copy.deepcopy(o); n[8][0] = "TIMEOUT_CFG"
    # keep Description unique but changed too, so no column is a perfect key
    n[8][3] = "Controls the timeout_cfg block"
    c = only(run(o, n))
    assert c.status == "modified" and c.review


def test_reports_are_safe(run, tmp_path):
    n = copy.deepcopy(REGS); n[1][4] = "=not a formula"
    def lit(wb): wb["Regs"]["E3"].data_type = "s"
    res = run([HEAD, *REGS], [HEAD, *n], None, lit)
    write_excel(tmp_path / "r.xlsx", *res); write_json(tmp_path / "r.json", *res)
    ws = load_workbook(tmp_path / "r.xlsx")["Changes"]
    assert ws["G2"].value == "=not a formula" and ws["G2"].data_type != "f"


@pytest.mark.parametrize("seed", range(200))
def test_random_planted_changes(run, seed):
    """Random layouts and random known edits: nothing missed, nothing invented."""
    R = random.Random(seed)
    ncol, nrow = R.randint(3, 9), R.randint(12, 60)
    word = lambda: "".join(R.choices("ABCDEFGHJKLMNPQRSTUVWXYZ", k=7))
    names = R.sample([f"{p}_{s}" for p in ("clk", "rst", "irq", "dma", "bus") for s in range(60)], nrow + 5)
    kc = R.randrange(ncol)
    head = [word() for _ in range(ncol)]
    kinds = [R.choice("wne") for _ in range(ncol)]
    val = lambda c: {"w": word, "n": lambda: R.randint(0, 10**6), "e": lambda: R.choice(["RO", "RW", "WO"])}[kinds[c]]()
    mk = lambda nm: [nm if c == kc else val(c) for c in range(ncol)]
    old = [mk(n) for n in names[:nrow]]
    new = copy.deepcopy(old)
    want = set()
    touched = R.sample(range(nrow), 6)
    for i in touched[:3]:
        c = R.choice([c for c in range(ncol) if c != kc]); v = new[i][c]
        while new[i][c] == v:
            new[i][c] = val(c)
        want.add(("modified", old[i][kc], head[c], str(v), str(new[i][c])))
    gone = [old[i][kc] for i in touched[3:]]
    new = [r for r in new if r[kc] not in gone]
    want |= {("removed", g) for g in gone}
    for nm in names[nrow:nrow + 2]:
        new.insert(R.randint(0, len(new)), mk(nm)); want.add(("added", nm))
    order = R.sample(range(ncol), ncol)                  # shuffle columns too
    ch = run([head, *old], [[r[c] for c in order] for r in [head, *new]])[0]
    got, bykey = set(), {tuple(map(str, r)): r[kc] for r in old}
    pos_o = {f"row {i+2}": r[kc] for i, r in enumerate(old)}
    pos_n = {f"row {i+2}": r[kc] for i, r in enumerate(new)}
    for c in ch:
        if c.status in ("added", "removed"):
            got.add((c.status, (pos_o if c.status == "removed" else pos_n)[c.old_ref or c.new_ref]))
        elif c.review:                                   # flagged guess = remove + add
            got |= {("removed", pos_o[c.old_ref]), ("added", pos_n[c.new_ref])}
        else:
            got |= {(c.status, pos_o[c.old_ref], f.column, str(f.old), str(f.new)) for f in c.fields}
    assert want - got == set(), "missed"
    assert got - want == set(), "false alarm"
