"""The app over HTTP: projects, adding files, diagrams, comparison, questions, and who may talk to it."""
import http.client, io, json, shutil, sys, threading, time, zipfile
from pathlib import Path
from urllib.parse import quote
import openpyxl
import pymupdf
import pytest
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent / "compare"), str(Path(__file__).parent / "compare" / "diagrams")]
from make_spec import base, build
from specgpt import app, chat, store
from testpack.sheets import build as sheet


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "HOME", tmp_path / "projects"); store.HOME.mkdir(); app.JOBS.clear()
    monkeypatch.setattr(chat, "CONFIG", tmp_path / "config.json"); [monkeypatch.delenv(k, raising=False) for k in ("GEMINI_API_KEY", "NVIDIA_API_KEY")]
    s = app.make_server(); threading.Thread(target=s.serve_forever, daemon=True).start()

    def ask(method, path, body=None, cookie=True, **head):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=60)
        if cookie:
            head["Cookie"] = f"specgpt_{s.server_port}={s.key}"
        c.request(method, path, body if isinstance(body, bytes) else json.dumps(body) if body is not None else None, head)
        r = c.getresponse(); return r, r.read()

    def js(method, path, body=None, status=200):
        r, b = ask(method, "/api/" + path, body)
        assert r.status == status, (r.status, b[:400])
        return json.loads(b)

    def wait(p):
        for _ in range(1200):
            jobs = js("GET", f"p/{p}/jobs")["jobs"]
            if not any(j["state"] in ("queued", "running") for j in jobs):
                return jobs
            time.sleep(.05)
        raise AssertionError("still busy")

    def add(p, f, **q):
        return js("POST", f"p/{p}/files?file={quote(Path(f).name)}" + "".join(f"&{k}={quote(str(v))}" for k, v in q.items()), Path(f).read_bytes())
    ask.server, ask.js, ask.wait, ask.add = s, js, wait, add
    ask.project = lambda: js("POST", "projects", {"name": "Test"})["id"]
    yield ask
    for j in list(app.JOBS.values()):
        app.stop(j)
    s.shutdown(); s.server_close()


def two(tmp_path):
    n = base(); n["regs"][60][2] = "0xBEEF"; n["wires"][4] = ("PLL0", "DIV")
    n["sections"][0][1][0] = n["sections"][0][1][0].replace("1200", "1400")
    return build(tmp_path / "clock_v1.pdf", base()), build(tmp_path / "clock_v2.pdf", n)


def test_second_version_is_recognised_compared_and_kept(web, tmp_path):
    a, b = two(tmp_path); p = web.project()
    one = web.add(p, a, name="clock"); g = web.js("GET", f"p/{p}/guess?file=clock_v2.pdf")
    assert g == {"spec": one["spec"], "name": "clock", "label": "v2", "kind": "pdf"}
    two_ = web.add(p, b, spec=g["spec"], label=g["label"], compare=1)
    assert [j["state"] for j in web.wait(p)] == ["done"] * 3
    c = f"p/{p}/c/{two_['comparison']}"; d = web.js("GET", c + "/result"); by = {x["scope"]: i for i, x in enumerate(d["changes"])}
    assert set(by) == {"text", "row", "figure"} and ["new", "1400"] in d["changes"][by["text"]]["fields"][0]["pieces"]
    for scope in ("text", "row"):                          # the changed place is found on both pages
        w = web.js("GET", f"{c}/locate/{by[scope]}")
        assert w["old"]["boxes"] and w["new"]["boxes"]
        assert web("GET", f"/api/{c}/page/{w['new']['page']}/new")[1][:4] == b"\x89PNG"
    assert any(f["spot"]["new"] for f in d["changes"][by["figure"]]["fields"] if f["spot"])
    for q in ("", "?tint=1"):
        assert web("GET", f"/api/{c}/figure/{by['figure']}/old{q}")[1][:4] == b"\x89PNG"
    web.js("PUT", c + "/marks", {str(by["row"]): {"done": True, "note": "ask owner"}, "bad key": {"done": True}})
    o = web.js("GET", "p/" + p); assert o["comparisons"][0]["reviewed"] == 1 and len(o["specs"]) == 1
    rows = list(openpyxl.load_workbook(io.BytesIO(web("GET", f"/api/{c}/export")[1]))["Changes"].values)
    assert rows[0][-1] == "Note" and any(x[-1] == "ask owner" and x[-3] == "yes" for x in rows)
    # compared before: the same comparison opens again, with its notes
    assert web.js("POST", f"p/{p}/compare", {"old": one["version"], "new": two_["version"]}) == {"comparison": two_["comparison"], "job": None}
    t = web.js("GET", f"p/{p}/v/{one['version']}/contents"); assert t["tables"][0]["row_count"] == 70
    assert any("CLKCTRL_59" in x for x in web.js("GET", f"p/{p}/v/{one['version']}/contents?find=clkctrl59")["found"])
    web.js("DELETE", f"p/{p}/v/{one['version']}"); o = web.js("GET", "p/" + p)
    assert len(o["versions"]) == 1 and not o["comparisons"]
    db = store.connect(store.folder(p)); assert not db.execute("SELECT count(*) FROM search WHERE version_id=? OR comparison_id IS NOT NULL", (one["version"],)).fetchone()[0]; db.close()
    web.js("DELETE", "p/" + p); assert not list(store.HOME.iterdir())


