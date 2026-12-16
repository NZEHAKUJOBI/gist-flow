"""Offline tests for ai.py. No real API request is ever made and no real key store is touched."""
import datetime, json, os, sys, types, unittest

import anthropic, httpx2
import pytest
from google.genai import errors as gerrors
from google import genai as _genai
from google.genai import types as gtypes
import ai

FAKE = "sk-ant-FAKE-not-a-real-key-0000000000ABCD"


def _boom(*a, **k):
    raise AssertionError("a real SDK client was constructed")


@pytest.fixture(autouse=True)
def no_real_clients(monkeypatch):
    """Safety net: nothing in this file may build a real SDK client."""
    monkeypatch.setattr(anthropic, "Anthropic", _boom)
    monkeypatch.setattr(_genai, "Client", _boom)


def block(text, type="text"):
    return types.SimpleNamespace(type=type, text=text)


class FakeStream:
    def __init__(self, chunks, stop_reason="end_turn", raise_mid=None, content=None):
        self.chunks, self.stop_reason, self.raise_mid, self.content = chunks, stop_reason, raise_mid, content
    def __enter__(self): return self
    def __exit__(self, *a): return False
    @property
    def text_stream(self):
        for c in self.chunks:
            yield c
        if self.raise_mid:
            raise self.raise_mid
    def get_final_message(self):
        content = self.content if self.content is not None else [block("", "thinking"), block("".join(self.chunks))]
        return types.SimpleNamespace(stop_reason=self.stop_reason, content=content)


class FakeClient:
    def __init__(self, stream=None, error=None, tokens=10):
        self.calls, self._stream, self._error, self._tokens = [], stream, error, tokens
        rec = self._record
        self.messages = types.SimpleNamespace(stream=lambda **k: rec("std.stream", k),
                                              create=lambda **k: rec("create", k),
                                              count_tokens=lambda **k: rec("count", k))
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=lambda **k: rec("beta.stream", k)))
    def _record(self, name, kwargs):
        self.calls.append((name, kwargs))
        if name == "count":
            return types.SimpleNamespace(input_tokens=self._tokens)
        if self._error:
            raise self._error
        return self._stream


def gchunk(text=None, finish=None, thought=None, block=None):
    parts = []
    if thought: parts.append(types.SimpleNamespace(text=thought, thought=True))
    if text is not None: parts.append(types.SimpleNamespace(text=text, thought=None))
    cands = [types.SimpleNamespace(content=types.SimpleNamespace(parts=parts), finish_reason=finish)] if (parts or finish) else None
    fb = types.SimpleNamespace(block_reason=block) if block else None
    return types.SimpleNamespace(candidates=cands, prompt_feedback=fb)


class FakeGemini:
    def __init__(self, chunks=(), error=None, raise_mid=None, tokens=10):
        self.calls, self._chunks, self._error, self._mid, self._tokens = [], list(chunks), error, raise_mid, tokens
        self.models = types.SimpleNamespace(generate_content_stream=self._stream, generate_content=self._create,
                                            count_tokens=self._count)
    def _stream(self, **k):
        self.calls.append(("stream", k))
        if self._error: raise self._error
        def gen():
            yield from self._chunks
            if self._mid: raise self._mid
        return gen()
    def _create(self, **k):
        self.calls.append(("create", k))
        if self._error: raise self._error
        return gchunk("OK", finish="STOP")
    def _count(self, **k):
        self.calls.append(("count", k))
        return types.SimpleNamespace(total_tokens=self._tokens)


