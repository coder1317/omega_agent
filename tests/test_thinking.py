"""Runtime toggle, response privacy and bounded generation without network access."""
import json
from unittest.mock import Mock

import pytest

import main
from config import Config
from core.agent import OmegaAgent
from core.doctor import report
from core.engine import OllamaEngine


@pytest.fixture
def agent(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Config, "THINKING", None)
    monkeypatch.setattr(Config, "DISABLE_THINKING", True)
    monkeypatch.setattr(Config, "THINKING_MODELS", {"lfm3:1.7b"})
    monkeypatch.setattr(Config, "THINKING_NATIVE_MODELS", {"native"})
    a = OmegaAgent(model="lfm3:1.7b", confirm_fn=lambda *_: False)
    a.engine._http_post = Mock(side_effect=AssertionError("unexpected request"))
    a.engine._http_post_stream = Mock(side_effect=AssertionError("unexpected stream"))
    a.engine.is_healthy = lambda: True
    a.engine.list_models = lambda: [a.engine.model]
    a.engine.loaded_models = lambda: []
    for cap in a.capabilities.values():
        cap.search = None
    return a


def response(content="", stop="stop", calls=None):
    r = Mock(status_code=200)
    r.json.return_value = {
        "message": {"content": content, "thinking": "PRIVATE", "tool_calls": calls},
        "done_reason": stop, "eval_count": 31, "prompt_eval_count": 23, "eval_duration": 1200,
        "context": [991999], "reasoning": "PRIVATE",
    }
    return r


def stream(chunks, stop="stop"):
    r = Mock()
    events = [{"message": {"content": part, "thinking": "PRIVATE"}} for part in chunks]
    events.append({"done": True, "done_reason": stop, "eval_count": 45, "total_duration": 44,
                   "context": [991999], "message": {"thinking": "PRIVATE"}})
    r.iter_lines.return_value = [json.dumps(event) for event in events]
    return r


