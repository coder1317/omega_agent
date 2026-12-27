"""Exercise the public capability pipeline with no desktop or network access."""
import json
import subprocess
from unittest.mock import Mock

import pytest

import main
from config import Config
from core.agent import OmegaAgent
from tools import browser, desktop


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setattr(Config, "AUTO_EXECUTE", True)
    monkeypatch.setattr(Config, "AUTO_TOOLS", {"open_url", "tell_joke"})
    monkeypatch.setattr(Config, "CONFIRM_TOOLS", {"launch_app"})
    monkeypatch.setattr(Config, "VERBOSITY", "normal")
    monkeypatch.setattr(browser, "open", Mock(return_value=True))
    monkeypatch.setattr(desktop.shutil, "which", Mock(return_value=None))
    a = OmegaAgent(confirm_fn=Mock(return_value=True))
    a.engine._request = Mock(side_effect=AssertionError("unexpected inference"))
    a.engine.chat_stream = Mock(side_effect=AssertionError("unexpected stream"))
    return a


@pytest.mark.parametrize("phrase", [
    "open youtube", "please open YouTube", "hey omega open youtube",
    "can you open youtube?", "Hey OMEGA, could you please open YouTube!",
])
def test_direct_without_inference_even_on_overflow(agent, phrase):
    agent.memory.max_history = 1
    agent.memory.messages = [{"role": "user", "content": "PRIVATE"}] * 2
    progress = Mock()
    r = agent.run(main._task_capability(phrase, "jarvis"), phrase, on_progress=progress)
    assert r.success and r.output == "Sent YouTube to your browser."
    browser.open.assert_called_once_with("https://www.youtube.com/")
    agent.engine._request.assert_not_called()
    agent.engine.chat_stream.assert_not_called()
    progress.assert_not_called()
    assert len(agent.memory.messages) == 2
    assert not r.metadata["verified"] and r.metadata["outcomes"][0]["status"] == "success"
    assert "open_url success" in agent.memory.messages[-1]["content"]
    assert json.loads(Config.audit_path().read_text())["decision"] == "auto"


@pytest.mark.parametrize("target,url", [
    ("brave search", "https://search.brave.com/"), ("google", "https://www.google.com/"),
    ("github", "https://github.com/"), ("chatgpt", "https://chatgpt.com/"),
    ("whatsapp web", "https://web.whatsapp.com/"), ("wikipedia", "https://en.wikipedia.org/"),
])
def test_homepages(agent, target, url):
    assert agent.run("jarvis", "open " + target).success
    browser.open.assert_called_once_with(url)


@pytest.mark.parametrize("phrase,base", [
    ("open youtube and search for {}", "https://www.youtube.com/results?search_query="),
    ("search youtube for {}", "https://www.youtube.com/results?search_query="),
    ("search for {} on youtube", "https://www.youtube.com/results?search_query="),
    ("please search Brave for {}", "https://search.brave.com/search?q="),
    ("search for {} on brave search", "https://search.brave.com/search?q="),
])
def test_search_arguments(agent, phrase, base):
    query = "CodeWithHarry  C++ & café #1"
    r = agent.run("jarvis", phrase.format(query), history=[{"role": "user", "content": "PRIVATE"}])
    assert r.success and query in r.output
    browser.open.assert_called_once_with(base + "CodeWithHarry++C%2B%2B+%26+caf%C3%A9+%231")
    assert "CodeWithHarry" not in Config.audit_path().read_text() + str(r.metadata)
    agent.engine._request.assert_not_called()


def test_reject_search_without_template(agent):
    for target in ("not-a-site", "chatgpt", "whatsapp", "https://example.com/"):
        assert agent.registry.execute_result("open_url", {"target": target, "query": "private"}).status == "invalid"
    browser.open.assert_not_called()
    assert desktop.open_url_result("brave", "   ").success
    browser.open.assert_called_once_with("https://search.brave.com/")


