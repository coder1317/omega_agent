import json
import os
from pathlib import Path
import subprocess
import sys
from threading import BoundedSemaphore
from unittest.mock import Mock

import pytest

import benchmark
import main
from config import Config
from core.agent import OmegaAgent
from core.doctor import report
from core.engine import OllamaEngine, OllamaError
from core.memory import MemoryManager
from tools.permissions import classify


def settings(tmp_path, **env):
    # Load defaults independently of the checkout's tracked dotenv file.
    root = Path(__file__).resolve().parents[1]
    code = """
import json, sys
from config import Config as c
from core.agent import OmegaAgent
a = OmegaAgent()
print(json.dumps([c.MODEL, c.MAX_CONCURRENT, c.HISTORY_TOKENS,
    a.engine.build_payload([], 0, max_tokens=a.capabilities['chat'].max_tokens),
    sorted(set(sys.modules) & {'chromadb', 'mcp', 'ddgs', 'trafilatura', 'playwright'})]))
"""
    return json.loads(subprocess.check_output(
        [sys.executable, "-B", "-c", code], cwd=tmp_path,
        env=dict(PATH=os.environ["PATH"], HOME=str(tmp_path), PYTHONPATH=str(root),
                 PYTHON_DOTENV_DISABLED="1", **env)))


def test_defaults_and_lazy_imports(tmp_path):
    model, slots, history, payload, imports = settings(tmp_path)
    assert (model, slots, history, imports) == ("hermes3:3b", 1, 1024, [])
    assert payload["keep_alive"] == "5m"
    assert payload["options"] == dict(temperature=0, num_ctx=4096, num_thread=4, num_predict=512)
    assert classify("run_python") == "confirm"


def test_small_context_and_invalid_values(tmp_path):
    model, slots, history, payload, _ = settings(
        tmp_path, OMEGA_MODEL="other", OMEGA_NUM_CTX="2048", OMEGA_MAX_TOKENS="220",
        OMEGA_NUM_THREAD="2", OMEGA_MAX_CONCURRENT="2", OMEGA_KEEP_ALIVE="0",
        OMEGA_HISTORY_TOKENS="400")
    assert (model, slots, history) == ("other", 2, 400)
    assert payload["options"] == dict(temperature=0, num_ctx=2048, num_thread=2, num_predict=220)
    assert payload["keep_alive"] == "0"
    assert settings(tmp_path, OMEGA_NUM_CTX="-1", OMEGA_MAX_CONCURRENT="0",
                    OMEGA_KEEP_ALIVE="invalid") == settings(tmp_path)


def test_route_fallback_and_thinking(monkeypatch):
    monkeypatch.setattr(Config, "MODEL_ROUTING", {"dev": "beam:cloud", "default": "local"})
    monkeypatch.setattr(Config, "FALLBACK_MODELS", ["other:20b-cloud", "local", "beam:cloud"])
    monkeypatch.setattr(Config, "THINKING_NATIVE_MODELS", {"local"})
    e = OllamaEngine("start")
    assert Config.route_model("dev") == "local"
    assert e._candidates() == ["start", "local"]
    assert "think" not in e.build_payload([], 0, model="local")
    monkeypatch.setattr(Config, "DISABLE_THINKING", False)
    assert "think" not in e.build_payload([], 0)
    e.provider = "openai"
    assert e._candidates() == ["start"]


def test_inventory_blocks_remote_chat_stream_and_embedding(monkeypatch):
    e = OllamaEngine("alias")
    response = Mock()
    response.json.return_value = {"models": [
        {"name": "alias", "remote_host": "example"}, {"name": "other", "remote_model": "x"},
        {"name": "beam:cloud"}, {"name": "ok:latest"}]}
    monkeypatch.setattr(e, "_http_get", Mock(return_value=response))
    monkeypatch.setattr(Config, "EMBED_MODEL", "alias")
    post = Mock()
    monkeypatch.setattr("requests.post", post)
    assert e.list_models() == ["ok:latest"]
    assert e.model_exists("ok")
    for call in [lambda: e.chat("s", "p"), lambda: list(e.chat_stream("s", "p")), lambda: e.embed(["x"])]:
        with pytest.raises(OllamaError):
            call()
    post.assert_not_called()