def test_cli_session(agent, monkeypatch, capsys):
    monkeypatch.setattr(main, "OmegaAgent", lambda **kw: agent)
    monkeypatch.setattr(main, "_pick_model", lambda _: None)
    update = Mock()
    monkeypatch.setattr(main, "_update_env", update)
    commands = iter(["/think status", "/think on", "/status", "/doctor",
                     "/think maybe", "/think status", "/think off", "/think status", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(commands))
    main.main([])
    out = capsys.readouterr().out
    assert out.count("Thinking: on") == 4 and out.count("Thinking: off") == 3
    assert "Usage: /think" in out
    update.assert_not_called()
    agent.engine._http_post.assert_not_called()
    agent.engine._http_post_stream.assert_not_called()
    assert not agent.memory.messages


def test_model_policy_session_and_environment(agent, monkeypatch):
    e = agent.engine
    assert e.build_payload([], 0)["think"] is False
    e.thinking = True
    assert e.build_payload([], 0)["think"] is True
    assert OllamaEngine("lfm3:1.7b").think_parameter() is False
    for model in ("hermes3:3b", "hermes3", "native", "unverified"):
        assert "think" not in e.build_payload([], 0, model=model)
    e.model = "hermes3:3b"
    assert "omitted" in report(agent)
    e.thinking = False
    assert "think" not in e.build_payload([], 0)
    monkeypatch.setattr(Config, "THINKING", True)
    assert OllamaEngine("lfm3:1.7b").think_parameter() is True
    e.provider = "openai"
    assert e.think_parameter("lfm3:1.7b") is None


@pytest.mark.parametrize("mode", ["chat", "research", "code_write"])
@pytest.mark.parametrize("streaming", [True, False])
def test_toggle_all_text_paths(agent, mode, streaming):
    e = agent.engine
    parts = ["<th", "ink>", "PRIVATE", "</th", "ink>Answer"]
    for enabled in (True, False):
        e.thinking = enabled
        e._http_post = Mock(return_value=response("".join(parts)))
        e._http_post_stream = Mock(return_value=stream(parts))
        chunks = []
        r = agent.run(mode, "Explain arrays", on_chunk=chunks.append if streaming else None)
        post = e._http_post_stream if streaming else e._http_post
        payload = post.call_args.args[1]
        assert payload["think"] is enabled and payload["options"]["num_ctx"] == Config.NUM_CTX
        assert r.success and "Answer" in r.output
        assert e.last_stats["eval_count"] == (45 if streaming else 31)
        assert e.last_stats["think"] is enabled
        assert e.last_stats["reasoning_present"]
        assert "PRIVATE" not in str((chunks, r, e.last_stats, agent.memory.messages, payload))
        assert "PRIVATE" not in Config.history_path().read_text()


def test_stream_callbacks_hide_nested_and_unfinished_reasoning(agent):
    e = agent.engine
    text = "A<THINK>x<thinking>PRIVATE</thinking>y</THINK>B<reasoning>PRIVATE"
    e._http_post_stream = Mock(return_value=stream(list(text), "length"))
    events = []
    assert "".join(e.chat_stream("s", "p", on_event=events.append)) == "AB"
    assert "PRIVATE" not in str(events) and "991999" not in str(events)
    assert "".join(x["message"]["content"] for x in events) == "AB"
    assert events[-1]["done_reason"] == "length"


@pytest.mark.parametrize("content", ["Answer", "<think>PRIVATE"])
def test_stream_limit_visible(agent, content):
    agent.engine.thinking = True
    agent.engine._http_post_stream = Mock(return_value=stream([content], "length"))
    chunks = []
    r = agent.run("chat", "Question", on_chunk=chunks.append)
    assert "token limit" in ("".join(chunks) or r.error)
    assert "PRIVATE" not in str((chunks, r, agent.memory.messages))
    if content.startswith("<"):
        assert not r.success and not agent.memory.messages


def test_planning_and_file_generation_limits(agent):
    engine = agent.engine
    engine.thinking = True
    from pathlib import Path
    Path("test_demo.py").write_text("# fixture")
    plan = json.dumps({"summary": "s", "files": [{"path": "demo.py"}], "test_command": "pytest test_demo.py"})
    engine._http_post = Mock(side_effect=[response(plan), response("partial", "length")])
    agent.capabilities["dev"].confirm_plan = lambda _: True
    agent.registry.execute_result = Mock(side_effect=AssertionError("unexpected dispatch"))
    r = agent.run("dev", "example")
    assert not r.success and r.metadata["generation_error"] == "truncated"
    assert "token limit" in r.error and not r.metadata["verified"]
    payloads = [call.args[1] for call in engine._http_post.call_args_list]
    assert [p["options"]["num_predict"] for p in payloads] == [800, 1200]
    assert all(p["think"] is True for p in payloads)
    assert "format" in payloads[0] and "PRIVATE" not in str(payloads)
    agent.registry.execute_result.assert_not_called()


def test_native_tool_and_zero_call_shortcut(agent, monkeypatch):
    monkeypatch.setattr(Config, "AUTO_EXECUTE", True)
    monkeypatch.setattr(Config, "AUTO_TOOLS", {"open_url"})
    monkeypatch.setattr(Config, "CONFIRM_TOOLS", set())
    browser = Mock(return_value=True)
    monkeypatch.setattr("tools.desktop.webbrowser.open", browser)
    agent.engine.thinking = True
    assert agent.run("jarvis", "open youtube").success
    agent.engine._http_post.assert_not_called()
    agent.engine._http_post_stream.assert_not_called()
    calls = [{"function": {"name": "open_url", "arguments": {"target": "github"},
                           "thinking": "PRIVATE"}}]
    agent.engine._http_post = Mock(side_effect=[response(calls=calls), response("done")])
    r = agent.run("jarvis", "choose a site for development")
    assert r.success and browser.call_count == 2
    requests = agent.engine._http_post.call_args_list
    assert len(requests) == 2 and all(c.args[1]["think"] is True for c in requests)
    assert "PRIVATE" not in str((requests, agent.memory.messages, r, Config.audit_path().read_text()))


@pytest.mark.parametrize("stop,target", [("length", "youtube"), ("stop", "<think>PRIVATE</think>youtube")])
def test_never_dispatch_incomplete_or_contaminated_calls(agent, stop, target):
    calls = [{"function": {"name": "open_url", "arguments": {"target": target}}}]
    agent.engine._http_post = Mock(return_value=response(stop=stop, calls=calls))
    r = agent.run("jarvis", "choose a site")
    assert not r.success and "PRIVATE" not in str(r)
    assert not Config.audit_path().exists()
    if stop == "length":
        assert "token limit" in r.error


def test_incomplete_text_call_cannot_reach_tools(agent):
    text = '<think>{"name":"open_url","arguments":{"target":"youtube"}}'
    agent.engine._http_post = Mock(return_value=response(text, "length"))
    result = agent.run("jarvis", "choose a suitable site")
    assert not result.success and "token limit" in result.error
    assert not Config.audit_path().exists()


def test_unsupported_fallback_and_capability_routes(agent, monkeypatch):
    e = agent.engine
    e.thinking = True
    monkeypatch.setattr(Config, "MODEL_ROUTING", {"chat": "hermes3:3b"})
    monkeypatch.setattr(Config, "FALLBACK_MODELS", ["hermes3:3b"])
    first = response()
    first.status_code = 404
    e._http_post = Mock(side_effect=[first, response("answer"), response("reply")])
    assert e.chat("s", "p") == "answer"
    assert agent.run("chat", "chat please").success
    primary, fallback, routed = [call.args[1] for call in e._http_post.call_args_list]
    assert primary["think"] is True and "think" not in fallback and "think" not in routed
    assert "routes may differ" in e.thinking_status()


def test_thinking_plan_limit_advice(agent):
    agent.engine.thinking = True
    agent.engine._http_post = Mock(return_value=response("<think>PRIVATE", "length"))
    r = agent.run("dev", "create a personal todo app")
    assert r.metadata["plan_error"] == "truncated" and "/think off" in r.error
    assert not agent.memory.messages and "PRIVATE" not in str(r)
    assert "31 generated" in agent.engine.generation_status()


def test_comparison_never_dispatches_or_stores_content(agent, capsys):
    import benchmark

    agent.registry.execute_result = Mock(side_effect=AssertionError("unexpected dispatch"))
    plan = json.dumps({"summary": "PRIVATE", "files": [{"path": "x.py"}], "test_command": "pytest"})
    agent.engine._http_post = Mock(return_value=response(plan))
    agent.engine._http_post_stream = Mock(side_effect=[stream(["10"]), stream(["10"])])
    assert benchmark.thinking_comparison(agent) == 0
    out = capsys.readouterr().out
    assert "PRIVATE" not in out
    rows = [json.loads(line) for line in out.splitlines()]
    assert [row["stats"]["think"] for row in rows] == [False, True, False, True]
    assert not agent.memory.messages
    agent.registry.execute_result.assert_not_called()


def test_text_tool_recovery_blocks_reasoning_arguments(agent, monkeypatch):
    browser = Mock()
    monkeypatch.setattr("tools.desktop.webbrowser.open", browser)
    raw = json.dumps({"name": "open_url", "arguments": {"target": "youtube", "thinking": "PRIVATE"}})
    agent.engine._http_post = Mock(return_value=response(raw))
    r = agent.run("jarvis", "choose a video site")
    assert not r.success and "PRIVATE" not in str((r, agent.memory.messages))
    assert not Config.audit_path().exists()
    browser.assert_not_called()
