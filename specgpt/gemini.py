"""The Gemini API, spoken directly (no extra package). chat.py uses three methods: ask, step, give."""
import json
import re
import time
import urllib.error
import urllib.request

URL = "https://generativelanguage.googleapis.com"
# best first; with "model": "auto" the next one is taken when the free tier does not offer one or its limit for the day is reached
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
RESTING = {}                                               # model -> time until which it need not be tried again


class NextModel(Exception):
    """This model can't be used now; the question starts again with another one."""


class GeminiError(Exception):
    def __init__(self, code, text, details=()):
        super().__init__(text)
        self.code, self.text, self.details = code, text, details

    @property
    def daily(self):
        """The limit for the day, or a model that the free tier does not include (limit 0)."""
        return self.code == 429 and bool(re.search(r"PerDay|limit: 0\b|per day", json.dumps(self.details) + self.text, re.I))

    @property
    def wait(self):
        for d in self.details:
            m = re.match(r"([\d.]+)s", str(d.get("retryDelay", "")))
            if m:
                return min(float(m[1]) + 1, 65)
        return 20


def models(c):
    if c["model"] not in ("", "auto"):
        return [c["model"]]
    ready = [m for m in MODELS if RESTING.get(m, 0) < time.time()]
    return ready or MODELS


def _whole(v):
    """2.0 -> 2: some models write every number as a decimal."""
    return int(v) if isinstance(v, float) and v.is_integer() else {k: _whole(x) for k, x in v.items()} if isinstance(v, dict) else v


class Gemini:
    def __init__(self, c, model, system, tools):
        self.c, self.model, self.contents, self.last = c, model, [], model == models(c)[-1]
        decl = [{"name": t["name"], "description": t["description"], **({"parameters": t["input_schema"]} if t["input_schema"]["properties"] else {})} for t in tools]
        self.fixed = {"systemInstruction": {"parts": [{"text": system}]}, "tools": [{"functionDeclarations": decl}]}
        level = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}.get(c.get("effort") or "")
        self.settings = {"maxOutputTokens": 32000, **({"thinkingConfig": {"thinkingLevel": level}} if level and model.startswith("gemini-3") else {})}

    def ask(self, history, question):
        self.contents = [{"role": "model" if r == "assistant" else "user", "parts": [{"text": t}]} for r, t in history] + [{"role": "user", "parts": [{"text": question}]}]

    def _send(self, body, on_text, stopped):
        r = urllib.request.Request(f"{(self.c.get('base_url') or URL).rstrip('/')}/v1beta/models/{self.model}:streamGenerateContent?alt=sse",
                                   json.dumps(body).encode(), {"Content-Type": "application/json", "x-goog-api-key": self.c["api_key"]})
        parts, why, text = [], None, ""
        try:
            with urllib.request.urlopen(r, timeout=300) as f:
                for line in f:
                    stopped()
                    if not line.startswith(b"data:"):
                        continue
                    m = json.loads(line[5:])
                    if "error" in m:
                        raise GeminiError(m["error"].get("code", 500), m["error"].get("message", ""), m["error"].get("details", ()))
                    why = m.get("promptFeedback", {}).get("blockReason") or why
                    for a in m.get("candidates", [])[:1]:
                        why = a.get("finishReason") or why
                        for p in a.get("content", {}).get("parts", []):
                            parts.append(p)                # kept exactly as it came: the thought signatures must go back unchanged
                            if p.get("text") and not p.get("thought"):
                                text += p["text"]
                                on_text(text)
        except urllib.error.HTTPError as e:
            try:
                q = json.loads(e.read())
                q = (q[0] if isinstance(q, list) else q)["error"]
            except (ValueError, KeyError, IndexError):
                q = {}
            raise GeminiError(e.code, q.get("message", str(e)), q.get("details", ())) from e
        return parts, why, text

    def step(self, use_tools, on_text, stopped, note):
        """One answer of the model: (text, [(id, name, arguments)], why it ended or None)."""
        body = {**self.fixed, "contents": self.contents, "generationConfig": self.settings, "toolConfig": {"functionCallingConfig": {"mode": "AUTO" if use_tools else "NONE"}}}
        for n in range(6):
            try:
                parts, why, text = self._send(body, on_text, stopped)
            except GeminiError as e:
                if e.daily or e.code == 404:
                    RESTING[self.model] = time.time() + 3600
                    if not self.last:
                        raise NextModel from e
                    raise
                if e.code not in (429, 500, 503) or n >= 4:
                    if e.code == 503 and not self.last:
                        RESTING[self.model] = time.time() + 300
                        raise NextModel from e
                    raise
                pause = e.wait if e.code == 429 else 2 ** n
                note(f"Waiting {pause:.0f} s for {'the limit per minute of the free tier' if e.code == 429 else 'the busy server'}")
                end = time.time() + pause
                while time.time() < end:
                    stopped()
                    time.sleep(min(.2, max(0, end - time.time())))
                continue
            if why == "MALFORMED_FUNCTION_CALL" and n < 3 or not parts and why in (None, "STOP") and n < 2:
                continue                                   # a slip of the model: ask once more
            break
        calls = [(p["functionCall"].get("id"), p["functionCall"]["name"], _whole(p["functionCall"].get("args") or {})) for p in parts if "functionCall" in p]
        self.contents.append({"role": "model", "parts": parts})
        return text, calls, None if why in (None, "STOP") or calls else {
            "MAX_TOKENS": "The answer was cut off because it got too long. Ask for a smaller part."}.get(why, f"Gemini ended the answer early ({why}). Try to ask in another way.")

    def give(self, results):
        """[(id, name, text or blocks with a picture, failed)]"""
        parts = []
        for i, name, out, bad in results:
            r = {"name": name, "response": {"error" if bad else "result": out if isinstance(out, str) else out[0]["text"]}}
            if i:
                r["id"] = i
            if not isinstance(out, str):
                r["parts"] = [{"inlineData": {"mimeType": b["source"]["media_type"], "data": b["source"]["data"]}} for b in out if b["type"] == "image"]
            parts.append({"functionResponse": r})
        self.contents.append({"role": "user", "parts": parts})


def problem(e, file):
    if isinstance(e, GeminiError):
        if e.code in (401, 403) or "API key" in e.text:
            return f"The Gemini API key was not accepted. Check api_key in {file}. ({e.text})"
        if e.code == 429:
            return "The free limit of Gemini for today is reached. It starts again at midnight Pacific time (12:30 or 13:30 in India)." if e.daily else "The Gemini limit per minute was reached. Wait a minute and ask again."
        if e.code == 404:
            return f"Gemini does not know this model. Set \"model\" to \"auto\" in {file}"
        return f"The Gemini API reported a problem ({e.code}): {e.text}"
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError)):
        return "The Gemini API could not be reached. Check the internet connection or the proxy."