def gerror(code, status, message="nope", reason=None, server=False):
    body = {"error": {"code": code, "status": status, "message": message}}
    if reason: body["error"]["details"] = [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": reason}]
    return (gerrors.ServerError if server else gerrors.ClientError)(code, body)


def status_error(cls, status, err_type, message="nope"):
    resp = httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    return cls(message, response=resp, body={"type": "error", "error": {"type": err_type, "message": message}})


class Base(unittest.TestCase):
    def setUp(self):
        self.made = []
        self._orig = (ai._client_factory, ai.get_key, ai._gemini_client_factory)
        ai.configure({})
        self.keys = {"anthropic": FAKE}
        ai.get_key = lambda provider=None: self.keys.get(ai._provider(provider))
        self.gmade = []
        self.gclient = FakeGemini([gchunk("Hi "), gchunk("there", finish="STOP")])
        def gfactory(key, **opts):
            self.gmade.append((key, opts))
            return self.gclient
        ai._gemini_client_factory = gfactory
        self.client = FakeClient(FakeStream(["Hello ", "world"]))
        def factory(key, **opts):
            self.made.append((key, opts))
            return self.client
        ai._client_factory = factory
    def tearDown(self):
        ai._client_factory, ai.get_key, ai._gemini_client_factory = self._orig
        ai.configure({})


class Requests(Base):
    def test_streaming_deltas_and_params_opus(self):
        got = []
        out = ai.summarize("we met and agreed things", kind="meeting", on_delta=got.append, title="Standup")
        self.assertEqual(got, ["Hello ", "world"])
        self.assertEqual(out, "Hello world")
        name, k = self.client.calls[-1]
        self.assertEqual(name, "beta.stream")
        self.assertEqual(k["model"], "claude-opus-5-5")
        self.assertEqual(k["betas"], ["server-side-fallback-2026-07-01"])
        self.assertEqual(k["fallbacks"], "default")
        self.assertEqual(k["thinking"], {"type": "adaptive"})
        self.assertEqual(k["output_config"], {"effort": "medium"})
        self.assertEqual(k["max_tokens"], 64000)
        for banned in ("temperature", "top_p", "top_k"):
            self.assertNotIn(banned, k)
        self.assertIn("<transcript>", k["messages"][0]["content"])
        self.assertIn("Standup", k["messages"][0]["content"])
        self.assertEqual(self.made[0][0], FAKE)

    def test_models(self):
        ai.summarize("x", model="Claude Sonnet 5.5 (balanced)")
        name, k = self.client.calls[-1]
        self.assertEqual((name, k["model"], k["fallbacks"]), ("beta.stream", "claude-sonnet-5-5", "default"))
        ai.summarize("x", model="claude-haiku-5-5")
        name, k = self.client.calls[-1]
        self.assertEqual((name, k["model"]), ("std.stream", "claude-haiku-5-5"))
        self.assertNotIn("fallbacks", k); self.assertNotIn("betas", k)
        self.assertEqual(ai.resolve_model("nonsense"), "claude-opus-5-5")
        self.assertEqual(set(ai.MODELS.values()), {"claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"})

    def test_refusal(self):
        self.client = FakeClient(FakeStream(["partial"], stop_reason="refusal"))
        with self.assertRaises(ai.AIError) as c:
            ai.summarize("text")
        self.assertEqual(c.exception.kind, "refusal")
        self.client = FakeClient(FakeStream([], stop_reason="refusal", content=[]))
        with self.assertRaises(ai.AIError) as c:
            ai.ask("q?", "text")
        self.assertEqual(c.exception.kind, "refusal")

    def test_error_mapping(self):
        A = anthropic
        cases = [
            (status_error(A.AuthenticationError, 401, "authentication_error"), "bad_key"),
            (status_error(A.APIStatusError, 402, "billing_error"), "billing"),
            (status_error(A.EnforcedSpendLimitReachedError, 429, "rate_limit_error"), "billing"),
            (status_error(A.PermissionDeniedError, 403, "permission_error"), "permission"),
            (status_error(A.NotFoundError, 404, "not_found_error"), "model"),
            (status_error(A.ContentTooLargeError, 413, "request_too_large"), "too_large"),
            (status_error(A.RateLimitError, 429, "rate_limit_error"), "rate_limit"),
            (status_error(A.OverloadedError, 529, "overloaded_error"), "overloaded"),
            (status_error(A.InternalServerError, 500, "api_error"), "overloaded"),
            (status_error(A.BadRequestError, 400, "invalid_request_error", f"bad thing {FAKE}"), "bad_request"),
            (A.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")), "offline"),
            (A.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com")), "offline"),
            (RuntimeError(f"weird {FAKE}"), "error"),
        ]
        for exc, kind in cases:
            for fn in (lambda: ai.summarize("t"), lambda: ai.test_key(), lambda: ai.extract_tasks("t")):
                self.client = FakeClient(error=exc)
                with self.assertRaises(ai.AIError) as c:
                    fn()
                self.assertEqual(c.exception.kind, kind, type(exc).__name__)
                self.assertNotIn(FAKE, c.exception.message)
                self.assertNotIn("sk-ant", c.exception.message)
                self.assertIsNone(c.exception.__cause__)
                self.assertTrue(c.exception.message and len(c.exception.message) < 420)

    def test_error_inside_stream(self):
        # stream errors arrive as a general APIStatusError with status 200; classified by type
        for t, kind in (("overloaded_error", "overloaded"), ("rate_limit_error", "rate_limit")):
            got = []
            self.client = FakeClient(FakeStream(["some "], raise_mid=status_error(anthropic.APIStatusError, 200, t)))
            with self.assertRaises(ai.AIError) as c:
                ai.summarize("t", on_delta=got.append)
            self.assertEqual(c.exception.kind, kind)
            self.assertEqual(got, ["some "])

    def test_no_key_no_network(self):
        self.keys.clear()
        for fn in (lambda: ai.summarize("t"), lambda: ai.ask("q", "t"), lambda: ai.extract_tasks("t"), ai.test_key):
            with self.assertRaises(ai.AIError) as c:
                fn()
            self.assertEqual(c.exception.kind, "no_key")
        self.assertEqual(self.made, []); self.assertEqual(self.gmade, [])
        self.assertEqual(self.client.calls, [])

    def test_on_delta_failure_does_not_abort(self):
        def bad(_): raise RuntimeError("window closed")
        self.assertEqual(ai.summarize("t", on_delta=bad), "Hello world")

    def test_max_tokens_and_empty(self):
        self.client = FakeClient(FakeStream(["cut"], stop_reason="max_tokens"))
        self.assertIn("cut off", ai.summarize("t"))
        self.client = FakeClient(FakeStream([], content=[block("", "thinking")]))
        with self.assertRaises(ai.AIError) as c:
            ai.summarize("t")
        self.assertEqual(c.exception.kind, "bad_output")

    def test_ask(self):
        self.assertEqual(ai.ask("Who?", "Ada spoke."), "Hello world")
        k = self.client.calls[-1][1]
        parts = k["messages"][0]["content"]
        self.assertEqual(parts[0]["cache_control"], {"type": "ephemeral"})
        self.assertIn("Ada spoke.", parts[0]["text"]); self.assertIn("Who?", parts[1]["text"])

    def test_test_key(self):
        self.client = FakeClient(stream=object())
        self.assertIn("works", ai.test_key("  " + FAKE + "X  "))
        self.assertEqual(self.made[-1], (FAKE + "X", {"timeout": 30.0, "max_retries": 1}))
        name, k = self.client.calls[-1]
        self.assertEqual((name, k["model"], k["max_tokens"]), ("create", "claude-haiku-5-5", 16))
        self.assertEqual(k["thinking"], {"type": "disabled"})

    def test_too_long_input(self):
        self.client = FakeClient(FakeStream(["x"]), tokens=950_000)
        with self.assertRaises(ai.AIError) as c:
            ai.summarize("word " * 100_000)
        self.assertEqual(c.exception.kind, "too_large")
        self.assertEqual([n for n, _ in self.client.calls], ["count"])
        self.client = FakeClient(FakeStream(["x"]), tokens=120_000)
        ai.summarize("word " * 100_000)
        self.assertEqual([n for n, _ in self.client.calls], ["count", "beta.stream"])
        self.assertIn("word " * 99_999, self.client.calls[-1][1]["messages"][0]["content"])  # not truncated


class Tasks(Base):
    def run_with(self, payload, **kw):
        raw = payload if isinstance(payload, str) else json.dumps(payload)
        self.client = FakeClient(FakeStream([raw]))
        return ai.extract_tasks("Ada will send the report by Friday.", **kw)

    def task(self, **over):
        t = {"title": "Send the report", "assignee": "Ada", "due": "2026-12-18", "priority": "High", "project": "website"}
        t.update(over); return t

    def test_good(self):
        out = self.run_with({"tasks": [self.task(), self.task(title="  Book   room ", due="", project="Other")]},
                            today="2026-12-16", people=["Ada"], projects=["Website"])
        self.assertEqual(out[0], {"title": "Send the report", "assignee": "Ada", "due": "2026-12-18",
                                  "priority": "High", "project": "Website"})
        self.assertEqual(out[1]["title"], "Book room"); self.assertEqual(out[1]["project"], "")
        name, k = self.client.calls[-1]
        fmt = k["output_config"]["format"]
        self.assertEqual(fmt["type"], "json_schema")
        self.assertFalse(fmt["schema"]["additionalProperties"])
        self.assertEqual(k["output_config"]["effort"], "medium")
        user = k["messages"][0]["content"]
        self.assertIn("Today is Wednesday, 2026-12-16.", user)
        self.assertIn("Known people: Ada.", user); self.assertIn("Projects: Website.", user)
        self.assertEqual(self.run_with({"tasks": []}), [])
        self.run_with({"tasks": []}, today=datetime.date(2026, 1, 2))
        self.assertIn("Friday, 2026-01-02", self.client.calls[-1][1]["messages"][0]["content"])

    def test_malformed(self):
        bad = ["not json", "[]", {"task": []}, {"tasks": "x"}, {"tasks": ["x"]},
               {"tasks": [self.task(title="  ")]}, {"tasks": [self.task(priority="Urgent")]},
               {"tasks": [self.task(due="Friday")]}, {"tasks": [self.task(due="2026-02-30")]},
               {"tasks": [self.task(due="2026-2-3")]}, {"tasks": [self.task(assignee=None)]},
               {"tasks": [{"title": "x"}]}, {"tasks": [self.task(due=20261218)]}]
        for payload in bad:
            with self.assertRaises(ai.AIError, msg=str(payload)) as c:
                self.run_with(payload)
            self.assertEqual(c.exception.kind, "bad_output")

    def test_truncated(self):
        self.client = FakeClient(FakeStream(['{"tasks": ['], stop_reason="max_tokens"))
        with self.assertRaises(ai.AIError):
            ai.extract_tasks("t")
        with self.assertRaises(ai.AIError):
            ai.extract_tasks("t", today="next week")


class MemoryStore:
    """Stands in for Windows Credential Manager, so the tests never touch the real one."""
    def __init__(self):
        self.saved = {}
    def get_password(self, service, account):
        return self.saved.get((service, account))
    def set_password(self, service, account, value):
        self.saved[(service, account)] = value
    def delete_password(self, service, account):
        del self.saved[(service, account)]


class KeyStore(unittest.TestCase):
    """Saving, reading and removing keys, against an in-memory credential store."""
    def setUp(self):
        self.store = MemoryStore()
        self._orig_keyring = ai._keyring
        ai._keyring = lambda: self.store
        ai.configure({})
        for v in ('ANTHROPIC_API_KEY', 'GOOGLE_API_KEY', 'GEMINI_API_KEY'): os.environ.pop(v, None)
    def tearDown(self):
        ai.clear_key()
        ai.clear_key("gemini")
        self.assertEqual(self.store.saved, {})
        ai.configure({})
        ai._keyring = self._orig_keyring

    def test_round_trip(self):
        self.assertIsNone(ai.get_key()); self.assertFalse(ai.has_key())
        self.assertEqual(ai.masked_key(), ""); self.assertEqual(ai.key_source(), "")
        ai.set_key("  " + FAKE + "\n")
        self.assertEqual(ai.get_key(), FAKE); self.assertTrue(ai.has_key())
        self.assertEqual(ai.key_source(), "saved")
        m = ai.masked_key()
        self.assertTrue(m.endswith("ABCD")); self.assertNotIn(FAKE[:-4], m); self.assertEqual(m.count("\u2022"), 12)
        ai.clear_key(); ai.clear_key()
        self.assertIsNone(ai.get_key())

    def test_env_fallback_and_bad_keys(self):
        os.environ["ANTHROPIC_API_KEY"] = FAKE
        try:
            self.assertEqual(ai.get_key(), FAKE); self.assertEqual(ai.key_source(), "environment")
        finally:
            del os.environ["ANTHROPIC_API_KEY"]
        for bad in ("", "short", "has a space in the middle of it ok", None):
            with self.assertRaises(ai.AIError):
                ai.set_key(bad)
        self.assertIsNone(ai.get_key())

    def test_missing_packages(self):
        orig_k, orig_s = ai._keyring, ai._sdk_ok
        try:
            ai._keyring = lambda: None
            self.assertIsNone(ai.get_key()); self.assertFalse(ai.has_key())
            with self.assertRaises(ai.AIError) as c:
                ai.set_key(FAKE)
            self.assertEqual(c.exception.kind, "unavailable")
            ai.clear_key()
            ai._keyring = orig_k
            ai._sdk_ok = lambda pid='anthropic': False
            ai.set_key(FAKE)
            self.assertFalse(ai.has_key()); self.assertFalse(ai.availability()[0])
        finally:
            ai._keyring, ai._sdk_ok = orig_k, orig_s



GFAKE = "AIzaFAKE-not-a-real-key-000000000000WXYZ"


class Gemini(Base):
    def setUp(self):
        super().setUp()
        self.keys = {"gemini": GFAKE}

    def test_streaming_and_params(self):
        self.gclient = FakeGemini([gchunk("Hel", thought="pondering"), gchunk(None), gchunk("lo", finish="STOP")])
        got = []
        out = ai.summarize("we met", on_delta=got.append, title="Standup")   # no provider given: only Gemini has a key
        self.assertEqual((out, got), ("Hello", ["Hel", "lo"]))
        self.assertEqual(self.made, [])                                       # the Anthropic client was never built
        self.assertEqual(self.gmade[0], (GFAKE, {"timeout": 600.0, "max_retries": 2}))
        name, k = self.gclient.calls[-1]
        self.assertEqual((name, k["model"]), ("stream", "gemini-4-carbon"))
        self.assertEqual(set(k["config"]), {"system_instruction"})
        self.assertIn("Whisper", k["config"]["system_instruction"])
        self.assertIn("<transcript>", k["contents"]); self.assertIn("Standup", k["contents"])

    def test_models(self):
        for label, mid in ai.GEMINI_MODELS.items():
            ai.summarize("x", model=label)
            self.assertEqual(self.gclient.calls[-1][1]["model"], mid)
        ai.summarize("x", model="Claude Sonnet 5.5 (balanced)")              # other provider's model -> Gemini default
        self.assertEqual(self.gclient.calls[-1][1]["model"], "gemini-4-carbon")
        ai.configure({"ai_gemini_model": "Gemini 3.5 Flash-Lite (fastest, lowest cost)", "ai_model": "Claude Haiku 5.5 (fastest, lowest cost)"})
        ai.summarize("x")
        self.assertEqual(self.gclient.calls[-1][1]["model"], "gemini-3.5-flash-lite")
        self.assertEqual(ai.resolve_model(None, "anthropic"), "claude-haiku-5-5")

    def test_ask_joins_parts(self):
        self.assertEqual(ai.ask("Who?", "Ada spoke."), "Hi there")
        c = self.gclient.calls[-1][1]["contents"]
        self.assertIsInstance(c, str); self.assertIn("<document>\nAda spoke.\n</document>", c); self.assertIn("Question: Who?", c)

    def test_blocked(self):
        for chunks in ([gchunk(block="SAFETY")], [gchunk("partial"), gchunk(finish="SAFETY")],
                       [gchunk("x", finish="RECITATION")], [gchunk(finish=gtypes.FinishReason.PROHIBITED_CONTENT)],
                       [gchunk(block=gtypes.BlockedReason.OTHER)]):
            self.gclient = FakeGemini(chunks)
            for fn in (lambda: ai.summarize("t"), lambda: ai.extract_tasks("t"), lambda: ai.ask("q", "t")):
                with self.assertRaises(ai.AIError) as c:
                    fn()
                self.assertEqual(c.exception.kind, "refusal")

    def test_truncated_and_empty(self):
        self.gclient = FakeGemini([gchunk("cut", finish="MAX_TOKENS")])
        self.assertIn("cut off", ai.summarize("t"))
        with self.assertRaises(ai.AIError):
            ai.extract_tasks("t")
        self.gclient = FakeGemini([gchunk(None, thought="hmm", finish="STOP")])
        with self.assertRaises(ai.AIError) as c:
            ai.summarize("t")
        self.assertEqual(c.exception.kind, "bad_output")

    def test_tasks(self):
        good = {"tasks": [{"title": "Send report", "assignee": "Ada", "due": "2026-12-18", "priority": "High", "project": "website"}]}
        raw = json.dumps(good)
        self.gclient = FakeGemini([gchunk(raw[:20]), gchunk(raw[20:], finish="STOP")])
        out = ai.extract_tasks("Ada will send it by Friday", today="2026-12-16", projects=["Website"])
        self.assertEqual(out, [{"title": "Send report", "assignee": "Ada", "due": "2026-12-18", "priority": "High", "project": "Website"}])
        cfg = self.gclient.calls[-1][1]["config"]
        self.assertEqual(cfg["response_mime_type"], "application/json")
        self.assertEqual(cfg["response_json_schema"], ai._TASK_SCHEMA)
        for bad in ("not json", {"tasks": [{"title": "x"}]}, {"tasks": [dict(good["tasks"][0], priority="Urgent")]},
                    {"tasks": [dict(good["tasks"][0], due="Friday")]}):
            self.gclient = FakeGemini([gchunk(bad if isinstance(bad, str) else json.dumps(bad), finish="STOP")])
            with self.assertRaises(ai.AIError) as c:
                ai.extract_tasks("t")
            self.assertEqual(c.exception.kind, "bad_output")

    def test_error_mapping(self):
        cases = [
            (gerror(401, "UNAUTHENTICATED"), "bad_key"),
            (gerror(400, "INVALID_ARGUMENT", "API key not valid", reason="API_KEY_INVALID"), "bad_key"),
            (gerror(402, "PAYMENT_REQUIRED"), "billing"),
            (gerror(400, "FAILED_PRECONDITION"), "billing"),
            (gerror(403, "PERMISSION_DENIED"), "permission"),
            (gerror(404, "NOT_FOUND"), "model"),
            (gerror(413, None), "too_large"),
            (gerror(429, "RESOURCE_EXHAUSTED"), "rate_limit"),
            (gerror(503, "UNAVAILABLE", server=True), "overloaded"),
            (gerror(500, "INTERNAL", server=True), "overloaded"),
            (gerror(504, "DEADLINE_EXCEEDED", server=True), "overloaded"),
            (gerror(400, "INVALID_ARGUMENT", f"bad thing {GFAKE}"), "bad_request"),
            (httpx2.ConnectError("no route"), "offline"),
            (httpx2.ReadTimeout("slow"), "offline"),
            (RuntimeError(f"weird {GFAKE}"), "error"),
        ]
        for exc, kind in cases:
            for fn in (lambda: ai.summarize("t"), lambda: ai.test_key(), lambda: ai.extract_tasks("t")):
                self.gclient = FakeGemini(error=exc)
                with self.assertRaises(ai.AIError) as c:
                    fn()
                self.assertEqual(c.exception.kind, kind, repr(exc))
                self.assertNotIn(GFAKE, c.exception.message); self.assertNotIn("AIza", c.exception.message)
                self.assertNotIn("Anthropic", c.exception.message)
                self.assertIsNone(c.exception.__cause__)
        got = []
        self.gclient = FakeGemini([gchunk("some ")], raise_mid=gerror(503, "UNAVAILABLE", server=True))
        with self.assertRaises(ai.AIError) as c:
            ai.summarize("t", on_delta=got.append)
        self.assertEqual((c.exception.kind, got), ("overloaded", ["some "]))

    def test_test_key(self):
        self.assertIn("Google key works", ai.test_key())
        self.assertEqual(self.gmade[-1], (GFAKE, {"timeout": 30.0, "max_retries": 1}))
        name, k = self.gclient.calls[-1]
        self.assertEqual((name, k["model"], k["config"]), ("create", "gemini-3.5-flash-lite", {"max_output_tokens": 16}))
        ai.test_key("typed-key-typed-key-typed-key", provider="gemini")
        self.assertEqual(self.gmade[-1][0], "typed-key-typed-key-typed-key")

    def test_too_long(self):
        self.gclient = FakeGemini([gchunk("x", finish="STOP")], tokens=950_000)
        with self.assertRaises(ai.AIError) as c:
            ai.summarize("word " * 100_000)
        self.assertEqual(c.exception.kind, "too_large")
        self.assertEqual([n for n, _ in self.gclient.calls], ["count"])


class Selection(Base):
    def test_rules(self):
        both = {"anthropic": FAKE, "gemini": GFAKE}
        self.keys = dict(both)
        self.assertEqual(ai.active_provider(), "anthropic")                  # default when nothing chosen
        ai.configure({"ai_provider": "gemini"});            self.assertEqual(ai.active_provider(), "gemini")
        ai.configure({"ai_provider": "Google (Gemini)"});   self.assertEqual(ai.active_provider(), "gemini")
        ai.configure({"ai_provider": "nonsense"});          self.assertEqual(ai.active_provider(), "anthropic")
        cfg = {"ai_provider": "gemini"}; ai.configure(cfg)
        self.keys = {"anthropic": FAKE};                    self.assertEqual(ai.active_provider(), "anthropic")  # only one has a key
        self.assertTrue(ai.has_key()); self.assertFalse(ai.has_key("gemini")); self.assertTrue(ai.has_key("anthropic"))
        self.keys = {"gemini": GFAKE}; cfg["ai_provider"] = "anthropic"      # live reference: no re-configure needed
        self.assertEqual(ai.active_provider(), "gemini"); self.assertEqual(ai.get_key(), GFAKE)
        self.keys = {};                                     self.assertEqual(ai.active_provider(), "anthropic")
        self.assertFalse(ai.has_key())
        self.assertIs(ai.models_for("gemini"), ai.GEMINI_MODELS); self.assertIs(ai.models_for("anthropic"), ai.MODELS)

    def test_explicit_provider_and_routing(self):
        self.keys = {"anthropic": FAKE, "gemini": GFAKE}
        ai.configure({"ai_provider": "gemini"})
        self.assertEqual(ai.summarize("t"), "Hi there"); self.assertEqual(self.made, [])
        self.assertEqual(ai.summarize("t", provider="anthropic"), "Hello world"); self.assertEqual(len(self.gmade), 1)
        self.assertEqual(self.made[-1][0], FAKE); self.assertEqual(self.gmade[-1][0], GFAKE)   # each key goes only to its own SDK
        self.keys = {"anthropic": FAKE}
        with self.assertRaises(ai.AIError) as c:
            ai.summarize("t", provider="gemini")                             # explicit provider is not silently swapped
        self.assertEqual(c.exception.kind, "no_key"); self.assertIn("Google", c.exception.message)

    def test_missing_gemini_sdk(self):
        self.keys = {"anthropic": FAKE, "gemini": GFAKE}
        ai.configure({"ai_provider": "gemini"})
        orig = ai._sdk_ok
        try:
            ai._sdk_ok = lambda pid="anthropic": pid != "gemini"
            self.assertEqual(ai.active_provider(), "anthropic")
            self.assertFalse(ai.has_key("gemini")); self.assertIn("google-genai", ai.availability("gemini")[1])
            self.assertTrue(ai.availability("anthropic")[0])
        finally:
            ai._sdk_ok = orig


class KeyStoreGemini(KeyStore):
    def test_round_trip(self):
        ai.set_key(FAKE, "anthropic"); ai.set_key(GFAKE, "gemini")
        self.assertEqual((ai.get_key("anthropic"), ai.get_key("gemini")), (FAKE, GFAKE))
        self.assertTrue(ai.masked_key("gemini").endswith("WXYZ")); self.assertEqual(ai.key_source("gemini"), "saved")
        ai.clear_key("anthropic")
        self.assertIsNone(ai.get_key("anthropic")); self.assertEqual(ai.get_key("gemini"), GFAKE)
        self.assertEqual(ai.active_provider(), "gemini")
        ai.clear_key("gemini"); self.assertIsNone(ai.get_key("gemini"))

    def test_env_fallback_and_bad_keys(self):
        os.environ["GEMINI_API_KEY"] = GFAKE
        try:
            self.assertEqual(ai.get_key("gemini"), GFAKE); self.assertEqual(ai.key_source("gemini"), "environment")
            self.assertIsNone(ai.get_key("anthropic"))
            os.environ["GOOGLE_API_KEY"] = "google-wins-google-wins-1234"
            self.assertEqual(ai.get_key("gemini"), "google-wins-google-wins-1234")
        finally:
            os.environ.pop("GEMINI_API_KEY", None); os.environ.pop("GOOGLE_API_KEY", None)
        for bad, prov in (("short", "gemini"), (FAKE, "gemini"), (GFAKE, "anthropic"), ("has space " * 4, "gemini")):
            with self.assertRaises(ai.AIError):
                ai.set_key(bad, prov)
        for fine in (GFAKE, "AQ.Ab8RN6-some-other-shape-of-google-key_123", "x" * 39):   # no assumed Gemini format
            ai.set_key(fine, "gemini"); self.assertEqual(ai.get_key("gemini"), fine)
        ai.configure({"ai_provider": "gemini"}); ai.set_key("y" * 30); self.assertEqual(ai.get_key("gemini"), "y" * 30)
        self.assertIsNone(ai.get_key("anthropic"))

    def test_missing_packages(self):
        pass


if __name__ == "__main__":
    unittest.main(verbosity=1)