def test_diagrams_read_again_and_saved(web, tmp_path):
    doc = pymupdf.open()
    for n in ("02_clock_reset_tree", "05_three_pages"):
        doc.insert_pdf(sheet(n, 1)[0])
    doc.save(tmp_path / "soc.pdf"); p = web.project(); v = web.add(p, tmp_path / "soc.pdf")["version"]; web.wait(p); u = f"p/{p}/v/{v}"
    d = web.js("GET", u + "/diagrams"); first = len(d["connections"])
    assert first == 34 + 15 and any(e["from_page"] != e["to_page"] for e in d["connections"])
    assert "page numbers first" in web.js("POST", u + "/diagrams", {"pages": ""}, 400)["error"]
    assert "outside pages 1 to" in web.js("POST", u + "/diagrams", {"pages": "2,99"}, 400)["error"]
    web.js("POST", u + "/diagrams", {"pages": "1"}); j = web.wait(p)[-1]
    assert j["result"]["connections"] == 34 and len(web.js("GET", u + "/diagrams")["connections"]) == first      # the other pages stay
    i = web.js("GET", u + "/page/1"); assert i["graph"]["nets"] and i["size"][0] > 100
    assert web("GET", f"/api/{u}/page/1/picture?z=3&x=100&y=100&w=200&h=100")[1][:4] == b"\x89PNG"
    z = zipfile.ZipFile(io.BytesIO(web("GET", f"/api/{u}/export?pages=1")[1]))
    assert {n.split("/")[1] for n in z.namelist()} >= {"connections.csv", "blocks.csv", "graph.json", "overlay.pdf", "text.txt"} and z.namelist()[0].startswith("soc_p1/")
    assert len(z.read("soc_p1/connections.csv").decode("utf-8-sig").strip().splitlines()) == 35


def test_picture_and_turned_page(web, tmp_path):
    d = sheet("07_datasheet_page", 1)[0]; d[0].get_pixmap(dpi=200).save(tmp_path / "scan.png"); s = sheet("08_stored_sideways", 1)[0]; s.save(tmp_path / "side.pdf")
    p = web.project(); a = web.add(p, tmp_path / "scan.png")["version"]; b = web.add(p, tmp_path / "side.pdf")["version"]; assert {j["state"] for j in web.wait(p)} == {"done"}
    c = web.js("GET", f"p/{p}/v/{a}/contents"); assert any("descriptor" in t["text"] for t in c["texts"]) and c["tables"][0]["source"] == "read from picture"
    assert len(web.js("GET", f"p/{p}/v/{b}/diagrams")["connections"]) == 12


def excel(path, reset):
    wb = openpyxl.Workbook(); w = wb.active; w.title = "Clocks"; w.append(["Name", "Freq MHz", "Reset"])
    for i in range(20):
        w.append([f"CLK_{i}", 100 + i, "0x0" if i != 5 else reset])
    wb.save(path); return path


def test_excel_and_mixed_kinds(web, tmp_path):
    p = web.project(); a = web.add(p, excel(tmp_path / "clk rev A.xlsx", "0x1")); g = web.js("GET", f"p/{p}/guess?file=clk%20rev%20B.xlsx"); assert g["spec"] == a["spec"] and g["label"] == "rev B"
    b = web.add(p, excel(tmp_path / "clk rev B.xlsx", "0x2"), spec=g["spec"], compare=1); f = web.add(p, two(tmp_path)[0]); web.wait(p)
    c, = web.js("GET", f"p/{p}/c/{b['comparison']}/result")["changes"]; assert c["fields"][0]["new"] == "0x2" and c["new_ref"] == "row 7"
    assert "can't be compared" in web.js("POST", f"p/{p}/compare", {"old": a["version"], "new": f["version"]}, 400)["error"]
    assert "Excel spec" in web.js("POST", f"p/{p}/files?file=x.pdf&spec={a['spec']}", b"1", 400)["error"]
    t = chat.Tools(store.folder(p), app.DRAW); assert "[V2 Clocks row 7]" in t.run("search", {"words": "CLK_5", "version": 2}); t.close()