@pytest.mark.parametrize("phrase", [
    "How do I open YouTube?", "Do not open YouTube", "What happens if I open YouTube?",
    "Write a program that opens YouTube", "He asked me to open YouTube",
    "Explain how to open calculator", '"open youtube"', "‘open youtube’",
    "If I say open YouTube, what happens?", "don't open YouTube", "please do not open youtube",
    "open", "open Spotify", "launch Unknown", "open YouTube or Google", "search youtube for",
    "open youtube and search for my notes", "search youtube for x and then open Calculator",
])
def test_no_activation_even_if_model_proposes_action(agent, phrase):
    agent.engine._request = Mock(return_value={"message": {"tool_calls": [
        {"function": {"name": "open_url", "arguments": {"target": "youtube"}}}]}})
    assert main._task_capability(phrase, "jarvis") == "jarvis"
    agent.run("jarvis", phrase)
    browser.open.assert_not_called()
    assert not Config.audit_path().exists()


@pytest.mark.parametrize("target,app", [("calculator", "calculator"), ("file manager", "files")])
def test_launch_request(agent, monkeypatch, target, app):
    monkeypatch.setattr(desktop.shutil, "which", Mock(return_value="/fake/app"))
    spawn = Mock()
    monkeypatch.setattr(desktop.subprocess, "Popen", spawn)
    r = agent.run("jarvis", "open " + target)
    assert r.metadata["tools"] == ["launch_app"]
    assert r.success and "launch request" in r.output and not r.metadata["verified"]
    spawn.assert_called_once()
    event = json.loads(Config.audit_path().read_text())
    assert event["decision"] == "confirmed"
    desktop.shutil.which.assert_called_once_with(desktop.APPS[app][0])
    agent.engine._request.assert_not_called()


def test_launch_unavailable_and_browser_rejection(agent):
    r = agent.run("jarvis", "open calculator")
    assert not r.success and "couldn't launch Calculator" in r.error
    browser.open.return_value = False
    r = agent.run("jarvis", "open youtube")
    assert not r.success and "couldn't send" in r.error


def test_denial(agent, monkeypatch):
    monkeypatch.setattr(Config, "CONFIRM_TOOLS", {"open_url"})
    confirm = Mock(return_value=False)
    a = OmegaAgent(confirm_fn=confirm)
    a.engine._request = Mock()
    r = a.run("jarvis", "open youtube")
    assert not r.success and r.metadata["outcomes"][0]["status"] == "denied"
    assert "didn't perform" in r.error and not a.memory.messages
    assert json.loads(Config.audit_path().read_text())["decision"] == "denied"
    browser.open.assert_not_called()
    confirm.assert_called_once()
    a.engine._request.assert_not_called()


def test_joke_and_verbosity(agent, monkeypatch):
    monkeypatch.setattr(desktop, "tell_joke", lambda: "A fixture joke.")
    for level in ("normal", "verbose", "debug"):
        monkeypatch.setattr(Config, "VERBOSITY", level)
        steps = []
        r = agent.run("jarvis", "tell me a joke", on_progress=steps.append)
        assert r.output == "A fixture joke."
        assert len(steps) == {"normal": 0, "verbose": 1, "debug": 2}[level]
    agent.engine._request.assert_not_called()


def test_normal_and_complex_requests(agent):
    assert main._task_capability("open youtube", "normal") == "chat"
    assert main._task_capability("search youtube for build a website", "jarvis") == "jarvis"
    agent.engine._request = Mock(side_effect=[
        {"message": {"content": "Let's chat."}},
        {"message": {"tool_calls": [{"function": {"name": "open_url", "arguments": {"target": "github"}}}]}},
        {"message": {"content": "Loaded perfectly!"}},
    ])
    agent.run("chat", "open youtube")
    browser.open.assert_not_called()
    r = agent.run("jarvis", "Choose a suitable development site and show it to me")
    assert r.output == "Sent GitHub to your browser." and not r.metadata["verified"]
    assert agent.engine._request.call_count == 3


@pytest.mark.parametrize("mode", ["chat", "jarvis"])
def test_identity(agent, mode, monkeypatch):
    monkeypatch.setattr(Config, "USER_NAME", "Alex")
    monkeypatch.setattr(Config, "MODEL_ROUTING", {mode: "fixture:1b"})
    for question in ("i want to know about you", "Who are you?"):
        text = agent.run(mode, question).output
        assert "OMEGA" in text and "Alex" in text and "LFM" not in text
    assert "fixture:1b" in agent.run(mode, "What model are you using?").output
    agent.engine._request.assert_not_called()
    prompt = agent.capabilities[mode].system_prompt()
    assert all(key in prompt for key in ("OMEGA", "Alex", "fixture:1b"))


