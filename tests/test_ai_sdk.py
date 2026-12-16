"""Drive ai.py through the real ``anthropic`` and ``google-genai`` SDKs with an in-memory transport.

No socket is opened: every request is answered by a handler in this file. This checks that the
SDKs accept the parameters ai.py sends, what goes on the wire, and that ai.py reads real SDK
responses and real SDK errors correctly.
"""
import json

import anthropic
import httpx2
import pytest
from google import genai

import ai

FAKE = "sk-ant-FAKE-not-a-real-key-0000000000ABCD"
GFAKE = "AIzaFAKE-not-a-real-key-000000000000WXYZ"
TASKS = {"tasks": [{"title": "Send report", "assignee": "Ada", "due": "2026-12-18", "priority": "High",
                    "project": ""}]}


# ------------------------------------------------------------------------------ Anthropic
class AnthropicServer:
    def __init__(self):
        self.seen, self.mode, self.stop, self.text = [], "ok", "end_turn", "## Summary\nAll good."

    def __call__(self, request):
        body = json.loads(request.content)
        self.seen.append((request.url.path, dict(request.headers), body))
        assert request.url.host == "api.anthropic.com"
        if self.mode == "401":
            return httpx2.Response(401, json={"type": "error", "error": {
                "type": "authentication_error", "message": "invalid x-api-key"}})
        message = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                   "stop_sequence": None}
        if not body.get("stream"):
            return httpx2.Response(200, json=dict(
                message, content=[{"type": "text", "text": "OK"}], stop_reason="end_turn",
                usage={"input_tokens": 5, "output_tokens": 1}))
        half = len(self.text) // 2
        events = [
            {"type": "message_start", "message": dict(message, content=[], stop_reason=None,
                                                      usage={"input_tokens": 5, "output_tokens": 0})},
            {"type": "content_block_start", "index": 0,
             "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": self.text[:half]}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": self.text[half:]}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": self.stop, "stop_sequence": None},
             "usage": {"output_tokens": 9}},
            {"type": "message_stop"},
        ]
        data = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=data.encode())


@pytest.fixture
def claude(monkeypatch):
    server = AnthropicServer()

    def factory(key, **options):
        options.pop("max_retries", None)
        return anthropic.Anthropic(
            api_key=key, max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(server)), **options)

    monkeypatch.setattr(ai, "_client_factory", factory)
    monkeypatch.setattr(ai, "get_key", lambda provider=None: FAKE if ai._provider(provider) == "anthropic" else None)
    ai.configure({})
    yield server
    ai.configure({})


@pytest.mark.parametrize("label", list(ai.MODELS))
def test_anthropic_summary_streams_for_every_model(claude, label):
    got = []
    out = ai.summarize("hello there", model=label, on_delta=got.append)
    assert out == claude.text and got == [claude.text[:len(claude.text) // 2], claude.text[len(claude.text) // 2:]]
    path, headers, body = claude.seen[-1]
    assert path.endswith("/v1/messages") and body["model"] == ai.MODELS[label]
    assert FAKE in (headers.get("x-api-key"), headers.get("authorization", "").replace("Bearer ", ""))
    assert not any(k in body for k in ("temperature", "top_p", "top_k"))


def test_anthropic_tasks_ask_and_key_check(claude):
    claude.text = json.dumps(TASKS)
    tasks = ai.extract_tasks("Ada will send the report by Friday", today="2026-12-16")
    assert [(t["title"], t["assignee"], t["due"], t["priority"]) for t in tasks] == \
        [("Send report", "Ada", "2026-12-18", "High")]
    assert "format" in claude.seen[-1][2]["output_config"]
    assert ai.ask("q?", "doc") == claude.text
    assert ai.test_key()
    assert claude.seen[-1][2].get("stream") is not True       # the key check is one small plain request


def test_anthropic_refusal_and_bad_key(claude):
    claude.stop = "refusal"
    with pytest.raises(ai.AIError) as caught:
        ai.summarize("x")
    assert caught.value.kind == "refusal"
    claude.mode = "401"
    for call in (ai.test_key, lambda: ai.summarize("x")):
        with pytest.raises(ai.AIError) as caught:
            call()
        assert caught.value.kind == "bad_key" and FAKE not in caught.value.message


# --------------------------------------------------------------------------------- Gemini
def candidate(text=None, finish=None, thought=False):
    c = {"index": 0}
    if text is not None:
        part = {"text": text}
        if thought:
            part["thought"] = True
        c["content"] = {"role": "model", "parts": [part]}
    if finish:
        c["finishReason"] = finish
    return {"candidates": [c]}


class GeminiServer:
    def __init__(self):
        self.seen, self.mode, self.tokens = [], "ok", 10
        self.chunks = [candidate("pondering", thought=True), candidate("## Summary\n"), candidate("All good.", "STOP")]

    def __call__(self, request):
        url = str(request.url)
        self.seen.append((url, dict(request.headers), json.loads(request.content) if request.content else {}))
        assert request.url.host == "generativelanguage.googleapis.com", url
        if self.mode == "badkey":
            return httpx2.Response(400, json={"error": {
                "code": 400, "message": "API key not valid. Please pass a valid API key.",
                "status": "INVALID_ARGUMENT",
                "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID"}]}})
        if self.mode == "429":
            return httpx2.Response(429, json={"error": {"code": 429, "message": "quota",
                                                        "status": "RESOURCE_EXHAUSTED"}})
        if ":streamGenerateContent" in url:
            data = "".join(f"data: {json.dumps(c)}\r\n\r\n" for c in self.chunks)
            return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=data.encode())
        if ":countTokens" in url:
            return httpx2.Response(200, json={"totalTokens": self.tokens})
        return httpx2.Response(200, json=candidate("OK", "STOP"))