def test_bad_files_leave_nothing(web, tmp_path):
    p = web.project(); a, _ = two(tmp_path)
    for name in ("x.pdf", "x.xlsx", "x.png"):
        (tmp_path / name).write_bytes(b"not really"); web.add(p, tmp_path / name); assert "couldn't be opened" in web.wait(p)[-1]["error"]
    good = web.add(p, a, name="clock"); bad = web.add(p, tmp_path / "x.pdf", spec=good["spec"], compare=1); jobs = web.wait(p)
    assert jobs[-1]["state"] == "failed" and bad["comparison"]
    o = web.js("GET", "p/" + p); assert [v["id"] for v in o["versions"]] == [good["version"]] and not o["comparisons"] and len(o["specs"]) == 1
    assert web("POST", f"/api/p/{p}/files?file=x.exe", b"1")[0].status == 400
    v = web.js("POST", f"p/{p}/files?file=..%2F..%2Fevil.pdf", a.read_bytes() if hasattr(a, "read_bytes") else Path(a).read_bytes())["version"]; web.wait(p)
    assert (store.folder(p) / "files" / f"V{v}" / "evil.pdf").is_file() and not (tmp_path / "evil.pdf").exists()


def test_stop(web, tmp_path):
    p = web.project(); a, b = two(tmp_path); x = web.add(p, a); web.add(p, b, spec=x["spec"], compare=1)
    for j in web.js("GET", f"p/{p}/jobs")["jobs"]:
        web.js("POST", f"p/{p}/jobs/{j['id']}/stop")
    web.wait(p); time.sleep(.4); o = web.js("GET", "p/" + p); assert not o["versions"] and not o["comparisons"] and not o["specs"]


def test_database_tool_only_reads(web, tmp_path):
    p = web.project(); web.add(p, two(tmp_path)[0]); web.wait(p); t = chat.Tools(store.folder(p), app.DRAW)
    assert "70" in t.run("query_database", {"sql": "SELECT count(*) FROM table_rows"})
    for bad in ("DELETE FROM specs", "SELECT text FROM messages", "ATTACH 'x' AS y", "PRAGMA table_info(specs)", "UPDATE specs SET name='x'"):
        with pytest.raises(ValueError):
            t.run("query_database", {"sql": bad})
    t.close()


def test_only_this_session_gets_in(web):
    port = web.server.server_port
    assert web("GET", "/", cookie=False)[0].status == 403
    assert web("GET", "/api/home", cookie=False)[0].status == 403
    assert web("GET", "/?key=wrong", cookie=False)[0].status == 403
    assert web("GET", f"/?key={web.server.key}", cookie=False)[0].status == 303
    assert web("GET", "/api/home", Host="evil.example")[0].status == 403              # DNS rebinding
    assert web("POST", "/api/projects", {"name": "x"}, Origin="http://evil.example")[0].status == 403    # another site's page
    assert web("POST", "/api/projects", {"name": "x"}, Origin=f"http://127.0.0.1:{port}")[0].status == 200
    for path in ("/../app.py", "/%2e%2e/app.py", "/..%2fapp.py", "/api/p/..%2f..%2fx", "/api/p/zz", "/config.json", "/..%2f..%2fconfig.json"):
        assert web("GET", path)[0].status == 404, path


@pytest.mark.parametrize("name,plain,label", [("AM62x_clock_v1.2.pdf", "AM62x clock", "v1.2"), ("Spec Rev B.xlsx", "Spec", "rev B"), ("AM64x.pdf", "AM64x", "v1"), ("clk_spec_final_v3.pdf", "clk spec", "v3"), ("sprsp58c.pdf", "sprsp58c", "v1")])
def test_names(name, plain, label):
    assert (store.plain_name(name), store.label_of(name, 0)) == (plain, label)


def test_sample_find_and_places(web):
    p = web.js("POST", "sample")["id"]; assert [j["state"] for j in web.wait(p)] == ["done"] * 3
    o = web.js("GET", "p/" + p); assert [v["label"] for v in o["versions"]] == ["v1", "v2"] and o["comparisons"][0]["state"] == "done"
    assert any("GPU" in x and x.startswith("[") for x in web.js("GET", f"p/{p}/find?words=GPU_CLKSEL")["found"])
    a = web.js("GET", f"p/{p}/v/2/page/2/places?terms=GPU_CLKSEL%7Cnothing%20here")["places"]; assert len(a) == 1 and a[0][2] > a[0][0]


def test_older_database_gets_the_model_column(web):
    p = web.project(); db = store.connect(store.folder(p))
    with db:
        db.execute("ALTER TABLE messages DROP COLUMN model")
    db.close(); store.tidy(p); db = store.connect(store.folder(p)); assert "model" in [r[1] for r in db.execute("PRAGMA table_info(messages)")]; db.close()