def test_stream_holds_request_slot_and_sends_options(monkeypatch):
    slots = BoundedSemaphore(1)
    monkeypatch.setattr("core.engine._inference_slots", slots)
    response = Mock()
    response.iter_lines.return_value = ['{"message":{"content":"answer"}}', '{"done":true}']
    e = OllamaEngine()
    monkeypatch.setattr(e, "_http_post_stream", Mock(return_value=response))
    stream = e.chat_stream("system", "question", max_tokens=99)
    assert next(stream) == "answer"
    assert not slots.acquire(blocking=False)
    stream.close()
    assert slots.acquire(blocking=False)
    response.close.assert_called_once()
    options = e._http_post_stream.call_args.args[1]["options"]
    assert options["num_predict"] == 99 and options["num_ctx"] == Config.NUM_CTX


def test_history_view_preserves_disk(tmp_path):
    path = tmp_path / "history.json"
    original = json.dumps([dict(role="user", content="x"*200), dict(role="assistant", content="yes")])
    path.write_text(original)
    memory = MemoryManager(data_path=path, max_tokens=10)
    memory.load()
    assert memory.get_context() == [{"role": "assistant", "content": "yes"}]
    assert path.read_text() == original


def test_offline_doctor_does_not_touch_storage_or_expose_settings(monkeypatch, capsys):
    monkeypatch.setattr(Config, "OPENAI_API_KEY", "private-value")
    monkeypatch.setattr(Config, "OLLAMA_URL", "http://private-value@localhost")
    monkeypatch.setattr(OllamaEngine, "is_healthy", lambda self: False)
    monkeypatch.setattr(main, "_pick_model", Mock(side_effect=AssertionError))
    main.main(["--doctor"])
    text = capsys.readouterr().out
    assert "offline" in text and "private-value" not in text
    assert "Context" in text and "Memory storage" in text
    assert not Config.DATA_DIR.exists()


def test_doctor_online_and_ps_failure(monkeypatch):
    a = OmegaAgent(model="test")
    monkeypatch.setattr(a.engine, "is_healthy", lambda: True)
    monkeypatch.setattr(a.engine, "list_models", lambda: ["test"])
    monkeypatch.setattr(a.engine, "loaded_models", Mock(side_effect=[["test"], ValueError("sensitive")]))
    assert "Loaded Ollama models test" in report(a)
    text = report(a)
    assert "unknown" in text and "sensitive" not in text
    assert a._rag is None and a._bridges is None


def test_benchmark_tool_is_data_only(monkeypatch):
    e = OllamaEngine("model")
    monkeypatch.setattr(e, "loaded_models", lambda: ["model"])
    response = Mock()
    response.iter_lines.return_value = [
        json.dumps({"message": {"tool_calls": [{"function": {
            "name": "lookup_weather", "arguments": {"city": "Paris"}}}]}}),
        '{"done":true,"eval_count":10,"eval_duration":500000000}']
    monkeypatch.setattr(e, "_http_post_stream", Mock(return_value=response))
    monkeypatch.setattr("tools.registry.ToolRegistry.execute", Mock(side_effect=AssertionError))
    row = benchmark.run_case(e, "tool", "test")
    assert row["output_check"] and row["state"] == "warm"
    assert row["generation_tps"] == 20 and row["prompt_tps"] is None


def test_no_implicit_first_model_when_configured_model_missing(monkeypatch):
    agent = OmegaAgent(model="unavailable")
    monkeypatch.setattr(agent.engine, "list_models", lambda: ["large", "small"])
    choose = Mock(return_value="1")
    monkeypatch.setattr(main.Prompt, "ask", choose)
    monkeypatch.setattr(main, "_update_env", Mock())
    assert main._pick_model(agent) == "small"
    assert "default" not in choose.call_args.kwargs


def test_explicit_provider_auth_at_http_boundary(monkeypatch):
    engine = OllamaEngine("explicit")
    engine.provider = "openai"
    engine.openai_key = "test-only"
    engine.openai_base = "http://localhost:1/v1"
    get = Mock(return_value=Mock(status_code=200))
    post = Mock(return_value=Mock(status_code=200))
    monkeypatch.setattr("requests.get", get)
    monkeypatch.setattr("requests.post", post)
    assert engine.is_healthy()
    post.return_value.json.return_value = {"choices": [{"message": {"content": "ok"}}]}
    assert engine.chat("s", "q") == "ok"
    post.return_value.iter_lines.return_value = ['data: {"choices":[{"delta":{"content":"hi"}}]}']
    assert list(engine.chat_stream("s", "q")) == ["hi"]
    post.return_value.json.return_value = {"data": [{"embedding": [1]}]}
    assert engine.embed(["x"]) == [[1]]
    for call in get.call_args_list + post.call_args_list:
        assert call.kwargs["headers"] == {"Authorization": "Bearer test-only"}
        assert not call.kwargs["allow_redirects"]