@pytest.mark.parametrize("raw,stop,category", [
    ("{ PRIVATE", "stop", "malformed_json"), ("{}", "stop", "missing_field"),
    ('{"summary":"s","files":[]}', "stop", "validation_failed"),
    ('{"summary":"s","files":[{"path":"../PRIVATE"}],"test_command":"pytest"}', "stop", "validation_failed"),
    ('{"summary":"s","files":[{"path":"a"}],"test_command":"PRIVATE"}', "stop", "unsupported_operation"),
    ('{"summary":"s","files":[{"path":"a"}],"test_command":"pytest"}', "length", "truncated"),
])
def test_plan_diagnostics(agent, raw, stop, category):
    agent.engine.chat = Mock(return_value=raw)
    agent.engine._last_done = stop
    r = agent.run("dev", "create a personal todo app")
    assert not r.success and r.metadata["plan_error"] == category
    assert r.metadata["files_written"] == 0 and "PRIVATE" not in str(r)
    assert not Config.audit_path().exists()


def test_schema_sent_to_ollama(agent):
    response = Mock(status_code=200)
    response.json.return_value = {"message": {"content": "{}"}, "done_reason": "length"}
    agent.engine._http_post = Mock(return_value=response)
    del agent.engine._request
    r = agent.run("dev", "create a personal todo app")
    assert r.metadata["plan_error"] == "truncated"
    payload = agent.engine._http_post.call_args.args[1]
    assert payload["format"]["required"] == ["summary", "files", "test_command"]
    assert payload["options"]["num_predict"] == 800


def test_browser_isolation_and_nonzero_exit(monkeypatch):
    controller = browser.webbrowser.BackgroundBrowser("xdg-open")
    monkeypatch.setattr(browser.webbrowser, "get", lambda: controller)
    spawn = Mock()
    spawn.return_value.wait.return_value = 1
    monkeypatch.setattr(subprocess, "Popen", spawn)
    assert not browser.open("https://example.com/")
    assert spawn.call_args.kwargs["stderr"] == subprocess.DEVNULL
    assert spawn.call_args.kwargs["stdout"] == subprocess.DEVNULL


def test_custom_identity_and_engine_model(agent, monkeypatch):
    monkeypatch.setattr(Config, "USER_NAME", "")
    monkeypatch.setattr(Config, "ASSISTANT_NAME", "Atlas")
    agent.engine.model = "local:fixture"
    assert agent.run("chat", "Hey Atlas, who are you?").output == "I'm Atlas, your personal AI assistant."
    assert "local:fixture" in agent.run("jarvis", "What is your underlying model?").output


def test_one_shot_cli(agent, capsys):
    main._run_task(agent, main._command_capability("/jarvis"), "open youtube")
    out = capsys.readouterr().out
    assert out.strip() == "Sent YouTube to your browser."
    agent.engine._request.assert_not_called()


def test_fast_path_rejects_invalid_arguments_before_gate(agent, monkeypatch):
    from core.commands import Command

    monkeypatch.setattr("capabilities.jarvis.match_command", lambda _: Command("open_url", {"target": 3}))
    r = agent.run("jarvis", "open youtube")
    assert r.metadata["outcomes"][0]["status"] == "invalid"
    assert not Config.audit_path().exists()
    browser.open.assert_not_called()


def test_benchmark_does_not_dispatch_bad_model_arguments(agent):
    from benchmark import route_case

    def stream(*args, on_event, **kwargs):
        on_event({"done": True, "done_reason": "stop"})
        yield '{"target":"youtube","query":"unexpected"}'

    agent.engine.chat_stream = stream
    row = route_case(agent.engine, agent.registry, "schema", "open youtube", {"target": "youtube", "query": ""})
    assert row["issue"] == "wrong_arguments" and row["dispatch_ms"] is None
    browser.open.assert_not_called()
