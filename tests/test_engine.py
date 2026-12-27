import json

import pytest
import requests

from core.engine import (
    OllamaConnectionError,
    OllamaEngine,
    OllamaResponseError,
    OllamaTimeoutError,
)


class FakeResponse:
    def __init__(self, payload=None, status_code=200, lines=None, error=None):
        self._payload = payload if payload is not None else {}
        self.status_code = status_code
        self._lines = lines or []
        self._error = error

    def raise_for_status(self):
        if self.status_code >= 400:
            reason = getattr(self, "reason", f"HTTP {self.status_code}")
            resp = requests.Response()
            resp.status_code = self.status_code
            raise requests.exceptions.HTTPError(f"HTTP {self.status_code}: {reason}", response=resp)

    def json(self):
        return self._payload

    def iter_lines(self, decode_unicode=False):
        return iter(self._lines)


def make_engine(monkeypatch, post=None, get=None, **kw):
    engine = OllamaEngine(model="test-model", url="http://test.local:11434", timeout=5, **kw)
    if post is not None:
        monkeypatch.setattr(engine, "_http_post", post)
    if get is not None:
        monkeypatch.setattr(engine, "_http_get", get)
    return engine


def ok_resp(text="hello"):
    return lambda url, json, timeout: FakeResponse({"message": {"content": text}})


def test_chat_returns_content(monkeypatch):
    engine = make_engine(monkeypatch, post=ok_resp("hello world"))
    assert engine.chat("sys", "user") == "hello world"


def test_chat_includes_system_history_and_user(monkeypatch):
    captured = {}

    def spy(url, json, timeout):
        captured["payload"] = json
        return FakeResponse({"message": {"content": "ok"}, "prompt_eval_count": 1})

    engine = make_engine(monkeypatch, post=spy)
    engine.chat("SYS", "USER", history=[{"role": "user", "content": "old"}])
    names = [m["role"] for m in captured["payload"]["messages"]]
    assert names == ["system", "user", "user"]
    assert captured["payload"]["model"] == "test-model"
    assert captured["payload"]["options"]["temperature"] == 0.7


def test_stream_returns_deltas(monkeypatch):
    lines = [
        json.dumps({"message": {"content": "a"}}),
        json.dumps({"message": {}}),
        json.dumps({"message": {"content": "bc"}}),
        json.dumps({"done": True}),
    ]
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(engine, "_http_post_stream", lambda u, j, t: FakeResponse(lines=lines))
    out = "".join(engine.chat_stream("sys", "user"))
    assert out == "abc"


def test_connection_retries_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def flaky(url, json, timeout):
        calls["n"] += 1
        if calls["n"] < 3:
            raise requests.exceptions.ConnectionError("boom")
        return FakeResponse({"message": {"content": "ok"}})

    engine = make_engine(monkeypatch, post=flaky, max_retries=3)
    assert engine.chat("s", "u") == "ok"
    assert calls["n"] == 3


def test_connection_retries_exhausted(monkeypatch):
    def always(url, json, timeout):
        raise requests.exceptions.ConnectionError("boom")

    engine = make_engine(monkeypatch, post=always, max_retries=2)
    with pytest.raises(OllamaConnectionError):
        engine.chat("s", "u")


def test_timeout_raises_typed_error(monkeypatch):
    def slow(url, json, timeout):
        raise requests.exceptions.Timeout("took long")

    engine = make_engine(monkeypatch, post=slow)
    with pytest.raises(OllamaTimeoutError):
        engine.chat("s", "u")


def test_404_gives_typed_error_with_pull_hint(monkeypatch):
    def notfound(url, json, timeout):
        return FakeResponse({}, status_code=404)

    engine = make_engine(monkeypatch, post=notfound)
    with pytest.raises(OllamaResponseError) as ei:
        engine.chat("s", "u")
    assert ei.value.status_code == 404
    assert "ollama pull" in str(ei.value)


