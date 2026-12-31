"""Questions with Gemini, against a stand-in that is as strict as the real API about signatures and ids."""
import json, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest
sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent / "compare")]
from specgpt import chat, gemini
from test_app import two, web  # noqa: F401


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        s, q = self.server, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        model = self.path.split("/models/")[1].split(":")[0]; s.seen.append((model, q, self.headers.get("x-goog-api-key")))
        code, out = s.script(model, q)
        if code != 200:
            b = json.dumps({"error": {"code": code, **out}}).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); return self.wfile.write(b)
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        for i, p in enumerate(out):
            self.wfile.write(("data: " + json.dumps({"candidates": [{"content": {"role": "model", "parts": [p]}, **({"finishReason": "STOP"} if i == len(out) - 1 else {})}]}) + "\r\n\r\n").encode())


@pytest.fixture
def api(web, tmp_path):
    gemini.RESTING.clear(); s = ThreadingHTTPServer(("127.0.0.1", 0), Fake); s.seen = []; threading.Thread(target=s.serve_forever, daemon=True).start()
    chat.CONFIG.write_text(json.dumps({"provider": "gemini", "api_key": "AIza-test", "model": "auto", "base_url": f"http://127.0.0.1:{s.server_port}"}))
    a, b = two(tmp_path); p = web.project(); x = web.add(p, a, name="clock"); web.add(p, b, spec=x["spec"], compare=1); web.wait(p); u = f"p/{p}/chats/{web.js('POST', f'p/{p}/chats')['id']}"

    def ask(text):
        web.js("POST", u + "/ask", {"text": text})
        for _ in range(600):
            d = web.js("GET", u)
            if d["live"]["state"] != "running":
                return d
            time.sleep(.03)
        raise AssertionError("no answer")
    s.ask = ask; yield s; s.shutdown()


CALLS = [{"functionCall": {"id": "a", "name": "search", "args": {"words": "PLL0 frequency", "version": 2.0}}, "thoughtSignature": "SIG"}, {"functionCall": {"id": "b", "name": "list_specs"}}]


def test_answer_with_tools_and_picture(api):
    def script(model, q):
        c = q["contents"]
        assert not any("parameters" in d and not d["parameters"]["properties"] for d in q["tools"][0]["functionDeclarations"])
        if len(c) == 1:
            return 200, CALLS
        if len(c) == 3:
            r = [p["functionResponse"] for p in c[2]["parts"]]
            assert c[1] == {"role": "model", "parts": CALLS} and [x["id"] for x in r] == ["a", "b"] and "[V2 p.1]" in r[0]["response"]["result"]
            return 200, [{"functionCall": {"id": "c", "name": "view_page", "args": {"version": 2, "page": 1}}, "thoughtSignature": "S2"}]
        assert c[4]["parts"][0]["functionResponse"]["parts"][0]["inlineData"]["mimeType"] == "image/png"
        return 200, [{"text": "It is "}, {"text": "**1400 MHz** [V2 p.1]."}, {"text": "", "thoughtSignature": "S3"}]
    api.script = script; d = api.ask("PLL0?"); assert d["live"]["state"] == "done", d["live"]
    m = d["messages"][-1]; assert m["text"] == "It is **1400 MHz** [V2 p.1]." and m["cites"] == {"V2 p.1": True} and len(m["steps"]) == 3
    assert api.seen[0][0] == "gemini-3.8-flash" and api.seen[0][2] == "AIza-test"
    api.script = lambda model, q: (200, [{"text": "Yes."}]); api.ask("Sure?"); assert [c["role"] for c in api.seen[-1][1]["contents"]] == ["user", "model", "user"]


def test_moves_on_to_a_model_the_free_tier_has(api):
    def script(model, q):
        if model == "gemini-3.8-flash":
            return 429, {"message": "Quota exceeded, limit: 0", "details": []}
        if model == "gemini-3.6-flash":
            return 404, {"message": "not found"}
        return (200, CALLS) if len(q["contents"]) == 1 else (200, [{"text": "ok"}])
    api.script = script; assert api.ask("?")["messages"][-1]["text"] == "ok"
    n = len(api.seen); api.ask("again"); assert api.seen[n][0] == "gemini-3.5-flash"                 # the others are not tried again


def test_waits_for_the_limit_per_minute(api):
    left = [1]

    def script(model, q):
        if left.pop() if left else 0:
            return 429, {"message": "slow down", "details": [{"retryDelay": "0.1s", "quotaId": "GenerateRequestsPerMinute"}]}
        return 200, [{"text": "ok"}]
    api.script = script; d = api.ask("?"); assert d["messages"][-1]["text"] == "ok" and len({m for m, *_ in api.seen}) == 1


def test_clear_words_when_it_fails(api):
    api.script = lambda m, q: (400, {"message": "API key not valid. Please pass a valid API key."}); assert "not accepted" in api.ask("?")["live"]["error"]
    api.script = lambda m, q: (429, {"message": "Quota", "details": [{"quotaId": "RequestsPerDayPerProject"}]}); d = api.ask("?")
    assert "today" in d["live"]["error"] and [m for m, *_ in api.seen[-5:]] == gemini.MODELS and d["live"]["question"] == "?" and not d["messages"]


def test_key_sources_and_bad_settings(web, api):
    api.script = lambda model, q: (200, CALLS) if len(q["contents"]) == 1 else (200, [{"text": "1400 MHz [V2 p.1], before 1200 MHz [C1 #0]. Also [V9 p.3]."}])
    m = api.ask("PLL0?")["messages"][-1]; assert m["cites"] == {"V2 p.1": True, "C1 #0": True, "V9 p.3": False} and m["model"] == "gemini-3.8-flash"
    p = web.js("GET", "home")["projects"][0]["id"]; assert "AIza-test" not in json.dumps(web.js("GET", "p/" + p)) + json.dumps(web.js("GET", "home"))       # the key never reaches the window
    c = web.js("POST", f"p/{p}/chats")["id"]
    chat.CONFIG.write_text('{"api_key": ""}'); assert "No API key" in web.js("POST", f"p/{p}/chats/{c}/ask", {"text": "?"}, 400)["error"]
    chat.CONFIG.write_text('{"api_key": "x",}'); assert "not valid JSON" in web.js("GET", "home")["ai"]["problem"]


def test_gemini_is_used_when_no_provider_is_given(tmp_path, monkeypatch):
    monkeypatch.setattr(chat, "CONFIG", tmp_path / "c.json")
    for text in ({"api_key": "AIzaX"}, {"provider": "something else", "api_key": "x"}):
        chat.CONFIG.write_text(json.dumps(text)); c = chat.config(); assert (c["provider"], c["model"]) == ("gemini", "auto")
