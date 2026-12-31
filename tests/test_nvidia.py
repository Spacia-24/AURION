"""The NVIDIA API against a stand-in."""
import json, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from specgpt import chat, gemini, nvidia

TOOLS = [{"name": "search", "description": "d", "input_schema": {"type": "object", "properties": {"words": {"type": "string"}}}}]


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        s = self.server; q = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); s.seen.append((self.path, self.headers["Authorization"], q))
        code, out = s.script(q); self.send_response(code); self.end_headers()
        self.wfile.write(json.dumps(out).encode() if code != 200 else b"".join(b"data: " + json.dumps({"choices": [c]}).encode() + b"\n\n" for c in out) + b"data: [DONE]\n\n")


@pytest.fixture
def api():
    gemini.RESTING.clear(); s = ThreadingHTTPServer(("127.0.0.1", 0), Fake); s.seen = []; threading.Thread(target=s.serve_forever, daemon=True).start()
    s.c = {"api_key": "nvapi-x", "model": "auto", "base_url": f"http://127.0.0.1:{s.server_port}/v1"}; yield s; s.shutdown(); s.server_close(); gemini.RESTING.clear()


def step(m): return m.step(True, lambda t: None, lambda: None, lambda t: None)


def test_tools_in_pieces_and_picture(api):
    f = lambda **k: {"delta": {"tool_calls": [{"index": 0, **k}]}}
    api.script = lambda q: (200, [f(id="a", function={"name": "search", "arguments": '{"wor'}), f(function={"arguments": 'ds": "PLL"}'}), {"delta": {}, "finish_reason": "tool_calls"}])
    m = nvidia.Nvidia(api.c, nvidia.MODELS[0], "sys", TOOLS); m.ask([], "?"); assert step(m) == ("", [("a", "search", {"words": "PLL"})], None)
    m.give([("a", "search", [{"type": "text", "text": "[V1 p.1]"}, {"type": "image", "source": {"media_type": "image/png", "data": "QQ=="}}], False)])
    api.script = lambda q: (200, [{"delta": {"content": "It "}}, {"delta": {"content": "is"}, "finish_reason": "stop"}]); assert step(m) == ("It is", [], None)
    path, auth, q = api.seen[-1]; assert path == "/v1/chat/completions" and auth == "Bearer nvapi-x"
    assert [x["role"] for x in q["messages"]] == ["system", "user", "assistant", "tool", "user"] and q["messages"][4]["content"][1]["image_url"]["url"] == "data:image/png;base64,QQ=="


def test_errors(api):
    m = nvidia.Nvidia(api.c, nvidia.MODELS[0], "s", TOOLS); m.ask([], "?"); api.script = lambda q: (404, {"detail": "no"})
    with pytest.raises(gemini.NextModel): step(m)
    assert nvidia.models(api.c) == nvidia.MODELS[1:]
    api.script = lambda q: (401, {"detail": "bad key"})
    with pytest.raises(nvidia.NvidiaError) as e: step(m)
    assert "NVIDIA API key was not accepted" in chat.problem(e.value)


def test_keys_stay_with_their_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(chat, "CONFIG", tmp_path / "c.json"); monkeypatch.delenv("NVIDIA_API_KEY", raising=False); both = {"api_key": "AQ.g", "nvidia_api_key": "nvapi-n"}
    for text, want in (({**both, "provider": "gemini"}, ("gemini", "AQ.g")), ({**both, "provider": "nvidia"}, ("nvidia", "nvapi-n")), ({"provider": "gemini", "api_key": "nvapi-n"}, ("nvidia", "nvapi-n")),
                       ({"provider": "nvidia", "api_key": "AQ.g"}, ("nvidia", "")), ({"nvidia_api_key": "nvapi-n"}, ("nvidia", "nvapi-n"))):
        chat.CONFIG.write_text(json.dumps(text)); c = chat.config(); assert (c["provider"], c["api_key"]) == want