@pytest.fixture
def gemini(monkeypatch):
    server = GeminiServer()

    def factory(key, timeout, max_retries):
        return genai.Client(api_key=key, vertexai=False, http_options={
            "timeout": int(timeout * 1000), "retry_options": {"attempts": 1},
            "httpx_client": httpx2.Client(transport=httpx2.MockTransport(server))})

    monkeypatch.setattr(ai, "_gemini_client_factory", factory)
    monkeypatch.setattr(ai, "get_key", lambda provider=None: GFAKE if ai._provider(provider) == "gemini" else None)
    ai.configure({"ai_provider": "gemini"})
    yield server
    ai.configure({})


@pytest.mark.parametrize("label", list(ai.GEMINI_MODELS))
def test_gemini_summary_streams_for_every_model(gemini, label):
    got = []
    out = ai.summarize("hello there", model=label, on_delta=got.append)
    assert out == "## Summary\nAll good." and got == ["## Summary\n", "All good."]     # thoughts are left out
    url, headers, body = gemini.seen[-1]
    assert f"/models/{ai.GEMINI_MODELS[label]}:streamGenerateContent" in url and "alt=sse" in url
    assert headers.get("x-goog-api-key") == GFAKE and GFAKE not in url              # key in a header, never the URL
    assert "systemInstruction" in body


def test_gemini_tasks_ask_and_key_check(gemini):
    raw = json.dumps(TASKS)
    gemini.chunks = [candidate(raw[:30]), candidate(raw[30:], "STOP")]
    tasks = ai.extract_tasks("Ada will send the report by Friday", today="2026-12-16")
    assert [(t["title"], t["assignee"], t["due"]) for t in tasks] == [("Send report", "Ada", "2026-12-18")]
    assert gemini.seen[-1][2]["generationConfig"].get("responseMimeType") == "application/json"
    gemini.chunks = [candidate("A.", "STOP")]
    assert ai.ask("q?", "doc") == "A."
    assert ai.test_key()


@pytest.mark.parametrize("finish", ["SAFETY", "PROHIBITED_CONTENT"])
def test_gemini_blocked_answer_is_a_refusal(gemini, finish):
    gemini.chunks = [candidate("partial"), candidate(None, finish)]
    with pytest.raises(ai.AIError) as caught:
        ai.summarize("x")
    assert caught.value.kind == "refusal"


def test_gemini_blocked_prompt_is_a_refusal(gemini):
    gemini.chunks = [{"promptFeedback": {"blockReason": "SAFETY"}}]
    with pytest.raises(ai.AIError) as caught:
        ai.summarize("x")
    assert caught.value.kind == "refusal"


@pytest.mark.parametrize("mode, kind", [("badkey", "bad_key"), ("429", "rate_limit")])
def test_gemini_errors(gemini, mode, kind):
    gemini.mode = mode
    for call in (ai.test_key, lambda: ai.summarize("x")):
        with pytest.raises(ai.AIError) as caught:
            call()
        assert caught.value.kind == kind and GFAKE not in caught.value.message