def test_is_healthy(monkeypatch):
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(engine, "_http_get", lambda url, timeout=None: FakeResponse({"models": []}))
    assert engine.is_healthy() is True


def test_list_models(monkeypatch):
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(
        engine, "_http_get",
        lambda url, timeout=None: FakeResponse({"models": [{"name": "a"}, {"name": "b"}], "error": None}),
    )
    assert engine.list_models() == ["a", "b"]


def test_list_models_offline_returns_empty(monkeypatch):
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(engine, "_http_get", lambda url, timeout=None: (_ for _ in ()).throw(requests.exceptions.ConnectionError()))
    assert engine.list_models() == []


def test_count_tokens_positive():
    assert OllamaEngine().count_tokens("hello world") >= 1


def test_think_flag_skipped_for_thinking_native_models(monkeypatch):
    from config import Config

    engine = make_engine(monkeypatch, post=ok_resp("hi"))
    engine.model = "some-normal-model"
    monkeypatch.setattr(Config, "THINKING_NATIVE_MODELS", {"lfm2.5:latest"})
    payload = engine.build_payload([{"role": "user", "content": "x"}], 0.7)
    assert payload["think"] is False

    engine.model = "lfm2.5:latest"
    payload = engine.build_payload([{"role": "user", "content": "x"}], 0.7)
    assert "think" not in payload


def test_stream_strips_single_chunk_think_block(monkeypatch):
    lines = [
        json.dumps({"message": {"content": "<think>reasoning</think>Hello"}}),
        json.dumps({"message": {"content": " world"}}),
        json.dumps({"done": True, "done_reason": "stop"}),
    ]
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(engine, "_http_post_stream", lambda u, j, t: FakeResponse(lines=lines))
    assert "".join(engine.chat_stream("sys", "user")) == "Hello world"


def test_stream_strips_think_block_spanning_chunks(monkeypatch):
    lines = [
        json.dumps({"message": {"content": "<think>"}}),
        json.dumps({"message": {"content": "reasoning..."}}),
        json.dumps({"message": {"content": "</think>Answer"}}),
        json.dumps({"done": True, "done_reason": "stop"}),
    ]
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(engine, "_http_post_stream", lambda u, j, t: FakeResponse(lines=lines))
    assert "".join(engine.chat_stream("sys", "user")) == "Answer"


def test_stream_withholds_unclosed_think_block_and_records_limit(monkeypatch):
    lines = [
        json.dumps({"message": {"content": "<think>partial reasoning that never ends"}}),
        json.dumps({"done": True, "done_reason": "length"}),
    ]
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(engine, "_http_post_stream", lambda u, j, t: FakeResponse(lines=lines))
    out = "".join(engine.chat_stream("sys", "user"))
    assert out == ""
    assert engine._last_done == "length"
    assert "never ends" not in str(engine.last_stats)


def test_stream_ignores_thinking_field(monkeypatch):
    lines = [
        json.dumps({"message": {"content": "", "thinking": "internal reasoning"}}),
        json.dumps({"message": {"content": "Final answer"}}),
        json.dumps({"done": True, "done_reason": "stop"}),
    ]
    engine = make_engine(monkeypatch)
    monkeypatch.setattr(engine, "_http_post_stream", lambda u, j, t: FakeResponse(lines=lines))
    assert "".join(engine.chat_stream("sys", "user")) == "Final answer"


def test_chat_strips_think_block(monkeypatch):
    engine = make_engine(monkeypatch, post=ok_resp("<think>reasoning</think>Answer"))
    assert engine.chat("sys", "user") == "Answer"


def test_tool_response_extracts_calls():
    data = {
        "message": {
            "tool_calls": [{"function": {"name": "search", "arguments": {"q": "x"}}}],
        }
    }
    calls = OllamaEngine().tool_response(data)
    assert calls == [{"name": "search", "arguments": {"q": "x"}}]