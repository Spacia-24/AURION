"""The NVIDIA API (build.nvidia.com, OpenAI style), spoken directly. Same three methods as gemini.py: ask, step, give."""
import json
import time
import urllib.error
import urllib.request
from .gemini import RESTING, NextModel, _whole

URL = "https://integrate.api.nvidia.com/v1"
# best first; with "model": "auto" the next one is taken when the key does not offer one or it is too busy
MODELS = ["nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3.5-super-vl-120b-a12b", "qwen/qwen4-35b-a3b", "z-ai/glm-5.3-flash"]


class NvidiaError(Exception):
    def __init__(self, code, text, wait=10):
        super().__init__(text)
        self.code, self.text, self.wait = code, text, wait


def models(c):
    if c["model"] not in ("", "auto"):
        return [c["model"]]
    return [m for m in MODELS if RESTING.get(m, 0) < time.time()] or MODELS


def sees(model):
    """Whether the model takes pictures."""
    return "-vl-" in model or "-omni-" in model


class Nvidia:
    def __init__(self, c, model, system, tools):
        self.c, self.model, self.last = c, model, model == models(c)[-1]
        self.system = {"role": "system", "content": system}
        self.fixed = {"model": model, "max_tokens": 16384, "stream": True,
                      "tools": [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]}
        if c.get("effort"):
            self.fixed["reasoning_effort"] = {"xhigh": "high", "max": "high"}.get(c["effort"], c["effort"])

    def ask(self, history, question):
        self.messages = [self.system] + [{"role": r, "content": t} for r, t in history] + [{"role": "user", "content": question}]

    def _send(self, body, on_text, stopped):
        r = urllib.request.Request((self.c.get("base_url") or URL).rstrip("/") + "/chat/completions", json.dumps(body).encode(),
                                   {"Content-Type": "application/json", "Accept": "text/event-stream", "Authorization": "Bearer " + self.c["api_key"]})
        text, calls, why = "", {}, None
        try:
            with urllib.request.urlopen(r, timeout=300) as f:
                for line in f:
                    stopped()
                    if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
                        continue
                    m = json.loads(line[5:])
                    if m.get("error"):
                        e = m["error"] if isinstance(m["error"], dict) else {"message": str(m["error"])}
                        raise NvidiaError(e["code"] if isinstance(e.get("code"), int) else 500, str(e.get("message", "")))
                    for a in (m.get("choices") or [])[:1]:
                        why, d = a.get("finish_reason") or why, a.get("delta") or {}
                        if d.get("content"):
                            text += d["content"]
                            on_text(text)
                        for t in d.get("tool_calls") or []:    # a call comes in pieces that belong together by their index
                            q, fn = calls.setdefault(t.get("index", 0), {"id": "", "name": "", "args": ""}), t.get("function") or {}
                            q["id"], q["name"] = t.get("id") or q["id"], fn.get("name") or q["name"]
                            q["args"] += fn.get("arguments") or ""
        except urllib.error.HTTPError as e:
            said = e.read().decode("utf-8", "replace")
            try:
                q = json.loads(said)
                q = q.get("error") or q.get("detail") or q.get("message") or said
                said = q.get("message", said) if isinstance(q, dict) else q
            except (ValueError, AttributeError):
                pass
            after = e.headers.get("Retry-After") or ""
            raise NvidiaError(e.code, str(said)[:500] or str(e), min(float(after), 65) if after.isdigit() else 10) from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise NvidiaError(0, str(e)) from e
        return text, [calls[i] for i in sorted(calls)], why

    def step(self, use_tools, on_text, stopped, note):
        body = {**self.fixed, "messages": self.messages, "tool_choice": "auto" if use_tools else "none"}
        for n in range(5):
            try:
                text, got, why = self._send(body, on_text, stopped)
            except NvidiaError as e:
                if e.code in (404, 410) or e.code in (429, 500, 502, 503, 504) and n >= 3:
                    if not self.last:
                        RESTING[self.model] = time.time() + (3600 if e.code in (404, 410) else 300)
                        raise NextModel from e
                    raise
                if e.code not in (429, 500, 502, 503, 504):
                    raise
                pause = e.wait if e.code == 429 else 2 ** n
                note(f"Waiting {pause:.0f} s for {'the NVIDIA limit per minute' if e.code == 429 else 'the busy server'}")
                end = time.time() + pause
                while time.time() < end:
                    stopped()
                    time.sleep(min(.2, max(0, end - time.time())))
                continue
            if text or got or why not in (None, "stop") or n >= 2:
                break                                      # an empty answer is a slip of the model: ask again
        calls = []
        for i, q in enumerate(got):
            try:
                args = json.loads(q["args"] or "{}")
            except ValueError:
                args = {}
            calls.append((q["id"] or f"call_{len(self.messages)}_{i}", q["name"], _whole(args) if isinstance(args, dict) else {}))
        self.messages.append({"role": "assistant", "content": text, **({"tool_calls": [
            {"id": i, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}} for i, name, args in calls]} if calls else {})})
        return text, calls, None if calls or why in (None, "stop", "tool_calls") else {
            "length": "The answer was cut off because it got too long. Ask for a smaller part."}.get(why, f"The model ended the answer early ({why}). Try to ask in another way.")

    def give(self, results):
        pictures = []
        for i, _, out, bad in results:
            self.messages.append({"role": "tool", "tool_call_id": i, "content": out if isinstance(out, str) else out[0]["text"]})
            if not isinstance(out, str):                   # tool results are text only: the picture follows as a message
                pictures += [{"type": "text", "text": "The picture of " + out[0]["text"]}] + [
                    {"type": "image_url", "image_url": {"url": f"data:{b['source']['media_type']};base64,{b['source']['data']}"}} for b in out if b["type"] == "image"]
        if pictures:
            self.messages.append({"role": "user", "content": pictures})


def problem(e, file):
    if isinstance(e, NvidiaError):
        return {0: "The NVIDIA API could not be reached. Check the internet connection or the proxy.",
                401: f"The NVIDIA API key was not accepted. Check nvidia_api_key in {file}. ({e.text})",
                403: f"The NVIDIA API key was not accepted or may not use this model. Check nvidia_api_key in {file}. ({e.text})",
                404: f"NVIDIA does not offer this model to your key. Set \"model\" to \"auto\" in {file}",
                429: "The NVIDIA limit was reached. Wait a minute and ask again."}.get(e.code, f"The NVIDIA API reported a problem ({e.code}): {e.text}")
