"""Tests for the model-provider layer: Ollama fallback chain + OpenAI-compatible provider."""

import json

from config import Config
from core.engine import OllamaEngine, OllamaConnectionError
from tools.desktop import run_command


class FakeResponse:
    def __init__(self, payload=None, status_code=200, lines=None):
        self._payload = payload if payload is not None else {}
        self.status_code = status_code
        self._lines = lines or []

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            resp = requests.Response()
            resp.status_code = self.status_code
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}", response=resp)

    def json(self):
        return self._payload

    def iter_lines(self, decode_unicode=False):
        return iter(self._lines)


def make(monkeypatch, provider="ollama", posts=None, gets=None, streams=None, **kw):
    e = OllamaEngine(model="m1", url="http://test.local:11434", timeout=5, **kw)
    e.provider = provider
    if provider == "openai":
        e.openai_base = "http://compat.local/v1"
        e.openai_key = "sk-test"
    calls = []

    def post(url, json, timeout, **kwargs):
        calls.append({"url": url, "payload": json, **kwargs})
        return posts.pop(0)(url, json, timeout, **kwargs)

    def get(url, timeout):
        if gets:
            return gets.pop(0)
        return FakeResponse({"models": [], "data": []})

    monkeypatch.setattr(e, "_http_post", post)
    monkeypatch.setattr(e, "_http_get", get)
    if streams is not None:
        monkeypatch.setattr(e, "_http_post_stream", lambda u, j, t, **k: streams[0])
    e.calls = calls
    return e


# -- fallback chain ---------------------------------------------------------

def test_fallback_tries_next_model_on_404(monkeypatch):
    posts = [
        lambda u, j, t, **k: FakeResponse({"error": "not found"}, status_code=404),
        lambda u, j, t, **k: FakeResponse({"message": {"content": "from-m2"}}),
    ]
    monkeypatch.setattr(Config, "FALLBACK_MODELS", ["m2"])
    e = make(monkeypatch, posts=posts)
    assert e.chat("sys", "hi") == "from-m2"
    assert [c["payload"]["model"] for c in e.calls] == ["m1", "m2"]


def test_fallback_exhausted_raises(monkeypatch):
    posts = [
        lambda u, j, t, **k: FakeResponse({"error": "x"}, status_code=404),
        lambda u, j, t, **k: FakeResponse({"error": "x"}, status_code=404),
    ]
    monkeypatch.setattr(Config, "FALLBACK_MODELS", ["m2"])
    e = make(monkeypatch, posts=posts)
    import pytest
    from core.engine import OllamaResponseError
    with pytest.raises(OllamaResponseError):
        e.chat("sys", "hi")


def test_fallback_not_used_on_success(monkeypatch):
    posts = [lambda u, j, t, **k: FakeResponse({"message": {"content": "ok"}})]
    monkeypatch.setattr(Config, "FALLBACK_MODELS", ["m2"])
    e = make(monkeypatch, posts=posts)
    e.chat("sys", "hi")
    assert len(e.calls) == 1


# -- OpenAI-compatible provider ---------------------------------------------

def test_openai_chat_and_payload_shape(monkeypatch):
    posts = [lambda u, j, t, **k: FakeResponse({"choices": [{"message": {"content": "hey"}}]})]
    e = make(monkeypatch, provider="openai", posts=posts)
    assert e.chat("sys", "hi") == "hey"
    call = e.calls[0]
    assert call["url"].endswith("/chat/completions")
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    assert "think" not in call["payload"]


def test_openai_tool_call_string_args_normalized(monkeypatch):
    msg = {"content": None, "tool_calls": [{"function": {"name": "find_file", "arguments": '{"name": "*.py"}'}}]}
    posts = [lambda u, j, t, **k: FakeResponse({"choices": [{"message": msg}]})]
    e = make(monkeypatch, provider="openai", posts=posts)
    calls = e.tool_response(e._request([{"role": "user", "content": "find"}], 0.1))
    assert calls[0]["arguments"] == {"name": "*.py"}


def test_openai_tool_messages_get_ids(monkeypatch):
    e = make(monkeypatch, provider="openai", posts=[])
    msgs = [
        {"role": "assistant", "content": None, "tool_calls": [{"function": {"name": "t", "arguments": {}}}]},
        {"role": "tool", "content": "out"},
    ]
    wire = e._openai_messages(msgs)
    assert wire[0]["tool_calls"][0]["id"] == "call_0"
    assert wire[1]["tool_call_id"] == "call_0"


def test_openai_streaming(monkeypatch):
    lines = [
        'data: {"choices": [{"delta": {"content": "he"}}]}',
        "",
        'data: {"choices": [{"delta": {"content": "llo"}}]}',
        "data: [DONE]",
    ]
    e = make(monkeypatch, provider="openai", posts=[], streams=[FakeResponse(lines=lines)])
    assert "".join(e.chat_stream("sys", "hi")) == "hello"


# -- stability / security regressions ---------------------------------------

def test_is_healthy_never_crashes_when_server_down(monkeypatch):
    e = OllamaEngine(url="http://localhost:1")

    def boom(url, timeout):
        raise OllamaConnectionError("refused")

    monkeypatch.setattr(e, "_http_get", boom)
    assert e.is_healthy() is False


def test_run_command_refuses_env_dump():
    assert "allowlist" in run_command("env").lower()


def test_run_command_refuses_python_outside_sandbox():
    out = run_command('python3 -c "print(1)"')
    assert "sandbox" in out.lower()
